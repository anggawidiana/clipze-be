from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from clipze_worker.models import CampaignOptions
from clipze_worker.pipeline.media import probe_media
from clipze_worker.pipeline.render import render_clips
from clipze_worker.pipeline.types import ClipCandidate, SourceInfo

pytestmark = pytest.mark.integration


class StubProgress:
    def report(self, stage: str, fraction: float) -> None:
        pass


def require_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg/ffprobe tidak tersedia")


def make_white_source(path: Path) -> None:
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
            "color=c=white:size=360x640:rate=30",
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
    assert len(result.stdout) == width * height * 3
    return np.frombuffer(result.stdout, dtype=np.uint8).reshape(height, width, 3)


def test_campaign_render_applies_logo_poster_and_cta_with_end_timing(
    settings, cancel_event, tmp_path: Path
) -> None:
    require_ffmpeg()
    source = tmp_path / "source.mp4"
    make_white_source(source)
    job_dir = tmp_path / "job"
    job_dir.mkdir()

    logo = Image.new("RGBA", (160, 60), (0, 255, 0, 255))
    logo.save(job_dir / "campaign-logo.png", format="PNG")
    poster = Image.new("RGB", (270, 480), (255, 0, 255))
    poster.save(job_dir / "campaign-poster.png", format="PNG")

    campaign = CampaignOptions(
        name="Campaign",
        brief="Brief",
        minDurationSeconds=5,
        maxDurationSeconds=30,
        logoFile="campaign-logo.png",
        posterFile="campaign-poster.png",
        ctaText="Cek bio sekarang",
        ctaTiming="end",
    )
    candidate = ClipCandidate(start=0.0, end=6.0, title="Klip", reason=None, score=8)

    rendered, thumbnail = render_clips(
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
        campaign=campaign,
    )

    assert len(rendered) == 1
    clip = rendered[0].path
    assert clip.exists()
    assert (job_dir / thumbnail).exists()
    assert probe_media(settings, clip, cancel_event).duration_seconds == (
        pytest.approx(6.0, abs=0.4)
    )
    assert list(job_dir.glob(".overlay-*")) == []
    assert list(job_dir.glob(".banner-*")) == []

    early = grab_frame(settings, clip, 1.0, 1080, 1920)
    late = grab_frame(settings, clip, 5.2, 1080, 1920)

    # Early frame: logo appears in the top-right corner over the white base.
    early_logo = early[70, 950].astype(np.int16)
    assert early_logo[1] > 180 and early_logo[0] < 90 and early_logo[2] < 90
    # Early bottom area has no CTA yet (white base).
    assert early[1650, 300].mean() > 225

    # Late frame: the full-frame poster covers the logo with magenta.
    late_poster = late[70, 950].astype(np.int16)
    assert late_poster[0] > 190 and late_poster[2] > 190 and late_poster[1] < 90
    # The CTA box is visible near the bottom over the poster.
    bottom = late[1400:1900, 100:980]
    dark_pixels = int((bottom.max(axis=2) < 120).sum())
    assert dark_pixels > 20_000
