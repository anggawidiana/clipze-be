from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class MediaInfo:
    duration_seconds: float
    width: int | None
    height: int | None
    fps: float | None
    has_video: bool
    has_audio: bool
    video_codec: str | None
    audio_codec: str | None
    pixel_format: str | None


@dataclass(frozen=True)
class SourceInfo:
    path: Path
    duration_seconds: float
    width: int | None
    height: int | None
    fps: float | None


@dataclass(frozen=True)
class SourceMetadata:
    title: str | None
    thumbnail_url: str | None


@dataclass(frozen=True)
class TranscriptWord:
    start: float
    end: float
    word: str


@dataclass(frozen=True)
class TranscriptSegment:
    id: int
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Transcript:
    language: str | None
    duration: float
    segments: tuple[TranscriptSegment, ...]
    words: tuple[TranscriptWord, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "duration": self.duration,
            "segments": [
                {
                    "id": segment.id,
                    "start": segment.start,
                    "end": segment.end,
                    "text": segment.text,
                }
                for segment in self.segments
            ],
            "words": [
                {"start": word.start, "end": word.end, "word": word.word}
                for word in self.words
            ],
        }


@dataclass(frozen=True)
class ClipCandidate:
    start: float
    end: float
    title: str
    reason: str | None
    score: int
    hook_title: str | None = None
    caption: str | None = None
    hashtags: tuple[str, ...] = ()

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class RenderedClip:
    order: int
    start: float
    end: float
    title: str
    reason: str | None
    score: int
    file_name: str
    path: Path
    caption: str | None = None
    hashtags: tuple[str, ...] = ()

    @property
    def duration(self) -> float:
        return self.end - self.start
