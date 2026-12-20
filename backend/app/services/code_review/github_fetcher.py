import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import subprocess
import time
from urllib.parse import urlparse
import uuid


from git import GitCommandError
from git import Repo

from ...core.config import settings

logger = logging.getLogger(__name__)

TEMP_DIR = settings.temp_repos_dir
SUPPORTED_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".go", ".rs",
    ".cpp", ".cc", ".c", ".h", ".hpp", ".cs", ".rb", ".php",
    ".kt", ".swift", ".sql", ".html", ".css",
}
SKIP_DIRS = {
    ".git",
    ".github",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "venv",
}
MAX_FILE_SIZE_BYTES = 250_000


def _force_rmtree(path: Path) -> None:

    """Robust directory remover that clears read-only attributes on Windows."""
    def on_rm_error(func, p, exc_info):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except Exception:
            pass

    if path.exists():
        try:
            shutil.rmtree(str(path), onerror=on_rm_error)
        except Exception as exc:
            logger.warning("Could not cleanly remove directory %s: %s", path, exc)


ALLOWED_GIT_HOSTS = {"github.com", "www.github.com", "gitlab.com", "bitbucket.org", "codeberg.org"}


def _validate_repo_url(repo_url: str) -> None:
    """Allow only public HTTPS Git hosts and reject private/loopback destinations (SSRF guard)."""
    parsed = urlparse(repo_url.strip())
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Only public https:// repository URLs are allowed.")
    host = parsed.hostname.lower()
    if host not in ALLOWED_GIT_HOSTS:
        raise ValueError(f"Unsupported repository host '{host}'. Allowed: github.com, gitlab.com, bitbucket.org, codeberg.org.")
    try:
        for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise ValueError("Repository host resolves to a restricted network address.")
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve repository host '{host}'.") from exc


def clone_repo(repo_url: str) -> str:
    _validate_repo_url(repo_url)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)

    repo_name = repo_url.rstrip("/").split("/")[-1].removesuffix(".git")
    run_dir = TEMP_DIR / uuid.uuid4().hex[:10]
    run_dir.mkdir(parents=True, exist_ok=True)
    repo_path = run_dir / repo_name

    # Attempt clone with clean retries and exponential backoff
    max_attempts = 3
    delay = 1
    last_exc = None

    for attempt in range(1, max_attempts + 1):
        try:
            _force_rmtree(repo_path)
            subprocess.run(
                ["git", "clone", "--depth", "1", repo_url, str(repo_path)],
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            )
            return str(repo_path)
        except (GitCommandError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            last_exc = exc
            logger.warning("Clone attempt %s failed for %s: %s", attempt, repo_url, exc)
            _force_rmtree(repo_path)
            if attempt == max_attempts:
                break
            time.sleep(delay)
            delay *= 2

    _force_rmtree(run_dir)
    raise RuntimeError(
        f"Could not clone repository '{repo_url}' after {max_attempts} attempts. "
        "Check your internet connection and make sure the repository URL is correct."
    ) from last_exc



def _should_skip_dir(dirname: str) -> bool:
    return dirname in SKIP_DIRS or dirname.startswith(".")


def _is_supported_file(path: Path) -> bool:
    return path.suffix in SUPPORTED_EXTENSIONS and path.stat().st_size <= MAX_FILE_SIZE_BYTES


def get_code_files(repo_path: str) -> list[dict[str, str]]:
    code_files = []

    for root, dirs, files in os.walk(repo_path):
        dirs[:] = [dirname for dirname in dirs if not _should_skip_dir(dirname)]

        for file in files:
            file_path = Path(root) / file

            try:
                if not _is_supported_file(file_path):
                    continue

                content = file_path.read_text(encoding="utf-8")
                relative_path = str(file_path.relative_to(repo_path))

                code_files.append(
                    {
                        "file": str(file_path),
                        "relative_path": relative_path,
                        "extension": file_path.suffix,
                        "size_bytes": file_path.stat().st_size,
                        "content": content,
                    }
                )

            except Exception:
                continue

    return code_files


def _extract_declared_dependencies(root: Path) -> tuple[list[str], list[str]]:
    """Recursively parse dependency manifests (requirements*.txt, pyproject.toml, package.json, Pipfile)."""
    declared: set[str] = set()
    manifests: list[str] = []
    req_line_re = re.compile(r"^\s*([A-Za-z0-9_.\-]+)")

    for p in root.rglob("*"):
        if not p.is_file() or any(_should_skip_dir(part) for part in p.relative_to(root).parts):
            continue
        name_lower = p.name.lower()
        rel = p.relative_to(root).as_posix()

        if name_lower.startswith("requirements") and name_lower.endswith(".txt"):
            manifests.append(rel)
            try:
                for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                    stripped = line.strip()
                    if not stripped or stripped.startswith(("#", "-", "git+")):
                        continue
                    m = req_line_re.match(stripped)
                    if m:
                        declared.add(m.group(1).lower().replace("_", "-"))
            except Exception:
                continue
        elif name_lower == "package.json":
            manifests.append(rel)
            try:
                data = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
                for sec in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                    deps = data.get(sec)
                    if isinstance(deps, dict):
                        for pkg in deps:
                            declared.add(str(pkg).lower())
            except Exception:
                continue
        elif name_lower in {"pyproject.toml", "pipfile"}:
            manifests.append(rel)
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r'["\']([A-Za-z0-9_.\-]+)(?:\[[^\]]+\])?(?:\s*[><=!~]=?[^"\']*)?["\']', text):
                    declared.add(m.group(1).lower().replace("_", "-"))
            except Exception:
                continue

    return sorted(declared), sorted(manifests)


