from __future__ import annotations

from clipze_worker.models import JobPayload
from clipze_worker.paths import ensure_job_dir
from clipze_worker.pipeline import orchestrator
from clipze_worker.pipeline.factory import PipelineComponents
from clipze_worker.pipeline.types import (
    ClipCandidate,
    RenderedClip,
    SourceInfo,
    Transcript,
    TranscriptSegment,
)

JOB_ID = "abcdef123456"


def make_payload(
    framing_mode: str | None = None,
    clip_template: str | None = None,
    source_url: str | None = None,
    campaign: dict | None = None,
    subtitle_preset: str | None = None,
) -> JobPayload:
    options = {
        "durationSeconds": 30,
        "language": "id",
        "aspectRatio": "9:16",
        "framingMode": framing_mode,
        "clipTemplate": clip_template,
        "subtitlePreset": subtitle_preset,
    }

    if campaign is not None:
        options["campaign"] = campaign

    if source_url is not None:
        return JobPayload(
            jobId=JOB_ID,
            inputType="url",
            sourceUrl=source_url,
            options=options,
        )

    return JobPayload(
        jobId=JOB_ID,
        inputType="upload",
        sourcePath=f"jobs/{JOB_ID}/source.mp4",
        options=options,
    )


def make_transcript() -> Transcript:
    return Transcript(
        language="id",
        duration=60.0,
        segments=(TranscriptSegment(id=0, start=0.0, end=60.0, text="halo"),),
        words=(),
    )


def test_process_job_reports_clips_and_complete(
    settings, fake_callbacks, cancel_event, monkeypatch
) -> None:
    job_dir = ensure_job_dir(settings, JOB_ID)
    source = job_dir / "source.mp4"
    source.write_bytes(b"source")
    candidates = [
        ClipCandidate(
            start=0.0,
            end=40.0,
            title="Momen terbaik",
            reason="Alasan kuat",
            score=9,
        )
    ]
    rendered_clip = RenderedClip(
        order=1,
        start=0.0,
        end=40.0,
        title="Momen terbaik",
        reason="Alasan kuat",
        score=9,
        file_name="clip-01.mp4",
        path=job_dir / "clip-01.mp4",
    )

    def fake_prepare(settings, payload, job_dir, downloader, cancel, progress):
        (job_dir / "source-thumbnail.jpg").write_bytes(b"source thumb")
        return SourceInfo(
            path=source,
            duration_seconds=60.0,
            width=640,
            height=360,
            fps=30.0,
        )

    def fake_transcribe(
        settings, source, job_dir, language, transcriber, cancel, progress
    ):
        (job_dir / "transcript.json").write_text("{}", encoding="utf-8")
        return make_transcript()

    captured_framing_modes: list[str | None] = []
    captured_clip_templates: list[str | None] = []
    captured_hook_flags: list[bool] = []

    def fake_analyze(
        settings,
        transcript,
        duration_option,
        llm,
        cancel,
        progress,
        *,
        include_hook_title=False,
        campaign=None,
    ):
        captured_hook_flags.append(include_hook_title)
        return candidates

    def fake_render(
        settings,
        source,
        candidates,
        aspect_ratio,
        job_dir,
        cancel,
        progress,
        framing_mode=None,
        clip_template=None,
        campaign=None,
        **kwargs,
    ):
        captured_framing_modes.append(framing_mode)
        captured_clip_templates.append(clip_template)
        rendered_clip.path.write_bytes(b"clip")
        (job_dir / "thumbnail.jpg").write_bytes(b"thumb")
        return [rendered_clip], "thumbnail.jpg"

    monkeypatch.setattr(orchestrator, "prepare_source", fake_prepare)
    monkeypatch.setattr(orchestrator, "transcribe_source", fake_transcribe)
    monkeypatch.setattr(orchestrator, "analyze_transcript", fake_analyze)
    monkeypatch.setattr(orchestrator, "render_clips", fake_render)

    components = PipelineComponents(
        downloader=object(), transcriber=object(), llm=object()
    )

    orchestrator.process_job(
        settings,
        make_payload(),
        components,
        fake_callbacks,
        cancel_event,
    )

    assert captured_framing_modes == [None]
    assert captured_clip_templates == ["none"]
    assert captured_hook_flags == [False]
    assert len(fake_callbacks.clips_updates) == 1
    _, clips = fake_callbacks.clips_updates[0]
    assert clips.clips[0].order == 1
    assert clips.clips[0].title == "Momen terbaik"
    assert clips.clips[0].score == 9
    assert clips.clips[0].fileName == "clip-01.mp4"
    assert clips.clips[0].startSeconds == 0.0
    assert clips.clips[0].endSeconds == 40.0

    assert len(fake_callbacks.complete_updates) == 1
    _, complete = fake_callbacks.complete_updates[0]
    assert complete.title == "Momen terbaik"
    assert complete.thumbnailPath == "thumbnail.jpg"
    assert complete.engine == "Cloudflare @cf/meta/llama-3.3-70b-instruct-fp8-fast"

    assert not source.exists()
    assert not (job_dir / "source-thumbnail.jpg").exists()
    assert (job_dir / "transcript.json").exists()
    assert (job_dir / "clip-01.mp4").exists()
    assert (job_dir / "thumbnail.jpg").exists()


