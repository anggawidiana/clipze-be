from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from .types import Transcript, TranscriptSegment, TranscriptWord

DEFAULT_MAX_UNIT_SECONDS = 15.0
DEFAULT_PAUSE_BOUNDARY_SECONDS = 0.6
MIN_PAUSE_BOUNDARY_SECONDS = 1.5

_TERMINAL_RE = re.compile(r"[.!?\u2026]+[\"'\u201d\u2019)\]]*$")
_ATTACH_TO_PREVIOUS = ".,!?;:%)]}-–—…"
_JOIN_AFTER = ("-", "–", "—")
_TRIM_CHARS = ".,!?;:\"'()[]{}…-–—"

CONTINUATION_STARTERS = frozenset(
    {
        "dan",
        "atau",
        "tapi",
        "tetapi",
        "namun",
        "karena",
        "yang",
        "bahwa",
        "kalau",
        "kalo",
        "jadi",
        "terus",
        "dimana",
        "untuk",
        "sehingga",
        "meskipun",
        "walaupun",
        "serta",
        "lalu",
        "kemudian",
        "makanya",
        "sedangkan",
        "melainkan",
        "seperti",
        "bagi",
        "buat",
        "dengan",
        "di",
        "ke",
        "dari",
        "pada",
        "dalam",
        "oleh",
        "sama",
        "kayak",
    }
)

DANGLING_ENDINGS = frozenset(
    {
        "dan",
        "atau",
        "tapi",
        "tetapi",
        "namun",
        "karena",
        "yang",
        "bahwa",
        "kalau",
        "kalo",
        "jadi",
        "terus",
        "dimana",
        "untuk",
        "sehingga",
        "meskipun",
        "walaupun",
        "serta",
        "lalu",
        "kemudian",
        "adalah",
        "merupakan",
        "yaitu",
        "yakni",
        "dengan",
        "di",
        "ke",
        "dari",
        "pada",
        "dalam",
        "oleh",
        "seperti",
        "bagi",
        "buat",
        "sama",
        "kayak",
    }
)


@dataclass(frozen=True)
class TranscriptUnit:
    id: int
    start: float
    end: float
    text: str
    starts_sentence: bool
    ends_sentence: bool


@dataclass(frozen=True)
class _RawUnit:
    start: float
    end: float
    tokens: tuple[str, ...]
    reason: str


def format_unit(unit: TranscriptUnit) -> str:
    return f"[{unit.id}] ({unit.start:.2f}-{unit.end:.2f}) {unit.text}"


def build_transcript_units(
    transcript: Transcript,
    *,
    max_unit_seconds: float = DEFAULT_MAX_UNIT_SECONDS,
    pause_boundary_seconds: float = DEFAULT_PAUSE_BOUNDARY_SECONDS,
) -> tuple[TranscriptUnit, ...]:
    words = [word for word in transcript.words if word.word.strip()]

    if not words:
        return _units_from_segments(transcript.segments)

    raw_units: list[_RawUnit] = []
    current: list[TranscriptWord] = []

    for word in words:
        if current:
            previous = current[-1]
            gap = word.start - previous.end
            reason: str | None = None

            if _has_terminal(previous.word):
                reason = "terminal"
            elif gap >= pause_boundary_seconds:
                reason = "pause"
            elif word.end - current[0].start > max_unit_seconds:
                reason = "length"

            if reason is not None:
                raw_units.append(_make_raw_unit(current, reason))
                current = []

        current.append(word)

    if current:
        raw_units.append(_make_raw_unit(current, "end"))

    return _finalize_units(raw_units)


