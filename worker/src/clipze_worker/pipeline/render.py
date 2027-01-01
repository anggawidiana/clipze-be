from __future__ import annotations

import logging
import threading
from pathlib import Path

from ..config import Settings
from ..errors import Cancelled, JobAborted, RenderError, WorkerError
from ..models import CampaignCtaTiming, CampaignOptions
from ..paths import remove_partial_outputs
from ..progress import ProgressReporter
from .faces import YuNetFaceDetector
from .logo_placement import detect_logo_corner, logo_overlay_position
from .media import create_thumbnail, render_clip, verify_rendered_clip
from .overlays import (
    CTA_END_SECONDS,
    POSTER_END_SECONDS,
    OverlayError,
    OverlaySpec,
    enable_from,
    enable_until,
    end_window_start,
    hook_window_seconds,
    render_cta_png,
)
from .reframe import build_blur_fill_plan, plan_clip_framing
from .subtitles import (
    DEFAULT_SUBTITLE_FONT_DIR,
    SUBTITLE_PRESETS,
    SubtitleError,
    write_clip_subtitles,
)
from .title_card import (
    TitleCardError,
    render_title_card_png,
    resolve_title_card_text,
)
from .types import ClipCandidate, RenderedClip, SourceInfo, Transcript

logger = logging.getLogger(__name__)

ASPECT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
}
DEFAULT_ASPECT = "9:16"
THUMBNAIL_FILE_NAME = "thumbnail.jpg"
SMART_PLANNING_SHARE = 0.15
OVERLAY_TEMP_PATTERNS = (".banner-*.png", ".overlay-*.png", ".sub-*.ass")


