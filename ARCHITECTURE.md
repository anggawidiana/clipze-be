# Architecture Overview

Dokumen ini menjelaskan arsitektur repository **`clipze-be`**, yaitu backend Clipze yang mencakup NestJS sebagai API dan pengelola Job serta Python Worker sebagai proses pipeline media/AI. Frontend React berada di repository terpisah. Dokumen mengikuti keputusan arsitektur MVP pada PRD Clipze v1.5 beserta keputusan lanjutan per 24 November 2026 (tanpa autentikasi, tanpa penghapusan otomatis, endpoint daftar Job, dan retry sebagai Job baru). Pembaruan 29 November 2026 menetapkan kontrak internal NestJS–Worker, autentikasi endpoint internal, batas durasi video, dan perilaku antrean berurutan. Pembaruan 30 November 2026 menambahkan implementasi Python Worker (FastAPI, struktur modul, aturan durasi/aspect ratio, dan retry callback). Pembaruan 2 Desember 2026 menyelaraskan dokumentasi dengan implementasi aktual: endpoint klip berbasis `clipId`, ZIP di `/api/jobs/{id}/download`, tanpa `/api/status` publik, tanpa TTL, dan nama unduhan `clip-NN.mp4`. Pembaruan 3 Desember 2026 membatasi output LLM per chunk dan menaikkan timeout analisis agar video berdurasi 60 menit dapat selesai pada CPU. Bagian yang belum diputuskan atau belum dijelaskan ditandai secara eksplisit dan tidak diasumsikan. Pembaruan 18 Desember 2026 menambahkan penghapusan Job manual melalui `DELETE /api/jobs/{id}`: metadata Job, Clip, dan direktori Job dihapus permanen, sedangkan Job berstatus `running` ditolak dengan 409. Pembaruan 25 Desember 2026 menambahkan opsi framing `framingMode` (`pad`/`smart`, lalu `blur` sejak 1 Januari 2027) dengan smart reframe hybrid per shot (deteksi wajah YuNet melalui OpenCV, crop/blur-fill otomatis, fallback yang tidak menggagalkan Job). Pembaruan 27 Desember 2026 menambahkan opsi template klip `clipTemplate` (`none`/`title_card`): pada `title_card`, LLM diminta `hook_title` kondisional dalam panggilan analisis yang sama, lalu Worker merender banner putih penuh selebar kanvas di bagian atas video sebagai overlay PNG (Pillow + font Plus Jakarta Sans bundled) setelah framing selesai, sehingga thumbnail ikut memuat banner; hook tidak disimpan di DB/dikembalikan API dan template tidak dapat diubah setelah Job selesai. Pembaruan 28 Desember 2026 menambahkan caption posting otomatis dan hashtag per klip (`Clip.caption`/`Clip.hashtags`): diminta dalam panggilan analisis yang sama, kredit `Sumber: <sourceUrl>` untuk Job URL, read-only/copy-only di frontend, dan `captions.txt` di ZIP; Job lama tidak di-backfill. Pembaruan 29 Desember 2026 menambahkan Campaign Kit reusable: tabel `campaigns` + modul `campaigns` di NestJS (CRUD `/api/campaigns`, aset logo/poster di `data/campaigns/<id>/`), kolom Job `campaignId` (`ON DELETE SET NULL`) + `campaignSnapshot` (`JSONB`), penyalinan aset campaign ke direktori Job saat Job dibuat, payload Worker `options.campaign`, brief dalam panggilan analisis yang sama, durasi ketat tanpa toleransi, penggabungan hashtag wajib deterministik, caption template `{hook}`, serta overlay logo/poster/CTA dan batas hook pada `title_card`; Job lama/non-campaign tetap berperilaku v1.3.0. Pembaruan 30 Desember 2026 menambahkan preset subtitle otomatis Phase 1 (`subtitlePreset` `none`/`bold`/`clean`/`classic`, default API/DB `none`, default form frontend `bold`): subtitle dihasilkan dari word timestamp Whisper yang sama sebagai file ASS sementara (`.sub-NN.ass`) dan di-burn-in FFmpeg/libass pada encode yang sama sebelum overlay, dengan safe area bottom-center, pergeseran di atas CTA aktif, penyembunyian saat poster, skip berlog untuk bahasa di luar `id`/`en`, dan kegagalan subtitle yang menggagalkan Job; Job lama tidak di-backfill.

Dokumen ini bersifat living document dan perlu diperbarui ketika implementasi atau keputusan arsitektur berubah.

## 1. Project Structure

Repository `clipze-be` menampung dua komponen backend: aplikasi NestJS dan Python Worker. Kedua struktur di bawah mencerminkan proyek yang sudah ada.

```text
clipze-be/
├── nestjs/                         # NestJS API dan pengelolaan Job
│   ├── src/                         # Source code aplikasi NestJS
│   ├── test/                        # End-to-end tests
│   ├── package.json
│   ├── package-lock.json
│   ├── nest-cli.json
│   ├── tsconfig.json
│   ├── tsconfig.build.json
│   └── vitest.config.ts
├── worker/                          # Python Worker (FastAPI)
│   ├── src/clipze_worker/
│   │   ├── app.py                   # Factory FastAPI, route internal, lifespan
│   │   ├── auth.py                  # Validasi X-Internal-Token
│   │   ├── config.py                # Settings dari environment variable
│   │   ├── models.py                # Model Pydantic kontrak dispatch/callback
│   │   ├── nestjs.py                # Callback client + retry/backoff
│   │   ├── paths.py                 # Path Job yang aman + cleanup file
│   │   ├── progress.py              # Pemetaan progress per stage
│   │   ├── protocols.py             # Protocol callback
│   │   ├── runner.py                # Antrean single-thread + cancel registry
│   │   └── pipeline/                # prepare, transcribe, analyze, render, subtitle
│   ├── tests/                       # pytest: unit, kontrak, orchestration, ffmpeg
│   ├── pyproject.toml
│   ├── .env.example
│   └── README.md
├── data/                            # Lokasi file runtime (dapat diatur melalui DATA_DIR)
│   ├── campaigns/
│   │   └── <campaign-id>/
│   │       ├── logo.<ext>           # Logo campaign (opsional)
│   │       └── poster.<ext>         # Poster campaign (opsional)
│   └── jobs/
│       └── <job-id>/
│           ├── source.*             # File sumber; dihapus setelah render selesai
│           ├── source-thumbnail.jpg # Thumbnail video sumber saat prepare; dihapus setelah Job sukses
│           ├── campaign-logo.<ext>  # Salinan aset campaign untuk Job campaign (opsional)
│           ├── campaign-poster.<ext>
│           ├── transcript.json
│           ├── clip-01.mp4 ...
│           └── thumbnail.jpg
├── .gitignore
└── README.md
```

Catatan:
- `nestjs/` adalah aplikasi NestJS yang sudah ada di repository.
- `worker/` adalah proses/service Python terpisah dengan FastAPI + uvicorn. Struktur modul di atas adalah struktur implementasi saat ini.
- `data/jobs/<job-id>` adalah pola direktori file runtime. Lokasi root data dikonfigurasi melalui `DATA_DIR`; NestJS dan Worker harus menunjuk direktori yang sama.
- Direktori Job tidak dihapus otomatis (lihat bagian 6, Cleanup & Retention).
- Frontend tidak berada di repository ini.
- Folder `common/`, `scripts/`, konfigurasi CI/CD, dan Dockerfile belum dinyatakan sebagai bagian struktur yang diputuskan.

## 2. High-Level System Diagram

NestJS menjadi satu-satunya backend yang berkomunikasi dengan frontend. Python Worker tidak dipanggil langsung oleh frontend. NestJS mengelola metadata Job, antrean in-memory, dan komunikasi internal dengan Worker. Tidak ada login/register; seluruh Job berada dalam satu ruang yang sama tanpa pemisahan berdasarkan user.

```text
[React Frontend - repository terpisah]
                 |
                 | HTTP API
                 v
        [NestJS API / Job Manager]
           |              |
           |              +----------------------+
           |                                     |
           v                                     v
   [PostgreSQL]                       [In-memory Queue]
   Job & Clip metadata                           |
                                                 | Internal HTTP
                                                 v
                                       [Python Worker]
                                         |    |    |    |
                                         |    |    |    +--> [yt-dlp]
                                         |    |    +-------> [FFmpeg / ffprobe]
                                         |    +------------> [Whisper]
                                         +-----------------> [Cloudflare Workers AI]
                                                 |
                                                 | Read/write files
                                                 v
                                     [Shared Local Filesystem]
                                         data/jobs/<job-id>
```

### Endpoint API publik (frontend ke NestJS)

| Endpoint | Fungsi |
| --- | --- |
| `POST /api/jobs/source-preview` | Pratinjau sumber sebelum Job dibuat: menerima `{ sourceUrl }`, meminta metadata best-effort ke Worker, dan mengembalikan `{ title, thumbnailUrl }` (`thumbnailUrl` berupa data URL JPEG atau `null`; kegagalan tidak menghasilkan error). Tidak membuat Job, tidak menulis file, dan tidak memengaruhi lifecycle Job. |
| `POST /api/jobs` | Membuat Job baru dari file video (`multipart/form-data`) atau URL video (`sourceUrl`) beserta opsi `durationSeconds`, `language`, `aspectRatio`, `framingMode` (`pad`, `smart`, atau `blur`; bawaan `pad`), `clipTemplate` (`none` atau `title_card`; bawaan `none`), `subtitlePreset` (`none`, `bold`, `clean`, atau `classic`; bawaan `none` di API/DB; form frontend memilih `bold` secara default), dan `campaignId` (opsional, 12 hex; `null`/kosong = tanpa campaign). Job campaign mengabaikan `durationSeconds` (disimpan `null`), menyimpan snapshot, dan menyalin aset campaign ke direktori Job. Juga digunakan untuk retry (lihat Alur retry). |
| `GET /api/jobs` | Mengambil daftar seluruh Job untuk halaman My Projects. |
| `GET /api/jobs/{id}` | Mengambil status, progress, dan hasil satu Job. Digunakan frontend untuk polling. |
| `GET /api/jobs/{id}/clips` | Mengambil daftar klip milik satu Job, termasuk `caption` (`string \| null`) dan `hashtags` (`string[]`). |
| `GET /api/jobs/{id}/clips/{clipId}` | Mengambil detail satu klip beserta `caption`, `hashtags`, `streamUrl`, dan `downloadUrl`. |
| `GET /api/jobs/{id}/clips/{clipId}/stream` | Memutar klip; mendukung header `Range` (206 Partial Content). |
| `GET /api/jobs/{id}/clips/{clipId}/download` | Mengunduh satu klip dengan nama file `clip-NN.mp4`. |
| `GET /api/jobs/{id}/download` | Mengunduh semua klip sebagai ZIP berisi mp4 dan `captions.txt` (caption + hashtag semua klip urut `order`, placeholder untuk klip tanpa caption); 404 bila Job belum memiliki klip. |
| `GET /api/jobs/{id}/thumbnail` | Mengambil thumbnail Job (`thumbnailPath` apa pun yang tersimpan: `source-thumbnail.jpg` selama proses, `thumbnail.jpg` hasil klip setelah selesai). `Cache-Control: no-cache`. |
| `DELETE /api/jobs/{id}` | Menghapus permanen Job beserta Clip dan direktori `data/jobs/<job-id>`. 200 envelope `{ success: true, data: { id }, meta: null }`; 404 `JOB_NOT_FOUND` bila Job tidak ada atau id tidak valid; 409 `JOB_NOT_DELETABLE` bila Job masih `running`; 500 `JOB_DELETE_FAILED` bila direktori gagal dihapus (metadata dipertahankan agar dapat dicoba lagi). |
| `GET /api/campaigns` | Daftar seluruh campaign beserta konfigurasi dan `logoUrl`/`posterUrl` (nullable). |
| `POST /api/campaigns` | Membuat campaign (multipart/form-data atau JSON) berisi `name`, `brief`, `minDurationSeconds`, `maxDurationSeconds`, `requiredHashtags`, `captionMode`, `captionTemplate`, `ctaText`, `ctaTiming`, `hookMaxPercent`, `postingChecklist`, serta file opsional `logo` (≤5 MB) dan `poster` (≤10 MB). 201 envelope berisi `CampaignResponse`. |
| `GET /api/campaigns/{id}` | Detail satu campaign; 404 `CAMPAIGN_NOT_FOUND` bila tidak ada/id tidak valid. |
| `PATCH /api/campaigns/{id}` | Mengubah sebagian campaign; hanya field/aset yang dikirim yang diubah. String kosong `""` mengosongkan field nullable; `removeLogo`/`removePoster=true` menghapus aset. 200 envelope berisi `CampaignResponse`. |
| `DELETE /api/campaigns/{id}` | Menghapus campaign dan direktori `data/campaigns/<id>/`. 200 envelope `{ success: true, data: { id }, meta: null }`; 404 `CAMPAIGN_NOT_FOUND`. Job lama tetap ada (`campaignId` menjadi `null` lewat FK `ON DELETE SET NULL`, snapshot/aset Job tetap). |
| `GET /api/campaigns/{id}/logo` | Menyajikan file logo campaign (`image/png`, `image/jpeg`, atau `image/webp`); 404 bila tidak ada. |
| `GET /api/campaigns/{id}/poster` | Menyajikan file poster campaign; 404 bila tidak ada. |

