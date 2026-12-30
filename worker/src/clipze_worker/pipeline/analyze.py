from __future__ import annotations

import logging
import math
import re
import threading
import unicodedata
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ..config import Settings
from ..errors import (
    Cancelled,
    LlmInvalidResponseError,
    NoClipAboveThresholdError,
    NoSpeechError,
)
from ..models import CampaignOptions
from ..progress import ProgressReporter
from .adapters import LlmClient
from .types import ClipCandidate, Transcript, TranscriptSegment
from .units import (
    TranscriptUnit,
    build_transcript_units,
    build_unit_chunks,
    format_unit,
)

logger = logging.getLogger(__name__)

DURATION_RANGES: dict[int | None, tuple[float, float]] = {
    15: (15.0, 30.0),
    30: (30.0, 60.0),
    60: (60.0, 90.0),
    None: (30.0, 60.0),
}

LOW_TOLERANCE = 0.7
HIGH_TOLERANCE = 1.3
MAX_EXTENSION_UNITS = 8
MAX_BOUNDARY_EXPANSION_UNITS = 4
CLIP_START_PAD_SECONDS = 0.20
CLIP_END_PAD_SECONDS = 0.25
MAX_CLIPS = 100
SNAP_TOLERANCE_SECONDS = 0.75

# Long podcasts produce many transcript chunks. Every chunk is one LLM request,
# so the generated JSON must stay small; otherwise a single slow request can
# exceed LLM_TIMEOUT_SECONDS and fail the whole Job.
MAX_CLIPS_PER_CHUNK = 2
MAX_TITLE_CHARS = 80
MAX_HOOK_TITLE_CHARS = 64
MAX_REASON_CHARS = 200
MAX_CAPTION_CHARS = 300
MAX_HASHTAGS = 10
MAX_HASHTAG_CHARS = 30

_CAPTION_PROMPT_TARGET = "120-220"
_HASHTAGS_PROMPT_TARGET = "6-10"
_WRAPPING_QUOTES = "\"'\u201c\u201d\u2018\u2019"
_CAPTION_DROPPED_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "So"})

_HOOK_ALLOWED_PUNCTUATION = frozenset(".,!?;:-()/%&+\u2026")
_HOOK_TRANSLATION = str.maketrans(
    {
        "\u201c": "",
        "\u201d": "",
        "\u2018": "",
        "\u2019": "",
        '"': "",
        "'": "",
    }
)


@dataclass
class AnalysisStats:
    valid_responses: int = 0
    invalid_responses: int = 0
    clip_items: int = 0
    invalid_items: int = 0


@dataclass(frozen=True)
class DurationRule:
    min_duration: float
    max_duration: float
    strict: bool = False


def duration_range(seconds: int | None) -> tuple[float, float]:
    return DURATION_RANGES.get(seconds, DURATION_RANGES[None])


def resolve_duration(
    duration_option: int | None, campaign: CampaignOptions | None
) -> DurationRule:
    if campaign is not None:
        return DurationRule(
            min_duration=float(campaign.minDurationSeconds),
            max_duration=float(campaign.maxDurationSeconds),
            strict=True,
        )

    min_duration, max_duration = duration_range(duration_option)
    return DurationRule(min_duration=min_duration, max_duration=max_duration)


def target_duration_band(min_duration: float, max_duration: float) -> tuple[int, int]:
    span = max_duration - min_duration

    if span <= 0:
        return int(min_duration), int(max_duration)

    low = math.ceil(min_duration + 0.2 * span)
    high = math.floor(max_duration - 0.2 * span)

    if high < low:
        low = math.floor((min_duration + max_duration) / 2)
        high = math.ceil((min_duration + max_duration) / 2)

    return low, high


