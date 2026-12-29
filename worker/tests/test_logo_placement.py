from __future__ import annotations

import threading
from pathlib import Path

import pytest

from clipze_worker.errors import Cancelled
from clipze_worker.pipeline import logo_placement
from clipze_worker.pipeline.faces import FaceBox
from clipze_worker.pipeline.logo_placement import (
    choose_logo_corner,
    detect_logo_corner,
    logo_box_geometry,
    logo_overlay_position,
    map_source_rect_to_canvas,
)
from clipze_worker.pipeline.reframe import (
    ClipFramingPlan,
    CropKeyframe,
    FramingShot,
    ShotKind,
)

CANCELLED = threading.Event()


def test_logo_geometry_and_overlay_positions() -> None:
    width, height, margin = logo_box_geometry(1080, 1920)

    assert (width, height, margin) == (173, 192, 43)
    assert logo_overlay_position("left", 1080) == (43, 43)
    assert logo_overlay_position("right", 1080) == (
        "main_w-overlay_w-43",
        43,
    )


def test_map_source_rect_to_canvas_pad_mode() -> None:
    mapped = map_source_rect_to_canvas(
        (100.0, 100.0, 200.0, 100.0),
        1.0,
        None,
        1080,
        1920,
        1920,
        1080,
    )

    assert mapped == pytest.approx((56.25, 712.5, 112.5, 56.25))


def test_map_source_rect_to_canvas_crop_interpolates_keyframes() -> None:
    framing: ClipFramingPlan = (
        FramingShot(
            start=1.0,
            end=5.0,
            kind=ShotKind.CROP,
            crop_width=960,
            crop_height=1080,
            keyframes=(
                CropKeyframe(at=0.0, x=0, y=0),
                CropKeyframe(at=2.0, x=480, y=0),
            ),
        ),
    )

    mapped = map_source_rect_to_canvas(
        (100.0, 200.0, 300.0, 400.0),
        2.0,
        framing,
        1080,
        1920,
        1920,
        1080,
    )

    assert mapped == pytest.approx(
        (-157.5, 200.0 * 1920 / 1080, 337.5, 400.0 * 1920 / 1080)
    )


def test_map_source_rect_to_canvas_blur_fill_mode_uses_contain() -> None:
    framing: ClipFramingPlan = (
        FramingShot(
            start=0.0,
            end=3.0,
            kind=ShotKind.BLUR_FILL,
            crop_width=0,
            crop_height=0,
            keyframes=(),
        ),
    )

    mapped = map_source_rect_to_canvas(
        (100.0, 100.0, 200.0, 100.0),
        1.0,
        framing,
        1080,
        1920,
        1920,
        1080,
    )

    assert mapped == pytest.approx((56.25, 712.5, 112.5, 56.25))


def test_map_source_rect_to_canvas_uses_last_shot_after_end() -> None:
    framing: ClipFramingPlan = (
        FramingShot(
            start=0.0,
            end=2.0,
            kind=ShotKind.CROP,
            crop_width=1080,
            crop_height=1920,
            keyframes=(CropKeyframe(at=0.0, x=0, y=0),),
        ),
    )

    mapped = map_source_rect_to_canvas(
        (10.0, 20.0, 30.0, 40.0), 5.0, framing, 1080, 1920, 1080, 1920
    )

    assert mapped == pytest.approx((10.0, 20.0, 30.0, 40.0))


def test_choose_logo_corner_avoids_face_on_left() -> None:
    face = FaceBox(x=50, y=50, width=80, height=80, score=0.9)

    assert choose_logo_corner([[face]], 1080, 1920) == "right"


def test_choose_logo_corner_avoids_face_on_right() -> None:
    face = FaceBox(x=900, y=60, width=80, height=80, score=0.9)

    assert choose_logo_corner([[face]], 1080, 1920) == "left"


def test_choose_logo_corner_picks_corner_with_fewer_hits() -> None:
    left_face = FaceBox(x=50, y=50, width=80, height=80, score=0.9)
    right_face = FaceBox(x=900, y=60, width=80, height=80, score=0.9)

    assert (
        choose_logo_corner([[left_face], [left_face], [right_face]], 1080, 1920)
        == "right"
    )
    assert (
        choose_logo_corner([[left_face], [right_face], [right_face]], 1080, 1920)
        == "left"
    )
    assert choose_logo_corner([[left_face], [right_face]], 1080, 1920) == "right"


def test_choose_logo_corner_defaults_to_right_without_faces() -> None:
    assert choose_logo_corner([], 1080, 1920) == "right"
    assert choose_logo_corner([[]], 1080, 1920) == "right"
    bottom_face = FaceBox(x=50, y=1600, width=200, height=200, score=0.9)
    assert choose_logo_corner([[bottom_face]], 1080, 1920) == "right"


def test_detect_logo_corner_falls_back_to_right_on_error(monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise RuntimeError("detector rusak")

    monkeypatch.setattr(logo_placement, "_detect_logo_corner", boom)

    assert (
        detect_logo_corner(
            object(),
            Path("source.mp4"),
            1920,
            1080,
            0.0,
            10.0,
            None,
            1080,
            1920,
            object(),
            CANCELLED,
        )
        == "right"
    )


def test_detect_logo_corner_propagates_cancelled(monkeypatch) -> None:
    def cancelled(*args, **kwargs):
        raise Cancelled()

    monkeypatch.setattr(logo_placement, "_detect_logo_corner", cancelled)

    with pytest.raises(Cancelled):
        detect_logo_corner(
            object(),
            Path("source.mp4"),
            1920,
            1080,
            0.0,
            10.0,
            None,
            1080,
            1920,
            object(),
            CANCELLED,
        )
