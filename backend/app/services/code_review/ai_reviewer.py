import json
import logging
import time
from pathlib import Path

from ...core.config import settings
from ...training.model_predictor import predict_quality_label

logger = logging.getLogger(__name__)


MAX_ISSUES_CHARS = 6000
MAX_FINDINGS = 20


def _quality_label(score: int | float) -> str:
    if score >= 85:
        return "excellent"
    if score >= 65:
        return "good"
    if score >= 40:
        return "moderate"
    return "poor"


def _top_findings(findings: list[dict], limit: int = 5) -> str:
    if not findings:
        return "No structured findings were detected."

    lines = []

    for finding in findings[:limit]:
        file_name = finding.get("file", "unknown")
        line = finding.get("line", "?")
        severity = str(finding.get("severity", "low")).upper()
        message = finding.get("message", "No message")
        symbol = finding.get("symbol", "unknown")
        lines.append(f"- {severity}: {file_name}:{line} [{symbol}] {message}")

    return "\n".join(lines)


def _safe_json(data: object) -> str:
    return json.dumps(data, indent=2, sort_keys=True, default=str)


def _build_ml_diagnosis(metrics: dict, model_prediction: str | None) -> dict:
    """Build structured ML diagnosis payload connecting the StackingClassifier to GenAI."""
    label = str(metrics.get("predicted_quality_label") or model_prediction or "unknown")
    confidence = metrics.get("model_confidence")
    return {
        "predicted_label": label,
        "confidence": confidence,
        "probabilities": metrics.get("model_probabilities") or {},
        "top_risk_drivers": metrics.get("ml_risk_drivers") or [],
    }


def _select_mode_instruction(ml_diagnosis: dict) -> str:
    """Select GenAI prompt mode based on ML prediction and confidence."""
    label = str(ml_diagnosis.get("predicted_label", "")).lower()
    conf = ml_diagnosis.get("confidence")
    if label in {"poor", "moderate"}:
        mode = (
            "MODE: TRIAGE & SECURITY HARDENING — Prioritize critical/high defects, "
            "security risks, and step-by-step stabilization before style advice."
        )
    elif label in {"good", "excellent"}:
        mode = (
            "MODE: ARCHITECTURE & POLISH — Focus on modularity, edge-case testing, "
            "performance, and CI/CD maintainability."
        )
    else:
        mode = "MODE: BALANCED TECHNICAL AUDIT — Ground all advice in the static findings."

    if conf is not None and float(conf) < 0.55:
        mode += (
            f" Note: ML confidence is borderline ({float(conf)*100:.1f}%); "
            "explain trade-offs between the top predicted tiers."
        )
    return mode


_SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _prioritize_findings(findings: list[dict]) -> list[dict]:
    return sorted(
        findings,
        key=lambda f: (
            0 if str(f.get("tool", "")) == "ast-security" else 1,
            _SEV_RANK.get(str(f.get("severity", "low")).lower(), 4),
        ),
    )


