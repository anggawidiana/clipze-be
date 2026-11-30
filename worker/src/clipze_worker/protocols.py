from __future__ import annotations

from typing import Protocol

from .models import ClipsCallback, CompleteCallback, ProgressCallback


class JobCallbacks(Protocol):
    """Callbacks the Worker sends to NestJS for one Job."""

    def send_progress(self, job_id: str, update: ProgressCallback) -> None: ...

    def send_clips(self, job_id: str, clips: ClipsCallback) -> None: ...

    def send_complete(self, job_id: str, result: CompleteCallback) -> None: ...

    def send_fail(self, job_id: str, message: str) -> None: ...

    def close(self) -> None: ...