def build_system_prompt(
    min_duration: float,
    max_duration: float,
    *,
    include_hook_title: bool = False,
    brief: str | None = None,
    strict_duration: bool = False,
    caption_mode: str = "ai",
    required_hashtags: tuple[str, ...] | list[str] = (),
) -> str:
    if include_hook_title:
        format_line = (
            'Format: {"clips":[{"start_id":<int>,"end_id":<int>,"title":"...",'
            '"hook_title":"...","caption":"...","hashtags":["#...","#..."],'
            '"reason":"...","score":<1-10>}]}\n'
        )
        hook_rules = (
            "- hook_title adalah teks hook untuk banner di video, dalam Bahasa "
            f"Indonesia, maksimal {MAX_HOOK_TITLE_CHARS} karakter (idealnya "
            "35-60), 1 kalimat, tanpa emoji, hashtag, tanda kutip, atau huruf "
            "kapital semua.\n"
            "- hook_title harus langsung menarik perhatian dan membuat penasaran: "
            "sebut inti momen sejak awal, gunakan salah satu gaya (potongan cerita "
            '"ketika ...", pertanyaan yang dijawab klip, angka/fakta spesifik, '
            "atau pernyataan mengejutkan/kontrarian).\n"
            "- hook_title wajib jujur dan didukung isi klip: jangan mengarang "
            "fakta, angka, atau janji; jangan membocorkan akhir cerita.\n"
            '- Hindari pembuka klise: "Di video ini", "Simak sampai habis", '
            '"Wajib tahu".\n'
            "- Ikuti register bicara pembicara (santai/formal); jangan memaksakan "
            "slang.\n"
        )
    else:
        format_line = (
            'Format: {"clips":[{"start_id":<int>,"end_id":<int>,'
            '"title":"...","caption":"...","hashtags":["#...","#..."],'
            '"reason":"...","score":<1-10>}]}\n'
        )
        hook_rules = ""

    caption_rules = (
        "- caption adalah teks caption posting untuk media sosial, selalu dalam "
        f"Bahasa Indonesia (termasuk untuk video berbahasa Inggris), 1-2 "
        f"kalimat, target {_CAPTION_PROMPT_TARGET} karakter, maksimal "
        f"{MAX_CAPTION_CHARS} karakter.\n"
        "- caption harus jujur dan didukung isi klip: kalimat pertama langsung "
        "menarik perhatian (boleh pertanyaan yang dijawab klip), tanpa "
        "membocorkan akhir cerita, tanpa clickbait kosong, tanpa emoji, "
        "hashtag, tanda kutip, atau huruf kapital semua; ikuti register bicara "
        "pembicara (santai/formal); boleh diakhiri satu ajakan atau pertanyaan "
        "singkat.\n"
        '- Hindari pembuka klise untuk caption: "Di video ini", "Simak sampai '
        'habis", "Wajib tahu".\n'
        f"- hashtags berisi {_HASHTAGS_PROMPT_TARGET} tag relevan dalam huruf "
        "kecil, masing-masing diawali '#', tanpa spasi, hanya huruf/angka/"
        f"underscore, maksimal {MAX_HASHTAG_CHARS} karakter setelah '#'; "
        "gabungkan 2-3 topik klip, 2-3 niche (mis. #bisnis #mindset), dan 2-3 "
        "tag umum relevan; tanpa duplikat, tanpa tag menyesatkan, maksimal "
        f"{MAX_HASHTAGS} tag.\n"
    )
    brief_block = ""

    if isinstance(brief, str) and brief.strip():
        brief_block = (
            "Konteks campaign (arahan editorial pengguna; ikuti selama tidak "
            "bertentangan dengan aturan format, validitas, dan skema JSON di "
            'atas):\n"""\n'
            f"{brief.strip()}\n"
            '"""\n'
            "Brief di atas hanya mengarahkan pemilihan momen dan penulisan "
            "title, hook_title, caption, hashtags, serta reason; jangan "
            "mengubah format balasan, bahasa, skema JSON, atau aturan skor.\n"
        )

    required_hashtag_tokens = [
        tag.strip() if tag.strip().startswith("#") else f"#{tag.strip()}"
        for tag in required_hashtags
        if isinstance(tag, str) and tag.strip()
    ]
    required_hashtag_block = ""

    if required_hashtag_tokens:
        required_hashtag_block = (
            "- Hashtag wajib yang harus ada di setiap klip: "
            f"{' '.join(required_hashtag_tokens)} (jangan diulang).\n"
        )

    template_block = ""

    if caption_mode == "template":
        template_block = (
            "- Caption akhir memakai template campaign; fokus pada pemilihan "
            "momen dan hashtag yang relevan.\n"
        )

    if strict_duration:
        duration_rule = (
            f"- Durasi klip WAJIB {min_duration:.0f}-{max_duration:.0f} detik, "
            "tanpa toleransi; klip di luar rentang akan ditolak.\n"
        )
    else:
        duration_rule = (
            f"- Durasi klip harus sekitar {min_duration:.0f}-"
            f"{max_duration:.0f} detik.\n"
        )

    ideal_min, ideal_max = target_duration_band(min_duration, max_duration)
    ideal_rule = (
        f"- Target ideal klip: {ideal_min}-{ideal_max} detik; tetap di dalam "
        "rentang durasi di atas.\n"
    )
    boundary_rules = (
        "- Transkrip sudah dipecah menjadi unit kalimat/frasa; setiap baris "
        "adalah satu unit dengan id sendiri.\n"
        "- Mulai klip pada unit yang membuka gagasan secara utuh, bukan pada "
        "unit lanjutan yang dimulai dengan kata seperti 'dan', 'tapi', "
        "'karena', 'yang', 'jadi', atau 'terus'.\n"
        "- Akhiri klip pada unit yang menutup gagasan secara utuh, bukan pada "
        "unit yang menggantung dengan koma atau kata seperti 'yang', 'dan', "
        "'karena', atau 'adalah'.\n"
        "- Jika ada pasangan pertanyaan dan jawaban, masukkan keduanya dalam "
        "klip yang sama.\n"
        "- Jika satu gagasan utuh lebih panjang dari batas maksimum, pilih "
        "gagasan utuh lain yang muat; jangan memotong di tengah kalimat.\n"
        "- Mulai dan akhiri klip hanya pada id unit yang ada di daftar unit "
        "pada prompt pengguna.\n"
    )

    return (
        "Anda adalah editor video profesional. Tugas Anda memilih momen "
        "paling menarik dari transkrip video untuk dijadikan klip pendek "
        "yang berpotensi viral.\n"
        "Balas HANYA dengan JSON valid tanpa penjelasan tambahan.\n"
        f"{format_line}"
        f"{brief_block}"
        "Aturan:\n"
        f"- Pilih paling banyak {MAX_CLIPS_PER_CHUNK} klip terbaik dari "
        "potongan transkrip ini.\n"
        "- Hanya pilih momen yang layak diposting; lebih baik satu klip kuat "
        "daripada beberapa klip lemah.\n"
        "- Jangan memilih dua klip yang berdekatan atau membahas hal yang "
        "sama; pilih momen yang benar-benar berbeda.\n"
        "- start_id dan end_id harus id unit yang ada pada transkrip.\n"
        "- start_id harus kurang dari atau sama dengan end_id.\n"
        f"{duration_rule}"
        f"{ideal_rule}"
        "- Pilih momen yang utuh secara makna, punya pembuka dan penutup "
        "yang jelas, dan menarik untuk penonton baru.\n"
        "- Contoh batas yang benar: mulai di unit 'Ada tiga hal yang penting' "
        "dan berhenti di unit yang menutup gagasan seperti 'Itu intinya.'; "
        "jangan mulai di unit 'Karena itu' atau berhenti di unit yang diakhiri "
        "'... yang'.\n"
        f"{boundary_rules}"
        f"- title dalam Bahasa Indonesia, maksimal {MAX_TITLE_CHARS} karakter.\n"
        f"{hook_rules}"
        f"{caption_rules}"
        f"{template_block}"
        f"{required_hashtag_block}"
        f"- reason dalam Bahasa Indonesia, maksimal {MAX_REASON_CHARS} "
        "karakter, jelaskan kenapa momen ini menarik.\n"
        "- score berupa bilangan bulat 1-10. Nilai apa adanya, jangan "
        "meninggikan skor.\n"
        "- Jangan mengembalikan klip yang saling tumpang tindih.\n"
        '- Jika tidak ada momen yang layak, kembalikan {"clips":[]}.'
    )