def _build_llm_prompt(
    metrics: dict,
    issues_text: str,
    findings: list[dict],
    repository_metadata: dict,
    model_prediction: str | None,
) -> str:
    repo_name = repository_metadata.get("name", "repository")
    ml_diagnosis = _build_ml_diagnosis(metrics, model_prediction)
    mode_instruction = _select_mode_instruction(ml_diagnosis)
    prompt_payload = {
        "repository": repository_metadata,
        "ml_diagnosis": ml_diagnosis,
        "metrics": {k: v for k, v in metrics.items() if k not in {"code_excerpts", "rag_chunks"}},
        "code_excerpts": (metrics.get("code_excerpts") or [])[:10],
        "top_findings": _prioritize_findings(findings)[:MAX_FINDINGS],
        "analyzer_output_preview": issues_text[:MAX_ISSUES_CHARS],
    }

    return f"""You are a principal software engineer and security reviewer auditing the uploaded technical project "{repo_name}".
{mode_instruction}

STRICT GROUNDING RULES:
- Cite ONLY files, line numbers, rule codes, code snippets, and metrics present in the JSON input below.
- Never invent non-existent files, dependencies, CVEs, or line numbers.
- Prioritize Critical/High security and bug-risk defects before style/lint items.

Return the technical review in this exact structure:

AI REVIEW SUMMARY

1. EXECUTIVE VERDICT & ARCHITECTURE FIT:
(Summarize overall health, detected stack, ML prediction, and structural gaps such as missing tests/docs.)

2. CRITICAL & HIGH-PRIORITY RISKS (WITH FILE:LINE):
(List the highest-impact issues with exact file:line citations and root causes.)

3. RECOMMENDED FIX ORDER (STEP-BY-STEP):
(Numbered remediation sequence ordered by risk reduction.)

4. SECURITY & RELIABILITY HARDENING:
(Actionable security, error-handling, and input-validation improvements.)

5. PROJECTED IMPROVEMENT & BENEFITS:
(Explain which 2-3 fixes will boost the score most and the concrete benefits: security, maintainability, production/hiring readiness.)

5. TESTING & MAINTAINABILITY PLAN:
(Concrete unit/integration tests and complexity-reduction steps.)

Grounded Telemetry Input:
{_safe_json(prompt_payload)}
"""


def _generate_gemini_review(
    prompt: str,
    api_key: str,
    model: str,
) -> str | None:
    try:
        from google import genai
    except ImportError:
        return None
    # Attempt the generation with retries/backoff for transient failures
    max_attempts = 3
    delay = 1
    for attempt in range(1, max_attempts + 1):
        try:
            client = (
                genai.Client(vertexai=True, api_key=api_key)
                if api_key.startswith("AQ.")
                else genai.Client(api_key=api_key)
            )
            response = client.models.generate_content(
                model=model,
                contents=prompt,
            )
            text = getattr(response, "text", None)
            if text:
                return str(text).strip()
            # If no text returned, treat as transient and retry
            raise RuntimeError("Empty response from LLM")
        except Exception as exc:
            logger.warning("Gemini request failed (attempt %d/%d): %s", attempt, max_attempts, exc)
            if attempt == max_attempts:
                return None
            time.sleep(delay)
            delay *= 2


def _generate_local_llm_review(
    prompt: str,
    url: str,
    model: str,
) -> str | None:
    """Query a local Ollama/OpenAI-compatible generative model with fast failover."""
    try:
        import httpx

        with httpx.Client(
            trust_env=False,
            timeout=httpx.Timeout(connect=2.0, read=120.0, write=5.0, pool=2.0),
        ) as client:
            resp = client.post(
                url,
                json={
                    "model": model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {"num_predict": 350, "num_ctx": 2048, "temperature": 0.2},
                },
            )
        if resp.status_code == 200:
            data = resp.json()
            text = data.get("response") or (
                (data.get("choices") or [{}])[0].get("message", {}).get("content")
            )
            if text:
                return str(text).strip()
    except Exception:
        return None
    return None


def _post_openai_compatible_chat(
    endpoint: str,
    api_key: str,
    model: str,
    prompt: str,
    provider_name: str,
) -> str | None:
    """Query an OpenAI-compatible chat completions endpoint."""
    try:
        import httpx

        resp = httpx.post(
            endpoint,
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 1800,
                "temperature": 0.2,
            },
            timeout=httpx.Timeout(connect=5.0, read=30.0, write=5.0, pool=2.0),
        )
        if resp.status_code == 200:
            data = resp.json()
            text = (data.get("choices") or [{}])[0].get("message", {}).get("content")
            if text:
                return str(text).strip()
        logger.warning("%s request failed: status=%s body=%s", provider_name, resp.status_code, resp.text[:300])
    except Exception as exc:
        logger.warning("%s request error: %s", provider_name, exc)
        return None
    return None


def _generate_huggingface_review(
    prompt: str,
    api_token: str,
    model: str,
) -> str | None:
    """Query HuggingFace Inference Router (OpenAI-compatible chat completions)."""
    return _post_openai_compatible_chat(
        endpoint="https://router.huggingface.co/v1/chat/completions",
        api_key=api_token,
        model=model,
        prompt=prompt,
        provider_name="HuggingFace",
    )


