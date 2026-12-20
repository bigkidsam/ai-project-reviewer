from fastapi import APIRouter, UploadFile, File, HTTPException
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
import zipfile
import tarfile
import shutil

logger = logging.getLogger(__name__)

def _is_within_directory(directory: Path, target: Path) -> bool:
    try:
        directory = directory.resolve()
        target = target.resolve()
        return target.is_relative_to(directory)
    except Exception:
        return False


MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_EXTRACTED_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_ARCHIVE_FILES = 2000


def _safe_extract_zip(z: zipfile.ZipFile, path: Path) -> None:
    total_bytes = 0
    members = z.infolist()
    if len(members) > MAX_ARCHIVE_FILES:
        raise ValueError(f"Archive exceeds maximum allowed entry count ({MAX_ARCHIVE_FILES}).")
    for member in members:
        member_path = path / member.filename
        if not _is_within_directory(path, member_path):
            raise ValueError("Archive contains files outside extraction dir")
        if member.is_dir():
            member_path.mkdir(parents=True, exist_ok=True)
            continue
        total_bytes += member.file_size
        if total_bytes > MAX_EXTRACTED_BYTES:
            raise ValueError("Extracted archive exceeds maximum allowed size (50 MB)")
        member_path.parent.mkdir(parents=True, exist_ok=True)
        with z.open(member) as src, open(member_path, "wb") as dst:
            shutil.copyfileobj(src, dst)


def _safe_extract_tar(t: tarfile.TarFile, path: Path) -> None:
    total_bytes = 0
    members = t.getmembers()
    if len(members) > MAX_ARCHIVE_FILES:
        raise ValueError(f"Archive exceeds maximum allowed entry count ({MAX_ARCHIVE_FILES}).")
    for member in members:
        member_path = path / member.name
        if not _is_within_directory(path, member_path):
            raise ValueError("Archive contains files outside extraction dir")
        if member.isdir():
            member_path.mkdir(parents=True, exist_ok=True)
            continue
        # Skip other special members (symlinks, devices)
        if member.isreg():
            total_bytes += member.size
            if total_bytes > MAX_EXTRACTED_BYTES:
                raise ValueError("Extracted archive exceeds maximum allowed size (50 MB)")
            member_path.parent.mkdir(parents=True, exist_ok=True)
            f = t.extractfile(member)
            if f is None:
                continue
            with f, open(member_path, "wb") as dst:
                shutil.copyfileobj(f, dst)

from fastapi import Depends
from sqlalchemy.orm import Session
from ..db.session import get_db
from ..services.code_review.github_fetcher import fetch_local_bundle
from ..services.code_review.reviewer import run_bundle_review
from ..models.review import ReviewResponse
from ..services.review_store import save_review_result

router = APIRouter(prefix="/upload", tags=["upload"])


@router.post("", response_model=ReviewResponse)
def upload_repo(
    file: UploadFile = File(...),
    max_files: int = 10,
    db: Session = Depends(get_db),
) -> ReviewResponse:
    try:
        with TemporaryDirectory() as tmpdir:
            tmpdir_path = Path(tmpdir)
            raw_bytes = file.file.read(MAX_UPLOAD_BYTES + 1)
            if len(raw_bytes) > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="Uploaded file exceeds maximum allowed size (25 MB).",
                )
            upload_path = tmpdir_path / Path(file.filename or "upload.bin").name
            upload_path.write_bytes(raw_bytes)

            extract_dir = tmpdir_path / "repo"
            extract_dir.mkdir()

            # Try ZIP
            if zipfile.is_zipfile(upload_path):
                with zipfile.ZipFile(upload_path) as z:
                    _safe_extract_zip(z, extract_dir)
            # Try tar
            elif tarfile.is_tarfile(upload_path):
                with tarfile.open(upload_path) as t:
                    _safe_extract_tar(t, extract_dir)
            else:
                # Not an archive: treat as single-file repo
                (extract_dir / upload_path.name).write_bytes(upload_path.read_bytes())

            bundle = fetch_local_bundle(str(extract_dir))
            review = run_bundle_review(bundle, max_files=max_files)
            stored = save_review_result(review, db=db)
            return ReviewResponse(**stored)

    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("Archive upload failed: %s", exc)
        raise HTTPException(status_code=400, detail="Invalid or unsupported repository archive.") from exc

