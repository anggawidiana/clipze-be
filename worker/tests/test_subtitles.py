from __future__ import annotations

import re
from pathlib import Path

import pytest

from clipze_worker.models import SubtitlePreset
from clipze_worker.pipeline.subtitles import (
    HIGHLIGHT_COLOR,
    MAX_LINES,
    PRESET_CONFIGS,
    PRIMARY_COLOR,
    SUBTITLE_PRESETS,
    SubtitleError,
    SubtitleWord,
    escape_ass_text,
    estimate_cta_top,
    format_ass_timestamp,
    group_subtitle_pages,
    is_supported_subtitle_language,
    normal_bottom_y,
    normalize_subtitle_words,
    safe_bottom_ratio,
    subtitle_font_size,
    write_clip_subtitles,
)
from clipze_worker.pipeline.types import (
    Transcript,
    TranscriptSegment,
    TranscriptWord,
)

DIALOGUE_PREFIX = "Dialogue: 0,"


def make_transcript(
    words: list[tuple[float, float, str]], language: str | None = "id"
) -> Transcript:
    return Transcript(
        language=language,
        duration=60.0,
        segments=(TranscriptSegment(id=0, start=0.0, end=60.0, text="x"),),
        words=tuple(
            TranscriptWord(start=start, end=end, word=text)
            for start, end, text in words
        ),
    )


def even_words(
    texts: list[str], *, start: float = 0.0, step: float = 0.4
) -> list[tuple[float, float, str]]:
    return [
        (start + index * step, start + (index + 0.9) * step, text)
        for index, text in enumerate(texts)
    ]


def dialogue_lines(document: str) -> list[tuple[float, float, str]]:
    result: list[tuple[float, float, str]] = []

    for line in document.splitlines():
        if not line.startswith(DIALOGUE_PREFIX):
            continue

        parts = line.split(",", 9)
        result.append(
            (
                parse_ass_seconds(parts[1]),
                parse_ass_seconds(parts[2]),
                parts[9],
            )
        )

    return result


def parse_ass_seconds(value: str) -> float:
    hours, minutes, seconds = value.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def position_y(text: str) -> int:
    match = re.search(r"\\pos\(\d+,(\d+)\)", text)
    assert match is not None
    return int(match.group(1))


def test_preset_definitions_match_product_defaults() -> None:
    assert SUBTITLE_PRESETS == ("none", "bold", "clean", "classic")
    assert set(PRESET_CONFIGS) == {"bold", "clean", "classic"}
    assert SubtitlePreset.__args__ == ("none", "bold", "clean", "classic")

    bold = PRESET_CONFIGS["bold"]
    assert bold.uppercase is True
    assert bold.highlight_active_word is True
    assert bold.max_words == 3
    assert bold.font_size_ratio == pytest.approx(0.07)
    assert bold.font_weight == 800

    clean = PRESET_CONFIGS["clean"]
    assert clean.uppercase is False
    assert clean.highlight_active_word is False
    assert clean.max_words == 6
    assert clean.font_size_ratio == pytest.approx(0.052)

    classic = PRESET_CONFIGS["classic"]
    assert classic.uppercase is False
    assert classic.highlight_active_word is False
    assert classic.max_words == 10
    assert classic.font_size_ratio == pytest.approx(0.045)
    assert classic.border_style == 3

    assert subtitle_font_size("bold", 1080, 1920) == 76
    assert subtitle_font_size("clean", 1080, 1920) == 56
    assert subtitle_font_size("classic", 1080, 1920) == 49
    assert MAX_LINES == 2


@pytest.mark.parametrize(
    ("width", "height", "ratio"),
    [
        (1080, 1920, 0.23),
        (1920, 1080, 0.09),
        (1080, 1080, 0.11),
    ],
)
def test_safe_bottom_margin_by_orientation(
    width: int, height: int, ratio: float
) -> None:
    assert safe_bottom_ratio(width, height) == pytest.approx(ratio)
    assert normal_bottom_y(width, height) == round(height * (1.0 - ratio))