def _list_groq_models(api_key: str) -> list[str]:
    """Fetch available chat model IDs from Groq for automatic fallback."""
    try:
        import httpx

        resp = httpx.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=2.0),
        )
        if resp.status_code != 200:
            return []
        ids = [str(m.get("id", "")) for m in (resp.json().get("data") or []) if m.get("id")]
        # Filter out audio/guard/moderation models
        skip_terms = ("whisper", "guard", "tts", "orpheus", "safeguard")
        return [mid for mid in ids if not any(t in mid.lower() for t in skip_terms)]
    except Exception:
        return []


def _generate_groq_review(
    prompt: str,
    api_key: str,
    model: str,
) -> str | None:
    """Query Groq OpenAI-compatible chat completions endpoint with model fallback."""
    candidates = [model, "openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b", "llama-3.1-8b-instant"]
    tried: set[str] = set()
    for candidate in candidates:
        if not candidate or candidate in tried:
            continue
        tried.add(candidate)
        res = _post_openai_compatible_chat(
            endpoint="https://api.groq.com/openai/v1/chat/completions",
            api_key=api_key,
            model=candidate,
            prompt=prompt,
            provider_name="Groq",
        )
        if res:
            return res

    for candidate in _list_groq_models(api_key):
        if candidate in tried:
            continue
        tried.add(candidate)
        res = _post_openai_compatible_chat(
            endpoint="https://api.groq.com/openai/v1/chat/completions",
            api_key=api_key,
            model=candidate,
            prompt=prompt,
            provider_name="Groq",
        )
        if res:
            return res
    return None


def _generate_rule_based_review(
    metrics: dict,
    issues_text: str,
    findings: list[dict],
    repository_metadata: dict,
) -> str:
    total_files = metrics.get("total_files_analyzed", 0)
    files_with_issues = metrics.get("files_with_issues", 0)
    quality_score = metrics.get("quality_score", 0)
    quality = _quality_label(float(quality_score))
    repo_name = repository_metadata.get("name", "repository")
    sev = metrics.get("severity_counts", {}) or {}
    cat = metrics.get("category_counts", {}) or {}

    if quality in {"excellent", "good"}:
        suggestion = (
            "The scanned files look healthy. Prioritize the remaining low/medium lint items "
            "and maintain automated CI test coverage."
        )
    elif quality == "moderate":
        suggestion = (
            "The repository is functional, but accumulated warnings and complexity hotspots "
            "should be triaged before scaling."
        )
    else:
        suggestion = (
            "The repository needs focused cleanup. Resolve critical/high security and bug-risk "
            "findings first, then refactor high-complexity modules and add regression tests."
        )

    # Prioritized fix order by severity and category
    fix_order = []
    if sev.get("critical", 0) or cat.get("security", 0):
        fix_order.append(
            f"1. Security & Critical ({sev.get('critical', 0)} critical, {cat.get('security', 0)} security): "
            "Audit unsafe calls, hardcoded secrets, and syntax errors immediately."
        )
    if sev.get("high", 0) or cat.get("bug_risk", 0):
        fix_order.append(
            f"{len(fix_order) + 1}. High-Severity & Bug Risk ({sev.get('high', 0)} high, {cat.get('bug_risk', 0)} bug_risk): "
            "Fix runtime exceptions, missing timeouts, and error-prone control flow."
        )
    if sev.get("medium", 0) or cat.get("maintainability", 0):
        fix_order.append(
            f"{len(fix_order) + 1}. Maintainability ({cat.get('maintainability', 0)} maintainability): "
            "Decompose complex functions and remove dead imports/variables."
        )
    if not fix_order:
        fix_order.append("1. No blocking defects detected; keep style and test checks automated in CI.")

    test_note = (
        f"Detected {repository_metadata.get('test_file_count', 0)} test file(s). "
        + (
            "Add unit and integration tests for core modules."
            if not repository_metadata.get("has_tests")
            else "Expand regression tests around files with the highest finding density."
        )
    )

    return f"""AI REVIEW SUMMARY

Repository: {repo_name}
Repository Quality: {quality.upper()} (Score: {quality_score}/100)

Files analyzed: {total_files} | Files with issues: {files_with_issues} | Total findings: {metrics.get("total_findings", 0)}
Severity Breakdown: {sev.get("critical", 0)} critical, {sev.get("high", 0)} high, {sev.get("medium", 0)} medium, {sev.get("low", 0)} low

Recommended Fix Order:
{chr(10).join(fix_order)}

Testing Recommendations:
{test_note}

Suggestion:
{suggestion}

Top Detected Findings:
{_top_findings(findings)}

Analyzer Output Preview:
{issues_text[:1500] or "No analyzer output."}"""