Tidak ada endpoint status sistem publik seperti `/api/status`. Diagnostik dilakukan lewat log dan `GET /health` milik Python Worker.

Detail respons Job Campaign Kit: ringkasan Job (`GET /api/jobs` dan objek Job pada detail) memuat `campaignId` dan `campaignName` (nullable). Detail Job (`GET /api/jobs/{id}`) menambahkan `campaign: JobCampaignResponse | null` dengan bentuk `{ id, name, minDurationSeconds, maxDurationSeconds, requiredHashtags, captionMode, ctaText, ctaTiming, hasLogo, hasPoster, hookMaxPercent, postingChecklist }`; `campaign.id` bernilai `null` bila campaign asal sudah dihapus, sedangkan snapshot tetap ditampilkan. `brief` dan nama file internal tidak pernah dikembalikan API.

Detail campaign: `CampaignResponse` memuat `id`, `name`, `brief`, `minDurationSeconds`, `maxDurationSeconds`, `requiredHashtags`, `captionMode`, `captionTemplate`, `ctaText`, `ctaTiming`, `logoUrl`, `posterUrl`, `hookMaxPercent`, `postingChecklist`, `createdAt`, `updatedAt`. Kontrak error: `CAMPAIGN_NOT_FOUND` (404 pada endpoint campaign; 400 dengan pesan “Campaign yang dipilih tidak ditemukan.” saat `campaignId` di `POST /api/jobs` tidak ada), `CAMPAIGN_ASSET_UNAVAILABLE` (Job gagal bila aset campaign tidak dapat disalin saat Job dibuat), `campaignId` bukan 12 hex → 400 “campaignId tidak valid.”, aset tidak didukung → 415 `UNSUPPORTED_MEDIA_TYPE` (“Format logo/poster tidak didukung. Gunakan PNG, JPG, atau WebP.”), aset melebihi batas → 413. Pesan validasi campaign berbahasa Indonesia didefinisikan di `campaign-rules.ts` dan dicerminkan di frontend.

Detail `GET /api/jobs`: implementasi saat ini mendukung pagination `page`/`limit` (bawaan 1/20, maksimum 100) dan mengurutkan Job terbaru lebih dulu. Field respons mengikuti mapper pada implementasi. Ringkasan dan detail Job memuat `subtitlePreset` (`none`/`bold`/`clean`/`classic`; Job lama bernilai `none`).

### Endpoint internal NestJS–Worker

Endpoint berikut bukan API publik frontend. Semuanya berada di luar prefix `/api` dan memerlukan header `X-Internal-Token` yang cocok dengan `INTERNAL_API_TOKEN`. Bila token belum dikonfigurasi, endpoint gagal tertutup (401).

| Endpoint | Arah | Fungsi |
| --- | --- | --- |
| `POST {WORKER_URL}/internal/source-preview` | NestJS → Worker | Mengambil metadata best-effort (`title`, `thumbnailUrl` data URL JPEG) dari `{ url }` untuk pratinjau Pre-processing tanpa membuat Job atau menulis file. |
| `POST {WORKER_URL}/internal/jobs` | NestJS → Worker | Mengirim Job ID, lokasi sumber relatif terhadap `DATA_DIR`, URL sumber, dan opsi pemrosesan. |
| `POST /internal/jobs/{id}/progress` | Worker → NestJS | Melaporkan `stage`, `progress`, serta opsional `sourceDurationSeconds`, `title` (maks. 200), dan `thumbnailPath` (nama file polos di direktori Job). |
| `POST /internal/jobs/{id}/clips` | Worker → NestJS | Melaporkan klip hasil render (urutan, judul, alasan, skor, rentang waktu, nama file, serta opsional `caption` maks. 1000 karakter dan `hashtags` maks. 10 item @ maks. 31 karakter). |
| `POST /internal/jobs/{id}/complete` | Worker → NestJS | Menandai Job selesai beserta judul (hanya fallback bila Job belum punya judul), thumbnail, dan engine. |
| `POST /internal/jobs/{id}/fail` | Worker → NestJS | Menandai Job gagal dengan pesan yang aman ditampilkan ke pengguna. |
| `POST {WORKER_URL}/internal/jobs/{id}/cancel` | NestJS → Worker | Pembatalan best-effort, misalnya saat durasi video melebihi `MAX_VIDEO_MINUTES`. |

Payload dispatch: `{ jobId, inputType, sourcePath, sourceUrl, options: { durationSeconds, language, aspectRatio, framingMode, clipTemplate, subtitlePreset, campaign } }`. `framingMode` bernilai `pad`, `smart`, atau `blur`; `clipTemplate` bernilai `none` atau `title_card`; `subtitlePreset` bernilai `none`/`bold`/`clean`/`classic` dan payload lama tanpa field ini diperlakukan sebagai `none`. `options.campaign` selalu dikirim oleh NestJS dan bernilai `null` untuk Job non-campaign; untuk Job campaign berisi `{ name, brief, minDurationSeconds, maxDurationSeconds, requiredHashtags, captionMode, captionTemplate, ctaText, ctaTiming, hookMaxPercent, logoFile, posterFile }` (tanpa `postingChecklist`, `campaignId`, atau versi snapshot; `logoFile`/`posterFile` adalah basename polos di direktori Job). Payload lama tanpa field `framingMode` diperlakukan sebagai `pad`, tanpa `clipTemplate` sebagai `none`, dan tanpa `campaign` sebagai `null` oleh Worker. `sourcePath` berbentuk `jobs/<job-id>/source.<ext>` dan relatif terhadap `DATA_DIR`; file media tidak dikirim sebagai payload HTTP.

Callback `/clips` membawa `caption` (opsional) dan `hashtags` (opsional) per klip. NestJS memvalidasi `caption` maksimal 1000 karakter, `hashtags` maksimal 10 item dengan tiap item maksimal 31 karakter (termasuk `#`), serta menolak field lain di luar DTO dengan 400 karena `ValidationPipe` memakai `forbidNonWhitelisted`. Payload lama tanpa kedua field tetap diterima dan disimpan sebagai `caption: null`, `hashtags: []`. Karena itu NestJS (beserta migrasi kolom baru) harus di-deploy lebih dulu atau bersamaan dengan Worker.

Callback `/progress` menerima field opsional `title` dan `thumbnailPath` (nama file polos tervalidasi `assertStoredFileName`). Saat Job `running`, NestJS menyimpan keduanya ke Job (`title` di-trim maks. 200 karakter; `thumbnailPath` disimpan apa adanya). Untuk Job upload, NestJS sudah mengisi `Job.title` awal dari nama file asli tanpa ekstensi saat `POST /api/jobs` (fallback tanpa judul bila nama kosong). Untuk Job URL, Worker mengambil judul asli video dan thumbnail sumber (best-effort; kegagalan tidak menggagalkan Job) pada tahap `prepare` lalu melaporkannya lewat `/progress`. `markDone` tidak menimpa `title` yang sudah ada; judul klip dari callback `/complete` hanya menjadi fallback bila sampai selesai Job belum memiliki judul. `thumbnailPath` tetap diganti ke `thumbnail.jpg` hasil klip saat `/complete`. `forbidNonWhitelisted` berarti NestJS harus di-deploy lebih dulu daripada Worker yang mulai mengirim field baru tersebut (NestJS baru tetap menerima payload Worker lama).

### Alur pemrosesan

1. React mengirim file video (`multipart/form-data`) atau URL video beserta opsi ke `POST /api/jobs`.
2. NestJS memvalidasi input (termasuk `campaignId` bila ada), membuat Job ID 12 karakter heksadesimal, menyimpan metadata Job di PostgreSQL, dan menyimpan file upload ke direktori Job bila input berupa file. Untuk Job campaign, NestJS memuat campaign, menyalin aset logo/poster ke direktori Job (`campaign-logo.<ext>`/`campaign-poster.<ext>`), menyimpan `campaignSnapshot` (JSONB) berisi konfigurasi campaign + nama file salinan, dan mengosongkan `durationSeconds`; bila penyalinan gagal, direktori Job dibersihkan dan Job gagal dengan pesan aset campaign tidak tersedia.
3. NestJS memasukkan Job ke antrean in-memory. Antrean memproses satu Job pada satu waktu.
4. NestJS memberikan instruksi pemrosesan kepada Python Worker melalui komunikasi internal HTTP sesuai kontrak pada bagian ini (endpoint internal dan autentikasi token).
5. Python Worker menjalankan pipeline: mengunduh sumber dengan yt-dlp bila input berupa URL, mentranskripsi dengan Whisper, memilih momen menggunakan Cloudflare Workers AI, lalu merender klip dengan FFmpeg (termasuk burn-in subtitle ASS pada encode yang sama bila `subtitlePreset` aktif).
6. Worker membaca dan menulis file melalui local filesystem bersama pada `data/jobs/<job-id>`. Video tidak perlu dikirim sebagai payload HTTP antarlayanan.
7. Worker mengirim pembaruan status, progress, dan hasil kepada NestJS melalui endpoint internal. NestJS memperbarui metadata Job dan Clip di PostgreSQL dan menandai Job `done` atau `error`.
8. React melakukan polling `GET /api/jobs/{id}` untuk mengambil status dan hasil. NestJS menyediakan stream, unduhan satu klip, dan unduhan ZIP.

### Alur My Projects

React memanggil `GET /api/jobs` untuk menampilkan seluruh Job yang tersimpan, dan membuka detail satu Job melalui `GET /api/jobs/{id}`. Karena tidak ada pemisahan berdasarkan user, daftar ini memuat semua Job di instalasi tersebut. Karena Job tidak dihapus otomatis, Job lama tetap muncul pada daftar. Pengguna dapat menghapus Job manual melalui `DELETE /api/jobs/{id}`; Job yang dihapus hilang dari daftar dan direktori `data/jobs/<job-id>` beserta metadata dan Clip-nya dihapus permanen.

### Alur retry

Retry tidak mengulang Job yang gagal. Retry membuat Job baru melalui `POST /api/jobs` dengan alur pemrosesan yang sama seperti di atas. Job lama yang gagal tetap tersimpan apa adanya dan tidak diubah. Bentuk payload retry dan hubungan antara Job lama dengan Job baru belum ditetapkan (lihat bagian 9).

### Alur Campaign Kit

1. Pengguna membuat/mengubah campaign melalui `/api/campaigns` (membuat campaign memvalidasi field dan aset, lalu menyimpan file di `data/campaigns/<id>/logo.<ext>`/`poster.<ext>`).
2. Saat membuat Job, pengguna opsional memilih campaign (`campaignId`). NestJS memuat campaign dan menyalin aset ke direktori Job; bila campaign/aset tidak ditemukan, Job ditolak/digagalkan dengan pesan jelas.
3. Job menyimpan `campaignId` (FK `ON DELETE SET NULL`) dan `campaignSnapshot` (`JSONB`, `version: 1`). Mutasi atau penghapusan campaign setelahnya tidak mengubah snapshot, salinan aset, maupun hasil Job lama; menghapus Job tidak menghapus campaign.
4. NestJS mengirim `options.campaign` ke Worker. Worker memakai brief + aturan campaign saat analisis dan render; `postingChecklist` tidak dikirim ke Worker (hanya untuk UI read-only).
5. Setelah Job selesai, detail Job mengembalikan `campaign` dari snapshot (dengan `id` mengikuti status campaign saat ini). Job lama/non-campaign tidak memiliki snapshot dan berperilaku sama seperti v1.3.0.

## 3. Core Components

### 3.1. Frontend

**Name:** React Frontend (repository terpisah)

**Description:** Antarmuka pengguna untuk mengirim video atau URL, memilih opsi pemrosesan, memantau progress Job, melihat preview klip, dan mengunduh hasil. Frontend juga menampilkan daftar Job pada halaman My Projects (melalui `GET /api/jobs`) dan menyediakan aksi retry yang mengirim `POST /api/jobs` untuk membuat Job baru. Frontend berkomunikasi dengan NestJS melalui HTTP API dan tidak berkomunikasi langsung dengan Python Worker. Tidak ada halaman login atau register.

