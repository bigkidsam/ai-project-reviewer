r"""Collect clean, deduplicated real GitHub repository telemetry for ML training.

Usage:
    .\.venv\Scripts\python.exe backend\scripts\collect_real_repos_dataset.py --limit 12
    .\.venv\Scripts\python.exe backend\scripts\collect_real_repos_dataset.py --from-github --limit 200 --save-to-db
"""

import argparse
import os
import sys
import time
from pathlib import Path

os.environ["USE_EXTERNAL_LLM"] = "false"

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import httpx
import pandas as pd

from backend.app.core.config import settings
from backend.app.services.code_review.github_fetcher import _force_rmtree
from backend.app.services.code_review.reviewer import run_repository_review
from backend.app.services.review_store import save_review_result
from backend.app.training.data_loader import _flatten_metrics
from backend.app.training.trainer import add_ratio_features, train_quality_classifier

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


def fetch_github_repos(limit: int, languages: list[str] | None = None) -> list[str]:
    """Fetch balanced multi-language repository URLs across 4 star-range buckets."""
    langs = languages or ["Python"]
    buckets = ["stars:1000..50000", "stars:100..999", "stars:10..99", "stars:0..9"]
    total_slots = len(langs) * len(buckets)
    per_slot = max(1, (limit + total_slots - 1) // total_slots)
    headers = {"Accept": "application/vnd.github+json"}
    token = os.getenv("GITHUB_TOKEN", "")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    urls: list[str] = []
    for lang in langs:
        for star_q in buckets:
            if len(urls) >= limit:
                break
            slot_count = 0
            page = 1
            while slot_count < per_slot and len(urls) < limit and page <= 3:
                r = httpx.get(
                    "https://api.github.com/search/repositories",
                    params={
                        "q": f"language:{lang} {star_q} fork:false",
                        "per_page": min(100, per_slot - slot_count),
                        "page": page,
                    },
                    headers=headers,
                    timeout=15.0,
                )
                if r.status_code == 403:
                    print(f"GitHub search rate-limited on {lang} {star_q}; waiting 15s...", flush=True)
                    time.sleep(15)
                    continue
                if r.status_code != 200:
                    print(f"GitHub search stopped for {lang} {star_q}: HTTP {r.status_code}", flush=True)
                    break
                items = r.json().get("items") or []
                if not items:
                    break
                for item in items:
                    html_url = item.get("html_url")
                    if html_url and html_url not in urls:
                        urls.append(html_url)
                        slot_count += 1
                        if slot_count >= per_slot or len(urls) >= limit:
                            break
                page += 1
    return urls[:limit]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=12, help="Number of repos to analyze")
    parser.add_argument("--max-files", type=int, default=12, help="Max files analyzed per repo")
    parser.add_argument("--save-to-db", action="store_true", help="Also persist reviews to reviewer.db")
    parser.add_argument("--from-github", action="store_true", help="Fetch balanced repos via GitHub Search API")
    parser.add_argument(
        "--languages",
        type=str,
        default="Python",
        help="Comma-separated GitHub languages (e.g. JavaScript,TypeScript,Java,Go,C++)",
    )
    args = parser.parse_args()

    langs = [l.strip() for l in args.languages.split(",") if l.strip()]
    repos = fetch_github_repos(args.limit, languages=langs) if args.from_github else CURATED_REPOS[: max(1, args.limit)]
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
        finally:
            repo_dir = settings.temp_repos_dir / url.rstrip("/").split("/")[-1].removesuffix(".git")
            _force_rmtree(repo_dir)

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
        print(
            "Retrained quality_model.joblib | samples:",
            res["sample_count"],
            "test_acc:",
            round(res["classification_report"]["accuracy"], 4),
        )


if __name__ == "__main__":
    main()
