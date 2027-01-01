from __future__ import annotations

from pathlib import Path

from .config import Settings
from .errors import SourceNotFoundError
from .models import JOB_ID_PATTERN

TEMP_FILE_NAMES = ("audio.wav",)
TEMP_FILE_SUFFIXES = (".part", ".ytdl", ".tmp", ".progress")
SOURCE_THUMBNAIL_FILE_NAME = "source-thumbnail.jpg"


def ensure_job_dir(settings: Settings, job_id: str) -> Path:
    """Return the Job directory, creating it when needed."""

    if not JOB_ID_PATTERN.fullmatch(job_id):
        raise ValueError(f"Job ID tidak valid: {job_id}")

    job_dir = settings.jobs_dir / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    return job_dir


def resolve_source_path(
    settings: Settings, job_id: str, source_path: str | None
) -> Path:
    """Resolve `jobs/<job-id>/<file>` without allowing path traversal."""

    if not source_path:
        raise SourceNotFoundError()

    relative = Path(source_path)

    if relative.is_absolute() or ".." in relative.parts:
        raise SourceNotFoundError()

    if len(relative.parts) != 3 or relative.parts[0] != "jobs":
        raise SourceNotFoundError()

    if relative.parts[1] != job_id:
        raise SourceNotFoundError()

    job_dir = (settings.jobs_dir / job_id).resolve()
    candidate = (settings.data_dir_resolved / relative).resolve()

    if candidate.parent != job_dir or not candidate.is_file():
        raise SourceNotFoundError()

    return candidate


def source_files(job_dir: Path) -> list[Path]:
    return sorted(path for path in job_dir.glob("source.*") if path.is_file())


def remove_source_files(job_dir: Path) -> None:
    for path in source_files(job_dir):
        path.unlink(missing_ok=True)


def remove_source_thumbnail(job_dir: Path) -> None:
    (job_dir / SOURCE_THUMBNAIL_FILE_NAME).unlink(missing_ok=True)


def remove_temp_files(job_dir: Path) -> None:
    for name in TEMP_FILE_NAMES:
        (job_dir / name).unlink(missing_ok=True)

    for suffix in TEMP_FILE_SUFFIXES:
        for path in job_dir.glob(f"*{suffix}"):
            if path.is_file():
                path.unlink(missing_ok=True)

    for pattern in (".overlay-*.png", ".banner-*.png"):
        for path in job_dir.glob(pattern):
            if path.is_file():
                path.unlink(missing_ok=True)


def remove_partial_outputs(job_dir: Path) -> None:
    for path in job_dir.glob("clip-*.mp4"):
        if path.is_file():
            path.unlink(missing_ok=True)

    (job_dir / "thumbnail.jpg").unlink(missing_ok=True)
