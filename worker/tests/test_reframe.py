from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pytest

from clipze_worker.errors import Cancelled
from clipze_worker.pipeline import reframe
from clipze_worker.pipeline.faces import (
    FaceBox,
    NullFaceDetector,
    YuNetFaceDetector,
)
from clipze_worker.pipeline.reframe import (
    MAX_KEYFRAMES,
    CropKeyframe,
    FramingShot,
    SampledFaces,
    ShotKind,
    build_blur_fill_plan,
    build_filter_complex,
    compute_base_crop,
    parse_scene_times,
    plan_clip_framing,
    plan_shot,
)


def face(x: float, y: float, w: float = 100, h: float = 100) -> FaceBox:
    return FaceBox(x=x, y=y, width=w, height=h, score=0.9)


def sample(at: float, *faces: FaceBox) -> SampledFaces:
    return SampledFaces(at=at, faces=faces)


@pytest.mark.parametrize(
    ("src_w", "src_h", "target_w", "target_h", "expected"),
    [
        (1920, 1080, 1080, 1920, (606, 1080)),
        (1920, 1080, 1080, 1080, (1080, 1080)),
        (1920, 1080, 1920, 1080, (1920, 1080)),
        (640, 480, 1080, 1920, (270, 480)),
        (640, 480, 1920, 1080, (640, 360)),
        (1080, 1920, 1080, 1920, (1080, 1920)),
        (1080, 1920, 1920, 1080, (1080, 606)),
    ],
)
def test_compute_base_crop(
    src_w: int,
    src_h: int,
    target_w: int,
    target_h: int,
    expected: tuple[int, int],
) -> None:
    width, height = compute_base_crop(src_w, src_h, target_w, target_h)
    assert (width, height) == expected
    assert width % 2 == 0
    assert height % 2 == 0
    assert width <= src_w
    assert height <= src_h


@pytest.mark.parametrize(
    ("src_w", "src_h", "target_w", "target_h"),
    [(0, 1080, 1080, 1920), (1920, 0, 1080, 1920), (1920, 1080, 0, 1920)],
)
def test_compute_base_crop_rejects_non_positive_dimensions(
    src_w: int, src_h: int, target_w: int, target_h: int
) -> None:
    with pytest.raises(ValueError):
        compute_base_crop(src_w, src_h, target_w, target_h)


def test_plan_shot_without_faces_uses_blur_fill() -> None:
    shot = plan_shot(
        (sample(0.0), sample(0.5)),
        shot_start=0.0,
        shot_end=1.0,
        base_w=606,
        base_h=1080,
        src_w=1920,
        src_h=1080,
    )

    assert shot.kind == ShotKind.BLUR_FILL
    assert shot.keyframes == ()
    assert (shot.start, shot.end) == (0.0, 1.0)


def test_plan_shot_ignores_faces_below_minimum_height() -> None:
    shot = plan_shot(
        (sample(0.0, face(900, 500, 20, 20)),),
        shot_start=0.0,
        shot_end=1.0,
        base_w=606,
        base_h=1080,
        src_w=1920,
        src_h=1080,
    )

    assert shot.kind == ShotKind.BLUR_FILL


def test_plan_shot_with_close_faces_uses_static_group_crop() -> None:
    close_faces = (face(800, 400), face(940, 400))

    shot = plan_shot(
        (sample(0.0, *close_faces), sample(1.0, *close_faces)),
        shot_start=0.0,
        shot_end=2.0,
        base_w=606,
        base_h=1080,
        src_w=1920,
        src_h=1080,
    )

    assert shot.kind == ShotKind.CROP
    assert (shot.crop_width, shot.crop_height) == (606, 1080)
    assert len(shot.keyframes) == 1
    keyframe = shot.keyframes[0]
    assert keyframe.at == 0.0
    assert keyframe.x % 2 == 0
    assert keyframe.y % 2 == 0
    # Expanded faces span x 780..1180 and y 380..520.
    assert keyframe.x <= 780
    assert keyframe.x + shot.crop_width >= 1180
    assert keyframe.y <= 380
    assert keyframe.y + shot.crop_height >= 520


def test_plan_shot_with_faces_too_far_apart_uses_blur_fill() -> None:
    shot = plan_shot(
        (sample(0.0, face(100, 400), face(1600, 400)),),
        shot_start=0.0,
        shot_end=1.0,
        base_w=606,
        base_h=1080,
        src_w=1920,
        src_h=1080,
    )

    assert shot.kind == ShotKind.BLUR_FILL