def generate_ai_review(
    metrics: dict,
    issues_text: str,
    findings: list[dict] | None = None,
    repository_metadata: dict | None = None,
) -> str:
    """Generate a review summary preferring local ML + local LLM, then Gemini, then offline synthesizer."""
    findings = findings or []
    repository_metadata = repository_metadata or {}

    quality_label = predict_quality_label(metrics)
    fallback_summary = _generate_rule_based_review(
        metrics=metrics,
        issues_text=issues_text,
        findings=findings,
        repository_metadata=repository_metadata,
    )

    prompt = _build_llm_prompt(
        metrics=metrics,
        issues_text=issues_text,
        findings=findings,
        repository_metadata=repository_metadata,
        model_prediction=quality_label,
    )

    if settings.use_local_llm and settings.local_llm_url:
        local_review = _generate_local_llm_review(
            prompt=prompt,
            url=settings.local_llm_url,
            model=settings.local_llm_model,
        )
        if local_review:
            metrics["ai_engine"] = f"Local LLM ({settings.local_llm_model})"
            if quality_label:
                return local_review + f"\n\nLOCAL MODEL PREDICTION: repository quality appears to be {quality_label.upper()}."
            return local_review

    if settings.use_external_llm and settings.groq_api_key:
        groq_review = _generate_groq_review(
            prompt=prompt,
            api_key=settings.groq_api_key,
            model=settings.groq_model,
        )
        if groq_review:
            metrics["ai_engine"] = f"Groq ({settings.groq_model})"
            if quality_label:
                return (
                    groq_review
                    + f"\n\nLOCAL MODEL PREDICTION: repository quality appears to be {quality_label.upper()}."
                )
            return groq_review

    if settings.use_external_llm and settings.hf_api_token:
        hf_review = _generate_huggingface_review(
            prompt=prompt,
            api_token=settings.hf_api_token,
            model=settings.hf_model,
        )
        if hf_review:
            metrics["ai_engine"] = f"HuggingFace ({settings.hf_model})"
            if quality_label:
                return (
                    hf_review
                    + f"\n\nLOCAL MODEL PREDICTION: repository quality appears to be {quality_label.upper()}."
                )
            return hf_review

    if settings.use_external_llm and settings.gemini_api_key:
        llm_review = _generate_gemini_review(
            prompt=prompt,
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
        )
        if llm_review:
            metrics["ai_engine"] = f"Cloud LLM ({settings.gemini_model})"
            if quality_label:
                return (
                    llm_review
                    + f"\n\nLOCAL MODEL PREDICTION: repository quality appears to be {quality_label.upper()}."
                )
            return llm_review

    metrics["ai_engine"] = "Local Hybrid Synthesizer (ML + Rules)"
    if quality_label:
        return (
            fallback_summary
            + f"\n\nLOCAL MODEL PREDICTION: repository quality appears to be {quality_label.upper()}."
        )

    return fallback_summary


