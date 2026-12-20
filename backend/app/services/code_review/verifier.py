"""Evidence verification, deduplication, and project-type classification engine."""

from pathlib import Path
import re

_IMPORT_ERR_RE = re.compile(r"Unable to import ['\"]([A-Za-z0-9_.\-]+)['\"]")


def classify_project_type(metadata: dict, files: list[dict] | None = None) -> str:
    """Classify a repository into a domain category to guide review criteria."""
    has_ml = bool(metadata.get("has_ml_code") or metadata.get("has_ai_code"))
    has_backend = bool(metadata.get("has_backend"))
    has_frontend = bool(metadata.get("has_frontend"))
    has_notebooks = bool(metadata.get("has_novel_structure"))

    if has_ml and has_backend and has_frontend:
        return "full_stack_ai"
    if has_ml or has_notebooks:
        return "ai_ml"
    if has_backend and has_frontend:
        return "full_stack"
    if has_backend:
        return "backend_api"
    if has_frontend:
        return "frontend_web"

    exts = {Path(str(f.get("relative_path") or f.get("file") or "")).suffix.lower() for f in (files or [])}
    if exts & {".kt", ".swift"}:
        return "mobile_app"
    return "general_software"


def _classify_finding_kind(finding: dict) -> str:
    code = str(finding.get("code") or "").upper()
    symbol = str(finding.get("symbol") or "").lower()
    sev = str(finding.get("severity") or "low").lower()
    if code in {"E999", "E0602", "F821"} or symbol in {"syntax-error", "undefined-variable"}:
        return "Confirmed Bug"
    if code.startswith("SEC") or str(finding.get("category") or "") == "security":
        return "Confirmed Vulnerability" if sev in {"critical", "high"} else "Security Hardening Recommendation"
    if code.startswith(("BUG", "ML")):
        return "Potential Functional Risk"
    if code.startswith(("W", "C", "R", "STYL")) or symbol in {
        "redefined-outer-name", "unused-variable", "unused-import",
        "unspecified-encoding", "broad-exception-caught", "no-console",
    }:
        return "Maintainability Warning"
    if sev in {"critical", "high"}:
        return "Confirmed Bug"
    return "Maintainability Warning"


def verify_and_deduplicate_findings(
    findings: list[dict],
    files: list[dict],
    declared_dependencies: list[str] | set[str] | None = None,
) -> tuple[list[dict], dict[str, int]]:
    """Verify findings against scanned source files, attach code evidence, and remove duplicates."""
    declared_norm = {str(d).lower().replace("_", "-") for d in (declared_dependencies or [])}
    lines_by_path: dict[str, list[str]] = {}
    rel_by_path: dict[str, str] = {}
    for fd in files:
        rel = str(fd.get("relative_path") or "")
        full = str(fd.get("file") or "")
        if rel:
            norm_rel = rel.replace("\\", "/")
            if full:
                rel_by_path[full] = norm_rel
                rel_by_path[full.replace("\\", "/")] = norm_rel
            rel_by_path[norm_rel] = norm_rel
        content_lines = str(fd.get("content", "")).splitlines()
        for key in (rel, full):
            if key:
                norm = key.replace("\\", "/")
                lines_by_path[key] = content_lines
                lines_by_path[norm] = content_lines
                lines_by_path[Path(norm).name] = content_lines

    verified: list[dict] = []
    seen_keys: set[tuple[str, int, str]] = set()
    duplicates_removed = 0
    unverified_count = 0
    false_positives_filtered = 0

    for raw in findings:
        f = dict(raw)
        if str(f.get("code") or "") == "E0401" or str(f.get("symbol") or "") == "import-error":
            m = _IMPORT_ERR_RE.search(str(f.get("message") or ""))
            if m:
                pkg = m.group(1).split(".")[0].lower().replace("_", "-")
                if pkg in declared_norm:
                    false_positives_filtered += 1
                    continue
        fpath = str(f.get("file") or "")
        norm_path = fpath.replace("\\", "/")
        if fpath in rel_by_path:
            f["file"] = rel_by_path[fpath]
        elif norm_path in rel_by_path:
            f["file"] = rel_by_path[norm_path]
        else:
            f["file"] = norm_path
        line_num = int(f.get("line") or 0)
        symbol = str(f.get("symbol") or f.get("code") or "issue").lower()

        dedup_key = (Path(norm_path).name.lower(), line_num, symbol)
        if dedup_key in seen_keys:
            duplicates_removed += 1
            continue
        seen_keys.add(dedup_key)

        src_lines = (
            lines_by_path.get(fpath)
            or lines_by_path.get(norm_path)
            or lines_by_path.get(Path(norm_path).name)
        )
        if src_lines is not None and 1 <= line_num <= len(src_lines):
            f["code_evidence"] = src_lines[line_num - 1].strip()[:220]
            f["verification_status"] = _classify_finding_kind(f)
            f["confidence"] = "High"
        else:
            f["verification_status"] = "Needs manual verification"
            f["confidence"] = "Low"
            unverified_count += 1

        verified.append(f)

    stats = {
        "raw_count": len(findings),
        "verified_count": len(verified) - unverified_count,
        "unverified_count": unverified_count,
        "duplicates_removed": duplicates_removed,
        "false_positives_filtered": false_positives_filtered,
    }
    return verified, stats
