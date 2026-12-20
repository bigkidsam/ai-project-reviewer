from pathlib import Path


def _read_file_lines(file_path: str) -> list[str]:
    try:
        return Path(file_path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def _build_suggestion(
    finding: dict,
    suggested_code: str,
    explanation: str,
    confidence: str,
    tier: str,
) -> dict[str, object]:
    return {
        "file": finding.get("file", ""),
        "line": int(finding.get("line", 0)),
        "column": int(finding.get("column", 0)),
        "symbol": str(finding.get("symbol", "")),
        "problem": str(finding.get("message", "")),
        "suggested_code": suggested_code,
        "explanation": explanation,
        "confidence": confidence,
        "tier": tier,
    }


def _rule_based_fix(finding: dict) -> dict[str, object] | None:
    symbol = str(finding.get("symbol", ""))
    lines = _read_file_lines(str(finding.get("file", "")))
    line_idx = int(finding.get("line", 1)) - 1
    current_line = lines[line_idx] if 0 <= line_idx < len(lines) else ""

    if symbol == "unused-import" and current_line.strip().startswith(("import ", "from ")):
        return _build_suggestion(
            finding=finding,
            suggested_code="# remove this unused import",
            explanation="Pylint marked this import as unused. Remove it or use it.",
            confidence="high",
            tier="rule_based",
        )

    if symbol in {"missing-timeout", "missing-http-timeout", "missing-subprocess-timeout"} and "timeout=" not in current_line:
        patched = f"{current_line.rstrip(')')}, timeout=15)" if ")" in current_line else current_line
        return _build_suggestion(
            finding=finding,
            suggested_code=patched,
            explanation="Add an explicit timeout so network or subprocess calls cannot hang indefinitely.",
            confidence="high",
            tier="rule_based",
        )

    if symbol in {"bare-except", "broad-exception-caught", "swallowed-exception"}:
        return _build_suggestion(
            finding=finding,
            suggested_code="except (ValueError, RuntimeError) as exc:\n    logger.warning('Operation failed: %s', exc)",
            explanation="Catch specific exception types and log failures rather than swallowing errors silently.",
            confidence="high",
            tier="rule_based",
        )
    if symbol in {"eval-used", "exec-used", "arbitrary-code-exec"} or str(finding.get("code", "")) == "JS-EVAL":
        return _build_suggestion(
            finding=finding,
            suggested_code="ast.literal_eval(expr)  # or json.loads(expr)",
            explanation="Avoid dynamic code execution with eval()/exec(); use safe structured parsing.",
            confidence="high",
            tier="rule_based",
        )
    if symbol == "shell-injection":
        return _build_suggestion(
            finding=finding,
            suggested_code="subprocess.run(['cmd', arg], shell=False, check=True, timeout=15)",
            explanation="Pass an argument list with shell=False and a timeout to prevent command injection.",
            confidence="high",
            tier="rule_based",
        )
    if symbol == "sql-injection":
        return _build_suggestion(
            finding=finding,
            suggested_code='cursor.execute("SELECT * FROM items WHERE id = ?", (item_id,))',
            explanation="Use parameterized SQL queries instead of f-strings or string concatenation.",
            confidence="high",
            tier="rule_based",
        )
    if symbol == "unauthenticated-mutating-route":
        return _build_suggestion(
            finding=finding,
            suggested_code="current_user: UserRecord = Depends(get_current_user)  # + check record.user_id == current_user.id",
            explanation="Require an authenticated user dependency and verify record ownership (IDOR protection).",
            confidence="high",
            tier="rule_based",
        )
    if symbol == "unsafe-path-prefix-check":
        return _build_suggestion(
            finding=finding,
            suggested_code="return target.resolve().is_relative_to(directory.resolve())",
            explanation="Use Path.is_relative_to() on resolved paths instead of string prefix checks.",
            confidence="high",
            tier="rule_based",
        )
    if symbol == "exception-detail-leak":
        return _build_suggestion(
            finding=finding,
            suggested_code='raise HTTPException(status_code=400, detail="Invalid request.") from exc',
            explanation="Log internal exception details server-side and return a safe generic error to clients.",
            confidence="high",
            tier="rule_based",
        )
    if "secret" in symbol.lower() or "SEC-HARDCODED" in str(finding.get("code", "")):
        return _build_suggestion(
            finding=finding,
            suggested_code='os.getenv("API_SECRET", "")',
            explanation="Move hardcoded credentials into environment variables or a secret manager.",
            confidence="high",
            tier="rule_based",
        )

    return None


def _llm_style_placeholder(finding: dict) -> dict[str, object]:
    return _build_suggestion(
        finding=finding,
        suggested_code="",
        explanation=(
            "Complex issue detected. Generate patch with LLM and validate by re-running "
            "lint/tests before applying."
        ),
        confidence="medium",
        tier="model_guided",
    )


def generate_fix_suggestions(findings: list[dict]) -> list[dict[str, object]]:
    rule_fixes: list[dict[str, object]] = []
    other_fixes: list[dict[str, object]] = []

    for finding in findings:
        suggestion = _rule_based_fix(finding)
        if suggestion is not None:
            rule_fixes.append(suggestion)
        else:
            other_fixes.append(_llm_style_placeholder(finding))

    return rule_fixes + other_fixes
