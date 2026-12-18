from __future__ import annotations

import json

import httpx
import pytest

from clipze_worker.config import Settings
from clipze_worker.errors import JobAborted
from clipze_worker.models import (
    ClipCallback,
    ClipsCallback,
    CompleteCallback,
    ProgressCallback,
)
from clipze_worker.nestjs import CallbackClient, CallbackError

JOB_ID = "abcdef123456"


def build_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "internal_api_token": "test-token",
        "cloudflare_account_id": "test-account",
        "cloudflare_api_token": "test-cloudflare-token",
        "cloudflare_model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        "callback_max_retries": 0,
        "callback_backoff_seconds": 0.0,
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def test_progress_callback_uses_the_internal_token(settings) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"accepted": True})

    client = CallbackClient(settings, transport=httpx.MockTransport(handler))

    client.send_progress(JOB_ID, ProgressCallback(stage="prepare", progress=5))

    assert len(requests) == 1
    request = requests[0]
    assert request.url.path == f"/internal/jobs/{JOB_ID}/progress"
    assert request.headers["x-internal-token"] == "test-token"
    assert json.loads(request.content) == {
        "stage": "prepare",
        "progress": 5,
    }


def test_progress_rejected_by_nestjs_aborts_the_job(settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"accepted": False})

    client = CallbackClient(settings, transport=httpx.MockTransport(handler))

    with pytest.raises(JobAborted):
        client.send_progress(JOB_ID, ProgressCallback(stage="prepare", progress=5))


def test_duration_exceeded_status_aborts_the_job(settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"accepted": True, "status": "error"})

    client = CallbackClient(settings, transport=httpx.MockTransport(handler))

    with pytest.raises(JobAborted):
        client.send_progress(JOB_ID, ProgressCallback(stage="prepare", progress=10))


def test_rejected_clips_abort_the_job(settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"accepted": False})

    client = CallbackClient(settings, transport=httpx.MockTransport(handler))
    clips = ClipsCallback(
        clips=[
            ClipCallback(
                order=1,
                title="Klip",
                score=8,
                startSeconds=0,
                endSeconds=40,
                fileName="clip-01.mp4",
            )
        ]
    )

    with pytest.raises(JobAborted):
        client.send_clips(JOB_ID, clips)


def test_rejected_complete_is_only_logged(settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"accepted": False})

    client = CallbackClient(settings, transport=httpx.MockTransport(handler))

    client.send_complete(
        JOB_ID,
        CompleteCallback(
            title="Judul",
            thumbnailPath="thumbnail.jpg",
            engine="Cloudflare test-model",
        ),
    )


def test_server_errors_are_retried(settings) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1

        if calls["count"] == 1:
            return httpx.Response(500)

        return httpx.Response(200, json={"accepted": True})

    retry_settings = build_settings(callback_max_retries=1)
    client = CallbackClient(retry_settings, transport=httpx.MockTransport(handler))

    client.send_progress(JOB_ID, ProgressCallback(stage="prepare", progress=5))

    assert calls["count"] == 2


def test_client_errors_are_not_retried(settings) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(400, json={"message": "bad"})

    retry_settings = build_settings(callback_max_retries=3)
    client = CallbackClient(retry_settings, transport=httpx.MockTransport(handler))

    with pytest.raises(CallbackError):
        client.send_progress(JOB_ID, ProgressCallback(stage="prepare", progress=5))

    assert calls["count"] == 1


def test_network_errors_are_retried(settings) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.ConnectError("boom", request=request)

    retry_settings = build_settings(callback_max_retries=1)
    client = CallbackClient(retry_settings, transport=httpx.MockTransport(handler))

    with pytest.raises(CallbackError):
        client.send_progress(JOB_ID, ProgressCallback(stage="prepare", progress=5))

    assert calls["count"] == 2


def test_fail_callback_sends_a_safe_message(settings) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"accepted": True})

    client = CallbackClient(settings, transport=httpx.MockTransport(handler))
    client.send_fail(JOB_ID, "File sumber tidak ditemukan.")

    assert json.loads(requests[0].content) == {
        "message": "File sumber tidak ditemukan."
    }
