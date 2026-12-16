r"""Train hybrid Text (TF-IDF) + Static (18 features) StackingClassifier on real multi-lang repos & curated benchmark data.

Sources:
1. preprocessed_benchmark_dataset.csv (399 multi-language records: Python, C, C++, Java)
2. real_repos_benchmark.csv + expanded real multi-language GitHub repositories (Python, JS/TS, Java, C++, Go)

Usage:
    .\.venv\Scripts\python.exe backend\scripts\train_multilang_model.py
"""

import os
import sys
from pathlib import Path

os.environ["USE_EXTERNAL_LLM"] = "false"

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier, StackingClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from backend.app.services.code_review.reviewer import run_repository_review
from backend.app.training.data_loader import _flatten_metrics
from backend.app.training.trainer import FEATURES, add_ratio_features

MULTILANG_REPOS = [
    # JavaScript / TypeScript
    "https://github.com/expressjs/express",
    "https://github.com/lodash/lodash",
    "https://github.com/chalk/chalk",
    "https://github.com/axios/axios",
    "https://github.com/colinhacks/zod",
    "https://github.com/sindresorhus/is",
    "https://github.com/tj/commander.js",
    # Go
    "https://github.com/gin-gonic/gin",
    "https://github.com/spf13/cobra",
    "https://github.com/go-chi/chi",
    # C / C++
    "https://github.com/nlohmann/json",
    "https://github.com/nothings/stb",
    "https://github.com/fmtlib/fmt",
    # Java
    "https://github.com/google/gson",
    "https://github.com/iluwatar/java-design-patterns",
    "https://github.com/junit-team/junit4",
    # Python
    "https://github.com/pallets/flask",
    "https://github.com/psf/black",
    "https://github.com/yaml/pyyaml",
]


def load_benchmark_csv() -> list[dict]:
    print("[1/2] Loading preprocessed_benchmark_dataset.csv (multi-lang C/C++/Java/Python) ...", flush=True)
    csv_path = PROJECT_ROOT / "backend" / "review_results" / "preprocessed_benchmark_dataset.csv"
    if not csv_path.exists():
        print("      -> preprocessed_benchmark_dataset.csv not found, skipping.", flush=True)
        return []
    df = pd.read_csv(csv_path)
    rows = []
    for idx, r in df.iterrows():
        d = r.to_dict()
        src = str(d.get("source_dataset", f"benchmark:{idx}"))
        d["repo_url"] = f"{src}#{idx}"
        d["language"] = "multi"
        d["text_summary"] = f"source {src}".strip()
        rows.append(d)
    print(f"      -> Loaded {len(rows)} benchmark records", flush=True)
    return rows


def load_and_collect_repos() -> list[dict]:
    print("[2/2] Loading real_repos_benchmark.csv + cloning expanded multi-lang GitHub repos ...", flush=True)
    rows = []
    existing_csv = PROJECT_ROOT / "backend" / "review_results" / "real_repos_benchmark.csv"
    if existing_csv.exists():
        edf = pd.read_csv(existing_csv)
        for _, r in edf.iterrows():
            d = r.to_dict()
            d["language"] = "python"
            d["text_summary"] = str(d.get("repo_url", ""))
            rows.append(d)

    seen_urls = {r.get("repo_url") for r in rows}
    for url in MULTILANG_REPOS:
        if url in seen_urls:
            continue
        try:
            review = run_repository_review(url, max_files=10)
            m = review.get("metrics") or {}
            sc = review.get("scorecard") or {}
            flat = _flatten_metrics(m)
            flat["repo_url"] = url
            flat["language"] = "multi"
            flat["issues_text_len"] = int(m.get("issues_text_len", 0))
            flat["findings_count"] = flat["total_findings"]
            excerpts = " ".join(str(e.get("snippet", "")) for e in (m.get("code_excerpts") or [])[:3])
            flat["text_summary"] = f"{str(review.get('issues', ''))[:600]} {excerpts[:800]}".strip()
            w = sc.get("weighted_total")
            score = float(w if w is not None else m.get("quality_score", 0))
            flat["label"] = "excellent" if score >= 80 else "good" if score >= 60 else "moderate" if score >= 40 else "poor"
            rows.append(flat)
            print(f"      -> {url}: findings={flat['total_findings']} weighted={w} label={flat['label']}", flush=True)
        except Exception as exc:
            print(f"      -> SKIPPED {url} ({exc})", flush=True)
    return rows


def main() -> None:
    rows = []
    rows.extend(load_benchmark_csv())
    rows.extend(load_and_collect_repos())

    df = add_ratio_features(pd.DataFrame(rows).drop_duplicates(subset=["repo_url"]))
    df["text_summary"] = df["text_summary"].fillna("").astype(str)
    out_csv = PROJECT_ROOT / "backend" / "review_results" / "multilang_curated_dataset.csv"
    df.to_csv(out_csv, index=False)

    print(f"\n=== MULTILANG HYBRID DATASET SAVED: {out_csv} (N={len(df)}) ===")
    print("Class distribution:\n", df["label"].value_counts())

    X = df[FEATURES + ["text_summary"]].copy()
    X[FEATURES] = X[FEATURES].fillna(0.0)
    y = df["label"]

    pre = ColumnTransformer(
        transformers=[
            ("num", StandardScaler(), FEATURES),
            ("txt", TfidfVectorizer(max_features=300, ngram_range=(1, 2), token_pattern=r"(?u)\b\w+\b"), "text_summary"),
        ]
    )
    stacker = StackingClassifier(
        estimators=[
            ("rf", RandomForestClassifier(max_depth=6, n_estimators=200, random_state=42)),
            ("gb", GradientBoostingClassifier(n_estimators=120, max_depth=3, random_state=42)),
            ("lr", LogisticRegression(max_iter=1000, random_state=42)),
        ],
        final_estimator=LogisticRegression(max_iter=1000, random_state=42),
        cv=min(5, int(y.value_counts().min())),
    )
    pipe = Pipeline([("features", pre), ("classifier", stacker)])

    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    y_pred = cross_val_predict(pipe, X, y, cv=skf)

    print("\n=== 5-FOLD STRATIFIED CV (Hybrid 18 Static + TF-IDF StackingClassifier) ===")
    print(f"Accuracy:    {accuracy_score(y, y_pred):.4f}")
    print(f"Macro-F1:    {f1_score(y, y_pred, average='macro'):.4f}")
    print(f"Weighted-F1: {f1_score(y, y_pred, average='weighted'):.4f}")
    print(classification_report(y, y_pred, digits=4))
    labels = sorted(y.unique())
    print("Confusion Matrix", labels, ":\n", confusion_matrix(y, y_pred, labels=labels))

    pipe.fit(X, y)
    model_path = PROJECT_ROOT / "backend" / "models" / "quality_model.joblib"
    joblib.dump(pipe, model_path)
    print(f"\nSaved Hybrid StackingClassifier to {model_path}")


if __name__ == "__main__":
    main()
