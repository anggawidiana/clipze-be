import 'dotenv/config';
import { mkdtemp, readdir, rm, stat } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { INestApplication } from '@nestjs/common';
import { Test, type TestingModule } from '@nestjs/testing';
import request from 'supertest';
import type { App } from 'supertest/types';
import { configureApp } from '../src/app.setup.js';
import { env } from '../src/config/env.js';
import { PrismaService } from '../src/prisma/prisma.service.js';

const CAMPAIGN_ID_PATTERN = /^[a-f0-9]{12}$/;
const MISSING_CAMPAIGN_ID = '000000000000';

/** Valid 1x1 transparent PNG. */
const PNG_BUFFER = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==',
  'base64',
);
/** Starts with a JPEG SOI/APP0 signature; enough for magic-byte validation. */
const JPEG_BUFFER = Buffer.from([
  0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46,
]);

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

interface ErrorBody {
  success: false;
  error: { code: string; message: string };
}

function binaryParser(
  response: NodeJS.ReadableStream,
  callback: (error: Error | null, body: Buffer) => void,
): void {
  const chunks: Buffer[] = [];

  response.on('data', (chunk: Buffer) => chunks.push(chunk));
  response.on('end', () => callback(null, Buffer.concat(chunks)));
}

describe('Campaigns (e2e)', () => {
  let app: INestApplication<App>;
  let prisma: PrismaService;
  let dataDir: string;
  const createdCampaignIds: string[] = [];

  const apiUrl = (path: string) => `/${env.apiPrefix}${path}`;

  beforeAll(async () => {
    dataDir = await mkdtemp(join(tmpdir(), 'clipze-campaigns-e2e-'));
    process.env.DATA_DIR = dataDir;
    delete process.env.WORKER_URL;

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
      await prisma.campaign.deleteMany({
        where: { id: { in: createdCampaignIds } },
      });
    }

    await app?.close();
    await rm(dataDir, { recursive: true, force: true });
  });

  function trackCampaign(campaign: CampaignBody): CampaignBody {
    createdCampaignIds.push(campaign.id);
    return campaign;
  }

  async function createJsonCampaign(
    overrides: Record<string, unknown> = {},
  ): Promise<CampaignBody> {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/campaigns'))
      .send({
        name: 'Campaign JSON',
        brief: 'Fokus: podcast.',
        minDurationSeconds: 30,
        maxDurationSeconds: 90,
        ...overrides,
      })
      .expect(201);

    return trackCampaign((response.body as { data: CampaignBody }).data);
  }

  async function listTempFiles(): Promise<string[]> {
    try {
      return await readdir(join(dataDir, 'tmp'));
    } catch {
      return [];
    }
  }

  async function listCampaignDirs(): Promise<string[]> {
    try {
      return await readdir(join(dataDir, 'campaigns'));
    } catch {
      return [];
    }
  }

  it('creates a campaign from multipart with logo and poster and serves its assets', async () => {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/campaigns'))
      .field('name', '  David Noah - TikTok only  ')
      .field('brief', 'Fokus: podcast.\nWajib: sebut nama tamu.')
      .field('minDurationSeconds', '30')
      .field('maxDurationSeconds', '90')
      .field(
        'requiredHashtags',
        JSON.stringify(['#DavidNoah', 'fortiscircle', '#davidnoah']),
      )
      .field('captionMode', 'template')
      .field('captionTemplate', '{hook}\n\nSimak lengkapnya 🚀')
      .field('ctaText', 'Cek Fortis Circle di bio')
      .field('ctaTiming', 'end')
      .field('hookMaxPercent', '20')
      .field('postingChecklist', JSON.stringify([' Tag akun @davidnoah ', '']))
      .attach('logo', PNG_BUFFER, {
        filename: 'brand-logo.PNG',
        contentType: 'image/png',
      })
      .attach('poster', JPEG_BUFFER, {
        filename: 'poster.jpg',
        contentType: 'image/jpeg',
      })
      .expect(201);

    const body = response.body as {
      success: true;
      data: CampaignBody;
      meta: null;
    };
    const campaign = trackCampaign(body.data);

    expect(body).toMatchObject({
      success: true,
      meta: null,
      data: {
        name: 'David Noah - TikTok only',
        brief: 'Fokus: podcast.\nWajib: sebut nama tamu.',
        minDurationSeconds: 30,
        maxDurationSeconds: 90,
        requiredHashtags: ['#davidnoah', '#fortiscircle'],
        captionMode: 'template',
        captionTemplate: '{hook}\n\nSimak lengkapnya 🚀',
        ctaText: 'Cek Fortis Circle di bio',
        ctaTiming: 'end',
        hookMaxPercent: 20,
        postingChecklist: ['Tag akun @davidnoah'],
      },
    });
    expect(campaign.id).toMatch(CAMPAIGN_ID_PATTERN);
    expect(campaign.logoUrl).toBe(`/api/campaigns/${campaign.id}/logo`);
    expect(campaign.posterUrl).toBe(`/api/campaigns/${campaign.id}/poster`);
    expect(typeof campaign.createdAt).toBe('string');
    expect(typeof campaign.updatedAt).toBe('string');
    expect(JSON.stringify(body)).not.toContain(dataDir);

    const logoStat = await stat(
      join(dataDir, 'campaigns', campaign.id, 'logo.png'),
    );
    expect(logoStat.size).toBe(PNG_BUFFER.length);
    const posterStat = await stat(
      join(dataDir, 'campaigns', campaign.id, 'poster.jpg'),
    );
    expect(posterStat.size).toBe(JPEG_BUFFER.length);
    await expect(listTempFiles()).resolves.toEqual([]);

    const logoResponse = await request(app.getHttpServer())
      .get(apiUrl(`/campaigns/${campaign.id}/logo`))
      .buffer(true)
      .parse(binaryParser)
      .expect(200);
    expect(logoResponse.headers['content-type']).toMatch(/^image\/png/);
    expect(logoResponse.headers['cache-control']).toBe('no-store');
    expect(logoResponse.headers['content-length']).toBe(
      String(PNG_BUFFER.length),
    );
    expect(logoResponse.body as Buffer).toEqual(PNG_BUFFER);

    const posterResponse = await request(app.getHttpServer())
      .get(apiUrl(`/campaigns/${campaign.id}/poster`))
      .buffer(true)
      .parse(binaryParser)
      .expect(200);
    expect(posterResponse.headers['content-type']).toMatch(/^image\/jpeg/);
    expect(posterResponse.headers['cache-control']).toBe('no-store');
    expect(posterResponse.body as Buffer).toEqual(JPEG_BUFFER);

    const detail = await request(app.getHttpServer())
      .get(apiUrl(`/campaigns/${campaign.id}`))
      .expect(200);
    expect((detail.body as { data: CampaignBody }).data).toEqual(campaign);

    const list = await request(app.getHttpServer())
      .get(apiUrl('/campaigns'))
      .expect(200);
    expect(
      (list.body as { data: CampaignBody[] }).data.find(
        (entry) => entry.id === campaign.id,
      ),
    ).toEqual(campaign);
  });

  it('creates a campaign from JSON without files', async () => {
    const campaign = await createJsonCampaign();

    expect(campaign.logoUrl).toBeNull();
    expect(campaign.posterUrl).toBeNull();
    expect(campaign).toMatchObject({
      name: 'Campaign JSON',
      brief: 'Fokus: podcast.',
      requiredHashtags: [],
      captionMode: 'ai',
      captionTemplate: null,
      ctaText: null,
      ctaTiming: 'end',
      hookMaxPercent: null,
      postingChecklist: [],
    });

    const logoResponse = await request(app.getHttpServer())
      .get(apiUrl(`/campaigns/${campaign.id}/logo`))
      .expect(404);
    expect(logoResponse.body as ErrorBody).toEqual({
      success: false,
      error: {
        code: 'FILE_NOT_FOUND',
        message: 'Logo campaign tidak ditemukan.',
      },
    });

    const posterResponse = await request(app.getHttpServer())
      .get(apiUrl(`/campaigns/${campaign.id}/poster`))
      .expect(404);
    expect(posterResponse.body as ErrorBody).toEqual({
      success: false,
      error: {
        code: 'FILE_NOT_FOUND',
        message: 'Poster campaign tidak ditemukan.',
      },
    });
  });

  it('returns 404 CAMPAIGN_NOT_FOUND for unknown or invalid campaign ids', async () => {
    for (const id of [MISSING_CAMPAIGN_ID, 'not-a-valid-id']) {
      const response = await request(app.getHttpServer())
        .get(apiUrl(`/campaigns/${id}`))
        .expect(404);
      expect(response.body as ErrorBody).toEqual({
        success: false,
        error: {
          code: 'CAMPAIGN_NOT_FOUND',
          message: 'Campaign tidak ditemukan.',
        },
      });
    }
  });

  it('rejects invalid campaign fields with Indonesian messages', async () => {
    const base = {
      name: 'Valid',
      brief: 'Valid brief',
      minDurationSeconds: 30,
      maxDurationSeconds: 90,
    };
    const cases: Array<{ body: Record<string, unknown>; message: string }> = [
      { body: { ...base, name: '   ' }, message: 'Nama campaign wajib diisi.' },
      {
        body: { ...base, name: 'a'.repeat(81) },
        message: 'Nama campaign maksimal 80 karakter.',
      },
      {
        body: { ...base, brief: '  ' },
        message: 'Brief campaign wajib diisi.',
      },
      {
        body: { ...base, brief: 'a'.repeat(4001) },
        message: 'Brief campaign maksimal 4000 karakter.',
      },
      {
        body: { ...base, minDurationSeconds: 90, maxDurationSeconds: 90 },
        message: 'Durasi minimum harus lebih kecil dari durasi maksimum.',
      },
      {
        body: { ...base, minDurationSeconds: 4 },
        message: 'Durasi campaign harus antara 5 dan 180 detik.',
      },
      {
        body: { ...base, maxDurationSeconds: 181 },
        message: 'Durasi campaign harus antara 5 dan 180 detik.',
      },
      {
        body: { ...base, requiredHashtags: ['#bad tag'] },
        message:
          'Hashtag tidak valid: #bad tag. Gunakan huruf, angka, atau underscore maksimal 30 karakter setelah #.',
      },
      {
        body: {
          ...base,
          requiredHashtags: Array.from({ length: 11 }, (_, i) => `#tag${i}`),
        },
        message:
          'Hashtag wajib maksimal 10 dan hanya boleh berisi huruf, angka, atau underscore (maks 30 karakter).',
      },
      {
        body: { ...base, captionMode: 'template', captionTemplate: '  ' },
        message: 'Template caption wajib diisi saat mode template dipilih.',
      },
      {
        body: {
          ...base,
          captionMode: 'template',
          captionTemplate: 'a'.repeat(1001),
        },
        message: 'Template caption maksimal 1000 karakter.',
      },
      {
        body: { ...base, ctaText: 'a'.repeat(161) },
        message: 'Teks CTA maksimal 160 karakter.',
      },
      {
        body: { ...base, ctaTiming: 'middle' },
        message: 'Waktu tampil CTA harus end atau full.',
      },
      {
        body: { ...base, hookMaxPercent: 5 },
        message: 'Batas hook harus antara 10 dan 100 persen.',
      },
      {
        body: { ...base, hookMaxPercent: 101 },
        message: 'Batas hook harus antara 10 dan 100 persen.',
      },
      {
        body: {
          ...base,
          postingChecklist: Array.from({ length: 11 }, (_, i) => `Item ${i}`),
        },
        message:
          'Checklist posting maksimal 10 item, masing-masing maksimal 200 karakter.',
      },
      {
        body: { ...base, postingChecklist: ['a'.repeat(201)] },
        message:
          'Checklist posting maksimal 10 item, masing-masing maksimal 200 karakter.',
      },
    ];

    const campaignsBefore = await prisma.campaign.count();

    for (const testCase of cases) {
      const response = await request(app.getHttpServer())
        .post(apiUrl('/campaigns'))
        .send(testCase.body)
        .expect(400);

      expect(response.body as ErrorBody).toMatchObject({
        success: false,
        error: { code: 'VALIDATION_ERROR', message: testCase.message },
      });
    }

    await expect(prisma.campaign.count()).resolves.toBe(campaignsBefore);
  });

  it('rejects unsupported or fake images and cleans up temporary uploads', async () => {
    const dirsBefore = await listCampaignDirs();
    const campaignsBefore = await prisma.campaign.count();

    const fakeLogo = await request(app.getHttpServer())
      .post(apiUrl('/campaigns'))
      .field('name', 'Fake logo')
      .field('brief', 'Brief')
      .field('minDurationSeconds', '30')
      .field('maxDurationSeconds', '90')
      .attach('logo', Buffer.from('not really a png'), {
        filename: 'logo.png',
        contentType: 'image/png',
      })
      .expect(415);

    expect(fakeLogo.body as ErrorBody).toEqual({
      success: false,
      error: {
        code: 'UNSUPPORTED_MEDIA_TYPE',
        message: 'Format logo tidak didukung. Gunakan PNG, JPG, atau WebP.',
      },
    });

    const gifLogo = await request(app.getHttpServer())
      .post(apiUrl('/campaigns'))
      .field('name', 'GIF logo')
      .field('brief', 'Brief')
      .field('minDurationSeconds', '30')
      .field('maxDurationSeconds', '90')
      .attach('logo', PNG_BUFFER, {
        filename: 'logo.gif',
        contentType: 'image/gif',
      })
      .expect(415);

    expect(gifLogo.body as ErrorBody).toMatchObject({
      success: false,
      error: {
        code: 'UNSUPPORTED_MEDIA_TYPE',
        message: 'Format logo tidak didukung. Gunakan PNG, JPG, atau WebP.',
      },
    });

    // Valid file but invalid DTO: the cleanup interceptor must remove the
    // temporary upload when ValidationPipe rejects the request.
    const invalidDto = await request(app.getHttpServer())
      .post(apiUrl('/campaigns'))
      .field('name', '   ')
      .field('brief', 'Brief')
      .field('minDurationSeconds', '30')
      .field('maxDurationSeconds', '90')
      .attach('logo', PNG_BUFFER, {
        filename: 'logo.png',
        contentType: 'image/png',
      })
      .expect(400);

    expect(invalidDto.body as ErrorBody).toMatchObject({
      success: false,
      error: {
        code: 'VALIDATION_ERROR',
        message: 'Nama campaign wajib diisi.',
      },
    });

    await expect(listTempFiles()).resolves.toEqual([]);
    await expect(listCampaignDirs()).resolves.toEqual(dirsBefore);
    await expect(prisma.campaign.count()).resolves.toBe(campaignsBefore);
  });

  it('updates campaign fields partially and manages assets', async () => {
    const created = await createJsonCampaign({ name: 'Campaign update' });

    // Partial JSON update keeps all untouched fields.
    const partial = await request(app.getHttpServer())
      .patch(apiUrl(`/campaigns/${created.id}`))
      .send({ ctaText: 'CTA baru' })
      .expect(200);
    const updated = (partial.body as { data: CampaignBody }).data;

    expect(updated).toMatchObject({
      id: created.id,
      name: 'Campaign update',
      brief: 'Fokus: podcast.',
      minDurationSeconds: 30,
      maxDurationSeconds: 90,
      requiredHashtags: [],
      captionMode: 'ai',
      ctaText: 'CTA baru',
      ctaTiming: 'end',
    });

    // Upload a logo and poster via multipart.
    const withAssets = await request(app.getHttpServer())
      .patch(apiUrl(`/campaigns/${created.id}`))
      .field('hookMaxPercent', '25')
      .attach('logo', PNG_BUFFER, {
        filename: 'logo.png',
        contentType: 'image/png',
      })
      .attach('poster', JPEG_BUFFER, {
        filename: 'poster.jpg',
        contentType: 'image/jpeg',
      })
      .expect(200);
    const withAssetsBody = (withAssets.body as { data: CampaignBody }).data;

    expect(withAssetsBody).toMatchObject({
      name: 'Campaign update',
      ctaText: 'CTA baru',
      hookMaxPercent: 25,
      logoUrl: `/api/campaigns/${created.id}/logo`,
      posterUrl: `/api/campaigns/${created.id}/poster`,
    });
    await stat(join(dataDir, 'campaigns', created.id, 'logo.png'));
    await stat(join(dataDir, 'campaigns', created.id, 'poster.jpg'));

    // Replace the logo: old PNG is deleted when the extension changes.
    const replaced = await request(app.getHttpServer())
      .patch(apiUrl(`/campaigns/${created.id}`))
      .attach('logo', JPEG_BUFFER, {
        filename: 'logo-new.jpg',
        contentType: 'image/jpeg',
      })
      .expect(200);
    expect((replaced.body as { data: CampaignBody }).data.logoUrl).toBe(
      `/api/campaigns/${created.id}/logo`,
    );
    await expect(
      stat(join(dataDir, 'campaigns', created.id, 'logo.png')),
    ).rejects.toThrow();
    await stat(join(dataDir, 'campaigns', created.id, 'logo.jpg'));
    const logoResponse = await request(app.getHttpServer())
      .get(apiUrl(`/campaigns/${created.id}/logo`))
      .buffer(true)
      .parse(binaryParser)
      .expect(200);
    expect(logoResponse.headers['content-type']).toMatch(/^image\/jpeg/);

    // Remove only the logo; the poster stays.
    const removedLogo = await request(app.getHttpServer())
      .patch(apiUrl(`/campaigns/${created.id}`))
      .field('removeLogo', 'true')
      .expect(200);
    expect((removedLogo.body as { data: CampaignBody }).data).toMatchObject({
      logoUrl: null,
      posterUrl: `/api/campaigns/${created.id}/poster`,
      hookMaxPercent: 25,
    });
    await expect(
      stat(join(dataDir, 'campaigns', created.id, 'logo.jpg')),
    ).rejects.toThrow();
    await stat(join(dataDir, 'campaigns', created.id, 'poster.jpg'));

    // Empty strings clear nullable fields; ctaTiming is forced back to end.
    const cleared = await request(app.getHttpServer())
      .patch(apiUrl(`/campaigns/${created.id}`))
      .send({ ctaText: '', hookMaxPercent: '' })
      .expect(200);
    expect((cleared.body as { data: CampaignBody }).data).toMatchObject({
      ctaText: null,
      ctaTiming: 'end',
      hookMaxPercent: null,
    });

    // Switching to template then back to ai clears the template.
    const templated = await request(app.getHttpServer())
      .patch(apiUrl(`/campaigns/${created.id}`))
      .send({ captionMode: 'template', captionTemplate: '{hook}\n\nHalo' })
      .expect(200);
    expect((templated.body as { data: CampaignBody }).data).toMatchObject({
      captionMode: 'template',
      captionTemplate: '{hook}\n\nHalo',
    });
    const backToAi = await request(app.getHttpServer())
      .patch(apiUrl(`/campaigns/${created.id}`))
      .send({ captionMode: 'ai' })
      .expect(200);
    expect((backToAi.body as { data: CampaignBody }).data).toMatchObject({
      captionMode: 'ai',
      captionTemplate: null,
    });

    // Remove the poster too.
    const removedPoster = await request(app.getHttpServer())
      .patch(apiUrl(`/campaigns/${created.id}`))
      .send({ removePoster: true })
      .expect(200);
    expect(
      (removedPoster.body as { data: CampaignBody }).data.posterUrl,
    ).toBeNull();
    await expect(
      stat(join(dataDir, 'campaigns', created.id, 'poster.jpg')),
    ).rejects.toThrow();
    await expect(listTempFiles()).resolves.toEqual([]);

    // PATCH on a missing campaign returns 404.
    const missing = await request(app.getHttpServer())
      .patch(apiUrl(`/campaigns/${MISSING_CAMPAIGN_ID}`))
      .send({ name: 'Nope' })
      .expect(404);
    expect(missing.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'CAMPAIGN_NOT_FOUND' },
    });
  });

  it('deletes a campaign with its assets and returns 404 afterwards', async () => {
    const response = await request(app.getHttpServer())
      .post(apiUrl('/campaigns'))
      .field('name', 'Campaign hapus')
      .field('brief', 'Brief')
      .field('minDurationSeconds', '30')
      .field('maxDurationSeconds', '90')
      .attach('logo', PNG_BUFFER, {
        filename: 'logo.png',
        contentType: 'image/png',
      })
      .expect(201);
    const campaign = trackCampaign(
      (response.body as { data: CampaignBody }).data,
    );

    await stat(join(dataDir, 'campaigns', campaign.id, 'logo.png'));

    const deleted = await request(app.getHttpServer())
      .delete(apiUrl(`/campaigns/${campaign.id}`))
      .expect(200);

    expect(deleted.body as { data: { id: string } }).toMatchObject({
      data: { id: campaign.id },
    });
    await expect(
      stat(join(dataDir, 'campaigns', campaign.id)),
    ).rejects.toThrow();

    await request(app.getHttpServer())
      .get(apiUrl(`/campaigns/${campaign.id}`))
      .expect(404);
    const logo = await request(app.getHttpServer())
      .get(apiUrl(`/campaigns/${campaign.id}/logo`))
      .expect(404);
    expect(logo.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'FILE_NOT_FOUND' },
    });

    const deletedAgain = await request(app.getHttpServer())
      .delete(apiUrl(`/campaigns/${campaign.id}`))
      .expect(404);
    expect(deletedAgain.body as ErrorBody).toMatchObject({
      success: false,
      error: { code: 'CAMPAIGN_NOT_FOUND' },
    });

    await expect(listTempFiles()).resolves.toEqual([]);
  });

  it('lists campaigns ordered by updatedAt descending', async () => {
    const first = await createJsonCampaign({ name: 'Campaign urut A' });
    await new Promise((resolve) => setTimeout(resolve, 10));
    const second = await createJsonCampaign({ name: 'Campaign urut B' });
    await new Promise((resolve) => setTimeout(resolve, 10));

    await request(app.getHttpServer())
      .patch(apiUrl(`/campaigns/${first.id}`))
      .send({ ctaText: 'Diperbarui' })
      .expect(200);

    const response = await request(app.getHttpServer())
      .get(apiUrl('/campaigns'))
      .expect(200);
    const ids = (response.body as { data: CampaignBody[] }).data.map(
      (entry) => entry.id,
    );

    expect(ids.indexOf(first.id)).toBeGreaterThanOrEqual(0);
    expect(ids.indexOf(second.id)).toBeGreaterThanOrEqual(0);
    expect(ids.indexOf(first.id)).toBeLessThan(ids.indexOf(second.id));
  });
});
