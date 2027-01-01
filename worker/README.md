# Clipze Python Worker

The Worker is the media and AI pipeline behind Clipze. NestJS owns the public
API, Job lifecycle, and PostgreSQL. The Worker receives an internal Job over
HTTP, processes the source video, writes files into the shared
`data/jobs/<job-id>/` directory, and reports progress back to NestJS.

The Worker never talks to PostgreSQL and never exposes a public API.

## Pipeline

```text
POST /internal/source-preview  best-effort title + JPEG thumbnail for Pre-processing (no Job/files)
POST /internal/jobs
  prepare    resolve/upload source, yt-dlp download, ffprobe
  transcribe extract audio, faster-whisper with word timestamps
  analyze    chunk transcript, Cloudflare Workers AI, validate/score clips and build caption + hashtags (campaign brief, strict duration, required hashtags, caption template)
  render     FFmpeg clips, loudnorm, smart reframe (optional), burned-in subtitles (optional, ASS/libass), title_card banner (optional, campaign hook limit), campaign logo/poster/CTA overlays, thumbnail, ffprobe verification
  callbacks  POST /internal/jobs/:id/{progress,clips,complete,fail}
```

Only one Job is processed at a time, matching the in-memory sequential queue in
NestJS. A second dispatch for an active Job is rejected with `409`.

## Requirements