def _qa_testing_plan(repo_name: str, meta: dict, cats: dict, findings: list, files: list) -> str:
    t_count = meta.get("test_file_count", 0)
    high_files = sorted({str(f.get("file", "")) for f in findings if f.get("severity") in {"critical", "high"}})[:5]
    targets = ", ".join(high_files) if high_files else (", ".join(files[:4]) or "core modules")
    score = (cats.get("testing") or {}).get("score", "—")
    return (
        f"Testing Plan for {repo_name}:\n"
        f"- Current test files detected: {t_count} (Testing category score: {score}/100).\n"
        f"- Priority modules to test first: {targets}.\n"
        f"- Recommended suite: (1) unit tests for edge cases and exception paths, (2) input validation/security tests, and (3) end-to-end integration tests."
    )


def _qa_score_plan(repo_name: str, m: dict, sc: dict, cats: dict, findings: list) -> str:
    weakest = sorted(
        [(k, (v or {}).get("score", 100), (v or {}).get("weight", 0)) for k, v in cats.items()],
        key=lambda x: x[1],
    )[:3]
    weak_lines = "\n".join(f"- {k.replace('_', ' ').title()}: {s}/100 (weight {w}%)" for k, s, w in weakest)
    sec_findings = [f for f in findings if f.get("category") == "security" or f.get("severity") in {"critical", "high"}][:5]
    sec_lines = "\n".join(
        f"- [{str(f.get('severity', 'low')).upper()}] {f.get('file', '?')}:{f.get('line', '?')} — {f.get('message', '')}"
        for f in sec_findings
    ) or "- No critical/high security findings detected."
    total = sc.get("weighted_total", m.get("quality_score", "—"))
    return (
        f"Score & Architecture Improvement Plan for {repo_name} (Current Weighted Total: {total}/100):\n\n"
        f"Lowest-Scoring Categories:\n{weak_lines or '- N/A'}\n\n"
        f"Priority Security / High-Risk Findings:\n{sec_lines}"
    )


def _qa_overview(repo_name: str, m: dict, sc: dict, meta: dict, findings: list, files: list) -> str:
    drivers = ", ".join(m.get("ml_risk_drivers") or []) or "none flagged"
    strengths = (
        ("Has tests; " if meta.get("has_tests") else "")
        + ("Has documentation; " if meta.get("has_docs") or meta.get("has_readme") else "")
        + ("Backend+Frontend stack" if meta.get("has_backend") and meta.get("has_frontend") else "Modular codebase")
    )
    return (
        f"Project Overview for {repo_name}:\n"
        f"- Files Analyzed: {m.get('total_files_analyzed', len(files))} | Total Findings: {m.get('total_findings', len(findings))}\n"
        f"- Quality Score: {m.get('quality_score', '—')}/100 | Weighted Scorecard: {sc.get('weighted_total', '—')}/100\n"
        f"- Local ML Prediction: {str(m.get('predicted_quality_label') or 'N/A').upper()} (Drivers: {drivers})\n"
        f"- Strengths: {strengths}.\n"
        f"- Weaknesses to address: {_top_findings(findings, limit=3)}"
    )


def _offline_grounded_qa(review_data: dict, question: str) -> str:
    """Answer follow-up questions deterministically using actual review telemetry."""
    q = question.lower()
    m = review_data.get("metrics") or {}
    sc = review_data.get("scorecard") or {}
    cats = sc.get("categories") or {}
    findings = review_data.get("findings") or []
    files = review_data.get("analyzed_files") or []
    meta = review_data.get("repository_metadata") or {}
    repo_name = meta.get("name") or review_data.get("repo_url") or "this project"

    if any(k in q for k in ("test", "unit", "coverage", "pytest")):
        return _qa_testing_plan(repo_name, meta, cats, findings, files)
    if any(k in q for k in ("score", "improve", "architecture", "security", "hardening")):
        return _qa_score_plan(repo_name, m, sc, cats, findings)
    if any(k in q for k in ("viva", "interview", "summary", "strength", "weakness")):
        return _qa_overview(repo_name, m, sc, meta, findings, files)

    top = sorted(
        findings,
        key=lambda f: {"critical": 0, "high": 1, "medium": 2, "low": 3}.get(str(f.get("severity", "low")).lower(), 4),
    )[:6]
    if not top:
        return f"No static defects were detected across the {len(files)} analyzed files of {repo_name} (Quality Score: {m.get('quality_score', '—')}/100)."

    lines = "\n".join(
        f"- [{str(f.get('severity', 'low')).upper()}] {f.get('file', '?')}:{f.get('line', '?')} ({f.get('code') or f.get('tool') or 'rule'}) — {f.get('message', '')}"
        for f in top
    )
    return f"Top Grounded Findings for {repo_name}:\n{lines}"


