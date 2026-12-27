from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from clipze_worker.pipeline.media import (
    create_thumbnail,
    probe_media,
    render_clip,
    verify_rendered_clip,
)
from clipze_worker.pipeline.reframe import CropKeyframe, FramingShot, ShotKind
from clipze_worker.pipeline.title_card import (
    layout_title_card,
    render_title_card_png,
)

pytestmark = pytest.mark.integration

HOOK_TEXT = "Kenapa orang pintar masih salah investasi?"


def require_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg/ffprobe tidak tersedia")


def make_source(path: Path) -> None:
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
            "testsrc2=size=640x360:rate=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-t",
            "6",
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


def assert_banner_on_frame(
    frame: np.ndarray, overlay_y: int, strip_height: int
) -> None:
    height, width = frame.shape[:2]
    top = overlay_y + 4
    left = frame[top, 4].astype(np.int16)
    right = frame[top, width - 5].astype(np.int16)

    assert np.all(left > 235), f"pojok kiri banner tidak putih: {left}"
    assert np.all(right > 235), f"pojok kanan banner tidak putih: {right}"

    strip = frame[overlay_y : overlay_y + strip_height]
    dark_pixels = int((strip.mean(axis=2) < 80).sum())
    assert dark_pixels > 200, "teks hitam banner tidak ditemukan"

    below_start = overlay_y + strip_height + 20
    below_end = min(height, below_start + 80)
    below = frame[below_start:below_end]
    assert not np.all(below > 240), "area di bawah banner ikut memutih"


def test_pad_clip_with_title_card_overlay_renders_and_thumbnails(
    settings, cancel_event, tmp_path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_source(source)
    clip = tmp_path / "clip-pad.mp4"
    banner_destination = tmp_path / "banner-pad.png"
    layout = layout_title_card(HOOK_TEXT, 1080, 1920)
    overlay = render_title_card_png(HOOK_TEXT, 1080, 1920, banner_destination)

    render_clip(
        settings,
        source,
        clip,
        0.0,
        3.0,
        1080,
        1920,
        cancel_event,
        overlay_image=overlay.path,
        overlay_y=overlay.y,
    )

    rendered = verify_rendered_clip(settings, clip, 1080, 1920, 3.0, cancel_event)
    assert rendered.video_codec == "h264"
    assert rendered.audio_codec == "aac"
    assert rendered.pixel_format == "yuv420p"
    assert probe_media(settings, clip, cancel_event).duration_seconds == (
        pytest.approx(3.0, abs=0.3)
    )

    frame = grab_frame(settings, clip, 1.5, 1080, 1920)
    assert_banner_on_frame(frame, layout.y, layout.strip_height)

    thumbnail = tmp_path / "thumbnail.jpg"
    create_thumbnail(settings, clip, thumbnail, 1.5, cancel_event)

    thumb_result = subprocess.run(
        [
            settings.ffmpeg_path,
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(thumbnail),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        check=True,
        capture_output=True,
    )
    thumb = np.frombuffer(thumb_result.stdout, dtype=np.uint8).reshape(1920, 1080, 3)
    assert np.all(thumb[layout.y + 4, 4].astype(np.int16) > 225)
    strip = thumb[layout.y : layout.y + layout.strip_height]
    assert int((strip.mean(axis=2) < 90).sum()) > 200


def test_smart_clip_with_title_card_overlay_renders(
    settings, cancel_event, tmp_path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_source(source)
    clip = tmp_path / "clip-smart.mp4"
    banner_destination = tmp_path / "banner-smart.png"
    layout = layout_title_card(HOOK_TEXT, 1080, 1920)
    overlay = render_title_card_png(HOOK_TEXT, 1080, 1920, banner_destination)
    plan = (
        FramingShot(
            start=0.0,
            end=3.0,
            kind=ShotKind.CROP,
            crop_width=202,
            crop_height=360,
            keyframes=(CropKeyframe(at=0.0, x=219, y=0),),
        ),
    )

    render_clip(
        settings,
        source,
        clip,
        0.0,
        3.0,
        1080,
        1920,
        cancel_event,
        framing=plan,
        overlay_image=overlay.path,
        overlay_y=overlay.y,
    )

    rendered = verify_rendered_clip(settings, clip, 1080, 1920, 3.0, cancel_event)
    assert rendered.video_codec == "h264"
    assert rendered.audio_codec == "aac"
    assert rendered.pixel_format == "yuv420p"
    assert probe_media(settings, clip, cancel_event).duration_seconds == (
        pytest.approx(3.0, abs=0.3)
    )

    frame = grab_frame(settings, clip, 1.5, 1080, 1920)
    assert_banner_on_frame(frame, layout.y, layout.strip_height)
