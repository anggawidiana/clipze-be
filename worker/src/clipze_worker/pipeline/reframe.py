from __future__ import annotations

import logging
import math
import re
import tempfile
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from ..config import Settings
from ..errors import Cancelled
from .faces import FaceBox, FaceDetector
from .media import ProcessError, ProcessTimeout, _run_process

logger = logging.getLogger(__name__)

# Framing heuristics. Kept as constants until real test-set calibration needs
# different values per installation.
SCENE_THRESHOLD = 0.30
MIN_SHOT_SECONDS = 0.5
MIN_FACE_HEIGHT_RATIO = 0.04
FACE_MARGIN_RATIO = 0.20
SMOOTHING_ALPHA = 0.35
DEAD_ZONE_RATIO = 0.02
MAX_KEYFRAMES = 120
BLUR_DOWNSCALE = 4
DETECT_FRAME_HEIGHT = 360
PLAN_FFMPEG_TIMEOUT_SECONDS = 120

_PTS_TIME_PATTERN = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")


class ShotKind(StrEnum):
    CROP = "crop"
    BLUR_FILL = "blur_fill"


@dataclass(frozen=True)
class CropKeyframe:
    """Crop window position at a clip-relative timestamp (seconds)."""

    at: float
    x: int
    y: int


@dataclass(frozen=True)
class FramingShot:
    start: float
    end: float
    kind: ShotKind
    crop_width: int
    crop_height: int
    keyframes: tuple[CropKeyframe, ...] = ()


ClipFramingPlan = tuple[FramingShot, ...]


@dataclass(frozen=True)
class SampledFaces:
    """Faces detected in one sampled frame, in source pixels."""

    at: float
    faces: tuple[FaceBox, ...]


def compute_base_crop(
    src_w: int, src_h: int, target_w: int, target_h: int
) -> tuple[int, int]:
    """Largest even-sized crop with the target aspect ratio inside the source."""
    if src_w <= 0 or src_h <= 0 or target_w <= 0 or target_h <= 0:
        raise ValueError("Dimensi sumber dan target harus positif.")

    target_aspect = target_w / target_h
    source_aspect = src_w / src_h

    if source_aspect > target_aspect:
        base_h = max(2, _floor_even(src_h))
        base_w = max(2, _floor_even(base_h * target_aspect))
        base_w = min(base_w, _floor_even(src_w))
    else:
        base_w = max(2, _floor_even(src_w))
        base_h = max(2, _floor_even(base_w / target_aspect))
        base_h = min(base_h, _floor_even(src_h))

    return base_w, base_h


def build_blur_fill_plan(duration: float) -> ClipFramingPlan:
    """Whole-clip blur-fill framing without zooming the source content.

    The full source frame is fitted inside the canvas and centered over a
    blurred, cropped copy of the same video filling the background.
    """
    if duration <= 0:
        return ()

    return (
        FramingShot(
            start=0.0,
            end=duration,
            kind=ShotKind.BLUR_FILL,
            crop_width=0,
            crop_height=0,
        ),
    )


def plan_clip_framing(
    settings: Settings,
    source_path: Path,
    src_w: int,
    src_h: int,
    clip_start: float,
    clip_end: float,
    target_size: tuple[int, int],
    detector: FaceDetector,
    cancel: threading.Event,
    on_fraction: Callable[[float], None] | None = None,
) -> ClipFramingPlan | None:
    """Builds a per-shot framing plan for one clip.

    Returns `None` when planning fails for an unexpected reason; the caller
    then renders the clip with the legacy letterbox filter. `Cancelled` is
    always propagated.
    """
    try:
        return _plan_clip_framing(
            settings,
            source_path,
            src_w,
            src_h,
            clip_start,
            clip_end,
            target_size,
            detector,
            cancel,
            on_fraction,
        )
    except Cancelled:
        raise
    except Exception as error:
        logger.warning(
            "Perencanaan smart reframe gagal (%s); klip memakai mode pad.",
            type(error).__name__,
        )
        return None