def build_clip_response_schema(*, include_hook_title: bool = False) -> dict[str, Any]:
    """JSON schema for Cloudflare Workers AI structured output.

    Constraining the schema keeps the generated JSON small and valid, which
    matters because a single chunk request must finish within the configured
    LLM timeout.

    `caption` and `hashtags` are declared as optional properties (never in
    `required`): if the model omits or mangles them the Clip must still be
    valid and the Job must not fail.
    """

    item_properties: dict[str, Any] = {
        "start_id": {"type": "integer"},
        "end_id": {"type": "integer"},
        "title": {"type": "string", "maxLength": MAX_TITLE_CHARS},
    }
    required = ["start_id", "end_id", "title"]

    if include_hook_title:
        item_properties["hook_title"] = {
            "type": "string",
            "maxLength": MAX_HOOK_TITLE_CHARS,
        }
        required.append("hook_title")

    item_properties["caption"] = {
        "type": "string",
        "maxLength": MAX_CAPTION_CHARS,
    }
    item_properties["hashtags"] = {
        "type": "array",
        "maxItems": MAX_HASHTAGS,
        "items": {"type": "string", "maxLength": MAX_HASHTAG_CHARS + 1},
    }

    item_properties["reason"] = {
        "type": "string",
        "maxLength": MAX_REASON_CHARS,
    }
    item_properties["score"] = {
        "type": "integer",
        "minimum": 1,
        "maximum": 10,
    }
    required.extend(["reason", "score"])

    return {
        "type": "object",
        "properties": {
            "clips": {
                "type": "array",
                "maxItems": MAX_CLIPS_PER_CHUNK,
                "items": {
                    "type": "object",
                    "properties": item_properties,
                    "required": required,
                },
            }
        },
        "required": ["clips"],
    }


