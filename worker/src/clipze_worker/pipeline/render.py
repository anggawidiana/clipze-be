from __future__ import annotations

import logging
import threading
from pathlib import Path

from ..config import Settings
from ..errors import Cancelled, JobAborted, RenderError, WorkerError
from ..paths import remove_partial_outputs
from ..progress import ProgressReporter
from .faces import YuNetFaceDetector
from .media import create_thumbnail, render_clip, verify_rendered_clip
from .reframe import plan_clip_framing
from .title_card import (
    TitleCardError,
    render_title_card_png,
    resolve_title_card_text,
)
from .types import ClipCandidate, RenderedClip, SourceInfo

logger = logging.getLogger(__name__)

ASPECT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
}
DEFAULT_ASPECT = "9:16"
THUMBNAIL_FILE_NAME = "thumbnail.jpg"
SMART_PLANNING_SHARE = 0.15


def render_clips(
    settings: Settings,
    source: SourceInfo,
    candidates: list[ClipCandidate],
    aspect_ratio: str | None,
    job_dir: Path,
    cancel: threading.Event,
    progress: ProgressReporter,
    framing_mode: str | None = None,
    clip_template: str | None = None,
) -> tuple[list[RenderedClip], str]:
    if not candidates:
        raise RenderError()

    template = clip_template or "none"
    aspect = aspect_ratio or DEFAULT_ASPECT
    width, height = ASPECT_DIMENSIONS.get(aspect, ASPECT_DIMENSIONS[DEFAULT_ASPECT])
    total = len(candidates)
    rendered: list[RenderedClip] = []
    detector: YuNetFaceDetector | None = None

    if framing_mode == "smart" and source.width and source.height:
        detector = YuNetFaceDetector(settings.reframe_face_model_path)

    try:
        for index, candidate in enumerate(candidates):
            if cancel.is_set():
                raise Cancelled()

            file_name = f"clip-{index + 1:02d}.mp4"
            destination = job_dir / file_name
            start = max(0.0, candidate.start)
            end = min(source.duration_seconds, candidate.end)

            if end <= start:
                raise RenderError()

            clip_report = _clip_progress(progress, index, total)
            framing = None
            render_report = clip_report

            if detector is not None and source.width and source.height:
                framing = plan_clip_framing(
                    settings,
                    source.path,
                    source.width,
                    source.height,
                    start,
                    end,
                    (width, height),
                    detector,
                    cancel,
                    _planning_progress(clip_report, SMART_PLANNING_SHARE),
                )

                if framing is not None:
                    render_report = _phase_progress(clip_report, SMART_PLANNING_SHARE)

            banner_path = (
                job_dir / f".banner-{index + 1:02d}.png"
                if template == "title_card"
                else None
            )

            try:
                if banner_path is not None:
                    text = resolve_title_card_text(
                        candidate.hook_title, candidate.title, index + 1
                    )

                    try:
                        overlay = render_title_card_png(
                            text, width, height, banner_path
                        )
                    except TitleCardError as error:
                        logger.warning(
                            "Gagal membuat title card untuk klip %d: %s",
                            index + 1,
                            error,
                        )
                        raise RenderError() from error

                    render_clip(
                        settings,
                        source.path,
                        destination,
                        start,
                        end,
                        width,
                        height,
                        cancel,
                        render_report,
                        framing=framing,
                        overlay_image=overlay.path,
                        overlay_y=overlay.y,
                    )
                else:
                    render_clip(
                        settings,
                        source.path,
                        destination,
                        start,
                        end,
                        width,
                        height,
                        cancel,
                        render_report,
                        framing=framing,
                    )
            finally:
                if banner_path is not None:
                    banner_path.unlink(missing_ok=True)
            verify_rendered_clip(
                settings,
                destination,
                width,
                height,
                end - start,
                cancel,
            )

            rendered.append(
                RenderedClip(
                    order=index + 1,
                    start=start,
                    end=end,
                    title=candidate.title,
                    reason=candidate.reason,
                    score=candidate.score,
                    file_name=file_name,
                    path=destination,
                    caption=candidate.caption,
                    hashtags=candidate.hashtags,
                )
            )

        progress.report("render", 0.92)
        top_clip = rendered[0]
        thumbnail_at = max(0.1, min(top_clip.duration / 2, top_clip.duration - 0.1))
        create_thumbnail(
            settings,
            top_clip.path,
            job_dir / THUMBNAIL_FILE_NAME,
            thumbnail_at,
            cancel,
        )
        progress.report("render", 1.0)
        return rendered, THUMBNAIL_FILE_NAME
    except (Cancelled, JobAborted, WorkerError):
        remove_partial_outputs(job_dir)
        raise
    except Exception:
        logger.exception("Render klip gagal karena kesalahan tak terduga.")
        remove_partial_outputs(job_dir)
        raise RenderError() from None


def _clip_progress(progress: ProgressReporter, index: int, total: int):
    def report(fraction: float) -> None:
        bounded = min(1.0, max(0.0, fraction))
        progress.report("render", ((index + bounded) / total) * 0.9)

    return report


def _planning_progress(clip_report, planning_share: float):
    def report(fraction: float) -> None:
        bounded = min(1.0, max(0.0, fraction))
        clip_report(bounded * planning_share)

    return report


def _phase_progress(clip_report, planning_share: float):
    def report(fraction: float) -> None:
        bounded = min(1.0, max(0.0, fraction))
        clip_report(planning_share + (1.0 - planning_share) * bounded)

    return report