def test_process_job_falls_back_to_a_job_title(
    settings, fake_callbacks, cancel_event, monkeypatch
) -> None:
    job_dir = ensure_job_dir(settings, JOB_ID)
    source = job_dir / "source.mp4"
    source.write_bytes(b"source")
    candidates = [
        ClipCandidate(
            start=0.0,
            end=40.0,
            title="",
            reason=None,
            score=9,
        )
    ]
    rendered_clip = RenderedClip(
        order=1,
        start=0.0,
        end=40.0,
        title="",
        reason=None,
        score=9,
        file_name="clip-01.mp4",
        path=job_dir / "clip-01.mp4",
    )

    monkeypatch.setattr(
        orchestrator,
        "prepare_source",
        lambda *args, **kwargs: SourceInfo(
            path=source,
            duration_seconds=60.0,
            width=640,
            height=360,
            fps=30.0,
        ),
    )
    monkeypatch.setattr(
        orchestrator,
        "transcribe_source",
        lambda *args, **kwargs: make_transcript(),
    )
    monkeypatch.setattr(
        orchestrator,
        "analyze_transcript",
        lambda *args, **kwargs: candidates,
    )

    def fake_render(*args, **kwargs):
        rendered_clip.path.write_bytes(b"clip")
        (job_dir / "thumbnail.jpg").write_bytes(b"thumb")
        return [rendered_clip], "thumbnail.jpg"

    monkeypatch.setattr(orchestrator, "render_clips", fake_render)

    components = PipelineComponents(
        downloader=object(), transcriber=object(), llm=object()
    )

    orchestrator.process_job(
        settings,
        make_payload(),
        components,
        fake_callbacks,
        cancel_event,
    )

    _, clips = fake_callbacks.clips_updates[0]
    _, complete = fake_callbacks.complete_updates[0]

    assert clips.clips[0].title == "Klip 1"
    assert complete.title == f"Klip {JOB_ID}"


def test_process_job_forwards_smart_framing_mode(
    settings, fake_callbacks, cancel_event, monkeypatch
) -> None:
    job_dir = ensure_job_dir(settings, JOB_ID)
    source = job_dir / "source.mp4"
    source.write_bytes(b"source")
    candidates = [
        ClipCandidate(
            start=0.0,
            end=10.0,
            title="Klip",
            reason=None,
            score=8,
        )
    ]
    rendered_clip = RenderedClip(
        order=1,
        start=0.0,
        end=10.0,
        title="Klip",
        reason=None,
        score=8,
        file_name="clip-01.mp4",
        path=job_dir / "clip-01.mp4",
    )
    received: list[str | None] = []

    monkeypatch.setattr(
        orchestrator,
        "prepare_source",
        lambda *args, **kwargs: SourceInfo(
            path=source,
            duration_seconds=20.0,
            width=1920,
            height=1080,
            fps=30.0,
        ),
    )
    monkeypatch.setattr(
        orchestrator,
        "transcribe_source",
        lambda *args, **kwargs: make_transcript(),
    )
    monkeypatch.setattr(
        orchestrator,
        "analyze_transcript",
        lambda *args, **kwargs: candidates,
    )

    def fake_render(*args, framing_mode=None, **kwargs):
        received.append(framing_mode)
        rendered_clip.path.write_bytes(b"clip")
        (job_dir / "thumbnail.jpg").write_bytes(b"thumb")
        return [rendered_clip], "thumbnail.jpg"

    monkeypatch.setattr(orchestrator, "render_clips", fake_render)

    components = PipelineComponents(
        downloader=object(), transcriber=object(), llm=object()
    )

    orchestrator.process_job(
        settings,
        make_payload("smart"),
        components,
        fake_callbacks,
        cancel_event,
    )

    assert received == ["smart"]


