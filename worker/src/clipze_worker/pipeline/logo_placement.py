from __future__ import annotations

import logging
import tempfile
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from ..config import Settings
from ..errors import Cancelled, JobAborted
from .faces import FaceBox, FaceDetector
from .media import ProcessError, ProcessTimeout, _run_process
from .overlays import (
    LOGO_FACE_PAD_RATIO,
    LOGO_MARGIN_RATIO,
    LOGO_MAX_HEIGHT_RATIO,
    LOGO_SAMPLE_COUNT,
    LOGO_WIDTH_RATIO,
)
from .reframe import ClipFramingPlan, CropKeyframe, FramingShot, ShotKind

logger = logging.getLogger(__name__)

DETECT_FRAME_HEIGHT = 360
SAMPLE_FFMPEG_TIMEOUT_SECONDS = 120

LogoCorner = Literal["left", "right"]
Rect = tuple[float, float, float, float]


def logo_box_geometry(canvas_width: int, canvas_height: int) -> tuple[int, int, int]:
    """Return candidate logo box width, height, and margin for a canvas."""

    margin = max(0, round(LOGO_MARGIN_RATIO * canvas_width))
    width = max(1, round(LOGO_WIDTH_RATIO * canvas_width))
    height = max(1, round(LOGO_MAX_HEIGHT_RATIO * canvas_height))

    if canvas_width - 2 * margin > 0:
        width = min(width, canvas_width - 2 * margin)

    return width, height, margin


def logo_overlay_position(
    corner: LogoCorner, canvas_width: int
) -> tuple[int | str, int]:
    _, _, margin = logo_box_geometry(canvas_width, 1)

    if corner == "left":
        return margin, margin

    return f"main_w-overlay_w-{margin}", margin


def _find_shot(framing: ClipFramingPlan | None, at_time: float) -> FramingShot | None:
    if not framing:
        return None

    for shot in framing:
        if shot.start <= at_time < shot.end:
            return shot

    if at_time < framing[0].start:
        return framing[0]

    return framing[-1]


def _interpolate_keyframes(
    keyframes: Sequence[CropKeyframe], local_time: float
) -> tuple[float, float]:
    if not keyframes:
        return 0.0, 0.0

    first = keyframes[0]

    if local_time < first.at or len(keyframes) == 1:
        return float(first.x), float(first.y)

    for current, following in zip(keyframes, keyframes[1:], strict=False):
        if local_time < following.at:
            delta = max(1e-3, following.at - current.at)
            fraction = (local_time - current.at) / delta
            x = current.x + (following.x - current.x) * fraction
            y = current.y + (following.y - current.y) * fraction
            return float(x), float(y)

    last = keyframes[-1]
    return float(last.x), float(last.y)


def _map_contain(
    rect: Rect, target_w: int, target_h: int, src_w: int, src_h: int
) -> Rect:
    x, y, width, height = rect
    scale = min(target_w / src_w, target_h / src_h)
    offset_x = (target_w - src_w * scale) / 2.0
    offset_y = (target_h - src_h * scale) / 2.0
    return (
        x * scale + offset_x,
        y * scale + offset_y,
        width * scale,
        height * scale,
    )


def map_source_rect_to_canvas(
    rect: Rect,
    at_time: float,
    framing: ClipFramingPlan | None,
    target_w: int,
    target_h: int,
    src_w: int,
    src_h: int,
) -> Rect:
    """Map a source-space rect `(x, y, width, height)` to canvas-space coordinates."""

    if target_w <= 0 or target_h <= 0 or src_w <= 0 or src_h <= 0:
        return (0.0, 0.0, 0.0, 0.0)

    x, y, width, height = rect
    shot = _find_shot(framing, at_time)

    if shot is None:
        return _map_contain(rect, target_w, target_h, src_w, src_h)

    if shot.kind is ShotKind.CROP:
        if shot.crop_width <= 0 or shot.crop_height <= 0:
            return _map_contain(rect, target_w, target_h, src_w, src_h)

        local_time = max(0.0, at_time - shot.start)
        crop_x, crop_y = _interpolate_keyframes(shot.keyframes, local_time)
        scale_x = target_w / shot.crop_width
        scale_y = target_h / shot.crop_height
        return (
            (x - crop_x) * scale_x,
            (y - crop_y) * scale_y,
            width * scale_x,
            height * scale_y,
        )

    return _map_contain(rect, target_w, target_h, src_w, src_h)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _rect_from_item(item: object) -> Rect | None:
    if hasattr(item, "x") and hasattr(item, "y"):
        x = item.x  # type: ignore[attr-defined]
        y = item.y  # type: ignore[attr-defined]
        width = item.width  # type: ignore[attr-defined]
        height = item.height  # type: ignore[attr-defined]

        if all(_is_number(value) for value in (x, y, width, height)):
            return (float(x), float(y), float(width), float(height))

        return None

    if (
        isinstance(item, (tuple, list))
        and len(item) == 4
        and all(_is_number(value) for value in item)
    ):
        return (
            float(item[0]),
            float(item[1]),
            float(item[2]),
            float(item[3]),
        )

    return None


def _normalize_samples(samples: Sequence[object]) -> list[list[Rect]]:
    sequence = list(samples)

    if not sequence:
        return []

    if _rect_from_item(sequence[0]) is not None:
        return [[rect] for item in sequence if (rect := _rect_from_item(item))]

    normalized: list[list[Rect]] = []

    for sample in sequence:
        single = _rect_from_item(sample)

        if single is not None:
            normalized.append([single])
            continue

        if isinstance(sample, (tuple, list)):
            rects = [
                rect for item in sample if (rect := _rect_from_item(item)) is not None
            ]
            normalized.append(rects)
        else:
            normalized.append([])

    return normalized


