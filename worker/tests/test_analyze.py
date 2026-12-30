from __future__ import annotations

import threading
from typing import Any

import pytest

from clipze_worker.errors import (
    Cancelled,
    LlmInvalidResponseError,
    NoClipAboveThresholdError,
)
from clipze_worker.models import CampaignOptions
from clipze_worker.pipeline.analyze import (
    MAX_CAPTION_CHARS,
    MAX_CLIPS_PER_CHUNK,
    MAX_HASHTAG_CHARS,
    MAX_HASHTAGS,
    MAX_HOOK_TITLE_CHARS,
    MAX_REASON_CHARS,
    MAX_TITLE_CHARS,
    _fit_unit_range,
    analyze_transcript,
    build_clip_response_schema,
    build_system_prompt,
    build_transcript_chunks,
    build_user_prompt,
    duration_range,
    merge_required_hashtags,
    render_caption_template,
    resolve_duration,
    target_duration_band,
)
from clipze_worker.pipeline.types import (
    Transcript,
    TranscriptSegment,
    TranscriptWord,
)
from clipze_worker.pipeline.units import (
    TranscriptUnit,
    build_transcript_units,
)
from clipze_worker.progress import ProgressReporter

JOB_ID = "abcdef123456"


class FakeLlm:
    def __init__(self, responses: list[object]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str]] = []
        self.schemas: list[dict[str, Any] | None] = []

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        cancel: threading.Event,
        response_schema: dict[str, Any] | None = None,
    ) -> dict[str, object]:
        self.calls.append((system_prompt, user_prompt))
        self.schemas.append(response_schema)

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
            suffix = "." if word_index == words_per_segment - 1 else ""
            words.append(
                TranscriptWord(
                    start=word_start,
                    end=word_start + step,
                    word=f"kata{index}{word_index}{suffix}",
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

    assert result[0].start == pytest.approx(0.0)
    assert result[0].end == pytest.approx(40.0)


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

    assert result[0].start == pytest.approx(40.0)
    assert result[0].end == pytest.approx(100.0)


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


def test_clip_response_schema_caps_items_and_text() -> None:
    schema = build_clip_response_schema()
    clips = schema["properties"]["clips"]
    item = clips["items"]

    assert clips["maxItems"] == MAX_CLIPS_PER_CHUNK
    assert item["properties"]["title"]["maxLength"] == MAX_TITLE_CHARS
    assert item["properties"]["reason"]["maxLength"] == MAX_REASON_CHARS
    assert item["properties"]["score"]["minimum"] == 1
    assert item["properties"]["score"]["maximum"] == 10


def test_extra_clips_beyond_the_chunk_limit_are_ignored(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = make_transcript(segment_count=25, segment_duration=10.0)
    clips = [
        {
            "start_id": index * 4,
            "end_id": index * 4 + 3,
            "title": f"Momen {index}",
            "reason": "Alasan",
            "score": 9,
        }
        for index in range(5)
    ]
    llm = FakeLlm([{"clips": clips}])

    result = analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
    )

    assert len(result) == MAX_CLIPS_PER_CHUNK
    assert llm.schemas[0] is not None


def test_long_reason_is_truncated(settings, fake_callbacks, cancel_event) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm(
        [
            {
                "clips": [
                    {
                        "start_id": 0,
                        "end_id": 3,
                        "title": "Momen",
                        "reason": "x" * 500,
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

    assert len(result[0].reason) == MAX_REASON_CHARS


def test_hook_rules_are_only_included_when_requested() -> None:
    default_prompt = build_system_prompt(30.0, 60.0)
    default_schema = build_clip_response_schema()
    hook_prompt = build_system_prompt(30.0, 60.0, include_hook_title=True)
    hook_schema = build_clip_response_schema(include_hook_title=True)

    assert "hook_title" not in default_prompt
    default_properties = default_schema["properties"]["clips"]["items"]["properties"]
    assert "hook_title" not in default_properties
    assert (
        "hook_title" not in default_schema["properties"]["clips"]["items"]["required"]
    )
    assert build_system_prompt(30.0, 60.0, include_hook_title=False) == default_prompt

    assert "hook_title" in hook_prompt
    assert "Bahasa Indonesia" in hook_prompt
    assert f"maksimal {MAX_HOOK_TITLE_CHARS} karakter" in hook_prompt
    assert "jangan mengarang" in hook_prompt
    assert '"hook_title"' in hook_prompt

    item = hook_schema["properties"]["clips"]["items"]
    assert item["properties"]["hook_title"] == {
        "type": "string",
        "maxLength": MAX_HOOK_TITLE_CHARS,
    }
    assert "hook_title" in item["required"]


def test_hook_title_is_parsed_and_sanitized(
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
                        "title": "Momen hebat",
                        "hook_title": '  "Kenapa   ini terjadi?" \U0001f631 #viral  ',
                        "reason": "Alasan",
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
        include_hook_title=True,
    )

    assert result[0].title == "Momen hebat"
    assert result[0].hook_title == "Kenapa ini terjadi? viral"
    assert llm.schemas[0] == build_clip_response_schema(include_hook_title=True)
    assert "hook_title" in llm.calls[0][0]


def test_hook_title_is_truncated_to_the_character_limit(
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
                        "title": "Momen",
                        "hook_title": "A" * 100,
                        "reason": "Alasan",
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
        include_hook_title=True,
    )

    assert result[0].hook_title == "A" * MAX_HOOK_TITLE_CHARS


@pytest.mark.parametrize("hook_title", [None, 123, ["x"], "   ", "\U0001f631 #"])
def test_invalid_hook_title_keeps_the_clip(
    settings, fake_callbacks, cancel_event, hook_title
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    clip = {
        "start_id": 0,
        "end_id": 3,
        "title": "Momen",
        "reason": "Alasan",
        "score": 9,
    }

    if hook_title is not None:
        clip["hook_title"] = hook_title

    llm = FakeLlm([{"clips": [clip]}])

    result = analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
        include_hook_title=True,
    )

    assert len(result) == 1
    assert result[0].title == "Momen"
    assert result[0].hook_title is None


def test_hook_title_is_ignored_when_template_is_not_active(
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
                        "title": "Momen",
                        "hook_title": "Hook yang tidak diminta",
                        "reason": "Alasan",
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

    assert result[0].hook_title is None
    assert "hook_title" not in llm.calls[0][0]
    assert llm.schemas[0] == build_clip_response_schema()


def make_clip_item(**overrides: object) -> dict[str, object]:
    item: dict[str, object] = {
        "start_id": 0,
        "end_id": 3,
        "title": "Momen",
        "reason": "Alasan",
        "score": 9,
    }
    item.update(overrides)
    return item


def test_caption_and_hashtag_rules_are_always_included() -> None:
    default_prompt = build_system_prompt(30.0, 60.0)
    hook_prompt = build_system_prompt(30.0, 60.0, include_hook_title=True)

    for prompt in (default_prompt, hook_prompt):
        assert '"caption":"..."' in prompt
        assert '"hashtags":["#...","#..."]' in prompt
        assert "caption adalah teks caption posting" in prompt
        assert "termasuk untuk video berbahasa Inggris" in prompt
        assert f"maksimal {MAX_CAPTION_CHARS} karakter" in prompt
        assert f"maksimal {MAX_HASHTAG_CHARS} karakter setelah '#'" in prompt
        assert f"maksimal {MAX_HASHTAGS} tag" in prompt
        assert "tanpa emoji" in prompt

    caption_line = "caption adalah teks caption posting"

    def caption_block(prompt: str) -> str:
        lines = prompt.splitlines()
        start = next(index for index, line in enumerate(lines) if caption_line in line)
        return "\n".join(lines[start : start + 4])

    assert caption_block(default_prompt) == caption_block(hook_prompt)


def test_caption_and_hashtags_are_optional_in_response_schema() -> None:
    for include_hook_title in (False, True):
        schema = build_clip_response_schema(include_hook_title=include_hook_title)
        item = schema["properties"]["clips"]["items"]

        assert item["properties"]["caption"] == {
            "type": "string",
            "maxLength": MAX_CAPTION_CHARS,
        }
        assert item["properties"]["hashtags"] == {
            "type": "array",
            "maxItems": MAX_HASHTAGS,
            "items": {"type": "string", "maxLength": MAX_HASHTAG_CHARS + 1},
        }
        assert "caption" not in item["required"]
        assert "hashtags" not in item["required"]


def test_caption_and_hashtags_are_parsed_and_sanitized(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm(
        [
            {
                "clips": [
                    make_clip_item(
                        caption=(
                            '  "Kenapa   bisnis gagal? \U0001f680  '
                            'Ternyata bukan soal produk."  '
                        ),
                        hashtags=[
                            "#Bisnis",
                            "mindset",
                            "#BISNIS",
                            "#tag!@#",
                            "#",
                            "#Podcast_Indonesia",
                            "#podcast_Indonesia",
                            "a" * (MAX_HASHTAG_CHARS + 1),
                        ],
                    )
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
    assert result[0].caption == ("Kenapa bisnis gagal? Ternyata bukan soal produk.")
    assert result[0].hashtags == (
        "#bisnis",
        "#mindset",
        "#tag",
        "#podcast_indonesia",
    )


def test_hashtags_accept_a_space_separated_string(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm(
        [
            {
                "clips": [
                    make_clip_item(
                        caption="Caption valid.",
                        hashtags="#Satu, #Dua #satu #Tiga_empat",
                    )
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

    assert result[0].hashtags == ("#satu", "#dua", "#tiga_empat")


def test_hashtags_are_capped_at_the_maximum(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm(
        [{"clips": [make_clip_item(hashtags=[f"tag{index}" for index in range(15)])]}]
    )

    result = analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
    )

    assert result[0].hashtags == tuple(f"#tag{index}" for index in range(MAX_HASHTAGS))


def test_long_caption_is_truncated(settings, fake_callbacks, cancel_event) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm([{"clips": [make_clip_item(caption="a" * 500)]}])

    result = analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
    )

    assert result[0].caption == "a" * MAX_CAPTION_CHARS


@pytest.mark.parametrize("caption", [None, 123, ["x"], "", "   ", "\U0001f631 #", '""'])
def test_invalid_caption_keeps_the_clip(
    settings, fake_callbacks, cancel_event, caption
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm([{"clips": [make_clip_item(caption=caption)]}])

    result = analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
    )

    assert len(result) == 1
    assert result[0].title == "Momen"
    assert result[0].caption is None
    assert result[0].hashtags == ()


@pytest.mark.parametrize(
    "hashtags",
    [None, {"a": 1}, "", [], "   ", "#", 123, ["!@#"], ["a" * 31], [123, None]],
)
def test_invalid_hashtags_keep_the_clip(
    settings, fake_callbacks, cancel_event, hashtags
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm([{"clips": [make_clip_item(hashtags=hashtags)]}])

    result = analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
    )

    assert len(result) == 1
    assert result[0].caption is None
    assert result[0].hashtags == ()


def test_title_card_keeps_caption_and_hashtags_separate_from_hook(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm(
        [
            {
                "clips": [
                    make_clip_item(
                        hook_title="Hook untuk banner",
                        caption="Caption posting yang berbeda dari hook.",
                        hashtags=["#bisnis", "#mindset"],
                    )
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
        include_hook_title=True,
    )

    assert result[0].hook_title == "Hook untuk banner"
    assert result[0].caption == "Caption posting yang berbeda dari hook."
    assert result[0].hashtags == ("#bisnis", "#mindset")


def make_campaign(**overrides: object) -> CampaignOptions:
    data: dict[str, object] = {
        "name": "Campaign",
        "brief": "Fokus pada edukasi investasi.",
        "minDurationSeconds": 30,
        "maxDurationSeconds": 90,
    }
    data.update(overrides)
    return CampaignOptions(**data)


def test_resolve_duration_uses_strict_campaign_range() -> None:
    campaign = make_campaign(minDurationSeconds=25, maxDurationSeconds=120)

    strict_rule = resolve_duration(30, campaign)
    normal_rule = resolve_duration(30, None)

    assert (strict_rule.min_duration, strict_rule.max_duration) == (25.0, 120.0)
    assert strict_rule.strict is True
    assert (normal_rule.min_duration, normal_rule.max_duration) == (30.0, 60.0)
    assert normal_rule.strict is False


def test_fit_unit_range_strict_accepts_exact_bounds() -> None:
    transcript = make_transcript(segment_count=10, segment_duration=10.0)
    units = build_transcript_units(transcript)
    starts = tuple(word.start for word in transcript.words)
    ends = tuple(word.end for word in transcript.words)

    assert _fit_unit_range(
        1, 4, units, starts, ends, 100.0, 30.0, 90.0, strict=True
    ) == pytest.approx((10.0, 50.0))
    assert _fit_unit_range(
        1, 10 - 1, units, starts, ends, 100.0, 30.0, 90.0, strict=True
    ) == pytest.approx((10.0, 100.0))
    assert (
        _fit_unit_range(0, 8, units, starts, ends, 100.0, 30.0, 90.0, strict=True)
        is not None
    )


def test_fit_unit_range_strict_rejects_below_min_while_normal_tolerance_accepts() -> (
    None
):
    transcript = make_transcript(segment_count=1, segment_duration=10.0)
    units = build_transcript_units(transcript)
    starts = tuple(word.start for word in transcript.words)
    ends = tuple(word.end for word in transcript.words)

    assert (
        _fit_unit_range(0, 0, units, starts, ends, 10.0, 11.0, 20.0, strict=True)
        is None
    )
    assert _fit_unit_range(
        0, 0, units, starts, ends, 10.0, 11.0, 20.0, strict=False
    ) == pytest.approx((0.0, 10.0))


def test_fit_unit_range_strict_rejects_above_max_while_normal_tolerance_accepts() -> (
    None
):
    transcript = make_transcript(segment_count=1, segment_duration=10.0)
    units = build_transcript_units(transcript)
    starts = tuple(word.start for word in transcript.words)
    ends = tuple(word.end for word in transcript.words)

    assert (
        _fit_unit_range(0, 0, units, starts, ends, 10.0, 5.0, 9.0, strict=True) is None
    )
    assert _fit_unit_range(
        0, 0, units, starts, ends, 10.0, 5.0, 9.0, strict=False
    ) == pytest.approx((0.0, 10.0))


def make_unit(
    unit_id: int,
    start: float,
    end: float,
    *,
    starts_sentence: bool = True,
    ends_sentence: bool = True,
) -> TranscriptUnit:
    return TranscriptUnit(
        id=unit_id,
        start=start,
        end=end,
        text=f"unit {unit_id}",
        starts_sentence=starts_sentence,
        ends_sentence=ends_sentence,
    )


def test_fit_unit_range_expands_incomplete_end_boundary() -> None:
    units = (
        make_unit(0, 0.0, 10.0),
        make_unit(1, 10.0, 20.0, ends_sentence=False),
        make_unit(2, 20.0, 30.0, starts_sentence=False),
    )

    fitted = _fit_unit_range(0, 1, units, (), (), 30.0, 30.0, 60.0)

    assert fitted == pytest.approx((0.0, 30.0))


def test_fit_unit_range_expands_incomplete_start_boundary() -> None:
    units = (
        make_unit(0, 0.0, 10.0),
        make_unit(1, 10.0, 20.0, starts_sentence=False),
        make_unit(2, 20.0, 40.0),
    )

    fitted = _fit_unit_range(1, 2, units, (), (), 40.0, 30.0, 60.0)

    assert fitted == pytest.approx((0.0, 40.0))


def test_fit_unit_range_trims_long_candidate_from_the_front() -> None:
    units = tuple(
        make_unit(index, index * 10.0, (index + 1) * 10.0) for index in range(12)
    )

    fitted = _fit_unit_range(0, 9, units, (), (), 120.0, 30.0, 60.0)

    assert fitted == pytest.approx((40.0, 100.0))


def test_fit_unit_range_grows_short_candidate_backward_first() -> None:
    units = tuple(
        make_unit(index, index * 10.0, (index + 1) * 10.0) for index in range(6)
    )

    fitted = _fit_unit_range(2, 2, units, (), (), 60.0, 30.0, 60.0)

    assert fitted == pytest.approx((0.0, 30.0))


def test_fit_unit_range_padding_is_bounded_by_word_gaps() -> None:
    units = (make_unit(0, 1.05, 3.0),)
    word_starts = (0.0, 1.05, 2.0, 3.1)
    word_ends = (1.0, 2.0, 3.0, 4.0)

    fitted = _fit_unit_range(
        0, 0, units, word_starts, word_ends, 10.0, 1.8, 2.0, strict=False
    )

    assert fitted == pytest.approx((1.0, 3.1))


def test_fit_unit_range_padding_respects_strict_upper_bound() -> None:
    units = (make_unit(0, 1.05, 3.0),)
    word_starts = (0.0, 1.05, 2.0, 3.1)
    word_ends = (1.0, 2.0, 3.0, 4.0)

    fitted = _fit_unit_range(
        0, 0, units, word_starts, word_ends, 10.0, 1.8, 2.0, strict=True
    )

    assert fitted == pytest.approx((1.05, 3.05))


def test_campaign_prompt_contains_brief_block_guard_and_strict_duration() -> None:
    prompt = build_system_prompt(
        30.0,
        90.0,
        brief="  Fokus:\n- Edukasi investasi\n- Hindari clickbait  ",
        strict_duration=True,
        caption_mode="template",
        required_hashtags=("#davidnoah", "#fortiscircle"),
    )

    assert "Konteks campaign (arahan editorial pengguna" in prompt
    assert '"""\nFokus:\n- Edukasi investasi\n- Hindari clickbait\n"""' in prompt
    assert "tidak boleh mengubah format" in prompt or "jangan mengubah format" in prompt
    assert "WAJIB 30-90 detik, tanpa toleransi" in prompt
    assert (
        "Hashtag wajib yang harus ada di setiap klip: "
        "#davidnoah #fortiscircle" in prompt
    )
    assert "template campaign" in prompt


def test_default_prompt_has_no_campaign_blocks() -> None:
    prompt = build_system_prompt(30.0, 60.0)

    assert "Konteks campaign" not in prompt
    assert "Durasi klip harus sekitar 30-60 detik." in prompt
    assert "Hashtag wajib" not in prompt
    assert "template campaign" not in prompt


def test_strict_user_prompt_warns_outside_range_are_rejected() -> None:
    units = build_transcript_units(make_transcript(segment_count=1))

    sharp = build_user_prompt(
        units,
        10.0,
        30.0,
        90.0,
        strict_duration=True,
    )
    normal = build_user_prompt(units, 10.0, 30.0, 90.0)

    assert "WAJIB, di luar rentang akan ditolak" in sharp
    assert "Target durasi klip: 30-90 detik." in normal


def test_merge_required_hashtags_is_deterministic_and_capped() -> None:
    assert merge_required_hashtags([], ("#ai",)) == ("#ai",)
    assert merge_required_hashtags(
        ["#davidnoah", "#fortiscircle"], ("#bisnis", "#DavidNoah", "#mindset")
    ) == ("#davidnoah", "#fortiscircle", "#bisnis", "#mindset")
    required = [f"#req{index}" for index in range(MAX_HASHTAGS)]
    assert merge_required_hashtags(required, ("#ai",)) == tuple(required)


def test_render_caption_template_preserves_text_newlines_emoji_and_quotes() -> None:
    template = '  "{hook}"\n\n  Simak  lengkapnya  di podcast kami 🚀\n\n#Growlab  '

    rendered = render_caption_template(template, "Hook   keren", "Judul")

    assert rendered == (
        '"Hook keren"\n\n  Simak  lengkapnya  di podcast kami 🚀\n\n#Growlab'
    )


def test_render_caption_template_falls_back_to_title_then_removes_placeholder() -> None:
    assert render_caption_template("{hook} - lanjut", None, "Judul cadangan") == (
        "Judul cadangan - lanjut"
    )
    assert render_caption_template("A {hook}  B", None, None) == "A B"
    assert render_caption_template("Tanpa placeholder", None, None) == (
        "Tanpa placeholder"
    )
    assert render_caption_template("   ", "Hook", "Judul") is None
    assert render_caption_template("{hook}", None, None) is None


def test_campaign_template_requests_hook_and_ignores_ai_caption(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    campaign = make_campaign(
        captionMode="template",
        captionTemplate="{hook}\n\nSimak lengkapnya 🚀",
        requiredHashtags=["#wajib"],
    )
    llm = FakeLlm(
        [
            {
                "clips": [
                    make_clip_item(
                        hook_title="Hook dari AI",
                        caption="Caption AI yang harus diabaikan",
                        hashtags=["#ai", "#wajib"],
                    )
                ]
            }
        ]
    )

    result = analyze_transcript(
        settings,
        transcript,
        None,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
        include_hook_title=False,
        campaign=campaign,
    )

    assert result[0].caption == "Hook dari AI\n\nSimak lengkapnya 🚀"
    assert result[0].hashtags == ("#wajib", "#ai")
    assert result[0].hook_title == "Hook dari AI"
    assert '"hook_title"' in llm.calls[0][0]
    assert llm.schemas[0] == build_clip_response_schema(include_hook_title=True)


def test_campaign_template_without_placeholder_does_not_request_hook(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    campaign = make_campaign(captionMode="template", captionTemplate="Caption tetap 🚀")
    llm = FakeLlm([{"clips": [make_clip_item(caption="Abaikan")]}])

    result = analyze_transcript(
        settings,
        transcript,
        None,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
        campaign=campaign,
    )

    assert result[0].caption == "Caption tetap 🚀"
    assert result[0].hook_title is None
    assert '"hook_title":"..."' not in llm.calls[0][0]
    assert "hook_title adalah teks hook" not in llm.calls[0][0]
    assert llm.schemas[0] == build_clip_response_schema()


def test_campaign_strict_duration_rejects_out_of_range_candidates(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = Transcript(
        language="id",
        duration=70.0,
        segments=(
            TranscriptSegment(id=0, start=0.0, end=50.0, text="terlalu panjang"),
            TranscriptSegment(id=1, start=50.0, end=70.0, text="terlalu pendek"),
        ),
        words=(),
    )
    campaign = make_campaign(minDurationSeconds=30, maxDurationSeconds=45)
    llm = FakeLlm(
        [
            {
                "clips": [
                    make_clip_item(start_id=0, end_id=0),
                    make_clip_item(start_id=1, end_id=1),
                ]
            }
        ]
    )

    with pytest.raises(LlmInvalidResponseError):
        analyze_transcript(
            settings,
            transcript,
            None,
            llm,
            cancel_event,
            progress_for(fake_callbacks, cancel_event),
            campaign=campaign,
        )


def test_target_duration_band_prefers_the_middle_of_the_range() -> None:
    assert target_duration_band(30.0, 60.0) == (36, 54)
    assert target_duration_band(30.0, 90.0) == (42, 78)
    assert target_duration_band(30.0, 35.0) == (31, 34)


def test_system_prompt_includes_boundary_rules_and_ideal_duration() -> None:
    prompt = build_system_prompt(30.0, 60.0)

    assert "Target ideal klip: 36-54 detik" in prompt
    assert "Transkrip sudah dipecah menjadi unit kalimat/frasa" in prompt
    assert "pasangan pertanyaan dan jawaban" in prompt
    assert "jangan memotong di tengah kalimat" in prompt
    assert "start_id dan end_id harus id unit yang ada pada transkrip." in prompt
    assert "Contoh batas yang benar" in prompt


def test_user_prompt_includes_units_part_and_ideal_duration() -> None:
    transcript = make_transcript(segment_count=2, segment_duration=10.0)
    units = build_transcript_units(transcript)

    prompt = build_user_prompt(
        units,
        20.0,
        30.0,
        60.0,
        part=2,
        total_parts=3,
        total_units=20,
    )

    assert "Bagian transkrip: 2 dari 3." in prompt
    assert "Jumlah unit transkrip: 20." in prompt
    assert "Target ideal klip: 36-54 detik" in prompt
    assert "Daftar unit (format [id] (mulai-akhir) teks):" in prompt
    assert "[0] (0.00-10.00) kata00 kata01 kata02 kata03 kata04." in prompt


def test_analyze_transcript_sends_unit_ids_and_chunk_position(
    settings, fake_callbacks, cancel_event
) -> None:
    transcript = make_transcript(segment_count=6, segment_duration=10.0)
    llm = FakeLlm([{"clips": [make_clip_item(start_id=0, end_id=3)]}])

    analyze_transcript(
        settings,
        transcript,
        30,
        llm,
        cancel_event,
        progress_for(fake_callbacks, cancel_event),
    )

    user_prompt = llm.calls[0][1]
    assert "Bagian transkrip: 1 dari 1." in user_prompt
    assert "Jumlah unit transkrip: 6." in user_prompt
    assert "[3] (30.00-40.00) kata30 kata31 kata32 kata33 kata34." in user_prompt
