import {
  BadRequestException,
  InternalServerErrorException,
  Logger,
  NotFoundException,
} from '@nestjs/common';
import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { Campaign } from '../generated/prisma/client.js';
import type { PrismaService } from '../prisma/prisma.service.js';
import type { CampaignFilesService } from './campaign-files.service.js';
import { CampaignsService } from './campaigns.service.js';

const CAMPAIGN_ID = 'b1c2d3e4f5a6';

function createCampaign(overrides: Partial<Campaign> = {}): Campaign {
  return {
    id: CAMPAIGN_ID,
    name: 'David Noah - TikTok only',
    brief: 'Fokus: podcast.',
    minDurationSeconds: 30,
    maxDurationSeconds: 90,
    requiredHashtags: ['#davidnoah', '#fortiscircle'],
    captionMode: 'ai',
    captionTemplate: null,
    ctaText: 'Cek Fortis Circle di bio',
    ctaTiming: 'end',
    logoFile: 'logo.png',
    posterFile: 'poster.jpg',
    hookMaxPercent: 20,
    postingChecklist: ['Tag akun @davidnoah'],
    createdAt: new Date('2026-01-01T00:00:00.000Z'),
    updatedAt: new Date('2026-01-02T00:00:00.000Z'),
    ...overrides,
  };
}

function uploadFile(path: string): Express.Multer.File {
  return {
    path,
    originalname: 'upload.png',
    mimetype: 'image/png',
  } as Express.Multer.File;
}

interface PrismaMock {
  campaign: {
    findMany: ReturnType<typeof vi.fn>;
    findUnique: ReturnType<typeof vi.fn>;
    create: ReturnType<typeof vi.fn>;
    update: ReturnType<typeof vi.fn>;
    deleteMany: ReturnType<typeof vi.fn>;
  };
}