def _plan_clip_framing(
    settings: Settings,
    source_path: Path,
    src_w: int,
    src_h: int,
    clip_start: float,
    clip_end: float,
    target_size: tuple[int, int],
    detector: FaceDetector,
    cancel: threading.Event,
    on_fraction: Callable[[float], None] | None,
) -> ClipFramingPlan | None:
    duration = clip_end - clip_start
    target_w, target_h = target_size

    if src_w <= 0 or src_h <= 0 or duration <= 0 or target_w <= 0 or target_h <= 0:
        return None

    base_w, base_h = compute_base_crop(src_w, src_h, target_w, target_h)

    if _is_identity_crop(base_w, base_h, src_w, src_h):
        full_w = _floor_even(src_w)
        full_h = _floor_even(src_h)
        return (
            FramingShot(
                start=0.0,
                end=duration,
                kind=ShotKind.CROP,
                crop_width=full_w,
                crop_height=full_h,
                keyframes=(CropKeyframe(at=0.0, x=0, y=0),),
            ),
        )

    shots = detect_shots(settings, source_path, clip_start, clip_end, cancel)
    planned: list[FramingShot] = []

    for index, (shot_start, shot_end) in enumerate(shots):
        if cancel.is_set():
            raise Cancelled()

        samples = _sample_shot_faces(
            settings,
            source_path,
            clip_start,
            shot_start,
            shot_end,
            src_w,
            src_h,
            detector,
            cancel,
        )
        planned.append(
            plan_shot(samples, shot_start, shot_end, base_w, base_h, src_w, src_h)
        )

        if on_fraction is not None:
            on_fraction((index + 1) / len(shots))

    return tuple(planned)


def detect_shots(
    settings: Settings,
    source_path: Path,
    clip_start: float,
    clip_end: float,
    cancel: threading.Event,
) -> list[tuple[float, float]]:
    """Finds shot boundaries inside the clip using FFmpeg scene detection."""
    duration = clip_end - clip_start

    if duration <= 0:
        return []

    args = [
        settings.ffmpeg_path,
        "-hide_banner",
        "-nostdin",
        "-ss",
        f"{max(0.0, clip_start):.3f}",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(source_path),
        "-an",
        "-vf",
        f"select='gt(scene,{SCENE_THRESHOLD})',metadata=print",
        "-f",
        "null",
        "-",
    ]

    try:
        output = _run_process(args, cancel, timeout=PLAN_FFMPEG_TIMEOUT_SECONDS)
    except (ProcessError, ProcessTimeout) as error:
        logger.warning(
            "Deteksi scene gagal (%s); memakai satu shot.", type(error).__name__
        )
        return [(0.0, duration)]

    return parse_scene_times(output, duration)


def parse_scene_times(output: str, duration: float) -> list[tuple[float, float]]:
    """Converts FFmpeg `pts_time` lines into contiguous shot ranges."""
    if duration <= 0:
        return []

    cuts = sorted(
        {
            round(float(match.group(1)), 3)
            for match in _PTS_TIME_PATTERN.finditer(output)
            if 0.0 < float(match.group(1)) < duration
        }
    )

    shots: list[tuple[float, float]] = []
    start = 0.0

    for cut in cuts:
        if cut - start < MIN_SHOT_SECONDS:
            continue

        if duration - cut < MIN_SHOT_SECONDS:
            continue

        shots.append((start, cut))
        start = cut

    shots.append((start, duration))
    return shots


