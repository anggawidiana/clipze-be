from __future__ import annotations

import json
import logging
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from ..config import Settings
from ..errors import (
    Cancelled,
    InvalidMediaError,
    ProcessingTimeoutError,
    RenderError,
)
from .overlays import (
    LOGO_MAX_HEIGHT_RATIO,
    LOGO_WIDTH_RATIO,
    OverlaySpec,
)
from .title_card import DEFAULT_TEMPLATE_FONT_PATH
from .types import MediaInfo

if TYPE_CHECKING:
    from .reframe import ClipFramingPlan

logger = logging.getLogger(__name__)

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PROCESS_POLL_SECONDS = 0.25
CLIP_AUDIO_FADE_IN_SECONDS = 0.03
CLIP_AUDIO_FADE_OUT_SECONDS = 0.05


class ProcessError(Exception):
    def __init__(self, command: list[str], returncode: int, output: str) -> None:
        self.command = command
        self.returncode = returncode
        self.output = output
        super().__init__(f"Perintah gagal dengan kode {returncode}: {command[0]}")


class ProcessTimeout(Exception):
    def __init__(self, command: list[str], timeout: float) -> None:
        self.command = command
        self.timeout = timeout
        super().__init__(f"Perintah melebihi batas waktu {timeout:.0f} detik.")


def _terminate(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return

    process.terminate()

    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=2)


def _parse_timestamp(value: str) -> int | None:
    parts = value.strip().split(":")

    if len(parts) != 3:
        return None

    try:
        hours, minutes, seconds = parts
        return int(
            (float(hours) * 3600 + float(minutes) * 60 + float(seconds)) * 1_000_000
        )
    except ValueError:
        return None


def _read_progress(path: Path, total_seconds: float) -> float | None:
    if total_seconds <= 0:
        return None

    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    microseconds: int | None = None

    for line in content.splitlines():
        key, _, raw = line.partition("=")

        if key in {"out_time_us", "out_time_ms"}:
            try:
                microseconds = int(raw)
            except ValueError:
                continue
        elif key == "out_time":
            microseconds = _parse_timestamp(raw)

    if microseconds is None:
        return None

    return max(0.0, min(1.0, microseconds / 1_000_000 / total_seconds))


def _run_process(
    args: list[str],
    cancel: threading.Event,
    *,
    timeout: float | None = None,
    progress_file: Path | None = None,
    total_seconds: float | None = None,
    on_fraction: Callable[[float], None] | None = None,
) -> str:
    with tempfile.TemporaryFile(mode="w+b") as log:
        try:
            process = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as error:
            raise ProcessError(args, -1, str(error)) from error

        started = time.monotonic()
        last_fraction = -1.0

        while True:
            try:
                returncode = process.wait(timeout=PROCESS_POLL_SECONDS)
                break
            except subprocess.TimeoutExpired:
                if cancel.is_set():
                    _terminate(process)
                    raise Cancelled() from None

                if timeout is not None and time.monotonic() - started > timeout:
                    _terminate(process)
                    raise ProcessTimeout(args, timeout) from None

                if (
                    progress_file is not None
                    and total_seconds is not None
                    and on_fraction is not None
                ):
                    fraction = _read_progress(progress_file, total_seconds)

                    if fraction is not None and fraction >= last_fraction + 0.02:
                        last_fraction = fraction
                        on_fraction(fraction)

        log.seek(0)
        output = log.read().decode("utf-8", errors="replace")

    if returncode != 0:
        raise ProcessError(args, returncode, output)

    if on_fraction is not None:
        on_fraction(1.0)

    return output