def _verify_ai_response(answer: str, analyzed_files: list[str]) -> tuple[bool, list[str]]:
    """Verify Python code blocks with ast.parse() and check cited file paths."""
    import ast
    import re

    notes: list[str] = []
    ok = True

    # 1. Validate fenced Python code blocks
    py_blocks = re.findall(r"```python\s*\n(.*?)```", answer, flags=re.S | re.I)
    for idx, block in enumerate(py_blocks, start=1):
        try:
            ast.parse(block)
        except SyntaxError as exc:
            ok = False
            notes.append(f"Python snippet #{idx} syntax warning: {exc.msg} (line {exc.lineno})")

    # 2. Check cited source filenames against analyzed_files
    if analyzed_files:
        known = {f.replace("\\", "/").split("/")[-1] for f in analyzed_files} | set(analyzed_files)
        cited = set(re.findall(r"\b([\w./-]+\.(?:py|js|ts|jsx|tsx|go|java|rs|c|cpp|h))\b", answer))
        unknown = [c for c in sorted(cited) if c not in known and c.split("/")[-1] not in known]
        if unknown:
            ok = False
            notes.append(f"Unverified file reference(s): {', '.join(unknown[:3])}")

    if not notes and py_blocks:
        notes.append(f"Verified {len(py_blocks)} Python snippet(s) via ast.parse()")

    return ok, notes


def _retrieve_rag_chunks(question: str, rag_chunks: list[dict], top_k: int = 5) -> list[dict]:
    """Retrieve the most relevant line-numbered code chunks for the user's question."""
    if not rag_chunks:
        return []
    import re
    tokens = {t for t in re.findall(r"[a-zA-Z0-9_]{2,}", question.lower()) if t not in {"the", "and", "for", "with", "this", "that", "what", "how", "show", "code", "file"}}
    scored: list[tuple[int, dict]] = []
    for chunk in rag_chunks:
        fpath = str(chunk.get("file", "")).lower()
        content = str(chunk.get("content", "")).lower()
        score = 0
        for tok in tokens:
            if tok in fpath:
                score += 5
            if tok in content:
                score += 2
        scored.append((score, chunk))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        {"file": c.get("file"), "code": str(c.get("content", ""))[:1100]}
        for _, c in scored[:top_k]
    ]


