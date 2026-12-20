import ast
from .ai_reviewer import generate_ai_review
from .fix_suggester import generate_fix_suggestions
from .github_fetcher import cleanup_repo_dir, fetch_repository_bundle
from .metrics import calculate_metrics
from ..scoring import calculate_scorecard
from .static_analysis import analyze_code_file, analyze_python_file
from .verifier import classify_project_type, verify_and_deduplicate_findings
from ...models.review import ReviewResponse
from ...training.model_predictor import predict_quality_details, predict_quality_label

SUPPORTED_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx",
    ".html", ".css", ".json", ".yaml", ".yml",
    ".go", ".java", ".rs", ".cpp", ".cc", ".c", ".h", ".hpp",
    ".cs", ".rb", ".php", ".kt", ".swift", ".sql", ".md",
}


def _is_analyzable_file(file_path: str) -> bool:
    path_lower = file_path.lower()
    if any(ignore in path_lower for ignore in ["node_modules/", "dist/", "build/", "vendor/", ".git/", "package-lock.json"]):
        return False
    return any(path_lower.endswith(ext) for ext in SUPPORTED_EXTENSIONS)


def _dump_review_response(review_data: dict[str, object]) -> dict[str, object]:
    response = ReviewResponse(**review_data)
    if hasattr(response, "model_dump"):
        return response.model_dump()
    return response.dict()


def _enclosing_function_bounds(lines: list[str], target_line: int, fpath: str) -> tuple[int, int] | None:
    """Return (start_line, end_line) of the enclosing Python function so snippets never cut mid-function."""
    if not fpath.lower().endswith(".py"):
        return None
    try:
        tree = ast.parse("\n".join(lines))
    except SyntaxError:
        return None
    best: tuple[int, int] | None = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end_ln = getattr(node, "end_lineno", None) or node.lineno
            if node.lineno <= target_line <= end_ln:
                if best is None or (end_ln - node.lineno) < (best[1] - best[0]):
                    best = (node.lineno, min(end_ln, node.lineno + 39))
    return best


def _extract_code_excerpts(
    files: list[dict[str, object]],
    findings: list[dict[str, object]],
    max_excerpts: int = 12,
    context_lines: int = 8,
) -> list[dict[str, object]]:
    """Extract complete function or context-window snippets around the highest-severity findings."""
    sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    prioritized = sorted(
        findings,
        key=lambda f: sev_rank.get(str(f.get("severity", "low")).lower(), 4),
    )

    content_by_path: dict[str, list[str]] = {}
    for fd in files:
        content = str(fd.get("content", "")).splitlines()
        for key in (str(fd.get("relative_path") or ""), str(fd.get("file") or "")):
            if key:
                content_by_path[key] = content
                content_by_path[key.replace("\\", "/")] = content

    excerpts: list[dict[str, object]] = []
    seen: set[tuple[str, int]] = set()
    for f in prioritized:
        if len(excerpts) >= max_excerpts:
            break
        fpath = str(f.get("file") or "")
        line = int(f.get("line") or 1)
        if not fpath or (fpath, line) in seen:
            continue
        lines = content_by_path.get(fpath) or content_by_path.get(fpath.replace("\\", "/"))
        if not lines:
            continue
        seen.add((fpath, line))
        bounds = _enclosing_function_bounds(lines, line, fpath)
        if bounds is not None:
            start, end = bounds
        else:
            start = max(1, line - context_lines)
            end = min(len(lines), line + context_lines)
        snippet = "\n".join(f"{ln}: {lines[ln - 1]}" for ln in range(start, end + 1))
        excerpts.append({
            "file": fpath,
            "line": line,
            "severity": str(f.get("severity", "low")),
            "code": str(f.get("code") or f.get("tool") or ""),
            "snippet": snippet,
        })
    return excerpts