@pytest.mark.parametrize(
    ("language", "supported"),
    [
        ("id", True),
        ("en", True),
        ("ID", True),
        ("id-ID", True),
        ("en_US", True),
        ("fr", False),
        ("es", False),
        ("", False),
        (None, False),
    ],
)
def test_supported_subtitle_languages(language: str | None, supported: bool) -> None:
    assert is_supported_subtitle_language(language) is supported


def test_escape_ass_text_protects_override_blocks_and_control_sequences() -> None:
    escaped = escape_ass_text("{halo}\\N dunia")

    assert "\\{halo\\}" in escaped
    assert "\\N" not in escaped
    assert "\\\u200bN" in escaped


def test_normalize_subtitle_words_offsets_clamps_cases_and_cutoff() -> None:
    transcript = make_transcript(
        [
            (9.0, 9.5, "sebelum"),
            (10.2, 10.6, "  halo   dunia "),
            (10.6, 11.0, "LAGI"),
            (13.8, 14.4, "terpotong"),
            (14.5, 15.0, "dibuang"),
        ]
    )

    bold = normalize_subtitle_words(
        transcript,
        preset="bold",
        clip_start=10.0,
        clip_end=20.0,
        caption_end=4.0,
    )
    assert [word.text for word in bold] == ["HALO DUNIA", "LAGI", "TERPOTONG"]
    intervals = [(word.start, word.end) for word in bold]
    for actual, expected in zip(
        intervals, [(0.2, 0.6), (0.6, 1.0), (3.8, 4.0)], strict=True
    ):
        assert actual == pytest.approx(expected)

    clean = normalize_subtitle_words(
        transcript,
        preset="clean",
        clip_start=10.0,
        clip_end=20.0,
        caption_end=4.0,
    )
    assert clean[0].text == "halo dunia"
    assert clean[1].text == "LAGI"

    assert (
        normalize_subtitle_words(
            transcript,
            preset="none",
            clip_start=10.0,
            clip_end=20.0,
        )
        == ()
    )


def test_normalize_subtitle_words_handles_overlaps_and_empty_transcript() -> None:
    transcript = make_transcript(
        [
            (0.8, 1.0, "a"),
            (0.2, 0.5, "b"),
            (0.2, 0.25, "c"),
            (0.3, 0.3, ""),
        ]
    )

    words = normalize_subtitle_words(
        transcript,
        preset="clean",
        clip_start=0.0,
        clip_end=3.0,
    )

    assert [word.text for word in words] == ["b", "c", "a"]
    starts = [word.start for word in words]
    assert starts == sorted(starts)
    assert all(word.end > word.start for word in words)
    assert words[-1].end <= 3.0
    assert (
        normalize_subtitle_words(
            make_transcript([]),
            preset="bold",
            clip_start=0.0,
            clip_end=3.0,
        )
        == ()
    )


def test_group_subtitle_pages_respects_word_limits_and_sentence_breaks() -> None:
    texts = [f"kata{i}" for i in range(10)]
    words = normalize_subtitle_words(
        make_transcript(even_words(texts)),
        preset="bold",
        clip_start=0.0,
        clip_end=10.0,
    )
    pages = group_subtitle_pages(words, preset="bold", width=1080, height=1920)

    assert [len(page.words) for page in pages] == [3, 3, 3, 1]
    assert all(page.font_size <= 76 for page in pages)
    assert all(len(page.lines) <= MAX_LINES for page in pages)
    assert all(page.start < page.end for page in pages)
    assert all(
        pages[index].end <= pages[index + 1].start + 1e-9
        for index in range(len(pages) - 1)
    )

    clean_words = normalize_subtitle_words(
        make_transcript(even_words(texts, step=0.25)),
        preset="clean",
        clip_start=0.0,
        clip_end=10.0,
    )
    clean_pages = group_subtitle_pages(
        clean_words, preset="clean", width=1080, height=1920
    )
    assert [len(page.words) for page in clean_pages][:2] == [6, 4]

    classic_words = normalize_subtitle_words(
        make_transcript(even_words([f"kata{i}" for i in range(12)], step=0.2)),
        preset="classic",
        clip_start=0.0,
        clip_end=10.0,
    )
    classic_pages = group_subtitle_pages(
        classic_words, preset="classic", width=1080, height=1920
    )
    assert [len(page.words) for page in classic_pages] == [10, 2]

    sentence_words = normalize_subtitle_words(
        make_transcript(
            [
                (0.0, 0.3, "Halo."),
                (0.4, 0.7, "Apa"),
                (0.7, 1.0, "kabar?"),
                (1.5, 1.8, "Baik."),
            ]
        ),
        preset="clean",
        clip_start=0.0,
        clip_end=5.0,
    )
    sentence_pages = group_subtitle_pages(
        sentence_words, preset="clean", width=1080, height=1920
    )
    assert [page.plain_text for page in sentence_pages] == [
        "Halo.",
        "Apa kabar?",
        "Baik.",
    ]


