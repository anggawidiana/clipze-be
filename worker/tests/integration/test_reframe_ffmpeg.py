from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from clipze_worker.pipeline.faces import NullFaceDetector, YuNetFaceDetector
from clipze_worker.pipeline.media import probe_media, render_clip, verify_rendered_clip
from clipze_worker.pipeline.reframe import (
    CropKeyframe,
    FramingShot,
    ShotKind,
    build_blur_fill_plan,
    detect_shots,
    plan_clip_framing,
)

pytestmark = pytest.mark.integration


def require_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg/ffprobe tidak tersedia")


def make_wide_source(path: Path, size: str = "640x360", seconds: int = 4) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={size}:rate=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-t",
            str(seconds),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def make_cut_source(path: Path) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=640x360:r=30:d=2",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=640x360:r=30:d=2",
            "-f",
            "lavfi",
            "-i",
            "color=c=green:s=640x360:r=30:d=2",
            "-filter_complex",
            "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
            "-map",
            "[v]",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def grab_frame(
    settings, video: Path, at_seconds: float, width: int, height: int
) -> np.ndarray:
    result = subprocess.run(
        [
            settings.ffmpeg_path,
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{at_seconds:.3f}",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        check=True,
        capture_output=True,
    )
    data = result.stdout
    assert len(data) == width * height * 3
    return np.frombuffer(data, dtype=np.uint8).reshape(height, width, 3)


def is_dark(pixel: np.ndarray) -> bool:
    return float(pixel.astype(np.float32).mean()) < 16.0


def test_blocking_blur_fill_has_no_black_bars(settings, cancel_event, tmp_path) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_wide_source(source)
    clip = tmp_path / "clip-blur.mp4"
    plan = (
        FramingShot(
            start=0.0,
            end=2.0,
            kind=ShotKind.BLUR_FILL,
            crop_width=202,
            crop_height=360,
        ),
    )

    render_clip(
        settings,
        source,
        clip,
        0.0,
        2.0,
        1080,
        1920,
        cancel_event,
        framing=plan,
    )

    rendered = verify_rendered_clip(settings, clip, 1080, 1920, 2.0, cancel_event)
    assert rendered.video_codec == "h264"
    assert rendered.audio_codec == "aac"
    assert rendered.pixel_format == "yuv420p"

    frame = grab_frame(settings, clip, 1.0, 1080, 1920)
    corners = (
        frame[0, 0],
        frame[0, -1],
        frame[-1, 0],
        frame[-1, -1],
    )

    for corner in corners:
        assert not is_dark(corner)


def test_blur_fill_plan_blurs_background_without_zooming_foreground(
    settings, cancel_event, tmp_path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_wide_source(source)
    blur_clip = tmp_path / "clip-blur-mode.mp4"
    pad_clip = tmp_path / "clip-pad-compare.mp4"

    render_clip(
        settings,
        source,
        blur_clip,
        0.0,
        2.0,
        1080,
        1920,
        cancel_event,
        framing=build_blur_fill_plan(2.0),
    )
    render_clip(
        settings,
        source,
        pad_clip,
        0.0,
        2.0,
        1080,
        1920,
        cancel_event,
    )

    verify_rendered_clip(settings, blur_clip, 1080, 1920, 2.0, cancel_event)

    blur_frame = grab_frame(settings, blur_clip, 1.0, 1080, 1920)
    pad_frame = grab_frame(settings, pad_clip, 1.0, 1080, 1920)

    assert not is_dark(blur_frame[0, 0])
    assert not is_dark(blur_frame[-1, -1])
    assert is_dark(pad_frame[0, 0])
    assert is_dark(pad_frame[-1, -1])

    # The foreground keeps the same fitted (non-zoomed) geometry as pad mode.
    blur_center = blur_frame[640:1280, 240:840].astype(np.float32)
    pad_center = pad_frame[640:1280, 240:840].astype(np.float32)
    assert np.abs(blur_center - pad_center).mean() < 20.0


def test_pad_render_keeps_black_bars(settings, cancel_event, tmp_path) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_wide_source(source)
    clip = tmp_path / "clip-pad.mp4"

    render_clip(
        settings,
        source,
        clip,
        0.0,
        2.0,
        1080,
        1920,
        cancel_event,
    )

    verify_rendered_clip(settings, clip, 1080, 1920, 2.0, cancel_event)
    frame = grab_frame(settings, clip, 1.0, 1080, 1920)

    assert is_dark(frame[0, 0])
    assert is_dark(frame[-1, -1])


def test_static_crop_shows_selected_source_window(
    settings, cancel_event, tmp_path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_wide_source(source)
    clip = tmp_path / "clip-crop.mp4"
    plan = (
        FramingShot(
            start=0.0,
            end=2.0,
            kind=ShotKind.CROP,
            crop_width=202,
            crop_height=360,
            keyframes=(CropKeyframe(at=0.0, x=400, y=0),),
        ),
    )

    render_clip(
        settings,
        source,
        clip,
        0.0,
        2.0,
        1080,
        1920,
        cancel_event,
        framing=plan,
    )

    verify_rendered_clip(settings, clip, 1080, 1920, 2.0, cancel_event)

    source_frame = grab_frame(settings, source, 1.0, 640, 360)
    output_frame = grab_frame(settings, clip, 1.0, 1080, 1920)
    expected = source_frame[180, 501].astype(np.float32)
    shifted = source_frame[180, 101].astype(np.float32)
    actual = output_frame[960, 540].astype(np.float32)

    assert np.abs(actual - expected).mean() < 25.0
    assert np.abs(actual - shifted).mean() > 25.0
    assert np.abs(expected - shifted).mean() > 25.0


def test_tracked_crop_moves_with_time(settings, cancel_event, tmp_path) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_wide_source(source)
    clip = tmp_path / "clip-tracked.mp4"
    plan = (
        FramingShot(
            start=0.0,
            end=2.0,
            kind=ShotKind.CROP,
            crop_width=202,
            crop_height=360,
            keyframes=(
                CropKeyframe(at=0.0, x=0, y=0),
                CropKeyframe(at=2.0, x=438, y=0),
            ),
        ),
    )

    render_clip(
        settings,
        source,
        clip,
        0.0,
        2.0,
        1080,
        1920,
        cancel_event,
        framing=plan,
    )

    verify_rendered_clip(settings, clip, 1080, 1920, 2.0, cancel_event)

    early = grab_frame(settings, clip, 0.1, 1080, 1920).astype(np.float32)
    late = grab_frame(settings, clip, 1.8, 1080, 1920).astype(np.float32)

    assert np.abs(early - late).mean() > 8.0
    assert not is_dark(early)
    assert not is_dark(late)


def test_multi_shot_plan_trims_concat_and_keeps_duration(
    settings, cancel_event, tmp_path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_wide_source(source)
    clip = tmp_path / "clip-multi.mp4"
    plan = (
        FramingShot(
            start=0.0,
            end=2.0,
            kind=ShotKind.CROP,
            crop_width=202,
            crop_height=360,
            keyframes=(CropKeyframe(at=0.0, x=400, y=0),),
        ),
        FramingShot(
            start=2.0,
            end=4.0,
            kind=ShotKind.BLUR_FILL,
            crop_width=202,
            crop_height=360,
        ),
    )

    render_clip(
        settings,
        source,
        clip,
        0.0,
        4.0,
        1080,
        1920,
        cancel_event,
        framing=plan,
    )

    rendered = verify_rendered_clip(settings, clip, 1080, 1920, 4.0, cancel_event)
    assert rendered.duration_seconds == pytest.approx(4.0, abs=0.6)

    crop_frame = grab_frame(settings, clip, 1.0, 1080, 1920)
    blur_frame = grab_frame(settings, clip, 3.0, 1080, 1920)
    source_frame = grab_frame(settings, source, 1.0, 640, 360)

    expected = source_frame[180, 501].astype(np.float32)
    actual = crop_frame[960, 540].astype(np.float32)
    assert np.abs(actual - expected).mean() < 25.0
    assert not is_dark(blur_frame[0, 0])
    assert not is_dark(blur_frame[-1, -1])


def test_vertical_source_short_circuits_to_full_frame(
    settings, cancel_event, tmp_path
) -> None:
    require_ffmpeg()
    source = tmp_path / "vertical.mp4"
    make_wide_source(source, size="360x640", seconds=2)
    clip = tmp_path / "clip-vertical.mp4"

    plan = plan_clip_framing(
        settings,
        source,
        360,
        640,
        0.0,
        2.0,
        (1080, 1920),
        NullFaceDetector(),
        cancel_event,
    )

    assert plan == (
        FramingShot(
            start=0.0,
            end=2.0,
            kind=ShotKind.CROP,
            crop_width=360,
            crop_height=640,
            keyframes=(CropKeyframe(at=0.0, x=0, y=0),),
        ),
    )

    render_clip(
        settings,
        source,
        clip,
        0.0,
        2.0,
        1080,
        1920,
        cancel_event,
        framing=plan,
    )

    verify_rendered_clip(settings, clip, 1080, 1920, 2.0, cancel_event)
    output_frame = grab_frame(settings, clip, 1.0, 1080, 1920)

    assert not is_dark(output_frame[960, 540])
    assert not is_dark(output_frame[0, 0])


def test_detect_shots_finds_scene_cuts(settings, cancel_event, tmp_path) -> None:
    require_ffmpeg()
    source = tmp_path / "cuts.mp4"
    make_cut_source(source)

    shots = detect_shots(settings, source, 0.0, 6.0, cancel_event)

    assert len(shots) == 3
    assert shots[0][0] == pytest.approx(0.0, abs=0.05)
    assert shots[0][1] == pytest.approx(2.0, abs=0.25)
    assert shots[1][1] == pytest.approx(4.0, abs=0.25)
    assert shots[-1][1] == pytest.approx(6.0, abs=0.05)

    offset_shots = detect_shots(settings, source, 1.0, 5.5, cancel_event)

    assert len(offset_shots) == 3
    assert offset_shots[0][0] == 0.0
    assert offset_shots[0][1] == pytest.approx(1.0, abs=0.3)
    assert offset_shots[1][1] == pytest.approx(3.0, abs=0.3)
    assert offset_shots[-1][1] == pytest.approx(4.5, abs=0.05)


def test_plan_clip_framing_with_real_detector_uses_blur_fill(
    settings, cancel_event, tmp_path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_wide_source(source, seconds=3)
    detector = YuNetFaceDetector()
    fractions: list[float] = []

    plan = plan_clip_framing(
        settings,
        source,
        640,
        360,
        0.0,
        3.0,
        (1080, 1920),
        detector,
        cancel_event,
        fractions.append,
    )

    assert plan is not None
    assert all(shot.kind == ShotKind.BLUR_FILL for shot in plan)
    assert plan[0].start == 0.0
    assert plan[-1].end == pytest.approx(3.0, abs=0.05)
    assert fractions
    assert fractions[-1] == pytest.approx(1.0)

    frame = grab_frame(settings, source, 0.5, 640, 360)
    assert detector.detect(frame) == []


def test_plan_clip_framing_survives_detector_errors(
    settings, cancel_event, tmp_path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_wide_source(source, seconds=2)

    class RaisingDetector:
        def detect(self, frame):
            raise RuntimeError("detector exploded")

    plan = plan_clip_framing(
        settings,
        source,
        640,
        360,
        0.0,
        2.0,
        (1080, 1920),
        RaisingDetector(),
        cancel_event,
    )

    assert plan is not None
    assert all(shot.kind == ShotKind.BLUR_FILL for shot in plan)

    info = probe_media(settings, source, cancel_event)
    assert info.has_video
