from __future__ import annotations

import pytest
from pydantic import ValidationError

from clipze_worker.models import (
    CampaignOptions,
    ClipCallback,
    ClipsCallback,
    FailCallback,
    JobOptions,
    JobPayload,
    ProgressCallback,
)


def test_upload_payload_is_valid() -> None:
    payload = JobPayload(
        jobId="abcdef123456",
        inputType="upload",
        sourcePath="jobs/abcdef123456/source.mp4",
        options={
            "durationSeconds": 30,
            "language": "id",
            "aspectRatio": "9:16",
        },
    )

    assert payload.sourceUrl is None
    assert payload.options.durationSeconds == 30


def test_url_payload_is_valid() -> None:
    payload = JobPayload(
        jobId="abcdef123456",
        inputType="url",
        sourceUrl="https://example.com/video",
    )

    assert payload.sourcePath is None
    assert payload.options.durationSeconds is None


def test_upload_requires_only_source_path() -> None:
    with pytest.raises(ValidationError):
        JobPayload(
            jobId="abcdef123456",
            inputType="upload",
            sourceUrl="https://example.com/video",
        )


def test_url_requires_only_source_url() -> None:
    with pytest.raises(ValidationError):
        JobPayload(
            jobId="abcdef123456",
            inputType="url",
            sourcePath="jobs/abcdef123456/source.mp4",
        )


def test_job_id_must_be_twelve_hex_characters() -> None:
    with pytest.raises(ValidationError):
        JobPayload(
            jobId="not-a-job",
            inputType="url",
            sourceUrl="https://example.com/video",
        )


def test_source_url_must_be_http_or_https() -> None:
    with pytest.raises(ValidationError):
        JobPayload(
            jobId="abcdef123456",
            inputType="url",
            sourceUrl="ftp://example.com/video",
        )


def test_duration_option_is_limited_to_presets() -> None:
    with pytest.raises(ValidationError):
        JobOptions(durationSeconds=45)


def test_framing_mode_accepts_pad_smart_and_blur() -> None:
    assert JobOptions(framingMode="pad").framingMode == "pad"
    assert JobOptions(framingMode="smart").framingMode == "smart"
    assert JobOptions(framingMode="blur").framingMode == "blur"


def test_framing_mode_defaults_to_none_for_backward_compatibility() -> None:
    assert JobOptions().framingMode is None
    assert JobOptions(framingMode=None).framingMode is None


def test_framing_mode_rejects_unknown_values() -> None:
    for value in ("blur_fill", "crop", "", "SMART"):
        with pytest.raises(ValidationError):
            JobOptions(framingMode=value)


def test_clip_template_accepts_none_and_title_card() -> None:
    assert JobOptions(clipTemplate="none").clipTemplate == "none"
    assert JobOptions(clipTemplate="title_card").clipTemplate == "title_card"


def test_clip_template_defaults_to_none_for_backward_compatibility() -> None:
    assert JobOptions().clipTemplate is None
    assert JobOptions(clipTemplate=None).clipTemplate is None


def test_clip_template_rejects_unknown_values() -> None:
    for value in ("hook", "title-card", "", "TITLE_CARD"):
        with pytest.raises(ValidationError):
            JobOptions(clipTemplate=value)


def test_clip_file_name_must_be_plain() -> None:
    for value in ("../clip.mp4", "sub/clip.mp4", "sub\\clip.mp4", ".."):
        with pytest.raises(ValidationError):
            ClipCallback(
                order=1,
                score=8,
                startSeconds=0,
                endSeconds=10,
                fileName=value,
            )


def test_clip_range_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        ClipCallback(
            order=1,
            score=8,
            startSeconds=10,
            endSeconds=10,
            fileName="clip-01.mp4",
        )


def test_clips_callback_requires_at_least_one_clip() -> None:
    with pytest.raises(ValidationError):
        ClipsCallback(clips=[])


def test_fail_message_is_limited_to_500_characters() -> None:
    with pytest.raises(ValidationError):
        FailCallback(message="x" * 501)