def test_plan_shot_tracks_single_moving_subject() -> None:
    samples = tuple(
        sample(index * 0.5, face(100 + index * 300, 490)) for index in range(5)
    )

    shot = plan_shot(
        samples,
        shot_start=0.0,
        shot_end=2.5,
        base_w=606,
        base_h=1080,
        src_w=1920,
        src_h=1080,
    )

    assert shot.kind == ShotKind.CROP
    assert len(shot.keyframes) >= 2
    assert shot.keyframes[0].at == 0.0
    assert shot.keyframes[-1].x > shot.keyframes[0].x

    for keyframe in shot.keyframes:
        assert keyframe.x % 2 == 0
        assert keyframe.y % 2 == 0
        assert 0 <= keyframe.x <= 1920 - 606
        assert 0 <= keyframe.y <= 1080 - 1080


def test_plan_shot_dead_zone_holds_small_jitter() -> None:
    samples = [sample(0.0, face(490, 100))]
    samples.extend(sample(index * 0.1, face(490, 1200)) for index in range(1, 40))

    shot = plan_shot(
        tuple(samples),
        shot_start=0.0,
        shot_end=4.0,
        base_w=1080,
        base_h=1080,
        src_w=1080,
        src_h=1920,
    )

    assert shot.kind == ShotKind.CROP
    stable = shot.keyframes[-1]

    perturbed = [
        *samples,
        sample(4.0, face(490, 1202)),
        sample(4.1, face(490, 1201)),
        sample(4.2, face(490, 1200)),
    ]
    jittered = plan_shot(
        tuple(perturbed),
        shot_start=0.0,
        shot_end=4.3,
        base_w=1080,
        base_h=1080,
        src_w=1080,
        src_h=1920,
    )

    assert jittered.kind == ShotKind.CROP
    assert jittered.keyframes[-1] == stable
    assert len(jittered.keyframes) == len(shot.keyframes)


def test_plan_shot_caps_keyframes() -> None:
    samples = tuple(
        sample(index * 0.1, face(490, 100 if index % 2 == 0 else 1500))
        for index in range(200)
    )

    shot = plan_shot(
        samples,
        shot_start=0.0,
        shot_end=20.0,
        base_w=1080,
        base_h=1080,
        src_w=1080,
        src_h=1920,
    )

    assert shot.kind == ShotKind.CROP
    assert 2 <= len(shot.keyframes) <= MAX_KEYFRAMES
    assert shot.keyframes[0].at == 0.0


def test_build_filter_complex_static_crop() -> None:
    shot = FramingShot(
        start=0.0,
        end=2.0,
        kind=ShotKind.CROP,
        crop_width=606,
        crop_height=1080,
        keyframes=(CropKeyframe(at=0.0, x=100, y=0),),
    )

    graph = build_filter_complex((shot,), 1080, 1920)

    assert graph == (
        "[0:v]crop=606:1080:100:0,"
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,setsar=1,format=yuv420p[vout]"
    )


def test_build_filter_complex_tracked_crop_uses_t_expression() -> None:
    shot = FramingShot(
        start=0.0,
        end=2.0,
        kind=ShotKind.CROP,
        crop_width=606,
        crop_height=1080,
        keyframes=(
            CropKeyframe(at=0.0, x=100, y=0),
            CropKeyframe(at=1.0, x=300, y=0),
        ),
    )

    graph = build_filter_complex((shot,), 1080, 1920)

    assert "crop=606:1080:x='" in graph
    assert ":y='0'" in graph
    assert "if(lt(t,1.000)" in graph
    assert "100+(300-(100))*(t-0.000)/1.000" in graph
    assert graph.endswith("format=yuv420p[vout]")


def test_build_filter_complex_blur_fill() -> None:
    shot = FramingShot(
        start=0.0,
        end=2.0,
        kind=ShotKind.BLUR_FILL,
        crop_width=606,
        crop_height=1080,
    )

    graph = build_filter_complex((shot,), 1080, 1920)

    assert graph.startswith("[0:v]split=2[bg0][fg0];")
    assert "boxblur=10:2" in graph
    assert "scale=270:480" in graph
    assert "overlay=(W-w)/2:(H-h)/2" in graph
    assert graph.endswith("format=yuv420p[vout]")
    assert "trim=" not in graph


def test_build_blur_fill_plan_covers_entire_clip_without_zoom() -> None:
    plan = build_blur_fill_plan(2.5)

    assert len(plan) == 1
    shot = plan[0]
    assert (shot.start, shot.end, shot.kind) == (0.0, 2.5, ShotKind.BLUR_FILL)

    graph = build_filter_complex(plan, 1080, 1920)

    assert "scale=1080:1920:force_original_aspect_ratio=decrease" in graph
    assert "scale=1080:1920:force_original_aspect_ratio=increase" in graph
    assert "trim=" not in graph
    assert graph.endswith("format=yuv420p[vout]")
    assert build_blur_fill_plan(0.0) == ()