def build_unit_chunks(
    units: Sequence[TranscriptUnit],
    max_chars: int,
    *,
    overlap_seconds: float = 60.0,
    max_overlap_units: int = 12,
) -> list[list[TranscriptUnit]]:
    chunks: list[list[TranscriptUnit]] = []
    total = len(units)
    start = 0

    while start < total:
        current: list[TranscriptUnit] = []
        size = 0
        end = start

        while end < total:
            line_size = len(format_unit(units[end])) + 1

            if current and size + line_size > max_chars:
                break

            current.append(units[end])
            size += line_size
            end += 1

        if not current:
            current = [units[start]]
            end = start + 1

        last = len(current) - 1

        while last > 0 and not current[last].ends_sentence:
            last -= 1

        chunk = current[: last + 1]
        end = start + len(chunk)
        chunks.append(chunk)

        if end >= total:
            break

        next_start = end

        while next_start > start + 1 and end - next_start < max_overlap_units:
            candidate = next_start - 1
            span = units[end - 1].end - units[candidate].start
            next_start = candidate

            if span >= overlap_seconds:
                break

        if next_start <= start:
            next_start = start + 1

        start = next_start

    return chunks


def _make_raw_unit(words: Sequence[TranscriptWord], reason: str) -> _RawUnit:
    return _RawUnit(
        start=words[0].start,
        end=words[-1].end,
        tokens=tuple(word.word.strip() for word in words if word.word.strip()),
        reason=reason,
    )


def _units_from_segments(
    segments: Sequence[TranscriptSegment],
) -> tuple[TranscriptUnit, ...]:
    items = [segment for segment in segments if segment.text.strip()]
    raw_units: list[_RawUnit] = []

    for index, segment in enumerate(items):
        text = segment.text.strip()
        reason: str

        if _has_terminal(text):
            reason = "terminal"
        elif index == len(items) - 1:
            reason = "end"
        elif items[index + 1].start - segment.end >= MIN_PAUSE_BOUNDARY_SECONDS:
            reason = "pause"
        else:
            reason = "length"

        raw_units.append(
            _RawUnit(
                start=segment.start,
                end=segment.end,
                tokens=tuple(text.split()),
                reason=reason,
            )
        )

    return _finalize_units(raw_units)


def _finalize_units(raw_units: Sequence[_RawUnit]) -> tuple[TranscriptUnit, ...]:
    units: list[TranscriptUnit] = []
    previous_reason: str | None = None

    for index, raw in enumerate(raw_units):
        text = _join_tokens(raw.tokens)
        first_token = raw.tokens[0] if raw.tokens else ""
        last_token = raw.tokens[-1] if raw.tokens else ""

        if raw.reason in {"terminal", "end"}:
            ends_sentence = True
        elif raw.reason == "pause":
            ends_sentence = not _is_dangling(last_token)
        else:
            ends_sentence = False

        if index == 0:
            starts_sentence = True
        elif previous_reason == "length" or (
            previous_reason != "terminal"
            and _normalized_token(first_token) in CONTINUATION_STARTERS
        ):
            starts_sentence = False
        else:
            starts_sentence = True

        units.append(
            TranscriptUnit(
                id=index,
                start=raw.start,
                end=raw.end,
                text=text,
                starts_sentence=starts_sentence,
                ends_sentence=ends_sentence,
            )
        )
        previous_reason = raw.reason

    return tuple(units)


def _join_tokens(tokens: Sequence[str]) -> str:
    parts: list[str] = []

    for token in tokens:
        token = token.strip()

        if not token:
            continue

        if parts and (
            token[0] in _ATTACH_TO_PREVIOUS or parts[-1].endswith(_JOIN_AFTER)
        ):
            parts[-1] += token
        else:
            parts.append(token)

    return " ".join(parts)


def _has_terminal(text: str) -> bool:
    return bool(_TERMINAL_RE.search(text.rstrip()))


def _normalized_token(token: str) -> str:
    return token.strip(_TRIM_CHARS).lower()


def _is_dangling(token: str) -> bool:
    stripped = token.strip()

    if stripped.endswith((",", ";", ":", "-", "–", "—")):
        return True

    return _normalized_token(stripped) in DANGLING_ENDINGS