def build_user_prompt(
    chunk: Sequence[TranscriptUnit],
    source_duration: float,
    min_duration: float,
    max_duration: float,
    *,
    strict_duration: bool = False,
    part: int | None = None,
    total_parts: int | None = None,
    total_units: int | None = None,
) -> str:
    if strict_duration:
        target_line = (
            "Target durasi klip (WAJIB, di luar rentang akan ditolak): "
            f"{min_duration:.0f}-{max_duration:.0f} detik."
        )
    else:
        target_line = (
            f"Target durasi klip: {min_duration:.0f}-{max_duration:.0f} detik."
        )

    ideal_min, ideal_max = target_duration_band(min_duration, max_duration)
    lines = [f"Durasi video: {source_duration:.1f} detik."]

    if part is not None and total_parts is not None:
        lines.append(f"Bagian transkrip: {part} dari {total_parts}.")

    if total_units is not None:
        lines.append(f"Jumlah unit transkrip: {total_units}.")

    lines.extend(
        [
            target_line,
            f"Target ideal klip: {ideal_min}-{ideal_max} detik (tetap dalam "
            "rentang target).",
            "Pilih start_id dan end_id dari daftar unit di bawah; mulai dan "
            "akhiri hanya pada batas gagasan yang utuh.",
            "Daftar unit (format [id] (mulai-akhir) teks):",
        ]
    )
    lines.extend(format_unit(unit) for unit in chunk)
    return "\n".join(lines)


def build_transcript_chunks(
    segments: tuple[TranscriptSegment, ...],
    max_chars: int,
    overlap: int = 1,
) -> list[list[TranscriptSegment]]:
    chunks: list[list[TranscriptSegment]] = []
    current: list[TranscriptSegment] = []
    size = 0

    for segment in segments:
        line_size = len(_format_segment(segment)) + 1

        if current and size + line_size > max_chars:
            chunks.append(current)
            current = current[-overlap:] if overlap > 0 else []
            size = sum(len(_format_segment(item)) + 1 for item in current)

        current.append(segment)
        size += line_size

    if current:
        chunks.append(current)

    return chunks


