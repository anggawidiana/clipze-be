from __future__ import annotations

import threading
from pathlib import Path

from clipze_worker.pipeline import media
from clipze_worker.pipeline.media import (
    build_overlay_chain,
    build_subtitle_filter,
    render_clip,
)
from clipze_worker.pipeline.overlays import OverlaySpec


def test_build_overlay_chain_returns_empty_without_overlays() -> None:
    assert build_overlay_chain("[vout]", []) == ("", "[vout]")


def test_build_overlay_chain_orders_inputs_labels_and_filters() -> None:
    overlays = [
        OverlaySpec(
            path=Path("banner.png"),
            x=0,
            y=230,
            enable="lt(t,3.000)",
            fit="native",
        ),
        OverlaySpec(
            path=Path("logo.png"),
            x="main_w-overlay_w-43",
            y=43,
            fit="logo",
        ),
        OverlaySpec(
            path=Path("poster.png"),
            x=0,
            y=0,
            enable="gte(t,2.000)",
            fit="fullscreen",
        ),
    ]

    chain, final_label = build_overlay_chain("[vbase]", overlays)

    assert final_label == "[vchain2]"
    assert chain == (
        "[1:v]format=rgba[ov0];"
        "[vbase][ov0]overlay=0:230:enable='lt(t,3.000)'[vchain0];"
        "[2:v]scale=173:192:force_original_aspect_ratio=decrease,format=rgba[ov1];"
        "[vchain0][ov1]overlay=main_w-overlay_w-43:43[vchain1];"
        "[3:v]scale=1080:1920:force_original_aspect_ratio=decrease,"
        "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black,format=rgba[ov2];"
        "[vchain1][ov2]overlay=0:0:enable='gte(t,2.000)'[vchain2]"
    )


def test_build_overlay_chain_omits_enable_when_not_set() -> None:
    chain, final_label = build_overlay_chain(
        "[vout]", [OverlaySpec(path=Path("logo.png"), x=43, y=43, fit="logo")]
    )

    assert final_label == "[vchain0]"
    assert "enable=" not in chain
    assert chain.startswith("[1:v]")
    assert chain.endswith("[vout][ov0]overlay=43:43[vchain0]")


def test_build_overlay_chain_respects_custom_input_index() -> None:
    chain, _ = build_overlay_chain(
        "[vbase]",
        [OverlaySpec(path=Path("a.png"), x=0, y=0)],
        first_input_index=3,
    )

    assert chain.startswith("[3:v]format=rgba[ov0]")


def test_render_clip_keeps_legacy_single_filter_path_without_overlays(
    settings, tmp_path: Path, monkeypatch
) -> None:
    captured: list[list[str]] = []
    monkeypatch.setattr(
        media, "_run_process", lambda args, cancel, **kwargs: captured.append(args)
    )

    render_clip(
        settings,
        Path("source.mp4"),
        tmp_path / "clip.mp4",
        0.0,
        3.0,
        1080,
        1920,
        threading.Event(),
    )

    args = captured[0]
    assert "-vf" in args
    assert "-filter_complex" not in args
    assert args.count("-i") == 1


def test_render_clip_applies_audio_fades(settings, tmp_path: Path, monkeypatch) -> None:
    captured: list[list[str]] = []
    monkeypatch.setattr(
        media, "_run_process", lambda args, cancel, **kwargs: captured.append(args)
    )

    render_clip(
        settings,
        Path("source.mp4"),
        tmp_path / "clip.mp4",
        0.0,
        3.0,
        1080,
        1920,
        threading.Event(),
    )

    args = captured[0]
    audio_filter = args[args.index("-af") + 1]
    assert audio_filter == (
        "loudnorm=I=-16:TP=-1.5:LRA=11,"
        "afade=t=in:st=0:d=0.03,"
        "afade=t=out:st=2.950:d=0.05,"
        "aresample=48000"
    )


