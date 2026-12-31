from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from clipze_worker.models import CampaignOptions
from clipze_worker.pipeline.media import probe_media
from clipze_worker.pipeline.overlays import render_cta_png
from clipze_worker.pipeline.render import render_clips
from clipze_worker.pipeline.subtitles import normal_bottom_y
from clipze_worker.pipeline.types import (
    ClipCandidate,
    SourceInfo,
    Transcript,
    TranscriptSegment,
    TranscriptWord,
)

pytestmark = pytest.mark.integration


class StubProgress:
    def report(self, stage: str, fraction: float) -> None:
        pass


def require_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg/ffprobe tidak tersedia")


def make_source(
    path: Path,
    *,
    width: int = 360,
    height: int = 640,
    duration: float = 4.0,
    color: str = "black",
) -> None:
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
            f"color=c={color}:size={width}x{height}:rate=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-t",
            f"{duration}",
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
    assert len(result.stdout) == width * height * 3
    return np.frombuffer(result.stdout, dtype=np.uint8).reshape(height, width, 3)


def make_transcript(
    words: list[tuple[float, float, str]], language: str = "id"
) -> Transcript:
    end = max((word[1] for word in words), default=0.0) + 1.0
    return Transcript(
        language=language,
        duration=end,
        segments=(TranscriptSegment(id=0, start=0.0, end=end, text="x"),),
        words=tuple(
            TranscriptWord(start=start, end=word_end, word=text)
            for start, word_end, text in words
        ),
    )


def lime_mask(frame: np.ndarray) -> np.ndarray:
    red = frame[..., 0].astype(np.int16)
    green = frame[..., 1].astype(np.int16)
    blue = frame[..., 2].astype(np.int16)
    return (
        (green > 170)
        & (red > 100)
        & (blue < 130)
        & (green - red > 25)
        & (green - blue > 90)
    )


def white_mask(frame: np.ndarray) -> np.ndarray:
    return frame.min(axis=2) > 180


def lime_centroid(frame: np.ndarray) -> tuple[float, float, int]:
    rows, cols = np.nonzero(lime_mask(frame))
    assert len(rows) > 100, "lime highlight tidak ditemukan di frame"
    return float(cols.mean()), float(rows.mean()), len(rows)


