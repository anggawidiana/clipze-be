from __future__ import annotations

import threading
from pathlib import Path

import pytest

from clipze_worker.pipeline import render
from clipze_worker.pipeline.reframe import (
    CropKeyframe,
    FramingShot,
    ShotKind,
)
from clipze_worker.pipeline.types import ClipCandidate, SourceInfo


class StubProgress:
    def __init__(self) -> None:
        self.updates: list[tuple[str, float]] = []

    def report(self, stage: str, fraction: float) -> None:
        self.updates.append((stage, fraction))


def make_source(path: Path, width: int | None = 1920) -> SourceInfo:
    return SourceInfo(
        path=path,
        duration_seconds=10.0,
        width=width,
        height=1080 if width else None,
        fps=30.0,
    )


def make_candidate() -> ClipCandidate:
    return ClipCandidate(
        start=1.0,
        end=4.0,
        title="Klip",
        reason=None,
        score=8,
    )


def test_render_clips_smart_passes_plan_and_progress(
    settings, tmp_path, monkeypatch
) -> None:
    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    plan = (
        FramingShot(
            start=0.0,
            end=3.0,
            kind=ShotKind.CROP,
            crop_width=606,
            crop_height=1080,
            keyframes=(CropKeyframe(at=0.0, x=100, y=0),),
        ),
    )
    plan_calls: list[tuple] = []
    detector = object()

    def fake_plan(*args):
        plan_calls.append(args)
        args[-1](1.0)
        return plan

    monkeypatch.setattr(render, "YuNetFaceDetector", lambda *a, **k: detector)
    monkeypatch.setattr(render, "plan_clip_framing", fake_plan)

    render_calls: list[tuple] = []

    def fake_render_clip(
        settings,
        source,
        destination,
        start,
        end,
        width,
        height,
        cancel,
        on_fraction=None,
        framing=None,
    ):
        render_calls.append((start, end, width, height, framing))
        on_fraction(0.5)
        on_fraction(1.0)
        destination.write_bytes(b"clip")

    monkeypatch.setattr(render, "render_clip", fake_render_clip)
    monkeypatch.setattr(
        render,
        "verify_rendered_clip",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        render,
        "create_thumbnail",
        lambda *args, **kwargs: None,
    )
    progress = StubProgress()

    rendered, thumbnail = render.render_clips(
        settings,
        make_source(source_path),
        [make_candidate()],
        "9:16",
        job_dir,
        threading.Event(),
        progress,
        framing_mode="smart",
    )

    assert len(plan_calls) == 1
    args = plan_calls[0]
    assert args[2:7] == (1920, 1080, 1.0, 4.0, (1080, 1920))
    assert args[7] is detector
    assert render_calls == [(1.0, 4.0, 1080, 1920, plan)]
    assert rendered[0].file_name == "clip-01.mp4"
    assert thumbnail == render.THUMBNAIL_FILE_NAME

    fractions = [fraction for _, fraction in progress.updates]
    assert fractions == sorted(fractions)
    # Planning maps to the first 15% of the clip slice, rendering to the rest.
    assert progress.updates[0] == ("render", 0.9 * 0.15)
    assert progress.updates[1] == ("render", 0.9 * (0.15 + 0.85 * 0.5))
    assert progress.updates[2] == ("render", 0.9)


def test_render_clips_smart_falls_back_to_pad_when_planning_fails(
    settings, tmp_path, monkeypatch
) -> None:
    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    captured: dict[str, object] = {}

    monkeypatch.setattr(render, "YuNetFaceDetector", lambda *a, **k: object())
    monkeypatch.setattr(render, "plan_clip_framing", lambda *args: None)

    def fake_render_clip(
        settings,
        source,
        destination,
        start,
        end,
        width,
        height,
        cancel,
        on_fraction=None,
        framing=None,
    ):
        captured["framing"] = framing
        on_fraction(1.0)
        destination.write_bytes(b"clip")

    monkeypatch.setattr(render, "render_clip", fake_render_clip)
    monkeypatch.setattr(
        render,
        "verify_rendered_clip",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        render,
        "create_thumbnail",
        lambda *args, **kwargs: None,
    )
    progress = StubProgress()

    render.render_clips(
        settings,
        make_source(source_path),
        [make_candidate()],
        "9:16",
        job_dir,
        threading.Event(),
        progress,
        framing_mode="smart",
    )

    assert captured["framing"] is None
    assert progress.updates[0] == ("render", 0.9)


