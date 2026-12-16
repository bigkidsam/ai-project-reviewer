r"""Collect clean, deduplicated real GitHub repository telemetry for ML training.

Usage:
    .\.venv\Scripts\python.exe backend\scripts\collect_real_repos_dataset.py --limit 12
"""

import argparse
import os
import sys
from pathlib import Path

os.environ["USE_EXTERNAL_LLM"] = "false"

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
from sklearn.model_selection import StratifiedKFold, cross_val_score

from backend.app.services.code_review.reviewer import run_repository_review
from backend.app.services.review_store import save_review_result
from backend.app.training.data_loader import _flatten_metrics
from backend.app.training.trainer import FEATURES, add_ratio_features, train_quality_classifier

CURATED_REPOS = [
    # Clean / well-maintained small-to-medium Python & JS libraries
    "https://github.com/pallets/click",
    "https://github.com/pallets/itsdangerous",
    "https://github.com/encode/httpx",
    "https://github.com/tiangolo/fastapi",
    "https://github.com/pydantic/pydantic",
    "https://github.com/psf/requests",
    "https://github.com/dateutil/dateutil",
    "https://github.com/pytest-dev/pytest",
    "https://github.com/expressjs/express",
    "https://github.com/lodash/lodash",
    "https://github.com/axios/axios",
    "https://github.com/chalk/chalk",
    # Diverse community & application repos
    "https://github.com/bigkidsam/Diamond_Price_Prediction",
    "https://github.com/bigkidsam/virtual-chemistry-lab-1",
    "https://github.com/shivamgupta951/Resume-IQ",
    "https://github.com/shivamgupta951/YemmyChats",
    "https://github.com/Shaswatchandrayan/Kart-Shelly",
    "https://github.com/numpy/numpy",
    "https://github.com/django/django",
    "https://github.com/scikit-learn/scikit-learn",
]


def _assign_clean_label(weighted_total: float | None, quality_score: float) -> str:
    """Assign non-overlapping quality tier using weighted_total (or quality_score)."""
    score = float(weighted_total if weighted_total is not None else quality_score)
    if score >= 80.0:
        return "excellent"
    if score >= 60.0:
        return "good"
    if score >= 40.0:
        return "moderate"
    return "poor"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=12, help="Number of curated repos to analyze")
    parser.add_argument("--max-files", type=int, default=12, help="Max files analyzed per repo")
    parser.add_argument("--save-to-db", action="store_true", help="Also persist reviews to reviewer.db")
    args = parser.parse_args()

    repos = CURATED_REPOS[: max(1, args.limit)]
    rows: list[dict] = []

    for idx, url in enumerate(repos, start=1):
        print(f"[{idx}/{len(repos)}] Analyzing {url} ...", flush=True)
        try:
            review = run_repository_review(url, max_files=args.max_files)
            if args.save_to_db:
                save_review_result(review)
            m = review.get("metrics") or {}
            sc = review.get("scorecard") or {}
            flat = _flatten_metrics(m)
            flat["repo_url"] = url
            flat["weighted_total"] = sc.get("weighted_total")
            flat["label"] = _assign_clean_label(sc.get("weighted_total"), m.get("quality_score", 0))
            rows.append(flat)
            print(
                f"    -> files={flat.get('total_files_analyzed')} findings={flat.get('total_findings')} "
                f"score={flat.get('quality_score')} weighted={flat.get('weighted_total')} label={flat['label']}",
                flush=True,
            )
        except Exception as exc:
            print(f"    -> SKIPPED ({exc})", flush=True)

    if not rows:
        print("No repositories succeeded.")
        return

    df = add_ratio_features(pd.DataFrame(rows).drop_duplicates(subset=["repo_url"]))
    out_csv = PROJECT_ROOT / "backend" / "review_results" / "real_repos_benchmark.csv"
    df.to_csv(out_csv, index=False)
    print(f"\nSaved {len(df)} clean real-repo records to {out_csv}")
    print("Class distribution:\n", df["label"].value_counts())

    if len(df) >= 10 and df["label"].value_counts().min() >= 2:
        res = train_quality_classifier(
            PROJECT_ROOT / "backend" / "review_results",
            PROJECT_ROOT / "backend" / "models" / "quality_model.joblib",
        )
        print("Retrained quality_model.joblib | samples:", res["sample_count"], "test_acc:", round(res["classification_report"]["accuracy"], 4))


if __name__ == "__main__":
    main()
