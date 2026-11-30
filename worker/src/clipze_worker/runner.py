from __future__ import annotations

import logging
import queue
import threading

from .config import Settings
from .errors import Cancelled, JobAborted, WorkerError
from .models import JobPayload
from .nestjs import CallbackError
from .paths import ensure_job_dir, remove_temp_files
from .pipeline.factory import PipelineComponents
from .pipeline.orchestrator import process_job
from .protocols import JobCallbacks

logger = logging.getLogger(__name__)

GENERIC_ERROR_MESSAGE = "Terjadi kesalahan saat memproses video."


class DuplicateJobError(Exception):
    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        super().__init__(f"Job {job_id} sedang diproses.")


class JobRunner:
    """Runs one Job at a time on a background thread.

    NestJS already serializes Jobs through its in-memory queue. The Worker
    keeps its own single-thread queue as a safety net so a direct call can
    never run two Whisper/FFmpeg pipelines at once.
    """

    def __init__(
        self,
        settings: Settings,
        components: PipelineComponents,
        callbacks: JobCallbacks,
    ) -> None:
        self._settings = settings
        self._components = components
        self._callbacks = callbacks
        self._queue: queue.Queue[JobPayload | None] = queue.Queue()
        self._lock = threading.Lock()
        self._cancellations: dict[str, threading.Event] = {}
        self._active: dict[str, threading.Event] = {}
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return

            self._stopped.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="clipze-worker-runner",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        self._stopped.set()

        with self._lock:
            events = list(self._cancellations.values())

        for event in events:
            event.set()

        self._queue.put(None)

        thread = self._thread

        if thread is not None:
            thread.join(timeout=15)

        self._components.close()
        self._callbacks.close()

    def submit(self, payload: JobPayload) -> None:
        with self._lock:
            if payload.jobId in self._cancellations:
                raise DuplicateJobError(payload.jobId)

            self._cancellations[payload.jobId] = threading.Event()

        self._queue.put(payload)
        logger.info("Job %s masuk antrean Worker.", payload.jobId)

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            event = self._cancellations.get(job_id)

            if event is None:
                return False

            event.set()
            return True

    def _loop(self) -> None:
        while True:
            if self._stopped.is_set() and self._queue.empty():
                break

            try:
                payload = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue

            try:
                if payload is None:
                    break

                with self._lock:
                    event = self._cancellations.get(payload.jobId)

                    if event is None:
                        continue

                    self._active[payload.jobId] = event

                try:
                    if event.is_set():
                        logger.info(
                            "Job %s dibatalkan sebelum diproses.",
                            payload.jobId,
                        )
                        continue

                    self._run(payload, event)
                finally:
                    with self._lock:
                        self._active.pop(payload.jobId, None)
                        self._cancellations.pop(payload.jobId, None)
            finally:
                self._queue.task_done()

    def _run(self, payload: JobPayload, cancel: threading.Event) -> None:
        job_dir = None
        logger.info("Job %s mulai diproses.", payload.jobId)

        try:
            job_dir = ensure_job_dir(self._settings, payload.jobId)
            process_job(
                self._settings,
                payload,
                self._components,
                self._callbacks,
                cancel,
            )
            logger.info("Job %s selesai.", payload.jobId)
        except (Cancelled, JobAborted) as error:
            logger.info("Job %s dihentikan: %s", payload.jobId, error)

            if job_dir is not None:
                remove_temp_files(job_dir)
        except WorkerError as error:
            logger.warning("Job %s gagal: %s", payload.jobId, error.message)

            if job_dir is not None:
                remove_temp_files(job_dir)

            self._safe_fail(payload.jobId, error.message)
        except Exception:
            logger.exception(
                "Job %s gagal karena kesalahan tak terduga.", payload.jobId
            )

            if job_dir is not None:
                remove_temp_files(job_dir)

            self._safe_fail(payload.jobId, GENERIC_ERROR_MESSAGE)

    def _safe_fail(self, job_id: str, message: str) -> None:
        try:
            self._callbacks.send_fail(job_id, message)
        except (CallbackError, JobAborted) as error:
            logger.warning("Gagal mengirim status error Job %s: %s", job_id, error)
