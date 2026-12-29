from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover - dependency is required at runtime
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageFont = None  # type: ignore[assignment]

DEFAULT_TEMPLATE_FONT_PATH = (
    Path(__file__).resolve().parent.parent
    / "assets"
    / "fonts"
    / "PlusJakartaSans-Variable.ttf"
)

FONT_WEIGHT = 500
FONT_SIZE = 54
MIN_FONT_SIZE = 36
LINE_HEIGHT_RATIO = 1.25
PADDING_Y = 28
PADDING_X = 48
TOP_OFFSET_RATIO = 0.12
MAX_LINES = 3
BACKGROUND_COLOR = (255, 255, 255, 255)
TEXT_COLOR = (0, 0, 0, 255)
ELLIPSIS = "\u2026"


class TitleCardError(Exception):
    """Raised when the title card font, layout, or PNG cannot be produced."""


@dataclass(frozen=True)
class TitleCardLayout:
    text: str
    font_path: Path
    font_size: int
    line_height: int
    lines: tuple[str, ...]
    y: int
    padding_x: int
    padding_y: int
    strip_height: int
    canvas_width: int
    canvas_height: int


@dataclass(frozen=True)
class TitleCardOverlay:
    path: Path
    y: int


def resolve_title_card_text(
    hook_title: str | None, title: str | None, order: int
) -> str:
    """Choose the banner text: AI hook title, then clip title, then `Klip N`."""

    for value in (hook_title, title):
        if isinstance(value, str):
            text = " ".join(value.split()).strip()

            if text:
                return text

    return f"Klip {order}"


def wrap_text(text: str, font: object, max_width: int) -> list[str]:
    """Word-wrap `text` to `max_width` pixels; long words are split by character."""

    words = text.split()

    if not words:
        return []

    lines: list[str] = []
    current = ""

    for word in words:
        if font.getlength(word) <= max_width:  # type: ignore[attr-defined]
            candidate = f"{current} {word}".strip()

            if font.getlength(candidate) <= max_width:  # type: ignore[attr-defined]
                current = candidate
                continue

            if current:
                lines.append(current)

            current = word
            continue

        if current:
            lines.append(current)
            current = ""

        chunks = _break_long_word(word, font, max_width)
        lines.extend(chunks[:-1])
        current = chunks[-1]

    if current:
        lines.append(current)

    return lines


def layout_title_card(
    text: str,
    canvas_width: int,
    canvas_height: int,
    font_path: Path | None = None,
) -> TitleCardLayout:
    """Compute font size, wrapped lines, and strip geometry for a canvas."""

    _ensure_pillow()

    if canvas_width <= 0 or canvas_height <= 0:
        raise TitleCardError("Dimensi kanvas title card harus positif.")

    resolved_text = " ".join(text.split()).strip()

    if not resolved_text:
        raise TitleCardError("Teks title card tidak boleh kosong.")

    path = Path(font_path) if font_path is not None else DEFAULT_TEMPLATE_FONT_PATH
    scale = min(canvas_width, canvas_height) / 1080.0
    max_size = max(1, round(FONT_SIZE * scale))
    min_size = max(1, min(max_size, round(MIN_FONT_SIZE * scale)))
    padding_x = max(0, round(PADDING_X * scale))
    padding_y = max(0, round(PADDING_Y * scale))
    max_width = max(1, canvas_width - 2 * padding_x)

    chosen_font = None
    chosen_size = min_size
    chosen_lines: list[str] = []

    for size in range(max_size, min_size - 1, -1):
        font = _load_font(path, size)
        lines = wrap_text(resolved_text, font, max_width)

        if lines and len(lines) <= MAX_LINES:
            chosen_font = font
            chosen_size = size
            chosen_lines = lines
            break

    if chosen_font is None:
        chosen_font = _load_font(path, min_size)
        chosen_lines = wrap_text(resolved_text, chosen_font, max_width)

        if len(chosen_lines) > MAX_LINES:
            chosen_lines = chosen_lines[:MAX_LINES]
            chosen_lines[-1] = _ellipsize(chosen_lines[-1], chosen_font, max_width)

    line_height = max(1, round(chosen_size * LINE_HEIGHT_RATIO))
    strip_height = padding_y * 2 + line_height * len(chosen_lines)
    y = round(canvas_height * TOP_OFFSET_RATIO)

    if y + strip_height > canvas_height:
        y = max(0, canvas_height - strip_height)

    return TitleCardLayout(
        text=resolved_text,
        font_path=path,
        font_size=chosen_size,
        line_height=line_height,
        lines=tuple(chosen_lines),
        y=y,
        padding_x=padding_x,
        padding_y=padding_y,
        strip_height=strip_height,
        canvas_width=canvas_width,
        canvas_height=canvas_height,
    )