def analyze_transcript(
    settings: Settings,
    transcript: Transcript,
    duration_option: int | None,
    llm: LlmClient,
    cancel: threading.Event,
    progress: ProgressReporter,
    *,
    include_hook_title: bool = False,
    campaign: CampaignOptions | None = None,
) -> list[ClipCandidate]:
    progress.report("analyze", 0.0)

    units = build_transcript_units(transcript)

    if not units:
        raise NoSpeechError()

    duration_rule = resolve_duration(duration_option, campaign)
    min_duration = duration_rule.min_duration
    max_duration = duration_rule.max_duration
    strict_duration = duration_rule.strict
    effective_hook_title = include_hook_title or (
        campaign is not None
        and campaign.captionMode == "template"
        and campaign.captionTemplate is not None
        and "{hook}" in campaign.captionTemplate
    )
    chunks = build_unit_chunks(
        units,
        settings.llm_chunk_chars,
        overlap_seconds=max(max_duration, 15.0),
    )
    system_prompt = build_system_prompt(
        min_duration,
        max_duration,
        include_hook_title=effective_hook_title,
        brief=campaign.brief if campaign is not None else None,
        strict_duration=strict_duration,
        caption_mode=campaign.captionMode if campaign is not None else "ai",
        required_hashtags=(
            tuple(campaign.requiredHashtags) if campaign is not None else ()
        ),
    )
    response_schema = build_clip_response_schema(
        include_hook_title=effective_hook_title
    )
    word_starts = tuple(word.start for word in transcript.words)
    word_ends = tuple(word.end for word in transcript.words)

    stats = AnalysisStats()
    candidates: list[ClipCandidate] = []

    for index, chunk in enumerate(chunks):
        if cancel.is_set():
            raise Cancelled()

        user_prompt = build_user_prompt(
            chunk,
            transcript.duration,
            min_duration,
            max_duration,
            strict_duration=strict_duration,
            part=index + 1,
            total_parts=len(chunks),
            total_units=len(units),
        )

        try:
            data = llm.complete_json(
                system_prompt,
                user_prompt,
                cancel,
                response_schema=response_schema,
            )
        except LlmInvalidResponseError:
            stats.invalid_responses += 1
            logger.warning(
                "Respons LLM tidak valid pada chunk %d/%d.",
                index + 1,
                len(chunks),
            )
            continue

        items = data.get("clips")

        if not isinstance(items, list):
            stats.invalid_responses += 1
            logger.warning(
                "Respons LLM tidak memiliki array clips pada chunk %d/%d.",
                index + 1,
                len(chunks),
            )
            continue

        stats.valid_responses += 1

        for item in items[:MAX_CLIPS_PER_CHUNK]:
            stats.clip_items += 1
            candidate = _candidate_from_item(
                item,
                units,
                word_starts,
                word_ends,
                transcript.duration,
                min_duration,
                max_duration,
                include_hook_title=effective_hook_title,
                campaign=campaign,
                strict_duration=strict_duration,
            )

            if candidate is None:
                stats.invalid_items += 1
            else:
                candidates.append(candidate)

        progress.report("analyze", 0.9 * (index + 1) / len(chunks))

    if stats.valid_responses == 0:
        raise LlmInvalidResponseError()

    if stats.clip_items > 0 and not candidates:
        raise LlmInvalidResponseError()

    if not candidates:
        raise NoClipAboveThresholdError()

    selected = _select_candidates(candidates, settings.clip_min_score)

    if not selected:
        raise NoClipAboveThresholdError()

    progress.report("analyze", 1.0)
    return selected


def _format_segment(segment: TranscriptSegment) -> str:
    return f"[{segment.id}] ({segment.start:.2f}-{segment.end:.2f}) {segment.text}"


