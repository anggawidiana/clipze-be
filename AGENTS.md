# AGENTS.md

This repository contains the Clipze backend. Read this file before making changes.

## Project

- Project: Clipze Backend (`clipze-be`).
- Scope: Backend repository only. The frontend is maintained separately and must not be implemented in this repository.
- Architecture source of truth: follow the approved [Clipze PRD](https://github.com/anggawidiana/clipze-docs/blob/master/docs/prd.md) and `ARCHITECTURE.md`. If this file conflicts with either, stop and ask for clarification rather than choosing an interpretation.
- Backend API and Job management: NestJS with TypeScript.
- Database: PostgreSQL, accessed through Prisma ORM. Do not assume Prisma is already installed or configured in the current NestJS app; inspect the repository before using it.
- Media/AI processing: a separate Python Worker process/service, planned under this backend repository. The `worker/` directory and its implementation may not exist yet.
- Job queue: in-memory queue managed by NestJS; process jobs sequentially for the MVP.
- File storage: shared local filesystem under `data/jobs/<job-id>`.
- Worker communication: internal HTTP between NestJS and the Python Worker. Internal endpoints are not public frontend APIs.
- MVP pipeline integrations: yt-dlp, Whisper, Cloudflare Workers AI (LLM via HTTPS API), FFmpeg/ffprobe (including libass for subtitle burn-in), OpenCV (YuNet face detection for smart reframe and campaign logo placement, bundled ONNX model), Pillow and bundled Plus Jakarta Sans font (SIL OFL 1.1) for subtitle layout, the `title_card` banner, and campaign CTA overlay.
- Campaign Kit (PRD v2.2, US-27): reusable campaign records in PostgreSQL (`campaigns`) managed via `/api/campaigns` and NestJS `src/campaigns/`; jobs may reference a campaign (`campaignId` + `campaignSnapshot`) and copy its assets into the job directory; the Worker applies campaign rules through `options.campaign`.
- Do not introduce Redis, BullMQ, object storage, a video editor, manual caption editing, per-platform captions, social-media auto-upload/auto-bio, heuristic AI fallback, or user-configurable clip count into the MVP unless the PRD is explicitly revised. Subtitle support is limited to the approved automatic fixed-preset option below (PRD v2.3, US-28).

## Repository structure and boundaries

- `nestjs/`: NestJS application. Its `package.json` is the source of truth for currently available npm scripts and dependencies. Campaign endpoints and rules live in `nestjs/src/campaigns/` and are integrated into `nestjs/src/jobs/`.
- `worker/`: Python Worker (FastAPI) with pipeline modules under `worker/src/clipze_worker/` (`models.py`, `paths.py`, `pipeline/analyze.py`, `pipeline/render.py`, `pipeline/title_card.py`, `pipeline/subtitles.py`, `pipeline/overlays.py`, `pipeline/logo_placement.py`, `pipeline/orchestrator.py`, `pipeline/media.py`).
- `data/jobs/<job-id>/`: runtime job files, including copies of campaign assets (`campaign-logo.*`, `campaign-poster.*`). Treat generated media and job data as runtime artifacts, not source code.
- `data/campaigns/<campaign-id>/`: runtime campaign asset files (`logo.<ext>`, `poster.<ext>`). `data/` is gitignored; never commit assets.
- Keep NestJS responsible for public REST endpoints, request validation, Job lifecycle and metadata, queue management, and serving preview/download responses.
- Keep media/AI pipeline execution in the separate Python Worker. Do not move that work into NestJS or make the frontend call the Worker directly.
- NestJS and Worker share the job filesystem. Do not send whole video files between services as HTTP payloads; pass job information and file paths according to the agreed internal contract.
- Do not add unrelated applications, services, tables, or infrastructure without approval.

## Commands

Run NestJS commands from the `nestjs/` directory. These commands are taken from the current `nestjs/package.json`.

| Task | Command |
| --- | --- |
| Install NestJS dependencies | `cd nestjs && npm install` |
| Dev server | `cd nestjs && npm run start:dev` |
| Build | `cd nestjs && npm run build` |
| Start production build | `cd nestjs && npm run start:prod` |
| Test | `cd nestjs && npm run test` |
| Watch tests | `cd nestjs && npm run test:watch` |
| E2E test | `cd nestjs && npm run test:e2e` |
| Test coverage | `cd nestjs && npm run test:cov` |
| Lint | `cd nestjs && npm run lint` |
| Format source and test files | `cd nestjs && npm run format` |

- The NestJS project currently uses npm, Vitest, Oxlint, and Prettier.
- There is no `typecheck` script in the current `nestjs/package.json`. Do not invent or document `npm run typecheck`.
- Python Worker install, run, lint, and test commands have not yet been established. Inspect its actual configuration when it exists; do not invent commands or add tooling without approval.
- Do not assume root-level npm scripts exist.

## Product and architecture rules

- One submitted source video corresponds to one Job. In the MVP, a Job also represents the item shown in My Projects; do not create a separate Project model without an approved requirement.
- A Job may produce zero or more Clips. Each Clip belongs to exactly one Job.
- Job statuses: `queued`, `running`, `done`, `error`.
- Job stages: `prepare`, `transcribe`, `analyze`, `render`, `done`.
- Job progress is a percentage from 0 to 100.
- Clip score is on a 1–10 scale. The initial minimum score threshold is 7/10; keep configurable values aligned with the PRD and do not silently change the threshold.
- Supported input types are uploaded video and public video URL.
- Processing options and validation must follow the PRD. Do not add a clip-count input.
- Transcription uses Whisper and includes word-level timestamps.
- Moment selection uses a Cloudflare Workers AI chat model through its HTTPS API. Do not add heuristic fallback or alternative AI providers as an automatic alternative.
- Rendering uses FFmpeg/ffprobe and produces H.264/AAC output according to the selected aspect ratio, framing mode, and duration options.
- Framing mode: `framingMode` is `pad` (legacy letterbox; default API/DB and for Worker payloads missing the field), `smart` (hybrid automatic smart reframe per shot; default frontend form), or `blur` (whole-clip blur-fill: the full source frame fitted without zoom over a blurred background from the same video; no face/scene detection). Smart reframe must never fail a Job: detection/analysis errors fall back to `pad` or blur-fill while `Cancelled`/`JobAborted` still propagate. Do not add active-speaker/diarization, manual crop/zoom/focus controls, or extra zoom beyond the fill crop.
- Clip template: `clipTemplate` is `none` (no text overlay; default API/DB/frontend and for Worker payloads missing the field) or `title_card`. Only `title_card` renders a solid white full-width banner burned into the video at the top (`~12%` of canvas height), black centered text, bundled Plus Jakarta Sans font, medium padding, max 3 lines; framing stays `pad`/`smart`/`blur`. For non-campaign jobs the banner is static for the whole clip; for campaign jobs with `hookMaxPercent` (10–100, minimum 1 second), the banner is only visible during the initial percentage of clip duration (`hookMaxPercent` is ignored when `clipTemplate=none` or absent). When `clipTemplate=title_card` (or when a campaign `captionMode=template` template needs `{hook}`), the same per-chunk LLM call conditionally requests `hook_title` per clip (Bahasa Indonesia, hard max 64 characters, one sentence, no emoji/hashtags/quotes/ALL CAPS, truthful to the clip, no spoilers, no clichés); otherwise prompt and schema are unchanged. `hook_title` is displayed only in the burned-in banner (and inserted into caption templates) and must not be stored in the database, returned by the API, or added to callbacks; fallback banner/template hook text is `hook_title` → `title` → `Klip N` without discarding the clip. Banner placement is fixed at the top; do not add position/color/font controls, manual text editing, a template editor/page, re-render, or switching templates after a Job is done. The template is chosen only when creating a Job through `POST /api/jobs`; existing Jobs and payloads without `clipTemplate` behave as `none`.
- Subtitle preset (PRD v2.3, US-28): `subtitlePreset` is `none` (no subtitle; default API/DB and for Worker payloads missing the field), `bold` (default frontend form), `clean`, or `classic`. One preset is chosen when creating a Job and applies to every clip; there is no manual text/timing/position/font/color editor, no template/subtitle page, no re-render, no switching after Job creation, and no backfill or re-render of old Jobs. Phase 1 guarantees Indonesian/English (`id`/`en`) only: if the detected transcript language is unsupported, the Worker logs a warning, skips subtitles, and keeps the Job successful. Subtitles reuse existing Whisper word timestamps from `transcript.json` (no second transcription, LLM call, or new dependency) and the bundled Plus Jakarta Sans font (Latin only); the Worker generates per-clip ASS temp files (`.sub-NN.ass`) and burns them in through FFmpeg libass (`subtitles=...`) in the same encode pass. Fixed style rules: `bold` uppercase, ~7% of short side, bold weight with thick outline + shadow, white fill with active spoken word highlighted lime `#A3E635`, 1–3 words/page; `clean` sentence case, ~5.2%, semi-bold with subtle outline/shadow, no box/highlight, up to 6 words/page; `classic` sentence case, ~4.5%, semi-bold white on a translucent dark box, no highlight, up to 10 words/page; all presets max 2 lines, width ≤84%, bottom-center with safe bottom margins 23% (portrait 9:16), 9% (landscape 16:9), 11% (square 1:1). Layer order is base/framing → subtitle → title card → logo → poster → CTA. When CTA is active (`full` = whole clip, `end` = last 4 seconds), the subtitle band moves above the CTA's actual rendered box (`content_top`, gap 2% of short side) while staying below the top safe area. When a campaign poster exists, subtitles are hidden during the poster window (last 4 seconds; a clip ≤4s with a poster gets no subtitles). Subtitle generation/write/render failure must fail the Job (`RenderError` with a clear error), never silently produce a clip without subtitles; `.sub-NN.ass` is always cleaned up in `finally`. `subtitlePreset=none` and old Jobs keep unchanged output. Do not add SRT sidecars, campaign subtitle defaults/locking, extra presets, or claims of broader language/script support (Phase 2). The `title_card` option is an automatic hook banner template, not an editor or manual text control.
- Caption posting & hashtags (PRD v2.1, US-26): every new Job, for all `clipTemplate` values, always gets per-clip `caption` (`Clip.caption`, nullable text) and `hashtags` (`Clip.hashtags`, `TEXT[]`, default `[]`, 0–10 items). They are generated in the same per-chunk LLM analysis call as `title`/`reason`/`score` (no second call, no new form field, Job option, toggle, endpoint, env var, or dependency). Prompt asks for a Bahasa Indonesia post caption (not a video subtitle; target 120–220 chars, hard max 300 AI chars; no emoji/hashtags/wrapping quotes) and 6–10 lowercase `#` hashtags (max 10 tags, max 30 chars after `#`). `caption` and `hashtags` must stay optional properties (not in JSON schema `required`); empty/invalid values fall back to `caption: null` and/or `hashtags: []` without discarding the clip or failing the Job. For URL Jobs (`inputType=url` with `sourceUrl`), the Worker appends `\n\nSumber: <sourceUrl>` to a non-null AI caption (upload Jobs get no credit line) and keeps the total callback caption ≤ 1000 characters by trimming the AI part first. `ClipCallback` and the NestJS DTO validate `caption` max 1000 chars, `hashtags` max 10 items @ max 31 chars (incl. `#`); old payloads without these fields are stored as `null`/`[]`. `hook_title` remains burn-in only and is not stored. Clip API responses (`GET /api/jobs/{id}`, `/clips`, `/clips/{clipId}`) include `caption` and `hashtags`; old Jobs are not backfilled. The UI is read-only/copy-only (no caption editor, manual edit, per-platform variants, regenerate, or auto-upload). `GET /api/jobs/{id}/download` always includes `captions.txt` (UTF-8, clips ordered by `order`, placeholder `(Caption belum tersedia untuk klip ini.)` when a clip has neither caption nor hashtags); `captions.txt` is built in memory at ZIP request time and is not stored in `data/jobs/<job-id>/`. Deploy NestJS (with the additive migration and DTO fields) before or together with the Worker because `ValidationPipe` uses `forbidNonWhitelisted`.
- Campaign Kit (PRD v2.2, US-27): campaigns are data-driven and generic. Do not add campaign-specific names, branches, or hardcoded logic in NestJS or Worker unless the PRD is explicitly revised. Campaign fields and limits: `name` 1–80 chars, `brief` 1–4000 chars, `minDurationSeconds`/`maxDurationSeconds` integers 5–180 with `min < max`, `requiredHashtags` 0–10 normalized lowercase `#` tags (max 30 chars after `#`), `captionMode` `ai`/`template` (template requires non-empty `captionTemplate` ≤1000 chars and preserves newlines/emoji; `{hook}` is replaced with the AI hook), optional `ctaText` ≤160 chars normalized without emoji/symbols, `ctaTiming` `end` (default, last 4 seconds) or `full`, optional `hookMaxPercent` 10–100, `postingChecklist` ≤10 items × 200 chars, optional `logo` (PNG/JPEG/WebP ≤5 MB) and `poster` (PNG/JPEG/WebP ≤10 MB). Campaign assets live in `data/campaigns/<campaign-id>/` and are served only via `/api/campaigns/{id}/logo|poster`; validate extension, MIME, and magic bytes, never expose filesystem paths. No new dependencies, environment variables, or services; overlay positions/sizes/colors/fonts are fixed constants (no editor controls).
- Job + campaign snapshot/copy: `POST /api/jobs` accepts optional `campaignId` (12 hex). When present, NestJS ignores `durationSeconds` (stored `null`), snapshots the campaign configuration into `Job.campaignSnapshot` (`JSONB`, `version: 1`, including `brief` and copied asset basenames), copies assets to `data/jobs/<id>/campaign-logo.<ext>`/`campaign-poster.<ext>`, and fails cleanly with `CAMPAIGN_ASSET_UNAVAILABLE` (cleaning the job directory) if copying fails. `Job.campaignId` is a nullable FK with `ON DELETE SET NULL`; editing/deleting a campaign must never mutate existing Jobs or their assets, and deleting a Job must not delete the campaign. API responses expose `campaignId`/`campaignName` on summaries and `campaign` on detail (`JobCampaignResponse` with `id` nullable when the source campaign was deleted; no `brief` or internal filenames). Legacy/non-campaign Jobs stay `campaignId: null`, `campaignSnapshot: null`, `campaign: null` and behave like v1.3.0. Old Jobs are never backfilled or re-rendered.
- Worker campaign contract: `options.campaign` is always sent by NestJS (`null` for non-campaign) with `name`, `brief`, `minDurationSeconds`, `maxDurationSeconds`, `requiredHashtags`, `captionMode`, `captionTemplate`, `ctaText`, `ctaTiming`, `hookMaxPercent`, `logoFile`, `posterFile` (basenames only; no checklist/campaignId/version). Worker Pydantic model ignores unknown fields and accepts payloads without `campaign`. For campaign jobs: brief is inserted into the same per-chunk LLM analysis call as guarded editorial context (no second AI call, format/schema/language/score rules unchanged); clip duration is enforced strictly (`min <= duration <= max`, no tolerance) while non-campaign jobs keep the ±30% preset tolerance; `requiredHashtags` are merged deterministically at the front of AI hashtags without case-insensitive duplicates and total ≤10; `captionMode=template` uses the template with `{hook}` substituted, keeps `\n\nSumber: <sourceUrl>` for URL jobs, and caps the final caption at 1000 UTF-16 code units by trimming the AI/template part first; `captionMode=ai` uses the campaign brief for AI captions and ignores `captionTemplate`.
- Campaign overlay order and timing (Worker `pipeline/overlays.py`, `pipeline/logo_placement.py`, `pipeline/subtitles.py`): base/framing → subtitle (if `subtitlePreset` is active; shifted above the active CTA and not drawn during the poster window) → title card (if `title_card`, optionally time-limited by `hookMaxPercent`) → logo (top-left/right auto-selected via YuNet sampling of up to 8 frames to avoid faces, default/fallback top-right; width 16%, max height 10%, margin 4%; face detection errors never fail the Job) → poster (full-frame last 4 seconds, black letterbox if aspect differs) → CTA (Pillow PNG: white text on translucent black rounded box, bottom-center, offset 16% of canvas height, width ≤82%, max 3 lines, last 4 seconds for `end` or whole clip for `full`, above poster). Overlays must not change duration, audio, codec, or dimensions; thumbnail is captured mid-clip after overlays. Missing/corrupt campaign assets during render fail the Job with a clear error (no crash). These constants are fixed; do not add editor controls or per-campaign overlay styling.
- Posting checklist is read-only/copy-only in the frontend (not sent to the Worker, no input/checkbox editing, no auto-posting, no bio/link changes, no auto-tagging/following). Campaign brief only guides the AI; do not guarantee do/don't compliance, external/premium hooks, or a “face within first 10s” rule. No multi-source jobs, template placeholders other than `{hook}`, or caption platform variants.
- Deploy order for Campaign Kit: deploy the updated Worker **before** NestJS. The old Worker uses Pydantic `extra="ignore"` and would silently drop `options.campaign` from the new NestJS, losing campaign brief/overlays/strict duration; the new Worker accepts payloads without `campaign` unchanged. Then deploy the additive Prisma migration (`20261228145026_add_campaign_kit`) and NestJS, then frontend.
- Deploy order for subtitle preset Phase 1: deploy the updated Worker **before** NestJS/migration and frontend. The old Worker ignores `options.subtitlePreset` (`extra="ignore"`), so Jobs created with a preset would render without subtitles even though NestJS stored the preset; the new Worker treats payloads without the field as `none`. Deploy the additive Prisma migration (`20261230000000_add_job_subtitle_preset`, enum `SubtitlePreset` + `jobs.subtitlePreset` default `none`) and NestJS next, then frontend. New NestJS must be live before the frontend because `ValidationPipe` uses `forbidNonWhitelisted` and old NestJS would reject `subtitlePreset`. No new environment variable, dependency, or service; FFmpeg must support libass. Old Jobs stay `none` with no backfill or re-render.
- The API is the source of truth for Job state. The frontend obtains state from NestJS, including through polling; it must not communicate with the Worker directly.
- NestJS serves clip preview and download endpoints. Generate stream/download URLs through the API; do not expose filesystem paths to the frontend.
- Store Job and Clip metadata in PostgreSQL through Prisma. Store video and generated media files on the local shared filesystem, not in the database.
- Job deletion is allowed through `DELETE /api/jobs/{id}` (hard delete of the Job row, its Clips, and the `data/jobs/<job-id>` directory). Keep the directory and metadata consistent, remove the directory before the database row, and reject deletion while the Job is `running` (409).
- Follow the agreed retention behavior and environment configuration in the PRD/architecture. Do not invent defaults for unresolved retention or cleanup behavior.

## Code style and implementation

- Follow the existing TypeScript, NestJS, and module conventions in neighbouring files.
- Keep TypeScript types explicit. Do not use `any` unless there is a specific, documented reason.
- Keep controllers focused on HTTP concerns; put business logic in the appropriate service/provider.
- Validate and normalize external input at API boundaries using the validation approach already present in the repository.
- Handle expected failures with clear, user-facing Indonesian error messages where the PRD requires them. Never expose stack traces, secrets, internal paths, or raw implementation details in public API responses.
- Keep internal Worker endpoints separate from public API endpoints. Do not expose internal callbacks or dispatch endpoints to the frontend.
- Do not assume the Worker communication payload, authentication mechanism, retry policy, timeout, or exact endpoint paths unless they are already defined in the current implementation or approved architecture.
- Read configuration from environment variables. Never hardcode secrets, credentials, machine-specific paths, or private URLs.
- Do not silently add dependencies. Ask first and explain why an existing dependency or standard-library option is insufficient.
- Do not change API contracts, database schema, Job state transitions, filesystem layout, or processing behavior without checking the PRD and `ARCHITECTURE.md`.
- Keep changes focused and reviewable. Do not refactor unrelated code while implementing a feature or fixing a bug.
- Follow naming conventions already used by the project.

## Data, files, and generated artifacts

- Do not store binary video files in PostgreSQL.
- Use the Job directory under `data/jobs/<job-id>` for source and generated files, following the agreed file layout, and `data/campaigns/<campaign-id>/` for campaign assets. Runtime data under `data/` is gitignored; never commit it.
- Keep filesystem paths internal to the backend/Worker. API responses should expose API URLs or other approved public metadata, not local paths. Never expose `Job.campaignSnapshot.brief` or internal asset filenames through Job APIs.
- Treat `transcript.json` and rendered media as generated job artifacts, not hand-maintained source files.
- Do not delete or overwrite user/job data as part of unrelated development tasks.
- Do not modify already-applied database migrations. If a schema change is needed, explain the reason and migration impact before proceeding.
- Do not edit generated Prisma client files or other generated output manually.

## Boundaries

Do not change these without a human deciding first.

- Product scope or acceptance criteria in the PRD.
- The architecture decisions documented in `ARCHITECTURE.md`, including the in-memory sequential queue, separate Python Worker, internal HTTP communication, and shared local filesystem.
- Public API request/response contracts (including `/api/campaigns` and campaign fields on Job responses).
- Campaign Kit product rules, field limits, overlay constants, duration strictness, caption template behavior, hashtag merge rules, snapshot semantics, or the Worker-before-NestJS deploy order.
- Subtitle preset rules, accepted presets/defaults, fixed style constants, safe-area/layer order, CTA shift and poster hiding behavior, Phase 1 `id`/`en` language scope, subtitle failure/cleanup behavior, or the Worker-before-NestJS subtitle deploy order.
- Turning the posting checklist into an editor or automation (auto-posting, auto-bio, auto-tag) or adding campaign overlay editor controls.
- Job statuses, stages, lifecycle semantics, or Clip scoring rules.
- Database schema design or already-applied migrations.
- Worker-to-NestJS communication contract, including endpoint paths, payloads, authentication, timeout, and retry behavior when not already specified.
- Environment variable names/defaults when they affect documented deployment or processing behavior.
- Dependency additions, infrastructure services, and package-manager changes.
- Files in `node_modules/`, build output, generated clients, or runtime job-data directories.

## Testing

- NestJS unit/integration tests use Vitest; E2E tests use the configured `vitest.config.e2e.ts`.
- Run the relevant tests and lint command before declaring a NestJS change complete.
- Add or update tests for new behavior, especially Job lifecycle, validation, queue behavior, Worker callbacks, file handling, and error handling.
- Test failure is a blocker. Fix the cause; do not skip, weaken, or delete tests merely to make the suite pass.
- Do not claim Python Worker tests were run until a Worker test setup exists and the tests have actually been executed.
- For changes spanning NestJS and Worker, verify both sides of the agreed communication contract and the end-to-end Job flow where the available test setup permits it.
- For subtitle changes, test preset validation/defaults/persistence/dispatch, ASS generation and escaping, safe-area/layout limits, CTA shift and poster cutoff, unsupported-language skip, failure propagation, temp `.sub-NN.ass` cleanup, and FFmpeg burn-in graph/layer order.

## Git workflow

- Use Conventional Commits: `feat:`, `fix:`, `chore:`, `docs:`, and other appropriate Conventional Commit types.
- Keep one logical change per commit. Do not bundle unrelated refactors with a feature or bug fix.
- Do not commit directly to the default branch unless explicitly instructed.
- Do not commit secrets, `.env` files, generated media, runtime job data, or local environment artifacts.
