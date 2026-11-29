import 'dotenv/config';
import { randomUUID } from 'node:crypto';
import { mkdir, mkdtemp, readdir, rm, stat, writeFile } from 'node:fs/promises';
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
  const createdJobIds: string[] = [];

  const apiUrl = (path: string) => `/${env.apiPrefix}${path}`;

  beforeAll(async () => {
    dataDir = await mkdtemp(join(tmpdir(), 'clipze-jobs-e2e-'));
    process.env.DATA_DIR = dataDir;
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
    if (prisma) {
      await prisma.job.deleteMany({ where: { id: { in: createdJobIds } } });
    }

    await app?.close();
    await rm(dataDir, { recursive: true, force: true });
  });

  async function createUrlJob(): Promise<JobBody> {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/jobs'))
      .send({ sourceUrl: 'https://example.com/video.mp4' })
      .expect(201);

    const job = (response.body as { data: JobBody }).data;
    createdJobIds.push(job.id);

    return job;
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
        clips: [],
      },
    });
    expect(body.data.id).toMatch(JOB_ID_PATTERN);
    expect(JSON.stringify(body)).not.toContain(dataDir);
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
      streamUrl: apiUrl(`/jobs/${job.id}/clips/${clipId}/stream`),
      downloadUrl: apiUrl(`/jobs/${job.id}/clips/${clipId}/download`),
    });

    const listResponse = await request(app.getHttpServer())
      .get(apiUrl(`/jobs/${job.id}/clips`))
      .expect(200);
    const listBody = listResponse.body as {
      success: true;
      data: Array<{ id: string; streamUrl: string; downloadUrl: string }>;
      meta: null;
    };

    expect(listBody).toMatchObject({ success: true, meta: null });
    expect(listBody.data).toHaveLength(1);
    expect(listBody.data[0]).toMatchObject({
      id: clipId,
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
          streamUrl: string;
          downloadUrl: string;
        };
      }
    ).data;

    expect(clipDetail).toMatchObject({
      id: clipId,
      jobId: job.id,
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
});