def test_build_filter_complex_multi_shot_trims_and_concats() -> None:
    crop = FramingShot(
        start=0.0,
        end=1.0,
        kind=ShotKind.CROP,
        crop_width=606,
        crop_height=1080,
        keyframes=(CropKeyframe(at=0.0, x=10, y=0),),
    )
    blur = FramingShot(
        start=1.0,
        end=2.5,
        kind=ShotKind.BLUR_FILL,
        crop_width=606,
        crop_height=1080,
    )

    graph = build_filter_complex((crop, blur), 1080, 1920)

    statements = graph.split(";")
    assert statements[0] == "[0:v]split=2[s0][s1]"
    assert statements[1].startswith(
        "[s0]trim=start=0.000:end=1.000,setpts=PTS-STARTPTS,"
    )
    assert statements[1].endswith("[o0]")
    assert any(
        statement.startswith(
            "[s1]trim=start=1.000:end=2.500,setpts=PTS-STARTPTS,split=2"
        )
        for statement in statements
    )
    assert graph.endswith("[o0][o1]concat=n=2:v=1:a=0[vout]")


def test_parse_scene_times_builds_contiguous_shots() -> None:
    output = (
        "[Parsed_metadata_1 @ 000001] frame:0    pts:20480   pts_time:2\n"
        "[Parsed_metadata_1 @ 000001] frame:0    pts:40960   pts_time:4\n"
    )

    assert parse_scene_times(output, 6.0) == [
        (0.0, 2.0),
        (2.0, 4.0),
        (4.0, 6.0),
    ]


def test_parse_scene_times_merges_short_shots() -> None:
    output = "pts_time:0.2\npts_time:2.0\npts_time:5.8\npts_time:9.0\n"

    assert parse_scene_times(output, 6.0) == [
        (0.0, 2.0),
        (2.0, 6.0),
    ]


def test_parse_scene_times_returns_single_shot_without_cuts() -> None:
    assert parse_scene_times("", 3.5) == [(0.0, 3.5)]
    assert parse_scene_times("", 0.0) == []


def test_plan_clip_framing_passes_cancelled_through(settings, monkeypatch) -> None:
    def raise_cancelled(*args, **kwargs):
        raise Cancelled()

    monkeypatch.setattr(reframe, "detect_shots", raise_cancelled)

    with pytest.raises(Cancelled):
        plan_clip_framing(
            settings,
            Path("source.mp4"),
            1920,
            1080,
            0.0,
            2.0,
            (1080, 1920),
            NullFaceDetector(),
            threading.Event(),
        )


def test_plan_clip_framing_returns_none_on_unexpected_error(
    settings, monkeypatch
) -> None:
    def raise_error(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(reframe, "detect_shots", raise_error)

    assert (
        plan_clip_framing(
            settings,
            Path("source.mp4"),
            1920,
            1080,
            0.0,
            2.0,
            (1080, 1920),
            NullFaceDetector(),
            threading.Event(),
        )
        is None
    )


def test_plan_clip_framing_short_circuits_matching_aspect(
    settings, monkeypatch
) -> None:
    def fail_if_called(*args, **kwargs):
        raise AssertionError("detect_shots tidak boleh dipanggil")

    monkeypatch.setattr(reframe, "detect_shots", fail_if_called)

    plan = plan_clip_framing(
        settings,
        Path("source.mp4"),
        1920,
        1080,
        0.0,
        2.0,
        (1920, 1080),
        NullFaceDetector(),
        threading.Event(),
    )

    assert plan == (
        FramingShot(
            start=0.0,
            end=2.0,
            kind=ShotKind.CROP,
            crop_width=1920,
            crop_height=1080,
            keyframes=(CropKeyframe(at=0.0, x=0, y=0),),
        ),
    )


def test_plan_clip_framing_reports_progress_per_shot(settings, monkeypatch) -> None:
    monkeypatch.setattr(
        reframe,
        "detect_shots",
        lambda *args, **kwargs: [(0.0, 1.0), (1.0, 2.0)],
    )
    monkeypatch.setattr(
        reframe,
        "_sample_shot_faces",
        lambda settings, source, clip_start, shot_start, shot_end, *rest: (
            sample(shot_start, face(800, 400), face(940, 400)),
        ),
    )
    fractions: list[float] = []

    plan = reframe._plan_clip_framing(
        settings,
        Path("source.mp4"),
        1920,
        1080,
        10.0,
        12.0,
        (1080, 1920),
        NullFaceDetector(),
        threading.Event(),
        fractions.append,
    )

    assert plan is not None
    assert [shot.kind for shot in plan] == [ShotKind.CROP, ShotKind.CROP]
    assert [(shot.start, shot.end) for shot in plan] == [(0.0, 1.0), (1.0, 2.0)]
    assert fractions == [0.5, 1.0]


def test_yunet_detector_without_model_returns_no_faces(tmp_path: Path) -> None:
    detector = YuNetFaceDetector(tmp_path / "missing.onnx")

    assert detector.detect(np.zeros((32, 32, 3), dtype=np.uint8)) == []