def _extract_rag_chunks(
    files: list[dict[str, object]],
    max_chunks: int = 60,
    chunk_lines: int = 60,
) -> list[dict[str, str]]:
    """Index full code files into line-numbered chunks for grounded RAG Q&A."""
    priority_terms = ("api", "auth", "security", "review", "upload", "main", "app", "config", "model", "service", "route")

    def _rank(fd: dict[str, object]) -> tuple[int, int]:
        rel = str(fd.get("relative_path") or fd.get("file") or "").lower()
        is_prio = 0 if any(t in rel for t in priority_terms) else 1
        return (is_prio, len(rel))

    chunks: list[dict[str, str]] = []
    for fd in sorted(files, key=_rank):
        if len(chunks) >= max_chunks:
            break
        rel = str(fd.get("relative_path") or fd.get("file") or "").replace("\\", "/")
        if not rel or not _is_analyzable_file(rel):
            continue
        lines = str(fd.get("content", "")).splitlines()
        if not lines:
            continue
        for start in range(0, len(lines), chunk_lines):
            if len(chunks) >= max_chunks:
                break
            window = lines[start : start + chunk_lines]
            numbered = "\n".join(f"{start + i + 1}: {ln}" for i, ln in enumerate(window))[:1500]
            chunks.append({"file": rel, "content": numbered})
    return chunks


def _attach_ml_and_context(
    metrics: dict[str, object],
    files: list[dict[str, object]],
    findings: list[dict[str, object]],
) -> str | None:
    details = predict_quality_details(metrics)
    predicted_label = details["label"] if details else predict_quality_label(metrics)
    if predicted_label:
        metrics["predicted_quality_label"] = predicted_label
    if details and details.get("probabilities"):
        metrics["model_probabilities"] = details["probabilities"]
        metrics["model_confidence"] = details["confidence"]
    if details and details.get("risk_drivers"):
        metrics["ml_risk_drivers"] = details["risk_drivers"]
    excerpts = _extract_code_excerpts(files, findings)
    if excerpts:
        metrics["code_excerpts"] = excerpts
    rag_chunks = _extract_rag_chunks(files)
    if rag_chunks:
        metrics["rag_chunks"] = rag_chunks
    return predicted_label


def run_repository_review(repo_url: str, max_files: int = 10) -> dict[str, object]:
    repository = fetch_repository_bundle(repo_url)
    repo_local_path = (repository.get("metadata") or {}).get("path") if isinstance(repository.get("metadata"), dict) else None
    try:
        return _execute_repository_review(repository=repository, repo_url=repo_url, max_files=max_files)
    finally:
        cleanup_repo_dir(repo_local_path)


def _execute_repository_review(repository: dict[str, object], repo_url: str, max_files: int = 10) -> dict[str, object]:
    files = repository["files"]
    repository_metadata = repository["metadata"]
    results = []
    analyzed_files = []
    skipped_files = 0

    for file_data in files:
        if len(results) >= max_files:
            break

        file_name = str(file_data.get("file", ""))
        if not _is_analyzable_file(file_name):
            skipped_files += 1
            continue

        result = analyze_code_file(
            file_content=str(file_data.get("content", "")),
            file_path=file_name,
        )
        results.append(result)
        analyzed_files.append(str(file_data.get("relative_path") or file_name))

    metrics = calculate_metrics(results)
    metrics["total_code_files_fetched"] = len(files)
    metrics["skipped_files_before_limit"] = skipped_files

    project_type = classify_project_type(repository_metadata, files)
    repository_metadata["project_type"] = project_type
    metrics["review_coverage"] = {
        "project_type": project_type,
        "total_code_files_fetched": len(files),
        "total_files_analyzed": len(analyzed_files),
        "skipped_or_unscanned": max(0, len(files) - len(analyzed_files)),
    }

    issues = "\n".join(str(result.get("issues", "")) for result in results)
    raw_findings = [
        finding
        for result in results
        for finding in result.get("findings", [])
    ]
    findings, verification_stats = verify_and_deduplicate_findings(
        raw_findings,
        files,
        declared_dependencies=repository_metadata.get("declared_dependencies"),
    )
    metrics["verification_stats"] = verification_stats

    metrics["findings_count"] = len(findings)
    metrics["issues_text_len"] = len(issues)

    # Generate ML Quality Model Prediction + Risk Drivers + Code Excerpts
    predicted_label = _attach_ml_and_context(metrics, files, findings)

    ai_review = generate_ai_review(
        metrics=metrics,
        issues_text=issues,
        findings=findings,
        repository_metadata=repository_metadata,
    )
    
    fix_suggestions = generate_fix_suggestions(findings)
    scorecard = calculate_scorecard(metrics, repository_metadata, findings)

    if predicted_label:
        scorecard["predicted_quality_label"] = predicted_label

    review_data = {
        "repo_url": repo_url,
        "analyzed_files": analyzed_files,
        "repository_metadata": repository_metadata,
        "metrics": metrics,
        "findings": findings,
        "fix_suggestions": fix_suggestions,
        "issues": issues,
        "ai_review": ai_review,
        "scorecard": scorecard,
    }

    return _dump_review_response(review_data)


