from __future__ import annotations

import threading

import pytest

from clipze_worker.errors import Cancelled, JobAborted
from clipze_worker.models import ProgressCallback
from clipze_worker.progress import ProgressReporter

JOB_ID = "abcdef123456"


class RecordingSink:
    def __init__(self) -> None:
        self.updates: list[ProgressCallback] = []
        self.error: Exception | None = None

    def send_progress(self, job_id: str, update: ProgressCallback) -> None:
        assert job_id == JOB_ID
        self.updates.append(update)

        if self.error is not None:
            raise self.error


def test_stage_fractions_map_to_the_shared_scale() -> None:
    sink = RecordingSink()
    reporter = ProgressReporter(sink, JOB_ID, threading.Event())

    reporter.report("prepare", 0.0)
    reporter.report("prepare", 0.5)
    reporter.report("prepare", 1.0)
    reporter.report("transcribe", 0.0)
    reporter.report("transcribe", 0.5)
    reporter.report("transcribe", 1.0)
    reporter.report("analyze", 0.0)
    reporter.report("analyze", 1.0)
    reporter.report("render", 0.0)
    reporter.report("render", 1.0)

    assert [(update.stage, update.progress) for update in sink.updates] == [
        ("prepare", 0),
        ("prepare", 5),
        ("prepare", 10),
        ("transcribe", 10),
        ("transcribe", 28),
        ("transcribe", 45),
        ("analyze", 45),
        ("analyze", 65),
        ("render", 65),
        ("render", 98),
    ]


def test_progress_is_monotonic_and_ignores_late_stages() -> None:
    sink = RecordingSink()
    reporter = ProgressReporter(sink, JOB_ID, threading.Event())

    reporter.report("transcribe", 1.0)
    reporter.report("transcribe", 0.0)
    reporter.report("analyze", 0.0)
    reporter.report("prepare", 1.0)

    assert [(update.stage, update.progress) for update in sink.updates] == [
        ("transcribe", 45),
        ("analyze", 45),
    ]


def test_duplicate_integer_updates_are_skipped() -> None:
    sink = RecordingSink()
    reporter = ProgressReporter(sink, JOB_ID, threading.Event())

    reporter.report("prepare", 0.01)
    reporter.report("prepare", 0.02)
    reporter.report("prepare", 0.03)

    assert len(sink.updates) == 1


def test_source_duration_is_always_reported() -> None:
    sink = RecordingSink()
    reporter = ProgressReporter(sink, JOB_ID, threading.Event())

    reporter.report("prepare", 1.0, source_duration_seconds=120)
    reporter.report("prepare", 1.0, source_duration_seconds=120)

    assert len(sink.updates) == 2
    assert sink.updates[0].sourceDurationSeconds == 120


def test_source_metadata_is_reported_even_without_progress_change() -> None:
    sink = RecordingSink()
    reporter = ProgressReporter(sink, JOB_ID, threading.Event())

    reporter.report("prepare", 0.0)
    reporter.report(
        "prepare",
        0.0,
        title="Judul Video",
        thumbnail_path="source-thumbnail.jpg",
    )

    assert len(sink.updates) == 2
    assert sink.updates[1].title == "Judul Video"
    assert sink.updates[1].thumbnailPath == "source-thumbnail.jpg"


def test_cancelled_job_does_not_send_progress() -> None:
    sink = RecordingSink()
    cancel = threading.Event()
    reporter = ProgressReporter(sink, JOB_ID, cancel)
    cancel.set()

    with pytest.raises(Cancelled):
        reporter.report("prepare", 0.5)


def test_job_aborted_by_nestjs_propagates() -> None:
    sink = RecordingSink()
    sink.error = JobAborted("done")
    reporter = ProgressReporter(sink, JOB_ID, threading.Event())

    with pytest.raises(JobAborted):
        reporter.report("prepare", 0.5)
