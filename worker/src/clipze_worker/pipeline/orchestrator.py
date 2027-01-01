from __future__ import annotations

import logging
import threading

from ..config import Settings
from ..errors import Cancelled
from ..models import (
    ClipCallback,
    ClipsCallback,
    CompleteCallback,
    InputType,
    JobPayload,
)
from ..paths import (
    ensure_job_dir,
    remove_source_files,
    remove_source_thumbnail,
    remove_temp_files,
)
from ..progress import ProgressReporter
from ..protocols import JobCallbacks
from .analyze import analyze_transcript
from .factory import PipelineComponents
from .prepare import prepare_source
from .render import DEFAULT_ASPECT, render_clips
from .subtitles import is_supported_subtitle_language
from .transcribe import transcribe_source

logger = logging.getLogger(__name__)

MAX_CALLBACK_CAPTION_CHARS = 1000
SOURCE_CREDIT_PREFIX = "\n\nSumber: "


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _truncate_utf16(text: str, max_units: int) -> str:
    if max_units <= 0:
        return ""

    units = 0
    kept: list[str] = []

    for character in text:
        width = 2 if ord(character) > 0xFFFF else 1

        if units + width > max_units:
            break

        kept.append(character)
        units += width

    return "".join(kept)


def _finalize_caption(caption: str | None, payload: JobPayload) -> str | None:
    if caption is None:
        return None

    if payload.inputType is not InputType.url or not payload.sourceUrl:
        return _truncate_utf16(caption, MAX_CALLBACK_CAPTION_CHARS) or None

    suffix = f"{SOURCE_CREDIT_PREFIX}{payload.sourceUrl}"
    available = MAX_CALLBACK_CAPTION_CHARS - _utf16_len(suffix)

    if available <= 0:
        return _truncate_utf16(suffix, MAX_CALLBACK_CAPTION_CHARS)

    trimmed = _truncate_utf16(caption, available).rstrip()
    return f"{trimmed}{suffix}" if trimmed else None


def process_job(
    settings: Settings,
    payload: JobPayload,
    components: PipelineComponents,
    callbacks: JobCallbacks,
    cancel: threading.Event,
) -> None:
    job_dir = ensure_job_dir(settings, payload.jobId)
    progress = ProgressReporter(callbacks, payload.jobId, cancel)

    if cancel.is_set():
        raise Cancelled()

    language = payload.options.language

    if language == "auto":
        language = None

    source = prepare_source(
        settings,
        payload,
        job_dir,
        components.downloader,
        cancel,
        progress,
    )
    transcript = transcribe_source(
        settings,
        source,
        job_dir,
        language,
        components.transcriber,
        cancel,
        progress,
    )
    subtitle_preset = payload.options.subtitlePreset or "none"

    if subtitle_preset != "none" and not is_supported_subtitle_language(
        transcript.language
    ):
        logger.warning(
            "Subtitle preset %s dilewati karena bahasa transkrip %r tidak "
            "didukung (hanya id/en).",
            subtitle_preset,
            transcript.language,
        )
        subtitle_preset = "none"

    clip_template = payload.options.clipTemplate or "none"
    campaign = payload.options.campaign
    template_uses_hook = (
        campaign is not None
        and campaign.captionMode == "template"
        and campaign.captionTemplate is not None
        and "{hook}" in campaign.captionTemplate
    )
    include_hook_title = clip_template == "title_card" or template_uses_hook
    candidates = analyze_transcript(
        settings,
        transcript,
        payload.options.durationSeconds,
        components.llm,
        cancel,
        progress,
        include_hook_title=include_hook_title,
        campaign=campaign,
    )
    rendered, thumbnail_name = render_clips(
        settings,
        source,
        candidates,
        payload.options.aspectRatio or DEFAULT_ASPECT,
        job_dir,
        cancel,
        progress,
        framing_mode=payload.options.framingMode,
        clip_template=clip_template,
        campaign=campaign,
        subtitle_preset=subtitle_preset,
        transcript=transcript,
    )

    clips = ClipsCallback(
        clips=[
            ClipCallback(
                order=clip.order,
                title=(clip.title or f"Klip {clip.order}")[:200],
                reason=clip.reason,
                score=clip.score,
                startSeconds=round(clip.start, 3),
                endSeconds=round(clip.end, 3),
                fileName=clip.file_name,
                caption=_finalize_caption(clip.caption, payload),
                hashtags=list(clip.hashtags),
            )
            for clip in rendered
        ]
    )

    callbacks.send_clips(payload.jobId, clips)

    title = candidates[0].title or f"Klip {payload.jobId}"
    engine = f"Cloudflare {settings.cloudflare_model}"[:100]

    callbacks.send_complete(
        payload.jobId,
        CompleteCallback(
            title=title[:200],
            thumbnailPath=thumbnail_name,
            engine=engine,
        ),
    )

    remove_source_files(job_dir)
    remove_source_thumbnail(job_dir)
    remove_temp_files(job_dir)