def test_process_job_forwards_title_card_clip_template(
    settings, fake_callbacks, cancel_event, monkeypatch
) -> None:
    job_dir = ensure_job_dir(settings, JOB_ID)
    source = job_dir / "source.mp4"
    source.write_bytes(b"source")
    candidates = [
        ClipCandidate(
            start=0.0,
            end=10.0,
            title="Klip",
            reason=None,
            score=8,
            hook_title="Hook menarik",
        )
    ]
    rendered_clip = RenderedClip(
        order=1,
        start=0.0,
        end=10.0,
        title="Klip",
        reason=None,
        score=8,
        file_name="clip-01.mp4",
        path=job_dir / "clip-01.mp4",
    )
    captured_hook_flags: list[bool] = []
    captured_templates: list[str | None] = []

    monkeypatch.setattr(
        orchestrator,
        "prepare_source",
        lambda *args, **kwargs: SourceInfo(
            path=source,
            duration_seconds=20.0,
            width=1920,
            height=1080,
            fps=30.0,
        ),
    )
    monkeypatch.setattr(
        orchestrator,
        "transcribe_source",
        lambda *args, **kwargs: make_transcript(),
    )

    def fake_analyze(*args, include_hook_title=False, **kwargs):
        captured_hook_flags.append(include_hook_title)
        return candidates

    def fake_render(*args, framing_mode=None, clip_template=None, **kwargs):
        captured_templates.append(clip_template)
        rendered_clip.path.write_bytes(b"clip")
        (job_dir / "thumbnail.jpg").write_bytes(b"thumb")
        return [rendered_clip], "thumbnail.jpg"

    monkeypatch.setattr(orchestrator, "analyze_transcript", fake_analyze)
    monkeypatch.setattr(orchestrator, "render_clips", fake_render)

    components = PipelineComponents(
        downloader=object(), transcriber=object(), llm=object()
    )

    orchestrator.process_job(
        settings,
        make_payload("smart", "title_card"),
        components,
        fake_callbacks,
        cancel_event,
    )

    assert captured_hook_flags == [True]
    assert captured_templates == ["title_card"]


def run_process_job_for_clip(
    settings,
    fake_callbacks,
    cancel_event,
    monkeypatch,
    payload: JobPayload,
    candidate: ClipCandidate,
):
    job_dir = ensure_job_dir(settings, payload.jobId)
    rendered_clip = RenderedClip(
        order=1,
        start=candidate.start,
        end=candidate.end,
        title=candidate.title,
        reason=candidate.reason,
        score=candidate.score,
        file_name="clip-01.mp4",
        path=job_dir / "clip-01.mp4",
        caption=candidate.caption,
        hashtags=candidate.hashtags,
    )

    monkeypatch.setattr(
        orchestrator,
        "prepare_source",
        lambda *args, **kwargs: SourceInfo(
            path=job_dir / "source.mp4",
            duration_seconds=60.0,
            width=640,
            height=360,
            fps=30.0,
        ),
    )
    monkeypatch.setattr(
        orchestrator,
        "transcribe_source",
        lambda *args, **kwargs: make_transcript(),
    )
    monkeypatch.setattr(
        orchestrator,
        "analyze_transcript",
        lambda *args, **kwargs: [candidate],
    )

    def fake_render(*args, **kwargs):
        rendered_clip.path.write_bytes(b"clip")
        (job_dir / "thumbnail.jpg").write_bytes(b"thumb")
        return [rendered_clip], "thumbnail.jpg"

    monkeypatch.setattr(orchestrator, "render_clips", fake_render)

    components = PipelineComponents(
        downloader=object(), transcriber=object(), llm=object()
    )

    orchestrator.process_job(
        settings, payload, components, fake_callbacks, cancel_event
    )

    _, clips = fake_callbacks.clips_updates[0]
    return clips.clips[0]


