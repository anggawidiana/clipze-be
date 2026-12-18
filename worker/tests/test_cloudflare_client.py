from __future__ import annotations

import json
import threading
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from clipze_worker.config import Settings
from clipze_worker.errors import (
    Cancelled,
    LlmInvalidResponseError,
    LlmUnavailableError,
)
from clipze_worker.pipeline.adapters import CloudflareClient

SYSTEM_PROMPT = "system prompt"
USER_PROMPT = "user prompt"
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"clips": {"type": "array"}},
    "required": ["clips"],
}


def chat_response(content: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={"choices": [{"message": {"role": "assistant", "content": content}}]},
    )


def make_client(
    settings: Settings,
    handler: Callable[[httpx.Request], httpx.Response],
) -> CloudflareClient:
    return CloudflareClient(settings, transport=httpx.MockTransport(handler))


def test_request_targets_cloudflare_endpoint_with_bearer_token(
    settings: Settings,
) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return chat_response(json.dumps({"clips": []}))

    client = make_client(settings, handler)
    result = client.complete_json(
        SYSTEM_PROMPT,
        USER_PROMPT,
        threading.Event(),
        SCHEMA,
    )

    assert result == {"clips": []}
    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == (
        "https://api.cloudflare.com/client/v4/accounts/test-account"
        "/ai/v1/chat/completions"
    )
    assert request.headers["authorization"] == "Bearer test-cloudflare-token"
    body = json.loads(request.content)
    assert body["model"] == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    assert body["messages"] == [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_PROMPT},
    ]
    assert body["stream"] is False
    assert body["temperature"] == 0.2
    assert body["max_tokens"] == CloudflareClient.MAX_RESPONSE_TOKENS
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": SCHEMA,
    }


def test_missing_schema_uses_json_object_mode(settings: Settings) -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return chat_response(json.dumps({"clips": []}))

    client = make_client(settings, handler)
    client.complete_json(SYSTEM_PROMPT, USER_PROMPT, threading.Event())

    assert bodies[0]["response_format"] == {"type": "json_object"}


def test_invalid_response_content_raises_invalid_response(
    settings: Settings,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return chat_response("bukan json")

    client = make_client(settings, handler)

    with pytest.raises(LlmInvalidResponseError):
        client.complete_json(SYSTEM_PROMPT, USER_PROMPT, threading.Event(), SCHEMA)


@pytest.mark.parametrize("content", ["", "   "])
def test_empty_response_content_raises_invalid_response(
    settings: Settings, content: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return chat_response(content)

    client = make_client(settings, handler)

    with pytest.raises(LlmInvalidResponseError):
        client.complete_json(SYSTEM_PROMPT, USER_PROMPT, threading.Event(), SCHEMA)


def test_missing_choices_raises_invalid_response(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"result": {}})

    client = make_client(settings, handler)

    with pytest.raises(LlmInvalidResponseError):
        client.complete_json(SYSTEM_PROMPT, USER_PROMPT, threading.Event(), SCHEMA)


@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
def test_error_status_raises_unavailable(settings: Settings, status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text="error")

    client = make_client(settings, handler)

    with pytest.raises(LlmUnavailableError):
        client.complete_json(SYSTEM_PROMPT, USER_PROMPT, threading.Event(), SCHEMA)


def test_json_mode_failure_raises_invalid_response(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="JSON Mode couldn't be met")

    client = make_client(settings, handler)

    with pytest.raises(LlmInvalidResponseError):
        client.complete_json(SYSTEM_PROMPT, USER_PROMPT, threading.Event(), SCHEMA)


def test_network_error_raises_unavailable(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down", request=request)

    client = make_client(settings, handler)

    with pytest.raises(LlmUnavailableError):
        client.complete_json(SYSTEM_PROMPT, USER_PROMPT, threading.Event(), SCHEMA)


def test_cancelled_before_request_does_not_call_cloudflare(
    settings: Settings,
) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return chat_response(json.dumps({"clips": []}))

    client = make_client(settings, handler)
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(Cancelled):
        client.complete_json(SYSTEM_PROMPT, USER_PROMPT, cancel, SCHEMA)

    assert calls["count"] == 0