**Technologies:** React.

**Deployment:** Tidak ditentukan dalam PRD.

### 3.2. Backend Services

#### 3.2.1. NestJS API & Job Manager

**Name:** NestJS API & Job Manager

**Description:** Backend utama yang menerima request dari frontend, memvalidasi input, membuat dan menyimpan metadata Job, mengelola antrean in-memory secara berurutan, mengirim instruksi kepada Python Worker, menerima update status/progress/hasil dari Worker, dan menyediakan endpoint daftar Job (`GET /api/jobs`), endpoint status (`GET /api/jobs/{id}`), serta akses file hasil. NestJS juga menyediakan modul `campaigns` (`src/campaigns/`) untuk CRUD Campaign Kit, validasi aturan bisnis (`campaign-rules.ts`), snapshot (`campaign-snapshot.ts`), penyalinan aset Job (`campaign-files.service.ts`), upload aset (`campaign-file.constants.ts`, `campaign-upload.config.ts`, cleanup interceptor), dan penyajian logo/poster. NestJS merupakan source of truth untuk lifecycle Job. Metadata Job, Clip, dan Campaign disimpan di PostgreSQL melalui Prisma. NestJS juga menangani stream dan download file hasil dari local filesystem. NestJS tidak melakukan autentikasi pengguna dan tidak menyaring Job berdasarkan user. Retry diperlakukan sebagai pembuatan Job baru melalui `POST /api/jobs`, bukan sebagai operasi khusus pada Job lama.

**Technologies:** Node.js, NestJS, TypeScript, Prisma, PostgreSQL.

**Deployment:** Berjalan sebagai proses/service backend. Target host dan metode deployment belum ditentukan dalam PRD.

#### 3.2.2. Python Worker

**Name:** Python Worker

**Description:** Proses/service terpisah (FastAPI + uvicorn) yang menjalankan pipeline pemrosesan media dan AI untuk sebuah Job. Worker menerima Job ID, lokasi file sumber, dan opsi pemrosesan dari NestJS melalui internal HTTP, mengakses direktori file bersama, menghasilkan transkrip dan video klip, lalu melaporkan status, progress, dan hasil ke NestJS. Worker tidak menjadi API publik bagi frontend dan tidak mengakses PostgreSQL.

Perilaku implementasi saat ini:

- `POST /internal/jobs` memvalidasi payload dengan Pydantic, memasukkannya ke antrean, dan langsung membalas `202 {"accepted": true}`. Job diproses pada background thread satu per satu. Dispatch duplikat untuk Job yang masih aktif ditolak dengan `409`.
- `POST /internal/jobs/{id}/cancel` menandai Job agar berhenti secara best-effort. Proses FFmpeg/yt-dlp yang sedang berjalan dihentikan dan file sementara dibersihkan.
- Pipeline berjalan berurutan: `prepare` (resolve/unduh sumber, ffprobe), `transcribe` (ekstraksi audio, Whisper dengan word timestamp, tulis `transcript.json`), `analyze` (chunking transkrip, Cloudflare Workers AI, validasi, scoring), lalu `render` (FFmpeg per klip, verifikasi ffprobe, thumbnail).
- Pada `render` dengan `framingMode=smart`, Worker merencanakan framing per klip sebelum render: scene detection FFmpeg, sampling frame sesuai `REFRAME_SAMPLE_FPS`, deteksi wajah YuNet (model ONNX dibundel; dapat di-override lewat `REFRAME_FACE_MODEL_PATH`), lalu aturan hybrid per shot (crop statis/group bila semua wajah muat di crop penuh, crop mengikuti subjek bila satu subjek bergerak, blur-fill bila wajah berjauhan atau tidak ada wajah, short-circuit full-frame bila rasio sumber ≈ target). Tanpa zoom tambahan. Kegagalan deteksi/analisis jatuh ke `pad`/blur-fill dan tidak menggagalkan Job; `Cancelled` tetap diteruskan. Mode `pad`/payload tanpa `framingMode` memakai filter letterbox lama. Progress tetap pada tahap `render` dan monoton (perencanaan memakai 15% awal slice progress klip).
- Pada `analyze`, untuk semua Job baru (baik `clipTemplate=none` maupun `title_card`), prompt sistem dan JSON schema dalam panggilan Cloudflare Workers AI yang sama per chunk juga meminta `caption` dan `hashtags` per klip (bukan panggilan kedua). Caption selalu Bahasa Indonesia, 1–2 kalimat (target 120–220 karakter), jujur sesuai isi klip, tanpa emoji/hashtag/tanda kutip, dan tidak memuat spoiler; hashtag 6–10 tag huruf kecil diawali `#`. `caption` dan `hashtags` adalah properti opsional di JSON schema (tidak `required`) agar kegagalan model memenuhinya tidak membatalkan klip. Worker menormalisasi caption (NFKC, membuang karakter kontrol/format/simbol, merapikan whitespace, membuang tanda kutip pembungkus, memotong maks. 300 karakter) dan hashtag (NFKC, lowercase, tanpa `#` lalu dipasang lagi, hanya huruf/angka/underscore, maks. 30 karakter setelah `#`, dedupe, maks. 10 item; input string dipisah whitespace juga diterima). Field yang kosong/invalid menjadi `caption=None` dan/atau `hashtags=()` tanpa membuang klip. Untuk Job input URL dengan `sourceUrl` dan caption tidak kosong, Worker menempelkan `\n\nSumber: <sourceUrl>` di luar teks AI dan menjaga total caption callback ≤ 1000 karakter (baris sumber dipertahankan utuh); Job upload tidak mendapat baris sumber. `hook_title` tidak disimpan dan tidak dikirim melalui callback/API.
- Pada `analyze`, bila `clipTemplate=title_card`, prompt sistem dan JSON schema meminta field tambahan `hook_title` per klip dalam panggilan Cloudflare Workers AI yang sama dengan `title`/`reason`/`score` (bukan panggilan kedua). Aturan hook: Bahasa Indonesia, hard max 64 karakter (target 35–60), 1 kalimat, tanpa emoji/hashtag/tanda kutip/ALL CAPS, jujur sesuai isi klip, tanpa spoiler akhir, mengikuti register pembicara, dan menghindari pembuka klise. `hook_title` dinormalisasi/dibersihkan; bila kosong atau tidak valid klip tetap dipertahankan dengan `hook_title=None`. Untuk `clipTemplate=none` atau payload tanpa field, prompt dan schema identik dengan perilaku sebelumnya.
- Pada `render`, bila `clipTemplate=title_card`, Worker membuat banner PNG sementara `.banner-NN.png` per klip dengan Pillow dan font bundled `Plus Jakarta Sans` (weight Medium 500; lisensi SIL OFL 1.1 di `assets/fonts/OFL.txt`): strip putih solid selebar kanvas, offset atas `round(0.12 × tinggi kanvas)`, teks hitam rata tengah, ukuran dasar 54 px dan padding 28/48 px ter-skala `min(width,height)/1080` dengan auto-shrink sampai 36 px dan maksimal 3 baris (ellipsis bila perlu). Teks banner memakai prioritas `hook_title` → `title` → `Klip N`. PNG di-overlay FFmpeg setelah framing selesai (baik `pad` maupun `smart`) sehingga tampil statis sepanjang klip dan ikut ke thumbnail; file PNG dihapus di `finally` per klip. Kegagalan Pillow/font menjadi `RenderError` dengan pesan jelas, bukan render tanpa banner. Untuk `clipTemplate=none`, argumen render dan output identik dengan perilaku sebelumnya.
- Subtitle Phase 1 (`pipeline/subtitles.py`, `pipeline/render.py`, `pipeline/orchestrator.py`): setelah `transcribe`, `subtitlePreset` yang null/absen dinormalkan menjadi `none`. Bila preset bukan `none` tetapi bahasa utama transkrip yang terdeteksi bukan `id` atau `en`, Worker mencatat warning dan menurunkan preset menjadi `none`; Job tetap sukses tanpa subtitle. Subtitle memakai word timestamp dari `transcript.json` yang sama (tanpa transkripsi kedua, panggilan LLM, atau dependency baru) dan font bundled `Plus Jakarta Sans` (hanya Latin). Tiga preset tetap: `bold` (huruf kapital, ukuran ~7% sisi pendek, weight 800, putih dengan outline tebal + shadow, sorotan kata aktif lime `#A3E635`, 1–3 kata per halaman, maks. 2 baris; event ASS per segmen kata aktif), `clean` (sentence case, ~5.2%, weight 600, putih dengan outline/shadow tipis tanpa kotak atau sorotan, hingga 6 kata per halaman; satu event per halaman), dan `classic` (sentence case, ~4.5%, weight 600, putih di dalam kotak gelap transparan tanpa sorotan, hingga 10 kata per halaman; satu event per halaman). Halaman dipecah berdasarkan akhir kalimat, jeda, batas kata, dan durasi; lebar dibatasi 84% kanvas, teks di-fit/auto-shrink dan dipotong dengan ellipsis bila melebihi 2 baris. Posisi bottom-center dengan margin bawah aman 23% (portrait), 9% (landscape), atau 11% (square).
- Pada `render` dengan subtitle aktif, Worker menulis file ASS sementara `.sub-NN.ass` per klip (hanya bila ada cue) lalu memasukkannya ke filter FFmpeg `subtitles=filename=...:fontsdir=...:charenc=UTF-8` (libass) pada encode yang sama. Urutan layer video: base/framing → subtitle → title card → logo → poster → CTA. Bila campaign memiliki CTA aktif, band subtitle digeser ke atas kotak CTA yang benar-benar dirender (`content_top` dari overlay CTA Pillow) dengan jarak 2% sisi pendek dan clamp di bawah area aman atas 7%; `ctaTiming=full` menggeser sepanjang klip, sedangkan `end` hanya pada 4 detik terakhir; bila posisi normal sudah di atas CTA, tidak ada pergeseran. Bila campaign memiliki poster, subtitle dibatasi hanya sampai 4 detik terakhir (`caption_end`), dan klip berdurasi ≤4 detik tidak mendapat subtitle sama sekali saat poster ada. File `.sub-NN.ass` selalu dihapus di `finally` per klip. Kegagalan membuat/menulis ASS atau render subtitle menjadi `RenderError` dan menggagalkan Job, bukan diam-diam menghasilkan klip tanpa subtitle. Untuk `subtitlePreset=none` (atau payload lama tanpa field), argumen render dan output identik dengan perilaku sebelumnya.
- Pada `analyze` untuk Job campaign, `options.campaign.brief` dibungkus blok konteks berpenjaga dan disisipkan ke prompt panggilan LLM yang sama per chunk (tidak ada panggilan kedua; brief tidak boleh mengubah format/skema/bahasa/skor). Bila `captionMode=template` dan template memuat `{hook}`, `hook_title` juga diminta pada panggilan yang sama walau `clipTemplate=none`. Kandidat klip campaign difilter ketat `minDurationSeconds <= durasi <= maxDurationSeconds` tanpa toleransi (non-campaign tetap memakai toleransi ±30% preset); `requiredHashtags` digabung di depan hashtag AI tanpa duplikat (case-insensitive) dengan total ≤10. Untuk `captionMode=template`, Worker mengganti `{hook}` dengan hook AI (fallback `hook_title` → `title` → `Klip N`), mempertahankan baris baru/emoji template, menambahkan `\n\nSumber: <sourceUrl>` untuk Job URL, dan membatasi caption final ≤1000 code unit UTF-16 (bagian AI/template dipotong lebih dulu; baris sumber dipertahankan). `captionMode=ai` dengan campaign memakai caption AI biasa dan mengabaikan `captionTemplate`. `CampaignOptions` Pydantic memvalidasi `captionMode=template` wajib `captionTemplate` non-kosong, `logoFile`/`posterFile` basename polos, durasi 5–180 dan `min < max`, `hookMaxPercent` 10–100.
- Pada `render` untuk Job campaign, urutan layer video adalah: base/framing → subtitle (bila `subtitlePreset` aktif; digeser di atas CTA saat CTA aktif dan tidak digambar saat poster tampil) → title card (bila `clipTemplate=title_card`; bila `hookMaxPercent` terisi, banner hanya aktif sampai `max(1 detik, hookMaxPercent% × durasi klip)`) → logo (`campaign-logo.*`, pojok atas kanan default atau kiri; dipilih dengan sampling hingga 8 frame per klip + deteksi wajah YuNet, padding wajah 20%, gagal deteksi fallback kanan atas; lebar 16% kanvas, tinggi maks. 10%, margin 4%) → poster (`campaign-poster.*`, full-frame pada 4 detik terakhir, letterbox hitam bila rasio berbeda) → CTA (PNG Pillow: teks putih di latar hitam semi-transparan bersudut bulat, lebar maks. 82% kanvas, bottom-center offset 16%, font Plus Jakarta Sans 44→26 px, maks. 3 baris; aktif 4 detik terakhir untuk `ctaTiming=end` atau sepanjang klip untuk `full`). Overlay tidak mengubah durasi/audio/codec/dimensi; thumbnail diambil di tengah klip setelah overlay. File sementara `.banner-*.png`/`.overlay-*.png` dibersihkan. Aset logo/poster yang hilang/rusak saat render menjadi `RenderError` (Job gagal dengan pesan jelas), bukan crash; kegagalan deteksi wajah tidak menggagalkan Job. Job non-campaign tidak menjalankan overlay ini.
- Progress dipetakan ke skala 0–100: `prepare` 0–10, `transcribe` 10–45, `analyze` 45–65, `render` 65–98; callback `complete` menetapkan 100. Update bersifat monoton dan hanya dikirim saat nilai integer berubah.
- `sourceDurationSeconds` dikirim saat `prepare` selesai dan hanya dipakai NestJS untuk validasi `MAX_VIDEO_MINUTES`.
- Callback ke NestJS memakai retry eksponensial untuk error jaringan/5xx (bawaan 3 retry setelah percobaan pertama) dan tidak mengulang pada 4xx. Bila NestJS menolak progress/clips, Worker berhenti memproses Job tersebut.
- Kegagalan yang diharapkan menghasilkan pesan aman berbahasa Indonesia melalui `/fail`; detail internal hanya masuk log.

