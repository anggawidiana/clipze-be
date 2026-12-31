from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from ..models import SubtitlePreset
from .overlays import (
    CTA_BOTTOM_OFFSET_RATIO,
    CTA_END_SECONDS,
    CTA_FONT_SIZE,
    CTA_LINE_HEIGHT_RATIO,
    CTA_MAX_LINES,
    CTA_PADDING_Y,
)
from .title_card import (
    DEFAULT_TEMPLATE_FONT_PATH,
    ELLIPSIS,
    TitleCardError,
    _load_font,
)
from .types import Transcript

DEFAULT_SUBTITLE_FONT_PATH = DEFAULT_TEMPLATE_FONT_PATH
DEFAULT_SUBTITLE_FONT_DIR = DEFAULT_TEMPLATE_FONT_PATH.parent
SUBTITLE_FONT_FAMILY = "Plus Jakarta Sans"

MAX_WIDTH_RATIO = 0.84
MAX_LINES = 2
PORTRAIT_BOTTOM_MARGIN_RATIO = 0.23
LANDSCAPE_BOTTOM_MARGIN_RATIO = 0.09
SQUARE_BOTTOM_MARGIN_RATIO = 0.11
CTA_GAP_RATIO = 0.02
SAFE_TOP_RATIO = 0.07
MIN_PAGE_DISPLAY_SECONDS = 0.25
WORD_MIN_SECONDS = 0.02
FIT_FONT_SCALE = 0.85
LAYOUT_FONT_SCALE = 0.55
_PUNCTUATION_STRIP = "\"'”’»)]}"
_SENTENCE_END = ".!?…。！？"

PRIMARY_COLOR = "&H00FFFFFF"
# Lime #A3E635 in ASS BGR order (&H00BBGGRR).
HIGHLIGHT_COLOR = "&H0035E6A3"
OUTLINE_COLOR = "&H00000000"
SHADOW_COLOR = "&H99000000"
BOX_COLOR = "&H66000000"

SUPPORTED_LANGUAGES = frozenset({"id", "en"})


class SubtitleError(Exception):
    """Raised when subtitles cannot be laid out or written for a clip."""


@dataclass(frozen=True)
class SubtitlePresetConfig:
    key: str
    style_name: str
    uppercase: bool
    max_words: int
    font_size_ratio: float
    font_weight: int
    bold: bool
    highlight_active_word: bool
    border_style: int
    outline_ratio: float
    shadow_ratio: float
    box_padding_ratio: float
    line_height_ratio: float
    max_page_seconds: float
    pause_seconds: float
    hold_seconds: float


@dataclass(frozen=True)
class SubtitleWord:
    text: str
    start: float
    end: float


@dataclass(frozen=True)
class SubtitlePiece:
    word_index: int
    text: str


SubtitleLine = tuple[SubtitlePiece, ...]


@dataclass(frozen=True)
class SubtitlePage:
    words: tuple[SubtitleWord, ...]
    start: float
    end: float
    font_size: int
    lines: tuple[SubtitleLine, ...]

    @property
    def plain_text(self) -> str:
        return "\n".join(" ".join(piece.text for piece in line) for line in self.lines)


PRESET_CONFIGS: dict[str, SubtitlePresetConfig] = {
    "bold": SubtitlePresetConfig(
        key="bold",
        style_name="ClipzeBold",
        uppercase=True,
        max_words=3,
        font_size_ratio=0.07,
        font_weight=800,
        bold=True,
        highlight_active_word=True,
        border_style=1,
        outline_ratio=0.10,
        shadow_ratio=0.04,
        box_padding_ratio=0.0,
        line_height_ratio=1.12,
        max_page_seconds=2.4,
        pause_seconds=0.5,
        hold_seconds=0.10,
    ),
    "clean": SubtitlePresetConfig(
        key="clean",
        style_name="ClipzeClean",
        uppercase=False,
        max_words=6,
        font_size_ratio=0.052,
        font_weight=600,
        bold=False,
        highlight_active_word=False,
        border_style=1,
        outline_ratio=0.036,
        shadow_ratio=0.03,
        box_padding_ratio=0.0,
        line_height_ratio=1.2,
        max_page_seconds=4.0,
        pause_seconds=0.6,
        hold_seconds=0.12,
    ),
    "classic": SubtitlePresetConfig(
        key="classic",
        style_name="ClipzeClassic",
        uppercase=False,
        max_words=10,
        font_size_ratio=0.045,
        font_weight=600,
        bold=False,
        highlight_active_word=False,
        border_style=3,
        outline_ratio=0.0,
        shadow_ratio=0.0,
        box_padding_ratio=0.22,
        line_height_ratio=1.18,
        max_page_seconds=5.5,
        pause_seconds=0.7,
        hold_seconds=0.14,
    ),
}