def _sample_shot_faces(
    settings: Settings,
    source_path: Path,
    clip_start: float,
    shot_start: float,
    shot_end: float,
    src_w: int,
    src_h: int,
    detector: FaceDetector,
    cancel: threading.Event,
) -> tuple[SampledFaces, ...]:
    shot_duration = shot_end - shot_start

    if shot_duration <= 0:
        return ()

    try:
        import cv2
    except Exception:  # pragma: no cover - depends on local install
        return ()

    fps = settings.reframe_sample_fps
    detect_h = max(2, _floor_even(min(DETECT_FRAME_HEIGHT, src_h)))
    detect_w = max(2, _floor_even(src_w * detect_h / src_h))

    with tempfile.TemporaryDirectory(prefix="clipze-reframe-") as tmp:
        pattern = str(Path(tmp) / "frame-%05d.jpg")
        args = [
            settings.ffmpeg_path,
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-ss",
            f"{max(0.0, clip_start + shot_start):.3f}",
            "-t",
            f"{shot_duration:.3f}",
            "-i",
            str(source_path),
            "-an",
            "-vf",
            f"fps={fps},scale={detect_w}:{detect_h}",
            "-q:v",
            "3",
            pattern,
        ]

        try:
            _run_process(args, cancel, timeout=PLAN_FFMPEG_TIMEOUT_SECONDS)
        except (ProcessError, ProcessTimeout) as error:
            logger.warning(
                "Sampling frame smart reframe gagal (%s); shot memakai blur-fill.",
                type(error).__name__,
            )
            return ()

        scale_x = src_w / detect_w
        scale_y = src_h / detect_h
        samples: list[SampledFaces] = []

        for index, file_path in enumerate(sorted(Path(tmp).glob("frame-*.jpg"))):
            if cancel.is_set():
                raise Cancelled()

            frame = cv2.imread(str(file_path))

            if frame is None:
                continue

            try:
                detected = detector.detect(frame)
            except Exception:
                detected = []

            faces = tuple(
                FaceBox(
                    x=face.x * scale_x,
                    y=face.y * scale_y,
                    width=face.width * scale_x,
                    height=face.height * scale_y,
                    score=face.score,
                )
                for face in detected
            )
            samples.append(SampledFaces(at=shot_start + index / fps, faces=faces))

    return tuple(samples)


def plan_shot(
    samples: Sequence[SampledFaces],
    shot_start: float,
    shot_end: float,
    base_w: int,
    base_h: int,
    src_w: int,
    src_h: int,
) -> FramingShot:
    """Pure framing decision for one shot."""
    min_face_height = MIN_FACE_HEIGHT_RATIO * src_h
    valid_samples: list[tuple[float, tuple[FaceBox, ...]]] = []

    for sample in samples:
        faces = tuple(face for face in sample.faces if face.height >= min_face_height)
        valid_samples.append((sample.at, faces))

        if not faces:
            continue

        union = _union(_expanded(face, src_w, src_h) for face in faces)

        if _width(union) > base_w or _height(union) > base_h:
            return _blur_shot(shot_start, shot_end, base_w, base_h)

    all_boxes = [
        _expanded(face, src_w, src_h) for _, faces in valid_samples for face in faces
    ]

    if not all_boxes:
        return _blur_shot(shot_start, shot_end, base_w, base_h)

    whole = _union(all_boxes)

    if _width(whole) <= base_w and _height(whole) <= base_h:
        center_x = (whole[0] + whole[2]) / 2
        center_y = (whole[1] + whole[3]) / 2
        x = _even_position(center_x - base_w / 2, src_w - base_w)
        y = _even_position(center_y - base_h / 2, src_h - base_h)
        return FramingShot(
            start=shot_start,
            end=shot_end,
            kind=ShotKind.CROP,
            crop_width=base_w,
            crop_height=base_h,
            keyframes=(CropKeyframe(at=shot_start, x=x, y=y),),
        )

    return _track_subject(
        valid_samples, shot_start, shot_end, base_w, base_h, src_w, src_h
    )