**Technologies:** Python 3.11+, FastAPI, uvicorn, httpx, pydantic-settings, faster-whisper, Cloudflare Workers AI (via HTTPS API), FFmpeg/ffprobe dengan libass (filter `subtitles`) untuk burn-in subtitle ASS, yt-dlp, OpenCV (`opencv-python-headless`) dengan model YuNet ONNX yang dibundel untuk deteksi wajah smart reframe dan penempatan logo campaign, Pillow dengan font Plus Jakarta Sans bundled untuk layout subtitle, banner `title_card`, dan overlay CTA campaign.

**Deployment:** Berjalan sebagai proses/service terpisah dari NestJS. Detail process manager, container, dan target host belum ditentukan dalam PRD.

#### 3.2.3. Job Queue

**Name:** In-memory Job Queue

**Description:** Antrean sederhana yang dikelola oleh NestJS untuk menahan Job yang menunggu diproses. MVP memproses satu Job pada satu waktu. Antrean bersifat in-memory dan bukan penyimpanan persisten. Karena Worker melaporkan hasil secara asinkron, antrean menunggu callback terminal (`complete` atau `fail`) sebelum memproses Job berikutnya, dengan batas waktu `WORKER_JOB_TIMEOUT_MS`. Jika server restart, antrean tidak otomatis dipulihkan; Job berstatus `queued` atau `running` yang terputus dibiarkan apa adanya dan tidak di-resume otomatis pada MVP. Metadata Job tetap tersimpan di PostgreSQL.

**Technologies:** In-memory queue di dalam aplikasi NestJS. Library khusus tidak ditetapkan dalam PRD.

**Deployment:** Berjalan di dalam proses NestJS; bukan service terpisah.

## 4. Data Stores

### 4.1. Primary Metadata Database

**Name:** Clipze Metadata Database

**Type:** PostgreSQL, diakses melalui Prisma ORM.

**Purpose:** Menyimpan metadata Job, Clip, dan Campaign secara persisten. Database tidak digunakan untuk menyimpan binary video/audio maupun gambar aset campaign; file media disimpan di local filesystem.

**Key Schemas/Collections:**
- **Campaign** (`campaigns`, v2.2): `id` (12 hex), `name` (VarChar 80), `brief` (Text), `minDurationSeconds`/`maxDurationSeconds` (Int, 5–180, `min < max`), `requiredHashtags` (`TEXT[]`, default `[]`, maks. 10 setelah dedupe), `captionMode` (enum `CampaignCaptionMode`: `ai`/`template`, default `ai`), `captionTemplate` (`TEXT`, nullable, ≤1000, wajib saat `template`), `ctaText` (VarChar 160, nullable, tanpa emoji/simbol), `ctaTiming` (enum `CampaignCtaTiming`: `end`/`full`, default `end`), `logoFile`/`posterFile` (VarChar 255, nullable, nama file di `data/campaigns/<id>/`), `hookMaxPercent` (Int nullable, 10–100), `postingChecklist` (`TEXT[]`, default `[]`, maks. 10 item × 200 karakter), `createdAt`, `updatedAt`.
- **Job:** identitas Job (ID 12 karakter heksadesimal), input type, informasi sumber, judul dan thumbnail, status, stage, progress, engine, opsi durasi/bahasa/aspect ratio/framing mode (`pad`, `smart`, atau `blur`, bawaan `pad`)/clip template (`none` atau `title_card`, bawaan `none`)/subtitle preset (enum `SubtitlePreset`: `none`/`bold`/`clean`/`classic`, bawaan `none`), `campaignId` (nullable, FK ke `campaigns.id`, `ON DELETE SET NULL`, index), `campaignSnapshot` (`JSONB`, nullable, `version: 1`, memuat konfigurasi campaign + `brief` + nama file salinan aset; tidak dikembalikan mentah ke API), pesan error, serta timestamp lifecycle. `Job.title` untuk Job upload diisi dari nama file asli tanpa ekstensi sejak Job dibuat; untuk Job URL diisi judul asli video dari metadata sumber saat `prepare`. Judul klip AI hanya menjadi fallback bila judul sumber tidak tersedia sampai Job selesai. `Job.thumbnailPath` berisi `source-thumbnail.jpg` (thumbnail video sumber) selama pemrosesan lalu diganti `thumbnail.jpg` (frame klip skor tertinggi) saat Job selesai. Job tidak memiliki relasi ke user karena tidak ada akun pengguna. `hook_title` tidak disimpan di DB. Untuk Job campaign, `durationSeconds` disimpan `null`.
- **Clip:** identitas Clip, relasi `jobId`, urutan, judul, alasan, skor, waktu mulai dan akhir, nama file, `caption` (`TEXT`, nullable; null untuk Job lama atau bila caption AI kosong/invalid; untuk Job URL sudah termasuk baris `\n\nSumber: <sourceUrl>`), `hashtags` (`TEXT[]`, default array kosong; 0–10 tag), serta timestamp pembuatan.

Relasi utama: satu Job memiliki nol atau lebih Clip; setiap Clip terhubung ke tepat satu Job melalui `Clip.jobId`. Satu Campaign dapat direferensikan nol atau lebih Job; Job menyimpan snapshot sehingga tetap utuh bila Campaign diubah/dihapus.

Catatan:
- Nama tabel dan tipe kolom final mengikuti Prisma schema saat implementasi.
- `streamUrl` dan `downloadUrl` dibentuk oleh API; keduanya bukan path file yang harus disimpan sebagai metadata.
- `Job.durationSeconds` menyimpan opsi durasi klip dari pengguna. Durasi video sumber hanya dilaporkan Worker melalui `sourceDurationSeconds` untuk validasi `MAX_VIDEO_MINUTES` dan tidak disimpan.
- Metadata Job, Clip, dan Campaign tidak dihapus otomatis dan tetap tersimpan meskipun antrean in-memory hilang saat restart.
- Retry menghasilkan baris Job baru. Apakah Job baru menyimpan referensi ke Job asal belum ditentukan.
- Migrasi Campaign Kit (`20261228145026_add_campaign_kit`) bersifat additive: tabel `campaigns`, enum `CampaignCaptionMode`/`CampaignCtaTiming`, kolom nullable `jobs.campaignId` + FK `SET NULL` + index, dan `jobs.campaignSnapshot` (`JSONB`). Job lama otomatis `null` tanpa backfill.
- Migrasi subtitle Phase 1 (`20261230000000_add_job_subtitle_preset`) bersifat additive: enum `SubtitlePreset` (`none`/`bold`/`clean`/`classic`) dan kolom `jobs.subtitlePreset` dengan default `none`. Job lama otomatis bernilai `none` tanpa backfill dan tidak di-render ulang.

### 4.2. Local Filesystem

**Name:** Job File Storage

**Type:** Local filesystem.

**Purpose:** Menyimpan file sumber sementara, transkrip, thumbnail, dan MP4 hasil render untuk setiap Job. Direktori Job menggunakan pola `data/jobs/<job-id>`.

**Key Files:**
- `source.*`: file video sumber; dihapus setelah proses render berhasil. Pada Job gagal, file sumber dipertahankan untuk keperluan debugging.
- `source-thumbnail.jpg`: thumbnail video sumber (frame sumber untuk Job upload; thumbnail asli video untuk Job URL) yang dibuat best-effort saat `prepare` dan dilaporkan lewat callback `/progress` sebagai `thumbnailPath`; dipakai selama Job `running`/`error` dan dihapus setelah Job sukses (setelah `thumbnail.jpg` hasil klip dibuat).
- `transcript.json`: hasil transkripsi Whisper dengan segmen dan word timestamp; dipertahankan.
- `clip-01.mp4`, `clip-02.mp4`, ...: MP4 hasil render, diurutkan berdasarkan skor menurun; dipertahankan dan tidak dihapus otomatis.
- `thumbnail.jpg`: thumbnail dari klip dengan skor tertinggi; dipertahankan, termasuk banner `title_card` bila template aktif.
- `campaign-logo.<ext>` dan/atau `campaign-poster.<ext>`: salinan aset campaign untuk Job campaign, dibuat NestJS saat Job dibuat; dipakai Worker untuk overlay dan ikut terhapus saat Job dihapus. Tidak ada untuk Job non-campaign.
- File sementara seperti `audio.wav`, `*.progress`, `*.part`, `*.ytdl`, `*.tmp`, `.banner-NN.png`, `.sub-NN.ass`, dan `.overlay-*.png` dibersihkan otomatis. Banner/subtitle/overlay sementara dihapus di blok `finally` per klip (dan saat akhir render) sehingga tidak tertinggal setelah render sukses maupun gagal.
- **Data campaign:** `data/campaigns/<campaign-id>/logo.<ext>` dan/atau `poster.<ext>` (PNG/JPEG/WebP tervalidasi magic bytes; logo ≤5 MB, poster ≤10 MB). Direktori campaign dihapus saat campaign dihapus; Job lama tetap memakai salinan asetnya di direktori Job. `data/campaigns/` berada di bawah `data/` yang di-ignore git.
- `captions.txt` tidak disimpan sebagai file tetap di direktori Job. File itu dibentuk di memori oleh NestJS dari metadata Clip saat `GET /api/jobs/{id}/download` diminta dan ditambahkan ke arsip ZIP setelah seluruh mp4 (`store: true`, sehingga isi teks dapat dibaca langsung dari body ZIP). Untuk klip tanpa caption dan tanpa hashtag, `captions.txt` memuat placeholder `(Caption belum tersedia untuk klip ini.)`.

Path yang disimpan sebagai metadata, bila diperlukan, sebaiknya relatif terhadap direktori data dan tidak bergantung pada absolute path mesin tertentu. API menyediakan akses file kepada frontend sehingga frontend tidak perlu mengetahui path filesystem.

### 4.3. Job Queue Storage

**Name:** In-memory Queue

**Type:** In-memory data structure di dalam NestJS.

**Purpose:** Menampung Job yang menunggu diproses dan mengatur pemrosesan satu per satu.

**Persistence:** Tidak persisten. Redis, BullMQ, dan message broker lain tidak digunakan pada MVP.

## 5. External Integrations / APIs

Integrasi berikut berjalan secara lokal pada komputer/host yang menjalankan Clipze, bukan layanan cloud eksternal yang diwajibkan oleh PRD.

### 5.1. Whisper

**Purpose:** Mengubah audio video menjadi transkrip dengan timestamp per kata.

**Integration Method:** Dipanggil oleh Python Worker. Model dikonfigurasi melalui `WHISPER_MODEL`; `small` menjadi acuan target kecepatan, sedangkan `medium` atau `large-v3` merupakan opsi bila diperlukan. `WHISPER_COMPUTE` juga tercantum sebagai environment variable. Untuk bahasa Job eksplisit `id`/`en`, Worker mengirim `initial_prompt` yang sesuai agar ejaan, huruf kapital, dan tanda baca lebih baik; mode deteksi otomatis tidak mengirim `initial_prompt`.