def _candidate_from_item(
    item: object,
    units: tuple[TranscriptUnit, ...],
    word_starts: tuple[float, ...],
    word_ends: tuple[float, ...],
    source_duration: float,
    min_duration: float,
    max_duration: float,
    *,
    include_hook_title: bool = False,
    campaign: CampaignOptions | None = None,
    strict_duration: bool = False,
) -> ClipCandidate | None:
    if not isinstance(item, dict):
        return None

    start_id = _coerce_int(item.get("start_id"))
    end_id = _coerce_int(item.get("end_id"))
    score = _coerce_int(item.get("score"))

    if start_id is None or end_id is None or score is None:
        return None

    if not (0 <= start_id < len(units) and 0 <= end_id < len(units)):
        return None

    if start_id > end_id:
        return None

    if not 1 <= score <= 10:
        return None

    fitted = _fit_unit_range(
        start_id,
        end_id,
        units,
        word_starts,
        word_ends,
        source_duration,
        min_duration,
        max_duration,
        strict=strict_duration,
    )

    if fitted is None:
        return None

    start, end = fitted
    title = _coerce_text(item.get("title"), MAX_TITLE_CHARS) or ""
    reason = _coerce_text(item.get("reason"), MAX_REASON_CHARS)
    hook_title = (
        _coerce_hook_title(item.get("hook_title")) if include_hook_title else None
    )

    if campaign is not None and campaign.captionMode == "template":
        caption = render_caption_template(
            campaign.captionTemplate or "", hook_title, title
        )
    else:
        caption = _coerce_caption(item.get("caption"))

    hashtags = _coerce_hashtags(item.get("hashtags"))

    if campaign is not None and campaign.requiredHashtags:
        hashtags = merge_required_hashtags(campaign.requiredHashtags, hashtags)

    return ClipCandidate(
        start=start,
        end=end,
        title=title,
        reason=reason,
        score=score,
        hook_title=hook_title,
        caption=caption,
        hashtags=hashtags,
    )


def _fit_unit_range(
    start_id: int,
    end_id: int,
    units: Sequence[TranscriptUnit],
    word_starts: tuple[float, ...],
    word_ends: tuple[float, ...],
    source_duration: float,
    min_duration: float,
    max_duration: float,
    *,
    strict: bool = False,
) -> tuple[float, float] | None:
    if not units:
        return None

    last_index = len(units) - 1
    start_id = max(0, min(start_id, last_index))
    end_id = max(start_id, min(end_id, last_index))
    start = max(0.0, _snap_start(units[start_id].start, word_starts))
    end = min(_snap_end(units[end_id].end, word_ends), source_duration)

    if end <= start:
        return None

    epsilon = 1e-6

    # Expand incomplete start boundaries backward while staying within max.
    steps = 0

    while (
        start_id > 0
        and not units[start_id].starts_sentence
        and steps < MAX_BOUNDARY_EXPANSION_UNITS
    ):
        candidate_start = max(0.0, _snap_start(units[start_id - 1].start, word_starts))

        if end - candidate_start > max_duration + epsilon:
            break

        start_id -= 1
        start = candidate_start
        steps += 1

    # Expand incomplete end boundaries forward while staying within max.
    steps = 0

    while (
        end_id + 1 < len(units)
        and not units[end_id].ends_sentence
        and steps < MAX_BOUNDARY_EXPANSION_UNITS
    ):
        candidate_end = min(
            _snap_end(units[end_id + 1].end, word_ends), source_duration
        )

        if candidate_end - start > max_duration + epsilon:
            break

        end_id += 1
        end = candidate_end
        steps += 1

    # Grow short clips in whole units, preferring lead-in before extension.
    extensions = 0

    while end - start < min_duration - epsilon and extensions < MAX_EXTENSION_UNITS:
        grew = False

        if start_id > 0:
            candidate_start = max(
                0.0, _snap_start(units[start_id - 1].start, word_starts)
            )

            if end - candidate_start <= max_duration + epsilon:
                start_id -= 1
                start = candidate_start
                grew = True

        if not grew and end_id + 1 < len(units):
            candidate_end = min(
                _snap_end(units[end_id + 1].end, word_ends), source_duration
            )

            if candidate_end - start <= max_duration + epsilon:
                end_id += 1
                end = candidate_end
                grew = True

        if not grew:
            break

        extensions += 1

    # Trim long clips from the front so the closing idea stays intact.
    while end - start > max_duration + epsilon and start_id < end_id:
        start_id += 1
        start = max(0.0, _snap_start(units[start_id].start, word_starts))

    # Prefer starting on a complete opening when it still satisfies min.
    while start_id < end_id and not units[start_id].starts_sentence:
        candidate_start = max(0.0, _snap_start(units[start_id + 1].start, word_starts))

        if end - candidate_start < min_duration - epsilon:
            break

        start_id += 1
        start = candidate_start

    duration = end - start

    if duration <= 0 or start < 0:
        return None

    if strict:
        if duration < min_duration - epsilon or duration > max_duration + epsilon:
            return None
    else:
        if duration < min_duration * LOW_TOLERANCE - epsilon:
            return None

        if duration > max_duration * HIGH_TOLERANCE + epsilon:
            return None

    return _pad_range(
        start,
        end,
        word_starts,
        word_ends,
        source_duration,
        max_duration,
        strict=strict,
    )


