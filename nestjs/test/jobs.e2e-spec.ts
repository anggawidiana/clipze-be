import 'dotenv/config';
import { randomUUID } from 'node:crypto';
import { mkdir, mkdtemp, readdir, rm, stat, writeFile } from 'node:fs/promises';
import { createServer, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { INestApplication } from '@nestjs/common';
import { Test, type TestingModule } from '@nestjs/testing';
import request from 'supertest';
import type { App } from 'supertest/types';
import { configureApp } from '../src/app.setup.js';
import { env } from '../src/config/env.js';
import { PrismaService } from '../src/prisma/prisma.service.js';

const JOB_ID_PATTERN = /^[a-f0-9]{12}$/;
const MISSING_JOB_ID = '000000000000';
const MISSING_CLIP_ID = '00000000-0000-0000-0000-000000000000';
const INTERNAL_TOKEN = 'e2e-internal-token';

/** Valid 1x1 transparent PNG. */
const PNG_BUFFER = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==',
  'base64',
);
/** Starts with a JPEG SOI/APP0 signature; enough for magic-byte validation. */
const JPEG_BUFFER = Buffer.from([
  0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46,
]);

interface WorkerRequest {
  method: string | undefined;
  url: string | undefined;
  body: string;
}

interface JobCampaignBody {
  id: string | null;
  name: string;
  minDurationSeconds: number;
  maxDurationSeconds: number;
  requiredHashtags: string[];
  captionMode: 'ai' | 'template';
  ctaText: string | null;
  ctaTiming: 'end' | 'full';
  hasLogo: boolean;
  hasPoster: boolean;
  hookMaxPercent: number | null;
  postingChecklist: string[];
}

interface CampaignBody {
  id: string;
  name: string;
  brief: string;
  minDurationSeconds: number;
  maxDurationSeconds: number;
  requiredHashtags: string[];
  captionMode: 'ai' | 'template';
  captionTemplate: string | null;
  ctaText: string | null;
  ctaTiming: 'end' | 'full';
  logoUrl: string | null;
  posterUrl: string | null;
  hookMaxPercent: number | null;
  postingChecklist: string[];
  createdAt: string;
  updatedAt: string;
}

interface JobBody {
  id: string;
  inputType: 'upload' | 'url';
  sourceUrl: string | null;
  status: string;
  stage: string | null;
  progress: number;
  durationSeconds: number | null;
  language: string | null;
  aspectRatio: string | null;
  framingMode: string;
  clipTemplate: string;
  subtitlePreset: string;
  campaignId: string | null;
  campaignName: string | null;
  campaign: JobCampaignBody | null;
  thumbnailUrl: string | null;
  clips: unknown[];
}

interface ErrorBody {
  success: false;
  error: { code: string; message: string };
}

interface ListBody {
  success: true;
  data: JobBody[];
  meta: { page: number; limit: number; total: number; totalPages: number };
}