def test_process_job_appends_source_credit_for_url_jobs(
    settings, fake_callbacks, cancel_event, monkeypatch
) -> None:
    candidate = ClipCandidate(
        start=0.0,
        end=10.0,
        title="Klip",
        reason="Alasan",
        score=8,
        caption="Caption AI yang menarik.",
        hashtags=("#bisnis", "#mindset"),
    )

    clip = run_process_job_for_clip(
        settings,
        fake_callbacks,
        cancel_event,
        monkeypatch,
        make_payload(source_url="https://www.youtube.com/watch?v=abc123"),
        candidate,
    )

    assert clip.caption == (
        "Caption AI yang menarik.\n\nSumber: https://www.youtube.com/watch?v=abc123"
    )
    assert clip.hashtags == ["#bisnis", "#mindset"]


def test_process_job_does_not_add_source_credit_for_upload_jobs(
    settings, fake_callbacks, cancel_event, monkeypatch
) -> None:
    candidate = ClipCandidate(
        start=0.0,
        end=10.0,
        title="Klip",
        reason="Alasan",
        score=8,
        caption="Caption AI yang menarik.",
        hashtags=("#bisnis",),
    )

    clip = run_process_job_for_clip(
        settings,
        fake_callbacks,
        cancel_event,
        monkeypatch,
        make_payload(),
        candidate,
    )

    assert clip.caption == "Caption AI yang menarik."
    assert "Sumber:" not in clip.caption
    assert clip.hashtags == ["#bisnis"]


def test_process_job_keeps_missing_caption_none_for_url_jobs(
    settings, fake_callbacks, cancel_event, monkeypatch
) -> None:
    candidate = ClipCandidate(
        start=0.0,
        end=10.0,
        title="Klip",
        reason="Alasan",
        score=8,
        caption=None,
        hashtags=("#bisnis",),
    )

    clip = run_process_job_for_clip(
        settings,
        fake_callbacks,
        cancel_event,
        monkeypatch,
        make_payload(source_url="https://www.youtube.com/watch?v=abc123"),
        candidate,
    )

    assert clip.caption is None
    assert clip.hashtags == ["#bisnis"]


def test_process_job_truncates_caption_but_keeps_the_source_line(
    settings, fake_callbacks, cancel_event, monkeypatch
) -> None:
    source_url = "https://www.youtube.com/watch?v=" + "a" * 900
    suffix = f"\n\nSumber: {source_url}"
    candidate = ClipCandidate(
        start=0.0,
        end=10.0,
        title="Klip",
        reason="Alasan",
        score=8,
        caption="x" * 300,
        hashtags=("#bisnis",),
    )

    clip = run_process_job_for_clip(
        settings,
        fake_callbacks,
        cancel_event,
        monkeypatch,
        make_payload(source_url=source_url),
        candidate,
    )

    expected_ai_length = 1000 - len(suffix)
    assert clip.caption == "x" * expected_ai_length + suffix
    assert len(clip.caption) <= 1000
    assert clip.caption.endswith(suffix)


def test_process_job_forwards_campaign_and_requests_hook_for_template(
    settings, fake_callbacks, cancel_event, monkeypatch
) -> None:
    job_dir = ensure_job_dir(settings, JOB_ID)
    source = job_dir / "source.mp4"
    source.write_bytes(b"source")
    candidates = [
        ClipCandidate(
            start=0.0,
            end=10.0,
            title="Klip",
            reason=None,
            score=8,
            hook_title="Hook dari AI",
            caption="Hook dari AI\n\nCek 🚀",
        )
    ]
    rendered_clip = RenderedClip(
        order=1,
        start=0.0,
        end=10.0,
        title="Klip",
        reason=None,
        score=8,
        file_name="clip-01.mp4",
        path=job_dir / "clip-01.mp4",
        caption=candidates[0].caption,
        hashtags=("#wajib",),
    )
    captured: dict[str, object] = {}
    campaign = {
        "name": "Growlab",
        "brief": "Fokus edukasi.",
        "minDurationSeconds": 15,
        "maxDurationSeconds": 60,
        "requiredHashtags": ["#wajib"],
        "captionMode": "template",
        "captionTemplate": "{hook}\n\nCek 🚀",
    }

    monkeypatch.setattr(
        orchestrator,
        "prepare_source",
        lambda *args, **kwargs: SourceInfo(
            path=source,
            duration_seconds=20.0,
            width=1920,
            height=1080,
            fps=30.0,
        ),
    )
    monkeypatch.setattr(
        orchestrator,
        "transcribe_source",
        lambda *args, **kwargs: make_transcript(),
    )

    def fake_analyze(*args, include_hook_title=False, campaign=None, **kwargs):
        captured["include_hook_title"] = include_hook_title
        captured["analyze_campaign"] = campaign
        return candidates

    def fake_render(
        *args, framing_mode=None, clip_template=None, campaign=None, **kwargs
    ):
        captured["render_campaign"] = campaign
        captured["clip_template"] = clip_template
        rendered_clip.path.write_bytes(b"clip")
        (job_dir / "thumbnail.jpg").write_bytes(b"thumb")
        return [rendered_clip], "thumbnail.jpg"

    monkeypatch.setattr(orchestrator, "analyze_transcript", fake_analyze)
    monkeypatch.setattr(orchestrator, "render_clips", fake_render)

    components = PipelineComponents(
        downloader=object(), transcriber=object(), llm=object()
    )

    orchestrator.process_job(
        settings,
        make_payload(clip_template="none", campaign=campaign),
        components,
        fake_callbacks,
        cancel_event,
    )

    assert captured["include_hook_title"] is True
    assert captured["analyze_campaign"] is not None
    assert captured["analyze_campaign"].name == "Growlab"
    assert captured["render_campaign"] is captured["analyze_campaign"]
    assert captured["clip_template"] == "none"
    _, clips = fake_callbacks.clips_updates[0]
    assert clips.clips[0].caption == "Hook dari AI\n\nCek 🚀"
    assert clips.clips[0].hashtags == ["#wajib"]


