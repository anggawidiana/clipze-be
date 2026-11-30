from __future__ import annotations

import threading

import pytest

from clipze_worker.errors import (
    Cancelled,
    LlmInvalidResponseError,
    NoClipAboveThresholdError,
)
from clipze_worker.pipeline.analyze import (
    analyze_transcript,
    build_transcript_chunks,
    duration_range,
)
from clipze_worker.pipeline.types import (
    Transcript,
    TranscriptSegment,
    TranscriptWord,
)
from clipze_worker.progress import ProgressReporter

JOB_ID = "abcdef123456"


class FakeLlm:
    def __init__(self, responses: list[object]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        cancel: threading.Event,
    ) -> dict[str, object]:
        self.calls.append((system_prompt, user_prompt))

        if not self.responses:
            raise AssertionError("FakeLlm tidak memiliki respons tersisa.")

        response = self.responses.pop(0)

        if isinstance(response, Exception):
            raise response

        return response  # type: ignore[return-value]


def make_transcript(
    segment_count: int = 6,
    segment_duration: float = 10.0,
    words_per_segment: int = 5,
) -> Transcript:
    segments: list[TranscriptSegment] = []
    words: list[TranscriptWord] = []

    for index in range(segment_count):
        start = index * segment_duration
        end = start + segment_duration
        segments.append(
            TranscriptSegment(
                id=index,
                start=start,
                end=end,
                text=f"segmen {index}",
            )
        )

        step = segment_duration / words_per_segment

        for word_index in range(words_per_segment):
            word_start = start + word_index * step
            words.append(
                TranscriptWord(
                    start=word_start,
                    end=word_start + step,
                    word=f"kata{index}{word_index}",
                )
            )

    return Transcript(
        language="id",
        duration=segment_count * segment_duration,
        segments=tuple(segments),
        words=tuple(words),
    )


def progress_for(fake_callbacks, cancel_event) -> ProgressReporter:
    return ProgressReporter(fake_callbacks, JOB_ID, cancel_event)


def test_duration_presets_match_the_prd() -> None:
    assert duration_range(15) == (15.0, 30.0)
    assert duration_range(30) == (30.0, 60.0)
    assert duration_range(60) == (60.0, 90.0)
    assert duration_range(None) == (30.0, 60.0)


def test_chunks_keep_segment_boundaries_and_overlap(settings) -> None:
    transcript = make_transcript(segment_count=10, segment_duration=10.0)

    chunks = build_transcript_chunks(transcript.segments, max_chars=120, overlap=1)

    assert len(chunks) >= 3

    for previous, current in zip(chunks, chunks[1:], strict=False):
        assert previous[-1].id == current[0].id


def test_valid_response_is_snapped_and_normalized(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm(
        [
            {
                "clips": [
                    {
                        "start_id": 0,
                        "end_id": 3,
                        "title": "  Momen   hebat ",
                        "reason": "  Alasan   kuat ",
                        "score": 9,
                    }
                ]
            }
        ]
    )

    result = analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
    )

    assert len(result) == 1
    assert result[0].start == pytest.approx(0.0)
    assert result[0].end == pytest.approx(40.0)
    assert result[0].title == "Momen hebat"
    assert result[0].reason == "Alasan kuat"
    assert result[0].score == 9


def test_word_boundaries_are_used(settings, fake_callbacks, cancel_event) -> None:
    transcript = Transcript(
        language="id",
        duration=40.0,
        segments=(
            TranscriptSegment(
                id=0,
                start=0.0,
                end=40.0,
                text="satu kalimat panjang",
            ),
        ),
        words=(
            TranscriptWord(start=0.2, end=2.2, word="satu"),
            TranscriptWord(start=38.0, end=39.8, word="akhir"),
        ),
    )
    llm = FakeLlm(
        [
            {
                "clips": [
                    {
                        "start_id": 0,
                        "end_id": 0,
                        "title": "Momen",
                        "reason": "Alasan",
                        "score": 8,
                    }
                ]
            }
        ]
    )

    result = analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
    )

    assert result[0].start == pytest.approx(0.2)
    assert result[0].end == pytest.approx(39.8)


def test_short_candidate_is_extended(settings, fake_callbacks, cancel_event) -> None:
    transcript = make_transcript(segment_count=8, segment_duration=5.0)
    llm = FakeLlm(
        [
            {
                "clips": [
                    {
                        "start_id": 0,
                        "end_id": 0,
                        "title": "Momen",
                        "reason": "Alasan",
                        "score": 8,
                    }
                ]
            }
        ]
    )

    result = analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
    )

    assert result[0].end == pytest.approx(30.0)


