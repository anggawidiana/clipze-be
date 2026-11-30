from __future__ import annotations

import threading
from pathlib import Path

from ..config import Settings
from ..errors import Cancelled, InvalidMediaError, NoAudioError
from ..models import InputType, JobPayload
from ..paths import resolve_source_path
from ..progress import ProgressReporter
from .adapters import Downloader
from .media import probe_media
from .types import SourceInfo


def prepare_source(
    settings: Settings,
    payload: JobPayload,
    job_dir: Path,
    downloader: Downloader,
    cancel: threading.Event,
    progress: ProgressReporter,
) -> SourceInfo:
    progress.report("prepare", 0.0)

    if payload.inputType == InputType.url:
        if not payload.sourceUrl:
            raise InvalidMediaError()

        source = downloader.download(
            payload.sourceUrl,
            job_dir,
            cancel,
            lambda fraction: progress.report(
                "prepare", 0.1 + 0.7 * min(1.0, max(0.0, fraction))
            ),
        )
    else:
        source = resolve_source_path(settings, payload.jobId, payload.sourcePath)

    if cancel.is_set():
        raise Cancelled()

    progress.report("prepare", 0.85)
    info = probe_media(settings, source, cancel)

    if not info.has_video:
        raise InvalidMediaError()

    if not info.has_audio:
        raise NoAudioError()

    if info.duration_seconds <= 0:
        raise InvalidMediaError()

    progress.report(
        "prepare",
        1.0,
        source_duration_seconds=max(1, int(round(info.duration_seconds))),
    )

    return SourceInfo(
        path=source,
        duration_seconds=info.duration_seconds,
        width=info.width,
        height=info.height,
        fps=info.fps,
    )