def run_bundle_review(bundle: dict[str, object], max_files: int = 10) -> dict[str, object]:
    """Run review pipeline on a pre-built bundle.

    `bundle` should be a dict with `metadata` and `files` keys.
    Runs tools to extract metrics, then uses model to predict quality.
    """
    files = bundle.get("files", [])
    repository_metadata = bundle.get("metadata", {})
    results = []
    analyzed_files = []
    skipped_files = 0

    for file_data in files:
        if len(results) >= max_files:
            break

        file_name = str(file_data.get("file", ""))
        if not _is_analyzable_file(file_name):
            skipped_files += 1
            continue

        result = analyze_code_file(
            file_content=str(file_data.get("content", "")),
            file_path=file_name,
        )
        results.append(result)
        analyzed_files.append(str(file_data.get("relative_path") or file_name))


    metrics = calculate_metrics(results)
    metrics["total_code_files_fetched"] = len(files)
    metrics["skipped_files_before_limit"] = skipped_files

    project_type = classify_project_type(repository_metadata, files)
    repository_metadata["project_type"] = project_type
    metrics["review_coverage"] = {
        "project_type": project_type,
        "total_code_files_fetched": len(files),
        "total_files_analyzed": len(analyzed_files),
        "skipped_or_unscanned": max(0, len(files) - len(analyzed_files)),
    }

    issues = "\n".join(str(result.get("issues", "")) for result in results)
    raw_findings = [
        finding
        for result in results
        for finding in result.get("findings", [])
    ]
    findings, verification_stats = verify_and_deduplicate_findings(
        raw_findings,
        files,
        declared_dependencies=repository_metadata.get("declared_dependencies"),
    )
    metrics["verification_stats"] = verification_stats

    metrics["findings_count"] = len(findings)
    metrics["issues_text_len"] = len(issues)

    # Generate ML Quality Model Prediction + Risk Drivers + Code Excerpts
    predicted_label = _attach_ml_and_context(metrics, files, findings)

    ai_review = generate_ai_review(
        metrics=metrics,
        issues_text=issues,
        findings=findings,
        repository_metadata=repository_metadata,
    )
    
    fix_suggestions = generate_fix_suggestions(findings)
    scorecard = calculate_scorecard(metrics, repository_metadata, findings)

    if predicted_label:
        scorecard["predicted_quality_label"] = predicted_label

    review_data = {
        "repo_url": repository_metadata.get("path", "local-bundle"),
        "analyzed_files": analyzed_files,
        "repository_metadata": repository_metadata,
        "metrics": metrics,
        "findings": findings,
        "fix_suggestions": fix_suggestions,
        "issues": issues,
        "ai_review": ai_review,
        "scorecard": scorecard,
    }

    return _dump_review_response(review_data)

