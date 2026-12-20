from pathlib import Path
from typing import Any

import joblib
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    RandomForestClassifier,
    StackingClassifier,
    VotingClassifier,
)
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .data_loader import load_review_results_dir

FEATURES = [
    "severity_critical",
    "severity_high",
    "severity_medium",
    "severity_low",
    "category_bug_risk",
    "category_maintainability",
    "category_style",
    "category_security",
    "total_files_analyzed",
    "total_findings",
    "files_with_issues",
    "files_with_errors",
    "issue_density_per_file",
    "issues_text_len",
    "files_with_issues_ratio",
    "critical_high_ratio",
    "security_ratio",
    "avg_chars_per_finding",
    "has_tests",
    "test_file_count",
    "has_readme",
    "readme_length",
    "has_docs",
    "has_backend",
    "has_frontend",
]


def compute_ratio_features(row: dict[str, Any]) -> dict[str, float]:
    """Compute normalized ratio features from raw static telemetry."""
    tot_files = max(1.0, float(row.get("total_files_analyzed", 0) or 0))
    tot_findings = max(1.0, float(row.get("total_findings", 0) or 0))
    crit = float(row.get("severity_critical", 0) or 0)
    high = float(row.get("severity_high", 0) or 0)
    sec = float(row.get("category_security", 0) or 0)
    files_issues = float(row.get("files_with_issues", 0) or 0)
    text_len = float(row.get("issues_text_len", 0) or 0)

    return {
        "files_with_issues_ratio": round(files_issues / tot_files, 4),
        "critical_high_ratio": round((crit + high) / tot_findings, 4),
        "security_ratio": round(sec / tot_findings, 4),
        "avg_chars_per_finding": round(text_len / tot_findings, 4),
    }


def add_ratio_features(df):
    """Add normalized ratio feature columns to a training DataFrame."""
    out = df.copy()
    tot_files = out["total_files_analyzed"].clip(lower=1) if "total_files_analyzed" in out.columns else 1
    tot_findings = out["total_findings"].clip(lower=1) if "total_findings" in out.columns else 1
    out["files_with_issues_ratio"] = (out.get("files_with_issues", 0) / tot_files).round(4)
    out["critical_high_ratio"] = (
        (out.get("severity_critical", 0) + out.get("severity_high", 0)) / tot_findings
    ).round(4)
    out["security_ratio"] = (out.get("category_security", 0) / tot_findings).round(4)
    out["avg_chars_per_finding"] = (out.get("issues_text_len", 0) / tot_findings).round(4)
    return out


def train_quality_classifier(
    results_dir: str | Path,
    model_path: str | Path,
    test_size: float = 0.2,
    random_state: int = 42,
) -> dict[str, Any]:
    df = load_review_results_dir(results_dir)

    if df.empty:
        raise ValueError(f"No review result data found in database or directory: {results_dir}")

    if "total_files_analyzed" in df.columns:
        non_empty = df[df["total_files_analyzed"] > 0]
        if not non_empty.empty:
            df = non_empty

    df = add_ratio_features(df)
    features = [feature for feature in FEATURES if feature in df.columns]
    X = df[features]
    y = df["label"]

    if len(df) < 2:
        # Fit on single sample for initial model bootstrapping without split
        X_train, y_train = X, y
        X_test, y_test = X, y
    else:
        # Stratify only when there are multiple samples per class
        can_stratify = len(y.unique()) > 1 and min(y.value_counts()) >= 2
        X_train, X_test, y_train, y_test = train_test_split(
            X,
            y,
            test_size=test_size if len(df) >= 4 else 0.5,
            random_state=random_state,
            stratify=y if can_stratify else None,
        )

    min_class_count = int(y_train.value_counts().min()) if not y_train.empty else 0
    if len(df) >= 10 and y_train.nunique() >= 2 and min_class_count >= 3:
        cv_folds = min(5, min_class_count)
        stacker = StackingClassifier(
            estimators=[
                (
                    "rf",
                    RandomForestClassifier(
                        max_depth=10,
                        min_samples_leaf=2,
                        n_estimators=300,
                        class_weight="balanced",
                        random_state=random_state,
                    ),
                ),
                (
                    "gb",
                    HistGradientBoostingClassifier(
                        max_depth=6,
                        learning_rate=0.05,
                        max_iter=200,
                        random_state=random_state,
                    ),
                ),
                (
                    "lr",
                    LogisticRegression(
                        max_iter=1000,
                        class_weight="balanced",
                        random_state=random_state,
                    ),
                ),
            ],
            final_estimator=LogisticRegression(
                max_iter=1000,
                class_weight="balanced",
                random_state=random_state,
            ),
            cv=cv_folds,
        )
        model = Pipeline([("scaler", StandardScaler()), ("classifier", stacker)])
    elif len(df) >= 4 and y_train.nunique() >= 2:
        model = Pipeline(
            [
                ("scaler", StandardScaler()),
                (
                    "classifier",
                    VotingClassifier(
                        estimators=[
                            (
                                "rf",
                                RandomForestClassifier(
                                    max_depth=4,
                                    n_estimators=150,
                                    random_state=random_state,
                                ),
                            ),
                            (
                                "lr",
                                LogisticRegression(
                                    max_iter=1000,
                                    random_state=random_state,
                                ),
                            ),
                        ],
                        voting="soft",
                    ),
                ),
            ]
        )
    else:
        model = RandomForestClassifier(
            random_state=random_state,
            n_estimators=100,
            max_depth=4,
        )
    model.fit(X_train, y_train)

    y_pred = model.predict(X_test)
    report = classification_report(y_test, y_pred, output_dict=True, zero_division=0)

    model_path = Path(model_path)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, model_path)

    return {
        "model_path": str(model_path),
        "feature_names": features,
        "classification_report": report,
        "sample_count": len(df),
    }