### 5.2. Cloudflare Workers AI

**Purpose:** Menjalankan LLM untuk menganalisis transkrip dan memilih momen berpotensi viral. Cloudflare Workers AI merupakan satu-satunya mesin analisis AI pada scope MVP; fallback heuristik dan penyedia AI lain berada di luar scope.

**Integration Method:** Python Worker memanggil API Workers AI yang kompatibel dengan OpenAI (`POST https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions`) melalui HTTPS dengan header `Authorization: Bearer <CLOUDFLARE_API_TOKEN>`, meminta output JSON terstruktur melalui `response_format` (`json_schema`), dan membaca `choices[0].message.content`. `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, dan `CLOUDFLARE_MODEL` wajib diisi. Model harus mendukung JSON mode dan context window yang cukup untuk satu chunk transkrip.

Aturan pemilihan klip yang diterapkan Worker:

- Preset durasi (Job non-campaign): `15` → 15–30 detik, `30` → 30–60 detik, `60` → 60–90 detik, tidak diisi → 30–60 detik.
- Transkrip dikelompokkan menjadi unit kalimat/frasa dari timestamp kata (batas tanda baca akhir, jeda ≥ 0,6 detik, atau maksimum 15 detik); LLM memilih `start_id`/`end_id` unit. Batas klip diperbaiki ke unit utuh (awal/akhir yang menggantung diperluas, klip pendek diperpanjang ke belakang lebih dulu, klip panjang dipotong dari depan), di-snap ke word timestamp Whisper (toleransi 0,75 detik), lalu diberi padding maksimum 0,20 detik di awal dan 0,25 detik di akhir hanya bila celah kata tetangga dan batas atas durasi mengizinkan. Untuk Job non-campaign berlaku toleransi durasi `0.7 × minimum` sampai `1.3 × maksimum`; untuk Job campaign berlaku rentang ketat `minDurationSeconds <= durasi <= maxDurationSeconds` tanpa toleransi.
- Untuk Job campaign, `brief` (blok konteks berpenjaga) masuk ke prompt panggilan LLM per chunk yang sama sebagai konteks editorial tanpa mengubah format/skema/bahasa/skor. Bila `captionMode=template` dan template memuat `{hook}`, `hook_title` diminta pada panggilan yang sama walau `clipTemplate=none`. Bila `captionMode=template`, caption memakai template dengan `{hook}` diganti hook (fallback `hook_title` → `title` → `Klip N`), baris baru/emoji dipertahankan, kredit `Sumber:` tetap berlaku untuk Job URL, dan total caption ≤1000 code unit UTF-16. `requiredHashtags` digabung di depan hashtag AI tanpa duplikat (case-insensitive) dengan total ≤10.
- Klip yang tumpang tindih dibuang dengan mempertahankan skor tertinggi.
- Klip dengan skor di bawah `CLIP_MIN_SCORE` (bawaan 7) dibuang.
- Urutan klip mengikuti skor menurun; judul Job diambil dari klip berskor tertinggi.
- Jumlah klip mengikuti isi video dan ambang skor, bukan input jumlah klip dari pengguna. Worker menerapkan batas pengaman teknis maksimum 100 klip per Job.
- Untuk semua Job baru, panggilan analisis yang sama juga meminta `caption` (Bahasa Indonesia, 1–2 kalimat, target 120–220 karakter, maks. 300 karakter, tanpa emoji/hashtag/tanda kutip/spoiler, jujur sesuai isi klip) dan `hashtags` (6–10 tag huruf kecil diawali `#`) per klip dalam properti opsional JSON schema (tidak `required`). Worker menormalisasi keduanya dan menggunakan fallback `caption=None`/`hashtags=()` bila kosong/invalid tanpa membuang klip. Untuk Job URL, baris `\n\nSumber: <sourceUrl>` ditempel ke caption setelah teks AI; Job upload tidak mendapat baris sumber. `hook_title` tidak disimpan di DB dan tidak dikirim melalui callback/API; bila kosong/invalid, banner memakai fallback `title` lalu `Klip N`. Untuk `clipTemplate=none` atau payload tanpa field, prompt dan schema tetap meminta `caption`/`hashtags` dan hanya bagian `hook_title` yang tidak diminta. `MAX_RESPONSE_TOKENS` dinaikkan dari 768 menjadi 1024 untuk `hook_title`, lalu menjadi 1536 (28 Desember 2026) agar respons 2 klip + `hook_title` + caption + hashtag tidak terpotong.

### 5.3. FFmpeg / ffprobe

**Purpose:** Merender klip video ke format H.264/AAC dengan loudnorm serta memeriksa hasil render, termasuk filter letterbox (mode `pad`), filter complex smart reframe (crop/blur-fill per shot, mode `smart`), burn-in subtitle ASS dengan libass, dan overlay banner PNG `title_card` di atas hasil framing.

**Integration Method:** Dipanggil oleh Python Worker sebagai tool/proses lokal. Audio klip dinormalisasi dengan loudnorm lalu diberi fade-in 30 ms dan fade-out 50 ms. Mode `smart` juga memanggil scene detection dan ekstraksi frame sampel FFmpeg sebelum render. Untuk subtitle, Worker menulis file `.sub-NN.ass` per klip dari word timestamp Whisper dan menambahkan filter libass `subtitles=filename=...:fontsdir=...:charenc=UTF-8` ke `filter_complex` setelah framing dan sebelum overlay lain pada encode yang sama; file ASS dihapus setelah tiap klip. Untuk `title_card`, Worker membuat PNG RGBA banner dengan Pillow + font bundled, lalu FFmpeg meng-overlay PNG tersebut sebagai input kedua setelah framing selesai (`[0:v]` + `[1:v]` → `[vout]`/`[vout_final]`) dan menghapus PNG sementara setelah tiap klip. Untuk Job campaign (`pipeline/overlays.py`, `pipeline/logo_placement.py`), FFmpeg meng-overlay layer setelah framing dengan urutan base/framing → subtitle → title card opsional (dengan `enable='between(t,0,hook_seconds)'` bila `hookMaxPercent` membatasi) → logo (`enable` penuh; posisi pojok ditentukan deteksi wajah YuNet dari frame sampel) → poster (`enable='gte(t,clip_duration-4)'`, full-frame dengan latar hitam) → CTA PNG dari Pillow (`enable` 4 detik terakhir atau penuh); file sementara `.banner-*.png`/`.sub-NN.ass`/`.overlay-*.png` selalu dibersihkan. Overlay tidak mengubah durasi/audio/codec/dimensi; thumbnail diambil di tengah klip setelah overlay.

### 5.4. yt-dlp

**Purpose:** Mengunduh video dari URL publik berprotokol HTTP/HTTPS, misalnya YouTube.

**Integration Method:** Dipanggil oleh Python Worker sebagai tool/proses lokal.

### 5.5. Internal NestJS–Worker HTTP

**Purpose:** Komunikasi service-to-service untuk mengirim instruksi pemrosesan dari NestJS ke Worker dan mengirim update status/progress/hasil dari Worker ke NestJS.

**Integration Method:** Internal HTTP. NestJS memanggil `POST {WORKER_URL}/internal/source-preview` dengan `{ url }` untuk pratinjau judul/thumbnail sumber sebelum Job dibuat (best-effort, gagal = `{ title: null, thumbnailUrl: null }`). NestJS memanggil `POST {WORKER_URL}/internal/jobs` dengan payload `{ jobId, inputType, sourcePath, sourceUrl, options }`, dengan `options` memuat `durationSeconds`, `language`, `aspectRatio`, `framingMode` (`pad`/`smart`/`blur`; payload lama tanpa field = `pad`), `clipTemplate` (`none`/`title_card`; payload lama tanpa field = `none`), `subtitlePreset` (`none`/`bold`/`clean`/`classic`; payload lama tanpa field = `none`), dan `campaign` (`null` untuk Job non-campaign; objek `{ name, brief, minDurationSeconds, maxDurationSeconds, requiredHashtags, captionMode, captionTemplate, ctaText, ctaTiming, hookMaxPercent, logoFile, posterFile }` untuk Job campaign; payload lama tanpa field = `null`). Worker membalas `202 {"accepted": true}` setelah Job masuk antrean, atau `409` bila Job yang sama masih aktif. Worker melapor ke `POST /internal/jobs/{id}/progress`, `/clips`, `/complete`, dan `/fail`; payload `/clips` membawa `caption` dan `hashtags` per klip (keduanya opsional untuk kompatibilitas mundur). Semua endpoint internal memerlukan header `X-Internal-Token` yang cocok dengan `INTERNAL_API_TOKEN` dan berada di luar prefix `/api`; bila token belum dikonfigurasi, endpoint gagal tertutup. Timeout dispatch menggunakan `WORKER_DISPATCH_TIMEOUT_MS`; batas total pemrosesan menggunakan `WORKER_JOB_TIMEOUT_MS`. Pembatalan best-effort dikirim ke `POST {WORKER_URL}/internal/jobs/{id}/cancel`.

Callback dari Worker memakai timeout `CALLBACK_TIMEOUT_SECONDS`. Error jaringan dan respons 5xx diulang dengan backoff eksponensial sebanyak `CALLBACK_MAX_RETRIES` (bawaan 3 retry setelah percobaan pertama), sedangkan respons 4xx tidak diulang. `sourcePath` harus berbentuk `jobs/<job-id>/<file>` dan resolve di dalam `DATA_DIR`; path absolut atau yang mengandung `..` ditolak.

## 6. Deployment & Infrastructure

**Cloud Provider:** Tidak ditentukan. PRD menyebut aplikasi dijalankan dan dirawat oleh pemilik di komputernya sendiri.

**Key Services Used:**
- NestJS API / Job Manager.
- Python Worker sebagai proses/service terpisah.
- PostgreSQL untuk metadata Job dan Clip.
- Local filesystem untuk file Job.
- Cloudflare Workers AI untuk analisis LLM, serta tool lokal Whisper, FFmpeg/ffprobe, dan yt-dlp.

**Runtime Topology:** NestJS dan Python Worker berjalan sebagai proses/service terpisah dan perlu dapat mengakses direktori file Job yang sama. Detail apakah keduanya dijalankan langsung di host atau menggunakan container belum ditentukan dalam PRD.

**CI/CD Pipeline:** Belum ditentukan.

**Monitoring & Logging:** Belum ditentukan secara spesifik. PRD mensyaratkan kegagalan Job memiliki pesan yang jelas dan error Job tidak membuat server berhenti. Implementasi logging dan monitoring perlu ditetapkan.

**Configuration:** Environment variable yang digunakan:
- NestJS: `MAX_UPLOAD_MB`, `MAX_VIDEO_MINUTES` (bawaan 60), `DATA_DIR`, `WORKER_URL`, `INTERNAL_API_TOKEN`, `WORKER_DISPATCH_TIMEOUT_MS` (bawaan 15000), `WORKER_JOB_TIMEOUT_MS` (bawaan 7200000), `API_PREFIX`, `PORT`, `CORS_ORIGIN`.
- Python Worker: `WORKER_HOST` (bawaan `127.0.0.1`), `WORKER_PORT` (bawaan `8000`), `DATA_DIR` (bawaan `../data`), `NESTJS_URL` (bawaan `http://localhost:3000`), `INTERNAL_API_TOKEN`, `WHISPER_MODEL` (bawaan `small`), `WHISPER_COMPUTE` (bawaan `int8`), `WHISPER_DEVICE` (bawaan `auto`), `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_MODEL`, `LLM_TIMEOUT_SECONDS` (bawaan 120), `LLM_CHUNK_CHARS` (bawaan 6000), `CLIP_MIN_SCORE` (bawaan 7), `FFMPEG_PATH`, `FFPROBE_PATH`, `REFRAME_SAMPLE_FPS` (bawaan 2.0; `>0` sampai 10), `REFRAME_FACE_MODEL_PATH` (opsional; bawaan model YuNet yang dibundel), `CALLBACK_TIMEOUT_SECONDS` (bawaan 10), `CALLBACK_MAX_RETRIES` (bawaan 3), `CALLBACK_BACKOFF_SECONDS` (bawaan 0.5), `LOG_LEVEL` (bawaan `INFO`).

`JOB_TTL_HOURS` tidak lagi menjadi bagian konfigurasi MVP karena Job dan hasilnya tidak dihapus otomatis.

Nilai bawaan dan pembagian variabel yang dibaca oleh NestJS atau Python Worker harus mengikuti konfigurasi aktual dan didokumentasikan di README. Untuk MVP, analisis harus menggunakan Cloudflare Workers AI; mode `auto` yang dapat mengaktifkan fallback heuristik tidak digunakan.