def test_bold_subtitles_burn_in_highlight_active_word_and_clean_temp_files(
    settings, cancel_event, tmp_path: Path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_source(source, duration=4.0)
    job_dir = tmp_path / "job"
    job_dir.mkdir()

    transcript = make_transcript(
        [
            (0.2, 0.7, "halo"),
            (0.7, 1.2, "semua"),
            (1.2, 1.7, "kita"),
        ]
    )
    candidate = ClipCandidate(start=0.0, end=4.0, title="Klip", reason=None, score=8)

    rendered, thumbnail = render_clips(
        settings,
        SourceInfo(
            path=source,
            duration_seconds=4.0,
            width=360,
            height=640,
            fps=30.0,
        ),
        [candidate],
        "9:16",
        job_dir,
        cancel_event,
        StubProgress(),
        framing_mode="pad",
        subtitle_preset="bold",
        transcript=transcript,
    )

    assert len(rendered) == 1
    clip = rendered[0].path
    assert clip.exists()
    assert (job_dir / thumbnail).exists()
    assert probe_media(settings, clip, cancel_event).duration_seconds == pytest.approx(
        4.0, abs=0.4
    )
    assert list(job_dir.glob(".sub-*")) == []
    assert list(job_dir.glob(".overlay-*")) == []
    assert list(job_dir.glob(".banner-*")) == []

    first = grab_frame(settings, clip, 0.45, 1080, 1920)
    second = grab_frame(settings, clip, 0.95, 1080, 1920)
    silent = grab_frame(settings, clip, 3.0, 1080, 1920)

    first_x, first_y, _ = lime_centroid(first)
    second_x, second_y, _ = lime_centroid(second)
    assert second_x > first_x + 20
    assert abs(first_y - second_y) < 10
    assert 1350 < first_y < 1500
    assert int(white_mask(first).sum()) > 300
    assert int(lime_mask(silent).sum()) == 0
    assert int(white_mask(silent[1200:, :]).sum()) == 0


def test_clean_subtitles_respect_landscape_safe_bottom_margin(
    settings, cancel_event, tmp_path: Path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_source(source, width=640, height=360, duration=2.0)
    job_dir = tmp_path / "job"
    job_dir.mkdir()

    transcript = make_transcript(
        [
            (0.2, 0.5, "Halo"),
            (0.5, 0.8, "dunia"),
            (0.8, 1.2, "kita"),
        ]
    )
    candidate = ClipCandidate(start=0.0, end=2.0, title="Klip", reason=None, score=8)

    rendered, _ = render_clips(
        settings,
        SourceInfo(
            path=source,
            duration_seconds=2.0,
            width=640,
            height=360,
            fps=30.0,
        ),
        [candidate],
        "16:9",
        job_dir,
        cancel_event,
        StubProgress(),
        framing_mode="pad",
        subtitle_preset="clean",
        transcript=transcript,
    )

    clip = rendered[0].path
    frame = grab_frame(settings, clip, 0.5, 1920, 1080)

    assert int(lime_mask(frame).sum()) == 0
    rows = white_mask(frame)
    band = rows[840:1010, :]
    assert int(band.sum()) > 300
    assert int(rows[1030:, :].sum()) == 0
    assert int(rows[:800, :].sum()) == 0


def test_classic_subtitles_draw_dark_box_on_square_canvas(
    settings, cancel_event, tmp_path: Path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_source(source, width=360, height=360, duration=2.0, color="gray")
    job_dir = tmp_path / "job"
    job_dir.mkdir()

    transcript = make_transcript(
        [
            (0.2, 0.5, "Halo"),
            (0.5, 0.8, "dunia"),
            (0.8, 1.2, "kita"),
        ]
    )
    candidate = ClipCandidate(start=0.0, end=2.0, title="Klip", reason=None, score=8)

    rendered, _ = render_clips(
        settings,
        SourceInfo(
            path=source,
            duration_seconds=2.0,
            width=360,
            height=360,
            fps=30.0,
        ),
        [candidate],
        "1:1",
        job_dir,
        cancel_event,
        StubProgress(),
        framing_mode="pad",
        subtitle_preset="classic",
        transcript=transcript,
    )

    clip = rendered[0].path
    frame = grab_frame(settings, clip, 0.5, 1080, 1080)

    assert int(lime_mask(frame).sum()) == 0
    top = frame[100:500, 100:980]
    assert top.mean() > 110
    text_band = white_mask(frame)[830:980, :]
    assert int(text_band.sum()) > 200
    dark_box = frame[850:975, 60:1020].max(axis=2) < 105
    assert int(dark_box.sum()) > 5000


def test_poster_window_shows_no_subtitles_and_leaves_no_temp_ass(
    settings, cancel_event, tmp_path: Path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_source(source, duration=4.0)
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    poster = Image.new("RGB", (270, 480), (255, 0, 255))
    poster.save(job_dir / "campaign-poster.png", format="PNG")

    campaign = CampaignOptions(
        name="Campaign",
        brief="Brief",
        minDurationSeconds=5,
        maxDurationSeconds=30,
        posterFile="campaign-poster.png",
    )
    transcript = make_transcript(
        [
            (0.2, 0.7, "halo"),
            (0.7, 1.2, "semua"),
        ]
    )
    candidate = ClipCandidate(start=0.0, end=4.0, title="Klip", reason=None, score=8)

    rendered, _ = render_clips(
        settings,
        SourceInfo(
            path=source,
            duration_seconds=4.0,
            width=360,
            height=640,
            fps=30.0,
        ),
        [candidate],
        "9:16",
        job_dir,
        cancel_event,
        StubProgress(),
        framing_mode="pad",
        subtitle_preset="bold",
        transcript=transcript,
        campaign=campaign,
    )

    clip = rendered[0].path
    frame = grab_frame(settings, clip, 0.5, 1080, 1920)

    assert list(job_dir.glob(".sub-*")) == []
    assert list(job_dir.glob(".overlay-*")) == []
    assert int(white_mask(frame).sum()) == 0
    assert int(lime_mask(frame).sum()) == 0
    poster_pixel = frame[960, 540].astype(np.int16)
    assert poster_pixel[0] > 190 and poster_pixel[2] > 190 and poster_pixel[1] < 90


def test_bold_subtitles_shift_above_rendered_cta_box(
    settings, cancel_event, tmp_path: Path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_source(source, duration=6.0)
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    cta_text = (
        "Cek bio sekarang juga dan dapatkan promo spesial hanya hari ini "
        "untuk semua pengikut setia kami ya teman-teman semuanya"
    )
    probe = render_cta_png(cta_text, 1080, 1920, tmp_path / "cta-probe.png")
    assert probe is not None
    assert probe.content_top is not None
    normal_y = normal_bottom_y(1080, 1920)
    assert probe.content_top < normal_y - 30

    campaign = CampaignOptions(
        name="Campaign",
        brief="Brief",
        minDurationSeconds=5,
        maxDurationSeconds=30,
        ctaText=cta_text,
        ctaTiming="end",
    )
    words = [
        (round(0.2 + index * 0.4, 2), round(0.6 + index * 0.4, 2), f"kata{index}")
        for index in range(13)
    ]
    transcript = make_transcript(words)
    candidate = ClipCandidate(start=0.0, end=6.0, title="Klip", reason=None, score=8)

    rendered, _ = render_clips(
        settings,
        SourceInfo(
            path=source,
            duration_seconds=6.0,
            width=360,
            height=640,
            fps=30.0,
        ),
        [candidate],
        "9:16",
        job_dir,
        cancel_event,
        StubProgress(),
        framing_mode="pad",
        subtitle_preset="bold",
        transcript=transcript,
        campaign=campaign,
    )

    clip = rendered[0].path
    assert list(job_dir.glob(".sub-*")) == []
    early = grab_frame(settings, clip, 1.0, 1080, 1920)
    late = grab_frame(settings, clip, 5.2, 1080, 1920)

    early_x, early_y, _ = lime_centroid(early)
    late_x, late_y, _ = lime_centroid(late)
    assert early_y > normal_y - 120
    assert late_y < early_y - 30
    late_rows, _ = np.nonzero(lime_mask(late))
    assert int(late_rows.max()) < probe.content_top

    cta_region_start = probe.content_top + 100
    early_cta_white = white_mask(early)[cta_region_start:, :]
    late_cta_white = white_mask(late)[cta_region_start:, :]
    assert int(early_cta_white.sum()) == 0
    assert int(late_cta_white.sum()) > 300
    assert abs(late_x - early_x) < 500