def ask_general_question(
    question: str,
    messages: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    """Answer a general software engineering or code-review question via the configured GenAI engine."""
    history_lines = []
    for msg in (messages or [])[-6:]:
        role = str(msg.get("role", "user")).upper()
        content = str(msg.get("content", "")).strip()
        if content:
            history_lines.append(f"{role}: {content[:600]}")
    history_block = "\n".join(history_lines)

    prompt = (
        "You are Critique, a senior software engineer and application-security reviewer.\n"
        "Answer clearly and concisely (~200 words of prose) with COMPLETE, executable code blocks (never truncate or leave '# TODO' placeholders).\n"
        "SECURITY CODING STANDARDS:\n"
        "- Path traversal: ALWAYS use Path.resolve() + Path.is_relative_to(base_dir); NEVER use str(path).startswith(...).\n"
        "- SSRF: ALWAYS validate scheme (https only), resolve DNS via socket.getaddrinfo(), reject private/loopback/link-local/reserved IPs via ipaddress, disable redirects (allow_redirects=False), and set explicit timeouts.\n"
        "- When proposing a security fix, include a short pytest regression test and how to verify it.\n"
        "FACTUAL CRITIQUE ARCHITECTURE (cite ONLY these facts if asked how Critique works; never invent ONNX/gRPC/Prometheus):\n"
        "- ML Classifier: Scikit-learn StackingClassifier (RandomForestClassifier + HistGradientBoostingClassifier + LogisticRegression) trained on 309 polyglot GitHub repos (95.16% test accuracy) using 25 static-analysis & metadata features (quality_model.joblib).\n"
        "- Static & Security Analyzers: Python AST security/bug rules (SEC001-SEC006, BUG001-BUG004), Pylint, Bandit, Radon, and polyglot JS/TS/Java/Go/C++ heuristics.\n"
        "- GenAI & RAG: Groq API (openai/gpt-oss-120b) grounded with severity-prioritized findings and 60-line code RAG chunks.\n"
        "- Stack: FastAPI backend + SQLite/SQLAlchemy + Vite frontend.\n"
        "If the user wants a full repository audit, remind them they can paste a GitHub URL or drop a ZIP/code file here.\n\n"
        + (f"Recent Conversation:\n{history_block}\n\n" if history_block else "")
        + f"USER QUESTION: {question}"
    )

    if settings.use_local_llm and settings.local_llm_url:
        local_ans = _generate_local_llm_review(prompt=prompt, url=settings.local_llm_url, model=settings.local_llm_model)
        if local_ans:
            return {"answer": local_ans, "engine": f"Local LLM ({settings.local_llm_model})"}

    if settings.use_external_llm and settings.groq_api_key:
        groq_ans = _generate_groq_review(prompt=prompt, api_key=settings.groq_api_key, model=settings.groq_model)
        if groq_ans:
            return {"answer": groq_ans, "engine": f"Groq ({settings.groq_model})"}

    if settings.use_external_llm and settings.gemini_api_key:
        gem_ans = _generate_gemini_review(prompt=prompt, api_key=settings.gemini_api_key, model=settings.gemini_model)
        if gem_ans:
            return {"answer": gem_ans, "engine": f"Gemini ({settings.gemini_model})"}

    return {
        "answer": "GenAI engine is currently offline. Paste a GitHub URL or upload a code file/ZIP to run static & ML analysis.",
        "engine": "Offline Fallback",
    }


def ask_about_review(
    review_data: dict,
    question: str,
    messages: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    """Answer a technical follow-up question with multi-turn memory and verification."""
    m = review_data.get("metrics") or {}
    sc = review_data.get("scorecard") or {}
    findings = review_data.get("findings") or []
    meta = review_data.get("repository_metadata") or {}
    analyzed_files = review_data.get("analyzed_files") or []
    repo_name = meta.get("name") or review_data.get("repo_url") or "repository"

    ml_diagnosis = _build_ml_diagnosis(m, m.get("predicted_quality_label"))
    mode_instruction = _select_mode_instruction(ml_diagnosis)

    history_lines = []
    for msg in (messages or [])[-6:]:
        role = str(msg.get("role", "user")).upper()
        content = str(msg.get("content", "")).strip()
        if content:
            history_lines.append(f"{role}: {content[:500]}")
    history_block = "\n".join(history_lines)

    ext_lang_map = {
        ".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript (JSX)",
        ".ts": "TypeScript", ".tsx": "TypeScript (TSX)", ".html": "HTML",
        ".css": "CSS", ".java": "Java", ".go": "Go", ".rs": "Rust",
        ".cpp": "C++", ".c": "C", ".h": "C/C++ Header", ".sql": "SQL",
        ".json": "JSON", ".yaml": "YAML", ".yml": "YAML", ".md": "Markdown",
    }
    detected_languages = sorted({
        ext_lang_map[Path(str(f)).suffix.lower()]
        for f in analyzed_files
        if Path(str(f)).suffix.lower() in ext_lang_map
    })
    prioritized_findings = _prioritize_findings(findings)
    compact_findings = [
        {
            "file": f.get("file"),
            "line": f.get("line"),
            "severity": f.get("severity"),
            "code": f.get("code"),
            "message": str(f.get("message", ""))[:160],
        }
        for f in prioritized_findings[:20]
    ]
    q_lower = question.lower()
    raw_excerpts = m.get("code_excerpts") or []
    prioritized_excerpts = sorted(
        raw_excerpts,
        key=lambda e: 0 if Path(str(e.get("file") or "")).name.lower() in q_lower else 1,
    )
    compact_excerpts = [
        {
            "file": e.get("file"),
            "snippet": str(e.get("snippet", ""))[:700],
        }
        for e in prioritized_excerpts[:8]
    ]
    scorecard_summary = {
        "weighted_total": sc.get("weighted_total"),
        "categories": {
            k: (v.get("score") if isinstance(v, dict) else v)
            for k, v in (sc.get("categories") or {}).items()
        },
    }
    rag_context = _retrieve_rag_chunks(question, m.get("rag_chunks") or [])
    qa_payload = {
        "project_name": repo_name,
        "detected_languages": detected_languages,
        "ml_predicted_quality": ml_diagnosis.get("predicted_label"),
        "scorecard_summary": scorecard_summary,
        "analyzed_files": analyzed_files[:20],
        "top_findings": compact_findings,
        "code_excerpts": compact_excerpts,
        "retrieved_code_context": rag_context,
        "repository_flags": {
            k: meta.get(k)
            for k in ("has_backend", "has_frontend", "has_tests", "has_docs", "has_ml_code", "has_ai_code")
            if k in meta
        },
    }
    prompt = (
        f'You are a concise, accurate software engineer answering a specific question about "{repo_name}".\n\n'
        f"USER QUESTION: {question}\n\n"
        "INSTRUCTIONS:\n"
        "1. Answer ONLY what the user asked, directly and concisely (2-5 bullet points or 1-3 short sentences).\n"
        "2. Do NOT recite the full scorecard, all category scores, or unrelated metrics unless the user asks about scores.\n"
        "3. Note: a score of 0.0/100 means the LOWEST/WORST score (heavy penalty or missing), NEVER 'no issues'.\n"
        "4. Cite ONLY facts present in the JSON below. If something asked about (e.g. a database, API, or library) is not visible in `analyzed_files`, `top_findings`, or `code_excerpts`, state that clearly instead of guessing.\n"
        "5. When proposing a security or architectural fix (e.g., adding auth to an endpoint), also note any required end-to-end follow-through (such as DB user ownership / IDOR checks on read, list, and delete) without inventing unverified file contents.\n\n"
        + (f"Recent Conversation:\n{history_block}\n\n" if history_block else "")
        + f"Project Context JSON:\n{_safe_json(qa_payload)}"
    )

    answer = None
    engine = "Grounded Project Analyzer (Offline)"

    if settings.use_local_llm and settings.local_llm_url:
        local_ans = _generate_local_llm_review(prompt=prompt, url=settings.local_llm_url, model=settings.local_llm_model)
        if local_ans:
            answer = local_ans
            engine = f"Local LLM ({settings.local_llm_model})"

    if answer is None and settings.use_external_llm and settings.groq_api_key:
        groq_ans = _generate_groq_review(
            prompt=prompt,
            api_key=settings.groq_api_key,
            model=settings.groq_model,
        )
        if groq_ans:
            answer = groq_ans
            engine = f"Groq ({settings.groq_model})"

    if answer is None and settings.use_external_llm and settings.hf_api_token:
        hf_ans = _generate_huggingface_review(
            prompt=prompt,
            api_token=settings.hf_api_token,
            model=settings.hf_model,
        )
        if hf_ans:
            answer = hf_ans
            engine = f"HuggingFace ({settings.hf_model})"

    if answer is None and settings.use_external_llm and settings.gemini_api_key:
        cloud_ans = _generate_gemini_review(prompt=prompt, api_key=settings.gemini_api_key, model=settings.gemini_model)
        if cloud_ans:
            answer = cloud_ans
            engine = f"Cloud LLM ({settings.gemini_model})"

    if answer is None:
        answer = _offline_grounded_qa(review_data, question)

    verified, verification_notes = _verify_ai_response(answer, analyzed_files)
    return {
        "answer": answer,
        "engine": engine,
        "verified": verified,
        "verification_notes": verification_notes,
    }
