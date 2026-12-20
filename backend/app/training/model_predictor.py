from pathlib import Path

import joblib

from ..core.config import settings
from .trainer import FEATURES, compute_ratio_features

MODEL_FILENAME = "quality_model.joblib"
MODEL_PATH = settings.models_dir / MODEL_FILENAME


def load_quality_model():
    if not MODEL_PATH.exists():
        return None

    return joblib.load(MODEL_PATH)


def _build_feature_map(metrics: dict) -> dict[str, float]:
    severity = metrics.get("severity_counts", {}) or {}
    category = metrics.get("category_counts", {}) or {}
    meta = metrics.get("repository_metadata") or {}

    base = {
        "severity_critical": float(severity.get("critical", 0)),
        "severity_high": float(severity.get("high", 0)),
        "severity_medium": float(severity.get("medium", 0)),
        "severity_low": float(severity.get("low", 0)),
        "category_bug_risk": float(category.get("bug_risk", 0)),
        "category_maintainability": float(category.get("maintainability", 0)),
        "category_style": float(category.get("style", 0)),
        "category_security": float(category.get("security", 0)),
        "total_files_analyzed": float(metrics.get("total_files_analyzed", 0)),
        "total_findings": float(metrics.get("total_findings", 0)),
        "files_with_issues": float(metrics.get("files_with_issues", 0)),
        "files_with_errors": float(metrics.get("files_with_errors", 0)),
        "issue_density_per_file": float(metrics.get("issue_density_per_file", 0)),
        "findings_count": float(metrics.get("findings_count", metrics.get("total_findings", 0))),
        "issues_text_len": float(metrics.get("issues_text_len", 0)),
        "has_tests": float(bool(metrics.get("has_tests", meta.get("has_tests", False)))),
        "test_file_count": float(metrics.get("test_file_count", meta.get("test_file_count", 0))),
        "has_readme": float(bool(metrics.get("has_readme", meta.get("has_readme", False)))),
        "readme_length": float(metrics.get("readme_length", meta.get("readme_length", 0))),
        "has_docs": float(bool(metrics.get("has_docs", meta.get("has_docs", False)))),
        "has_backend": float(bool(metrics.get("has_backend", meta.get("has_backend", False)))),
        "has_frontend": float(bool(metrics.get("has_frontend", meta.get("has_frontend", False)))),
    }
    base.update(compute_ratio_features(base))
    return base


def _prepare_model_input(model, metrics: dict):
    feat_map = _build_feature_map(metrics)
    excerpts = " ".join(str(e.get("snippet", "")) for e in (metrics.get("code_excerpts") or [])[:3])
    text_summary = f"{str(metrics.get('issues_preview', ''))[:600]} {excerpts[:800]}".strip()

    feature_names = getattr(model, "feature_names_in_", None)
    if feature_names is not None:
        try:
            import pandas as pd

            cols = list(feature_names)
            row = [text_summary if c == "text_summary" else feat_map.get(c, 0.0) for c in cols]
            return pd.DataFrame([row], columns=cols)
        except Exception:
            return [[text_summary if c == "text_summary" else feat_map.get(c, 0.0) for c in feature_names]]
    return [[feat_map.get(c, 0.0) for c in FEATURES]]


def _extract_risk_drivers(feat_map: dict[str, float]) -> list[str]:
    """Identify top telemetry risk drivers explaining the ML prediction."""
    drivers: list[str] = []
    if feat_map.get("severity_critical", 0) > 0:
        drivers.append(f"severity_critical={int(feat_map['severity_critical'])}")
    if feat_map.get("severity_high", 0) > 0:
        drivers.append(f"severity_high={int(feat_map['severity_high'])}")
    if feat_map.get("category_security", 0) > 0:
        drivers.append(f"security_findings={int(feat_map['category_security'])}")
    if feat_map.get("critical_high_ratio", 0) >= 0.2:
        drivers.append(f"critical_high_ratio={feat_map['critical_high_ratio']:.2f}")
    if feat_map.get("issue_density_per_file", 0) >= 2.0:
        drivers.append(f"issue_density_per_file={feat_map['issue_density_per_file']:.2f}")
    if feat_map.get("files_with_issues_ratio", 0) >= 0.5:
        drivers.append(f"files_with_issues_ratio={feat_map['files_with_issues_ratio']:.2f}")
    if feat_map.get("files_with_errors", 0) > 0:
        drivers.append(f"files_with_errors={int(feat_map['files_with_errors'])}")
    if not drivers:
        drivers.append(f"low_issue_density={feat_map.get('issue_density_per_file', 0):.2f}")
    return drivers[:5]


def predict_quality_details(metrics: dict) -> dict | None:
    model = load_quality_model()
    if model is None:
        return None

    feat_map = _build_feature_map(metrics)
    X = _prepare_model_input(model, metrics)
    label = str(model.predict(X)[0])
    probabilities: dict[str, float] = {}
    confidence: float | None = None

    if hasattr(model, "predict_proba"):
        try:
            probs = model.predict_proba(X)[0]
            classes = [str(c) for c in model.classes_]
            probabilities = {cls: round(float(p), 4) for cls, p in zip(classes, probs)}
            confidence = round(float(max(probs)), 4)
        except Exception:
            pass

    return {
        "label": label,
        "confidence": confidence,
        "probabilities": probabilities,
        "risk_drivers": _extract_risk_drivers(feat_map),
    }


def predict_quality_label(metrics: dict) -> str | None:
    details = predict_quality_details(metrics)
    return details["label"] if details else None
