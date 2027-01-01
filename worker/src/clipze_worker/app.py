from __future__ import annotations

import base64
import logging
from contextlib import asynccontextmanager
from typing import Protocol

from fastapi import Depends, FastAPI, status
from fastapi.responses import JSONResponse

from . import __version__
from .auth import verify_internal_token
from .config import Settings, get_settings
from .models import (
    JOB_ID_PATTERN,
    AckResponse,
    JobPayload,
    SourcePreviewRequest,
    SourcePreviewResponse,
)
from .nestjs import CallbackClient
from .pipeline.adapters import YtDlpDownloader
from .pipeline.factory import build_components
from .pipeline.prepare import build_source_preview
from .runner import DuplicateJobError, JobRunner

logger = logging.getLogger(__name__)


class RunnerLike(Protocol):
    def start(self) -> None: ...

    def stop(self) -> None: ...

    def submit(self, payload: JobPayload) -> None: ...

    def cancel(self, job_id: str) -> bool: ...


def _mask(value: str) -> str:
    if len(value) <= 4:
        return "***"

    return f"***{value[-4:]}"


def log_effective_settings(settings: Settings, target: logging.Logger) -> None:
    """Logs non-secret runtime configuration so startup can be diagnosed."""

    target.info(
        "Konfigurasi efektif Worker: host=%s port=%d data_dir=%s nestjs_url=%s "
        "whisper_model=%s whisper_compute=%s whisper_device=%s "
        "cloudflare_account_id=%s cloudflare_model=%s llm_chunk_chars=%d "
        "llm_timeout_seconds=%s clip_min_score=%d ffmpeg_path=%s "
        "ffprobe_path=%s callback_timeout_seconds=%s callback_max_retries=%d "
        "callback_backoff_seconds=%s log_level=%s",
        settings.worker_host,
        settings.worker_port,
        settings.data_dir_resolved,
        settings.nestjs_url,
        settings.whisper_model,
        settings.whisper_compute,
        settings.whisper_device,
        _mask(settings.cloudflare_account_id),
        settings.cloudflare_model,
        settings.llm_chunk_chars,
        settings.llm_timeout_seconds,
        settings.clip_min_score,
        settings.ffmpeg_path,
        settings.ffprobe_path,
        settings.callback_timeout_seconds,
        settings.callback_max_retries,
        settings.callback_backoff_seconds,
        settings.log_level,
    )


def create_app(
    settings: Settings | None = None,
    runner: RunnerLike | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()

    if runner is None:
        components = build_components(resolved_settings)
        callbacks = CallbackClient(resolved_settings)
        runner = JobRunner(resolved_settings, components, callbacks)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        log_effective_settings(resolved_settings, logger)
        runner.start()

        try:
            yield
        finally:
            runner.stop()

    app = FastAPI(
        title="Clipze Worker",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.runner = runner

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post(
        "/internal/source-preview",
        response_model=SourcePreviewResponse,
        response_model_exclude_none=True,
    )
    def source_preview(
        payload: SourcePreviewRequest,
        _: None = Depends(verify_internal_token),
    ) -> SourcePreviewResponse:
        title, jpeg = build_source_preview(payload.url, YtDlpDownloader())
        thumbnail_url = (
            f"data:image/jpeg;base64,{base64.b64encode(jpeg).decode('ascii')}"
            if jpeg
            else None
        )
        return SourcePreviewResponse(title=title, thumbnailUrl=thumbnail_url)

    @app.post(
        "/internal/jobs",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=AckResponse,
        response_model_exclude_none=True,
    )
    def submit_job(
        payload: JobPayload,
        _: None = Depends(verify_internal_token),
    ) -> AckResponse | JSONResponse:
        try:
            runner.submit(payload)
        except DuplicateJobError:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "accepted": False,
                    "message": "Job sedang diproses.",
                },
            )

        return AckResponse(accepted=True)

    @app.post(
        "/internal/jobs/{job_id}/cancel",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=AckResponse,
        response_model_exclude_none=True,
    )
    def cancel_job(
        job_id: str,
        _: None = Depends(verify_internal_token),
    ) -> AckResponse | JSONResponse:
        if not JOB_ID_PATTERN.fullmatch(job_id) or not runner.cancel(job_id):
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content={
                    "accepted": False,
                    "message": "Job tidak ditemukan.",
                },
            )

        return AckResponse(accepted=True)

    return app