def test_render_clip_adds_overlay_inputs_and_filter_complex(
    settings, tmp_path: Path, monkeypatch
) -> None:
    captured: list[list[str]] = []
    monkeypatch.setattr(
        media, "_run_process", lambda args, cancel, **kwargs: captured.append(args)
    )
    overlays = [
        OverlaySpec(path=tmp_path / "banner.png", x=0, y=230, enable="lt(t,3.000)"),
        OverlaySpec(path=tmp_path / "poster.png", x=0, y=0, fit="fullscreen"),
    ]

    render_clip(
        settings,
        Path("source.mp4"),
        tmp_path / "clip.mp4",
        0.0,
        3.0,
        1080,
        1920,
        threading.Event(),
        overlays=overlays,
    )

    args = captured[0]
    assert "-filter_complex" in args
    graph = args[args.index("-filter_complex") + 1]
    assert "[0:v]" in graph
    assert "[vbase]" in graph
    assert "overlay=0:230:enable='lt(t,3.000)'" in graph
    assert "pad=1080:1920" in graph
    assert args[args.index("-map") + 1] == "[vchain1]"
    assert args.count("-i") == 3
    assert str(tmp_path / "banner.png") in args
    assert str(tmp_path / "poster.png") in args
    assert "shortest" not in args


def test_build_subtitle_filter_escapes_paths_and_includes_fonts_dir() -> None:
    subtitle = build_subtitle_filter(
        Path("C:/tmp/job dir/.sub-01.ass"),
        fonts_dir=Path("C:/tmp/font dir"),
    )

    assert subtitle == (
        "subtitles=filename='C\\:/tmp/job dir/.sub-01.ass':"
        "fontsdir='C\\:/tmp/font dir':charenc=UTF-8"
    )

    without_fonts = build_subtitle_filter(Path("sub.ass"))
    assert without_fonts == "subtitles=filename='sub.ass':charenc=UTF-8"


def test_render_clip_burns_subtitles_before_overlays(
    settings, tmp_path: Path, monkeypatch
) -> None:
    captured: list[list[str]] = []
    monkeypatch.setattr(
        media, "_run_process", lambda args, cancel, **kwargs: captured.append(args)
    )
    overlay = OverlaySpec(path=tmp_path / "poster.png", x=0, y=0, fit="fullscreen")
    subtitle_path = tmp_path / ".sub-01.ass"
    fonts_dir = tmp_path / "fonts"

    render_clip(
        settings,
        Path("source.mp4"),
        tmp_path / "clip.mp4",
        0.0,
        3.0,
        1080,
        1920,
        threading.Event(),
        overlays=[overlay],
        subtitle_file=subtitle_path,
        subtitle_fonts_dir=fonts_dir,
    )

    args = captured[0]
    assert "-vf" not in args
    assert "-filter_complex" in args
    graph = args[args.index("-filter_complex") + 1]
    assert graph.startswith("[0:v]scale=1080:1920")
    assert ",pad=1080:1920:" in graph
    assert "[vbase]" in graph
    subtitle_index = graph.index("subtitles=filename=")
    overlay_index = graph.index("overlay=0:0")
    assert subtitle_index < overlay_index
    assert "[vbase]subtitles=" in graph
    assert "fontsdir=" in graph
    assert "charenc=UTF-8[vsub]" in graph
    assert "[vsub][ov0]overlay=0:0[vchain0]" in graph
    assert args[args.index("-map") + 1] == "[vchain0]"
    assert args.count("-i") == 2


def test_render_clip_with_subtitles_only_uses_filter_complex(
    settings, tmp_path: Path, monkeypatch
) -> None:
    captured: list[list[str]] = []
    monkeypatch.setattr(
        media, "_run_process", lambda args, cancel, **kwargs: captured.append(args)
    )

    render_clip(
        settings,
        Path("source.mp4"),
        tmp_path / "clip.mp4",
        0.0,
        3.0,
        1080,
        1920,
        threading.Event(),
        subtitle_file=tmp_path / ".sub-01.ass",
    )

    args = captured[0]
    graph = args[args.index("-filter_complex") + 1]
    assert graph.startswith("[0:v]scale=1080:1920")
    assert ",pad=1080:1920:" in graph
    assert "[vbase]subtitles=" in graph
    assert "; [vsub]" not in graph
    assert graph.endswith("[vsub]")
    assert "subtitles=filename=" in graph
    assert "fontsdir=" in graph
    assert args[args.index("-map") + 1] == "[vsub]"
    assert args.count("-i") == 1
