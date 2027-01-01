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
from .types import SourceMetadata, Transcript, TranscriptSegment, TranscriptWord

logger = logging.getLogger(__name__)

_WHISPER_INITIAL_PROMPTS: dict[str, str] = {
    "id": (
        "Ini adalah transkrip podcast berbahasa Indonesia dengan ejaan, "
        "huruf kapital, dan tanda baca yang benar."
    ),
    "en": (
        "This is a transcript of an English-language podcast with correct "
        "spelling, capitalization, and punctuation."
    ),
}


def initial_prompt_for_language(language: str | None) -> str | None:
    if not isinstance(language, str):
        return None

    return _WHISPER_INITIAL_PROMPTS.get(language.strip().lower())


class Downloader(Protocol):
    def fetch_metadata(
        self, url: str, cancel: threading.Event
    ) -> SourceMetadata | None: ...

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


def _pick_thumbnail_url(info: dict[str, Any]) -> str | None:
    thumbnail = info.get("thumbnail")

    if isinstance(thumbnail, str) and thumbnail.strip():
        return thumbnail.strip()

    thumbnails = info.get("thumbnails")

    if isinstance(thumbnails, list):
        for item in reversed(thumbnails):
            if isinstance(item, dict):
                url = item.get("url")

                if isinstance(url, str) and url.strip():
                    return url.strip()

    return None


class YtDlpDownloader:
    """Downloads a public video URL into the Job directory with yt-dlp."""

    def fetch_metadata(
        self, url: str, cancel: threading.Event
    ) -> SourceMetadata | None:
        """Reads the source video title and thumbnail URL without downloading."""

        import yt_dlp

        if cancel.is_set():
            raise Cancelled()

        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "socket_timeout": 30,
        }

        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as error:
            logger.warning("yt-dlp gagal mengambil metadata %s: %s", url, error)
            return None

        if cancel.is_set():
            raise Cancelled()

        if not isinstance(info, dict):
            return None

        raw_title = info.get("title")
        title = (
            " ".join(raw_title.split())[:200]
            if isinstance(raw_title, str) and raw_title.strip()
            else None
        )

        return SourceMetadata(
            title=title,
            thumbnail_url=_pick_thumbnail_url(info),
        )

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
        options: dict[str, Any] = {
            "language": language,
            "word_timestamps": True,
            "vad_filter": True,
            "beam_size": 5,
            "condition_on_previous_text": False,
        }
        initial_prompt = initial_prompt_for_language(language)

        if initial_prompt is not None:
            options["initial_prompt"] = initial_prompt

        segments_iter, info = model.transcribe(str(audio_path), **options)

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


class CloudflareClient:
    """Calls a Cloudflare Workers AI chat model and returns a JSON object."""

    API_BASE_URL = "https://api.cloudflare.com/client/v4/accounts"

    # Hard ceiling for one chunk response. The schema already limits the
    # number of clips and field lengths; this keeps a single request bounded.
    # Two clips per chunk may each carry a ~300 character caption and up to
    # 10 hashtags on top of title/reason/hook_title, so keep enough headroom.
    MAX_RESPONSE_TOKENS = 1536

    def __init__(
        self,
        settings: Settings,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._client = httpx.Client(
            timeout=httpx.Timeout(settings.llm_timeout_seconds, connect=10.0),
            transport=transport,
        )

    @property
    def endpoint_url(self) -> str:
        return (
            f"{self.API_BASE_URL}/{self._settings.cloudflare_account_id}"
            "/ai/v1/chat/completions"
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

        if response_schema is not None:
            response_format = {
                "type": "json_schema",
                "json_schema": response_schema,
            }
        else:
            response_format = {"type": "json_object"}

        payload = {
            "model": self._settings.cloudflare_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "response_format": response_format,
            "temperature": 0.2,
            "max_tokens": self.MAX_RESPONSE_TOKENS,
        }
        headers = {
            "Authorization": (
                f"Bearer {self._settings.cloudflare_api_token.get_secret_value()}"
            ),
            "Content-Type": "application/json",
        }

        try:
            response = self._client.post(
                self.endpoint_url, json=payload, headers=headers
            )
        except httpx.HTTPError as error:
            raise LlmUnavailableError() from error

        if response.status_code >= 400:
            logger.warning(
                "Cloudflare Workers AI mengembalikan status %d: %s",
                response.status_code,
                response.text[:1000],
            )

            if "json mode couldn't be met" in response.text.lower():
                raise LlmInvalidResponseError()

            raise LlmUnavailableError()

        try:
            data = response.json()
        except ValueError as error:
            raise LlmInvalidResponseError() from error

        choices = data.get("choices") if isinstance(data, dict) else None
        choice = choices[0] if isinstance(choices, list) and choices else None
        message = choice.get("message") if isinstance(choice, dict) else None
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
