# Clipze Backend

Backend for **Clipze**, a tool that turns one long video (file upload or public URL) into short, ready-to-post clips. This repository contains two processes that work together:

- **`nestjs/`** — NestJS REST API and Job manager: request validation, Job lifecycle and metadata (PostgreSQL via Prisma), the in-memory sequential queue, clip preview/download endpoints, and Campaign Kit CRUD.
- **`worker/`** — Python (FastAPI) media/AI pipeline: yt-dlp, faster-whisper, Cloudflare Workers AI analysis, FFmpeg rendering, smart reframe, subtitles, title card, and campaign overlays.

NestJS calls the Worker over internal HTTP and both share the local job filesystem (`data/`). The frontend lives in a separate repository: [`clipze-fe`](https://github.com/anggawidiana/clipze-fe).

## Documentation

| Document | What it covers |
| --- | --- |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Backend architecture, public API contract, internal NestJS–Worker contract, data layout, deployment order |
| [`nestjs/README.md`](nestjs/README.md) | NestJS setup, API reference (jobs, campaigns), environment variables |
| [`worker/README.md`](worker/README.md) | Worker pipeline, setup, configuration, tests |
| [`AGENTS.md`](AGENTS.md) | Working rules and boundaries for coding agents |
| [PRD](https://github.com/anggawidiana/clipze-docs/blob/master/docs/prd.md) | Product scope, user stories, acceptance criteria (maintained in `clipze-docs`) |

## Requirements

- Node.js with npm
- Docker (PostgreSQL 18 via `docker-compose.yml`)
- Python 3.11+ (3.12 recommended) for the Worker
- `ffmpeg` and `ffprobe` on `PATH`, built with libass for subtitles
- A Cloudflare Workers AI account, API token, and a chat model ID

## Quick start

### 1. Start PostgreSQL

From the repository root:

```bash
docker compose up -d db
```

### 2. Run NestJS

From `nestjs/`:

```bash
npm install
cp .env.example .env      # set DATABASE_URL and INTERNAL_API_TOKEN (WORKER_URL is set in step 4)
npm run prisma:migrate    # create/apply migrations in development
npm run prisma:generate
npm run start:dev
```

The API is served at `http://localhost:3000/api` by default.

### 3. Run the Worker

From `worker/`, in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env    # set INTERNAL_API_TOKEN, CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN, CLOUDFLARE_MODEL
.\.venv\Scripts\python.exe -m clipze_worker
```

On macOS/Linux use `python3 -m venv .venv`, `.venv/bin/python ...`, and `cp .env.example .env`. The Worker binds to `127.0.0.1:8000` by default.

### 4. Connect NestJS to the Worker

In `nestjs/.env`:

```dotenv
WORKER_URL=http://localhost:8000
INTERNAL_API_TOKEN=<same value as worker/.env>
```

NestJS and the Worker must resolve `DATA_DIR` to the same directory (default `../data` from each app directory, i.e. `clipze-be/data`). Without `WORKER_URL`, Jobs stay `queued`.

## Checks

From `nestjs/`: `npm run lint`, `npm run test`, and `npm run test:e2e`.

From `worker/`:

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check src tests
```

## Deploying changes

Some features require the Worker to be deployed **before** NestJS (Campaign Kit, subtitle presets). Check the deployment order in [`ARCHITECTURE.md`](ARCHITECTURE.md) and [`nestjs/README.md`](nestjs/README.md) before rolling out.

## License

[MIT](LICENSE) © 2027 A.A.Angga Widiana Putra. Bundled third-party assets keep their own licenses: the YuNet face detection model (`worker/src/clipze_worker/models/LICENSE`, MIT) and the Plus Jakarta Sans font (`worker/src/clipze_worker/assets/fonts/OFL.txt`, SIL OFL 1.1).
