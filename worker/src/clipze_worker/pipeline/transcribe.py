from __future__ import annotations

import json
import threading
from pathlib import Path

from ..config import Settings
from ..errors import Cancelled, NoSpeechError
from ..progress import ProgressReporter
from .adapters import Transcriber
from .media import extract_audio
from .types import SourceInfo, Transcript


def transcribe_source(
    settings: Settings,
    source: SourceInfo,
    job_dir: Path,
    language: str | None,
    transcriber: Transcriber,
    cancel: threading.Event,
    progress: ProgressReporter,
) -> Transcript:
    progress.report("transcribe", 0.0)
    audio_path = job_dir / "audio.wav"

    try:
        extract_audio(settings, source.path, audio_path, cancel)

        if cancel.is_set():
            raise Cancelled()

        progress.report("transcribe", 0.1)
        transcript = transcriber.transcribe(
            audio_path,
            language,
            source.duration_seconds,
            cancel,
            lambda fraction: progress.report(
                "transcribe", 0.1 + 0.85 * min(1.0, max(0.0, fraction))
            ),
        )

        if not transcript.segments:
            raise NoSpeechError()

        _write_transcript(job_dir / "transcript.json", transcript)
        progress.report("transcribe", 1.0)
        return transcript
    finally:
        audio_path.unlink(missing_ok=True)


def _write_transcript(path: Path, transcript: Transcript) -> None:
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(transcript.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary.replace(path)