- Python 3.11+ (3.12 recommended)
- `ffmpeg` and `ffprobe` on `PATH`
- A Cloudflare account with [Workers AI](https://developers.cloudflare.com/workers-ai/)
  enabled, an API token, and the account ID
- Internet access for transcript analysis through the Workers AI API
- NestJS running with `WORKER_URL` and `INTERNAL_API_TOKEN` configured
- The Worker and NestJS must resolve `DATA_DIR` to the same directory

Whisper models are downloaded by `faster-whisper` on first use. Face detection
for smart reframe uses `opencv-python-headless` (installed from
`pyproject.toml`) and the bundled YuNet model at
`src/clipze_worker/models/face_detection_yunet_2023mar.onnx` (MIT license, see
`models/LICENSE`). If OpenCV or the model file is unavailable, the Worker logs a
warning once and falls back to blur-fill for smart mode; `pad` mode never uses
the detector.

Title-card banners and campaign CTA overlays use Pillow (listed in
`pyproject.toml`) and the bundled variable font
`src/clipze_worker/assets/fonts/PlusJakartaSans-Variable.ttf` (weight 500 /
Medium via variation axes; CTA uses weight 600 / SemiBold). Subtitles are laid
out with the same font through Pillow for measurement and burned in by
FFmpeg's `subtitles` filter (libass), which loads the bundled font directory.
The font is from
the Plus Jakarta Sans project (`https://github.com/tokotype/PlusJakartaSans`)
and is licensed under SIL Open Font License 1.1; the license text is bundled at
`src/clipze_worker/assets/fonts/OFL.txt`. No environment variable is needed
for the font path.

## Setup

Run these commands from `worker/`.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
```

On macOS/Linux use `python3 -m venv .venv` and
`.venv/bin/python -m pip install -e ".[dev]"`.

Edit `.env` and set at least:

- `INTERNAL_API_TOKEN`, the same value used by NestJS
- `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`
- `CLOUDFLARE_MODEL`, for example `@cf/meta/llama-3.3-70b-instruct-fp8-fast`
- `DATA_DIR`, normally `../data` when running from `worker/`

## Run

```powershell
.\.venv\Scripts\python.exe -m clipze_worker
```

or, after installation:

```powershell
.\.venv\Scripts\clipze-worker.exe
```

The Worker binds to `127.0.0.1:8000` by default. `GET /health` is available
without a token. Every other endpoint requires `X-Internal-Token`.

On startup the Worker logs the effective non-secret configuration (host, port,
data directory, NestJS URL, Whisper settings, Cloudflare model, limits, and
tool paths). `INTERNAL_API_TOKEN` and `CLOUDFLARE_API_TOKEN` are never logged,
and `CLOUDFLARE_ACCOUNT_ID` is masked to its last four characters.

NestJS configuration:

```dotenv
WORKER_URL=http://localhost:8000
INTERNAL_API_TOKEN=change-me
```

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `WORKER_HOST` | `127.0.0.1` | HTTP bind address |
| `WORKER_PORT` | `8000` | HTTP port |
| `DATA_DIR` | `../data` | Shared job files root |
| `NESTJS_URL` | `http://localhost:3000` | Callback base URL |
| `INTERNAL_API_TOKEN` | required | Shared internal token |
| `WHISPER_MODEL` | `small` | faster-whisper model name |
| `WHISPER_COMPUTE` | `int8` | `int8`, `int8_float16`, `float16`, or `float32` |
| `WHISPER_DEVICE` | `auto` | `auto`, `cpu`, or `cuda` |
| `CLOUDFLARE_ACCOUNT_ID` | required | Cloudflare account ID |
| `CLOUDFLARE_API_TOKEN` | required | API token with Workers AI access |
| `CLOUDFLARE_MODEL` | required | Workers AI chat model ID (must support JSON mode) |
| `LLM_TIMEOUT_SECONDS` | `120` | Read timeout for one analysis call |
| `LLM_CHUNK_CHARS` | `6000` | Transcript characters per LLM call |
| `CLIP_MIN_SCORE` | `7` | Minimum clip score (1-10) |
| `FFMPEG_PATH` | `ffmpeg` | FFmpeg binary |
| `FFPROBE_PATH` | `ffprobe` | ffprobe binary |
| `REFRAME_SAMPLE_FPS` | `2.0` | Frames per second sampled for smart reframe face detection (range >0 to 10) |
| `REFRAME_FACE_MODEL_PATH` | bundled model | Optional path overriding the bundled YuNet ONNX model |
| `CALLBACK_TIMEOUT_SECONDS` | `10` | Callback request timeout |
| `CALLBACK_MAX_RETRIES` | `3` | Retries after the first attempt |
| `CALLBACK_BACKOFF_SECONDS` | `0.5` | Initial retry backoff, doubled per retry |
| `LOG_LEVEL` | `INFO` | Python log level |

## Job files

```text
data/jobs/<job-id>/
├── source.<ext>            # deleted after a successful render
├── source-thumbnail.jpg    # source thumbnail/frame, deleted after a successful render
├── campaign-logo.<ext>     # campaign copy, only for campaign Jobs with a logo
├── campaign-poster.<ext>   # campaign copy, only for campaign Jobs with a poster
├── transcript.json         # kept
├── clip-01.mp4             # kept, ordered by score (highest first)
├── clip-02.mp4
└── thumbnail.jpg           # kept, from the highest-scored clip
```

`audio.wav`, FFmpeg progress files, temporary `.banner-NN.png` title-card
overlays, temporary `.sub-NN.ass` subtitle files, and the temporary
`.overlay-cta.png` CTA image are removed automatically (banner PNGs and ASS
files are deleted in a `finally` block per clip, including on failure; the CTA
PNG is deleted after rendering). Campaign asset copies are
created by NestJS when the Job is created; the Worker only reads them (basename
only from `options.campaign.logoFile`/`posterFile`, never an absolute path) and
fails the Job with a clear error if a referenced file is missing or unreadable.
On a failed Job the source file is kept for debugging.

There is no TTL or automatic cleanup of Job directories. Rendered clips,
`transcript.json`, and `thumbnail.jpg` stay on disk until removed manually.

## Clip rules

- Duration preset (non-campaign Jobs): `15` -> 15-30 s, `30` -> 30-60 s,
  `60` -> 60-90 s, unset -> 30-60 s.
- Accepted duration tolerance (non-campaign Jobs): `0.7 x min` to `1.3 x max`.
- Campaign Jobs ignore the duration preset and enforce the strict range from
  `options.campaign.minDurationSeconds`/`maxDurationSeconds`
  (`min <= duration <= max`, no tolerance).
- Transcript words are grouped into sentence/frasa units (split on terminal
  punctuation, pauses ≥ 0.6 s, or at most 15 s of continuous speech). The LLM
  selects unit ids; clip boundaries are repaired to whole units (incomplete
  starts/ends are expanded, short clips grow backward first, long clips trim
  from the front), snapped to the nearest word timestamp within 0.75 s, and
  padded by up to 0.20 s at the start and 0.25 s at the end only within
  neighbouring word gaps and the duration upper bound. Rendered clips get a
  30 ms audio fade-in and 50 ms fade-out.
- For explicit `id`/`en` job languages, Whisper receives a matching
  `initial_prompt` to improve spelling, capitalization, and punctuation; auto
  detection sends no prompt.
- Overlapping clips are removed, keeping the highest score.
- Clips below `CLIP_MIN_SCORE` are discarded.
- At most 100 clips are kept per Job as a technical safety cap; this is not a
  user-facing clip-count setting.
- If no clip passes the threshold, the Job fails with a suggestion to try
  another video or duration.
- Aspect ratio: `9:16` (default, 1080x1920), `16:9` (1920x1080), or `1:1`
  (1080x1080).
- Framing mode: `pad` (default in the API/DB and when the payload omits
  `framingMode`) scales the full frame to fit and pads it with black
  (letterbox). `smart` plans framing per shot: static/group crop when all faces
  in the shot fit the full target-ratio crop, a smoothed crop following a
  single moving subject, or blur-fill (full frame over a blurred copy of the
  same video) when faces are far apart or none are detected. Same-as-target
  aspect ratios skip detection and use the full frame. Smart reframe never adds
  zoom beyond the full crop and never fails a Job — planning/detection errors
  fall back to `pad`/blur-fill, while cancellation still propagates. `blur`
  applies blur-fill to the whole clip: the full source frame is fitted without
  zoom/crop over a blurred copy of the same video, with no face/scene
  detection.
- Clip template: `clipTemplate` in `options` is `none` (default when omitted)
  or `title_card`. With `none`, clips render without text overlay and the LLM
  prompt/schema are unchanged (unless a campaign caption template contains
  `{hook}`, see Campaign Kit below, which still requests `hook_title`). With
  `title_card`, the same per-chunk LLM call requests `hook_title` per clip
  (Bahasa Indonesia, hard max 64 characters, one sentence, truthful to the
  clip, no emoji/hashtags/quotes/ALL CAPS, spoilers, or clichés). The hook is
  burned into a solid white full-width banner at the top of the canvas (about
  12% of canvas height) with centered black text in bundled Plus Jakarta Sans,
  scaled by `min(width,height)/1080`, base font 54 px auto-shrinking to 36 px,
  vertical/horizontal padding 28/48 px, max 3 lines. For non-campaign Jobs the
  banner is static for the entire clip; for campaign Jobs with
  `hookMaxPercent`, it is only visible for the initial `max(1 s,
  hookMaxPercent% x clip duration)` of the clip. The banner PNG is overlaid by
  FFmpeg after framing finishes, so it works for `pad`, `smart`, and `blur`;
  thumbnails
  inherit it. Banner text falls back from `hook_title` to clip `title` to
  `Klip N`; an invalid/missing hook never discards the clip. `hook_title` is
  not stored in the database or returned by callbacks/API.
- Subtitle preset: `subtitlePreset` in `options` is `none` (default when
  omitted), `bold`, `clean`, or `classic`, chosen once per Job (frontend form
  default is `bold`). It applies to every clip in the Job and uses the existing
  Whisper word timestamps from `transcript.json` (no second transcription or
  LLM call). Subtitles are written to a temporary `.sub-NN.ass` file for each
  clip and burned in by FFmpeg libass in the same encode pass, after framing
  and before the title card/logo/poster/CTA overlays. `none` leaves rendering
  unchanged. Subtitle layout is fixed per preset (no manual text, timing,
  position, font, or color controls):
  - `bold`: uppercase ExtraBold-style text, font size about 7% of the short
    side, white fill with thick black outline and shadow, the active spoken
    word highlighted in Clipze lime (`#A3E635`), 1–3 words per page.
  - `clean`: sentence case SemiBold-style text, about 5.2% of the short side,
    white fill with subtle outline and shadow, no box, no active-word
    highlight, 3–6 words per page.
  - `classic`: sentence case SemiBold-style text, about 4.5% of the short
    side, white text on a translucent dark box, no active-word highlight, 6–10
    words per page.
  All presets wrap to at most 2 lines within about 84% of canvas width,
  bottom-center with a safe bottom margin of about 23% for 9:16, 9% for 16:9,
  and 11% for 1:1. When a campaign CTA is active (`end` = last 4 s, `full` =
    whole clip) the subtitle band moves above the CTA's rendered box; when a
    poster is active (last 4 s, or the whole clip when it is ≤ 4 s) subtitles
    are not shown. Subtitle generation/rendering errors fail the Job with a
    render error instead of silently producing clips without subtitles.
    Phase 1 supports transcript languages `id` and `en`; for other detected
    languages subtitles are skipped with a log warning and the Job still
    succeeds. SRT sidecars, campaign subtitle defaults/locking, and extra
    presets are out of scope for this phase.
- Post caption & hashtags: every new Job (both `clipTemplate` values) asks the
  same per-chunk LLM analysis call for a `caption` and `hashtags` per clip
  (properties are optional in the JSON schema, not `required`).
  - `caption`: always Bahasa Indonesia, 1–2 sentences (target 120–220
    characters, hard max 300), truthful to the clip, no emoji/hashtags/wrapping
    quotes/spoilers. Sanitized with NFKC, control/format/symbol removal,
    whitespace collapse, wrapping-quote stripping, and truncation to 300
    characters. Invalid/empty caption becomes `null` without discarding the
    clip.
  - `hashtags`: 6–10 tags requested; normalized to lowercase, prefixed `#`,
    letters/numbers/underscore only, max 30 characters after `#`, deduplicated
    in order, capped at 10 items. Empty/invalid list becomes `[]`; an invalid
    hashtag never discards the clip or Job.
  - Source credit: for URL Jobs (`inputType=url` with `sourceUrl`) and a
    non-null caption, the Worker appends `\n\nSumber: <sourceUrl>` outside the
    AI text and keeps the total callback caption ≤ 1000 characters by trimming
    the AI part first. Upload Jobs get no `Sumber:` line.
  - Callback: `POST /internal/jobs/{id}/clips` sends `caption` (or omits it
    when `null`) and `hashtags` (0–10 items) per clip. `ClipCallback` enforces
    `caption` max 1000 characters and hashtag items max 31 characters
    (including `#`).
  - `CloudflareClient.MAX_RESPONSE_TOKENS` is 1536 for 2 clips + fields +
    caption + hashtags. If a model rejects the `hashtags` array in
    `json_schema`, switch the schema property to a space-separated string; the
    parser already accepts both forms.
- Output: H.264, AAC, `yuv420p`, `+faststart`, loudness normalized to
  `I=-16:TP=-1.5:LRA=11`.

## Campaign Kit

Campaign Jobs carry an optional `options.campaign` object (`CampaignOptions`
in `models.py`). It is always sent by NestJS (`null` for non-campaign Jobs) and
unknown fields are ignored (`extra="ignore"`), so payloads without the field
behave exactly like before. Campaign configuration is data; the Worker has no
campaign-specific names or branches.

`CampaignOptions` fields: `name` (<= 80), `brief` (<= 4000), required
`minDurationSeconds`/`maxDurationSeconds` (5-180, `min < max`),
`requiredHashtags` (<= 10 items, each <= 31 characters), `captionMode`
(`ai` default or `template`), `captionTemplate` (<= 1000, required and
non-blank when `captionMode=template`), `ctaText` (<= 160, optional),
`ctaTiming` (`end` default or `full`), `hookMaxPercent` (10-100, optional),
and `logoFile`/`posterFile` (basenames only; any path separator, `..`, or NUL
is rejected). The checklist is UI-only and never sent to the Worker.

Example payload fragment:

```json
{
  "options": {
    "durationSeconds": 30,
    "language": "auto",
    "aspectRatio": "9:16",
    "framingMode": "smart",
    "clipTemplate": "title_card",
    "campaign": {
      "name": "Ramadan Sale",
      "brief": "Fokus ke tips belanja hemat, hindari kalimat promosi berlebihan.",
      "minDurationSeconds": 20,
      "maxDurationSeconds": 40,
      "requiredHashtags": ["#ramadansale", "#tipshemat"],
      "captionMode": "template",
      "captionTemplate": "Tips hemat!\n{hook}\n\nSimpan buat nanti.",
      "ctaText": "Belanja sekarang di link bio",
      "ctaTiming": "end",
      "hookMaxPercent": 30,
      "logoFile": "campaign-logo.png",
      "posterFile": "campaign-poster.png"
    }
  }
}
```

**Brief and analysis:** the brief is inserted into the same per-chunk LLM
analysis call as a delimited editorial context block with guard instructions
(it must not change JSON format, schema, language, or scoring; there is no
second AI call). `hook_title` is requested in that same call when
`clipTemplate=title_card` or when a `template` caption contains `{hook}`.
`captionTemplate` is ignored in `ai` mode.

**Strict duration:** candidates are filtered to
`minDurationSeconds <= duration <= maxDurationSeconds` with no tolerance. The
duration preset is ignored. If no candidate fits, the Job fails with the
existing no-clip error.

**Required hashtags:** `merge_required_hashtags` puts campaign hashtags first,
then AI hashtags, deduplicating case-insensitively and capping the total at 10.

**Caption template:** `render_caption_template` substitutes every `{hook}`
with the clip hook (`hook_title` -> `title` -> `Klip N`), preserving template
newlines and emoji. For URL Jobs the `\n\nSumber: <sourceUrl>` line is still
appended. The final caption is capped at 1000 UTF-16 code units by trimming
the AI/template part first while keeping the source line. In `ai` mode the
caption stays AI-generated with the brief as context.

**Rendering overlays** (`pipeline/render.py`, `pipeline/overlays.py`,
`pipeline/logo_placement.py`): layers are applied after framing in order
base -> burned-in subtitles (when `subtitlePreset` is not `none` and the
transcript language is supported) -> title card (optionally time-limited by
`hookMaxPercent`, minimum 1 s; ignored when `clipTemplate=none`) -> logo ->
poster -> CTA. Overlays never change duration, audio, codec, or dimensions;
the thumbnail is taken mid-clip after overlays. Poster clips end subtitles
before the poster window; an active CTA moves the subtitle band above its
rendered box.

- Logo: top-left or top-right corner, auto-selected per clip by sampling up to
  8 frames and running YuNet face detection through the reframe detector;
  faces are padded by 20% when scoring overlap. Default and fallback (missing
  model, detection error, no usable samples) is **top-right**. No extra
  environment variable. If the logo/poster file referenced in
  `options.campaign` is missing or unreadable, rendering fails the Job with a
  clear error; face-detection failure never fails the Job.
- Poster: shown full-frame for the last 4 seconds of each clip (or the whole
  clip if shorter), letterboxed on black when its aspect ratio differs from
  the canvas.
- CTA: rendered with Pillow to `.overlay-cta.png` as white text on a
  translucent black rounded box; width capped at 82% of the canvas,
  bottom-center with a 16% canvas-height offset, max 3 lines, font size 44 px
  shrinking down to 26 px. Visible for the last 4 seconds (`ctaTiming=end`) or
  the whole clip (`ctaTiming=full`), above the poster when both are active.

Fixed constants in `pipeline/overlays.py`: logo width 16% / max height 10% /
margin 4% / face padding 20% / 8 samples; CTA width 82% / bottom offset 16% /
max lines 3 / font 44 -> 26 px; poster and CTA end window 4 s; hook minimum 1 s.
These are not configurable per campaign.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m ruff format --check src tests
```

Campaign Kit coverage lives in `tests/test_models.py` (`CampaignOptions`),
`tests/test_analyze.py` (brief prompt, hook request, strict duration, hashtag
merge, caption template), `tests/test_overlays.py`,
`tests/test_logo_placement.py`, `tests/test_render.py`,
`tests/test_orchestrator.py`, and `tests/test_media.py`.

Subtitle preset coverage lives in `tests/test_subtitles.py` (preset
definitions, ASS generation/escaping, safe margins, CTA shift and poster
cutoff), `tests/test_render.py`, `tests/test_media.py`, and
`tests/test_orchestrator.py` (unsupported-language skip). The integration test
`tests/integration/test_subtitles_ffmpeg.py` renders real clips with FFmpeg
libass and checks burned-in subtitle pixels, active-word highlight movement,
CTA shifting, poster-window suppression, and temp ASS cleanup.

Integration tests marked `integration` need `ffmpeg`/`ffprobe`; run them with:

```powershell
.\.venv\Scripts\python.exe -m pytest -m integration
```

`tests/integration/test_campaign_render_ffmpeg.py` renders synthetic clips with
campaign overlays and verifies the output.

## Troubleshooting

- **401 from the Worker**: `INTERNAL_API_TOKEN` differs from NestJS.
- **Job stuck in `queued`**: check `WORKER_URL` in NestJS and `GET /health`.
- **Cloudflare error**: check `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`,
  and that `CLOUDFLARE_MODEL` exists in Workers AI and supports JSON mode. A
  `401`/`403` means invalid credentials, while a daily quota exhaustion on the
  free plan also fails the Job.
- **`Model has been deprecated` (HTTP 410)**: Cloudflare retires models
  periodically. Pick an active replacement from the Workers AI catalog, prefer
  one without long reasoning output, and update `CLOUDFLARE_MODEL`.
- **Whisper is slow**: use a smaller `WHISPER_MODEL` or set
  `WHISPER_COMPUTE=float16` on a supported GPU.
- **`ffmpeg` not found**: install FFmpeg and/or set `FFMPEG_PATH` and
  `FFPROBE_PATH`.
- **Title card render fails (`Pillow`/font missing)**: re-run
  `.\.venv\Scripts\python.exe -m pip install -e ".[dev]"` to install Pillow
  and package the bundled font. Verify
  `src/clipze_worker/assets/fonts/PlusJakartaSans-Variable.ttf` exists. The
  Worker raises a clear render error instead of silently producing clips
  without the requested banner; `clipTemplate=none` is unaffected.
- **Smart reframe always renders blur-fill**: ensure `opencv-python-headless`
  is installed (re-run `pip install -e ".[dev]"` after pulling this change) and
  that the bundled model exists under `src/clipze_worker/models/`. If
  `REFRAME_FACE_MODEL_PATH` is set, verify the path. A missing model/OpenCV logs
  one warning and does not fail the Job; `pad` mode is unaffected.
- **`open() got an unexpected keyword argument 'metadata_errors'`**: PyAV 19
  is incompatible with faster-whisper 1.2.x. Re-run
  `pip install -e ".[dev]"` so the pinned `av<19` constraint is applied.
- **Campaign Job fails with a missing asset message**: the Job's
  `campaign-logo.*`/`campaign-poster.*` copy is missing or unreadable under
  `data/jobs/<job-id>/`. Recreate the Job with a valid campaign asset; the
  Worker does not fall back to silently rendering without the requested
  overlay.
- **`DATA_DIR` mismatch**: NestJS and the Worker must point at the same
  directory. The Worker receives paths relative to `DATA_DIR`.
