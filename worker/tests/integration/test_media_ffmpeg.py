from __future__ import annotations

import shutil
import subprocess

import pytest

from clipze_worker.errors import InvalidMediaError
from clipze_worker.pipeline.media import (
    create_thumbnail,
    extract_audio,
    probe_media,
    render_clip,
    verify_rendered_clip,
)

pytestmark = pytest.mark.integration


def require_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg/ffprobe tidak tersedia")


def make_source(path) -> None:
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


def test_probe_extract_render_and_thumbnail(settings, cancel_event, tmp_path) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_source(source)

    info = probe_media(settings, source, cancel_event)

    assert info.has_video is True
    assert info.has_audio is True
    assert info.duration_seconds == pytest.approx(6.0, abs=0.3)
    assert (info.width, info.height) == (640, 360)
    assert info.fps == pytest.approx(30.0, abs=0.5)

    audio = tmp_path / "audio.wav"
    extract_audio(settings, source, audio, cancel_event)

    assert audio.exists()
    assert audio.stat().st_size > 0

    fractions: list[float] = []
    clip = tmp_path / "clip-01.mp4"
    render_clip(
        settings,
        source,
        clip,
        0.0,
        3.0,
        1080,
        1920,
        cancel_event,
        fractions.append,
    )

    assert clip.exists()
    assert fractions
    assert fractions[-1] == pytest.approx(1.0)

    rendered = verify_rendered_clip(settings, clip, 1080, 1920, 3.0, cancel_event)

    assert rendered.video_codec == "h264"
    assert rendered.audio_codec == "aac"
    assert rendered.pixel_format == "yuv420p"
    assert (rendered.width, rendered.height) == (1080, 1920)

    thumbnail = tmp_path / "thumbnail.jpg"
    create_thumbnail(settings, clip, thumbnail, 1.5, cancel_event)

    assert thumbnail.exists()
    assert thumbnail.stat().st_size > 0


def test_invalid_media_is_rejected(settings, cancel_event, tmp_path) -> None:
    require_ffmpeg()
    broken = tmp_path / "broken.mp4"
    broken.write_text("not a video", encoding="utf-8")

    with pytest.raises(InvalidMediaError):
        probe_media(settings, broken, cancel_event)