**Urutan deploy caption & hashtags (28 Desember 2026):** deploy migrasi Prisma `20261228000000_add_clip_caption` dan NestJS lebih dulu atau bersamaan dengan Worker. NestJS memakai `ValidationPipe` dengan `whitelist: true` dan `forbidNonWhitelisted: true`, sehingga Worker baru yang mengirim `caption`/`hashtags` ke NestJS lama akan ditolak 400. Sebaliknya, NestJS baru dengan Worker lama tetap aman karena field yang tidak dikirim disimpan sebagai `caption: null` dan `hashtags: []`. Tidak ada environment variable, dependency, atau endpoint baru.

**Urutan deploy Campaign Kit (29 Desember 2026):** deploy **Worker lebih dulu**, baru migrasi Prisma `20261228145026_add_campaign_kit` + NestJS, lalu frontend. Worker baru menerima payload lama tanpa `options.campaign` tanpa perubahan. Worker lama memakai Pydantic `extra="ignore"` sehingga akan diam-diam mengabaikan `options.campaign` dari NestJS baru dan Job campaign kehilangan aturan/brief/overlay/durasi ketat; karena itu NestJS baru tidak boleh aktif sebelum Worker baru. NestJS baru dengan Worker baru kompatibel untuk Job campaign maupun non-campaign. Migrasi bersifat additive sehingga aman untuk Job lama. Tidak ada environment variable, dependency, atau service baru.

**Urutan deploy preset subtitle Phase 1 (30 Desember 2026):** deploy **Worker lebih dulu**, lalu migrasi Prisma `20261230000000_add_job_subtitle_preset` + NestJS, lalu frontend. Worker lama memakai Pydantic `extra="ignore"` sehingga akan mengabaikan `options.subtitlePreset` dari NestJS baru dan klip tidak mendapat subtitle padahal Job tersimpan dengan preset; Worker baru menerima payload lama tanpa field sebagai `none`. NestJS baru harus aktif sebelum frontend karena `ValidationPipe` dengan `forbidNonWhitelisted` akan menolak field `subtitlePreset` yang dikirim form ke NestJS lama. Migrasi bersifat additive dan Job lama otomatis bernilai `none` tanpa backfill. Tidak ada environment variable, dependency, atau service baru; font Plus Jakarta Sans yang sudah dibundel dipakai ulang dan burn-in membutuhkan FFmpeg dengan dukungan libass (build full).

**Cleanup & Retention:**
- Job (metadata di PostgreSQL) beserta file hasilnya di `data/jobs/<job-id>` tidak dihapus otomatis. Tidak ada pembersihan berdasarkan TTL dan tidak ada pembersihan saat server dinyalakan.
- File sumber (`source.*`) tetap dihapus setelah render selesai.
- Pengguna dapat menghapus Job secara manual melalui `DELETE /api/jobs/{id}` untuk membebaskan ruang disk. Penghapusan bersifat permanen dan menghapus metadata Job, seluruh Clip (cascade), dan direktori `data/jobs/<job-id>`. Job berstatus `queued`, `done`, atau `error` dapat dihapus; Job `running` ditolak dengan 409 sampai prosesnya selesai. Job `queued` juga dikeluarkan dari antrean in-memory.
- Konsistensi penghapusan: direktori Job dihapus terlebih dahulu, lalu baris Job dihapus dari PostgreSQL. Bila penghapusan direktori gagal, metadata dipertahankan dan API mengembalikan 500 `JOB_DELETE_FAILED` agar pengguna dapat mencoba lagi; sebaliknya tidak ada Job yang tertinggal menunjuk file yang sudah hilang.
- `captions.txt` tidak ditulis ke direktori Job; file itu dibentuk di memori saat ZIP diminta, sehingga tidak menambah file yang perlu dibersihkan saat Job dihapus.
- Campaign dihapus manual melalui `DELETE /api/campaigns/{id}` beserta direktori `data/campaigns/<id>/`; tidak ada TTL otomatis untuk campaign. Menghapus campaign tidak menghapus Job lama maupun salinan aset di direktori Job. Menghapus Job campaign tidak menghapus campaign.
- Konsekuensinya, penggunaan disk bertambah seiring jumlah Job dan campaign selama pengguna tidak menghapusnya secara manual.

## 7. Security Considerations

PRD belum menetapkan mekanisme keamanan secara lengkap. Hal-hal berikut merupakan kebutuhan yang diketahui dan area yang masih perlu diputuskan, bukan klaim bahwa mekanismenya sudah diterapkan.

**Authentication:** Tidak ada login/register. Aplikasi tidak memiliki akun pengguna dan API tidak mengautentikasi pemanggil.

**Authorization:** Tidak ada pemisahan Job berdasarkan user. Siapa pun yang dapat mengakses API melihat semua Job melalui `GET /api/jobs` dan dapat mengakses stream/unduhan klip dari Job mana pun, serta dapat menghapus Job mana pun melalui `DELETE /api/jobs/{id}`. Hal ini sejalan dengan model aplikasi yang dijalankan pemilik di komputernya sendiri; bila API dapat dijangkau dari luar mesin tersebut, akses perlu dibatasi di tingkat jaringan atau infrastruktur (belum ditentukan).

**Service-to-Service Security:** Endpoint internal NestJS–Worker menggunakan shared token `INTERNAL_API_TOKEN` melalui header `X-Internal-Token`. Bila token belum dikonfigurasi, endpoint internal gagal tertutup (401). Mekanisme rotasi secret dan TLS internal belum ditentukan.

**Data Encryption:** Kebijakan enkripsi saat transit dan saat tersimpan belum ditentukan. Detail TLS untuk komunikasi internal maupun akses frontend juga belum ditentukan.

**Input Validation:**
- Validasi file dan format input (MIME dan ekstensi di NestJS; konten video diperiksa Worker dengan ffprobe pada stage `prepare`).
- URL sumber harus menggunakan HTTP/HTTPS.
- Validasi opsi durasi, bahasa, aspect ratio, framing mode (`pad`/`smart`/`blur`; nilai lain ditolak 400 dengan pesan berbahasa Indonesia), clip template (`none`/`title_card`; nilai lain ditolak 400 dengan pesan "clipTemplate harus salah satu dari none atau title_card."), dan subtitle preset (`none`/`bold`/`clean`/`classic`; nilai lain ditolak 400 dengan pesan "subtitlePreset harus salah satu dari none, bold, clean, atau classic.").
- Batas ukuran upload menggunakan `MAX_UPLOAD_MB`.
- Batas durasi video menggunakan `MAX_VIDEO_MINUTES`.
- Request retry melalui `POST /api/jobs` divalidasi dengan aturan yang sama seperti Job baru.
- Callback `/clips` memvalidasi `caption` (string, maks. 1000 karakter) dan `hashtags` (array string, maks. 10 item, tiap item maks. 31 karakter) melalui DTO; pelanggaran ditolak 400 tanpa menyimpan klip. Caption/hashtag ditampilkan di frontend sebagai teks biasa (React melakukan escaping), bukan HTML.
- Validasi Campaign Kit: aturan bisnis dipusatkan di `campaign-rules.ts` (nama 1–80, brief 1–4000, durasi 5–180 dengan `min < max`, hashtag wajib tervalidasi `[\\p{L}\\p{N}\\p{M}_]{1,30}` setelah NFKC/lowercase/`#` maks. 10 setelah dedupe, `captionMode`/`ctaTiming` enum, `captionTemplate` ≤1000 dan wajib saat mode template, `ctaText` ≤160 dinormalisasi membuang emoji/simbol, `hookMaxPercent` 10–100, checklist ≤10 item × 200 karakter). DTO menerima JSON maupun multipart (array sebagai JSON string, `""` untuk field nullable). Aset divalidasi ekstensi + MIME + magic bytes PNG/JPEG/WebP; logo ≤5 MB, poster ≤10 MB; `FileFieldsInterceptor` membatasi 2 file dan 10 MB per file di multer, file sementara dibersihkan saat validasi gagal. Nama file aset di Job/Worker wajib basename polos. ID campaign mengikuti pola 12 hex; snapshot divalidasi defensif saat dibaca (`parseCampaignSnapshot`). `brief` tidak pernah dikembalikan di API Job.

**File & Resource Safety:**
- File sumber dan hasil dipisahkan berdasarkan direktori Job.
- Path file yang diakses melalui API harus ditentukan oleh backend, bukan berasal dari path arbitrer yang dikirim pengguna.
- Karena tidak ada pembersihan otomatis, penghapusan manual lewat `DELETE /api/jobs/{id}` menjadi cara pemilik membebaskan ruang disk; pertumbuhan penggunaan disk tetap perlu dipantau secara operasional.
- Batas pemrosesan satu Job pada satu waktu membantu membatasi penggunaan resource pada MVP.

Detail implementasi pembatasan akses jaringan saat mengambil URL dan hardening proses Worker belum dijelaskan dalam PRD dan perlu ditetapkan saat implementasi. Perlindungan path traversal diterapkan dengan hanya menerima nama file tunggal (tanpa direktori) untuk file yang disimpan di direktori Job, dan validasi file berdasarkan konten didelegasikan ke ffprobe di Worker.

## 8. Development & Testing Environment

**Local Setup Instructions:** Ikuti README repository `clipze-be` serta `worker/README.md`. README menjelaskan cara menjalankan PostgreSQL, NestJS, Python Worker, serta dependency lokal yang diperlukan (Whisper, FFmpeg/ffprobe, dan yt-dlp) dan kredensial Cloudflare Workers AI (`CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_MODEL`). Setup Worker menggunakan virtualenv Python 3.11+ dan `pip install -e ".[dev]"`.

**Testing Frameworks:**
- NestJS: Vitest (`vitest.config.ts` dan `vitest.config.e2e.ts`).
- Python Worker: pytest untuk unit, kontrak, orchestration, dan integration test; test FFmpeg ditandai `integration`.

**Code Quality Tools:**
- NestJS repository saat ini memiliki konfigurasi Oxlint (`oxlint.json`) dan Prettier (`.prettierrc`).
- Python Worker menggunakan Ruff untuk lint dan format (`ruff check`, `ruff format`).

**Testing Approach:**
- Test backend otomatis dengan Whisper dan Python Worker yang dimock bila sesuai.
- Test kontrak Worker: validasi payload dispatch, autentikasi token, callback, retry/backoff, path safety, dan progress mapping, termasuk `clipTemplate`, `subtitlePreset`, dan payload lama tanpa field.
- Test pipeline Worker dengan adapter palsu untuk prepare/transcribe/analyze/render, serta test integrasi FFmpeg memakai video sintetis. Test `title_card` mencakup prompt/schema kondisional `hook_title` + sanitasi/fallback, layout/PNG banner, overlay FFmpeg mode `pad` dan `smart`, thumbnail ber-banner, serta pembersihan `.banner-NN.png` saat sukses/gagal.
- Test caption posting dan hashtag mencakup prompt/schema (properti opsional, bukan `required`), normalisasi/fallback caption dan hashtag pada semua mode template, penempelan baris `Sumber: <sourceUrl>` untuk Job URL (termasuk batas total 1000 karakter), validasi `ClipCallback`/DTO callback (menolak caption > 1000 karakter, hashtag > 10 item, atau item > 31 karakter), persistensi `Clip.caption`/`Clip.hashtags` termasuk payload lama, serta isi `captions.txt` di ZIP (urutan klip, placeholder klip lama, hashtag kosong).
- Test Campaign Kit mencakup: e2e CRUD campaign (create/list/detail/patch/delete, validasi field & pesan Indonesia, upload/hapus/ganti logo/poster, magic bytes 415, batas 413), e2e `POST /api/jobs` dengan `campaignId` (snapshot, salinan aset, `durationSeconds: null`, `CAMPAIGN_NOT_FOUND`, `CAMPAIGN_ASSET_UNAVAILABLE` + pembersihan direktori Job, campaign dihapus → `campaignId: null` dan `campaign.id: null`), mapper Job (`campaignName`, `campaign`), payload dispatch `options.campaign` (termasuk `null` non-campaign), unit test Worker `CampaignOptions`, prompt brief + instruksi penjaga, durasi ketat, merge hashtag wajib, caption template `{hook}`/baris baru/emoji/kredit sumber/batas UTF-16, overlay/logo placement/timing (`enable_until`, `enable_from`, `hook_window_seconds`, `render_cta_png`), serta test integrasi FFmpeg render kampanye dengan overlay.
- Test subtitle Phase 1 mencakup validasi DTO/pesan Indonesia, default `none`, persistensi dan field respons `subtitlePreset`, payload dispatch (termasuk default untuk payload lama), unit test Worker untuk ketiga preset (kapitalisasi, ukuran, batas kata, warna/sorotan, escaping ASS), margin aman per orientasi, layout maks. 2 baris, pergeseran di atas kotak CTA aktual untuk `end`/`full`, cutoff poster termasuk klip ≤4 detik, skip bahasa di luar `id`/`en` dengan warning tanpa menggagalkan Job, kegagalan subtitle menjadi `RenderError`, pembersihan `.sub-NN.ass`, serta test integrasi FFmpeg untuk burn-in bold/clean/classic, sorotan kata aktif, posisi aman, pergeseran di atas CTA, penyembunyian saat poster, dan cleanup file sementara.
- Test integrasi Prisma/PostgreSQL.
- Test endpoint `GET /api/jobs` (daftar Job), alur retry sebagai Job baru melalui `POST /api/jobs`, serta penghapusan Job melalui `DELETE /api/jobs/{id}` (metadata + Clip + direktori ikut terhapus, 404 untuk id tidak ada/tidak valid, 409 untuk Job `running`, dan kegagalan hapus direktori mempertahankan metadata).
- Gunakan video sintetis dari FFmpeg untuk test yang dapat diotomatisasi.
- Gunakan ffprobe/FFmpeg untuk pemeriksaan semi-otomatis file hasil render.
- Uji manual dengan set minimal 10 video nyata, termasuk variasi podcast, wawancara, tutorial, bahasa Indonesia/Inggris, dan durasi 5–60 menit.
- Uji integrasi mencakup upload, URL/yt-dlp, transkripsi Whisper, analisis Cloudflare Workers AI sungguhan, rendering, preview, download satuan, download ZIP, My Projects, dan retry.

