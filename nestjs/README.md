<p align="center">
  <a href="http://nestjs.com/" target="blank"><img src="https://nestjs.com/img/logo-small.svg" width="120" alt="Nest Logo" /></a>
</p>

[circleci-image]: https://img.shields.io/circleci/build/github/nestjs/nest/master?token=abc123def456
[circleci-url]: https://circleci.com/gh/nestjs/nest

  <p align="center">A progressive <a href="http://nodejs.org" target="_blank">Node.js</a> framework for building efficient and scalable server-side applications.</p>
    <p align="center">
<a href="https://www.npmjs.com/~nestjscore" target="_blank"><img src="https://img.shields.io/npm/v/@nestjs/core.svg" alt="NPM Version" /></a>
<a href="https://www.npmjs.com/~nestjscore" target="_blank"><img src="https://img.shields.io/npm/l/@nestjs/core.svg" alt="Package License" /></a>
<a href="https://www.npmjs.com/~nestjscore" target="_blank"><img src="https://img.shields.io/npm/dm/@nestjs/common.svg" alt="NPM Downloads" /></a>
<a href="https://circleci.com/gh/nestjs/nest" target="_blank"><img src="https://img.shields.io/circleci/build/github/nestjs/nest/master" alt="CircleCI" /></a>
<a href="https://discord.gg/G7Qnnhy" target="_blank"><img src="https://img.shields.io/badge/discord-online-brightgreen.svg" alt="Discord"/></a>
<a href="https://opencollective.com/nest#backer" target="_blank"><img src="https://opencollective.com/nest/backers/badge.svg" alt="Backers on Open Collective" /></a>
<a href="https://opencollective.com/nest#sponsor" target="_blank"><img src="https://opencollective.com/nest/sponsors/badge.svg" alt="Sponsors on Open Collective" /></a>
  <a href="https://paypal.me/kamilmysliwiec" target="_blank"><img src="https://img.shields.io/badge/Donate-PayPal-ff3f59.svg" alt="Donate us"/></a>
    <a href="https://opencollective.com/nest#sponsor"  target="_blank"><img src="https://img.shields.io/badge/Support%20us-Open%20Collective-41B883.svg" alt="Support us"></a>
  <a href="https://twitter.com/nestframework" target="_blank"><img src="https://img.shields.io/twitter/follow/nestframework.svg?style=social&label=Follow" alt="Follow us on Twitter"></a>
