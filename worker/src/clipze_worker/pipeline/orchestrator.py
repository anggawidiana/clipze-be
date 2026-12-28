from __future__ import annotations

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
    remove_temp_files,
)
from ..progress import ProgressReporter
from ..protocols import JobCallbacks
from .analyze import analyze_transcript
from .factory import PipelineComponents
from .prepare import prepare_source
from .render import DEFAULT_ASPECT, render_clips
from .transcribe import transcribe_source

MAX_CALLBACK_CAPTION_CHARS = 1000
SOURCE_CREDIT_PREFIX = "\n\nSumber: "


def _finalize_caption(caption: str | None, payload: JobPayload) -> str | None:
    if caption is None:
        return None

    if payload.inputType is not InputType.url or not payload.sourceUrl:
        return caption[:MAX_CALLBACK_CAPTION_CHARS] or None

    suffix = f"{SOURCE_CREDIT_PREFIX}{payload.sourceUrl}"
    available = MAX_CALLBACK_CAPTION_CHARS - len(suffix)

    if available <= 0:
        return suffix[:MAX_CALLBACK_CAPTION_CHARS]

    trimmed = caption[:available].rstrip()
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
    clip_template = payload.options.clipTemplate or "none"
    candidates = analyze_transcript(
        settings,
        transcript,
        payload.options.durationSeconds,
        components.llm,
        cancel,
        progress,
        include_hook_title=clip_template == "title_card",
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
    remove_temp_files(job_dir)