def probe_media(settings: Settings, path: Path, cancel: threading.Event) -> MediaInfo:
    args = [
        settings.ffprobe_path,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]

    try:
        output = _run_process(args, cancel, timeout=120)
    except ProcessError as error:
        logger.warning("ffprobe gagal untuk %s: %s", path, error.output[-2000:])
        raise InvalidMediaError() from error
    except ProcessTimeout as error:
        raise ProcessingTimeoutError() from error

    try:
        data = json.loads(output)
    except json.JSONDecodeError as error:
        raise InvalidMediaError() from error

    streams = data.get("streams")

    if not isinstance(streams, list):
        raise InvalidMediaError()

    video = next(
        (
            stream
            for stream in streams
            if stream.get("codec_type") == "video"
            and not stream.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    audio = next(
        (stream for stream in streams if stream.get("codec_type") == "audio"),
        None,
    )

    duration = _to_float(data.get("format", {}).get("duration"))

    if duration is None:
        durations = [_to_float(stream.get("duration")) for stream in streams]
        available = [value for value in durations if value is not None]
        duration = max(available) if available else None

    if duration is None or duration <= 0:
        raise InvalidMediaError()

    width = _to_int(video.get("width")) if video else None
    height = _to_int(video.get("height")) if video else None

    return MediaInfo(
        duration_seconds=duration,
        width=width,
        height=height,
        fps=_parse_rate(video.get("r_frame_rate")) if video else None,
        has_video=video is not None,
        has_audio=audio is not None,
        video_codec=_to_str(video.get("codec_name")) if video else None,
        audio_codec=_to_str(audio.get("codec_name")) if audio else None,
        pixel_format=_to_str(video.get("pix_fmt")) if video else None,
    )


def extract_audio(
    settings: Settings,
    source: Path,
    destination: Path,
    cancel: threading.Event,
) -> None:
    args = [
        settings.ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-nostdin",
        "-y",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(destination),
    ]

    try:
        _run_process(args, cancel, timeout=1800)
    except ProcessError as error:
        logger.warning(
            "Ekstraksi audio gagal untuk %s: %s", source, error.output[-2000:]
        )
        raise InvalidMediaError() from error
    except ProcessTimeout as error:
        raise ProcessingTimeoutError() from error


def _pad_video_filter(width: int, height: int) -> str:
    """Legacy letterbox filter: whole frame fitted and padded with black."""
    return (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease"
        f":force_divisible_by=2,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
        "setsar=1,format=yuv420p"
    )


def _overlay_input_filter(spec: OverlaySpec, width: int, height: int) -> str:
    if spec.fit == "fullscreen":
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
            "format=rgba"
        )

    if spec.fit == "logo":
        max_width = max(1, round(LOGO_WIDTH_RATIO * width))
        max_height = max(1, round(LOGO_MAX_HEIGHT_RATIO * height))
        return (
            f"scale={max_width}:{max_height}:"
            "force_original_aspect_ratio=decrease,format=rgba"
        )

    return "format=rgba"


def build_overlay_chain(
    base_label: str,
    overlays: Sequence[OverlaySpec],
    *,
    width: int = 1080,
    height: int = 1920,
    first_input_index: int = 1,
) -> tuple[str, str]:
    """Build overlay statements starting from `base_label`.

    Returns `(chain, final_label)`; `chain` is empty when there are no overlays.
    Overlay inputs use `first_input_index`, `first_input_index + 1`, ... in order.
    """

    if not overlays:
        return "", base_label

    parts: list[str] = []
    previous = base_label
    final_label = base_label

    for index, spec in enumerate(overlays):
        input_index = first_input_index + index
        overlay_label = f"ov{index}"
        output_label = f"vchain{index}"
        parts.append(
            f"[{input_index}:v]{_overlay_input_filter(spec, width, height)}"
            f"[{overlay_label}]"
        )
        statement = f"{previous}[{overlay_label}]overlay={spec.x}:{spec.y}"

        if spec.enable is not None:
            statement += f":enable='{spec.enable}'"

        statement += f"[{output_label}]"
        parts.append(statement)
        previous = f"[{output_label}]"
        final_label = previous

    return ";".join(parts), final_label


def _escape_filter_path(path: Path | str) -> str:
    value = Path(path).as_posix()
    value = value.replace("'", "'\\''")
    value = value.replace(":", "\\:")
    return f"'{value}'"


def build_subtitle_filter(
    subtitle_file: Path | str,
    *,
    fonts_dir: Path | str | None = None,
) -> str:
    """Build the libass `subtitles` filter expression for a clip."""

    options = [f"filename={_escape_filter_path(subtitle_file)}"]

    if fonts_dir is not None:
        options.append(f"fontsdir={_escape_filter_path(fonts_dir)}")

    options.append("charenc=UTF-8")
    return "subtitles=" + ":".join(options)


def render_clip(
    settings: Settings,
    source: Path,
    destination: Path,
    start_seconds: float,
    end_seconds: float,
    width: int,
    height: int,
    cancel: threading.Event,
    on_fraction: Callable[[float], None] | None = None,
    framing: ClipFramingPlan | None = None,
    overlay_image: Path | None = None,
    overlay_y: int = 0,
    overlays: Sequence[OverlaySpec] = (),
    subtitle_file: Path | None = None,
    subtitle_fonts_dir: Path | None = None,
) -> None:
    duration = max(0.1, end_seconds - start_seconds)
    progress_file = destination.with_suffix(".progress")
    progress_file.unlink(missing_ok=True)
    overlay_specs = list(overlays)

    if not overlay_specs and overlay_image is not None:
        overlay_specs = [OverlaySpec(path=overlay_image, x=0, y=max(0, int(overlay_y)))]

    overlay_input_args: list[str] = []

    for spec in overlay_specs:
        overlay_input_args.extend(["-i", str(spec.path)])

    subtitle_filter: str | None = None

    if subtitle_file is not None:
        fonts_dir = (
            subtitle_fonts_dir
            if subtitle_fonts_dir is not None
            else DEFAULT_TEMPLATE_FONT_PATH.parent
        )
        subtitle_filter = build_subtitle_filter(subtitle_file, fonts_dir=fonts_dir)

    video_input_args: list[str]

    if framing is None and not overlay_specs and subtitle_filter is None:
        video_input_args = [
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-sn",
            "-dn",
            "-vf",
            _pad_video_filter(width, height),
        ]
    else:
        parts: list[str] = []

        if framing is None:
            parts.append(f"[0:v]{_pad_video_filter(width, height)}[vbase]")
            base_label = "[vbase]"
        else:
            from .reframe import build_filter_complex

            parts.append(build_filter_complex(framing, width, height))
            base_label = "[vout]"

        if subtitle_filter is not None:
            parts.append(f"{base_label}{subtitle_filter}[vsub]")
            base_label = "[vsub]"

        if overlay_specs:
            chain, output_label = build_overlay_chain(
                base_label, overlay_specs, width=width, height=height
            )
            parts.append(chain)
        else:
            output_label = base_label

        video_input_args = [
            "-filter_complex",
            ";".join(parts),
            "-map",
            output_label,
            "-map",
            "0:a:0",
            "-sn",
            "-dn",
        ]

    args = [
        settings.ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-nostdin",
        "-y",
        "-ss",
        f"{max(0.0, start_seconds):.3f}",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(source),
        *overlay_input_args,
        *video_input_args,
        "-af",
        (
            "loudnorm=I=-16:TP=-1.5:LRA=11,"
            f"afade=t=in:st=0:d={CLIP_AUDIO_FADE_IN_SECONDS:.2f},"
            f"afade=t=out:st="
            f"{max(0.0, duration - CLIP_AUDIO_FADE_OUT_SECONDS):.3f}:"
            f"d={CLIP_AUDIO_FADE_OUT_SECONDS:.2f},"
            "aresample=48000"
        ),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "21",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ac",
        "2",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        "-progress",
        str(progress_file),
        "-nostats",
        str(destination),
    ]

    try:
        _run_process(
            args,
            cancel,
            timeout=1800,
            progress_file=progress_file,
            total_seconds=duration,
            on_fraction=on_fraction,
        )
    except ProcessError as error:
        logger.warning(
            "Render klip gagal untuk %s: %s", destination, error.output[-4000:]
        )
        raise RenderError() from error
    except ProcessTimeout as error:
        raise ProcessingTimeoutError() from error
    finally:
        progress_file.unlink(missing_ok=True)


def create_thumbnail(
    settings: Settings,
    clip: Path,
    destination: Path,
    at_seconds: float,
    cancel: threading.Event,
) -> None:
    args = [
        settings.ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-nostdin",
        "-y",
        "-ss",
        f"{max(0.0, at_seconds):.3f}",
        "-i",
        str(clip),
        "-frames:v",
        "1",
        "-q:v",
        "2",
        str(destination),
    ]

    try:
        _run_process(args, cancel, timeout=120)
    except ProcessError as error:
        logger.warning("Pembuatan thumbnail gagal: %s", error.output[-2000:])
        raise RenderError() from error
    except ProcessTimeout as error:
        raise ProcessingTimeoutError() from error


def create_source_thumbnail(
    settings: Settings,
    source: Path,
    destination: Path,
    at_seconds: float,
    cancel: threading.Event,
) -> bool:
    """Extracts a small JPEG frame from the source video; never raises."""

    args = [
        settings.ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-nostdin",
        "-y",
        "-ss",
        f"{max(0.0, at_seconds):.3f}",
        "-i",
        str(source),
        "-frames:v",
        "1",
        "-vf",
        "scale=640:-2",
        "-q:v",
        "3",
        str(destination),
    ]

    try:
        _run_process(args, cancel, timeout=120)
    except (ProcessError, ProcessingTimeoutError) as error:
        logger.warning("Pembuatan thumbnail sumber gagal: %s", error)
        destination.unlink(missing_ok=True)
        return False

    return destination.is_file() and destination.stat().st_size > 0


def verify_rendered_clip(
    settings: Settings,
    path: Path,
    width: int,
    height: int,
    expected_duration: float,
    cancel: threading.Event,
) -> MediaInfo:
    info = probe_media(settings, path, cancel)

    if not info.has_video or not info.has_audio:
        raise RenderError()

    if (info.video_codec or "").lower() != "h264":
        raise RenderError()

    if (info.audio_codec or "").lower() != "aac":
        raise RenderError()

    if (info.pixel_format or "").lower() != "yuv420p":
        raise RenderError()

    if (info.width, info.height) != (width, height):
        raise RenderError()

    if abs(info.duration_seconds - expected_duration) > 1.0:
        raise RenderError()

    return info


def _to_float(value: object) -> float | None:
    if value is None:
        return None

    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _to_int(value: object) -> int | None:
    if value is None:
        return None

    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _to_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _parse_rate(value: object) -> float | None:
    if not isinstance(value, str) or not value:
        return None

    numerator, _, denominator = value.partition("/")

    try:
        top = float(numerator)
        bottom = float(denominator) if denominator else 1.0
    except ValueError:
        return None

    if bottom == 0:
        return None

    return top / bottom