def _track_subject(
    valid_samples: Sequence[tuple[float, tuple[FaceBox, ...]]],
    shot_start: float,
    shot_end: float,
    base_w: int,
    base_h: int,
    src_w: int,
    src_h: int,
) -> FramingShot:
    keyframes: list[CropKeyframe] = []
    current_x: float | None = None
    current_y: float | None = None
    max_x = max(0.0, float(src_w - base_w))
    max_y = max(0.0, float(src_h - base_h))
    dead_x = DEAD_ZONE_RATIO * src_w
    dead_y = DEAD_ZONE_RATIO * src_h

    for at, faces in valid_samples:
        if not faces:
            continue

        union = _union(_expanded(face, src_w, src_h) for face in faces)
        center_x = (union[0] + union[2]) / 2
        center_y = (union[1] + union[3]) / 2
        raw_x = _clamp(center_x - base_w / 2, 0.0, max_x)
        raw_y = _clamp(center_y - base_h / 2, 0.0, max_y)

        if current_x is None or current_y is None:
            current_x, current_y = raw_x, raw_y
        else:
            if abs(raw_x - current_x) < dead_x:
                next_x = current_x
            else:
                next_x = current_x + SMOOTHING_ALPHA * (raw_x - current_x)

            if abs(raw_y - current_y) < dead_y:
                next_y = current_y
            else:
                next_y = current_y + SMOOTHING_ALPHA * (raw_y - current_y)

            current_x = _clamp(next_x, 0.0, max_x)
            current_y = _clamp(next_y, 0.0, max_y)

        x = _even_position(current_x, max_x)
        y = _even_position(current_y, max_y)

        if keyframes and keyframes[-1].x == x and keyframes[-1].y == y:
            continue

        keyframes.append(CropKeyframe(at=at, x=x, y=y))

    if not keyframes:
        return _blur_shot(shot_start, shot_end, base_w, base_h)

    if keyframes[0].at > shot_start:
        keyframes.insert(
            0,
            CropKeyframe(at=shot_start, x=keyframes[0].x, y=keyframes[0].y),
        )

    return FramingShot(
        start=shot_start,
        end=shot_end,
        kind=ShotKind.CROP,
        crop_width=base_w,
        crop_height=base_h,
        keyframes=tuple(_limit_keyframes(keyframes)),
    )


def build_filter_complex(plan: ClipFramingPlan, target_w: int, target_h: int) -> str:
    """Builds the FFmpeg filter_complex graph for a planned clip."""
    if not plan:
        raise ValueError("Rencana framing kosong.")

    parts: list[str] = []

    if len(plan) == 1:
        parts.extend(
            build_shot_filters(
                plan[0],
                target_w,
                target_h,
                index=0,
                source_label="[0:v]",
                output_label="[vout]",
                trim=False,
            )
        )
        return ";".join(parts)

    split_labels = "".join(f"[s{index}]" for index in range(len(plan)))
    parts.append(f"[0:v]split={len(plan)}{split_labels}")

    for index, shot in enumerate(plan):
        parts.extend(
            build_shot_filters(
                shot,
                target_w,
                target_h,
                index=index,
                source_label=f"[s{index}]",
                output_label=f"[o{index}]",
                trim=True,
            )
        )

    concat_inputs = "".join(f"[o{index}]" for index in range(len(plan)))
    parts.append(f"{concat_inputs}concat=n={len(plan)}:v=1:a=0[vout]")
    return ";".join(parts)


def build_shot_filters(
    shot: FramingShot,
    target_w: int,
    target_h: int,
    *,
    index: int,
    source_label: str,
    output_label: str,
    trim: bool,
) -> list[str]:
    """Returns complete FFmpeg filter statements for one shot."""
    if trim:
        lead = (
            f"{source_label}trim=start={shot.start:.3f}:end={shot.end:.3f},"
            "setpts=PTS-STARTPTS,"
        )
    else:
        lead = source_label

    if shot.kind == ShotKind.BLUR_FILL:
        return _blur_fill_filters(lead, target_w, target_h, index, output_label)

    width = max(2, shot.crop_width - shot.crop_width % 2)
    height = max(2, shot.crop_height - shot.crop_height % 2)
    first = shot.keyframes[0] if shot.keyframes else CropKeyframe(0.0, 0, 0)
    stationary = all(
        keyframe.x == first.x and keyframe.y == first.y for keyframe in shot.keyframes
    )

    if stationary:
        crop = f"crop={width}:{height}:{first.x}:{first.y}"
    else:
        x_expr = _linear_expression(shot.keyframes, "x")
        y_expr = _linear_expression(shot.keyframes, "y")
        crop = f"crop={width}:{height}:x='{x_expr}':y='{y_expr}'"

    return [
        f"{lead}{crop},"
        f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
        f"crop={target_w}:{target_h},setsar=1,format=yuv420p{output_label}"
    ]