def test_long_candidate_is_shrunk(settings, fake_callbacks, cancel_event) -> None:
    transcript = make_transcript(segment_count=12, segment_duration=10.0)
    llm = FakeLlm(
        [
            {
                "clips": [
                    {
                        "start_id": 0,
                        "end_id": 9,
                        "title": "Momen",
                        "reason": "Alasan",
                        "score": 8,
                    }
                ]
            }
        ]
    )

    result = analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
    )

    assert result[0].end == pytest.approx(60.0)


def test_overlapping_candidates_keep_the_highest_score(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm(
        [
            {
                "clips": [
                    {
                        "start_id": 0,
                        "end_id": 3,
                        "title": "Pertama",
                        "reason": "Alasan",
                        "score": 9,
                    },
                    {
                        "start_id": 2,
                        "end_id": 5,
                        "title": "Kedua",
                        "reason": "Alasan",
                        "score": 8,
                    },
                ]
            }
        ]
    )

    result = analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
    )

    assert len(result) == 1
    assert result[0].title == "Pertama"
    assert result[0].score == 9


def test_clip_below_threshold_fails(settings, fake_callbacks, cancel_event) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm(
        [
            {
                "clips": [
                    {
                        "start_id": 0,
                        "end_id": 3,
                        "title": "Momen",
                        "reason": "Alasan",
                        "score": 6,
                    }
                ]
            }
        ]
    )

    with pytest.raises(NoClipAboveThresholdError):
        analyze_transcript(
            settings,
            transcript,
            30,
            llm,
            cancel_event,
            progress_for(fake_callbacks, cancel_event),
        )


def test_invalid_segment_ids_fail(settings, fake_callbacks, cancel_event) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm(
        [
            {
                "clips": [
                    {
                        "start_id": 99,
                        "end_id": 99,
                        "title": "Momen",
                        "reason": "Alasan",
                        "score": 8,
                    }
                ]
            }
        ]
    )

    with pytest.raises(LlmInvalidResponseError):
        analyze_transcript(
            settings,
            transcript,
            30,
            llm,
            cancel_event,
            progress_for(fake_callbacks, cancel_event),
        )


def test_empty_clip_list_means_no_moment_passed(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm([{"clips": []}])

    with pytest.raises(NoClipAboveThresholdError):
        analyze_transcript(
            settings,
            transcript,
            30,
            llm,
            cancel_event,
            progress_for(fake_callbacks, cancel_event),
        )


def test_all_invalid_responses_fail(settings, fake_callbacks, cancel_event) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm([LlmInvalidResponseError()])

    with pytest.raises(LlmInvalidResponseError):
        analyze_transcript(
            settings,
            transcript,
            30,
            llm,
            cancel_event,
            progress_for(fake_callbacks, cancel_event),
        )


def test_missing_clips_key_is_invalid(settings, fake_callbacks, cancel_event) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm([{"foo": []}])

    with pytest.raises(LlmInvalidResponseError):
        analyze_transcript(
            settings,
            transcript,
            30,
            llm,
            cancel_event,
            progress_for(fake_callbacks, cancel_event),
        )


def test_score_out_of_range_is_invalid(settings, fake_callbacks, cancel_event) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm(
        [
            {
                "clips": [
                    {
                        "start_id": 0,
                        "end_id": 3,
                        "title": "Momen",
                        "reason": "Alasan",
                        "score": 11,
                    }
                ]
            }
        ]
    )

    with pytest.raises(LlmInvalidResponseError):
        analyze_transcript(
            settings,
            transcript,
            30,
            llm,
            cancel_event,
            progress_for(fake_callbacks, cancel_event),
        )


def test_string_ids_and_integral_float_scores_are_accepted(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm(
        [
            {
                "clips": [
                    {
                        "start_id": "0",
                        "end_id": "3",
                        "title": "Momen",
                        "reason": "Alasan",
                        "score": 8.0,
                    }
                ]
            }
        ]
    )

    result = analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
    )

    assert result[0].score == 8


def test_cancelled_analysis_stops(settings, fake_callbacks, cancel_event) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm([])
    cancel_event.set()

    with pytest.raises(Cancelled):
        analyze_transcript(
            settings,
            transcript,
            30,
            llm,
            cancel_event,
            progress_for(fake_callbacks, cancel_event),
        )