def _cleanup_overlay_temp_files(job_dir: Path) -> None:
    for pattern in OVERLAY_TEMP_PATTERNS:
        for path in job_dir.glob(pattern):
            if path.is_file():
                path.unlink(missing_ok=True)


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
    campaign: CampaignOptions | None = None,
    subtitle_preset: str | None = None,
    transcript: Transcript | None = None,
) -> tuple[list[RenderedClip], str]:
    if not candidates:
        raise RenderError()

    template = clip_template or "none"
    caption_preset = subtitle_preset or "none"

    if caption_preset not in SUBTITLE_PRESETS:
        raise RenderError("Preset subtitle tidak dikenal.")

    aspect = aspect_ratio or DEFAULT_ASPECT
    width, height = ASPECT_DIMENSIONS.get(aspect, ASPECT_DIMENSIONS[DEFAULT_ASPECT])
    total = len(candidates)
    rendered: list[RenderedClip] = []
    detector: YuNetFaceDetector | None = None
    has_logo = campaign is not None and bool(campaign.logoFile)
    cta_spec: OverlaySpec | None = None

    if (framing_mode == "smart" or has_logo) and source.width and source.height:
        detector = YuNetFaceDetector(settings.reframe_face_model_path)

    try:
        if campaign is not None and campaign.ctaText:
            try:
                cta_spec = render_cta_png(
                    campaign.ctaText,
                    width,
                    height,
                    job_dir / ".overlay-cta.png",
                )
            except OverlayError as error:
                logger.warning("Gagal membuat overlay CTA: %s", error)
                raise RenderError() from error

        logo_path: Path | None = None
        poster_path: Path | None = None

        if campaign is not None and campaign.logoFile:
            logo_path = job_dir / campaign.logoFile

            if not logo_path.is_file():
                raise RenderError(
                    "Aset logo campaign tidak ditemukan saat merender video."
                )

        if campaign is not None and campaign.posterFile:
            poster_path = job_dir / campaign.posterFile

            if not poster_path.is_file():
                raise RenderError(
                    "Aset poster campaign tidak ditemukan saat merender video."
                )

        for index, candidate in enumerate(candidates):
            if cancel.is_set():
                raise Cancelled()

            file_name = f"clip-{index + 1:02d}.mp4"
            destination = job_dir / file_name
            start = max(0.0, candidate.start)
            end = min(source.duration_seconds, candidate.end)

            if end <= start:
                raise RenderError()

            clip_duration = end - start
            clip_report = _clip_progress(progress, index, total)
            caption_end = clip_duration

            if poster_path is not None:
                caption_end = end_window_start(clip_duration, POSTER_END_SECONDS)

            framing = None
            render_report = clip_report

            if framing_mode == "blur":
                framing = build_blur_fill_plan(clip_duration)
            elif (
                framing_mode == "smart"
                and detector is not None
                and source.width
                and source.height
            ):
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
            subtitle_path: Path | None = None
            overlays: list[OverlaySpec] = []

            try:
                if banner_path is not None:
                    text = resolve_title_card_text(
                        candidate.hook_title, candidate.title, index + 1
                    )

                    try:
                        title_overlay = render_title_card_png(
                            text, width, height, banner_path
                        )
                    except TitleCardError as error:
                        logger.warning(
                            "Gagal membuat title card untuk klip %d: %s",
                            index + 1,
                            error,
                        )
                        raise RenderError() from error

                    title_enable = None

                    if campaign is not None and campaign.hookMaxPercent is not None:
                        hook_seconds = hook_window_seconds(
                            clip_duration, campaign.hookMaxPercent
                        )

                        if hook_seconds < clip_duration - 1e-6:
                            title_enable = enable_until(hook_seconds)

                    overlays.append(
                        OverlaySpec(
                            path=title_overlay.path,
                            x=0,
                            y=title_overlay.y,
                            enable=title_enable,
                        )
                    )

                if logo_path is not None and campaign is not None:
                    corner = "right"

                    if detector is not None and source.width and source.height:
                        corner = detect_logo_corner(
                            settings,
                            source.path,
                            source.width,
                            source.height,
                            start,
                            end,
                            framing,
                            width,
                            height,
                            detector,
                            cancel,
                        )

                    logo_x, logo_y = logo_overlay_position(corner, width)
                    overlays.append(
                        OverlaySpec(
                            path=logo_path,
                            x=logo_x,
                            y=logo_y,
                            enable=None,
                            fit="logo",
                        )
                    )

                if poster_path is not None:
                    poster_start = end_window_start(clip_duration, POSTER_END_SECONDS)
                    poster_enable = (
                        enable_from(poster_start) if poster_start > 0 else None
                    )
                    overlays.append(
                        OverlaySpec(
                            path=poster_path,
                            x=0,
                            y=0,
                            enable=poster_enable,
                            fit="fullscreen",
                        )
                    )

                if cta_spec is not None and campaign is not None:
                    cta_enable = None

                    if campaign.ctaTiming is not CampaignCtaTiming.full:
                        cta_start = end_window_start(clip_duration, CTA_END_SECONDS)

                        if cta_start > 0:
                            cta_enable = enable_from(cta_start)

                    overlays.append(
                        OverlaySpec(
                            path=cta_spec.path,
                            x=0,
                            y=0,
                            enable=cta_enable,
                        )
                    )

                subtitle_file: Path | None = None

                if (
                    caption_preset != "none"
                    and transcript is not None
                    and caption_end > 0
                ):
                    subtitle_path = job_dir / f".sub-{index + 1:02d}.ass"
                    cta_active = cta_spec is not None
                    cta_timing = (
                        "full"
                        if campaign is not None
                        and campaign.ctaTiming is CampaignCtaTiming.full
                        else "end"
                    )

                    try:
                        subtitle_file = write_clip_subtitles(
                            transcript,
                            preset=caption_preset,
                            clip_start=start,
                            clip_end=end,
                            width=width,
                            height=height,
                            destination=subtitle_path,
                            caption_end=caption_end,
                            cta_active=cta_active,
                            cta_timing=cta_timing,
                            cta_content_top=(
                                cta_spec.content_top if cta_spec is not None else None
                            ),
                        )
                    except SubtitleError as error:
                        logger.warning(
                            "Gagal membuat subtitle untuk klip %d: %s",
                            index + 1,
                            error,
                        )
                        raise RenderError(
                            "Gagal membuat subtitle untuk klip."
                        ) from error

                render_kwargs: dict[str, object] = {
                    "framing": framing,
                    "overlays": overlays,
                }

                if subtitle_file is not None:
                    render_kwargs["subtitle_file"] = subtitle_file
                    render_kwargs["subtitle_fonts_dir"] = DEFAULT_SUBTITLE_FONT_DIR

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
                    **render_kwargs,
                )
            finally:
                if banner_path is not None:
                    banner_path.unlink(missing_ok=True)
                if subtitle_path is not None:
                    subtitle_path.unlink(missing_ok=True)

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
    finally:
        _cleanup_overlay_temp_files(job_dir)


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