def test_group_subtitle_pages_breaks_on_pause_and_layout_overflow() -> None:
    pause_words = normalize_subtitle_words(
        make_transcript([(0.0, 0.3, "awal"), (1.0, 1.3, "akhir")]),
        preset="bold",
        clip_start=0.0,
        clip_end=3.0,
    )
    pause_pages = group_subtitle_pages(
        pause_words, preset="bold", width=1080, height=1920
    )
    assert [page.plain_text for page in pause_pages] == ["AWAL", "AKHIR"]

    long_words = normalize_subtitle_words(
        make_transcript(
            [
                (0.0, 0.3, "mempertanggungjawabkan"),
                (0.3, 0.6, "tanggungjawabnya"),
                (0.6, 0.9, "berkelanjutan"),
            ]
        ),
        preset="bold",
        clip_start=0.0,
        clip_end=3.0,
    )
    long_pages = group_subtitle_pages(
        long_words, preset="bold", width=1080, height=1920
    )
    assert all(len(page.lines) <= MAX_LINES for page in long_pages)
    assert all(page.font_size <= 76 for page in long_pages)
    assert all(
        long_pages[index].end <= long_pages[index + 1].start + 1e-9
        for index in range(len(long_pages) - 1)
    )
    assert len(long_pages) >= 2


def test_group_subtitle_pages_keeps_single_long_word_inside_two_lines() -> None:
    words = normalize_subtitle_words(
        make_transcript([(0.0, 0.5, "X" * 80)]),
        preset="bold",
        clip_start=0.0,
        clip_end=2.0,
    )
    pages = group_subtitle_pages(words, preset="bold", width=1080, height=1920)

    assert len(pages) == 1
    page = pages[0]
    assert len(page.lines) == 2
    assert page.plain_text.endswith("…")

    from clipze_worker.pipeline.subtitles import DEFAULT_SUBTITLE_FONT_PATH
    from clipze_worker.pipeline.title_card import _load_font

    font = _load_font(DEFAULT_SUBTITLE_FONT_PATH, page.font_size, 800)
    max_text_width = round(1080 * 0.84)
    for line in page.lines:
        width = sum(font.getlength(piece.text) for piece in line) + font.getlength(
            " "
        ) * (len(line) - 1)
        assert width <= max_text_width


def test_group_subtitle_pages_clamps_pages_to_poster_cutoff() -> None:
    words = normalize_subtitle_words(
        make_transcript(even_words(["satu", "dua", "tiga", "empat"], step=0.5)),
        preset="clean",
        clip_start=0.0,
        clip_end=6.0,
        caption_end=1.5,
    )
    pages = group_subtitle_pages(
        words, preset="clean", width=1080, height=1920, caption_end=1.5
    )

    assert pages
    assert pages[-1].end <= 1.5 + 1e-9
    assert all(page.end <= 1.5 + 1e-9 for page in pages)


def test_write_clip_subtitles_returns_none_without_cues(tmp_path: Path) -> None:
    destination = tmp_path / ".sub-01.ass"
    transcript = make_transcript([])

    assert (
        write_clip_subtitles(
            transcript,
            preset="none",
            clip_start=0.0,
            clip_end=5.0,
            width=1080,
            height=1920,
            destination=destination,
        )
        is None
    )
    assert not destination.exists()

    assert (
        write_clip_subtitles(
            transcript,
            preset="bold",
            clip_start=0.0,
            clip_end=5.0,
            width=1080,
            height=1920,
            destination=destination,
        )
        is None
    )
    assert not destination.exists()