def test_process_job_without_campaign_preserves_legacy_flags(
    settings, fake_callbacks, cancel_event, monkeypatch
) -> None:
    job_dir = ensure_job_dir(settings, JOB_ID)
    source = job_dir / "source.mp4"
    source.write_bytes(b"source")
    candidates = [
        ClipCandidate(start=0.0, end=10.0, title="Klip", reason=None, score=8)
    ]
    rendered_clip = RenderedClip(
        order=1,
        start=0.0,
        end=10.0,
        title="Klip",
        reason=None,
        score=8,
        file_name="clip-01.mp4",
        path=job_dir / "clip-01.mp4",
    )
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        orchestrator,
        "prepare_source",
        lambda *args, **kwargs: SourceInfo(
            path=source,
            duration_seconds=20.0,
            width=1920,
            height=1080,
            fps=30.0,
        ),
    )
    monkeypatch.setattr(
        orchestrator,
        "transcribe_source",
        lambda *args, **kwargs: make_transcript(),
    )

    def fake_analyze(*args, include_hook_title=False, campaign=None, **kwargs):
        captured["include_hook_title"] = include_hook_title
        captured["analyze_campaign"] = campaign
        return candidates

    def fake_render(*args, campaign=None, **kwargs):
        captured["render_campaign"] = campaign
        rendered_clip.path.write_bytes(b"clip")
        (job_dir / "thumbnail.jpg").write_bytes(b"thumb")
        return [rendered_clip], "thumbnail.jpg"

    monkeypatch.setattr(orchestrator, "analyze_transcript", fake_analyze)
    monkeypatch.setattr(orchestrator, "render_clips", fake_render)

    components = PipelineComponents(
        downloader=object(), transcriber=object(), llm=object()
    )

    orchestrator.process_job(
        settings,
        make_payload(clip_template="title_card"),
        components,
        fake_callbacks,
        cancel_event,
    )

    assert captured["include_hook_title"] is True
    assert captured["analyze_campaign"] is None
    assert captured["render_campaign"] is None


def test_process_job_template_multiline_emoji_with_url_stays_within_utf16_limit(
    settings, fake_callbacks, cancel_event, monkeypatch
) -> None:
    caption = "🚀" * 600 + "\n\nBaris dua 🎉"
    candidate = ClipCandidate(
        start=0.0,
        end=10.0,
        title="Klip",
        reason="Alasan",
        score=8,
        caption=caption,
        hashtags=("#wajib",),
    )
    source_url = "https://www.youtube.com/watch?v=abc123"

    clip = run_process_job_for_clip(
        settings,
        fake_callbacks,
        cancel_event,
        monkeypatch,
        make_payload(source_url=source_url),
        candidate,
    )

    suffix = f"\n\nSumber: {source_url}"
    assert clip.caption is not None
    assert clip.caption.endswith(suffix)
    assert len(clip.caption.encode("utf-16-le")) // 2 <= 1000
    assert clip.caption.startswith("🚀")
    assert "\ufffd" not in clip.caption
    # Truncation must not split a surrogate pair (every char is a whole code point).
    clip.caption.encode("utf-16-le").decode("utf-16-le")
