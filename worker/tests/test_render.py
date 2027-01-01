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
        overlays=(),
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
        overlays=(),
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
        overlays=(),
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


def test_render_clips_blur_mode_uses_blur_fill_plan_without_detection(
    settings, tmp_path, monkeypatch
) -> None:
    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    captured: dict[str, object] = {}

    def fail_detector(*args, **kwargs):
        raise AssertionError("detektor tidak boleh dibuat pada mode blur")

    def fail_plan(*args, **kwargs):
        raise AssertionError("planning smart tidak boleh dipanggil pada mode blur")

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
        overlays=(),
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
        framing_mode="blur",
    )

    assert captured["framing"] == (
        FramingShot(
            start=0.0,
            end=3.0,
            kind=ShotKind.BLUR_FILL,
            crop_width=0,
            crop_height=0,
        ),
    )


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
        overlays=(),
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
        overlays=(),
    ):
        render_calls.append(
            (
                bool(overlays) and all(overlay.path.exists() for overlay in overlays),
                overlays[0].y if overlays else None,
            )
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
    assert calls[0]["overlays"] == []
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


def make_campaign(**overrides: object):
    from clipze_worker.models import CampaignOptions

    data: dict[str, object] = {
        "name": "Campaign",
        "brief": "Brief",
        "minDurationSeconds": 5,
        "maxDurationSeconds": 30,
    }
    data.update(overrides)
    return CampaignOptions(**data)


def test_render_clips_campaign_orders_overlays_and_applies_timings(
    settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.pipeline.overlays import OverlaySpec
    from clipze_worker.pipeline.title_card import TitleCardOverlay

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    (job_dir / "campaign-logo.png").write_bytes(b"logo")
    (job_dir / "campaign-poster.png").write_bytes(b"poster")
    candidate = ClipCandidate(
        start=0.0,
        end=10.0,
        title="Judul",
        reason=None,
        score=8,
        hook_title="Hook keren",
    )
    campaign = make_campaign(
        minDurationSeconds=5,
        maxDurationSeconds=30,
        ctaText="Cek bio",
        ctaTiming="end",
        hookMaxPercent=20,
        logoFile="campaign-logo.png",
        posterFile="campaign-poster.png",
    )
    captured: list[list[OverlaySpec]] = []
    cta_paths: list[Path] = []

    def fake_banner(text, width, height, destination):
        destination.write_bytes(b"banner")
        return TitleCardOverlay(path=destination, y=230)

    def fake_cta(text, width, height, destination, **kwargs):
        destination.write_bytes(b"cta")
        cta_paths.append(destination)
        return OverlaySpec(path=destination, x=0, y=0)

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
        overlays=(),
    ):
        assert all(overlay.path.exists() for overlay in overlays)
        captured.append(list(overlays))
        destination.write_bytes(b"clip")

    monkeypatch.setattr(render, "YuNetFaceDetector", lambda *a, **k: object())
    monkeypatch.setattr(render, "detect_logo_corner", lambda *a, **k: "left")
    monkeypatch.setattr(render, "render_title_card_png", fake_banner)
    monkeypatch.setattr(render, "render_cta_png", fake_cta)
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
        framing_mode="pad",
        clip_template="title_card",
        campaign=campaign,
    )

    assert len(rendered) == 1
    assert len(captured) == 1
    overlays = captured[0]
    assert len(overlays) == 4
    assert overlays[0].y == 230
    assert overlays[0].enable == "lt(t,2.000)"
    assert overlays[1].path == job_dir / "campaign-logo.png"
    assert (overlays[1].x, overlays[1].y) == (43, 43)
    assert overlays[1].fit == "logo"
    assert overlays[1].enable is None
    assert overlays[2].path == job_dir / "campaign-poster.png"
    assert overlays[2].fit == "fullscreen"
    assert overlays[2].enable == "gte(t,6.000)"
    assert overlays[3].path == cta_paths[0]
    assert overlays[3].enable == "gte(t,6.000)"
    assert cta_paths and not cta_paths[0].exists()
    assert list(job_dir.glob(".banner-*")) == []
    assert list(job_dir.glob(".overlay-*")) == []
    assert (job_dir / "campaign-logo.png").exists()
    assert (job_dir / "campaign-poster.png").exists()