def get_repository_metadata(repo_path: str, code_files: list[dict[str, str]] | None = None) -> dict[str, object]:
    root = Path(repo_path)
    code_files = code_files if code_files is not None else get_code_files(repo_path)
    readme = next(
        (file.name for file in root.iterdir() if file.is_file() and file.name.lower().startswith("readme")),
        None,
    )

    python_files = [file for file in code_files if Path(file["relative_path"]).suffix.lower() == ".py"]
    frontend_file_count = sum(
        1
        for file in code_files
        if Path(file["relative_path"]).suffix.lower() in {".html", ".css", ".js", ".ts"}
    )
    test_file_count = sum(
        1
        for file in code_files
        if Path(file["relative_path"]).suffix.lower() == ".py"
        and (
            "test" in Path(file["relative_path"]).parts
            or Path(file["relative_path"]).stem.startswith("test_")
            or Path(file["relative_path"]).stem.endswith("_test")
        )
    )
    metadata_content = "\n".join(str(file.get("content", "")).lower() for file in python_files)
    has_ml_code = any(keyword in metadata_content for keyword in ("sklearn", "tensorflow", "torch", "keras", "xgboost", "pandas", "numpy"))
    has_ai_code = any(keyword in metadata_content for keyword in ("openai", "gpt", "llm", "transformers", "azure.ai", "cohere", "chatgpt", "bard"))
    has_novel_structure = any(root.rglob("*.ipynb")) or (root / "notebooks").exists()
    readme_length = 0

    if readme is not None:
        try:
            readme_length = len((root / readme).read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            readme_length = 0

    declared_deps, dep_manifests = _extract_declared_dependencies(root)

    return {
        "name": root.name,
        "path": str(root),
        "has_readme": readme is not None,
        "readme_file": readme,
        "readme_length": readme_length,
        "has_docs": (root / "docs").exists() or (root / "documentation").exists(),
        "has_pyproject": (root / "pyproject.toml").exists() or any(m.endswith("pyproject.toml") for m in dep_manifests),
        "has_requirements": (root / "requirements.txt").exists() or any("requirements" in m for m in dep_manifests),
        "declared_dependencies": declared_deps,
        "dependency_manifests": dep_manifests,
        "has_tests": test_file_count > 0 or any((root / dirname).exists() for dirname in ("tests", "test")),
        "test_file_count": test_file_count,
        "has_backend": len(python_files) > 0,
        "python_file_count": len(python_files),
        "has_frontend": frontend_file_count > 0 or (root / "frontend").exists() or (root / "templates").exists(),
        "frontend_file_count": frontend_file_count,
        "has_ml_code": has_ml_code,
        "has_ai_code": has_ai_code,
        "has_novel_structure": has_novel_structure,
    }


def cleanup_repo_dir(repo_path: str | Path | None) -> None:
    """Remove a temporary cloned repository directory (and its per-run UUID parent)."""
    if not repo_path:
        return
    target = Path(repo_path)
    # Remove the UUID run_dir parent if it lives directly under TEMP_DIR
    if target.parent.parent == TEMP_DIR:
        _force_rmtree(target.parent)
    else:
        _force_rmtree(target)


def fetch_repository(repo_url: str) -> list[dict[str, str]]:
    repo_path = clone_repo(repo_url)
    return get_code_files(repo_path)


def fetch_repository_bundle(repo_url: str) -> dict[str, object]:
    repo_path = clone_repo(repo_url)
    code_files = get_code_files(repo_path)
    return {
        "metadata": get_repository_metadata(repo_path, code_files=code_files),
        "files": code_files,
    }


def fetch_local_bundle(repo_path: str) -> dict[str, object]:
    """Build the repository bundle structure from an existing local path.

    This mirrors the shape returned by `fetch_repository_bundle` so the
    review pipeline can consume local extracted archives.
    """
    code_files = get_code_files(repo_path)
    return {
        "metadata": get_repository_metadata(repo_path, code_files=code_files),
        "files": code_files,
    }


# Module is intended for import; keep demo/CLI usage out of library code.