## 9. Future Considerations / Roadmap

Hal-hal berikut tercatat sebagai open question, risiko, atau kebutuhan lanjutan. Ini bukan komitmen implementasi yang sudah dijadwalkan.

1. **Worker communication contract (diputuskan 29 November 2026):** Endpoint internal, payload dispatch, autentikasi `INTERNAL_API_TOKEN`, dan timeout telah ditetapkan (lihat §2 dan §5.5). Format pesan error Worker mengikuti `{ message }` pada endpoint `/fail`.
2. **Restart recovery (diputuskan 29 November 2026):** Job `queued` atau `running` yang terputus saat NestJS atau Worker restart dibiarkan apa adanya; tidak ada auto-resume pada MVP. Antrean persisten tidak termasuk scope.
3. **Job list API (`GET /api/jobs`, diputuskan 29 November 2026):** Respons menggunakan pagination `page`/`limit` (maksimum 100), urutan `createdAt` menurun, dan field mengikuti mapper implementasi. Filter tambahan belum disediakan.
4. **Retry semantics:** Tetapkan data apa yang dikirim saat retry (khususnya untuk input file upload, karena `source.*` dihapus setelah render selesai), serta apakah Job baru menyimpan referensi ke Job asal.
5. **Disk growth & manual deletion (diputuskan 18 Desember 2026):** Job dan hasilnya tetap tidak dihapus otomatis, sehingga penggunaan disk bertambah seiring jumlah Job. Pengguna dapat menghapus Job secara manual melalui `DELETE /api/jobs/{id}`. Penghapusan bersifat permanen dan menghapus direktori `data/jobs/<job-id>` terlebih dahulu, lalu baris Job (Clip ikut ter-cascade) di PostgreSQL; bila penghapusan direktori gagal, metadata dipertahankan dan API mengembalikan 500 `JOB_DELETE_FAILED` agar dapat dicoba lagi. Job `queued`, `done`, dan `error` dapat dihapus; Job `running` ditolak dengan 409 `JOB_NOT_DELETABLE` sampai prosesnya selesai.
6. **LLM failure handling (diputuskan 30 November 2026):** Worker melakukan chunking transkrip, meminta JSON ke Cloudflare Workers AI, lalu memvalidasi setiap item. Bila seluruh respons tidak valid, Job gagal dengan pesan "Analisis AI gagal menghasilkan klip yang valid." Bila tidak ada klip yang mencapai ambang skor, Job gagal dengan pesan yang menyarankan video atau opsi durasi lain. Fallback heuristik tidak digunakan.
7. **Aspect-ratio conversion (diputuskan 30 November 2026; disuperseded untuk mode `smart` oleh keputusan #16):** Mode `pad` (default API/DB) tetap menskalakan frame sumber agar muat lalu di-pad (letterbox) ke kanvas output. Resolusi: `9:16` 1080×1920 (bawaan), `16:9` 1920×1080, `1:1` 1080×1080. Output H.264/AAC, `yuv420p`, `+faststart`, loudness dinormalisasi. Untuk mode `smart`, perilaku framing mengikuti keputusan #16.
8. **Quality threshold calibration:** Ambang awal skor klip adalah 7/10 dan dapat diatur melalui `CLIP_MIN_SCORE`. Nilai final dikalibrasi berdasarkan pengujian pada video nyata.
9. **Performance calibration:** Kalibrasi batas upload, durasi video, model Whisper, dan target waktu proses berdasarkan perangkat pengguna.
10. **Persistent queue:** Antrean persisten seperti Redis/BullMQ tetap di luar scope MVP dan hanya perlu dipertimbangkan jika kebutuhan arsitektur berubah.
11. **Operational observability and deployment:** Strategi logging, monitoring, process supervision, containerization, dan CI/CD belum ditentukan.
12. **Authentication & per-user separation (di luar scope MVP):** Login/register dan pemisahan Job berdasarkan user tidak dikerjakan di MVP. Bila kelak dibutuhkan, Job perlu relasi ke user dan `GET /api/jobs` perlu disaring berdasarkan user.
13. **Bounded LLM analysis (diputuskan 3 Desember 2026):** Setiap panggilan analisis memakai JSON schema terstruktur, maksimum 2 klip per chunk, judul maksimum 80 karakter, alasan maksimum 200 karakter, dan `num_predict` 768 token. Tujuannya mencegah generasi panjang yang melewati timeout. `OLLAMA_TIMEOUT_SECONDS` menjadi 900 detik dan `WORKER_JOB_TIMEOUT_MS` menjadi 7200000 agar video 60 menit dapat selesai pada CPU tanpa GPU. Timeout Ollama kemudian diganti oleh keputusan #15.
14. **Transkripsi tetap sequential (diputuskan 3 Desember 2026):** `BatchedInferencePipeline` faster-whisper diuji pada mesin CPU target dan hanya memberi percepatan 1,2–1,4× dengan `beam_size=5`, sambil menggabungkan 102 segmen menjadi 14 segmen kasar yang mempersulit pemetaan `start_id`/`end_id` per chunk. `beam_size=1` lebih cepat (1,7×) tetapi menurunkan akurasi kata, dan `cpu_threads=8` justru lebih lambat daripada nilai bawaan. Karena itu pipeline tetap memakai transkripsi sequential dengan `beam_size=5`; waktu Job dipenuhi melalui timeout yang lebih longgar, bukan melalui penurunan kualitas transkrip.
15. **LLM backend Cloudflare Workers AI (diputuskan 16 Desember 2026):** Ollama lokal diganti total oleh Cloudflare Workers AI melalui endpoint chat completions yang kompatibel OpenAI. Backend dipilih lewat `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, dan `CLOUDFLARE_MODEL`; `LLM_BACKEND`, `OLLAMA_URL`, `OLLAMA_MODEL`, `OLLAMA_TIMEOUT_SECONDS`, dan `LLM_NUM_CTX` dihapus. JSON schema dikirim lewat `response_format.type = "json_schema"`, batas output tetap 768 token (`max_tokens`), dan timeout per panggilan menjadi `LLM_TIMEOUT_SECONDS` (bawaan 120 detik). Label `engine` pada Job menjadi `Cloudflare <model>`. Kuota gratis Workers AI (10.000 Neuron/hari) bersifat hard cap: bila habis atau kredensial salah, Job gagal dengan pesan "Layanan analisis AI sedang tidak tersedia." dan tidak ada fallback heuristik.
16. **Smart reframe / framing mode (diputuskan 25 Desember 2026):** Job memiliki `framingMode` bertipe enum `pad`/`smart`/`blur` dengan default `pad` di API/DB; frontend mengirim nilai eksplisit dengan default form `smart`. Sejak 1 Januari 2027 mode `blur` merender seluruh klip dengan blur-fill: frame sumber utuh tanpa zoom/crop konten di atas latar blur dari video yang sama, tanpa deteksi wajah/scene (PRD v2.4, US-05.8). Mode `smart` adalah hybrid otomatis per shot, bukan per wajah/frame: (a) semua wajah dalam shot muat di jendela crop penuh berasio target → crop statis/group; (b) satu subjek bergerak (wajahnya muat satu per satu) → crop mengikuti subjek dengan smoothing/dead zone; (c) wajah berjauhan, ada frame dengan wajah yang tidak muat bersama, atau tidak ada wajah → blur-fill (frame utuh di atas latar blur dari video yang sama); (d) rasio sumber ≈ rasio target → full-frame tanpa deteksi. Tidak ada zoom tambahan di luar crop-penuh, tidak ada active-speaker/audio diarization, dan tidak ada kontrol crop/zoom manual. Smart reframe tidak boleh menggagalkan Job: kegagalan deteksi/analisis jatuh ke `pad` atau blur-fill, `Cancelled`/`JobAborted` tetap diteruskan. Detektor wajah memakai `opencv-python-headless` + model YuNet ONNX yang dibundel (lisensi MIT di `models/LICENSE`); `REFRAME_SAMPLE_FPS` (bawaan 2.0) dan `REFRAME_FACE_MODEL_PATH` (opsional) mengatur sampling dan override model. Bila model/OpenCV tidak tersedia, deteksi kosong → blur-fill dan Job tetap berjalan. Payload Worker tanpa `framingMode` diperlakukan sebagai `pad`. Resolusi, codec H.264/AAC, loudnorm, dan `yuv420p` tidak berubah. PRD dinaikkan ke v1.9 (AC-3.2, US-05.5–05.7) dan Non-Goals face tracking direvisi.
17. **Template klip `title_card` + hook title AI (diputuskan 27 Desember 2026):** Job memiliki field `clipTemplate` bertipe enum `none`/`title_card` dengan default `none` di API/DB dan frontend; payload Worker tanpa field diperlakukan sebagai `none`. Saat `title_card`, prompt dan JSON schema analisis per chunk yang sama (bukan panggilan LLM kedua) meminta `hook_title` per klip: Bahasa Indonesia, hard max 64 karakter (target 35–60), 1 kalimat, tanpa emoji/hashtag/tanda kutip/ALL CAPS, jujur didukung isi klip, tanpa spoiler akhir, register mengikuti pembicara, dan tanpa pembuka klise; `hook_title` disanitasi dan dipotong 64 karakter, dan bila kosong/invalid klip tetap valid dengan `hook_title=None`. Hook tidak disimpan di DB, tidak dikirim melalui callback, dan tidak dikembalikan API; `Clip.title` tetap judul deskriptif untuk kartu Project Detail. `MAX_RESPONSE_TOKENS` dinaikkan menjadi 1024. Saat render, Worker membuat banner PNG RGBA dengan Pillow + font bundled `Plus Jakarta Sans` weight 500 (lisensi SIL OFL 1.1): strip putih penuh selebar kanvas pada offset atas `round(0.12 × tinggi kanvas)`, teks hitam `#000000` rata tengah, ukuran dasar 54 px dan padding 28 px vertikal / 48 px horizontal ter-skala `min(width,height)/1080`, auto-shrink sampai 36 px, maksimal 3 baris dengan ellipsis bila perlu. Teks banner memakai fallback `hook_title` → `title` → `Klip N`. PNG di-overlay FFmpeg setelah framing selesai (mode `pad` maupun `smart`), statis sepanjang klip, dan thumbnail dibuat dari klip hasil render sehingga ikut memuat banner. File sementara `.banner-NN.png` selalu dihapus di `finally` per klip; kegagalan Pillow/font menjadi `RenderError` dengan pesan jelas. Tidak ada kontrol posisi/warna/font, editor teks manual, halaman baru, endpoint re-render, atau ganti template setelah Job selesai. Tidak ada dependency npm baru maupun environment variable baru; PRD dinaikkan ke v2.0 (US-25).
18. **Caption posting otomatis + hashtag per klip (diputuskan 28 Desember 2026, melengkapi keputusan #17):** Setiap Job baru (semua `clipTemplate`) mendapat `Clip.caption` (`TEXT` nullable) dan `Clip.hashtags` (`TEXT[]`, default `[]`, 0–10 item) dari panggilan LLM analisis yang sama per chunk. Prompt selalu meminta caption Bahasa Indonesia 1–2 kalimat (target 120–220 karakter, maks. 300) dan 6–10 hashtag huruf kecil; `caption`/`hashtags` adalah properti opsional JSON schema (tidak `required`). Worker menormalisasi caption (buang karakter kontrol/simbol, rapikan whitespace, buang kutip pembungkus, potong 300) dan hashtag (lowercase, `#` di depan, hanya huruf/angka/underscore, maks. 30 karakter setelah `#`, dedupe, maks. 10); nilai kosong/invalid menjadi `caption=None`/`hashtags=()` tanpa membuang klip. Untuk Job input URL dengan caption tidak kosong, Worker menempelkan `\n\nSumber: <sourceUrl>` dan menjaga total caption callback ≤ 1000 karakter dengan memotong bagian AI lebih dulu. `ClipCallback`/DTO membawa `caption` (maks. 1000) dan `hashtags` (maks. 10 item @ 31 karakter); `MAX_RESPONSE_TOKENS` dinaikkan menjadi 1536. API klip mengembalikan `caption` dan `hashtags`; Job lama tetap `null`/`[]` tanpa backfill. Frontend hanya menampilkan read-only dengan aksi salin (tanpa editor, tanpa field form/opsi Job baru). ZIP `/api/jobs/{id}/download` menyertakan `captions.txt` yang dibentuk saat request (bukan file di folder Job). Tidak ada dependency, env var, atau endpoint baru; deploy NestJS lebih dulu/bersamaan dengan Worker karena `forbidNonWhitelisted`. PRD dinaikkan ke v2.1 (US-26).

19. **Campaign Kit reusable (diputuskan 29 Desember 2026, melengkapi keputusan #18):** Campaign disimpan di tabel `campaigns` (field generik: `name`, `brief`, `minDurationSeconds`/`maxDurationSeconds` 5–180, `requiredHashtags` ≤10, `captionMode` `ai`/`template` + `captionTemplate` ≤1000, `ctaText` ≤160 + `ctaTiming` `end`/`full`, `logoFile`/`posterFile`, `hookMaxPercent` 10–100, `postingChecklist` ≤10×200) dan dikelola lewat `/api/campaigns` (modul `campaigns` NestJS: `campaign-rules.ts`, `campaign-snapshot.ts`, `campaign-files.service.ts`, `campaign-file.constants.ts`, `campaign-upload.config.ts`, cleanup interceptor, mapper). Tidak ada logika/hardcode khusus campaign di kode. Job memilih campaign opsional lewat `campaignId` (12 hex); NestJS menyalin aset ke `data/jobs/<id>/campaign-logo.<ext>`/`campaign-poster.<ext>`, menyimpan snapshot JSONB (`version: 1`, termasuk `brief` + nama file salinan), dan menyimpan `durationSeconds: null`. Mutasi/hapus campaign tidak mengubah Job lama (`ON DELETE SET NULL`); hapus Job tidak menghapus campaign. Payload Worker `options.campaign` selalu dikirim (`null` non-campaign) tanpa checklist/id/versi. Pipeline: brief masuk panggilan LLM yang sama sebagai konteks berpenjaga; durasi ketat tanpa toleransi; hashtag wajib digabung deterministik di depan hashtag AI (total ≤10); caption template `{hook}` (hook diminta walau `clipTemplate=none`, fallback `hook_title` → `title` → `Klip N`, baris baru/emoji dipertahankan, kredit `Sumber:` tetap, batas 1000 UTF-16); overlay berurutan base → title card → logo (pojok atas kiri/kanan via YuNet, default kanan, fallback kanan) → poster (full-frame 4 detik terakhir) → CTA (bottom-center 16%, 4 detik terakhir atau penuh); `hookMaxPercent` membatasi banner `title_card` minimal 1 detik; aset hilang/rusak menggagalkan Job. Checklist posting hanya read-only + salin di frontend. Tanpa dependency, env var, atau service baru. Deploy **Worker lebih dulu** karena Worker lama `extra="ignore"` akan mengabaikan `options.campaign`. PRD dinaikkan ke v2.2 (US-27).

20. **Preset subtitle otomatis Phase 1 (diputuskan 30 Desember 2026, melengkapi keputusan #19):** PRD v2.3 (US-28, AC-3.3, AC-3.10) menambahkan opsi Job `subtitlePreset` bertipe enum `SubtitlePreset` (`none`/`bold`/`clean`/`classic`) dengan default `none` di API/DB (termasuk payload Worker lama) dan default form frontend `bold`; preset dipilih sekali saat membuat Job, berlaku untuk semua klip, dan tidak dapat diubah setelahnya (tanpa editor teks/timing/posisi/font/warna, re-render, atau backfill Job lama). Phase 1 hanya menjamin bahasa `id`/`en` (font bundled Plus Jakarta Sans hanya Latin); bila bahasa transkrip di luar itu, Worker mencatat warning, melewati subtitle, dan Job tetap sukses. Worker memakai word timestamp `transcript.json` yang sama tanpa transkripsi kedua, panggilan LLM, atau dependency baru; `pipeline/subtitles.py` membuat ASS per klip (`.sub-NN.ass`) dan `pipeline/media.py` menambahkan filter libass `subtitles=...` pada encode FFmpeg yang sama. Gaya tetap: `bold` kapital ~7% sisi pendek, outline tebal + shadow, sorotan kata aktif lime `#A3E635`, 1–3 kata per halaman; `clean` sentence case ~5.2%, outline/shadow tipis, tanpa kotak/sorotan, hingga 6 kata; `classic` sentence case ~4.5%, kotak gelap transparan, tanpa sorotan, hingga 10 kata; maks. 2 baris, lebar ≤84%, bottom-center dengan margin bawah 23%/9%/11% (portrait/landscape/square). Urutan layer base/framing → subtitle → title card → logo → poster → CTA. Subtitle digeser di atas kotak CTA aktual (`content_top`, jarak 2% sisi pendek) saat CTA aktif (`full` sepanjang klip, `end` 4 detik terakhir) dan tidak digambar pada jendela poster 4 detik terakhir (klip ≤4 detik tanpa subtitle bila poster ada). Kegagalan membuat/menulis ASS atau render subtitle menjadi `RenderError` yang menggagalkan Job; `.sub-NN.ass` selalu dihapus di `finally`. `subtitlePreset=none` mempertahankan output lama. Deploy **Worker lebih dulu**, lalu migrasi `20261230000000_add_job_subtitle_preset` + NestJS, lalu frontend. SRT sidecar, default/locking subtitle campaign, preset tambahan, dan bahasa lain ditunda ke Phase 2. Migrasi additive; tidak ada env var, dependency, atau service baru.

## 10. Project Identification

**Project Name:** Clipze - Backend

**Repository Name:** `clipze-be`

**Repository URL:** https://github.com/anggawidiana/clipze-be

**Primary Contact/Team:** Tidak tercantum dalam PRD.

**Date of Last Update:** 2026-12-30

## 11. Glossary / Acronyms

| Term | Definition |
| --- | --- |
| API | Application Programming Interface; antarmuka HTTP yang digunakan frontend untuk berkomunikasi dengan NestJS. |
| Job | Satu permintaan pemrosesan video. Dalam MVP, satu video submission direpresentasikan oleh satu Job. Job tidak dimiliki user tertentu dan tidak dihapus otomatis; pengguna dapat menghapusnya secara manual melalui `DELETE /api/jobs/{id}` (kecuali saat `running`). |
| Clip | Potongan video hasil pemrosesan sebuah Job. Satu Job dapat menghasilkan nol atau lebih Clip. |
| Job Manager | Bagian NestJS yang membuat Job, mengelola lifecycle dan antrean, serta menyimpan metadata. |
| My Projects | Halaman frontend yang menampilkan daftar seluruh Job, diambil melalui `GET /api/jobs`. |
| Retry | Pengiriman ulang input yang sama melalui `POST /api/jobs` yang membuat Job baru. Job lama yang gagal tidak diubah. |
| Worker | Proses Python terpisah yang menjalankan pipeline media dan AI. |
| Queue | Antrean Job yang menunggu diproses. Pada MVP, antrean berada di memori NestJS dan diproses satu per satu. |
| Stage | Tahap pemrosesan Job: `prepare`, `transcribe`, `analyze`, `render`, dan `done`. |
| Progress | Persentase kemajuan pemrosesan Job dari 0 sampai 100. |
| Whisper | Model/tool transkripsi yang menghasilkan teks beserta timestamp per kata. |
| Cloudflare Workers AI | Layanan inference LLM berbasis API yang digunakan dalam analisis dan pemilihan momen. |
| FFmpeg | Tool pemrosesan media yang digunakan untuk merender klip video. |
| ffprobe | Tool untuk memeriksa informasi teknis file media dan hasil render. |
| Framing mode | Opsi `framingMode` pada Job: `pad` (letterbox hitam, default API/DB) atau `smart` (smart reframe hybrid otomatis per shot; default form frontend). |
| Clip template | Opsi `clipTemplate` pada Job: `none` (tanpa overlay teks, default API/DB/form) atau `title_card` (banner putih full width di bagian atas video berisi hook AI, posisi tetap atas, statis sepanjang klip). |
| Subtitle preset | Opsi `subtitlePreset` pada Job: `none` (default API/DB dan payload lama), `bold` (default form frontend), `clean`, atau `classic`; preset tetap per Job yang di-burn-in ke semua klip, tanpa editor/re-render/backfill. |
| Subtitle ASS / libass | Subtitle dibuat sebagai file ASS sementara `.sub-NN.ass` dari word timestamp Whisper lalu di-burn-in FFmpeg/libass pada encode yang sama; urutan layer base/framing → subtitle → title card → logo → poster → CTA. |
| Hook title | Teks hook Bahasa Indonesia hasil AI (maks. 64 karakter) yang hanya di-burn-in ke banner video saat `clipTemplate=title_card`; tidak disimpan di DB/dikembalikan API. |
| Caption posting | Teks caption/deskripsi siap posting per klip (Bahasa Indonesia, maks. 300 karakter teks AI; untuk Job URL diakhiri `\n\nSumber: <sourceUrl>`) yang disimpan di `Clip.caption` dan ditampilkan read-only di Project Detail; bukan subtitle di dalam video. |
| Hashtag | Daftar 0–10 tag per klip (`Clip.hashtags`), huruf kecil, diawali `#`, maks. 30 karakter setelah `#`; ditampilkan dan disalin bersama caption. |
| `captions.txt` | File teks UTF-8 berisi caption + hashtag semua klip urut `order` yang dibentuk NestJS saat `GET /api/jobs/{id}/download` dan disertakan di ZIP; tidak disimpan di folder Job. |
| yt-dlp | Tool untuk mengunduh video dari URL publik yang didukung. |
| Prisma | ORM yang digunakan NestJS untuk mengakses PostgreSQL. |
| `data/jobs/<job-id>` | Direktori local filesystem untuk menyimpan file yang terkait dengan satu Job. |
| Campaign Kit | Fitur reusable (v2.2, US-27) untuk menyimpan brief dan aturan clipping sebuah campaign (durasi ketat, hashtag wajib, logo, poster, CTA, mode caption + template, batas hook, checklist posting) yang dipilih opsional saat membuat Job. Semua variasi campaign bersifat data, tanpa kode khusus per campaign. |
| Campaign | Entitas di tabel `campaigns` (`/api/campaigns`) berisi konfigurasi Campaign Kit; asetnya disimpan di `data/campaigns/<campaign-id>/`. |
| Snapshot campaign | Salinan konfigurasi campaign yang disimpan di `Job.campaignSnapshot` (`JSONB`) saat Job dibuat, sehingga edit/hapus campaign tidak mengubah Job lama. Respons API Job mengeksposnya sebagai `campaign` dengan `id` nullable. |
| End card / poster | Gambar poster campaign yang ditampilkan full-frame di 4 detik terakhir klip (letterbox hitam bila rasio berbeda); subtitle disembunyikan selama jendela poster. |
| CTA overlay | Teks ajakan (`ctaText`) yang dirender Pillow sebagai overlay bottom-center (offset 16% tinggi kanvas, maks. 3 baris), tampil 4 detik terakhir (`ctaTiming=end`) atau sepanjang klip (`full`); saat CTA aktif, subtitle bergeser ke atas kotak CTA. |
| Hook limit | `hookMaxPercent` (10–100) yang membatasi banner `title_card` ke persentase awal durasi klip (minimal 1 detik); tanpa nilai banner tampil sepanjang klip. |
| MVP | Minimum Viable Product; cakupan minimum Clipze yang ditetapkan dalam PRD. |