def _expanded_rect(rect: Rect) -> Rect:
    x, y, width, height = rect
    pad_x = width * LOGO_FACE_PAD_RATIO
    pad_y = height * LOGO_FACE_PAD_RATIO
    return (x - pad_x, y - pad_y, width + 2 * pad_x, height + 2 * pad_y)


def _intersects(rect: Rect, box: Rect) -> bool:
    x, y, width, height = rect
    bx, by, bw, bh = box
    return x < bx + bw and x + width > bx and y < by + bh and y + height > by


def choose_logo_corner(
    samples: Sequence[object], canvas_width: int, canvas_height: int
) -> LogoCorner:
    """Pick the top corner with fewer overlapping faces; ties fall back to right."""

    normalized = _normalize_samples(samples)

    if not normalized:
        return "right"

    width, height, margin = logo_box_geometry(canvas_width, canvas_height)
    left_box = (float(margin), float(margin), float(width), float(height))
    right_x = canvas_width - margin - width
    right_box = (float(right_x), float(margin), float(width), float(height))
    left_hits = 0
    right_hits = 0

    for faces in normalized:
        expanded = [_expanded_rect(face) for face in faces]

        if any(_intersects(face, left_box) for face in expanded):
            left_hits += 1

        if any(_intersects(face, right_box) for face in expanded):
            right_hits += 1

    return "left" if left_hits < right_hits else "right"


def detect_logo_corner(
    settings: Settings,
    source_path: Path,
    src_w: int,
    src_h: int,
    clip_start: float,
    clip_end: float,
    framing: ClipFramingPlan | None,
    target_w: int,
    target_h: int,
    detector: FaceDetector,
    cancel: threading.Event,
) -> LogoCorner:
    """Choose a logo corner for one clip; never fails the Job (right on error)."""

    try:
        return _detect_logo_corner(
            settings,
            source_path,
            src_w,
            src_h,
            clip_start,
            clip_end,
            framing,
            target_w,
            target_h,
            detector,
            cancel,
        )
    except (Cancelled, JobAborted):
        raise
    except Exception as error:
        logger.warning(
            "Penentuan pojok logo gagal (%s); memakai kanan atas.",
            type(error).__name__,
        )
        return "right"


def _detect_logo_corner(
    settings: Settings,
    source_path: Path,
    src_w: int,
    src_h: int,
    clip_start: float,
    clip_end: float,
    framing: ClipFramingPlan | None,
    target_w: int,
    target_h: int,
    detector: FaceDetector,
    cancel: threading.Event,
) -> LogoCorner:
    duration = clip_end - clip_start

    if src_w <= 0 or src_h <= 0 or duration <= 0:
        return "right"

    try:
        import cv2
    except Exception:  # pragma: no cover - depends on local install
        return "right"

    count = LOGO_SAMPLE_COUNT
    fps = count / duration
    detect_h = max(2, min(DETECT_FRAME_HEIGHT, src_h) // 2 * 2)
    detect_w = max(2, int(src_w * detect_h / src_h) // 2 * 2)

    with tempfile.TemporaryDirectory(prefix="clipze-logo-") as tmp:
        pattern = str(Path(tmp) / "frame-%05d.jpg")
        args = [
            settings.ffmpeg_path,
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-ss",
            f"{max(0.0, clip_start):.3f}",
            "-t",
            f"{duration:.3f}",
            "-i",
            str(source_path),
            "-an",
            "-vf",
            f"fps={fps:.6f},scale={detect_w}:{detect_h}",
            "-q:v",
            "3",
            pattern,
        ]

        try:
            _run_process(args, cancel, timeout=SAMPLE_FFMPEG_TIMEOUT_SECONDS)
        except (ProcessError, ProcessTimeout) as error:
            logger.warning(
                "Sampling frame logo gagal (%s); memakai kanan atas.",
                type(error).__name__,
            )
            return "right"

        scale_x = src_w / detect_w
        scale_y = src_h / detect_h
        samples: list[list[Rect]] = []
        files = sorted(Path(tmp).glob("frame-*.jpg"))[:count]

        for index, file_path in enumerate(files):
            if cancel.is_set():
                raise Cancelled()

            frame = cv2.imread(str(file_path))

            if frame is None:
                continue

            try:
                detected = detector.detect(frame)
            except Exception:
                detected = []

            at_time = min(
                max(0.0, duration - 1e-3),
                (index + 0.5) * duration / count,
            )
            canvas_rects: list[Rect] = []

            for face in detected:
                source_rect = (
                    face.x * scale_x,
                    face.y * scale_y,
                    face.width * scale_x,
                    face.height * scale_y,
                )
                canvas_rects.append(
                    map_source_rect_to_canvas(
                        source_rect,
                        at_time,
                        framing,
                        target_w,
                        target_h,
                        src_w,
                        src_h,
                    )
                )

            samples.append(canvas_rects)

    return choose_logo_corner(samples, target_w, target_h)


__all__ = [
    "FaceBox",
    "LogoCorner",
    "choose_logo_corner",
    "detect_logo_corner",
    "logo_box_geometry",
    "logo_overlay_position",
    "map_source_rect_to_canvas",
]