def test_write_clip_subtitles_bold_highlights_active_word_and_escapes_text(
    tmp_path: Path,
) -> None:
    destination = tmp_path / ".sub-01.ass"
    transcript = make_transcript(
        [
            (0.0, 0.4, "halo"),
            (0.4, 0.8, "{dunia}\\N"),
        ]
    )

    result = write_clip_subtitles(
        transcript,
        preset="bold",
        clip_start=0.0,
        clip_end=4.0,
        width=1080,
        height=1920,
        destination=destination,
    )

    assert result == destination
    document = destination.read_text(encoding="utf-8")
    assert "PlayResX: 1080" in document
    assert "PlayResY: 1920" in document
    assert "WrapStyle: 2" in document
    assert "Style: ClipzeBold,Plus Jakarta Sans,76," in document
    assert "&H0035E6A3" not in document.split("[Events]")[0]
    assert f"\\1c{HIGHLIGHT_COLOR}&" in document
    assert f"\\1c{PRIMARY_COLOR}&" in document
    assert "\\{DUNIA\\}" in document
    assert "\\\u200bN" in document

    events = dialogue_lines(document)
    assert events
    assert all(start >= 0.0 and end <= 4.0 for start, end, _ in events)
    for index in range(len(events) - 1):
        assert events[index][1] <= events[index + 1][0] + 1e-9

    first_event_text = events[0][2]
    assert f"{{\\1c{HIGHLIGHT_COLOR}&}}HALO{{\\1c{PRIMARY_COLOR}&}}" in first_event_text
    assert position_y(first_event_text) == 1478
    assert "\\pos(540,1478)" in first_event_text

    last_event_text = events[-1][2]
    assert f"{{\\1c{HIGHLIGHT_COLOR}&}}\\{{DUNIA\\}}\\\u200bN" in last_event_text


def test_write_clip_subtitles_clean_and_classic_styles(tmp_path: Path) -> None:
    transcript = make_transcript(
        [(0.0, 0.4, "Halo"), (0.4, 0.8, "dunia"), (0.8, 1.2, "kita")]
    )

    clean_path = tmp_path / "clean.ass"
    write_clip_subtitles(
        transcript,
        preset="clean",
        clip_start=0.0,
        clip_end=4.0,
        width=1920,
        height=1080,
        destination=clean_path,
    )
    clean_document = clean_path.read_text(encoding="utf-8")
    assert "Style: ClipzeClean,Plus Jakarta Sans,56," in clean_document
    assert f"\\1c{HIGHLIGHT_COLOR}&" not in clean_document
    assert "Halo dunia kita" in clean_document
    assert "\\pos(960,983)" in clean_document
    # Clean has no per-word highlight events.
    assert len(dialogue_lines(clean_document)) == 1

    classic_path = tmp_path / "classic.ass"
    write_clip_subtitles(
        transcript,
        preset="classic",
        clip_start=0.0,
        clip_end=4.0,
        width=1080,
        height=1080,
        destination=classic_path,
    )
    classic_document = classic_path.read_text(encoding="utf-8")
    assert "Style: ClipzeClassic,Plus Jakarta Sans,49," in classic_document
    assert "&H66000000" in classic_document
    assert ",3," in classic_document.splitlines()[11]
    assert len(dialogue_lines(classic_document)) == 1
    assert "\\pos(540,961)" in classic_document