SUBTITLE_PRESETS: tuple[str, ...] = ("none", *PRESET_CONFIGS.keys())


def get_preset_config(preset: str) -> SubtitlePresetConfig:
    if preset == "none":
        raise SubtitleError("Preset subtitle none tidak menghasilkan cue.")
    config = PRESET_CONFIGS.get(preset)
    if config is None:
        raise SubtitleError(f"Preset subtitle tidak dikenal: {preset}.")
    return config


def is_supported_subtitle_language(language: str | None) -> bool:
    if not isinstance(language, str):
        return False
    primary = language.strip().lower().replace("_", "-").split("-", 1)[0]
    return primary in SUPPORTED_LANGUAGES


def subtitle_font_size(preset: str, width: int, height: int) -> int:
    config = get_preset_config(preset)
    return max(1, round(min(width, height) * config.font_size_ratio))


def safe_bottom_ratio(width: int, height: int) -> float:
    if height > width:
        return PORTRAIT_BOTTOM_MARGIN_RATIO
    if width > height:
        return LANDSCAPE_BOTTOM_MARGIN_RATIO
    return SQUARE_BOTTOM_MARGIN_RATIO


def normal_bottom_y(width: int, height: int) -> int:
    return max(0, round(height * (1.0 - safe_bottom_ratio(width, height))))


def estimate_cta_top(width: int, height: int) -> int:
    """Conservative top of the tallest CTA box used as a fallback."""

    scale = min(width, height) / 1080.0
    max_size = max(1, round(CTA_FONT_SIZE * scale))
    line_height = max(1, round(max_size * CTA_LINE_HEIGHT_RATIO))
    padding_y = max(0, round(CTA_PADDING_Y * scale))
    box_height = padding_y * 2 + line_height * CTA_MAX_LINES
    bottom_margin = round(CTA_BOTTOM_OFFSET_RATIO * height)
    return max(0, height - bottom_margin - box_height)


def escape_ass_text(text: str) -> str:
    """Escape transcript text so it renders literally in an ASS event."""

    protected = text.replace("\\", "\\\u200b")
    return protected.replace("{", "\\{").replace("}", "\\}")


def normalize_subtitle_words(
    transcript: Transcript,
    *,
    preset: str,
    clip_start: float,
    clip_end: float,
    caption_end: float | None = None,
) -> tuple[SubtitleWord, ...]:
    """Convert global transcript words into non-overlapping clip-local words."""

    if preset == "none":
        return ()

    config = get_preset_config(preset)
    clip_duration = max(0.0, clip_end - clip_start)
    cutoff = clip_duration

    if caption_end is not None:
        cutoff = min(cutoff, max(0.0, caption_end))

    if cutoff <= 1e-9:
        return ()

    collected: list[tuple[float, int, str, float]] = []

    for index, word in enumerate(transcript.words):
        text = " ".join(str(word.word).split()).strip()
        if not text:
            continue

        global_end = float(word.end)
        global_start = float(word.start)

        if global_end <= clip_start or global_start >= clip_start + cutoff:
            continue

        start = max(0.0, global_start - clip_start)
        end = min(cutoff, global_end - clip_start)

        if start >= cutoff:
            continue

        if end <= start:
            end = min(cutoff, start + WORD_MIN_SECONDS)

        if end <= start:
            continue

        if config.uppercase:
            text = text.upper()

        collected.append((start, index, text, end))

    collected.sort(key=lambda item: (item[0], item[1]))

    normalized: list[SubtitleWord] = []
    previous_start = 0.0

    for start, _index, text, end in collected:
        if start < previous_start:
            start = previous_start

        if start >= cutoff:
            continue

        if end <= start:
            end = min(cutoff, start + WORD_MIN_SECONDS)

        if end <= start:
            continue

        normalized.append(SubtitleWord(text=text, start=start, end=end))
        previous_start = start

    return tuple(normalized)


