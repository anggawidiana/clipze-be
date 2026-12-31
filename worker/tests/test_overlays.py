from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from clipze_worker.pipeline.overlays import (
    CTA_BOTTOM_OFFSET_RATIO,
    CTA_MAX_LINES,
    CTA_WIDTH_RATIO,
    OverlayError,
    enable_from,
    enable_until,
    end_window_start,
    hook_window_seconds,
    render_cta_png,
)


def test_enable_expressions() -> None:
    assert enable_until(3.5) == "lt(t,3.500)"
    assert enable_from(2.0) == "gte(t,2.000)"


@pytest.mark.parametrize(
    ("duration", "percent", "expected"),
    [
        (30.0, 20, 6.0),
        (60.0, 20, 12.0),
        (90.0, 20, 18.0),
        (2.0, 20, 1.0),
        (0.5, 20, 0.5),
        (30.0, 100, 30.0),
        (30.0, 10, 3.0),
        (5.0, 10, 1.0),
    ],
)
def test_hook_window_seconds(duration: float, percent: int, expected: float) -> None:
    assert hook_window_seconds(duration, percent) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("duration", "expected"),
    [
        (6.0, 2.0),
        (30.0, 26.0),
        (120.0, 116.0),
        (4.0, 0.0),
        (3.0, 0.0),
    ],
)
def test_end_window_start(duration: float, expected: float) -> None:
    assert end_window_start(duration) == pytest.approx(expected)


def test_render_cta_png_produces_transparent_canvas_with_bottom_box(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "cta.png"

    spec = render_cta_png("Cek Fortis Circle di bio", 1080, 1920, destination)

    assert spec is not None
    assert spec.path == destination
    assert (spec.x, spec.y) == (0, 0)
    assert spec.fit == "native"
    assert destination.exists()

    with Image.open(destination) as image:
        assert image.mode == "RGBA"
        assert image.size == (1080, 1920)
        alpha = image.getchannel("A")
        bbox = alpha.getbbox()
        assert bbox is not None
        left, top, right, bottom = bbox
        assert spec.content_top == top
        assert left >= 0 and right <= 1080
        assert bottom <= 1920 - round(CTA_BOTTOM_OFFSET_RATIO * 1920) + 1
        assert right - left <= round(CTA_WIDTH_RATIO * 1080) + 1
        assert top > 1920 // 2
        # Center pixel inside the box has the translucent dark background.
        center_x = (left + right) // 2
        assert alpha.getpixel((center_x, top + 2)) > 100
        # Top-left corner remains fully transparent.
        assert alpha.getpixel((0, 0)) == 0


def test_render_cta_png_handles_long_text_on_full_canvas(tmp_path: Path) -> None:
    destination = tmp_path / "cta-long.png"

    spec = render_cta_png("A" * 160, 1080, 1920, destination)

    assert spec is not None
    with Image.open(destination) as image:
        assert image.size == (1080, 1920)
        bbox = image.getchannel("A").getbbox()
        assert bbox is not None
        assert bbox[3] <= 1920 - round(CTA_BOTTOM_OFFSET_RATIO * 1920) + 1


def test_render_cta_png_with_multiline_text_caps_box_height(tmp_path: Path) -> None:
    destination = tmp_path / "cta-multi.png"

    render_cta_png("baris satu\nbaris dua\nbaris tiga", 1080, 1920, destination)

    with Image.open(destination) as image:
        bbox = image.getchannel("A").getbbox()
        assert bbox is not None
        # Even at CTA_MAX_LINES with minimum padding, the box is far shorter
        # than a third of the canvas height.
        assert (bbox[3] - bbox[1]) < 600
        assert CTA_MAX_LINES == 3


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_render_cta_png_returns_none_for_empty_text(text: str, tmp_path: Path) -> None:
    destination = tmp_path / "cta.png"

    assert render_cta_png(text, 1080, 1920, destination) is None
    assert not destination.exists()


def test_render_cta_png_raises_overlay_error_when_destination_unwritable(
    tmp_path: Path,
) -> None:
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")

    with pytest.raises(OverlayError):
        render_cta_png("Teks CTA", 1080, 1920, blocker / "cta.png")


def test_render_cta_png_requires_positive_canvas(tmp_path: Path) -> None:
    with pytest.raises(OverlayError):
        render_cta_png("Teks CTA", 0, 1920, tmp_path / "cta.png")
