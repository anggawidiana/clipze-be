from __future__ import annotations

MAX_ERROR_MESSAGE_LENGTH = 500


class WorkerError(Exception):
    """An expected pipeline failure with a safe user-facing message."""

    default_message = "Terjadi kesalahan saat memproses video."

    def __init__(self, message: str | None = None) -> None:
        safe_message = (message or self.default_message).strip()
        if not safe_message:
            safe_message = self.default_message
        self.message = safe_message[:MAX_ERROR_MESSAGE_LENGTH]
        super().__init__(self.message)


class SourceNotFoundError(WorkerError):
    default_message = "File sumber tidak ditemukan."


class InvalidMediaError(WorkerError):
    default_message = "File bukan video atau audio yang valid."


class DownloadError(WorkerError):
    default_message = "Video tidak dapat diunduh dari tautan yang diberikan."


class NoAudioError(WorkerError):
    default_message = (
        "Video tidak memiliki audio sehingga tidak ada ucapan yang bisa dianalisis."
    )


class NoSpeechError(WorkerError):
    default_message = "Tidak ada ucapan yang terdeteksi pada video."


class LlmUnavailableError(WorkerError):
    default_message = "Layanan analisis AI (Ollama) tidak berjalan."


class LlmInvalidResponseError(WorkerError):
    default_message = "Analisis AI gagal menghasilkan klip yang valid."


class NoClipAboveThresholdError(WorkerError):
    default_message = (
        "Tidak ada momen yang memenuhi ambang kualitas. "
        "Coba video lain atau pilih durasi klip yang berbeda."
    )


class RenderError(WorkerError):
    default_message = "Gagal merender klip video."


class ProcessingTimeoutError(WorkerError):
    default_message = "Pemrosesan video melebihi batas waktu."


class JobAborted(Exception):
    """NestJS no longer accepts updates for the Job (finished or cancelled)."""


class Cancelled(Exception):
    """The Job was cancelled through the internal cancel endpoint."""