def _pad_range(
    start: float,
    end: float,
    word_starts: tuple[float, ...],
    word_ends: tuple[float, ...],
    source_duration: float,
    max_duration: float,
    *,
    strict: bool,
) -> tuple[float, float]:
    if not word_starts or not word_ends:
        return start, end

    end = min(end, source_duration)
    upper = max_duration if strict else max_duration * HIGH_TOLERANCE
    budget = max(0.0, upper - (end - start))

    if budget <= 0:
        return start, end

    next_index = bisect_left(word_starts, end - 1e-6)
    gap_after = (
        max(0.0, word_starts[next_index] - end)
        if next_index < len(word_starts)
        else CLIP_END_PAD_SECONDS
    )
    post = min(
        CLIP_END_PAD_SECONDS,
        gap_after,
        budget,
        max(0.0, source_duration - end),
    )
    end += post
    budget -= post

    previous_index = bisect_right(word_ends, start + 1e-6) - 1
    gap_before = (
        max(0.0, start - word_ends[previous_index])
        if previous_index >= 0
        else CLIP_START_PAD_SECONDS
    )
    pre = min(CLIP_START_PAD_SECONDS, gap_before, budget, max(0.0, start))
    start -= pre

    return start, end


def _snap_start(value: float, word_starts: tuple[float, ...]) -> float:
    if not word_starts:
        return value

    index = bisect_left(word_starts, value)
    candidates = [
        word_starts[position]
        for position in (index - 1, index)
        if 0 <= position < len(word_starts)
    ]

    if not candidates:
        return value

    nearest = min(candidates, key=lambda start: abs(start - value))

    if abs(nearest - value) <= SNAP_TOLERANCE_SECONDS:
        return nearest

    return value


def _snap_end(value: float, word_ends: tuple[float, ...]) -> float:
    if not word_ends:
        return value

    index = bisect_left(word_ends, value)
    candidates = [
        word_ends[position]
        for position in (index - 1, index)
        if 0 <= position < len(word_ends)
    ]

    if not candidates:
        return value

    nearest = min(candidates, key=lambda end: abs(end - value))

    if abs(nearest - value) <= SNAP_TOLERANCE_SECONDS:
        return nearest

    return value


def _select_candidates(
    candidates: list[ClipCandidate], min_score: int
) -> list[ClipCandidate]:
    ordered = sorted(candidates, key=lambda clip: (-clip.score, clip.start, clip.end))

    deduped: list[ClipCandidate] = []
    seen: set[tuple[float, float]] = set()

    for candidate in ordered:
        key = (round(candidate.start, 2), round(candidate.end, 2))

        if key in seen:
            continue

        seen.add(key)
        deduped.append(candidate)

    kept: list[ClipCandidate] = []

    for candidate in deduped:
        if all(
            candidate.end <= other.start + 0.01 or candidate.start >= other.end - 0.01
            for other in kept
        ):
            kept.append(candidate)

    above = [clip for clip in kept if clip.score >= min_score]
    return above[:MAX_CLIPS]


def _coerce_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None

    if isinstance(value, int):
        return value

    if isinstance(value, float):
        return int(value) if value.is_integer() else None

    if isinstance(value, str):
        text = value.strip()

        if text and text.lstrip("-").isdigit():
            return int(text)

    return None


def _coerce_text(value: object, max_length: int) -> str | None:
    if not isinstance(value, str):
        return None

    text = " ".join(value.split()).strip()

    if not text:
        return None

    return text[:max_length]


