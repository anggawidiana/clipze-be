from __future__ import annotations

import threading
import time
from collections.abc import Callable

import pytest

from clipze_worker.errors import Cancelled, InvalidMediaError
from clipze_worker.models import JobPayload
from clipze_worker.pipeline.factory import PipelineComponents
from clipze_worker.runner import DuplicateJobError, JobRunner

JOB_ID = "abcdef123456"


def wait_until(predicate: Callable[[], bool], timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True

        time.sleep(0.01)

    return predicate()


def make_payload() -> JobPayload:
    return JobPayload(
        jobId=JOB_ID,
        inputType="upload",
        sourcePath=f"jobs/{JOB_ID}/source.mp4",
    )


def build_runner(settings, fake_callbacks) -> JobRunner:
    components = PipelineComponents(
        downloader=object(), transcriber=object(), llm=object()
    )
    return JobRunner(settings, components, fake_callbacks)


def test_runner_processes_a_job(settings, fake_callbacks, monkeypatch) -> None:
    calls: list[str] = []

    def fake_process_job(settings, payload, components, callbacks, cancel) -> None:
        calls.append(payload.jobId)

    monkeypatch.setattr("clipze_worker.runner.process_job", fake_process_job)
    runner = build_runner(settings, fake_callbacks)
    runner.start()

    try:
        runner.submit(make_payload())

        assert wait_until(lambda: calls == [JOB_ID])
        assert wait_until(lambda: not runner._active)
    finally:
        runner.stop()

    assert fake_callbacks.fail_updates == []
    assert fake_callbacks.closed is True


def test_runner_reports_expected_failures(
    settings, fake_callbacks, monkeypatch
) -> None:
    def fake_process_job(settings, payload, components, callbacks, cancel) -> None:
        raise InvalidMediaError("File sumber tidak ditemukan.")

    monkeypatch.setattr("clipze_worker.runner.process_job", fake_process_job)
    runner = build_runner(settings, fake_callbacks)
    runner.start()

    try:
        runner.submit(make_payload())

        assert wait_until(lambda: len(fake_callbacks.fail_updates) == 1)
    finally:
        runner.stop()

    assert fake_callbacks.fail_updates == [(JOB_ID, "File sumber tidak ditemukan.")]


def test_runner_does_not_fail_a_cancelled_job(
    settings, fake_callbacks, monkeypatch
) -> None:
    finished = threading.Event()

    def fake_process_job(settings, payload, components, callbacks, cancel) -> None:
        while not cancel.is_set():
            time.sleep(0.01)

        finished.set()
        raise Cancelled()

    monkeypatch.setattr("clipze_worker.runner.process_job", fake_process_job)
    runner = build_runner(settings, fake_callbacks)
    runner.start()

    try:
        runner.submit(make_payload())
        assert wait_until(lambda: JOB_ID in runner._active)
        assert runner.cancel(JOB_ID) is True
        assert wait_until(finished.is_set)
    finally:
        runner.stop()

    assert fake_callbacks.fail_updates == []


def test_runner_rejects_duplicate_jobs(settings, fake_callbacks) -> None:
    runner = build_runner(settings, fake_callbacks)

    try:
        runner.submit(make_payload())

        with pytest.raises(DuplicateJobError):
            runner.submit(make_payload())
    finally:
        runner.stop()


def test_runner_cancel_unknown_job_returns_false(settings, fake_callbacks) -> None:
    runner = build_runner(settings, fake_callbacks)

    try:
        assert runner.cancel("111111111111") is False
    finally:
        runner.stop()


def test_runner_stop_cancels_the_active_job(
    settings, fake_callbacks, monkeypatch
) -> None:
    started = threading.Event()

    def fake_process_job(settings, payload, components, callbacks, cancel) -> None:
        started.set()

        while not cancel.is_set():
            time.sleep(0.01)

        raise Cancelled()

    monkeypatch.setattr("clipze_worker.runner.process_job", fake_process_job)
    runner = build_runner(settings, fake_callbacks)
    runner.start()
    runner.submit(make_payload())

    assert started.wait(timeout=2)
    runner.stop()

    assert runner._thread is not None
    assert not runner._thread.is_alive()
