from __future__ import annotations

import threading
from typing import Protocol

from .errors import Cancelled
from .models import ProgressCallback, Stage

STAGE_ORDER: tuple[Stage, ...] = ("prepare", "transcribe", "analyze", "render")

# Each stage owns a slice of the overall 0-100 progress. The `complete`
# callback moves the Job to 100, so `render` stops at 98.
STAGE_RANGES: dict[Stage, tuple[int, int]] = {
    "prepare": (0, 10),
    "transcribe": (10, 45),
    "analyze": (45, 65),
    "render": (65, 98),
}


class ProgressSink(Protocol):
    def send_progress(self, job_id: str, update: ProgressCallback) -> None: ...


class ProgressReporter:
    """Maps a 0..1 stage fraction to the shared 0..100 progress scale.

    Updates are monotonic and only sent when the integer progress changes (or
    the stage changes, or `sourceDurationSeconds` must be reported), which keeps
    the callback traffic small during long transcriptions.
    """

    def __init__(
        self,
        sink: ProgressSink,
        job_id: str,
        cancel: threading.Event,
    ) -> None:
        self._sink = sink
        self._job_id = job_id
        self._cancel = cancel
        self._stage_index = -1
        self._last_stage: Stage | None = None
        self._last_progress = -1
        self._last_sent: int | None = None

    def report(
        self,
        stage: Stage,
        fraction: float,
        source_duration_seconds: int | None = None,
        *,
        title: str | None = None,
        thumbnail_path: str | None = None,
    ) -> None:
        if self._cancel.is_set():
            raise Cancelled()

        stage_index = STAGE_ORDER.index(stage)

        if stage_index < self._stage_index:
            return

        low, high = STAGE_RANGES[stage]
        clamped = min(1.0, max(0.0, fraction))
        value = int(round(low + (high - low) * clamped))
        value = max(value, self._last_progress, low)

        self._stage_index = stage_index
        self._last_progress = value
        has_metadata = title is not None or thumbnail_path is not None

        if (
            self._last_stage == stage
            and self._last_sent == value
            and source_duration_seconds is None
            and not has_metadata
        ):
            return

        update = ProgressCallback(
            stage=stage,
            progress=value,
            sourceDurationSeconds=source_duration_seconds,
            title=title,
            thumbnailPath=thumbnail_path,
        )
        self._sink.send_progress(self._job_id, update)
        self._last_stage = stage
        self._last_sent = value
