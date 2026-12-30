from __future__ import annotations

from clipze_worker.pipeline.types import (
    Transcript,
    TranscriptSegment,
    TranscriptWord,
)
from clipze_worker.pipeline.units import (
    TranscriptUnit,
    build_transcript_units,
    build_unit_chunks,
    format_unit,
)


def make_word_transcript(words: list[tuple[float, float, str]]) -> Transcript:
    start = words[0][0]
    end = words[-1][1]

    return Transcript(
        language="id",
        duration=end,
        segments=(
            TranscriptSegment(
                id=0,
                start=start,
                end=end,
                text=" ".join(word for _, _, word in words),
            ),
        ),
        words=tuple(
            TranscriptWord(start=word_start, end=word_end, word=word)
            for word_start, word_end, word in words
        ),
    )


def make_units(
    count: int,
    *,
    duration: float = 10.0,
    ends_sentence: bool = True,
    starts_sentence: bool = True,
) -> tuple[TranscriptUnit, ...]:
    return tuple(
        TranscriptUnit(
            id=index,
            start=index * duration,
            end=(index + 1) * duration,
            text=f"unit {index}",
            starts_sentence=starts_sentence,
            ends_sentence=ends_sentence,
        )
        for index in range(count)
    )


def test_terminal_punctuation_splits_units_and_marks_boundaries() -> None:
    transcript = make_word_transcript(
        [
            (0.0, 1.0, "Halo."),
            (1.0, 2.0, "Apa"),
            (2.0, 3.0, "kabar?"),
            (3.0, 4.0, "Baik."),
        ]
    )

    units = build_transcript_units(transcript)

    assert [unit.text for unit in units] == ["Halo.", "Apa kabar?", "Baik."]
    assert [unit.id for unit in units] == [0, 1, 2]
    assert all(unit.starts_sentence and unit.ends_sentence for unit in units)
    assert units[0].start == 0.0
    assert units[2].end == 4.0


def test_pause_splits_units_and_continuation_starter_marks_incomplete_start() -> None:
    transcript = make_word_transcript(
        [
            (0.0, 2.0, "saya"),
            (2.0, 4.0, "setuju"),
            (5.0, 6.0, "dan"),
            (6.0, 7.0, "kita"),
        ]
    )

    units = build_transcript_units(transcript)

    assert [unit.text for unit in units] == ["saya setuju", "dan kita"]
    assert units[0].starts_sentence is True
    assert units[0].ends_sentence is True
    assert units[1].starts_sentence is False
    assert units[1].ends_sentence is True


def test_pause_ending_on_dangling_word_or_comma_is_not_sentence_end() -> None:
    transcript = make_word_transcript(
        [(0.0, 1.0, "ini"), (1.0, 2.0, "yang"), (3.0, 4.0, "penting.")]
    )

    units = build_transcript_units(transcript)

    assert units[0].text == "ini yang"
    assert units[0].ends_sentence is False
    assert units[1].starts_sentence is True
    assert units[1].ends_sentence is True

    comma_transcript = make_word_transcript(
        [(0.0, 1.0, "pertama,"), (2.0, 3.0, "kedua.")]
    )
    comma_units = build_transcript_units(comma_transcript)

    assert comma_units[0].ends_sentence is False


def test_long_continuous_speech_is_split_by_max_length() -> None:
    transcript = make_word_transcript(
        [
            (0.0, 4.0, "a"),
            (4.0, 8.0, "b"),
            (8.0, 12.0, "c"),
            (12.0, 16.0, "d"),
            (16.0, 20.0, "e"),
        ]
    )

    units = build_transcript_units(transcript)

    assert [unit.text for unit in units] == ["a b c", "d e"]
    assert units[0].starts_sentence is True
    assert units[0].ends_sentence is False
    assert units[1].starts_sentence is False
    assert units[1].ends_sentence is True


def test_punctuation_tokens_attach_to_the_previous_word() -> None:
    transcript = make_word_transcript(
        [
            (0.0, 1.0, "Buat"),
            (1.0, 2.0, "orang"),
            (2.0, 3.0, "-orang"),
            (3.0, 4.0, "masih"),
            (4.0, 5.0, "kelim,"),
            (5.0, 6.0, "mereka"),
            (6.0, 7.0, "gitu"),
            (7.0, 8.0, ","),
            (8.0, 9.0, "kata"),
        ]
    )

    units = build_transcript_units(transcript)

    assert len(units) == 1
    assert units[0].text == "Buat orang-orang masih kelim, mereka gitu, kata"


def test_segments_fallback_when_words_are_empty() -> None:
    transcript = Transcript(
        language="id",
        duration=30.0,
        segments=(
            TranscriptSegment(id=0, start=0.0, end=5.0, text="Halo"),
            TranscriptSegment(id=1, start=5.0, end=10.0, text="dunia."),
            TranscriptSegment(id=2, start=10.0, end=20.0, text="Lanjut"),
            TranscriptSegment(id=3, start=25.0, end=30.0, text="selesai"),
        ),
        words=(),
    )

    units = build_transcript_units(transcript)

    assert [unit.text for unit in units] == ["Halo", "dunia.", "Lanjut", "selesai"]
    assert [unit.starts_sentence for unit in units] == [True, False, True, True]
    assert [unit.ends_sentence for unit in units] == [False, True, True, True]


def test_format_unit_uses_id_and_timestamps() -> None:
    unit = TranscriptUnit(
        id=3,
        start=12.5,
        end=20.0,
        text="Halo dunia.",
        starts_sentence=True,
        ends_sentence=True,
    )

    assert format_unit(unit) == "[3] (12.50-20.00) Halo dunia."


def test_chunk_breaks_at_the_last_sentence_boundary() -> None:
    units = tuple(
        TranscriptUnit(
            id=index,
            start=10.0 + index * 10.0,
            end=20.0 + index * 10.0,
            text=f"unit {index}",
            starts_sentence=True,
            ends_sentence=index not in {1, 2},
        )
        for index in range(5)
    )
    limit = sum(len(format_unit(unit)) + 1 for unit in units[:3])

    chunks = build_unit_chunks(units, limit, overlap_seconds=60.0)

    assert [unit.id for unit in chunks[0]] == [0]
    assert all(chunk[-1].ends_sentence for chunk in chunks)
    assert chunks[1][0].id == 1
    assert len(chunks) >= 2


def test_chunk_overlap_covers_requested_seconds_and_advances() -> None:
    units = make_units(30)
    limit = sum(len(format_unit(unit)) + 1 for unit in units[:10])

    chunks = build_unit_chunks(units, limit, overlap_seconds=60.0)

    assert [unit.id for unit in chunks[0]] == list(range(10))
    assert chunks[1][0].id == 4
    assert all(
        current[0].id > previous[0].id
        for previous, current in zip(chunks, chunks[1:], strict=False)
    )


def test_chunk_overlap_is_capped_at_max_units() -> None:
    units = make_units(10)
    limit = sum(len(format_unit(unit)) + 1 for unit in units[:5])

    chunks = build_unit_chunks(
        units,
        limit,
        overlap_seconds=10_000.0,
        max_overlap_units=3,
    )

    assert [unit.id for unit in chunks[0]] == [0, 1, 2, 3, 4]
    assert chunks[1][0].id == 2


def test_chunk_always_makes_progress_with_tiny_budget() -> None:
    units = make_units(3)

    chunks = build_unit_chunks(units, 1, overlap_seconds=60.0)

    assert [[unit.id for unit in chunk] for chunk in chunks] == [[0], [1], [2]]
    assert build_unit_chunks((), 100) == []