describe('Jobs (e2e)', () => {
  let app: INestApplication<App>;
  let prisma: PrismaService;
  let dataDir: string;
  let workerServer: Server;
  let workerUrl: string;
  const workerRequests: WorkerRequest[] = [];
  const createdJobIds: string[] = [];
  const createdCampaignIds: string[] = [];

  const apiUrl = (path: string) => `/${env.apiPrefix}${path}`;
  const internalUrl = (path: string) => `/internal${path}`;

  beforeAll(async () => {
    dataDir = await mkdtemp(join(tmpdir(), 'clipze-jobs-e2e-'));
    process.env.DATA_DIR = dataDir;
    process.env.INTERNAL_API_TOKEN = INTERNAL_TOKEN;
    // The Worker URL comes from a local .env in development; tests that need
    // Worker dispatch set it explicitly so other Jobs stay queued.
    delete process.env.WORKER_URL;

    workerServer = createServer((request, response) => {
      const chunks: Buffer[] = [];

      request.on('data', (chunk: Buffer) => chunks.push(chunk));
      request.on('end', () => {
        workerRequests.push({
          method: request.method,
          url: request.url,
          body: Buffer.concat(chunks).toString(),
        });
        response.statusCode = 200;
        response.setHeader('content-type', 'application/json');
        response.end(JSON.stringify({ accepted: true }));
      });
    });

    await new Promise<void>((resolve) => {
      workerServer.listen(0, '127.0.0.1', resolve);
    });
    const address = workerServer.address() as AddressInfo;
    workerUrl = `http://127.0.0.1:${address.port}`;

    const { AppModule } = await import('../src/app.module.js');
    const moduleFixture: TestingModule = await Test.createTestingModule({
      imports: [AppModule],
    }).compile();

    app = moduleFixture.createNestApplication();
    configureApp(app);
    await app.init();
    prisma = app.get(PrismaService);
  });

  afterAll(async () => {
    delete process.env.WORKER_URL;
    delete process.env.INTERNAL_API_TOKEN;

    if (prisma) {
      await prisma.job.deleteMany({ where: { id: { in: createdJobIds } } });
      await prisma.campaign.deleteMany({
        where: { id: { in: createdCampaignIds } },
      });
    }

    await app?.close();
    await new Promise<void>((resolve) => workerServer.close(() => resolve()));
    await rm(dataDir, { recursive: true, force: true });
  });

  async function createCampaign(
    overrides: {
      name?: string;
      brief?: string;
      ctaText?: string;
      withAssets?: boolean;
    } = {},
  ): Promise<CampaignBody> {
    const withAssets = overrides.withAssets ?? true;
    let requestBuilder = request(app.getHttpServer())
      .post(apiUrl('/campaigns'))
      .field('name', overrides.name ?? 'David Noah - TikTok only')
      .field('brief', overrides.brief ?? 'Fokus: podcast.')
      .field('minDurationSeconds', '30')
      .field('maxDurationSeconds', '90')
      .field(
        'requiredHashtags',
        JSON.stringify(['#davidnoah', '#fortiscircle']),
      )
      .field('captionMode', 'template')
      .field('captionTemplate', '{hook}\n\nSimak lengkapnya di podcast kami.')
      .field('ctaText', overrides.ctaText ?? 'Cek Fortis Circle di bio')
      .field('ctaTiming', 'end')
      .field('hookMaxPercent', '20')
      .field(
        'postingChecklist',
        JSON.stringify(['Tag akun @davidnoah', 'Pasang link di bio']),
      );

    if (withAssets) {
      requestBuilder = requestBuilder
        .attach('logo', PNG_BUFFER, {
          filename: 'logo.png',
          contentType: 'image/png',
        })
        .attach('poster', JPEG_BUFFER, {
          filename: 'poster.jpg',
          contentType: 'image/jpeg',
        });
    }

    const response = await requestBuilder.expect(201);
    const campaign = (response.body as { data: CampaignBody }).data;
    createdCampaignIds.push(campaign.id);

    return campaign;
  }

  async function createUrlJob(
    extra: Record<string, unknown> = {},
  ): Promise<JobBody> {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .send({ sourceUrl: 'https://example.com/video.mp4', ...extra })
      .expect(201);

    const job = (response.body as { data: JobBody }).data;
    createdJobIds.push(job.id);

    return job;
  }

  async function waitForJobStatus(
    jobId: string,
    status: string,
  ): Promise<JobBody> {
    return vi.waitFor(
      async () => {
        const response = await request(app.getHttpServer())
          .get(apiUrl(`/jobs/${jobId}`))
          .expect(200);
        const job = (response.body as { data: JobBody }).data;

        expect(job.status).toBe(status);

        return job;
      },
      { timeout: 5000, interval: 50 },
    );
  }

  async function waitForWorkerJob(jobId: string): Promise<WorkerRequest> {
    return vi.waitFor(
      () => {
        const found = workerRequests.find(
          (entry) =>
            entry.method === 'POST' &&
            entry.url === '/internal/jobs' &&
            entry.body.includes(`"jobId":"${jobId}"`),
        );

        expect(found).toBeDefined();

        return found as WorkerRequest;
      },
      { timeout: 5000, interval: 50 },
    );
  }

  function postInternal(path: string, body: object) {
    return request(app.getHttpServer())
      .post(internalUrl(path))
      .set('x-internal-token', INTERNAL_TOKEN)
      .send(body);
  }

  function getZip(path: string) {
    return request(app.getHttpServer())
      .get(apiUrl(path))
      .buffer(true)
      .parse((response, callback) => {
        const chunks: Buffer[] = [];
        response.on('data', (chunk: Buffer) => chunks.push(chunk));
        response.on('end', () => callback(null, Buffer.concat(chunks)));
      });
  }

  async function listDirNames(path: string): Promise<string[]> {
    try {
      return (await readdir(path)).sort();
    } catch {
      return [];
    }
  }

  it('creates a Job from a public video URL', async () => {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .send({
        sourceUrl: 'https://example.com/video.mp4',
        durationSeconds: 30,
        language: 'id',
        aspectRatio: '9:16',
      })
      .expect(201);

    const body = response.body as {
      success: true;
      data: JobBody;
      meta: null;
    };
    createdJobIds.push(body.data.id);

    expect(body).toMatchObject({
      success: true,
      meta: null,
      data: {
        inputType: 'url',
        sourceUrl: 'https://example.com/video.mp4',
        status: 'queued',
        stage: null,
        progress: 0,
        durationSeconds: 30,
        language: 'id',
        aspectRatio: '9:16',
        framingMode: 'pad',
        clipTemplate: 'none',
        subtitlePreset: 'none',
        clips: [],
      },
    });
    expect(body.data.id).toMatch(JOB_ID_PATTERN);
    expect(JSON.stringify(body)).not.toContain(dataDir);
  });

  it('stores a smart framingMode and returns it in detail and list', async () => {
    const job = await createUrlJob({ framingMode: 'smart' });

    expect(job.framingMode).toBe('smart');

    const detail = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}`))
      .expect(200);

    expect((detail.body as { data: JobBody }).data.framingMode).toBe('smart');

    const list = await request(app.getHttpServer())
      .get(apiUrl('/jobs?page=1&limit=100'))
      .expect(200);
    const item = (list.body as ListBody).data.find(
      (entry) => entry.id === job.id,
    );

    expect(item?.framingMode).toBe('smart');
  });

  it('stores a blur framingMode and returns it in detail and list', async () => {
    const job = await createUrlJob({ framingMode: 'blur' });

    expect(job.framingMode).toBe('blur');

    const detail = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}`))
      .expect(200);

    expect((detail.body as { data: JobBody }).data.framingMode).toBe('blur');

    const list = await request(app.getHttpServer())
      .get(apiUrl('/jobs?page=1&limit=100'))
      .expect(200);
    const item = (list.body as ListBody).data.find(
      (entry) => entry.id === job.id,
    );

    expect(item?.framingMode).toBe('blur');
  });

  it('rejects an unsupported framingMode', async () => {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .send({
        sourceUrl: 'https://example.com/video.mp4',
        framingMode: 'crop',
      })
      .expect(400);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: {
        code: 'VALIDATION_ERROR',
        message: 'framingMode harus salah satu dari pad, smart, atau blur.',
      },
    });
  });

  it('stores a title_card clipTemplate and returns it in detail and list', async () => {
    const job = await createUrlJob({ clipTemplate: 'title_card' });

    expect(job.clipTemplate).toBe('title_card');

    const detail = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}`))
      .expect(200);

    expect((detail.body as { data: JobBody }).data.clipTemplate).toBe(
      'title_card',
    );

    const list = await request(app.getHttpServer())
      .get(apiUrl('/jobs?page=1&limit=100'))
      .expect(200);
    const item = (list.body as ListBody).data.find(
      (entry) => entry.id === job.id,
    );

    expect(item?.clipTemplate).toBe('title_card');
  });

  it('rejects an unsupported clipTemplate', async () => {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .send({
        sourceUrl: 'https://example.com/video.mp4',
        clipTemplate: 'foo',
      })
      .expect(400);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: {
        code: 'VALIDATION_ERROR',
        message: 'clipTemplate harus salah satu dari none atau title_card.',
      },
    });
  });

  it('stores a subtitlePreset and returns it in detail and list', async () => {
    const job = await createUrlJob({ subtitlePreset: 'bold' });

    expect(job.subtitlePreset).toBe('bold');

    const detail = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}`))
      .expect(200);

    expect((detail.body as { data: JobBody }).data.subtitlePreset).toBe('bold');

    const list = await request(app.getHttpServer())
      .get(apiUrl('/jobs?page=1&limit=100'))
      .expect(200);
    const item = (list.body as ListBody).data.find(
      (entry) => entry.id === job.id,
    );

    expect(item?.subtitlePreset).toBe('bold');
  });

  it('rejects an unsupported subtitlePreset', async () => {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .send({
        sourceUrl: 'https://example.com/video.mp4',
        subtitlePreset: 'neon',
      })
      .expect(400);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: {
        code: 'VALIDATION_ERROR',
        message:
          'subtitlePreset harus salah satu dari none, bold, clean, atau classic.',
      },
    });
  });

  it('accepts a video file upload and stores it in the Job directory', async () => {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .field('durationSeconds', '15')
      .attach('file', Buffer.from('fake video content'), {
        filename: 'sample.mp4',
        contentType: 'video/mp4',
      })
      .expect(201);

    const job = (response.body as { data: JobBody }).data;
    createdJobIds.push(job.id);

    expect(job.id).toMatch(JOB_ID_PATTERN);
    expect(job.inputType).toBe('upload');
    expect(job.durationSeconds).toBe(15);

    const sourceFile = await stat(join(dataDir, 'jobs', job.id, 'source.mp4'));
    expect(sourceFile.size).toBeGreaterThan(0);
  });

  it('lists Jobs with pagination metadata', async () => {
    const job = await createUrlJob();

    const response = await request(app.getHttpServer())
      .get(apiUrl('/jobs?page=1&limit=20'))
      .expect(200);

    const body = response.body as ListBody;

    expect(body.success).toBe(true);
    expect(body.meta).toMatchObject({ page: 1, limit: 20 });
    expect(body.meta.total).toBeGreaterThanOrEqual(1);
    expect(body.data.some((item) => item.id === job.id)).toBe(true);
  });

  it('returns a Job detail with an empty clip list', async () => {
    const job = await createUrlJob();

    const response = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}`))
      .expect(200);

    const body = response.body as { success: true; data: JobBody };

    expect(body.data).toMatchObject({
      id: job.id,
      status: 'queued',
      progress: 0,
      clips: [],
    });
  });

  it('returns 404 for a Job that does not exist', async () => {
    const response = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${MISSING_JOB_ID}`))
      .expect(404);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'JOB_NOT_FOUND' },
    });
  });

  it('returns 404 for an invalid Job id format', async () => {
    const response = await request(app.getHttpServer())
      .get(apiUrl('/jobs/not-a-job'))
      .expect(404);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'JOB_NOT_FOUND' },
    });
  });

  it('deletes a Job with its clips and files', async () => {
    const job = await createUrlJob();
    const clipId = randomUUID();
    const jobDirectory = join(dataDir, 'jobs', job.id);

    await mkdir(jobDirectory, { recursive: true });
    await writeFile(join(jobDirectory, 'clip-01.mp4'), Buffer.from('clip'));
    await prisma.clip.create({
      data: {
        id: clipId,
        jobId: job.id,
        order: 1,
        score: 8,
        startSeconds: 0,
        endSeconds: 10,
        fileName: 'clip-01.mp4',
      },
    });

    const response = await request(app.getHttpServer())
      .delete(apiUrl(`/jobs/${job.id}`))
      .expect(200);

    expect(response.body).toMatchObject({
      success: true,
      data: { id: job.id },
      meta: null,
    });

    await expect(stat(jobDirectory)).rejects.toThrow();
    await expect(prisma.clip.count({ where: { jobId: job.id } })).resolves.toBe(
      0,
    );
    await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}`))
      .expect(404);
    await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/clips`))
      .expect(404);

    const listResponse = await request(app.getHttpServer())
      .get(apiUrl('/jobs?page=1&limit=100'))
      .expect(200);
    const list = listResponse.body as ListBody;

    expect(list.data.some((item) => item.id === job.id)).toBe(false);
  });

  it('returns 404 when deleting a Job that does not exist', async () => {
    const response = await request(app.getHttpServer())
      .delete(apiUrl(`/jobs/${MISSING_JOB_ID}`))
      .expect(404);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'JOB_NOT_FOUND' },
    });
  });

  it('returns 404 when deleting a Job with an invalid id', async () => {
    const response = await request(app.getHttpServer())
      .delete(apiUrl('/jobs/not-a-job'))
      .expect(404);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'JOB_NOT_FOUND' },
    });
  });

  it('rejects deleting a running Job', async () => {
    process.env.WORKER_URL = workerUrl;

    try {
      const job = await createUrlJob();
      await waitForWorkerJob(job.id);
      await waitForJobStatus(job.id, 'running');

      const response = await request(app.getHttpServer())
        .delete(apiUrl(`/jobs/${job.id}`))
        .expect(409);

      expect(response.body as ErrorBody).toMatchObject({
        success: false,
        error: { code: 'JOB_NOT_DELETABLE' },
      });

      await request(app.getHttpServer())
        .get(apiUrl(`/jobs/${job.id}`))
        .expect(200);
      await expect(stat(join(dataDir, 'jobs', job.id))).resolves.toBeDefined();

      await postInternal(`/jobs/${job.id}/fail`, {
        message: 'Dibatalkan untuk pengujian.',
      }).expect(200);
    } finally {
      delete process.env.WORKER_URL;
    }
  });

  it('rejects a request that sends both a file and a URL', async () => {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .field('sourceUrl', 'https://example.com/video.mp4')
      .attach('file', Buffer.from('fake video content'), {
        filename: 'sample.mp4',
        contentType: 'video/mp4',
      })
      .expect(400);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'INVALID_SOURCE' },
    });
    await expect(readdir(join(dataDir, 'tmp'))).resolves.toHaveLength(0);
  });

  it('rejects invalid processing options', async () => {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .send({
        sourceUrl: 'https://example.com/video.mp4',
        durationSeconds: 45,
      })
      .expect(400);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'VALIDATION_ERROR' },
    });
  });

  it('rejects a non-video upload', async () => {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .attach('file', Buffer.from('not a video'), {
        filename: 'notes.txt',
        contentType: 'text/plain',
      })
      .expect(415);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'UNSUPPORTED_MEDIA_TYPE' },
    });
  });

  it('accepts an allowed video extension sent as generic binary data', async () => {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .attach('file', Buffer.from('fake video content'), {
        filename: 'sample.mp4',
        contentType: 'application/octet-stream',
      })
      .expect(201);

    const job = (response.body as { data: JobBody }).data;
    createdJobIds.push(job.id);

    expect(job.inputType).toBe('upload');
    const sourceFile = await stat(join(dataDir, 'jobs', job.id, 'source.mp4'));
    expect(sourceFile.size).toBeGreaterThan(0);
  });

  it('rejects an allowed extension with a non-video MIME type', async () => {
    await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .attach('file', Buffer.from('not a video'), {
        filename: 'sample.mp4',
        contentType: 'image/png',
      })
      .expect(415);
  });

  it('rejects a disallowed extension even with a video MIME type', async () => {
    await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .attach('file', Buffer.from('not a video'), {
        filename: 'sample.txt',
        contentType: 'video/mp4',
      })
      .expect(415);
  });

  it('rejects unknown query parameters', async () => {
    const response = await request(app.getHttpServer())
      .get(apiUrl('/jobs?foo=bar'))
      .expect(400);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'VALIDATION_ERROR' },
    });
  });

  it('streams, range-requests, downloads, and zips rendered clips', async () => {
    const job = await createUrlJob();
    const clipId = randomUUID();
    const clipFileName = 'clip-01.mp4';
    const clipContent = Buffer.from('fake rendered mp4 bytes');
    const jobDirectory = join(dataDir, 'jobs', job.id);

    await mkdir(jobDirectory, { recursive: true });
    await writeFile(join(jobDirectory, clipFileName), clipContent);
    await prisma.clip.create({
      data: {
        id: clipId,
        jobId: job.id,
        order: 1,
        title: 'Klip uji',
        reason: 'Pengujian endpoint file.',
        score: 8,
        startSeconds: 0,
        endSeconds: 10,
        fileName: clipFileName,
      },
    });

    const detailResponse = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}`))
      .expect(200);
    const detail = (
      detailResponse.body as {
        data: JobBody & {
          clips: Array<{ id: string; streamUrl: string; downloadUrl: string }>;
        };
      }
    ).data;

    expect(detail.clips).toHaveLength(1);
    expect(detail.clips[0]).toMatchObject({
      id: clipId,
      caption: null,
      hashtags: [],
      streamUrl: apiUrl(`/jobs/${job.id}/clips/${clipId}/stream`),
      downloadUrl: apiUrl(`/jobs/${job.id}/clips/${clipId}/download`),
    });

    const listResponse = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/clips`))
      .expect(200);
    const listBody = listResponse.body as {
      success: true;
      data: Array<{
        id: string;
        caption: string | null;
        hashtags: string[];
        streamUrl: string;
        downloadUrl: string;
      }>;
      meta: null;
    };

    expect(listBody).toMatchObject({ success: true, meta: null });
    expect(listBody.data).toHaveLength(1);
    expect(listBody.data[0]).toMatchObject({
      id: clipId,
      caption: null,
      hashtags: [],
      streamUrl: apiUrl(`/jobs/${job.id}/clips/${clipId}/stream`),
      downloadUrl: apiUrl(`/jobs/${job.id}/clips/${clipId}/download`),
    });

    const clipDetailResponse = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/clips/${clipId}`))
      .expect(200);
    const clipDetail = (
      clipDetailResponse.body as {
        data: {
          id: string;
          jobId: string;
          caption: string | null;
          hashtags: string[];
          streamUrl: string;
          downloadUrl: string;
        };
      }
    ).data;

    expect(clipDetail).toMatchObject({
      id: clipId,
      jobId: job.id,
      caption: null,
      hashtags: [],
      streamUrl: apiUrl(`/jobs/${job.id}/clips/${clipId}/stream`),
      downloadUrl: apiUrl(`/jobs/${job.id}/clips/${clipId}/download`),
    });

    const streamResponse = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/clips/${clipId}/stream`))
      .expect(200);

    expect(streamResponse.headers['content-type']).toBe('video/mp4');
    expect(streamResponse.headers['accept-ranges']).toBe('bytes');
    expect(streamResponse.body).toEqual(clipContent);

    const rangeResponse = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/clips/${clipId}/stream`))
      .set('Range', 'bytes=0-3')
      .expect(206);

    expect(rangeResponse.headers['content-range']).toBe(
      `bytes 0-3/${clipContent.length}`,
    );
    expect(rangeResponse.body).toEqual(clipContent.subarray(0, 4));

    const downloadResponse = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/clips/${clipId}/download`))
      .expect(200);

    expect(downloadResponse.headers['content-disposition']).toContain(
      'attachment',
    );
    expect(downloadResponse.body).toEqual(clipContent);

    const zipResponse = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/download`))
      .buffer(true)
      .parse((response, callback) => {
        const chunks: Buffer[] = [];
        response.on('data', (chunk: Buffer) => chunks.push(chunk));
        response.on('end', () => callback(null, Buffer.concat(chunks)));
      })
      .expect(200);

    const zipBody = zipResponse.body as Buffer;

    expect(zipResponse.headers['content-type']).toBe('application/zip');
    expect(zipBody.length).toBeGreaterThan(0);
    expect(zipBody.subarray(0, 2).toString()).toBe('PK');
    expect(zipBody.includes(Buffer.from('captions.txt'))).toBe(true);

    const zipText = zipBody.toString('utf8');

    expect(zipText).toContain('CLIPZE - CAPTION POSTING');
    expect(zipText).toContain(`Job: ${job.id} - Tanpa judul`);
    expect(zipText).toContain('Klip 01 - Klip uji (skor 8/10)');
    expect(zipText).toContain('(Caption belum tersedia untuk klip ini.)');
  });

  it('stores clip captions and hashtags from Worker callbacks and includes them in the ZIP', async () => {
    process.env.WORKER_URL = workerUrl;

    try {
      const job = await createUrlJob();
      await waitForWorkerJob(job.id);
      await waitForJobStatus(job.id, 'running');

      const jobDirectory = join(dataDir, 'jobs', job.id);
      await mkdir(jobDirectory, { recursive: true });
      await writeFile(join(jobDirectory, 'clip-01.mp4'), Buffer.from('clip 1'));
      await writeFile(join(jobDirectory, 'clip-02.mp4'), Buffer.from('clip 2'));

      const caption =
        'Caption posting pertama.\n\nSumber: https://example.com/video.mp4';

      await postInternal(`/jobs/${job.id}/clips`, {
        clips: [
          {
            order: 1,
            title: 'Klip bercaption',
            reason: 'Alasan.',
            caption,
            hashtags: ['#bisnis', '#mindset'],
            score: 8,
            startSeconds: 0,
            endSeconds: 10,
            fileName: 'clip-01.mp4',
          },
          {
            order: 2,
            title: 'Klip lama',
            score: 7,
            startSeconds: 10,
            endSeconds: 20,
            fileName: 'clip-02.mp4',
          },
        ],
      }).expect(200);

      const detailResponse = await request(app.getHttpServer())
        .get(apiUrl(`/jobs/${job.id}`))
        .expect(200);
      const detail = (
        detailResponse.body as {
          data: JobBody & {
            clips: Array<{
              id: string;
              order: number;
              caption: string | null;
              hashtags: string[];
            }>;
          };
        }
      ).data;

      expect(detail.clips).toHaveLength(2);
      expect(detail.clips[0]).toMatchObject({
        order: 1,
        caption,
        hashtags: ['#bisnis', '#mindset'],
      });
      expect(detail.clips[1]).toMatchObject({
        order: 2,
        caption: null,
        hashtags: [],
      });

      const clipId = detail.clips[0]?.id as string;

      const listResponse = await request(app.getHttpServer())
        .get(apiUrl(`/jobs/${job.id}/clips`))
        .expect(200);
      expect(listResponse.body).toMatchObject({
        data: [
          { id: clipId, caption, hashtags: ['#bisnis', '#mindset'] },
          { caption: null, hashtags: [] },
        ],
      });

      const clipResponse = await request(app.getHttpServer())
        .get(apiUrl(`/jobs/${job.id}/clips/${clipId}`))
        .expect(200);
      expect((clipResponse.body as { data: unknown }).data).toMatchObject({
        id: clipId,
        caption,
        hashtags: ['#bisnis', '#mindset'],
      });

      const zipResponse = await getZip(`/jobs/${job.id}/download`).expect(200);
      const zipText = (zipResponse.body as Buffer).toString('utf8');

      expect(zipText).toContain('captions.txt');
      expect(zipText).toContain(`Job: ${job.id} - Tanpa judul`);
      expect(zipText).toContain('Klip 01 - Klip bercaption (skor 8/10)');
      expect(zipText).toContain(caption);
      expect(zipText).toContain('#bisnis #mindset');
      expect(zipText).toContain('Klip 02 - Klip lama (skor 7/10)');
      expect(zipText).toContain('(Caption belum tersedia untuk klip ini.)');
      expect(zipText.indexOf('Klip 01 - Klip bercaption')).toBeLessThan(
        zipText.indexOf('Klip 02 - Klip lama'),
      );

      await postInternal(`/jobs/${job.id}/fail`, {
        message: 'Selesai untuk pengujian.',
      }).expect(200);
    } finally {
      delete process.env.WORKER_URL;
    }
  });

  it('rejects invalid caption and hashtags in Worker clip callbacks', async () => {
    process.env.WORKER_URL = workerUrl;

    try {
      const job = await createUrlJob();
      await waitForWorkerJob(job.id);
      await waitForJobStatus(job.id, 'running');

      const baseClip = {
        order: 1,
        title: 'Klip uji',
        score: 8,
        startSeconds: 0,
        endSeconds: 10,
        fileName: 'clip-01.mp4',
      };

      const tooManyHashtags = await postInternal(`/jobs/${job.id}/clips`, {
        clips: [
          {
            ...baseClip,
            hashtags: Array.from({ length: 11 }, (_, index) => `#tag${index}`),
          },
        ],
      }).expect(400);

      expect(tooManyHashtags.body as ErrorBody).toMatchObject({
        success: false,
        error: { code: 'VALIDATION_ERROR' },
      });

      await postInternal(`/jobs/${job.id}/clips`, {
        clips: [{ ...baseClip, caption: 'x'.repeat(1001) }],
      }).expect(400);

      await postInternal(`/jobs/${job.id}/clips`, {
        clips: [{ ...baseClip, hashtags: [`#${'a'.repeat(31)}`] }],
      }).expect(400);

      const detailResponse = await request(app.getHttpServer())
        .get(apiUrl(`/jobs/${job.id}`))
        .expect(200);

      expect((detailResponse.body as { data: JobBody }).data.clips).toEqual([]);

      await postInternal(`/jobs/${job.id}/fail`, {
        message: 'Selesai untuk pengujian.',
      }).expect(200);
    } finally {
      delete process.env.WORKER_URL;
    }
  });

  it('serves a Job thumbnail when one is available', async () => {
    const job = await createUrlJob();
    const jobDirectory = join(dataDir, 'jobs', job.id);

    await mkdir(jobDirectory, { recursive: true });
    await writeFile(join(jobDirectory, 'thumbnail.jpg'), Buffer.from('jpeg'));
    await prisma.job.update({
      where: { id: job.id },
      data: { thumbnailPath: 'thumbnail.jpg' },
    });

    const response = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/thumbnail`))
      .expect(200);

    expect(response.headers['content-type']).toBe('image/jpeg');
    expect(response.body).toEqual(Buffer.from('jpeg'));
  });

  it('returns an empty clip collection for a Job without clips', async () => {
    const job = await createUrlJob();

    const response = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/clips`))
      .expect(200);

    expect(response.body).toMatchObject({
      success: true,
      data: [],
      meta: null,
    });
  });

  it('returns 404 when listing clips of a Job that does not exist', async () => {
    const response = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${MISSING_JOB_ID}/clips`))
      .expect(404);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'JOB_NOT_FOUND' },
    });
  });

  it('returns 404 for a clip that does not exist', async () => {
    const job = await createUrlJob();

    const response = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/clips/${MISSING_CLIP_ID}`))
      .expect(404);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'CLIP_NOT_FOUND' },
    });
  });

  it('returns 404 when downloading a ZIP for a Job without clips', async () => {
    const job = await createUrlJob();

    const response = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/download`))
      .expect(404);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'CLIP_NOT_FOUND' },
    });
  });

  it('returns 404 for an unknown clip', async () => {
    const job = await createUrlJob();

    const response = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/clips/${MISSING_CLIP_ID}/stream`))
      .expect(404);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'CLIP_NOT_FOUND' },
    });
  });

  it('processes a Job through the internal Worker callbacks', async () => {
    process.env.WORKER_URL = workerUrl;

    try {
      const job = await createUrlJob({
        durationSeconds: 30,
        framingMode: 'smart',
        clipTemplate: 'title_card',
        subtitlePreset: 'clean',
      });
      const workerRequest = await waitForWorkerJob(job.id);

      expect(JSON.parse(workerRequest.body)).toMatchObject({
        jobId: job.id,
        inputType: 'url',
        sourceUrl: 'https://example.com/video.mp4',
        sourcePath: null,
        options: {
          durationSeconds: 30,
          language: null,
          aspectRatio: null,
          framingMode: 'smart',
          clipTemplate: 'title_card',
          subtitlePreset: 'clean',
          campaign: null,
        },
      });

      await waitForJobStatus(job.id, 'running');

      const progressResponse = await postInternal(`/jobs/${job.id}/progress`, {
        stage: 'transcribe',
        progress: 45,
        sourceDurationSeconds: 300,
      }).expect(200);

      expect(progressResponse.body).toMatchObject({ accepted: true });

      const progressDetail = await request(app.getHttpServer())
        .get(apiUrl(`/jobs/${job.id}`))
        .expect(200);
      expect((progressDetail.body as { data: JobBody }).data).toMatchObject({
        stage: 'transcribe',
        progress: 45,
      });

      await writeFile(
        join(dataDir, 'jobs', job.id, 'clip-01.mp4'),
        Buffer.from('fake rendered clip'),
      );

      const clipsResponse = await postInternal(`/jobs/${job.id}/clips`, {
        clips: [
          {
            order: 1,
            title: 'Klip uji',
            reason: 'Momen menarik.',
            score: 8,
            startSeconds: 1,
            endSeconds: 11,
            fileName: 'clip-01.mp4',
          },
        ],
      }).expect(200);

      expect(clipsResponse.body).toMatchObject({ accepted: true });

      const completeResponse = await postInternal(`/jobs/${job.id}/complete`, {
        title: 'Video uji',
        thumbnailPath: 'thumbnail.jpg',
        engine: 'ollama',
      }).expect(200);

      expect(completeResponse.body).toMatchObject({ accepted: true });

      const done = await waitForJobStatus(job.id, 'done');

      expect(done).toMatchObject({
        stage: 'done',
        progress: 100,
        title: 'Video uji',
        engine: 'ollama',
        // The user's clip duration option must not be overwritten by the
        // source video duration reported by the Worker.
        durationSeconds: 30,
        thumbnailUrl: apiUrl(`/jobs/${job.id}/thumbnail`),
      });

      const clips = done.clips as Array<{
        order: number;
        score: number;
        streamUrl: string;
      }>;

      expect(clips).toHaveLength(1);
      expect(clips[0]).toMatchObject({ order: 1, score: 8 });
      expect(clips[0]?.streamUrl).toContain(`/jobs/${job.id}/clips/`);
      expect(clips[0]?.streamUrl).toContain('/stream');
    } finally {
      delete process.env.WORKER_URL;
    }
  });

  it('marks a Job as error when the Worker reports a failure', async () => {
    process.env.WORKER_URL = workerUrl;

    try {
      const job = await createUrlJob();
      await waitForWorkerJob(job.id);
      await waitForJobStatus(job.id, 'running');

      const response = await postInternal(`/jobs/${job.id}/fail`, {
        message: 'Video tidak dapat diproses.',
      }).expect(200);

      expect(response.body).toMatchObject({ accepted: true });

      const failed = await waitForJobStatus(job.id, 'error');

      expect(failed.errorMessage).toBe('Video tidak dapat diproses.');
    } finally {
      delete process.env.WORKER_URL;
    }
  });

  it('rejects a video longer than MAX_VIDEO_MINUTES', async () => {
    process.env.WORKER_URL = workerUrl;

    try {
      const job = await createUrlJob();
      await waitForWorkerJob(job.id);
      await waitForJobStatus(job.id, 'running');

      await postInternal(`/jobs/${job.id}/progress`, {
        stage: 'prepare',
        progress: 5,
        sourceDurationSeconds: 61 * 60,
      }).expect(200);

      const failed = await waitForJobStatus(job.id, 'error');

      expect(failed.errorMessage).toBe(
        'Durasi video melebihi batas maksimal 60 menit.',
      );
    } finally {
      delete process.env.WORKER_URL;
    }
  });

  it('creates an upload Job with a campaign snapshot and copies campaign assets', async () => {
    const campaign = await createCampaign();

    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .field('campaignId', campaign.id)
      .field('durationSeconds', '30')
      .field('framingMode', 'smart')
      .field('clipTemplate', 'title_card')
      .attach('file', Buffer.from('fake video content'), {
        filename: 'campaign-source.mp4',
        contentType: 'video/mp4',
      })
      .expect(201);

    const job = (response.body as { data: JobBody }).data;
    createdJobIds.push(job.id);

    const expectedCampaign: JobCampaignBody = {
      id: campaign.id,
      name: 'David Noah - TikTok only',
      minDurationSeconds: 30,
      maxDurationSeconds: 90,
      requiredHashtags: ['#davidnoah', '#fortiscircle'],
      captionMode: 'template',
      ctaText: 'Cek Fortis Circle di bio',
      ctaTiming: 'end',
      hasLogo: true,
      hasPoster: true,
      hookMaxPercent: 20,
      postingChecklist: ['Tag akun @davidnoah', 'Pasang link di bio'],
    };

    expect(job).toMatchObject({
      inputType: 'upload',
      durationSeconds: null,
      framingMode: 'smart',
      clipTemplate: 'title_card',
      campaignId: campaign.id,
      campaignName: campaign.name,
    });
    expect(job.campaign).toEqual(expectedCampaign);
    expect(job.campaign).not.toHaveProperty('brief');
    expect(job.campaign).not.toHaveProperty('captionTemplate');
    expect(job.campaign).not.toHaveProperty('logoFile');
    expect(job.campaign).not.toHaveProperty('posterFile');
    expect(JSON.stringify(job)).not.toContain(dataDir);

    const jobDirectory = join(dataDir, 'jobs', job.id);
    const sourceStat = await stat(join(jobDirectory, 'source.mp4'));
    expect(sourceStat.size).toBeGreaterThan(0);
    const logoStat = await stat(join(jobDirectory, 'campaign-logo.png'));
    expect(logoStat.size).toBe(PNG_BUFFER.length);
    const posterStat = await stat(join(jobDirectory, 'campaign-poster.jpg'));
    expect(posterStat.size).toBe(JPEG_BUFFER.length);

    const detailResponse = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}`))
      .expect(200);
    const detail = (detailResponse.body as { data: JobBody }).data;
    expect(detail).toMatchObject({
      campaignId: campaign.id,
      campaignName: campaign.name,
      durationSeconds: null,
    });
    expect(detail.campaign).toEqual(expectedCampaign);

    const listResponse = await request(app.getHttpServer())
      .get(apiUrl('/jobs?page=1&limit=100'))
      .expect(200);
    const listItem = (listResponse.body as ListBody).data.find(
      (entry) => entry.id === job.id,
    );
    expect(listItem).toMatchObject({
      campaignId: campaign.id,
      campaignName: campaign.name,
      durationSeconds: null,
    });
    expect(listItem).not.toHaveProperty('campaign');
  });

  it('sends the campaign snapshot to the Worker without checklist or storage details', async () => {
    process.env.WORKER_URL = workerUrl;

    try {
      const campaign = await createCampaign();
      const job = await createUrlJob({
        campaignId: campaign.id,
        durationSeconds: 30,
        framingMode: 'smart',
        clipTemplate: 'title_card',
      });
      const workerRequest = await waitForWorkerJob(job.id);
      const payload = JSON.parse(workerRequest.body) as {
        options: {
          durationSeconds: number | null;
          framingMode: string;
          clipTemplate: string;
          subtitlePreset: string;
          campaign: Record<string, unknown>;
        };
      };

      expect(payload.options).toMatchObject({
        durationSeconds: null,
        framingMode: 'smart',
        clipTemplate: 'title_card',
        subtitlePreset: 'none',
      });
      expect(payload.options.campaign).toEqual({
        name: 'David Noah - TikTok only',
        brief: 'Fokus: podcast.',
        minDurationSeconds: 30,
        maxDurationSeconds: 90,
        requiredHashtags: ['#davidnoah', '#fortiscircle'],
        captionMode: 'template',
        captionTemplate: '{hook}\n\nSimak lengkapnya di podcast kami.',
        ctaText: 'Cek Fortis Circle di bio',
        ctaTiming: 'end',
        hookMaxPercent: 20,
        logoFile: 'campaign-logo.png',
        posterFile: 'campaign-poster.jpg',
      });
      expect(payload.options.campaign).not.toHaveProperty('postingChecklist');
      expect(payload.options.campaign).not.toHaveProperty('campaignId');
      expect(payload.options.campaign).not.toHaveProperty('version');

      await waitForJobStatus(job.id, 'running');
      await postInternal(`/jobs/${job.id}/fail`, {
        message: 'Selesai untuk pengujian.',
      }).expect(200);
    } finally {
      delete process.env.WORKER_URL;
    }
  });

  it('keeps non-campaign Jobs backward compatible', async () => {
    await createCampaign();
    const job = await createUrlJob({ durationSeconds: 30 });

    expect(job).toMatchObject({
      campaignId: null,
      campaignName: null,
      campaign: null,
      durationSeconds: 30,
    });

    const detailResponse = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}`))
      .expect(200);
    expect((detailResponse.body as { data: JobBody }).data).toMatchObject({
      campaignId: null,
      campaignName: null,
      campaign: null,
      durationSeconds: 30,
    });

    const listResponse = await request(app.getHttpServer())
      .get(apiUrl('/jobs?page=1&limit=100'))
      .expect(200);
    const listItem = (listResponse.body as ListBody).data.find(
      (entry) => entry.id === job.id,
    );
    expect(listItem).toMatchObject({
      campaignId: null,
      campaignName: null,
      durationSeconds: 30,
    });
    expect(listItem).not.toHaveProperty('campaign');
  });

  it('keeps the campaign snapshot when the campaign is edited or deleted later', async () => {
    const campaign = await createCampaign();
    const job = await createUrlJob({ campaignId: campaign.id });
    const originalCampaign: JobCampaignBody = {
      id: campaign.id,
      name: 'David Noah - TikTok only',
      minDurationSeconds: 30,
      maxDurationSeconds: 90,
      requiredHashtags: ['#davidnoah', '#fortiscircle'],
      captionMode: 'template',
      ctaText: 'Cek Fortis Circle di bio',
      ctaTiming: 'end',
      hasLogo: true,
      hasPoster: true,
      hookMaxPercent: 20,
      postingChecklist: ['Tag akun @davidnoah', 'Pasang link di bio'],
    };

    await request(app.getHttpServer())
      .patch(apiUrl(`/campaigns/${campaign.id}`))
      .field('ctaText', 'CTA diperbarui')
      .field('requiredHashtags', JSON.stringify(['#barucampaign']))
      .field('captionMode', 'ai')
      .field('removePoster', 'true')
      .attach('logo', JPEG_BUFFER, {
        filename: 'logo-baru.jpg',
        contentType: 'image/jpeg',
      })
      .expect(200);

    const afterEditResponse = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}`))
      .expect(200);
    const afterEdit = (afterEditResponse.body as { data: JobBody }).data;

    expect(afterEdit).toMatchObject({
      campaignId: campaign.id,
      campaignName: campaign.name,
    });
    expect(afterEdit.campaign).toEqual(originalCampaign);

    await request(app.getHttpServer())
      .delete(apiUrl(`/campaigns/${campaign.id}`))
      .expect(200);

    const afterDeleteResponse = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}`))
      .expect(200);
    const afterDelete = (afterDeleteResponse.body as { data: JobBody }).data;

    expect(afterDelete).toMatchObject({
      campaignId: null,
      campaignName: campaign.name,
    });
    expect(afterDelete.campaign).toEqual({
      ...originalCampaign,
      id: null,
    });

    const listResponse = await request(app.getHttpServer())
      .get(apiUrl('/jobs?page=1&limit=100'))
      .expect(200);
    const listItem = (listResponse.body as ListBody).data.find(
      (entry) => entry.id === job.id,
    );
    expect(listItem).toMatchObject({
      campaignId: null,
      campaignName: campaign.name,
    });

    const jobDirectory = join(dataDir, 'jobs', job.id);
    const logoStat = await stat(join(jobDirectory, 'campaign-logo.png'));
    expect(logoStat.size).toBe(PNG_BUFFER.length);
    const posterStat = await stat(join(jobDirectory, 'campaign-poster.jpg'));
    expect(posterStat.size).toBe(JPEG_BUFFER.length);
  });

  it('deletes only the Job directory for a campaign Job and leaves the campaign intact', async () => {
    const campaign = await createCampaign();
    const job = await createUrlJob({ campaignId: campaign.id });
    const jobDirectory = join(dataDir, 'jobs', job.id);
    await mkdir(jobDirectory, { recursive: true });

    await request(app.getHttpServer())
      .delete(apiUrl(`/jobs/${job.id}`))
      .expect(200);

    await expect(stat(jobDirectory)).rejects.toThrow();

    const campaignResponse = await request(app.getHttpServer())
      .get(apiUrl(`/campaigns/${campaign.id}`))
      .expect(200);
    expect((campaignResponse.body as { data: CampaignBody }).data).toEqual(
      campaign,
    );
    const logoStat = await stat(
      join(dataDir, 'campaigns', campaign.id, 'logo.png'),
    );
    expect(logoStat.size).toBe(PNG_BUFFER.length);
    const posterStat = await stat(
      join(dataDir, 'campaigns', campaign.id, 'poster.jpg'),
    );
    expect(posterStat.size).toBe(JPEG_BUFFER.length);
  });

  it('rejects an unknown campaignId without creating a Job or leaving files', async () => {
    const jobsBefore = await prisma.job.count();
    const jobDirsBefore = await listDirNames(join(dataDir, 'jobs'));
    const tempFilesBefore = await listDirNames(join(dataDir, 'tmp'));

    const urlResponse = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .send({
        sourceUrl: 'https://example.com/video.mp4',
        campaignId: MISSING_JOB_ID,
      })
      .expect(400);

    expect(urlResponse.body as ErrorBody).toEqual({
      success: false,
      error: {
        code: 'CAMPAIGN_NOT_FOUND',
        message: 'Campaign yang dipilih tidak ditemukan.',
      },
    });

    const uploadResponse = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .field('campaignId', MISSING_JOB_ID)
      .attach('file', Buffer.from('fake video content'), {
        filename: 'sample.mp4',
        contentType: 'video/mp4',
      })
      .expect(400);

    expect(uploadResponse.body as ErrorBody).toEqual({
      success: false,
      error: {
        code: 'CAMPAIGN_NOT_FOUND',
        message: 'Campaign yang dipilih tidak ditemukan.',
      },
    });

    await expect(prisma.job.count()).resolves.toBe(jobsBefore);
    await expect(listDirNames(join(dataDir, 'jobs'))).resolves.toEqual(
      jobDirsBefore,
    );
    await expect(listDirNames(join(dataDir, 'tmp'))).resolves.toEqual(
      tempFilesBefore,
    );
  });

  it('rejects a malformed campaignId', async () => {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .send({
        sourceUrl: 'https://example.com/video.mp4',
        campaignId: 'not-valid',
      })
      .expect(400);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: {
        code: 'VALIDATION_ERROR',
        message: 'campaignId tidak valid.',
      },
    });
  });

  it('fails with CAMPAIGN_ASSET_UNAVAILABLE when a campaign asset is missing on disk', async () => {
    const campaign = await createCampaign();
    await rm(join(dataDir, 'campaigns', campaign.id, 'logo.png'));
    const jobsBefore = await prisma.job.count();
    const jobDirsBefore = await listDirNames(join(dataDir, 'jobs'));

    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .send({
        sourceUrl: 'https://example.com/video.mp4',
        campaignId: campaign.id,
      })
      .expect(500);

    expect(response.body as ErrorBody).toEqual({
      success: false,
      error: {
        code: 'CAMPAIGN_ASSET_UNAVAILABLE',
        message:
          'Aset campaign tidak ditemukan di penyimpanan. Perbarui campaign lalu coba lagi.',
      },
    });

    await expect(prisma.job.count()).resolves.toBe(jobsBefore);
    await expect(listDirNames(join(dataDir, 'jobs'))).resolves.toEqual(
      jobDirsBefore,
    );
  });

  it('keeps campaign clip captions intact in Job detail and the ZIP', async () => {
    process.env.WORKER_URL = workerUrl;

    try {
      const campaign = await createCampaign();
      const job = await createUrlJob({ campaignId: campaign.id });
      await waitForWorkerJob(job.id);
      await waitForJobStatus(job.id, 'running');

      const jobDirectory = join(dataDir, 'jobs', job.id);
      await mkdir(jobDirectory, { recursive: true });
      await writeFile(join(jobDirectory, 'clip-01.mp4'), Buffer.from('clip 1'));

      const caption =
        'Hook pembuka 🚀\n\nIsi caption dari template.\n\nSumber: https://example.com/video.mp4';

      await postInternal(`/jobs/${job.id}/clips`, {
        clips: [
          {
            order: 1,
            title: 'Klip campaign',
            reason: 'Alasan.',
            caption,
            hashtags: ['#davidnoah', '#fortiscircle'],
            score: 9,
            startSeconds: 0,
            endSeconds: 20,
            fileName: 'clip-01.mp4',
          },
        ],
      }).expect(200);

      const detailResponse = await request(app.getHttpServer())
        .get(apiUrl(`/jobs/${job.id}`))
        .expect(200);
      const detail = (
        detailResponse.body as {
          data: JobBody & {
            clips: Array<{
              caption: string | null;
              hashtags: string[];
            }>;
          };
        }
      ).data;

      expect(detail.campaignId).toBe(campaign.id);
      expect(detail.clips[0]).toMatchObject({
        caption,
        hashtags: ['#davidnoah', '#fortiscircle'],
      });

      const zipResponse = await getZip(`/jobs/${job.id}/download`).expect(200);
      const zipText = (zipResponse.body as Buffer).toString('utf8');

      expect(zipText).toContain('captions.txt');
      expect(zipText).toContain(`Job: ${job.id} - Tanpa judul`);
      expect(zipText).toContain('Klip 01 - Klip campaign (skor 9/10)');
      expect(zipText).toContain(caption);
      expect(zipText).toContain('#davidnoah #fortiscircle');

      await postInternal(`/jobs/${job.id}/fail`, {
        message: 'Selesai untuk pengujian.',
      }).expect(200);
    } finally {
      delete process.env.WORKER_URL;
    }
  });

  it('protects the internal Worker endpoints with the internal token', async () => {
    const job = await createUrlJob();

    const response = await request(app.getHttpServer())
      .post(internalUrl(`/jobs/${job.id}/progress`))
      .send({ stage: 'prepare', progress: 10 })
      .expect(401);

    expect(response.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'INTERNAL_API_UNAUTHORIZED' },
    });
  });
});