def _blur_fill_filters(
    lead: str,
    target_w: int,
    target_h: int,
    index: int,
    output_label: str,
) -> list[str]:
    bg = f"bg{index}"
    fg = f"fg{index}"
    blurred = f"blurred{index}"
    fitted = f"fitted{index}"
    small_w = max(2, (target_w // BLUR_DOWNSCALE) // 2 * 2)
    small_h = max(2, (target_h // BLUR_DOWNSCALE) // 2 * 2)

    return [
        f"{lead}split=2[{bg}][{fg}]",
        f"[{bg}]scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
        f"crop={target_w}:{target_h},scale={small_w}:{small_h},boxblur=10:2,"
        f"scale={target_w}:{target_h},eq=brightness=-0.06[{blurred}]",
        f"[{fg}]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease"
        f"[{fitted}]",
        f"[{blurred}][{fitted}]overlay=(W-w)/2:(H-h)/2,setsar=1,"
        f"format=yuv420p{output_label}",
    ]


def _linear_expression(keyframes: Sequence[CropKeyframe], attribute: str) -> str:
    values = [int(getattr(keyframe, attribute)) for keyframe in keyframes]

    if all(value == values[0] for value in values):
        return str(values[0])

    expression = str(values[-1])

    for index in range(len(keyframes) - 2, -1, -1):
        start = keyframes[index].at
        end = keyframes[index + 1].at
        start_value = values[index]
        end_value = values[index + 1]
        delta = max(1e-3, end - start)

        if start_value == end_value:
            segment = str(start_value)
        else:
            segment = (
                f"{start_value}+({end_value}-({start_value}))"
                f"*(t-{start:.3f})/{delta:.3f}"
            )

        expression = (
            f"if(lt(t,{end:.3f}),"
            f"if(lt(t,{start:.3f}),{start_value},{segment}),{expression})"
        )

    return expression


def _blur_shot(
    shot_start: float, shot_end: float, base_w: int, base_h: int
) -> FramingShot:
    return FramingShot(
        start=shot_start,
        end=shot_end,
        kind=ShotKind.BLUR_FILL,
        crop_width=base_w,
        crop_height=base_h,
    )


def _expanded(
    face: FaceBox, src_w: int, src_h: int
) -> tuple[float, float, float, float]:
    margin = FACE_MARGIN_RATIO * max(face.width, face.height)
    return (
        max(0.0, face.x - margin),
        max(0.0, face.y - margin),
        min(float(src_w), face.x + face.width + margin),
        min(float(src_h), face.y + face.height + margin),
    )


def _union(
    boxes: Iterable[tuple[float, float, float, float]],
) -> tuple[float, float, float, float]:
    x0 = math.inf
    y0 = math.inf
    x1 = -math.inf
    y1 = -math.inf

    for box in boxes:
        x0 = min(x0, box[0])
        y0 = min(y0, box[1])
        x1 = max(x1, box[2])
        y1 = max(y1, box[3])

    return x0, y0, x1, y1


def _width(box: tuple[float, float, float, float]) -> float:
    return box[2] - box[0]


def _height(box: tuple[float, float, float, float]) -> float:
    return box[3] - box[1]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _floor_even(value: float) -> int:
    return max(2, int(value) // 2 * 2)


def _even_position(value: float, max_value: float) -> int:
    limit = max(0, int(math.floor(max_value)))
    limit -= limit % 2
    clamped = int(round(max(0.0, min(float(limit), value))))
    return clamped - clamped % 2


def _is_identity_crop(base_w: int, base_h: int, src_w: int, src_h: int) -> bool:
    return base_w >= _floor_even(src_w) and base_h >= _floor_even(src_h)


def _limit_keyframes(keyframes: list[CropKeyframe]) -> list[CropKeyframe]:
    if len(keyframes) <= MAX_KEYFRAMES:
        return keyframes

    last_index = len(keyframes) - 1
    selected: list[CropKeyframe] = []

    for index in range(MAX_KEYFRAMES):
        source_index = round(index * last_index / (MAX_KEYFRAMES - 1))
        keyframe = keyframes[source_index]

        if selected and selected[-1] == keyframe:
            continue

        selected.append(keyframe)

    return selected


__all__ = [
    "ClipFramingPlan",
    "CropKeyframe",
    "FramingShot",
    "SampledFaces",
    "ShotKind",
    "build_blur_fill_plan",
    "build_filter_complex",
    "build_shot_filters",
    "compute_base_crop",
    "detect_shots",
    "parse_scene_times",
    "plan_clip_framing",
    "plan_shot",
]