def render_title_card_png(
    text: str,
    canvas_width: int,
    canvas_height: int,
    destination: Path,
    font_path: Path | None = None,
) -> TitleCardOverlay:
    """Render a full-width white banner PNG with centered black text."""

    _ensure_pillow()
    layout = layout_title_card(text, canvas_width, canvas_height, font_path)
    font = _load_font(layout.font_path, layout.font_size)
    image = Image.new(  # type: ignore[union-attr]
        "RGBA", (canvas_width, layout.strip_height), BACKGROUND_COLOR
    )
    draw = ImageDraw.Draw(image)
    center_x = canvas_width / 2

    for index, line in enumerate(layout.lines):
        center_y = (
            layout.padding_y + layout.line_height * index + (layout.line_height / 2)
        )
        draw.text(
            (center_x, center_y),
            line,
            font=font,
            fill=TEXT_COLOR,
            anchor="mm",
        )

    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        image.save(destination, format="PNG")
    except OSError as error:
        raise TitleCardError(f"Gagal menyimpan banner title card: {error}") from error

    return TitleCardOverlay(path=destination, y=layout.y)


def _ensure_pillow() -> None:
    if Image is None or ImageDraw is None or ImageFont is None:
        raise TitleCardError(
            "Pillow belum terpasang; jalankan pip install -e '.[dev]'."
        )


def _load_font(path: Path, size: int, weight: int = FONT_WEIGHT) -> object:
    _ensure_pillow()

    try:
        font = ImageFont.truetype(str(path), size=size)  # type: ignore[union-attr]
    except (OSError, ValueError) as error:
        raise TitleCardError(
            f"Font title card tidak dapat dimuat dari {path}: {error}"
        ) from error

    _apply_weight(font, weight)
    return font


def _apply_weight(font: object, weight: int = FONT_WEIGHT) -> None:
    """Select a variable-font weight; static fonts are left as-is."""

    try:
        axes = font.get_variation_axes()  # type: ignore[attr-defined]
    except (AttributeError, OSError, ValueError):
        return

    if not axes:
        return

    values: list[float] = []

    for axis in axes:
        name = axis.get("name", b"")

        if isinstance(name, bytes):
            name = name.decode("utf-8", errors="ignore")

        value = axis.get("default", axis.get("minimum", 0))

        if "weight" in str(name).lower():
            low = axis.get("minimum", 100)
            high = axis.get("maximum", 900)
            value = max(low, min(high, weight))

        values.append(float(value))

    try:
        font.set_variation_by_axes(values)  # type: ignore[attr-defined]
    except (AttributeError, OSError, ValueError):
        return


def _break_long_word(word: str, font: object, max_width: int) -> list[str]:
    chunks: list[str] = []
    buffer = ""

    for character in word:
        candidate = buffer + character

        if buffer and font.getlength(candidate) > max_width:  # type: ignore[attr-defined]
            chunks.append(buffer)
            buffer = character
        else:
            buffer = candidate

    if buffer:
        chunks.append(buffer)

    return chunks


def _ellipsize(line: str, font: object, max_width: int) -> str:
    text = line.rstrip()

    while text and font.getlength(text + ELLIPSIS) > max_width:  # type: ignore[attr-defined]
        text = text[:-1].rstrip()

    if not text:
        return ELLIPSIS

    return text + ELLIPSIS
