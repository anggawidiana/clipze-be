from __future__ import annotations

from pathlib import Path

import pytest

from clipze_worker.errors import SourceNotFoundError
from clipze_worker.paths import (
    ensure_job_dir,
    remove_source_files,
    remove_temp_files,
    resolve_source_path,
)

JOB_ID = "abcdef123456"


def write_file(path: Path, content: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_resolve_source_path_accepts_a_job_file(settings) -> None:
    source = write_file(settings.jobs_dir / JOB_ID / "source.mp4")

    resolved = resolve_source_path(settings, JOB_ID, f"jobs/{JOB_ID}/source.mp4")

    assert resolved == source.resolve()


def test_resolve_source_path_rejects_traversal(settings) -> None:
    write_file(settings.jobs_dir / JOB_ID / "source.mp4")

    for value in (
        f"jobs/{JOB_ID}/../{JOB_ID}/source.mp4",
        f"../jobs/{JOB_ID}/source.mp4",
        "source.mp4",
        f"jobs/{JOB_ID}/sub/source.mp4",
        str(settings.data_dir_resolved / "jobs" / JOB_ID / "source.mp4"),
    ):
        with pytest.raises(SourceNotFoundError):
            resolve_source_path(settings, JOB_ID, value)


def test_resolve_source_path_rejects_another_job(settings) -> None:
    write_file(settings.jobs_dir / "111111111111" / "source.mp4")

    with pytest.raises(SourceNotFoundError):
        resolve_source_path(settings, JOB_ID, "jobs/111111111111/source.mp4")


def test_resolve_source_path_requires_an_existing_file(settings) -> None:
    with pytest.raises(SourceNotFoundError):
        resolve_source_path(settings, JOB_ID, f"jobs/{JOB_ID}/source.mp4")


def test_ensure_job_dir_rejects_invalid_ids(settings) -> None:
    with pytest.raises(ValueError):
        ensure_job_dir(settings, "invalid")


def test_ensure_job_dir_creates_the_directory(settings) -> None:
    directory = ensure_job_dir(settings, JOB_ID)

    assert directory.is_dir()
    assert directory == settings.jobs_dir / JOB_ID


def test_remove_source_files_keeps_clips(settings) -> None:
    job_dir = ensure_job_dir(settings, JOB_ID)
    source = write_file(job_dir / "source.mp4")
    clip = write_file(job_dir / "clip-01.mp4")

    remove_source_files(job_dir)

    assert not source.exists()
    assert clip.exists()


def test_remove_temp_files_keeps_transcript_and_clips(settings) -> None:
    job_dir = ensure_job_dir(settings, JOB_ID)
    transcript = write_file(job_dir / "transcript.json")
    clip = write_file(job_dir / "clip-01.mp4")
    audio = write_file(job_dir / "audio.wav")
    part = write_file(job_dir / "source.mp4.part")
    ytdl = write_file(job_dir / "source.mp4.ytdl")
    progress = write_file(job_dir / "clip-01.progress")

    remove_temp_files(job_dir)

    assert transcript.exists()
    assert clip.exists()

    for path in (audio, part, ytdl, progress):
        assert not path.exists()
