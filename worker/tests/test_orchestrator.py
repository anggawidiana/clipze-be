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


def make_payload() -> JobPayload:
    return JobPayload(
        jobId=JOB_ID,
        inputType="upload",
        sourcePath=f"jobs/{JOB_ID}/source.mp4",
        options={
            "durationSeconds": 30,
            "language": "id",
            "aspectRatio": "9:16",
        },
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

    def fake_analyze(settings, transcript, duration_option, llm, cancel, progress):
        return candidates

    def fake_render(
        settings,
        source,
        candidates,
        aspect_ratio,
        job_dir,
        cancel,
        progress,
    ):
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
