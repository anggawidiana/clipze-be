from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from clipze_worker.config import Settings
from clipze_worker.errors import JobAborted
from clipze_worker.models import JobPayload
from clipze_worker.pipeline.types import (
    Transcript,
    TranscriptSegment,
    TranscriptWord,
)
from clipze_worker.runner import DuplicateJobError


class FakeCallbacks:
    def __init__(self) -> None:
        self.progress_updates: list[tuple[str, object]] = []
        self.clips_updates: list[tuple[str, object]] = []
        self.complete_updates: list[tuple[str, object]] = []
        self.fail_updates: list[tuple[str, str]] = []
        self.closed = False
        self.abort_on_progress = False
        self.status_error = False

    def send_progress(self, job_id: str, update: object) -> None:
        self.progress_updates.append((job_id, update))

        if self.status_error:
            raise JobAborted("status error")

        if self.abort_on_progress:
            raise JobAborted("aborted")

    def send_clips(self, job_id: str, clips: object) -> None:
        self.clips_updates.append((job_id, clips))

    def send_complete(self, job_id: str, result: object) -> None:
        self.complete_updates.append((job_id, result))

    def send_fail(self, job_id: str, message: str) -> None:
        self.fail_updates.append((job_id, message))

    def close(self) -> None:
        self.closed = True


class StubRunner:
    def __init__(self) -> None:
        self.submitted: list[JobPayload] = []
        self.cancelled: list[str] = []
        self.started = False
        self.stopped = False
        self.duplicate = False
        self.cancel_result = True

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.stopped = True

    def submit(self, payload: JobPayload) -> None:
        if self.duplicate:
            raise DuplicateJobError(payload.jobId)

        self.submitted.append(payload)

    def cancel(self, job_id: str) -> bool:
        self.cancelled.append(job_id)
        return self.cancel_result


def make_payload(
    job_id: str = "abcdef123456",
    input_type: str = "upload",
    source_path: str | None = None,
    source_url: str | None = None,
    duration_seconds: int | None = None,
    language: str | None = None,
    aspect_ratio: str | None = None,
    framing_mode: str | None = None,
    clip_template: str | None = None,
    subtitle_preset: str | None = None,
) -> JobPayload:
    if input_type == "upload":
        resolved_path = source_path or f"jobs/{job_id}/source.mp4"
        resolved_url = source_url
    else:
        resolved_path = source_path
        resolved_url = source_url or "https://example.com/video"

    return JobPayload(
        jobId=job_id,
        inputType=input_type,
        sourcePath=resolved_path,
        sourceUrl=resolved_url,
        options={
            "durationSeconds": duration_seconds,
            "language": language,
            "aspectRatio": aspect_ratio,
            "framingMode": framing_mode,
            "clipTemplate": clip_template,
            "subtitlePreset": subtitle_preset,
        },
    )


def make_transcript(
    segment_count: int = 6,
    segment_duration: float = 10.0,
    words_per_segment: int = 5,
) -> Transcript:
    segments: list[TranscriptSegment] = []
    words: list[TranscriptWord] = []

    for index in range(segment_count):
        start = index * segment_duration
        end = start + segment_duration
        segments.append(
            TranscriptSegment(
                id=index,
                start=start,
                end=end,
                text=f"segmen {index}",
            )
        )

        step = segment_duration / words_per_segment

        for word_index in range(words_per_segment):
            word_start = start + word_index * step
            suffix = "." if word_index == words_per_segment - 1 else ""
            words.append(
                TranscriptWord(
                    start=word_start,
                    end=word_start + step,
                    word=f"kata{index}{word_index}{suffix}",
                )
            )

    return Transcript(
        language="id",
        duration=segment_count * segment_duration,
        segments=tuple(segments),
        words=tuple(words),
    )


def wait_until(predicate: Callable[[], bool], timeout: float = 5.0) -> bool:
    import time

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True

        time.sleep(0.01)

    return predicate()


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        internal_api_token="test-token",
        cloudflare_account_id="test-account",
        cloudflare_api_token="test-cloudflare-token",
        cloudflare_model="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        callback_max_retries=0,
        callback_backoff_seconds=0.0,
        _env_file=None,
    )


@pytest.fixture
def cancel_event() -> threading.Event:
    return threading.Event()


@pytest.fixture
def job_dir(settings) -> Path:
    directory = settings.jobs_dir / "abcdef123456"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


@pytest.fixture
def fake_callbacks() -> FakeCallbacks:
    return FakeCallbacks()


@pytest.fixture
def stub_runner() -> StubRunner:
    return StubRunner()


@pytest.fixture
def client(settings, stub_runner):
    from fastapi.testclient import TestClient

    from clipze_worker.app import create_app

    app = create_app(settings, runner=stub_runner)

    with TestClient(app) as test_client:
        yield test_client