</p>
  <!--[![Backers on Open Collective](https://opencollective.com/nest/backers/badge.svg)](https://opencollective.com/nest#backer)
  [![Sponsors on Open Collective](https://opencollective.com/nest/sponsors/badge.svg)](https://opencollective.com/nest#sponsor)-->

## Description

[Nest](https://github.com/nestjs/nest) framework TypeScript starter repository.

## Project setup

```bash
$ npm install
```

## Database setup (PostgreSQL + Prisma 7)

Local PostgreSQL runs in Docker through the compose file at the repository root:

```bash
# from the repository root
$ docker compose up -d db
```

Create the environment file and make sure `DATABASE_URL` matches the container
credentials:

```bash
$ cp .env.example .env
```

Apply the migrations and generate the Prisma Client. The client is generated
into `src/generated/prisma` and is not committed:

```bash
$ npm run prisma:migrate
$ npm run prisma:generate
```

| Command | Description |
| --- | --- |
| `npm run prisma:migrate` | Create and apply a migration in development |
| `npm run prisma:deploy` | Apply existing migrations |
| `npm run prisma:generate` | Regenerate the Prisma Client |
| `npm run prisma:studio` | Open Prisma Studio |

## API

All public endpoints use the `api` prefix (configurable through `API_PREFIX`)
and return a consistent JSON envelope.

Success:

```json
{ "success": true, "data": {}, "meta": null }
```

Error:

```json
{
  "success": false,
  "error": { "code": "JOB_NOT_FOUND", "message": "Job tidak ditemukan." }
}
```

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/api/jobs/source-preview` | Best-effort source title + thumbnail for Pre-processing (no Job created) |
| `POST` | `/api/jobs` | Create a Job from a video file or public URL |
| `GET` | `/api/jobs?page=1&limit=20` | List Jobs for My Projects |
| `GET` | `/api/jobs/:id` | Job status, progress, and clips |
| `GET` | `/api/jobs/:id/clips` | List the clips of a Job |
| `GET` | `/api/jobs/:id/clips/:clipId` | Clip detail with preview/download URLs |
| `GET` | `/api/jobs/:id/clips/:clipId/stream` | Stream a rendered clip (supports `Range`) |
| `GET` | `/api/jobs/:id/clips/:clipId/download` | Download a rendered clip |
| `GET` | `/api/jobs/:id/download` | Download a ZIP of all rendered clips plus `captions.txt` |
| `GET` | `/api/jobs/:id/thumbnail` | Job thumbnail |
| `DELETE` | `/api/jobs/:id` | Permanently delete a Job with its clips and files |
| `GET` | `/api/campaigns` | List Campaign Kit campaigns |
| `POST` | `/api/campaigns` | Create a campaign (JSON or multipart with optional logo/poster) |
| `GET` | `/api/campaigns/:id` | Campaign detail |
| `PATCH` | `/api/campaigns/:id` | Partially update a campaign and/or its assets |
| `DELETE` | `/api/campaigns/:id` | Delete a campaign and its asset directory (existing Jobs keep their snapshot) |
| `GET` | `/api/campaigns/:id/logo` | Serve a campaign logo |
| `GET` | `/api/campaigns/:id/poster` | Serve a campaign poster |

### Create a Job

`POST /api/jobs` accepts exactly one source:

- `multipart/form-data` with a `file` field containing an MP4, MOV, MKV, WEBM,
  or M4V video, or
- JSON / form data with a public HTTP/HTTPS `sourceUrl`.

Optional processing options:

| Field | Allowed values |
| --- | --- |
| `durationSeconds` | `15`, `30`, `60` |
| `language` | `auto`, `id`, `en` |
| `aspectRatio` | `9:16`, `1:1`, `16:9` |
| `framingMode` | `pad` (default), `smart`, `blur` |
| `clipTemplate` | `none` (default), `title_card` |
| `subtitlePreset` | `none` (default), `bold`, `clean`, `classic` |
| `campaignId` | Optional 12-hex campaign id; `null`/empty = no campaign |

When `campaignId` is present, the backend loads the campaign (400
`Campaign yang dipilih tidak ditemukan.` if it does not exist), ignores
`durationSeconds` (stored as `null`), copies the campaign logo/poster into the
Job directory (`campaign-logo.<ext>`/`campaign-poster.<ext>`), and stores a
snapshot of the campaign configuration in `Job.campaignSnapshot`. If an asset
cannot be copied the Job is rejected and its directory cleaned up
(`CAMPAIGN_ASSET_UNAVAILABLE`). Editing or deleting a campaign afterwards does
not change existing Jobs; deleting the campaign only sets `Job.campaignId` to
`null` (`ON DELETE SET NULL`) while the snapshot and Job asset copies remain.
Job summary responses include `campaignId` and `campaignName` (nullable); Job
detail responses add `campaign: JobCampaignResponse | null` with `{ id, name,
minDurationSeconds, maxDurationSeconds, requiredHashtags, captionMode,
ctaText, ctaTiming, hasLogo, hasPoster, hookMaxPercent, postingChecklist }`
(`id` is `null` when the source campaign was deleted; `brief` and internal
asset file names are never returned). Non-campaign and legacy Jobs return
`campaign: null` and behave as before.

`framingMode=smart` renders each shot with automatic hybrid framing: a
static/group crop when all faces fit the full target-ratio crop, a crop that
follows a single moving subject (no extra zoom), or blur-fill (full frame over a
blurred copy of the same video) when faces are far apart or none are detected.
Detection/planning failures fall back to `pad`/blur-fill and never fail the Job.
`framingMode=blur` applies blur-fill to the whole clip (full frame without zoom
over a blurred copy of the same video) with no face/scene detection.
Job responses (detail and list) also include `framingMode`.

`clipTemplate=title_card` renders a white full-width banner at the top of each
clip with a centered black AI-generated hook title (Bahasa Indonesia, max 64
characters, max 3 lines, static for the clip) and the thumbnail inherits it.
The hook is displayed only in the video and is not stored or returned by the
API. Banner text falls back to the clip `title`, then `Klip N`, when the hook
is missing/invalid. `clipTemplate` is persisted with the Job and included in
detail and list responses; the default is `none`. Unsupported values return
HTTP 400. A template is chosen only at creation time; there is no re-render or
template-switch endpoint.

`subtitlePreset` selects burned-in subtitles for every clip in the Job:
`none` (no subtitles), `bold` (uppercase, large, white with thick outline,
active spoken word highlighted in lime), `clean` (sentence case, subtle
outline, no word highlight), or `classic` (sentence case on a translucent dark
box). It is persisted on the Job (default `none`) and included in detail and
list responses; unsupported values return HTTP 400. The frontend form defaults
to `bold`, while API/DB and payloads without the field behave as `none`. The
Worker applies the preset using the existing Whisper word timestamps; no
second transcription, LLM call, manual text/timing/position control, re-render,
or backfill of old Jobs is involved. Phase 1 supports `id`/`en` transcripts;
other detected languages skip subtitles while the Job still succeeds.

Retry is a new `POST /api/jobs` request. The failed Job is left unchanged.

Uploads are written to `DATA_DIR/tmp` first and moved to
`DATA_DIR/jobs/<job-id>/source.<ext>` after validation. Unsupported file types
return HTTP 415; files above `MAX_UPLOAD_MB` return HTTP 413.

Clip downloads use the stored file name (`clip-NN.mp4`). The ZIP endpoint
returns 404 until the Job has at least one rendered clip. A finished Job's ZIP
always contains `captions.txt` in addition to the mp4 files: UTF-8 text with a
Clipze/Job header and, per clip ordered by `order`, the clip heading, caption,
and hashtags joined with spaces. Clips without caption and hashtags get the
placeholder `(Caption belum tersedia untuk klip ini.)`. The file is built in
memory per download request and is not stored under `DATA_DIR/jobs`.

Clip responses (`GET /api/jobs/:id`, `/api/jobs/:id/clips`, and
`GET /api/jobs/:id/clips/:clipId`) include `caption` (`string | null`) and
`hashtags` (`string[]`, 0–10 items). Both are produced by the Worker during the
same analysis call for every new Job; URL Jobs include a trailing
`Sumber: <sourceUrl>` line in `caption`, while upload Jobs do not. Old Jobs have
`caption: null` and `hashtags: []` (no backfill). There is no caption editing
endpoint.

### Job lifecycle

`POST /api/jobs` stores the Job as `queued` and adds it to the in-memory queue,
which processes one Job at a time. When `WORKER_URL` is set, NestJS moves the
Job to `running` and calls the Python Worker. Without `WORKER_URL`, Jobs stay
`queued` and a warning is logged.

The queue waits for the Worker's terminal callback before starting the next
Job, so a Worker that never reports back is failed by
`WORKER_JOB_TIMEOUT_MS`.

### Retention

There is no TTL and no automatic deletion. Jobs and rendered files stay in
PostgreSQL and `DATA_DIR/jobs/<job-id>` until removed manually through
`DELETE /api/jobs/:id` (rejected with 409 while the Job is `running`). Campaign
assets in `DATA_DIR/campaigns/<campaign-id>/` are removed when the campaign is
deleted; deleting a Job never deletes a campaign, and deleting a campaign never
deletes Job asset copies. After a successful render the Worker deletes
`source.*`; a failed Job keeps its source file. `source-thumbnail.jpg` is
reported as the Job thumbnail while it is processing and deleted after a
successful render, when `thumbnail.jpg` replaces it. `transcript.json`, clips,
and `thumbnail.jpg` are kept, along with `campaign-logo.*`/`campaign-poster.*`
copies for campaign Jobs. Upload Jobs get an initial title from the original
file name (without extension); URL Jobs get the source video title reported by
the Worker during `prepare`. A completed Job keeps that title; the Worker's
clip title is only used as a fallback when no title was set earlier.

### Internal Worker API

Endpoints under `/internal/source-preview` are called by NestJS on the Worker
(not mounted in NestJS). The Worker also calls back the NestJS endpoints below.
These endpoints are not public API: they require the `X-Internal-Token` header
matching `INTERNAL_API_TOKEN`.

| Method | Path | Body |
| --- | --- | --- |
| `POST` | `{WORKER_URL}/internal/source-preview` | `{ url }` → `{ title?, thumbnailUrl? }` (best-effort, no Job or files) |
| `POST` | `/internal/jobs/:id/progress` | `{ stage, progress, sourceDurationSeconds?, title?, thumbnailPath? }` |
| `POST` | `/internal/jobs/:id/clips` | `{ clips: [{ order, title?, reason?, score, startSeconds, endSeconds, fileName, caption?, hashtags? }] }` — `caption` max 1000 chars, `hashtags` max 10 items @ max 31 chars; omitted fields are stored as `null`/`[]` |
| `POST` | `/internal/jobs/:id/complete` | `{ title?, thumbnailPath?, engine? }` |
| `POST` | `/internal/jobs/:id/fail` | `{ message }` |

NestJS calls `POST {WORKER_URL}/internal/jobs` with
`{ jobId, inputType, sourcePath, sourceUrl, options }`, where `options` includes
`durationSeconds`, `language`, `aspectRatio`, `framingMode`, `clipTemplate`,
`subtitlePreset`, and `campaign` (always sent: `null` for non-campaign Jobs,
otherwise `{ name,
brief, minDurationSeconds, maxDurationSeconds, requiredHashtags, captionMode,
captionTemplate, ctaText, ctaTiming, hookMaxPercent, logoFile, posterFile }`
with plain asset basenames; the checklist, campaign id, and snapshot version
are not sent). `sourcePath` is relative
to `DATA_DIR` (`jobs/<job-id>/source.<ext>`); media files are never sent over
HTTP. `sourceDurationSeconds` is only used to enforce `MAX_VIDEO_MINUTES` and is
not persisted, so the clip duration option (`durationSeconds`) is preserved.
The Worker may also receive `POST /internal/jobs/:id/cancel` when NestJS
stops a Job (for example a video longer than `MAX_VIDEO_MINUTES`).

Deploy NestJS (including the additive `add_clip_caption` migration that adds
`clips.caption` and `clips.hashtags`) before or together with the Worker. The
global `ValidationPipe` uses `forbidNonWhitelisted`, so an old NestJS rejects
callbacks containing `caption`/`hashtags` with HTTP 400. A new NestJS still
accepts old Worker payloads without those fields.

### Campaign Kit

Campaigns are reusable, data-driven clipping briefs stored in PostgreSQL and
managed through `/api/campaigns`. The migration
`20261228145026_add_campaign_kit` is additive: it creates the `campaigns` table
and enums `CampaignCaptionMode`/`CampaignCtaTiming`, and adds nullable
`jobs.campaignId` (FK to `campaigns.id`, `ON DELETE SET NULL`, indexed) and
`jobs.campaignSnapshot` (`JSONB`). Old Jobs keep `null` for both columns; there
is no backfill or re-render.

| Field | Rules |
| --- | --- |
| `name` | Required, trimmed, 1–80 characters |
| `brief` | Required, trimmed, 1–4000 characters |
| `minDurationSeconds` / `maxDurationSeconds` | Integers 5–180, `min < max`; enforced strictly by the Worker for campaign Jobs |
| `requiredHashtags` | Optional array (0–10 after case-insensitive dedupe); normalized lowercase with `#`, letters/numbers/underscore only, max 30 chars after `#` |
| `captionMode` | `ai` (default) or `template` |
| `captionTemplate` | Required non-blank when `captionMode=template`; max 1000 chars; newlines and emoji preserved; `{hook}` is replaced by the AI hook |
| `ctaText` | Optional, max 160 chars after trimming/removing emoji and symbols |
| `ctaTiming` | `end` (default, last 4 seconds) or `full` (whole clip) |
| `hookMaxPercent` | Optional integer 10–100; limits the `title_card` banner duration |
| `postingChecklist` | Optional array of up to 10 non-empty items, each max 200 chars; read-only in the UI, not sent to the Worker |
| `logo` file | Optional PNG/JPEG/WebP, max 5 MB; validated by extension, MIME, and magic bytes |
| `poster` file | Optional PNG/JPEG/WebP, max 10 MB; validated by extension, MIME, and magic bytes |

Validation errors use Indonesian messages defined in
`src/campaigns/campaign-rules.ts`. `/api/campaigns` accepts JSON or
`multipart/form-data`; in multipart, `requiredHashtags` and `postingChecklist`
are JSON-encoded strings, numeric fields are strings, and nullable fields
(`captionTemplate`, `ctaText`, `hookMaxPercent`) accept an empty string to
clear. `PATCH` only changes supplied fields (`requiredHashtags` and
`postingChecklist` replace the whole list). File fields are `logo` and `poster`
(`FileFieldsInterceptor`, max 2 files, multer limit 10 MB per file, logo > 5 MB
rejected in the service); `removeLogo=true`/`removePoster=true` delete the
asset unless a new upload is sent; temporary uploads are cleaned up on any
validation failure. Assets live at `DATA_DIR/campaigns/<campaign-id>/logo.<ext>`
and `poster.<ext>` and are served only via `/api/campaigns/:id/logo|poster`
(with `Cache-Control: no-store`).

Error contract: `CAMPAIGN_NOT_FOUND` (404 on campaign endpoints), 400
`campaignId tidak valid.` when a Job `campaignId` is not 12 hex, 400
`Campaign yang dipilih tidak ditemukan.` on `POST /api/jobs`, 415
`Format logo/poster tidak didukung. Gunakan PNG, JPG, atau WebP.` for
unsupported asset formats, 413 for oversize assets or files, and
`CAMPAIGN_ASSET_UNAVAILABLE` if a campaign asset cannot be copied into a new
Job.

Example — create a JSON campaign:

```bash
curl -X POST http://localhost:3000/api/campaigns \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Ramadan Sale",
    "brief": "Fokus ke tips belanja hemat, hindari kalimat promosi berlebihan.",
    "minDurationSeconds": 20,
    "maxDurationSeconds": 40,
    "requiredHashtags": ["#RamadanSale", "#TipsHemat"],
    "captionMode": "template",
    "captionTemplate": "Tips hemat!\n{hook}\n\nSimpan buat nanti.",
    "ctaText": "Belanja sekarang di link bio",
    "ctaTiming": "end",
    "hookMaxPercent": 30,
    "postingChecklist": ["Cek ejaan caption", "Tag akun resmi brand"]
  }'
```

Multipart campaign with assets:

```bash
curl -X POST http://localhost:3000/api/campaigns \
  -F "name=Ramadan Sale" \
  -F "brief=Fokus ke tips belanja hemat." \
  -F "minDurationSeconds=20" \
  -F "maxDurationSeconds=40" \
  -F "captionMode=ai" \
  -F 'requiredHashtags=["#RamadanSale"]' \
  -F 'postingChecklist=["Cek ejaan caption"]' \
  -F "logo=@logo.png" \
  -F "poster=@poster.png"
```

Create a campaign Job (file upload):

```bash
curl -X POST http://localhost:3000/api/jobs \
  -F "file=@video.mp4" \
  -F "aspectRatio=9:16" \
  -F "framingMode=smart" \
  -F "clipTemplate=title_card" \
  -F "subtitlePreset=bold" \
  -F "campaignId=<campaign-id>"
```

Or with a URL:

```bash
curl -X POST http://localhost:3000/api/jobs \
  -H "Content-Type: application/json" \
  -d '{ "sourceUrl": "https://example.com/video", "campaignId": "<campaign-id>" }'
```

For campaign Jobs, `durationSeconds` is ignored and saved as `null`. Updating a
campaign uses `PATCH /api/campaigns/:id` with only the changed fields; for
example `{"ctaText": ""}` clears the CTA, and `{"removePoster": true}` removes
the poster.

**Deploy order:** deploy the updated Worker **before** NestJS when enabling
Campaign Kit. The old Worker uses Pydantic `extra="ignore"` and would silently
drop `options.campaign` from the new NestJS, losing the campaign brief,
overlays, strict duration, and campaign captions. The new Worker accepts old
payloads without `campaign` unchanged. After the Worker is running, apply
`npm run prisma:deploy` (or `prisma:migrate` in development) and start the new
NestJS. No new environment variables, dependencies, or services are required.

**Subtitle preset deploy order:** deploy the updated Worker **before** the new
NestJS. The old Worker uses Pydantic `extra="ignore"` and would silently drop
`options.subtitlePreset`, producing clips without subtitles; the new Worker
accepts old payloads without `subtitlePreset` as `none`. Then apply the
additive migration `20261230000000_add_job_subtitle_preset` via
`npm run prisma:deploy` (or `prisma:migrate` in development) and start the new
NestJS, followed by the frontend. The migration only adds the `SubtitlePreset`
enum and `jobs.subtitlePreset` (default `none`); old Jobs are not backfilled.

### Environment

| Variable | Default | Description |
| --- | --- | --- |
| `DATABASE_URL` | - | PostgreSQL connection string |
| `PORT` | `3000` | HTTP port |
| `API_PREFIX` | `api` | Global route prefix |
| `CORS_ORIGIN` | `*` | Allowed origin(s), comma separated |
| `MAX_UPLOAD_MB` | `500` | Maximum upload size |
| `MAX_VIDEO_MINUTES` | `60` | Maximum source video duration |
| `DATA_DIR` | `../data` | Runtime job files, relative to `nestjs/` |
| `WORKER_URL` | - | Internal Python Worker base URL |
| `INTERNAL_API_TOKEN` | - | Shared token for the internal Worker endpoints |
| `WORKER_DISPATCH_TIMEOUT_MS` | `15000` | Timeout for the dispatch request |
| `WORKER_JOB_TIMEOUT_MS` | `7200000` | Maximum time to wait for a Job to finish |

The Python Worker reads its own variables (`WHISPER_MODEL`, `WHISPER_COMPUTE`,
`CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_MODEL`,
`LLM_CHUNK_CHARS`, `LLM_TIMEOUT_SECONDS`, `CLIP_MIN_SCORE`, and others) and
uses Cloudflare Workers AI for transcript analysis. See `worker/README.md` for
the complete list.

## Run the Python Worker

The Worker is a separate FastAPI service. It must run with the same
`INTERNAL_API_TOKEN` and `DATA_DIR` as NestJS, and the same `DATA_DIR` must be
reachable from both processes.

```powershell
cd ..\worker
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
# edit .env: set INTERNAL_API_TOKEN and the CLOUDFLARE_* values
.\.venv\Scripts\python.exe -m clipze_worker
```

Then set in `nestjs/.env`:

```dotenv
WORKER_URL=http://localhost:8000
INTERNAL_API_TOKEN=change-me
```

Requirements on the Worker host: `ffmpeg`/`ffprobe` on `PATH`, Cloudflare
Workers AI credentials (`CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`,
`CLOUDFLARE_MODEL`), and internet access for transcript analysis and for
`yt-dlp` when URL input is used. Whisper models are downloaded by
`faster-whisper` on first use.

Check that the Worker is reachable:

```bash
$ curl http://localhost:8000/health
{"status":"ok"}
```

`GET /health` is public; every other Worker endpoint requires
`X-Internal-Token`. NestJS does not expose a public system-status endpoint.

## Compile and run the project

```bash
# development
$ npm run start

# watch mode
$ npm run start:dev

# production mode
$ npm run start:prod
```

## Run tests

```bash
# unit tests
$ npm run test

# e2e tests
$ npm run test:e2e

# test coverage
$ npm run test:cov
```

## Deployment

When you're ready to deploy your NestJS application to production, there are some key steps you can take to ensure it runs as efficiently as possible. Check out the [deployment documentation](https://docs.nestjs.com/deployment) for more information.

If you are looking for a cloud-based platform to deploy your NestJS application, check out [Mau](https://mau.nestjs.com), our official platform for deploying NestJS applications on AWS. Mau makes deployment straightforward and fast, requiring just a few simple steps:

```bash
$ npm install -g @nestjs/mau
$ mau deploy
```

With Mau, you can deploy your application in just a few clicks, allowing you to focus on building features rather than managing infrastructure.

## Observability

In production applications, observability is essential for understanding how your system behaves, detecting issues early, and maintaining reliable performance.

[NestJS Observe](https://observe.nestjs.com) automatically instruments your NestJS application, giving you deep visibility into your system with minimal setup:

- **Distributed tracing:** Follow requests across services and understand how they flow through your system.
- **Waterfall analysis:** Visualize request execution and identify slow operations, bottlenecks, and unexpected delays.
- **Performance analysis:** Analyze application performance in real time and quickly pinpoint areas that need optimization.
- **Metrics:** Track key application and infrastructure metrics to understand system health and performance trends.
- **Logging:** Centralize and correlate logs with traces and other telemetry to make debugging easier.
- **Error tracking:** Detect errors quickly and investigate their root causes with the surrounding context.
- **SLA monitoring:** Track service-level objectives and identify when your application is approaching or exceeding defined thresholds.
- **Alarms and alerts:** Set up alerts for critical errors, performance degradation, SLA violations, and other anomalies so your team can react quickly.

## Resources

Check out a few resources that may come in handy when working with NestJS:

- Visit the [NestJS Documentation](https://docs.nestjs.com) to learn more about the framework.
- For questions and support, please visit our [Discord channel](https://discord.gg/G7Qnnhy).
- To dive deeper and get more hands-on experience, check out our official video [courses](https://courses.nestjs.com/).
- Deploy your application to AWS with the help of [NestJS Mau](https://mau.nestjs.com) in just a few clicks.
- Auto-instrument your application with [NestJS Observer](https://observer.nestjs.com). Distributed tracing, metrics, and logging made easy. Error tracking and performance monitoring for your NestJS applications.
- Visualize your application graph and interact with the NestJS application in real-time using [NestJS Devtools](https://devtools.nestjs.com).
- Need help with your project (part-time to full-time)? Check out our official [enterprise support](https://enterprise.nestjs.com).
- To stay in the loop and get updates, follow us on [X](https://x.com/nestframework) and [LinkedIn](https://linkedin.com/company/nestjs).
- Looking for a job, or have a job to offer? Check out our official [Jobs board](https://jobs.nestjs.com).

## Support

Nest is an MIT-licensed open source project. It can grow thanks to the sponsors and support by the amazing backers. If you'd like to join them, please [read more here](https://docs.nestjs.com/support).

## Stay in touch

- Author - [Kamil Myśliwiec](https://twitter.com/kammysliwiec)
- Website - [https://nestjs.com](https://nestjs.com/)
- Twitter - [@nestframework](https://twitter.com/nestframework)

## License

Nest is [MIT licensed](https://github.com/nestjs/nest/blob/master/LICENSE).