def test_render_clips_campaign_cta_full_and_no_hook_limit(
    settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.pipeline.overlays import OverlaySpec

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    candidate = ClipCandidate(start=0.0, end=10.0, title="Judul", reason=None, score=8)
    campaign = make_campaign(ctaText="Cek bio", ctaTiming="full")
    captured: list[list[OverlaySpec]] = []

    def fail_detector(*args, **kwargs):
        raise AssertionError("detektor tidak boleh dibuat tanpa logo/smart")

    def fake_cta(text, width, height, destination, **kwargs):
        destination.write_bytes(b"cta")
        return OverlaySpec(path=destination, x=0, y=0)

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
        overlays=(),
    ):
        captured.append(list(overlays))
        destination.write_bytes(b"clip")

    monkeypatch.setattr(render, "YuNetFaceDetector", fail_detector)
    monkeypatch.setattr(render, "render_cta_png", fake_cta)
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
        framing_mode="pad",
        campaign=campaign,
    )

    assert len(captured[0]) == 1
    assert captured[0][0].enable is None


def test_render_clips_campaign_poster_and_cta_full_for_short_clip(
    settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.pipeline.overlays import OverlaySpec

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    (job_dir / "campaign-poster.png").write_bytes(b"poster")
    candidate = ClipCandidate(start=0.0, end=3.0, title="Judul", reason=None, score=8)
    campaign = make_campaign(
        posterFile="campaign-poster.png", ctaText="Cek bio", ctaTiming="end"
    )
    captured: list[list[OverlaySpec]] = []

    def fake_cta(text, width, height, destination, **kwargs):
        destination.write_bytes(b"cta")
        return OverlaySpec(path=destination, x=0, y=0)

    def fake_render_clip(*args, overlays=(), **kwargs):
        captured.append(list(overlays))
        args[2].write_bytes(b"clip")

    monkeypatch.setattr(render, "render_cta_png", fake_cta)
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
        framing_mode="pad",
        campaign=campaign,
    )

    assert [overlay.enable for overlay in captured[0]] == [None, None]


