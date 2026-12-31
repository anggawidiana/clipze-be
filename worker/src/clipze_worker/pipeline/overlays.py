from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .title_card import (
    ELLIPSIS,
    TitleCardError,
    _ellipsize,
    _load_font,
    wrap_text,
)

try:
    from PIL import Image, ImageDraw
except ImportError:  # pragma: no cover - dependency is required at runtime
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]

DEFAULT_CTA_FONT_PATH = (
    Path(__file__).resolve().parent.parent
    / "assets"
    / "fonts"
    / "PlusJakartaSans-Variable.ttf"
)

CTA_END_SECONDS = 4.0
POSTER_END_SECONDS = 4.0
HOOK_MIN_SECONDS = 1.0

LOGO_WIDTH_RATIO = 0.16
LOGO_MAX_HEIGHT_RATIO = 0.10
LOGO_MARGIN_RATIO = 0.04
LOGO_FACE_PAD_RATIO = 0.20
LOGO_SAMPLE_COUNT = 8

CTA_WIDTH_RATIO = 0.82
CTA_BOTTOM_OFFSET_RATIO = 0.16
CTA_MAX_LINES = 3
CTA_FONT_SIZE = 44
CTA_MIN_FONT_SIZE = 26
CTA_FONT_WEIGHT = 600
CTA_LINE_HEIGHT_RATIO = 1.25
CTA_PADDING_X = 36
CTA_PADDING_Y = 22
CTA_CORNER_RADIUS = 24
CTA_BACKGROUND_COLOR = (0, 0, 0, 184)
CTA_TEXT_COLOR = (255, 255, 255, 255)

OverlayFit = Literal["native", "fullscreen", "logo"]


class OverlayError(Exception):
    """Raised when an overlay asset cannot be laid out or saved."""


@dataclass(frozen=True)
class OverlaySpec:
    """One overlay image placed on the rendered clip."""

    path: Path
    x: int | str
    y: int | str
    enable: str | None = None
    fit: OverlayFit = "native"
    content_top: int | None = None


def enable_until(seconds: float) -> str:
    return f"lt(t,{seconds:.3f})"


def enable_from(seconds: float) -> str:
    return f"gte(t,{seconds:.3f})"


def hook_window_seconds(clip_duration: float, hook_max_percent: int) -> float:
    duration = max(0.0, clip_duration)
    window = duration * hook_max_percent / 100.0
    return min(duration, max(HOOK_MIN_SECONDS, window))


def end_window_start(
    clip_duration: float, window_seconds: float = POSTER_END_SECONDS
) -> float:
    return max(0.0, clip_duration - window_seconds)


def render_cta_png(
    text: str,
    canvas_width: int,
    canvas_height: int,
    destination: Path,
    *,
    font_path: Path | str | None = None,
) -> OverlaySpec | None:
    """Render a transparent full-canvas PNG with a centered CTA box near the bottom."""

    if not isinstance(text, str):
        return None

    resolved_text = " ".join(text.split()).strip()

    if not resolved_text:
        return None

    if canvas_width <= 0 or canvas_height <= 0:
        raise OverlayError("Dimensi kanvas CTA harus positif.")

    if Image is None or ImageDraw is None:
        raise OverlayError("Pillow belum terpasang; CTA tidak dapat digambar.")

    path = Path(font_path) if font_path is not None else DEFAULT_CTA_FONT_PATH
    scale = min(canvas_width, canvas_height) / 1080.0
    max_size = max(1, round(CTA_FONT_SIZE * scale))
    min_size = max(1, min(max_size, round(CTA_MIN_FONT_SIZE * scale)))
    padding_x = max(0, round(CTA_PADDING_X * scale))
    padding_y = max(0, round(CTA_PADDING_Y * scale))
    radius = max(0, round(CTA_CORNER_RADIUS * scale))
    max_box_width = max(1, round(CTA_WIDTH_RATIO * canvas_width))
    max_text_width = max(1, max_box_width - 2 * padding_x)

    chosen_font = None
    chosen_size = min_size
    chosen_lines: list[str] = []

    try:
        for size in range(max_size, min_size - 1, -1):
            font = _load_font(path, size, CTA_FONT_WEIGHT)
            lines = wrap_text(resolved_text, font, max_text_width)

            if lines and len(lines) <= CTA_MAX_LINES:
                chosen_font = font
                chosen_size = size
                chosen_lines = lines
                break

        if chosen_font is None:
            chosen_font = _load_font(path, min_size, CTA_FONT_WEIGHT)
            chosen_lines = wrap_text(resolved_text, chosen_font, max_text_width)

            if len(chosen_lines) > CTA_MAX_LINES:
                chosen_lines = chosen_lines[:CTA_MAX_LINES]
                chosen_lines[-1] = _ellipsize(
                    chosen_lines[-1], chosen_font, max_text_width
                )
    except TitleCardError as error:
        raise OverlayError(str(error)) from error

    if not chosen_lines:
        return None

    line_height = max(1, round(chosen_size * CTA_LINE_HEIGHT_RATIO))
    widest_line = max(
        int(chosen_font.getlength(line))
        for line in chosen_lines  # type: ignore[attr-defined]
    )
    box_width = min(max_box_width, max(1, widest_line + 2 * padding_x))
    box_height = padding_y * 2 + line_height * len(chosen_lines)
    box_x = round((canvas_width - box_width) / 2)
    bottom_margin = round(CTA_BOTTOM_OFFSET_RATIO * canvas_height)
    box_y = max(0, canvas_height - bottom_margin - box_height)

    try:
        image = Image.new("RGBA", (canvas_width, canvas_height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle(
            (box_x, box_y, box_x + box_width, box_y + box_height),
            radius=min(radius, box_width // 2, box_height // 2),
            fill=CTA_BACKGROUND_COLOR,
        )
        center_x = box_x + box_width / 2

        for index, line in enumerate(chosen_lines):
            center_y = box_y + padding_y + line_height * index + line_height / 2
            draw.text(
                (center_x, center_y),
                line,
                font=chosen_font,
                fill=CTA_TEXT_COLOR,
                anchor="mm",
            )

        destination.parent.mkdir(parents=True, exist_ok=True)
        image.save(destination, format="PNG")
    except OSError as error:
        raise OverlayError(f"Gagal menyimpan overlay CTA: {error}") from error

    return OverlaySpec(path=destination, x=0, y=0, content_top=box_y)


__all__ = [
    "CTA_BOTTOM_OFFSET_RATIO",
    "CTA_FONT_SIZE",
    "CTA_MAX_LINES",
    "CTA_MIN_FONT_SIZE",
    "CTA_WIDTH_RATIO",
    "ELLIPSIS",
    "HOOK_MIN_SECONDS",
    "LOGO_FACE_PAD_RATIO",
    "LOGO_MARGIN_RATIO",
    "LOGO_MAX_HEIGHT_RATIO",
    "LOGO_SAMPLE_COUNT",
    "LOGO_WIDTH_RATIO",
    "POSTER_END_SECONDS",
    "CTA_END_SECONDS",
    "OverlayError",
    "OverlayFit",
    "OverlaySpec",
    "enable_from",
    "enable_until",
    "end_window_start",
    "hook_window_seconds",
    "render_cta_png",
]