def group_subtitle_pages(
    words: Sequence[SubtitleWord],
    *,
    preset: str,
    width: int,
    height: int,
    font_path: Path | str | None = None,
    caption_end: float | None = None,
) -> list[SubtitlePage]:
    """Group clip-local words into timed, wrapped subtitle pages."""

    if width <= 0 or height <= 0:
        raise SubtitleError("Dimensi kanvas subtitle harus positif.")

    config = get_preset_config(preset)

    if not words:
        return []

    resolved_font = _resolve_font_path(font_path)
    base_size = max(1, round(min(width, height) * config.font_size_ratio))
    padding = _box_padding(config, base_size)
    max_width = max(1, round(width * MAX_WIDTH_RATIO) - (2 * padding))
    cutoff = (
        max(0.0, caption_end)
        if caption_end is not None
        else max(word.end for word in words)
    )

    raw_pages: list[list[SubtitleWord]] = []
    current: list[SubtitleWord] = []

    for word in words:
        if current:
            previous = current[-1]
            should_break = (
                _ends_sentence(previous.text)
                or word.start - previous.end >= config.pause_seconds
                or len(current) >= config.max_words
                or word.start - current[0].start >= config.max_page_seconds - 1e-9
            )

            if should_break:
                raw_pages.append(current)
                current = []
            else:
                candidate = [*current, word]
                if not _page_fits(
                    candidate,
                    base_size=base_size,
                    min_scale=FIT_FONT_SCALE,
                    max_width=max_width,
                    font_path=resolved_font,
                    weight=config.font_weight,
                ):
                    raw_pages.append(current)
                    current = []

        current.append(word)

    if current:
        raw_pages.append(current)

    pages: list[SubtitlePage] = []
    previous_end = 0.0

    for index, raw_page in enumerate(raw_pages):
        start = max(raw_page[0].start, previous_end)

        if start >= cutoff - 1e-9:
            break

        last = raw_page[-1]
        desired_end = max(
            last.end + config.hold_seconds,
            start + MIN_PAGE_DISPLAY_SECONDS,
        )

        if index + 1 < len(raw_pages):
            next_start = raw_pages[index + 1][0].start

            if next_start > start:
                desired_end = min(desired_end, next_start)

        end = min(cutoff, desired_end)

        if end <= start:
            end = min(cutoff, start + WORD_MIN_SECONDS)

        if end <= start:
            continue

        font_size, lines = _layout_page(
            raw_page,
            base_size=base_size,
            max_width=max_width,
            font_path=resolved_font,
            weight=config.font_weight,
        )
        pages.append(
            SubtitlePage(
                words=tuple(raw_page),
                start=start,
                end=end,
                font_size=font_size,
                lines=lines,
            )
        )
        previous_end = end

    return pages


def write_clip_subtitles(
    transcript: Transcript,
    *,
    preset: str,
    clip_start: float,
    clip_end: float,
    width: int,
    height: int,
    destination: Path,
    caption_end: float | None = None,
    cta_active: bool = False,
    cta_timing: Literal["end", "full"] = "end",
    cta_content_top: int | None = None,
    font_path: Path | str | None = None,
) -> Path | None:
    """Create a clip-local ASS file; returns `None` when there are no cues."""

    if preset == "none":
        return None

    config = get_preset_config(preset)
    word_preset: SubtitlePreset = preset  # type: ignore[assignment]

    if width <= 0 or height <= 0:
        raise SubtitleError("Dimensi kanvas subtitle harus positif.")

    clip_duration = max(0.0, clip_end - clip_start)
    cutoff = clip_duration

    if caption_end is not None:
        cutoff = min(cutoff, max(0.0, caption_end))

    if cutoff <= 1e-9:
        return None

    words = normalize_subtitle_words(
        transcript,
        preset=word_preset,
        clip_start=clip_start,
        clip_end=clip_end,
        caption_end=cutoff,
    )

    if not words:
        return None

    pages = group_subtitle_pages(
        words,
        preset=preset,
        width=width,
        height=height,
        font_path=font_path,
        caption_end=cutoff,
    )

    if not pages:
        return None

    bands = _build_bands(
        config,
        width=width,
        height=height,
        clip_duration=clip_duration,
        cutoff=cutoff,
        cta_active=cta_active,
        cta_timing=cta_timing,
        cta_content_top=cta_content_top,
    )
    document = _build_ass_document(
        pages,
        config=config,
        width=width,
        height=height,
        bands=bands,
    )

    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(document, encoding="utf-8", newline="\n")
    except OSError as error:
        destination.unlink(missing_ok=True)
        raise SubtitleError(f"Gagal menulis file subtitle ASS: {error}") from error

    return destination