def test_render_clips_pad_mode_skips_detection(settings, tmp_path, monkeypatch) -> None:
    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    captured: dict[str, object] = {}

    def fail_detector(*args, **kwargs):
        raise AssertionError("detektor tidak boleh dibuat pada mode pad")

    def fail_plan(*args, **kwargs):
        raise AssertionError("planning tidak boleh dipanggil pada mode pad")

    monkeypatch.setattr(render, "YuNetFaceDetector", fail_detector)
    monkeypatch.setattr(render, "plan_clip_framing", fail_plan)

    def fake_render_clip(
        settings,
        source,
        destination,
        start,
        end,
        width,
        height,
        cancel,
        on_fraction=None,
        framing=None,
    ):
        captured["framing"] = framing
        destination.write_bytes(b"clip")

    monkeypatch.setattr(render, "render_clip", fake_render_clip)
    monkeypatch.setattr(
        render,
        "verify_rendered_clip",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        render,
        "create_thumbnail",
        lambda *args, **kwargs: None,
    )

    render.render_clips(
        settings,
        make_source(source_path),
        [make_candidate()],
        "9:16",
        job_dir,
        threading.Event(),
        StubProgress(),
        framing_mode="pad",
    )

    assert captured["framing"] is None


def test_render_clips_smart_without_source_dimensions_uses_pad(
    settings, tmp_path, monkeypatch
) -> None:
    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    captured: dict[str, object] = {}

    def fail_detector(*args, **kwargs):
        raise AssertionError("detektor tidak boleh dibuat tanpa dimensi sumber")

    monkeypatch.setattr(render, "YuNetFaceDetector", fail_detector)

    def fake_render_clip(
        settings,
        source,
        destination,
        start,
        end,
        width,
        height,
        cancel,
        on_fraction=None,
        framing=None,
    ):
        captured["framing"] = framing
        destination.write_bytes(b"clip")

    monkeypatch.setattr(render, "render_clip", fake_render_clip)
    monkeypatch.setattr(
        render,
        "verify_rendered_clip",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        render,
        "create_thumbnail",
        lambda *args, **kwargs: None,
    )

    render.render_clips(
        settings,
        make_source(source_path, width=None),
        [make_candidate()],
        "9:16",
        job_dir,
        threading.Event(),
        StubProgress(),
        framing_mode="smart",
    )

    assert captured["framing"] is None


