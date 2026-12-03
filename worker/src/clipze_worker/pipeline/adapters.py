from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import httpx

from ..config import Settings
from ..errors import (
    Cancelled,
    DownloadError,
    LlmInvalidResponseError,
    LlmUnavailableError,
    NoSpeechError,
)
from .types import Transcript, TranscriptSegment, TranscriptWord

logger = logging.getLogger(__name__)


class Downloader(Protocol):
    def download(
        self,
        url: str,
        job_dir: Path,
        cancel: threading.Event,
        on_fraction: Callable[[float], None],
    ) -> Path: ...


class Transcriber(Protocol):
    def transcribe(
        self,
        audio_path: Path,
        language: str | None,
        duration_seconds: float,
        cancel: threading.Event,
        on_fraction: Callable[[float], None],
    ) -> Transcript: ...


class LlmClient(Protocol):
    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        cancel: threading.Event,
        response_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...


class _DownloadCancelled(Exception):
    pass


class YtDlpDownloader:
    """Downloads a public video URL into the Job directory with yt-dlp."""

    def download(
        self,
        url: str,
        job_dir: Path,
        cancel: threading.Event,
        on_fraction: Callable[[float], None],
    ) -> Path:
        import yt_dlp

        job_dir.mkdir(parents=True, exist_ok=True)

        for old_file in job_dir.glob("source.*"):
            if old_file.is_file():
                old_file.unlink(missing_ok=True)

        def progress_hook(status: dict[str, Any]) -> None:
            if cancel.is_set():
                raise _DownloadCancelled()

            state = status.get("status")

            if state == "downloading":
                total = status.get("total_bytes") or status.get("total_bytes_estimate")
                downloaded = status.get("downloaded_bytes")

                if total and downloaded:
                    on_fraction(min(1.0, float(downloaded) / float(total)))
            elif state == "finished":
                on_fraction(1.0)

        options: dict[str, Any] = {
            "outtmpl": str(job_dir / "source.%(ext)s"),
            "format": ("bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"),
            "merge_output_format": "mp4",
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "overwrites": True,
            "retries": 3,
            "fragment_retries": 3,
            "socket_timeout": 30,
            "progress_hooks": [progress_hook],
        }

        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([url])
        except _DownloadCancelled:
            raise Cancelled() from None
        except Exception as error:
            logger.warning("yt-dlp gagal mengunduh %s: %s", url, error)
            raise DownloadError() from error

        candidates = [
            path
            for path in job_dir.glob("source.*")
            if path.is_file() and not path.name.endswith((".part", ".ytdl", ".temp"))
        ]

        if not candidates:
            raise DownloadError()

        return max(candidates, key=lambda path: path.stat().st_size)


class WhisperTranscriber:
    """Transcribes audio with faster-whisper and keeps word timestamps."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._model: Any | None = None

    def _get_model(self) -> Any:
        if self._model is None:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self._settings.whisper_model,
                device=self._settings.whisper_device,
                compute_type=self._settings.whisper_compute,
            )

        return self._model

    def transcribe(
        self,
        audio_path: Path,
        language: str | None,
        duration_seconds: float,
        cancel: threading.Event,
        on_fraction: Callable[[float], None],
    ) -> Transcript:
        model = self._get_model()
        segments_iter, info = model.transcribe(
            str(audio_path),
            language=language,
            word_timestamps=True,
            vad_filter=True,
            beam_size=5,
            condition_on_previous_text=False,
        )

        segments: list[TranscriptSegment] = []
        words: list[TranscriptWord] = []
        total = float(getattr(info, "duration", 0.0) or duration_seconds)

        for segment in segments_iter:
            if cancel.is_set():
                raise Cancelled()

            text = (segment.text or "").strip()

            if text:
                segments.append(
                    TranscriptSegment(
                        id=len(segments),
                        start=float(segment.start),
                        end=float(segment.end),
                        text=text,
                    )
                )

            for word in getattr(segment, "words", None) or []:
                word_text = (word.word or "").strip()

                if word_text and word.start is not None and word.end is not None:
                    words.append(
                        TranscriptWord(
                            start=float(word.start),
                            end=float(word.end),
                            word=word_text,
                        )
                    )

            if total > 0 and segment.end:
                on_fraction(min(1.0, float(segment.end) / total))

        if not segments:
            raise NoSpeechError()

        if total <= 0:
            total = max(segment.end for segment in segments)

        on_fraction(1.0)

        detected_language = getattr(info, "language", None) or language

        return Transcript(
            language=detected_language,
            duration=total,
            segments=tuple(segments),
            words=tuple(words),
        )


class OllamaClient:
    """Calls a local Ollama model and returns a JSON object."""

    # Hard ceiling for one chunk response. At the measured CPU throughput
    # (~6 tokens/second) this keeps a single request well under the Ollama
    # timeout instead of letting the model generate until it is cut off.
    MAX_RESPONSE_TOKENS = 768

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client = httpx.Client(
            base_url=settings.ollama_url.rstrip("/"),
            timeout=httpx.Timeout(settings.ollama_timeout_seconds, connect=10.0),
        )

    def close(self) -> None:
        self._client.close()

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        cancel: threading.Event,
        response_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if cancel.is_set():
            raise Cancelled()

        payload = {
            "model": self._settings.ollama_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "format": response_schema if response_schema is not None else "json",
            "options": {
                "temperature": 0.2,
                "num_ctx": self._settings.llm_num_ctx,
                "num_predict": self.MAX_RESPONSE_TOKENS,
            },
        }

        try:
            response = self._client.post("/api/chat", json=payload)
        except httpx.HTTPError as error:
            raise LlmUnavailableError() from error

        if response.status_code >= 400:
            logger.warning(
                "Ollama mengembalikan status %d: %s",
                response.status_code,
                response.text[:1000],
            )
            raise LlmUnavailableError()

        try:
            data = response.json()
        except ValueError as error:
            raise LlmInvalidResponseError() from error

        message = data.get("message") if isinstance(data, dict) else None
        content = message.get("content") if isinstance(message, dict) else None

        if not isinstance(content, str) or not content.strip():
            raise LlmInvalidResponseError()

        return _parse_json_object(content)


def _parse_json_object(content: str) -> dict[str, Any]:
    text = content.strip()

    if text.startswith("```"):
        lines = text.splitlines()

        if lines and lines[0].startswith("```"):
            lines = lines[1:]

        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]

        text = "\n".join(lines).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")

        if start == -1 or end <= start:
            raise LlmInvalidResponseError() from None

        try:
            parsed = json.loads(text[start : end + 1])
        except json.JSONDecodeError as error:
            raise LlmInvalidResponseError() from error

    if not isinstance(parsed, dict):
        raise LlmInvalidResponseError()

    return parsed