def format_ass_timestamp(seconds: float) -> str:
    total_cs = _centiseconds(seconds)
    cs = total_cs % 100
    total_seconds = total_cs // 100
    sec = total_seconds % 60
    minutes = (total_seconds // 60) % 60
    hours = total_seconds // 3600
    return f"{hours}:{minutes:02d}:{sec:02d}.{cs:02d}"


def _centiseconds(seconds: float) -> int:
    return max(0, int(math.floor(max(0.0, seconds) * 100.0 + 0.5 + 1e-9)))


def _resolve_font_path(font_path: Path | str | None) -> Path:
    return Path(font_path) if font_path is not None else DEFAULT_SUBTITLE_FONT_PATH


@lru_cache(maxsize=64)
def _measure_font(font_path_text: str, size: int, weight: int) -> object:
    try:
        return _load_font(Path(font_path_text), size, weight)
    except TitleCardError as error:
        raise SubtitleError(f"Font subtitle tidak dapat dimuat: {error}") from error


def _box_padding(config: SubtitlePresetConfig, font_size: int) -> int:
    return max(0, round(font_size * config.box_padding_ratio))


def _outline_and_shadow(
    config: SubtitlePresetConfig, font_size: int
) -> tuple[int, int]:
    if config.border_style == 3:
        return _box_padding(config, font_size), 0
    return (
        max(1, round(font_size * config.outline_ratio)),
        max(0, round(font_size * config.shadow_ratio)),
    )


def _ends_sentence(text: str) -> bool:
    stripped = text.rstrip(_PUNCTUATION_STRIP)
    return bool(stripped) and stripped[-1] in _SENTENCE_END


def _page_fits(
    words: Sequence[SubtitleWord],
    *,
    base_size: int,
    min_scale: float,
    max_width: int,
    font_path: Path,
    weight: int,
) -> bool:
    min_size = max(1, round(base_size * min_scale))
    texts = [word.text for word in words]

    for size in range(base_size, min_size - 1, -1):
        font = _measure_font(str(font_path), size, weight)
        if _layout_lines(texts, font, max_width, MAX_LINES) is not None:
            return True

    return False


def _layout_page(
    words: Sequence[SubtitleWord],
    *,
    base_size: int,
    max_width: int,
    font_path: Path,
    weight: int,
) -> tuple[int, tuple[SubtitleLine, ...]]:
    texts = [word.text for word in words]
    min_size = max(1, round(base_size * LAYOUT_FONT_SCALE))

    for size in range(base_size, min_size - 1, -1):
        font = _measure_font(str(font_path), size, weight)
        lines = _layout_lines(texts, font, max_width, MAX_LINES)
        if lines is not None:
            return size, lines

    font = _measure_font(str(font_path), min_size, weight)
    unbounded = _layout_lines(texts, font, max_width, 10_000) or ()
    return min_size, _truncate_lines(unbounded, font, max_width, MAX_LINES)


def _layout_lines(
    texts: Sequence[str],
    font: object,
    max_width: int,
    max_lines: int,
) -> tuple[SubtitleLine, ...] | None:
    lines: list[list[SubtitlePiece]] = []
    current: list[SubtitlePiece] = []
    current_width = 0.0
    space_width = float(font.getlength(" "))  # type: ignore[attr-defined]

    for word_index, word in enumerate(texts):
        word_width = float(font.getlength(word))  # type: ignore[attr-defined]

        if word_width <= max_width:
            if not current:
                current = [SubtitlePiece(word_index=word_index, text=word)]
                current_width = word_width
                continue

            candidate_width = current_width + space_width + word_width
            if candidate_width <= max_width + 1e-6:
                current.append(SubtitlePiece(word_index=word_index, text=word))
                current_width = candidate_width
            else:
                lines.append(current)
                current = [SubtitlePiece(word_index=word_index, text=word)]
                current_width = word_width
            continue

        if current:
            lines.append(current)
            current = []
            current_width = 0.0

        chunks = _split_long_word(word, font, max_width)
        for chunk_index, chunk in enumerate(chunks):
            piece = SubtitlePiece(word_index=word_index, text=chunk)
            if chunk_index < len(chunks) - 1:
                lines.append([piece])
            else:
                current = [piece]
                current_width = float(font.getlength(chunk))  # type: ignore[attr-defined]

    if current:
        lines.append(current)

    if len(lines) > max_lines:
        return None

    return tuple(tuple(line) for line in lines)


def _split_long_word(word: str, font: object, max_width: int) -> list[str]:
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

    return chunks or [word]


def _truncate_lines(
    lines: tuple[SubtitleLine, ...],
    font: object,
    max_width: int,
    max_lines: int,
) -> tuple[SubtitleLine, ...]:
    if len(lines) <= max_lines:
        return lines

    kept = [list(line) for line in lines[:max_lines]]
    last = kept[-1]

    if not last:
        last.append(SubtitlePiece(word_index=0, text=ELLIPSIS))
        return tuple(tuple(line) for line in kept)

    last[-1] = SubtitlePiece(word_index=last[-1].word_index, text=last[-1].text)

    while last:
        text = last[-1].text + ELLIPSIS
        candidate = [*last[:-1], SubtitlePiece(last[-1].word_index, text)]
        if _line_width(candidate, font) <= max_width:
            last[:] = candidate
            break

        shortened = last[-1].text[:-1]
        if shortened:
            last[-1] = SubtitlePiece(last[-1].word_index, shortened)
        else:
            last.pop()
    else:
        kept[-1] = [SubtitlePiece(word_index=0, text=ELLIPSIS)]

    return tuple(tuple(line) for line in kept)


def _line_width(pieces: Sequence[SubtitlePiece], font: object) -> float:
    if not pieces:
        return 0.0

    return sum(font.getlength(piece.text) for piece in pieces) + (  # type: ignore[attr-defined]
        font.getlength(" ") * (len(pieces) - 1)  # type: ignore[attr-defined]
    )


def _build_bands(
    config: SubtitlePresetConfig,
    *,
    width: int,
    height: int,
    clip_duration: float,
    cutoff: float,
    cta_active: bool,
    cta_timing: str,
    cta_content_top: int | None,
) -> list[tuple[float, float, int]]:
    normal_y = normal_bottom_y(width, height)
    band_end = max(clip_duration, cutoff)
    bands: list[tuple[float, float, int]] = [(0.0, band_end, normal_y)]

    if not cta_active:
        return bands

    cta_start = 0.0

    if cta_timing != "full":
        cta_start = max(0.0, clip_duration - CTA_END_SECONDS)

    if cta_start >= cutoff - 1e-9:
        return bands

    if cta_content_top is None:
        content_top = estimate_cta_top(width, height)
    else:
        content_top = int(cta_content_top)

    gap = max(1, round(min(width, height) * CTA_GAP_RATIO))
    base_size = max(1, round(min(width, height) * config.font_size_ratio))
    outline, _shadow = _outline_and_shadow(config, base_size)
    line_height = max(1, round(base_size * config.line_height_ratio))
    min_bottom = (
        round(min(width, height) * SAFE_TOP_RATIO) + line_height * MAX_LINES + outline
    )
    shifted_y = max(min_bottom, min(normal_y, content_top - gap))

    if cta_start <= 0.0:
        return [(0.0, band_end, shifted_y)]

    if shifted_y >= normal_y:
        return bands

    return [(0.0, cta_start, normal_y), (cta_start, band_end, shifted_y)]


def _build_ass_document(
    pages: Sequence[SubtitlePage],
    *,
    config: SubtitlePresetConfig,
    width: int,
    height: int,
    bands: Sequence[tuple[float, float, int]],
) -> str:
    base_size = max(1, round(min(width, height) * config.font_size_ratio))
    outline, shadow = _outline_and_shadow(config, base_size)

    if config.border_style == 3:
        outline_color = BOX_COLOR
        back_color = BOX_COLOR
    else:
        outline_color = OUTLINE_COLOR
        back_color = SHADOW_COLOR

    bold_flag = "-1" if config.bold else "0"
    style_line = (
        f"Style: {config.style_name},{SUBTITLE_FONT_FAMILY},{base_size},"
        f"{PRIMARY_COLOR},{PRIMARY_COLOR},{outline_color},{back_color},"
        f"{bold_flag},0,0,0,100,100,0,0,{config.border_style},"
        f"{outline},{shadow},2,0,0,0,1"
    )

    events: list[str] = []
    center_x = width // 2

    for page in pages:
        transitions = _transition_times(page)
        word_count = len(page.words)

        if config.highlight_active_word:
            segments = [
                (
                    transitions[active_index],
                    (
                        transitions[active_index + 1]
                        if active_index + 1 < word_count
                        else page.end
                    ),
                    active_index,
                )
                for active_index in range(word_count)
            ]
        else:
            segments = [(page.start, page.end, None)]

        for segment_start, segment_end, active_index in segments:
            if segment_end - segment_start <= 1e-9:
                continue

            text = _format_page_text(page, highlight_index=active_index)

            for band_start, band_end, bottom_y in bands:
                event_start = max(segment_start, band_start)
                event_end = min(segment_end, band_end)

                if event_end - event_start <= 1e-9:
                    continue

                start_cs = _centiseconds(event_start)
                end_cs = _centiseconds(event_end)

                if end_cs <= start_cs:
                    continue

                override = f"{{\\an2\\pos({center_x},{bottom_y})\\fs{page.font_size}}}"
                events.append(
                    "Dialogue: 0,"
                    f"{_format_centiseconds(start_cs)},"
                    f"{_format_centiseconds(end_cs)},"
                    f"{config.style_name},,0,0,0,,{override}{text}"
                )

    header = [
        "[Script Info]",
        "; Generated by Clipze",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "Collisions: Normal",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        style_line,
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text",
        *events,
        "",
    ]
    return "\n".join(header)


def _transition_times(page: SubtitlePage) -> list[float]:
    times: list[float] = []
    previous = page.start

    for index, word in enumerate(page.words):
        if index == 0:
            current = page.start
        else:
            current = min(page.end, max(page.start, word.start))
            current = max(current, previous)

        times.append(current)
        previous = current

    return times


def _format_centiseconds(total_cs: int) -> str:
    cs = total_cs % 100
    total_seconds = total_cs // 100
    sec = total_seconds % 60
    minutes = (total_seconds // 60) % 60
    hours = total_seconds // 3600
    return f"{hours}:{minutes:02d}:{sec:02d}.{cs:02d}"


def _format_page_text(page: SubtitlePage, *, highlight_index: int | None) -> str:
    line_strings: list[str] = []

    for line in page.lines:
        pieces: list[str] = []
        for piece in line:
            raw = escape_ass_text(piece.text)
            if highlight_index is not None and piece.word_index == highlight_index:
                raw = f"{{\\1c{HIGHLIGHT_COLOR}&}}{raw}{{\\1c{PRIMARY_COLOR}&}}"
            pieces.append(raw)
        line_strings.append(" ".join(pieces))

    return "\\N".join(line_strings)


__all__ = [
    "DEFAULT_SUBTITLE_FONT_DIR",
    "DEFAULT_SUBTITLE_FONT_PATH",
    "HIGHLIGHT_COLOR",
    "LANDSCAPE_BOTTOM_MARGIN_RATIO",
    "MAX_LINES",
    "MAX_WIDTH_RATIO",
    "PORTRAIT_BOTTOM_MARGIN_RATIO",
    "PRESET_CONFIGS",
    "PRIMARY_COLOR",
    "SQUARE_BOTTOM_MARGIN_RATIO",
    "SUBTITLE_PRESETS",
    "SubtitleError",
    "SubtitleLine",
    "SubtitlePage",
    "SubtitlePiece",
    "SubtitlePresetConfig",
    "SubtitleWord",
    "escape_ass_text",
    "estimate_cta_top",
    "format_ass_timestamp",
    "get_preset_config",
    "group_subtitle_pages",
    "is_supported_subtitle_language",
    "normal_bottom_y",
    "normalize_subtitle_words",
    "safe_bottom_ratio",
    "subtitle_font_size",
    "write_clip_subtitles",
]
