from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Protocol

from fastapi import Depends, FastAPI, status
from fastapi.responses import JSONResponse

from . import __version__
from .auth import verify_internal_token
from .config import Settings, get_settings
from .models import JOB_ID_PATTERN, AckResponse, JobPayload
from .nestjs import CallbackClient
from .pipeline.factory import build_components
from .runner import DuplicateJobError, JobRunner

logger = logging.getLogger(__name__)


class RunnerLike(Protocol):
    def start(self) -> None: ...

    def stop(self) -> None: ...

    def submit(self, payload: JobPayload) -> None: ...

    def cancel(self, job_id: str) -> bool: ...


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