describe('CampaignsService', () => {
  let prisma: PrismaMock;
  let files: {
    assertImageFile: ReturnType<typeof vi.fn>;
    createCampaignDir: ReturnType<typeof vi.fn>;
    moveUploadedAsset: ReturnType<typeof vi.fn>;
    removeCampaignDir: ReturnType<typeof vi.fn>;
    removeTempFile: ReturnType<typeof vi.fn>;
    deleteCampaignAsset: ReturnType<typeof vi.fn>;
    resolveCampaignAsset: ReturnType<typeof vi.fn>;
  };
  let service: CampaignsService;

  beforeEach(() => {
    prisma = {
      campaign: {
        findMany: vi.fn(),
        findUnique: vi.fn(),
        create: vi.fn(),
        update: vi.fn(),
        deleteMany: vi.fn(),
      },
    };
    files = {
      assertImageFile: vi.fn().mockResolvedValue('.png'),
      createCampaignDir: vi.fn().mockResolvedValue('campaign-dir'),
      moveUploadedAsset: vi.fn(
        async (_temp: string, _id: string, kind: string, extension: string) =>
          `${kind}${extension}`,
      ),
      removeCampaignDir: vi.fn().mockResolvedValue(undefined),
      removeTempFile: vi.fn().mockResolvedValue(undefined),
      deleteCampaignAsset: vi.fn().mockResolvedValue(undefined),
      resolveCampaignAsset: vi.fn((id: string, fileName: string) =>
        join('data', 'campaigns', id, fileName),
      ),
    };
    service = new CampaignsService(
      prisma as unknown as PrismaService,
      files as unknown as CampaignFilesService,
    );
  });

  describe('list', () => {
    it('returns campaigns ordered by updatedAt descending', async () => {
      prisma.campaign.findMany.mockResolvedValue([createCampaign()]);

      const result = await service.list();

      expect(prisma.campaign.findMany).toHaveBeenCalledWith({
        orderBy: { updatedAt: 'desc' },
      });
      expect(result.data).toEqual([
        expect.objectContaining({
          id: CAMPAIGN_ID,
          name: 'David Noah - TikTok only',
          logoUrl: `/api/campaigns/${CAMPAIGN_ID}/logo`,
          posterUrl: `/api/campaigns/${CAMPAIGN_ID}/poster`,
        }),
      ]);
    });
  });

  describe('findOne', () => {
    it('returns the mapped campaign', async () => {
      prisma.campaign.findUnique.mockResolvedValue(createCampaign());

      const result = await service.findOne(CAMPAIGN_ID);

      expect(prisma.campaign.findUnique).toHaveBeenCalledWith({
        where: { id: CAMPAIGN_ID },
      });
      expect(result.data.id).toBe(CAMPAIGN_ID);
      expect(result.data).not.toHaveProperty('logoFile');
      expect(result.data).not.toHaveProperty('posterFile');
    });

    it('returns 404 for an invalid id without querying the database', async () => {
      const error = await service
        .findOne('NOT-VALID')
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(NotFoundException);
      expect((error as NotFoundException).getResponse()).toMatchObject({
        code: 'CAMPAIGN_NOT_FOUND',
        message: 'Campaign tidak ditemukan.',
      });
      expect(prisma.campaign.findUnique).not.toHaveBeenCalled();
    });

    it('returns 404 when the campaign does not exist', async () => {
      prisma.campaign.findUnique.mockResolvedValue(null);

      const error = await service
        .findOne(CAMPAIGN_ID)
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(NotFoundException);
      expect((error as NotFoundException).getResponse()).toMatchObject({
        code: 'CAMPAIGN_NOT_FOUND',
      });
    });
  });

  describe('create', () => {
    it('creates a JSON campaign without files', async () => {
      prisma.campaign.findUnique.mockResolvedValue(null);
      prisma.campaign.create.mockResolvedValue(
        createCampaign({ logoFile: null, posterFile: null }),
      );

      const result = await service.create({
        name: '  David Noah - TikTok only  ',
        brief: '  Fokus: podcast.  ',
        minDurationSeconds: 30,
        maxDurationSeconds: 90,
        requiredHashtags: ['#DavidNoah', 'fortiscircle', '#davidnoah'],
        captionMode: 'ai',
        ctaText: 'Cek Fortis Circle di bio',
        hookMaxPercent: 20,
        postingChecklist: [' Tag akun @davidnoah ', ''],
      });

      expect(files.assertImageFile).not.toHaveBeenCalled();
      expect(files.createCampaignDir).toHaveBeenCalledWith(
        expect.stringMatching(/^[a-f0-9]{12}$/),
      );
      expect(prisma.campaign.create).toHaveBeenCalledWith({
        data: expect.objectContaining({
          id: expect.stringMatching(/^[a-f0-9]{12}$/),
          name: 'David Noah - TikTok only',
          brief: 'Fokus: podcast.',
          minDurationSeconds: 30,
          maxDurationSeconds: 90,
          requiredHashtags: ['#davidnoah', '#fortiscircle'],
          captionMode: 'ai',
          captionTemplate: null,
          ctaText: 'Cek Fortis Circle di bio',
          ctaTiming: 'end',
          hookMaxPercent: 20,
          postingChecklist: ['Tag akun @davidnoah'],
          logoFile: null,
          posterFile: null,
        }),
      });
      expect(result.data).toMatchObject({
        id: CAMPAIGN_ID,
        logoUrl: null,
        posterUrl: null,
      });
    });

    it('validates and moves uploaded logo and poster files', async () => {
      prisma.campaign.findUnique.mockResolvedValue(null);
      prisma.campaign.create.mockResolvedValue(createCampaign());
      files.assertImageFile
        .mockResolvedValueOnce('.png')
        .mockResolvedValueOnce('.jpg');
      files.moveUploadedAsset
        .mockResolvedValueOnce('logo.png')
        .mockResolvedValueOnce('poster.jpg');

      const result = await service.create(
        {
          name: 'David Noah - TikTok only',
          brief: 'Fokus: podcast.',
          minDurationSeconds: 30,
          maxDurationSeconds: 90,
        },
        {
          logo: [uploadFile('/tmp/logo-upload.png')],
          poster: [uploadFile('/tmp/poster-upload.jpg')],
        },
      );

      expect(files.assertImageFile).toHaveBeenCalledWith(
        '/tmp/logo-upload.png',
        'logo',
      );
      expect(files.assertImageFile).toHaveBeenCalledWith(
        '/tmp/poster-upload.jpg',
        'poster',
      );
      const campaignId = files.createCampaignDir.mock.calls[0]?.[0] as string;
      expect(files.moveUploadedAsset).toHaveBeenCalledWith(
        '/tmp/logo-upload.png',
        campaignId,
        'logo',
        '.png',
      );
      expect(files.moveUploadedAsset).toHaveBeenCalledWith(
        '/tmp/poster-upload.jpg',
        campaignId,
        'poster',
        '.jpg',
      );
      expect(prisma.campaign.create).toHaveBeenCalledWith({
        data: expect.objectContaining({
          id: campaignId,
          logoFile: 'logo.png',
          posterFile: 'poster.jpg',
        }),
      });
      expect(files.removeTempFile).toHaveBeenCalledWith('/tmp/logo-upload.png');
      expect(files.removeTempFile).toHaveBeenCalledWith(
        '/tmp/poster-upload.jpg',
      );
      expect(result.data.logoUrl).toBe(`/api/campaigns/${CAMPAIGN_ID}/logo`);
    });

    it('validates before creating the campaign directory', async () => {
      files.assertImageFile.mockRejectedValue(new Error('bad image'));

      await expect(
        service.create(
          {
            name: 'Campaign',
            brief: 'Brief',
            minDurationSeconds: 30,
            maxDurationSeconds: 90,
          },
          { logo: [uploadFile('/tmp/logo-upload.png')] },
        ),
      ).rejects.toThrow('bad image');

      expect(files.createCampaignDir).not.toHaveBeenCalled();
      expect(prisma.campaign.create).not.toHaveBeenCalled();
      expect(files.removeTempFile).toHaveBeenCalledWith('/tmp/logo-upload.png');
    });

    it('rejects invalid fields before touching storage', async () => {
      const error = await service
        .create({
          name: 'Campaign',
          brief: 'Brief',
          minDurationSeconds: 90,
          maxDurationSeconds: 30,
        })
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(BadRequestException);
      expect(files.createCampaignDir).not.toHaveBeenCalled();
      expect(prisma.campaign.create).not.toHaveBeenCalled();
    });

    it('removes the campaign directory when the database insert fails', async () => {
      prisma.campaign.findUnique.mockResolvedValue(null);
      prisma.campaign.create.mockRejectedValue(new Error('database down'));

      await expect(
        service.create(
          {
            name: 'Campaign',
            brief: 'Brief',
            minDurationSeconds: 30,
            maxDurationSeconds: 90,
          },
          { logo: [uploadFile('/tmp/logo-upload.png')] },
        ),
      ).rejects.toThrow('database down');

      const campaignId = files.createCampaignDir.mock.calls[0]?.[0] as string;
      expect(files.removeCampaignDir).toHaveBeenCalledWith(campaignId);
      expect(files.removeTempFile).toHaveBeenCalledWith('/tmp/logo-upload.png');
    });

    it('retries ID generation when an ID already exists', async () => {
      prisma.campaign.findUnique
        .mockResolvedValueOnce({ id: 'existing1234' })
        .mockResolvedValueOnce(null);
      prisma.campaign.create.mockResolvedValue(createCampaign());

      await service.create({
        name: 'Campaign',
        brief: 'Brief',
        minDurationSeconds: 30,
        maxDurationSeconds: 90,
      });

      expect(prisma.campaign.findUnique).toHaveBeenCalledTimes(2);
    });
  });

  describe('update', () => {
    it('applies a partial update and keeps untouched fields', async () => {
      const existing = createCampaign();
      prisma.campaign.findUnique.mockResolvedValue(existing);
      prisma.campaign.update.mockResolvedValue(
        createCampaign({ ctaText: 'CTA baru' }),
      );

      await service.update(CAMPAIGN_ID, { ctaText: '  CTA baru  ' });

      expect(files.createCampaignDir).not.toHaveBeenCalled();
      expect(files.moveUploadedAsset).not.toHaveBeenCalled();
      expect(files.deleteCampaignAsset).not.toHaveBeenCalled();
      expect(prisma.campaign.update).toHaveBeenCalledWith({
        where: { id: CAMPAIGN_ID },
        data: {
          name: existing.name,
          brief: existing.brief,
          minDurationSeconds: existing.minDurationSeconds,
          maxDurationSeconds: existing.maxDurationSeconds,
          requiredHashtags: existing.requiredHashtags,
          captionMode: existing.captionMode,
          captionTemplate: existing.captionTemplate,
          ctaText: 'CTA baru',
          ctaTiming: existing.ctaTiming,
          hookMaxPercent: existing.hookMaxPercent,
          postingChecklist: existing.postingChecklist,
          logoFile: existing.logoFile,
          posterFile: existing.posterFile,
        },
      });
    });

    it('returns 404 when the campaign does not exist', async () => {
      prisma.campaign.findUnique.mockResolvedValue(null);

      await expect(
        service.update(CAMPAIGN_ID, { ctaText: 'CTA' }),
      ).rejects.toBeInstanceOf(NotFoundException);
      expect(prisma.campaign.update).not.toHaveBeenCalled();
    });

    it('removes the logo file after a successful database update', async () => {
      prisma.campaign.findUnique.mockResolvedValue(createCampaign());
      prisma.campaign.update.mockResolvedValue(
        createCampaign({ logoFile: null }),
      );

      const result = await service.update(CAMPAIGN_ID, { removeLogo: true });

      expect(prisma.campaign.update).toHaveBeenCalledWith({
        where: { id: CAMPAIGN_ID },
        data: expect.objectContaining({
          logoFile: null,
          posterFile: 'poster.jpg',
        }),
      });
      expect(files.deleteCampaignAsset).toHaveBeenCalledWith(
        CAMPAIGN_ID,
        'logo.png',
      );
      expect(result.data.logoUrl).toBeNull();
    });

    it('removes the poster file when removePoster is true', async () => {
      prisma.campaign.findUnique.mockResolvedValue(createCampaign());
      prisma.campaign.update.mockResolvedValue(
        createCampaign({ posterFile: null }),
      );

      await service.update(CAMPAIGN_ID, { removePoster: true });

      expect(files.deleteCampaignAsset).toHaveBeenCalledWith(
        CAMPAIGN_ID,
        'poster.jpg',
      );
      expect(prisma.campaign.update).toHaveBeenCalledWith({
        where: { id: CAMPAIGN_ID },
        data: expect.objectContaining({ posterFile: null }),
      });
    });

    it('replaces the logo with a different extension and deletes the old file', async () => {
      prisma.campaign.findUnique.mockResolvedValue(createCampaign());
      prisma.campaign.update.mockResolvedValue(
        createCampaign({ logoFile: 'logo.webp' }),
      );
      files.assertImageFile.mockResolvedValue('.webp');
      files.moveUploadedAsset.mockResolvedValue('logo.webp');

      await service.update(
        CAMPAIGN_ID,
        {},
        { logo: [uploadFile('/tmp/new-logo.webp')] },
      );

      expect(files.assertImageFile).toHaveBeenCalledWith(
        '/tmp/new-logo.webp',
        'logo',
      );
      expect(files.moveUploadedAsset).toHaveBeenCalledWith(
        '/tmp/new-logo.webp',
        CAMPAIGN_ID,
        'logo',
        '.webp',
      );
      expect(prisma.campaign.update).toHaveBeenCalledWith({
        where: { id: CAMPAIGN_ID },
        data: expect.objectContaining({ logoFile: 'logo.webp' }),
      });
      expect(files.deleteCampaignAsset).toHaveBeenCalledWith(
        CAMPAIGN_ID,
        'logo.png',
      );
      expect(files.removeTempFile).toHaveBeenCalledWith('/tmp/new-logo.webp');
      const deletedAt =
        files.deleteCampaignAsset.mock.invocationCallOrder[0] ?? 0;
      const updatedAt = prisma.campaign.update.mock.invocationCallOrder[0] ?? 0;
      expect(updatedAt).toBeLessThan(deletedAt);
    });

    it('does not delete the asset when the replacement has the same file name', async () => {
      prisma.campaign.findUnique.mockResolvedValue(createCampaign());
      prisma.campaign.update.mockResolvedValue(createCampaign());
      files.moveUploadedAsset.mockResolvedValue('logo.png');

      await service.update(
        CAMPAIGN_ID,
        {},
        { logo: [uploadFile('/tmp/new-logo.png')] },
      );

      expect(files.deleteCampaignAsset).not.toHaveBeenCalled();
    });

    it('prefers a new upload over removeLogo', async () => {
      prisma.campaign.findUnique.mockResolvedValue(createCampaign());
      prisma.campaign.update.mockResolvedValue(createCampaign());
      files.moveUploadedAsset.mockResolvedValue('logo.png');

      await service.update(
        CAMPAIGN_ID,
        { removeLogo: true },
        { logo: [uploadFile('/tmp/new-logo.png')] },
      );

      expect(prisma.campaign.update).toHaveBeenCalledWith({
        where: { id: CAMPAIGN_ID },
        data: expect.objectContaining({ logoFile: 'logo.png' }),
      });
      expect(files.deleteCampaignAsset).not.toHaveBeenCalled();
    });

    it('deletes the newly moved file when the database update fails', async () => {
      prisma.campaign.findUnique.mockResolvedValue(createCampaign());
      prisma.campaign.update.mockRejectedValue(new Error('database down'));
      files.assertImageFile.mockResolvedValue('.webp');
      files.moveUploadedAsset.mockResolvedValue('logo.webp');

      await expect(
        service.update(
          CAMPAIGN_ID,
          {},
          { logo: [uploadFile('/tmp/new-logo.webp')] },
        ),
      ).rejects.toThrow('database down');

      expect(files.deleteCampaignAsset).toHaveBeenCalledTimes(1);
      expect(files.deleteCampaignAsset).toHaveBeenCalledWith(
        CAMPAIGN_ID,
        'logo.webp',
      );
      expect(files.removeTempFile).toHaveBeenCalledWith('/tmp/new-logo.webp');
    });

    it('validates cross-field rules on the merged values', async () => {
      prisma.campaign.findUnique.mockResolvedValue(createCampaign());

      const error = await service
        .update(CAMPAIGN_ID, { minDurationSeconds: 120 })
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(BadRequestException);
      expect((error as BadRequestException).getResponse()).toMatchObject({
        message: 'Durasi minimum harus lebih kecil dari durasi maksimum.',
      });
      expect(prisma.campaign.update).not.toHaveBeenCalled();
    });

    it('clears nullable fields and forces ctaTiming to end', async () => {
      prisma.campaign.findUnique.mockResolvedValue(
        createCampaign({ ctaTiming: 'full' }),
      );
      prisma.campaign.update.mockResolvedValue(
        createCampaign({
          ctaText: null,
          ctaTiming: 'end',
          hookMaxPercent: null,
        }),
      );

      await service.update(CAMPAIGN_ID, {
        ctaText: null,
        hookMaxPercent: null,
      });

      expect(prisma.campaign.update).toHaveBeenCalledWith({
        where: { id: CAMPAIGN_ID },
        data: expect.objectContaining({
          ctaText: null,
          ctaTiming: 'end',
          hookMaxPercent: null,
        }),
      });
    });
  });

  describe('remove', () => {
    it('removes the asset directory before deleting the database row', async () => {
      prisma.campaign.findUnique.mockResolvedValue(createCampaign());
      prisma.campaign.deleteMany.mockResolvedValue({ count: 1 });

      const result = await service.remove(CAMPAIGN_ID);

      expect(files.removeCampaignDir).toHaveBeenCalledWith(CAMPAIGN_ID);
      expect(prisma.campaign.deleteMany).toHaveBeenCalledWith({
        where: { id: CAMPAIGN_ID },
      });
      expect(
        files.removeCampaignDir.mock.invocationCallOrder[0] ?? 0,
      ).toBeLessThan(
        prisma.campaign.deleteMany.mock.invocationCallOrder[0] ?? 0,
      );
      expect(result.data).toEqual({ id: CAMPAIGN_ID });
    });

    it('returns 404 when the campaign does not exist', async () => {
      prisma.campaign.findUnique.mockResolvedValue(null);

      await expect(service.remove(CAMPAIGN_ID)).rejects.toBeInstanceOf(
        NotFoundException,
      );
      expect(files.removeCampaignDir).not.toHaveBeenCalled();
      expect(prisma.campaign.deleteMany).not.toHaveBeenCalled();
    });

    it('returns 500 without deleting the row when directory removal fails', async () => {
      const logger = vi
        .spyOn(Logger.prototype, 'error')
        .mockImplementation(() => undefined);
      prisma.campaign.findUnique.mockResolvedValue(createCampaign());
      files.removeCampaignDir.mockRejectedValue(new Error('EBUSY'));

      const error = await service
        .remove(CAMPAIGN_ID)
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(InternalServerErrorException);
      expect(
        (error as InternalServerErrorException).getResponse(),
      ).toMatchObject({
        code: 'CAMPAIGN_DELETE_FAILED',
        message: 'Campaign gagal dihapus. Silakan coba lagi.',
      });
      expect(prisma.campaign.deleteMany).not.toHaveBeenCalled();
      logger.mockRestore();
    });
  });

  describe('findAsset', () => {
    let tempDir: string;

    beforeEach(async () => {
      tempDir = await mkdtemp(join(tmpdir(), 'clipze-campaign-asset-'));
    });

    afterEach(async () => {
      await rm(tempDir, { recursive: true, force: true });
    });

    it('returns the file path, size, and content type for an existing logo', async () => {
      const filePath = join(tempDir, 'logo.png');
      await writeFile(filePath, Buffer.from([1, 2, 3, 4, 5]));
      prisma.campaign.findUnique.mockResolvedValue({
        logoFile: 'logo.png',
        posterFile: null,
      });
      files.resolveCampaignAsset.mockReturnValue(filePath);

      const asset = await service.findAsset(CAMPAIGN_ID, 'logo');

      expect(asset).toEqual({
        filePath,
        fileName: 'logo.png',
        size: 5,
        contentType: 'image/png',
      });
    });

    it('returns 404 FILE_NOT_FOUND when the campaign or asset is missing', async () => {
      prisma.campaign.findUnique.mockResolvedValue(null);

      const error = await service
        .findAsset(CAMPAIGN_ID, 'poster')
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(NotFoundException);
      expect((error as NotFoundException).getResponse()).toEqual({
        code: 'FILE_NOT_FOUND',
        message: 'Poster campaign tidak ditemukan.',
      });
    });

    it('returns 404 FILE_NOT_FOUND when the stored file is gone', async () => {
      prisma.campaign.findUnique.mockResolvedValue({
        logoFile: 'logo.png',
        posterFile: null,
      });
      files.resolveCampaignAsset.mockReturnValue(join(tempDir, 'missing.png'));

      const error = await service
        .findAsset(CAMPAIGN_ID, 'logo')
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(NotFoundException);
      expect((error as NotFoundException).getResponse()).toEqual({
        code: 'FILE_NOT_FOUND',
        message: 'Logo campaign tidak ditemukan.',
      });
    });

    it('returns 404 for an invalid campaign id without querying the database', async () => {
      const error = await service
        .findAsset('bad-id', 'logo')
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(NotFoundException);
      expect(prisma.campaign.findUnique).not.toHaveBeenCalled();
    });
  });
});