def test_progress_stage_is_limited_to_pipeline_stages() -> None:
    with pytest.raises(ValidationError):
        ProgressCallback(stage="done", progress=100)


def test_clip_callback_caption_and_hashtags_default_to_empty() -> None:
    clip = ClipCallback(
        order=1,
        score=8,
        startSeconds=0,
        endSeconds=10,
        fileName="clip-01.mp4",
    )

    assert clip.caption is None
    assert clip.hashtags == []
    assert "caption" not in clip.model_dump(exclude_none=True)


def test_clip_callback_accepts_caption_and_hashtags() -> None:
    clip = ClipCallback(
        order=1,
        score=8,
        startSeconds=0,
        endSeconds=10,
        fileName="clip-01.mp4",
        caption="Caption posting yang valid.",
        hashtags=["#bisnis", "#" + "a" * 30],
    )

    assert clip.caption == "Caption posting yang valid."
    assert clip.hashtags == ["#bisnis", "#" + "a" * 30]


@pytest.mark.parametrize(
    "hashtags",
    [
        ["#" + "a" * 31],
        [f"#tag{index}" for index in range(11)],
    ],
)
def test_clip_callback_rejects_invalid_hashtags(hashtags) -> None:
    with pytest.raises(ValidationError):
        ClipCallback(
            order=1,
            score=8,
            startSeconds=0,
            endSeconds=10,
            fileName="clip-01.mp4",
            hashtags=hashtags,
        )


def test_clip_callback_rejects_caption_over_1000_characters() -> None:
    with pytest.raises(ValidationError):
        ClipCallback(
            order=1,
            score=8,
            startSeconds=0,
            endSeconds=10,
            fileName="clip-01.mp4",
            caption="x" * 1001,
        )


def test_job_options_without_campaign_stays_valid() -> None:
    options = JobOptions(durationSeconds=30)

    assert options.campaign is None


def test_job_options_accepts_full_campaign() -> None:
    options = JobOptions(
        durationSeconds=None,
        campaign={
            "name": "David Noah - TikTok only",
            "brief": "Fokus: edukasi investasi.",
            "minDurationSeconds": 30,
            "maxDurationSeconds": 90,
            "requiredHashtags": ["#davidnoah", "#fortiscircle"],
            "captionMode": "template",
            "captionTemplate": "{hook}\n\nSimak lengkapnya.",
            "ctaText": "Cek Fortis Circle di bio",
            "ctaTiming": "full",
            "hookMaxPercent": 20,
            "logoFile": "campaign-logo.png",
            "posterFile": "campaign-poster.webp",
            "unknownField": "ignored",
        },
        unknownTopLevel=True,
    )

    assert options.campaign is not None
    assert options.campaign.minDurationSeconds == 30
    assert options.campaign.maxDurationSeconds == 90
    assert options.campaign.ctaTiming.value == "full"
    assert options.campaign.logoFile == "campaign-logo.png"


@pytest.mark.parametrize(
    "overrides",
    [
        {"minDurationSeconds": 60, "maxDurationSeconds": 60},
        {"minDurationSeconds": 90, "maxDurationSeconds": 30},
        {"minDurationSeconds": 4},
        {"maxDurationSeconds": 181},
        {"logoFile": "../logo.png"},
        {"logoFile": "sub/logo.png"},
        {"logoFile": "sub\\logo.png"},
        {"posterFile": ".."},
        {"captionMode": "template", "captionTemplate": None},
        {"captionMode": "template", "captionTemplate": "   "},
        {"hookMaxPercent": 9},
        {"hookMaxPercent": 101},
    ],
)
def test_campaign_options_rejects_invalid_values(overrides) -> None:
    payload = {
        "minDurationSeconds": 30,
        "maxDurationSeconds": 90,
    }
    payload.update(overrides)

    with pytest.raises(ValidationError):
        CampaignOptions(**payload)


def test_job_payload_without_campaign_remains_valid() -> None:
    payload = JobPayload(
        jobId="abcdef123456",
        inputType="upload",
        sourcePath="jobs/abcdef123456/source.mp4",
        options={"durationSeconds": 30},
    )

    assert payload.options.campaign is None
