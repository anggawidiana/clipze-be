from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from .config import Settings
from .errors import JobAborted
from .models import (
    ClipsCallback,
    CompleteCallback,
    FailCallback,
    ProgressCallback,
)

logger = logging.getLogger(__name__)


class CallbackError(Exception):
    """The NestJS callback could not be delivered."""


class CallbackClient:
    """Posts Worker updates to the internal NestJS endpoints."""

    def __init__(
        self,
        settings: Settings,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._client = httpx.Client(
            base_url=settings.nestjs_url.rstrip("/"),
            headers={"x-internal-token": settings.internal_api_token},
            timeout=httpx.Timeout(settings.callback_timeout_seconds),
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def send_progress(self, job_id: str, update: ProgressCallback) -> None:
        ack = self._post(
            f"/internal/jobs/{job_id}/progress",
            update.model_dump(exclude_none=True),
        )

        if ack.get("accepted") is False or ack.get("status") == "error":
            raise JobAborted(
                f"Job {job_id} tidak lagi menerima progres (status="
                f"{ack.get('status', 'ignored')})."
            )

    def send_clips(self, job_id: str, clips: ClipsCallback) -> None:
        ack = self._post(
            f"/internal/jobs/{job_id}/clips",
            clips.model_dump(exclude_none=True),
        )

        if ack.get("accepted") is False:
            raise JobAborted(f"Job {job_id} tidak lagi menerima klip.")

    def send_complete(self, job_id: str, result: CompleteCallback) -> None:
        ack = self._post(
            f"/internal/jobs/{job_id}/complete",
            result.model_dump(exclude_none=True),
        )

        if ack.get("accepted") is False:
            logger.warning(
                "Penyelesaian Job %s diabaikan karena Job tidak sedang diproses.",
                job_id,
            )

    def send_fail(self, job_id: str, message: str) -> None:
        ack = self._post(
            f"/internal/jobs/{job_id}/fail",
            FailCallback(message=message).model_dump(exclude_none=True),
        )

        if ack.get("accepted") is False:
            logger.warning(
                "Kegagalan Job %s diabaikan karena Job sudah selesai.",
                job_id,
            )

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        attempts = 1 + max(0, self._settings.callback_max_retries)
        delay = max(0.0, self._settings.callback_backoff_seconds)
        last_error: Exception | None = None

        for attempt in range(1, attempts + 1):
            try:
                response = self._client.post(path, json=payload)
            except httpx.HTTPError as error:
                last_error = error
                logger.warning(
                    "Callback %s gagal (percobaan %d/%d): %s",
                    path,
                    attempt,
                    attempts,
                    error,
                )
            else:
                if response.status_code < 500:
                    if response.status_code >= 400:
                        raise CallbackError(
                            f"Callback {path} ditolak dengan status "
                            f"{response.status_code}."
                        )

                    return self._decode(response, path)

                last_error = CallbackError(
                    f"Callback {path} mengembalikan status {response.status_code}."
                )
                logger.warning(
                    "Callback %s gagal (percobaan %d/%d): status %d",
                    path,
                    attempt,
                    attempts,
                    response.status_code,
                )

            if attempt < attempts:
                time.sleep(delay)
                delay *= 2

        raise CallbackError(
            f"Callback {path} gagal setelah {attempts} percobaan."
        ) from last_error

    @staticmethod
    def _decode(response: httpx.Response, path: str) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError:
            logger.warning("Callback %s mengembalikan JSON tidak valid.", path)
            return {}

        return data if isinstance(data, dict) else {}