def test_write_clip_subtitles_ignores_words_during_poster_window(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "poster.ass"
    transcript = make_transcript(
        [
            (0.2, 0.6, "awal"),
            (0.6, 1.0, "klip"),
            (1.6, 2.0, "batas"),
            (2.4, 2.8, "poster"),
            (4.2, 4.6, "akhir"),
        ]
    )

    write_clip_subtitles(
        transcript,
        preset="bold",
        clip_start=0.0,
        clip_end=6.0,
        width=1080,
        height=1920,
        destination=destination,
        caption_end=2.0,
    )

    events = dialogue_lines(destination.read_text(encoding="utf-8"))
    assert events
    assert all(start < end <= 2.0 + 1e-9 for start, end, _ in events)
    assert all("POSTER" not in text and "AKHIR" not in text for _, _, text in events)
    assert any("BATAS" in text for _, _, text in events)


def test_write_clip_subtitles_shifts_full_cta_above_content_top(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "cta-full.ass"
    transcript = make_transcript([(0.2, 0.6, "halo"), (0.6, 1.0, "semua")])

    write_clip_subtitles(
        transcript,
        preset="bold",
        clip_start=0.0,
        clip_end=4.0,
        width=1080,
        height=1920,
        destination=destination,
        cta_active=True,
        cta_timing="full",
        cta_content_top=1400,
    )

    events = dialogue_lines(destination.read_text(encoding="utf-8"))
    assert events
    expected_y = 1400 - round(1080 * 0.02)
    assert {position_y(text) for _, _, text in events} == {expected_y}
    assert expected_y < 1400

    fallback = estimate_cta_top(1080, 1920)
    assert fallback == 1404


def test_write_clip_subtitles_shifts_end_cta_only_from_last_four_seconds(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "cta-end.ass"
    transcript = make_transcript(
        [
            (2.5, 2.9, "awal"),
            (7.2, 7.6, "akhir"),
        ]
    )

    write_clip_subtitles(
        transcript,
        preset="bold",
        clip_start=0.0,
        clip_end=10.0,
        width=1080,
        height=1920,
        destination=destination,
        cta_active=True,
        cta_timing="end",
        cta_content_top=1400,
    )

    events = dialogue_lines(destination.read_text(encoding="utf-8"))
    awal = [event for event in events if "AWAL" in event[2]]
    akhir = [event for event in events if "AKHIR" in event[2]]
    assert awal and akhir
    assert {position_y(text) for _, _, text in awal} == {1478}
    assert {position_y(text) for _, _, text in akhir} == {1378}


def test_write_clip_subtitles_splits_event_at_cta_start(tmp_path: Path) -> None:
    destination = tmp_path / "cta-split.ass"
    transcript = make_transcript([(5.8, 6.6, "sebelum")])

    write_clip_subtitles(
        transcript,
        preset="clean",
        clip_start=0.0,
        clip_end=10.0,
        width=1080,
        height=1920,
        destination=destination,
        cta_active=True,
        cta_timing="end",
        cta_content_top=1400,
    )

    events = dialogue_lines(destination.read_text(encoding="utf-8"))
    assert len(events) == 2
    assert events[0][0] == pytest.approx(5.8, abs=0.011)
    assert events[0][1] == pytest.approx(6.0, abs=0.011)
    assert events[1][0] == pytest.approx(6.0, abs=0.011)
    assert events[1][1] == pytest.approx(6.72, abs=0.011)
    assert position_y(events[0][2]) == 1478
    assert position_y(events[1][2]) == 1378
    assert events[0][2].split("}")[-1] == events[1][2].split("}")[-1]


def test_write_clip_subtitles_short_clip_with_end_cta_is_shifted_throughout(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "short.ass"
    transcript = make_transcript([(0.2, 0.6, "halo")])

    write_clip_subtitles(
        transcript,
        preset="bold",
        clip_start=0.0,
        clip_end=3.0,
        width=1080,
        height=1920,
        destination=destination,
        cta_active=True,
        cta_timing="end",
        cta_content_top=1400,
    )

    events = dialogue_lines(destination.read_text(encoding="utf-8"))
    assert events
    assert {position_y(text) for _, _, text in events} == {1378}


def test_format_ass_timestamp_rounds_to_centiseconds() -> None:
    assert format_ass_timestamp(0.0) == "0:00:00.00"
    assert format_ass_timestamp(1.236) == "0:00:01.24"
    assert format_ass_timestamp(61.999) == "0:01:02.00"
    assert format_ass_timestamp(3661.05) == "1:01:01.05"


def test_group_subtitle_pages_rejects_unknown_preset() -> None:
    words = [SubtitleWord(text="halo", start=0.0, end=1.0)]
    with pytest.raises(SubtitleError):
        group_subtitle_pages(words, preset="neon", width=1080, height=1920)