def test_render_clips_title_card_creates_overlay_and_cleans_it_up(
    settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.pipeline.title_card import TitleCardOverlay

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    candidate = ClipCandidate(
        start=1.0,
        end=4.0,
        title="Judul cadangan",
        reason=None,
        score=8,
        hook_title="Hook keren",
    )
    banner_texts: list[str] = []
    banner_paths: list[Path] = []
    render_calls: list[tuple[bool, int | None]] = []

    def fake_banner(text, width, height, destination):
        banner_texts.append(text)
        assert (width, height) == (1080, 1920)
        destination.write_bytes(b"banner-png")
        banner_paths.append(destination)
        return TitleCardOverlay(path=destination, y=230)

    def fake_render_clip(
        settings,
        source,
        destination,
        start,
        end,
        width,
        height,
        cancel,
        on_fraction=None,
        framing=None,
        overlay_image=None,
        overlay_y=None,
    ):
        render_calls.append(
            (overlay_image is not None and overlay_image.exists(), overlay_y)
        )
        destination.write_bytes(b"clip")
        if on_fraction:
            on_fraction(1.0)

    monkeypatch.setattr(render, "render_title_card_png", fake_banner)
    monkeypatch.setattr(render, "render_clip", fake_render_clip)
    monkeypatch.setattr(render, "verify_rendered_clip", lambda *a, **k: None)
    monkeypatch.setattr(render, "create_thumbnail", lambda *a, **k: None)

    rendered, _ = render.render_clips(
        settings,
        make_source(source_path),
        [candidate],
        "9:16",
        job_dir,
        threading.Event(),
        StubProgress(),
        clip_template="title_card",
    )

    assert rendered[0].file_name == "clip-01.mp4"
    assert banner_texts == ["Hook keren"]
    assert render_calls == [(True, 230)]
    assert banner_paths and not banner_paths[0].exists()
    assert list(job_dir.glob(".banner-*")) == []


def test_render_clips_title_card_falls_back_to_title_for_missing_hook(
    settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.pipeline.title_card import TitleCardOverlay

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    candidate = ClipCandidate(
        start=1.0,
        end=4.0,
        title="Judul cadangan",
        reason=None,
        score=8,
        hook_title=None,
    )
    banner_texts: list[str] = []

    def fake_banner(text, width, height, destination):
        banner_texts.append(text)
        destination.write_bytes(b"banner-png")
        return TitleCardOverlay(path=destination, y=130)

    def fake_render_clip(*args, on_fraction=None, **kwargs):
        args[2].write_bytes(b"clip")
        if on_fraction:
            on_fraction(1.0)

    monkeypatch.setattr(render, "render_title_card_png", fake_banner)
    monkeypatch.setattr(render, "render_clip", fake_render_clip)
    monkeypatch.setattr(render, "verify_rendered_clip", lambda *a, **k: None)
    monkeypatch.setattr(render, "create_thumbnail", lambda *a, **k: None)

    render.render_clips(
        settings,
        make_source(source_path),
        [candidate],
        "9:16",
        job_dir,
        threading.Event(),
        StubProgress(),
        clip_template="title_card",
    )

    assert banner_texts == ["Judul cadangan"]


def test_render_clips_without_template_does_not_create_overlay(
    settings, tmp_path, monkeypatch
) -> None:
    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    candidate = ClipCandidate(
        start=1.0,
        end=4.0,
        title="Judul",
        reason=None,
        score=8,
        hook_title="Hook tidak dipakai",
    )
    calls: list[dict[str, object]] = []

    def fake_banner(*args, **kwargs):
        raise AssertionError("banner tidak boleh dibuat tanpa template")

    def fake_render_clip(*args, on_fraction=None, **kwargs):
        calls.append(kwargs)
        args[2].write_bytes(b"clip")
        if on_fraction:
            on_fraction(1.0)

    monkeypatch.setattr(render, "render_title_card_png", fake_banner)
    monkeypatch.setattr(render, "render_clip", fake_render_clip)
    monkeypatch.setattr(render, "verify_rendered_clip", lambda *a, **k: None)
    monkeypatch.setattr(render, "create_thumbnail", lambda *a, **k: None)

    render.render_clips(
        settings,
        make_source(source_path),
        [candidate],
        "9:16",
        job_dir,
        threading.Event(),
        StubProgress(),
        clip_template="none",
    )

    assert calls
    assert "overlay_image" not in calls[0]
    assert list(job_dir.glob(".banner-*")) == []


def test_render_clips_title_card_cleans_banner_when_render_fails(
    settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.errors import RenderError
    from clipze_worker.pipeline.title_card import TitleCardOverlay

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    banner_paths: list[Path] = []

    def fake_banner(text, width, height, destination):
        destination.write_bytes(b"banner-png")
        banner_paths.append(destination)
        return TitleCardOverlay(path=destination, y=230)

    def failing_render_clip(*args, **kwargs):
        raise RenderError()

    monkeypatch.setattr(render, "render_title_card_png", fake_banner)
    monkeypatch.setattr(render, "render_clip", failing_render_clip)
    monkeypatch.setattr(render, "verify_rendered_clip", lambda *a, **k: None)
    monkeypatch.setattr(render, "create_thumbnail", lambda *a, **k: None)

    with pytest.raises(RenderError):
        render.render_clips(
            settings,
            make_source(source_path),
            [make_candidate()],
            "9:16",
            job_dir,
            threading.Event(),
            StubProgress(),
            clip_template="title_card",
        )

    assert banner_paths and not banner_paths[0].exists()
    assert list(job_dir.glob(".banner-*")) == []


def test_render_clips_title_card_banner_error_becomes_render_error(
    settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.errors import RenderError
    from clipze_worker.pipeline.title_card import TitleCardError

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()

    def failing_banner(text, width, height, destination):
        destination.write_bytes(b"partial")
        raise TitleCardError("font hilang")

    monkeypatch.setattr(render, "render_title_card_png", failing_banner)
    monkeypatch.setattr(render, "render_clip", lambda *a, **k: None)
    monkeypatch.setattr(render, "verify_rendered_clip", lambda *a, **k: None)
    monkeypatch.setattr(render, "create_thumbnail", lambda *a, **k: None)

    with pytest.raises(RenderError):
        render.render_clips(
            settings,
            make_source(source_path),
            [make_candidate()],
            "9:16",
            job_dir,
            threading.Event(),
            StubProgress(),
            clip_template="title_card",
        )

    assert list(job_dir.glob(".banner-*")) == []
