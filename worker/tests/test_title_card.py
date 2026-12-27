from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from clipze_worker.pipeline.title_card import (
    DEFAULT_TEMPLATE_FONT_PATH,
    ELLIPSIS,
    MAX_LINES,
    TOP_OFFSET_RATIO,
    TitleCardError,
    layout_title_card,
    render_title_card_png,
    resolve_title_card_text,
)


def test_resolve_title_card_text_priority() -> None:
    assert resolve_title_card_text("  Hook  keren ", "Judul", 1) == "Hook keren"
    assert resolve_title_card_text(None, "  Judul klip ", 2) == "Judul klip"
    assert resolve_title_card_text("   ", "Judul", 3) == "Judul"
    assert resolve_title_card_text(None, "   ", 4) == "Klip 4"
    assert resolve_title_card_text(None, None, 5) == "Klip 5"


@pytest.mark.parametrize(
    ("width", "height", "expected_y"),
    [
        (1080, 1920, 230),
        (1920, 1080, 130),
        (1080, 1080, 130),
    ],
)
def test_layout_scales_to_the_canvas(width: int, height: int, expected_y: int) -> None:
    layout = layout_title_card("Tiga hal yang bikin kamu kaget", width, height)

    assert layout.font_size == 54
    assert layout.padding_x == 48
    assert layout.padding_y == 28
    assert layout.y == expected_y
    assert layout.y == round(height * TOP_OFFSET_RATIO)
    assert len(layout.lines) <= MAX_LINES
    assert layout.strip_height == 28 * 2 + layout.line_height * len(layout.lines)


def test_long_text_shrinks_and_stays_within_three_lines() -> None:
    layout = layout_title_card("W" * 64, 1080, 1920)

    assert 36 <= layout.font_size < 54
    assert len(layout.lines) <= MAX_LINES


def test_overlong_text_is_ellipsized_at_minimum_font_size() -> None:
    layout = layout_title_card("x" * 400, 1080, 1920)

    assert layout.font_size == 36
    assert len(layout.lines) == MAX_LINES
    assert layout.lines[-1].endswith(ELLIPSIS)


def test_default_font_is_bundled() -> None:
    assert DEFAULT_TEMPLATE_FONT_PATH.exists()
    assert DEFAULT_TEMPLATE_FONT_PATH.suffix == ".ttf"
    assert (DEFAULT_TEMPLATE_FONT_PATH.parent / "OFL.txt").exists()


def test_render_title_card_png_has_full_width_white_strip_and_black_text(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "banner.png"
    overlay = render_title_card_png(
        "Kenapa orang pintar masih salah investasi?", 1080, 1920, destination
    )
    layout = layout_title_card("Kenapa orang pintar masih salah investasi?", 1080, 1920)

    assert overlay.path == destination
    assert overlay.y == 230
    assert destination.exists()

    with Image.open(destination) as image:
        assert image.mode == "RGBA"
        assert image.size == (1080, layout.strip_height)

        # The strip fills the canvas width edge-to-edge in solid white.
        assert image.getpixel((0, 0)) == (255, 255, 255, 255)
        assert image.getpixel((1079, 0)) == (255, 255, 255, 255)
        assert image.getpixel((540, layout.strip_height - 1)) == (
            255,
            255,
            255,
            255,
        )

        raw = image.tobytes()
        dark_pixels = 0

        for offset in range(0, len(raw), 4):
            red, green, blue, alpha = raw[offset : offset + 4]

            if alpha == 255 and red < 60 and green < 60 and blue < 60:
                dark_pixels += 1

        assert dark_pixels > 0


def test_missing_font_raises_clear_error(tmp_path: Path) -> None:
    with pytest.raises(TitleCardError):
        layout_title_card(
            "Hook",
            1080,
            1920,
            font_path=tmp_path / "missing.ttf",
        )