def test_render_clips_campaign_missing_logo_raises_and_cleans_temp(
    settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.errors import RenderError
    from clipze_worker.pipeline.overlays import OverlaySpec

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    campaign = make_campaign(logoFile="campaign-logo.png", ctaText="Cek bio")
    cta_paths: list[Path] = []

    def fake_cta(text, width, height, destination, **kwargs):
        destination.write_bytes(b"cta")
        cta_paths.append(destination)
        return OverlaySpec(path=destination, x=0, y=0)

    monkeypatch.setattr(render, "render_cta_png", fake_cta)
    monkeypatch.setattr(render, "YuNetFaceDetector", lambda *a, **k: object())

    with pytest.raises(RenderError, match="logo campaign"):
        render.render_clips(
            settings,
            make_source(source_path),
            [make_candidate()],
            "9:16",
            job_dir,
            threading.Event(),
            StubProgress(),
            framing_mode="pad",
            campaign=campaign,
        )

    assert cta_paths and not cta_paths[0].exists()
    assert list(job_dir.glob(".overlay-*")) == []


def test_render_clips_campaign_missing_poster_raises_and_cleans_temp(
    settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.errors import RenderError

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    campaign = make_campaign(posterFile="campaign-poster.png")

    with pytest.raises(RenderError, match="poster campaign"):
        render.render_clips(
            settings,
            make_source(source_path),
            [make_candidate()],
            "9:16",
            job_dir,
            threading.Event(),
            StubProgress(),
            framing_mode="pad",
            campaign=campaign,
        )


def test_render_clips_campaign_cancelled_propagates_and_cleans_temp(
    settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.errors import Cancelled
    from clipze_worker.pipeline.overlays import OverlaySpec

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    cancel = threading.Event()
    cancel.set()
    campaign = make_campaign(ctaText="Cek bio")

    def fake_cta(text, width, height, destination, **kwargs):
        destination.write_bytes(b"cta")
        return OverlaySpec(path=destination, x=0, y=0)

    monkeypatch.setattr(render, "render_cta_png", fake_cta)

    with pytest.raises(Cancelled):
        render.render_clips(
            settings,
            make_source(source_path),
            [make_candidate()],
            "9:16",
            job_dir,
            cancel,
            StubProgress(),
            framing_mode="pad",
            campaign=campaign,
        )

    assert list(job_dir.glob(".overlay-*")) == []
    assert list(job_dir.glob(".banner-*")) == []


def make_subtitle_transcript():
    from clipze_worker.pipeline.types import (
        Transcript,
        TranscriptSegment,
        TranscriptWord,
    )

    return Transcript(
        language="id",
        duration=10.0,
        segments=(TranscriptSegment(id=0, start=0.0, end=10.0, text="x"),),
        words=(
            TranscriptWord(start=1.2, end=1.6, word="halo"),
            TranscriptWord(start=1.6, end=2.0, word="dunia"),
            TranscriptWord(start=2.6, end=3.0, word="lagi"),
        ),
    )


def test_render_clips_subtitles_create_ass_pass_fonts_and_clean_temp(
    settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.pipeline.subtitles import DEFAULT_SUBTITLE_FONT_DIR

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    candidate = ClipCandidate(
        start=1.0,
        end=5.0,
        title="Klip",
        reason=None,
        score=8,
    )
    captured: dict[str, object] = {}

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
        overlays=(),
        subtitle_file=None,
        subtitle_fonts_dir=None,
    ):
        captured["subtitle_file"] = subtitle_file
        captured["subtitle_fonts_dir"] = subtitle_fonts_dir
        captured["ass"] = subtitle_file.read_text(encoding="utf-8")
        destination.write_bytes(b"clip")
        if on_fraction:
            on_fraction(1.0)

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
        subtitle_preset="bold",
        transcript=make_subtitle_transcript(),
    )

    assert rendered[0].file_name == "clip-01.mp4"
    subtitle_file = captured["subtitle_file"]
    assert isinstance(subtitle_file, Path)
    assert subtitle_file == job_dir / ".sub-01.ass"
    assert captured["subtitle_fonts_dir"] == DEFAULT_SUBTITLE_FONT_DIR
    ass = str(captured["ass"])
    assert "PlayResX: 1080" in ass
    assert "PlayResY: 1920" in ass
    assert "HALO" in ass
    assert "\\pos(540,1478)" in ass
    assert not subtitle_file.exists()
    assert list(job_dir.glob(".sub-*")) == []


def test_render_clips_subtitle_error_becomes_render_error_and_cleans(
    settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.errors import RenderError
    from clipze_worker.pipeline.subtitles import SubtitleError

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()

    def failing_subtitles(*args, destination, **kwargs):
        destination.write_text("partial", encoding="utf-8")
        raise SubtitleError("gagal menyusun cue")

    def fail_render_clip(*args, **kwargs):
        raise AssertionError("render_clip tidak boleh dipanggil saat subtitle gagal")

    monkeypatch.setattr(render, "write_clip_subtitles", failing_subtitles)
    monkeypatch.setattr(render, "render_clip", fail_render_clip)
    monkeypatch.setattr(render, "verify_rendered_clip", lambda *a, **k: None)
    monkeypatch.setattr(render, "create_thumbnail", lambda *a, **k: None)

    with pytest.raises(RenderError, match="subtitle"):
        render.render_clips(
            settings,
            make_source(source_path),
            [ClipCandidate(start=1.0, end=5.0, title="Klip", reason=None, score=8)],
            "9:16",
            job_dir,
            threading.Event(),
            StubProgress(),
            subtitle_preset="clean",
            transcript=make_subtitle_transcript(),
        )

    assert list(job_dir.glob(".sub-*")) == []


def test_render_clips_subtitles_end_before_poster_window(
    settings, tmp_path, monkeypatch
) -> None:
    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    (job_dir / "campaign-poster.png").write_bytes(b"poster")
    candidate = ClipCandidate(start=0.0, end=6.0, title="Klip", reason=None, score=8)
    campaign = make_campaign(posterFile="campaign-poster.png")
    captured: dict[str, object] = {}

    def fake_write_subtitles(*args, destination, **kwargs):
        captured.update(kwargs)
        captured["destination"] = destination
        destination.write_text("[Script Info]\n", encoding="utf-8")
        return destination

    def fake_render_clip(*args, subtitle_file=None, **kwargs):
        captured["subtitle_file"] = subtitle_file
        args[2].write_bytes(b"clip")

    monkeypatch.setattr(render, "write_clip_subtitles", fake_write_subtitles)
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
        subtitle_preset="bold",
        transcript=make_subtitle_transcript(),
        campaign=campaign,
    )

    assert captured["caption_end"] == pytest.approx(2.0)
    assert captured["clip_start"] == 0.0
    assert captured["clip_end"] == pytest.approx(6.0)
    assert captured["subtitle_file"] is not None
    assert not captured["destination"].exists()


def test_render_clips_skips_subtitles_for_short_clip_with_poster(
    settings, tmp_path, monkeypatch
) -> None:
    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    (job_dir / "campaign-poster.png").write_bytes(b"poster")
    candidate = ClipCandidate(start=0.0, end=4.0, title="Klip", reason=None, score=8)
    campaign = make_campaign(posterFile="campaign-poster.png")
    render_calls: list[dict[str, object]] = []

    def fail_write_subtitles(*args, **kwargs):
        raise AssertionError("subtitle tidak boleh dibuat saat poster menutup klip")

    def fake_render_clip(*args, **kwargs):
        render_calls.append(kwargs)
        args[2].write_bytes(b"clip")

    monkeypatch.setattr(render, "write_clip_subtitles", fail_write_subtitles)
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
        subtitle_preset="bold",
        transcript=make_subtitle_transcript(),
        campaign=campaign,
    )

    assert render_calls
    assert "subtitle_file" not in render_calls[0]
    assert list(job_dir.glob(".sub-*")) == []


@pytest.mark.parametrize("cta_timing", ["full", "end"])
def test_render_clips_subtitles_receive_cta_collision_metadata(
    cta_timing, settings, tmp_path, monkeypatch
) -> None:
    from clipze_worker.pipeline.overlays import OverlaySpec

    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    candidate = ClipCandidate(start=0.0, end=8.0, title="Klip", reason=None, score=8)
    campaign = make_campaign(ctaText="Cek bio", ctaTiming=cta_timing)
    captured: dict[str, object] = {}

    def fake_cta(text, width, height, destination, **kwargs):
        destination.write_bytes(b"cta")
        return OverlaySpec(path=destination, x=0, y=0, content_top=1300)

    def fake_write_subtitles(*args, destination, **kwargs):
        captured.update(kwargs)
        destination.write_text("[Script Info]\n", encoding="utf-8")
        return destination

    def fake_render_clip(*args, subtitle_file=None, **kwargs):
        args[2].write_bytes(b"clip")

    monkeypatch.setattr(render, "render_cta_png", fake_cta)
    monkeypatch.setattr(render, "write_clip_subtitles", fake_write_subtitles)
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
        subtitle_preset="bold",
        transcript=make_subtitle_transcript(),
        campaign=campaign,
    )

    assert captured["cta_active"] is True
    assert captured["cta_timing"] == cta_timing
    assert captured["cta_content_top"] == 1300


def test_render_clips_without_subtitles_keeps_render_call_unchanged(
    settings, tmp_path, monkeypatch
) -> None:
    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    calls: list[dict[str, object]] = []

    def fake_render_clip(*args, **kwargs):
        calls.append(kwargs)
        args[2].write_bytes(b"clip")

    def fail_write_subtitles(*args, **kwargs):
        raise AssertionError("subtitle tidak boleh dibuat untuk preset none")

    monkeypatch.setattr(render, "write_clip_subtitles", fail_write_subtitles)
    monkeypatch.setattr(render, "render_clip", fake_render_clip)
    monkeypatch.setattr(render, "verify_rendered_clip", lambda *a, **k: None)
    monkeypatch.setattr(render, "create_thumbnail", lambda *a, **k: None)

    render.render_clips(
        settings,
        make_source(source_path),
        [make_candidate()],
        "9:16",
        job_dir,
        threading.Event(),
        StubProgress(),
    )

    assert calls
    assert "subtitle_file" not in calls[0]
    assert "subtitle_fonts_dir" not in calls[0]
    assert list(job_dir.glob(".sub-*")) == []
