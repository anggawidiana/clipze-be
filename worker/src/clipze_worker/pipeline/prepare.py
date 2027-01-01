from __future__ import annotations

import io
import logging
import threading
from pathlib import Path

import httpx

from ..config import Settings
from ..errors import Cancelled, InvalidMediaError, NoAudioError
from ..models import InputType, JobPayload
from ..paths import SOURCE_THUMBNAIL_FILE_NAME, resolve_source_path
from ..progress import ProgressReporter
from .adapters import Downloader
from .media import create_source_thumbnail, probe_media
from .types import SourceInfo

logger = logging.getLogger(__name__)

MAX_THUMBNAIL_BYTES = 10 * 1024 * 1024
THUMBNAIL_DOWNLOAD_TIMEOUT_SECONDS = 15.0


def _download_thumbnail_bytes(
    url: str, cancel: threading.Event
) -> bytes | None:
    if cancel.is_set():
        raise Cancelled()

    try:
        with httpx.Client(
            follow_redirects=True,
            timeout=THUMBNAIL_DOWNLOAD_TIMEOUT_SECONDS,
            headers={"User-Agent": "Mozilla/5.0 (compatible; Clipze)"},
        ) as client:
            response = client.get(url)
    except httpx.HTTPError as error:
        logger.warning("Gagal mengunduh thumbnail sumber: %s", error)
        return None

    if response.status_code >= 400:
        logger.warning(
            "Thumbnail sumber ditolak dengan status %d.", response.status_code
        )
        return None

    content = response.content

    if not content or len(content) > MAX_THUMBNAIL_BYTES:
        return None

    return content


def _encode_thumbnail_jpeg(content: bytes) -> bytes | None:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(content)) as image:
            rgb = image.convert("RGB")
            rgb.thumbnail((640, 640))
            buffer = io.BytesIO()
            rgb.save(buffer, format="JPEG", quality=85)
    except Exception as error:
        logger.warning("Thumbnail sumber tidak dapat diproses: %s", error)
        return None

    jpeg = buffer.getvalue()
    return jpeg or None


def _save_thumbnail_jpeg(content: bytes, destination: Path) -> bool:
    jpeg = _encode_thumbnail_jpeg(content)

    if jpeg is None:
        destination.unlink(missing_ok=True)
        return False

    try:
        destination.write_bytes(jpeg)
    except OSError as error:
        logger.warning("Thumbnail sumber gagal disimpan: %s", error)
        destination.unlink(missing_ok=True)
        return False

    return destination.is_file() and destination.stat().st_size > 0


def _normalize_title(raw_title: object) -> str | None:
    if isinstance(raw_title, str) and raw_title.strip():
        return " ".join(raw_title.split())[:200]

    return None


def _resolve_source_metadata(
    url: str,
    downloader: Downloader,
    cancel: threading.Event,
) -> object | None:
    fetch_metadata = getattr(downloader, "fetch_metadata", None)

    if not callable(fetch_metadata):
        return None

    try:
        return fetch_metadata(url, cancel)
    except Cancelled:
        raise
    except Exception as error:
        logger.warning("Gagal mengambil metadata sumber %s: %s", url, error)
        return None


def _fetch_url_metadata(
    job_dir: Path,
    url: str,
    downloader: Downloader,
    cancel: threading.Event,
) -> tuple[str | None, str | None]:
    """Best-effort source title and thumbnail; failures never fail the Job."""

    metadata = _resolve_source_metadata(url, downloader, cancel)

    if metadata is None:
        return None, None

    title = _normalize_title(getattr(metadata, "title", None))

    thumbnail_path: str | None = None
    thumbnail_url = getattr(metadata, "thumbnail_url", None)

    if isinstance(thumbnail_url, str) and thumbnail_url.strip():
        try:
            content = _download_thumbnail_bytes(thumbnail_url.strip(), cancel)
        except Cancelled:
            raise
        except Exception as error:
            logger.warning("Gagal memproses thumbnail sumber: %s", error)
            content = None

        if content and _save_thumbnail_jpeg(
            content, job_dir / SOURCE_THUMBNAIL_FILE_NAME
        ):
            thumbnail_path = SOURCE_THUMBNAIL_FILE_NAME

    return title, thumbnail_path


def build_source_preview(
    url: str, downloader: Downloader
) -> tuple[str | None, bytes | None]:
    """Best-effort title and JPEG thumbnail for the Pre-processing preview."""

    cancel = threading.Event()
    metadata = _resolve_source_metadata(url, downloader, cancel)

    if metadata is None:
        return None, None

    title = _normalize_title(getattr(metadata, "title", None))
    thumbnail_url = getattr(metadata, "thumbnail_url", None)

    if not isinstance(thumbnail_url, str) or not thumbnail_url.strip():
        return title, None

    try:
        content = _download_thumbnail_bytes(thumbnail_url.strip(), cancel)
    except Exception as error:
        logger.warning("Gagal memproses thumbnail sumber: %s", error)
        return title, None

    if not content:
        return title, None

    return title, _encode_thumbnail_jpeg(content)


def prepare_source(
    settings: Settings,
    payload: JobPayload,
    job_dir: Path,
    downloader: Downloader,
    cancel: threading.Event,
    progress: ProgressReporter,
) -> SourceInfo:
    progress.report("prepare", 0.0)

    title: str | None = None
    thumbnail_path: str | None = None

    if payload.inputType == InputType.url:
        if not payload.sourceUrl:
            raise InvalidMediaError()

        title, thumbnail_path = _fetch_url_metadata(
            job_dir, payload.sourceUrl, downloader, cancel
        )

        if title is not None or thumbnail_path is not None:
            progress.report(
                "prepare",
                0.0,
                title=title,
                thumbnail_path=thumbnail_path,
            )

        if cancel.is_set():
            raise Cancelled()

        source = downloader.download(
            payload.sourceUrl,
            job_dir,
            cancel,
            lambda fraction: progress.report(
                "prepare", 0.1 + 0.7 * min(1.0, max(0.0, fraction))
            ),
        )
    else:
        source = resolve_source_path(settings, payload.jobId, payload.sourcePath)

    if cancel.is_set():
        raise Cancelled()

    progress.report("prepare", 0.85)
    info = probe_media(settings, source, cancel)

    if not info.has_video:
        raise InvalidMediaError()

    if not info.has_audio:
        raise NoAudioError()

    if info.duration_seconds <= 0:
        raise InvalidMediaError()

    if payload.inputType == InputType.upload:
        frame_at = min(1.0, max(0.0, info.duration_seconds / 2))

        if create_source_thumbnail(
            settings,
            source,
            job_dir / SOURCE_THUMBNAIL_FILE_NAME,
            frame_at,
            cancel,
        ):
            thumbnail_path = SOURCE_THUMBNAIL_FILE_NAME

    progress.report(
        "prepare",
        1.0,
        source_duration_seconds=max(1, int(round(info.duration_seconds))),
        thumbnail_path=thumbnail_path,
    )

    return SourceInfo(
        path=source,
        duration_seconds=info.duration_seconds,
        width=info.width,
        height=info.height,
        fps=info.fps,
    )