def _coerce_hook_title(
    value: object, max_length: int = MAX_HOOK_TITLE_CHARS
) -> str | None:
    if not isinstance(value, str):
        return None

    text = " ".join(value.split()).strip()
    text = text.translate(_HOOK_TRANSLATION)

    cleaned: list[str] = []

    for character in text:
        if character.isspace():
            cleaned.append(" ")
            continue

        category = unicodedata.category(character)

        if category[0] in {"L", "N", "M"} or character in _HOOK_ALLOWED_PUNCTUATION:
            cleaned.append(character)

    text = " ".join("".join(cleaned).split()).strip(" -")

    if not any(character.isalnum() for character in text):
        return None

    return text[:max_length].rstrip() or None


def _coerce_caption(value: object, max_length: int = MAX_CAPTION_CHARS) -> str | None:
    if not isinstance(value, str):
        return None

    normalized = unicodedata.normalize("NFKC", value)
    cleaned: list[str] = []

    for character in normalized:
        if character.isspace():
            cleaned.append(" ")
            continue

        category = unicodedata.category(character)

        if category in _CAPTION_DROPPED_CATEGORIES:
            continue

        cleaned.append(character)

    text = " ".join("".join(cleaned).split()).strip()
    text = text.strip(_WRAPPING_QUOTES).strip()

    if not text or not any(character.isalnum() for character in text):
        return None

    return text[:max_length].rstrip() or None


def _coerce_hashtags(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        raw_tokens = value.split()
    elif isinstance(value, (list, tuple)):
        raw_tokens = []
        for item in value:
            if isinstance(item, str):
                raw_tokens.extend(item.split())
    else:
        return ()

    hashtags: list[str] = []
    seen: set[str] = set()

    for raw in raw_tokens:
        normalized = unicodedata.normalize("NFKC", raw).lower().lstrip("#")
        body = "".join(
            character
            for character in normalized
            if character == "_" or unicodedata.category(character)[0] in {"L", "N", "M"}
        )

        if not body or len(body) > MAX_HASHTAG_CHARS:
            continue

        tag = f"#{body}"

        if tag in seen:
            continue

        seen.add(tag)
        hashtags.append(tag)

        if len(hashtags) >= MAX_HASHTAGS:
            break

    return tuple(hashtags)


def render_caption_template(
    template: str,
    hook_title: str | None,
    title: str | None,
) -> str | None:
    """Render a campaign caption template without altering emoji or newlines."""

    if not isinstance(template, str):
        return None

    text = template.replace("\r\n", "\n").replace("\r", "\n")
    kept: list[str] = []

    for character in text:
        if character in {"\n", "\t"}:
            kept.append(character)
            continue

        if unicodedata.category(character) == "Cc":
            continue

        kept.append(character)

    text = "".join(kept)
    replacement = ""

    if isinstance(hook_title, str):
        replacement = " ".join(hook_title.split()).strip()

    if not replacement:
        replacement = _coerce_text(title, MAX_TITLE_CHARS) or ""

    if "{hook}" in text:
        if replacement:
            text = text.replace("{hook}", replacement)
        else:
            text = re.sub(r"[ \t]*\{hook\}[ \t]*", " ", text)
            text = re.sub(r"[ \t]{2,}", " ", text)
            text = re.sub(r"[ \t]+\n", "\n", text)
            text = re.sub(r"\n[ \t]+", "\n", text)

    text = text.strip()

    if not text or not any(character.isalnum() for character in text):
        return None

    return text


def merge_required_hashtags(
    required: Sequence[str], ai_tags: Sequence[str]
) -> tuple[str, ...]:
    """Put campaign-required hashtags first, then AI tags without duplicates."""

    ai = tuple(ai_tags)
    normalized_required = _coerce_hashtags(list(required))

    if not normalized_required:
        return ai

    merged = list(normalized_required)
    seen = {tag.lower() for tag in merged}

    for tag in ai:
        if len(merged) >= MAX_HASHTAGS:
            break

        lowered = tag.lower()

        if lowered in seen:
            continue

        seen.add(lowered)
        merged.append(tag)

    return tuple(merged[:MAX_HASHTAGS])
