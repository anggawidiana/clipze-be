import {
  BadRequestException,
  ConflictException,
  InternalServerErrorException,
  Logger,
  NotFoundException,
} from '@nestjs/common';
import type { Campaign, Clip, Job } from '../generated/prisma/client.js';
import type { CampaignFilesService } from '../campaigns/campaign-files.service.js';
import { CampaignAssetMissingError } from '../campaigns/campaign-files.service.js';
import type { PrismaService } from '../prisma/prisma.service.js';
import type { JobListQueryDto } from './dto/job-list-query.dto.js';
import type { JobFilesService } from './job-files.service.js';
import type { JobQueueService } from './job-queue.service.js';
import { JobsService } from './jobs.service.js';

const JOB_ID = 'a1b2c3d4e5f6';

function createJob(overrides: Partial<Job> = {}): Job & { clips: Clip[] } {
  return {
    id: JOB_ID,
    inputType: 'url',
    sourceUrl: 'https://example.com/video.mp4',
    sourceFileName: null,
    title: null,
    thumbnailPath: null,
    status: 'queued',
    stage: null,
    progress: 0,
    engine: null,
    durationSeconds: null,
    language: null,
    aspectRatio: null,
    framingMode: 'pad',
    clipTemplate: 'none',
    subtitlePreset: 'none',
    campaignId: null,
    campaignSnapshot: null,
    errorMessage: null,
    createdAt: new Date('2026-01-01T00:00:00.000Z'),
    updatedAt: new Date('2026-01-01T00:00:00.000Z'),
    startedAt: null,
    finishedAt: null,
    ...overrides,
    clips: [],
  };
}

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
    updatedAt: new Date('2026-01-01T00:00:00.000Z'),
    ...overrides,
  };
}

interface PrismaMock {
  job: {
    findUnique: ReturnType<typeof vi.fn>;
    create: ReturnType<typeof vi.fn>;
    count: ReturnType<typeof vi.fn>;
    findMany: ReturnType<typeof vi.fn>;
    updateMany: ReturnType<typeof vi.fn>;
    deleteMany: ReturnType<typeof vi.fn>;
  };
  campaign: {
    findUnique: ReturnType<typeof vi.fn>;
  };
  clip: {
    upsert: ReturnType<typeof vi.fn>;
  };
  $transaction: ReturnType<typeof vi.fn>;
}

describe('JobsService', () => {
  let prisma: PrismaMock;
  let files: {
    createJobDir: ReturnType<typeof vi.fn>;
    removeJobDir: ReturnType<typeof vi.fn>;
    moveUploadedFile: ReturnType<typeof vi.fn>;
    removeTempFile: ReturnType<typeof vi.fn>;
    assertStoredFileName: ReturnType<typeof vi.fn>;
    jobDir: ReturnType<typeof vi.fn>;
  };
  let campaignFiles: {
    copyAssetToJob: ReturnType<typeof vi.fn>;
  };
  let queue: {
    enqueue: ReturnType<typeof vi.fn>;
    remove: ReturnType<typeof vi.fn>;
  };
  let service: JobsService;

  beforeEach(() => {
    prisma = {
      job: {
        findUnique: vi.fn(),
        create: vi.fn(),
        count: vi.fn(),
        findMany: vi.fn(),
        updateMany: vi.fn(),
        deleteMany: vi.fn(),
      },
      campaign: {
        findUnique: vi.fn(),
      },
      clip: {
        upsert: vi.fn(),
      },
      $transaction: vi.fn(async (operations: Promise<unknown>[]) =>
        Promise.all(operations),
      ),
    };
    files = {
      createJobDir: vi.fn().mockResolvedValue('job-dir'),
      removeJobDir: vi.fn().mockResolvedValue(undefined),
      moveUploadedFile: vi.fn().mockResolvedValue('source.mp4'),
      removeTempFile: vi.fn().mockResolvedValue(undefined),
      assertStoredFileName: vi.fn((fileName: string) => fileName),
      jobDir: vi.fn((jobId: string) => `C:\\data\\jobs\\${jobId}`),
    };
    campaignFiles = {
      copyAssetToJob: vi.fn().mockResolvedValue(undefined),
    };
    queue = { enqueue: vi.fn(), remove: vi.fn() };
    service = new JobsService(
      prisma as unknown as PrismaService,
      files as unknown as JobFilesService,
      queue as unknown as JobQueueService,
      campaignFiles as unknown as CampaignFilesService,
    );
  });

  describe('create', () => {
    it('rejects when no source is provided', async () => {
      const error = await service.create({}).catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(BadRequestException);
      expect((error as BadRequestException).getResponse()).toMatchObject({
        code: 'INVALID_SOURCE',
      });
      expect(prisma.job.create).not.toHaveBeenCalled();
    });

    it('rejects when both file and URL are provided', async () => {
      const file = {
        path: '/tmp/upload',
        originalname: 'video.mp4',
        mimetype: 'video/mp4',
      } as Express.Multer.File;

      const error = await service
        .create({ sourceUrl: 'https://example.com/video.mp4' }, file)
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(BadRequestException);
      expect((error as BadRequestException).getResponse()).toMatchObject({
        code: 'INVALID_SOURCE',
      });
    });

    it('creates a URL job, enqueues it, and returns the detail envelope', async () => {
      prisma.job.findUnique.mockResolvedValue(null);
      prisma.job.create.mockResolvedValue(createJob());

      const result = await service.create({
        sourceUrl: 'https://example.com/video.mp4',
      });

      expect(prisma.job.create).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({
            id: expect.stringMatching(/^[a-f0-9]{12}$/),
            inputType: 'url',
            sourceUrl: 'https://example.com/video.mp4',
            sourceFileName: null,
            framingMode: 'pad',
            clipTemplate: 'none',
            subtitlePreset: 'none',
          }),
        }),
      );
      expect(queue.enqueue).toHaveBeenCalledWith(JOB_ID);
      expect(result.data.id).toBe(JOB_ID);
      expect(result.data.framingMode).toBe('pad');
      expect(result.data.clipTemplate).toBe('none');
      expect(result.data.subtitlePreset).toBe('none');
      expect(result.data.clips).toEqual([]);
    });

    it('stores the title_card clip template when requested', async () => {
      prisma.job.findUnique.mockResolvedValue(null);
      prisma.job.create.mockResolvedValue(
        createJob({ clipTemplate: 'title_card' }),
      );

      const result = await service.create({
        sourceUrl: 'https://example.com/video.mp4',
        clipTemplate: 'title_card',
      });

      expect(prisma.job.create).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({ clipTemplate: 'title_card' }),
        }),
      );
      expect(result.data.clipTemplate).toBe('title_card');
    });

    it('stores the subtitle preset when requested', async () => {
      prisma.job.findUnique.mockResolvedValue(null);
      prisma.job.create.mockResolvedValue(createJob({ subtitlePreset: 'bold' }));

      const result = await service.create({
        sourceUrl: 'https://example.com/video.mp4',
        subtitlePreset: 'bold',
      });

      expect(prisma.job.create).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({ subtitlePreset: 'bold' }),
        }),
      );
      expect(result.data.subtitlePreset).toBe('bold');
    });

    it('stores an unsupported subtitle preset as none', async () => {
      prisma.job.findUnique.mockResolvedValue(null);
      prisma.job.create.mockResolvedValue(createJob());

      await service.create({
        sourceUrl: 'https://example.com/video.mp4',
        subtitlePreset: 'neon',
      });

      expect(prisma.job.create).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({ subtitlePreset: 'none' }),
        }),
      );
    });

    it('stores the smart framing mode when requested', async () => {
      prisma.job.findUnique.mockResolvedValue(null);
      prisma.job.create.mockResolvedValue(createJob({ framingMode: 'smart' }));

      const result = await service.create({
        sourceUrl: 'https://example.com/video.mp4',
        framingMode: 'smart',
      });

      expect(prisma.job.create).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({ framingMode: 'smart' }),
        }),
      );
      expect(result.data.framingMode).toBe('smart');
    });

    it('stores the blur framing mode when requested', async () => {
      prisma.job.findUnique.mockResolvedValue(null);
      prisma.job.create.mockResolvedValue(createJob({ framingMode: 'blur' }));

      const result = await service.create({
        sourceUrl: 'https://example.com/video.mp4',
        framingMode: 'blur',
      });

      expect(prisma.job.create).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({ framingMode: 'blur' }),
        }),
      );
      expect(result.data.framingMode).toBe('blur');
    });

    it('moves an uploaded file into the job directory', async () => {
      const file = {
        path: '/tmp/upload',
        originalname: 'video.mp4',
        mimetype: 'video/mp4',
      } as Express.Multer.File;
      prisma.job.findUnique.mockResolvedValue(null);
      prisma.job.create.mockResolvedValue(
        createJob({
          inputType: 'upload',
          sourceUrl: null,
          sourceFileName: 'source.mp4',
        }),
      );

      await service.create({}, file);

      expect(files.createJobDir).toHaveBeenCalledWith(
        expect.stringMatching(/^[a-f0-9]{12}$/),
      );
      expect(files.moveUploadedFile).toHaveBeenCalledWith(
        file,
        expect.stringMatching(/^[a-f0-9]{12}$/),
      );
      expect(files.removeTempFile).toHaveBeenCalledWith('/tmp/upload');
      expect(prisma.job.create).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({
            inputType: 'upload',
            sourceFileName: 'source.mp4',
            title: 'video',
          }),
        }),
      );
    });

    it('derives the upload title from the original file name without extension', async () => {
      const file = {
        path: '/tmp/upload',
        originalname: 'Rapat Koordinasi Tim.mp4',
        mimetype: 'video/mp4',
      } as Express.Multer.File;
      prisma.job.findUnique.mockResolvedValue(null);
      prisma.job.create.mockResolvedValue(
        createJob({
          inputType: 'upload',
          sourceUrl: null,
          sourceFileName: 'source.mp4',
          title: 'Rapat Koordinasi Tim',
        }),
      );

      await service.create({}, file);

      expect(prisma.job.create).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({ title: 'Rapat Koordinasi Tim' }),
        }),
      );
    });

    it('removes the job directory when the database insert fails', async () => {
      prisma.job.findUnique.mockResolvedValue(null);
      prisma.job.create.mockRejectedValue(new Error('database down'));

      await expect(
        service.create({ sourceUrl: 'https://example.com/video.mp4' }),
      ).rejects.toThrow('database down');

      expect(files.removeJobDir).toHaveBeenCalledWith(
        expect.stringMatching(/^[a-f0-9]{12}$/),
      );
    });

    it('creates a non-campaign Job without querying campaigns', async () => {
      prisma.job.findUnique.mockResolvedValue(null);
      prisma.job.create.mockResolvedValue(createJob());

      await service.create({
        sourceUrl: 'https://example.com/video.mp4',
        durationSeconds: 30,
      });

      expect(prisma.campaign.findUnique).not.toHaveBeenCalled();
      expect(campaignFiles.copyAssetToJob).not.toHaveBeenCalled();
      expect(prisma.job.create).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({
            durationSeconds: 30,
            campaignId: null,
            campaignSnapshot: undefined,
          }),
        }),
      );
    });

    it('snapshots the campaign, copies assets, and ignores the duration preset', async () => {
      const campaign = createCampaign();
      prisma.campaign.findUnique.mockResolvedValue(campaign);
      prisma.job.findUnique.mockResolvedValue(null);
      prisma.job.create.mockResolvedValue(createJob());

      await service.create({
        sourceUrl: 'https://example.com/video.mp4',
        durationSeconds: 30,
        campaignId: CAMPAIGN_ID,
      });

      expect(prisma.campaign.findUnique).toHaveBeenCalledWith({
        where: { id: CAMPAIGN_ID },
      });

      expect(campaignFiles.copyAssetToJob).toHaveBeenCalledWith(
        CAMPAIGN_ID,
        'logo.png',
        expect.stringMatching(/[\\/]jobs[\\/][a-f0-9]{12}$/),
        'campaign-logo.png',
      );
      expect(campaignFiles.copyAssetToJob).toHaveBeenCalledWith(
        CAMPAIGN_ID,
        'poster.jpg',
        expect.stringMatching(/[\\/]jobs[\\/][a-f0-9]{12}$/),
        'campaign-poster.jpg',
      );
      expect(campaignFiles.copyAssetToJob).toHaveBeenCalledTimes(2);

      const createArg = prisma.job.create.mock.calls[0]?.[0] as {
        data: {
          durationSeconds: number | null;
          campaignId: string | null;
          campaignSnapshot: Record<string, unknown> | undefined;
        };
      };

      expect(createArg.data.durationSeconds).toBeNull();
      expect(createArg.data.campaignId).toBe(CAMPAIGN_ID);
      expect(createArg.data.campaignSnapshot).toMatchObject({
        version: 1,
        campaignId: CAMPAIGN_ID,
        name: campaign.name,
        brief: campaign.brief,
        minDurationSeconds: 30,
        maxDurationSeconds: 90,
        requiredHashtags: ['#davidnoah', '#fortiscircle'],
        captionMode: 'ai',
        captionTemplate: null,
        ctaText: campaign.ctaText,
        ctaTiming: 'end',
        hookMaxPercent: 20,
        postingChecklist: ['Tag akun @davidnoah'],
        logoFile: 'campaign-logo.png',
        posterFile: 'campaign-poster.jpg',
      });
    });

    it('rejects an unknown campaign before creating the Job directory', async () => {
      prisma.campaign.findUnique.mockResolvedValue(null);
      const file = {
        path: '/tmp/upload',
        originalname: 'video.mp4',
        mimetype: 'video/mp4',
      } as Express.Multer.File;

      const error = await service
        .create({ campaignId: CAMPAIGN_ID }, file)
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(BadRequestException);
      expect((error as BadRequestException).getResponse()).toMatchObject({
        code: 'CAMPAIGN_NOT_FOUND',
        message: 'Campaign yang dipilih tidak ditemukan.',
      });
      expect(files.createJobDir).not.toHaveBeenCalled();
      expect(prisma.job.create).not.toHaveBeenCalled();
      expect(files.removeTempFile).toHaveBeenCalledWith('/tmp/upload');
    });

    it('removes the Job directory and returns a clear error when a campaign asset is missing', async () => {
      prisma.campaign.findUnique.mockResolvedValue(createCampaign());
      prisma.job.findUnique.mockResolvedValue(null);
      campaignFiles.copyAssetToJob.mockRejectedValue(
        new CampaignAssetMissingError(CAMPAIGN_ID, 'logo.png'),
      );

      const error = await service
        .create({
          sourceUrl: 'https://example.com/video.mp4',
          campaignId: CAMPAIGN_ID,
        })
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(InternalServerErrorException);
      expect(
        (error as InternalServerErrorException).getResponse(),
      ).toMatchObject({
        code: 'CAMPAIGN_ASSET_UNAVAILABLE',
        message:
          'Aset campaign tidak ditemukan di penyimpanan. Perbarui campaign lalu coba lagi.',
      });
      expect(prisma.job.create).not.toHaveBeenCalled();
      expect(files.removeJobDir).toHaveBeenCalledWith(
        expect.stringMatching(/^[a-f0-9]{12}$/),
      );
    });

    it('snapshots a campaign without optional assets as null files', async () => {
      prisma.campaign.findUnique.mockResolvedValue(
        createCampaign({ logoFile: null, posterFile: null }),
      );
      prisma.job.findUnique.mockResolvedValue(null);
      prisma.job.create.mockResolvedValue(createJob());

      await service.create({
        sourceUrl: 'https://example.com/video.mp4',
        campaignId: CAMPAIGN_ID,
      });

      expect(campaignFiles.copyAssetToJob).not.toHaveBeenCalled();
      const createArg = prisma.job.create.mock.calls[0]?.[0] as {
        data: { campaignSnapshot: Record<string, unknown> };
      };
      expect(createArg.data.campaignSnapshot).toMatchObject({
        logoFile: null,
        posterFile: null,
      });
    });
  });

  describe('findOne', () => {
    it('returns 404 for an invalid job id without querying the database', async () => {
      const error = await service
        .findOne('not-a-job')
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(NotFoundException);
      expect((error as NotFoundException).getResponse()).toMatchObject({
        code: 'JOB_NOT_FOUND',
      });
      expect(prisma.job.findUnique).not.toHaveBeenCalled();
    });

    it('returns 404 when the job does not exist', async () => {
      prisma.job.findUnique.mockResolvedValue(null);

      const error = await service
        .findOne(JOB_ID)
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(NotFoundException);
      expect((error as NotFoundException).getResponse()).toMatchObject({
        code: 'JOB_NOT_FOUND',
      });
    });
  });

  describe('remove', () => {
    it('removes the job directory before deleting the database row', async () => {
      prisma.job.findUnique.mockResolvedValue({ id: JOB_ID, status: 'done' });
      prisma.job.deleteMany.mockResolvedValue({ count: 1 });

      const result = await service.remove(JOB_ID);

      expect(files.removeJobDir).toHaveBeenCalledWith(JOB_ID);
      expect(prisma.job.deleteMany).toHaveBeenCalledWith({
        where: { id: JOB_ID },
      });
      expect(queue.remove).toHaveBeenCalledWith(JOB_ID);
      expect(result.data).toEqual({ id: JOB_ID });
      const directoryRemovedAt =
        files.removeJobDir.mock.invocationCallOrder[0] ?? 0;
      const rowDeletedAt =
        prisma.job.deleteMany.mock.invocationCallOrder[0] ?? 0;
      expect(directoryRemovedAt).toBeLessThan(rowDeletedAt);
    });

    it('returns 404 for an invalid job id without touching storage', async () => {
      const error = await service
        .remove('not-a-job')
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(NotFoundException);
      expect((error as NotFoundException).getResponse()).toMatchObject({
        code: 'JOB_NOT_FOUND',
      });
      expect(prisma.job.findUnique).not.toHaveBeenCalled();
      expect(files.removeJobDir).not.toHaveBeenCalled();
    });

    it('returns 404 when the job does not exist', async () => {
      prisma.job.findUnique.mockResolvedValue(null);

      const error = await service
        .remove(JOB_ID)
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(NotFoundException);
      expect((error as NotFoundException).getResponse()).toMatchObject({
        code: 'JOB_NOT_FOUND',
      });
      expect(files.removeJobDir).not.toHaveBeenCalled();
      expect(prisma.job.deleteMany).not.toHaveBeenCalled();
    });

    it('rejects deleting a running Job without removing anything', async () => {
      prisma.job.findUnique.mockResolvedValue({
        id: JOB_ID,
        status: 'running',
      });

      const error = await service
        .remove(JOB_ID)
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(ConflictException);
      expect((error as ConflictException).getResponse()).toMatchObject({
        code: 'JOB_NOT_DELETABLE',
      });
      expect(queue.remove).not.toHaveBeenCalled();
      expect(files.removeJobDir).not.toHaveBeenCalled();
      expect(prisma.job.deleteMany).not.toHaveBeenCalled();
    });

    it('keeps the database row when the directory cannot be removed', async () => {
      const logger = vi
        .spyOn(Logger.prototype, 'error')
        .mockImplementation(() => undefined);
      prisma.job.findUnique.mockResolvedValue({ id: JOB_ID, status: 'error' });
      files.removeJobDir.mockRejectedValue(new Error('EBUSY'));

      const error = await service
        .remove(JOB_ID)
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(InternalServerErrorException);
      expect(
        (error as InternalServerErrorException).getResponse(),
      ).toMatchObject({ code: 'JOB_DELETE_FAILED' });
      expect(prisma.job.deleteMany).not.toHaveBeenCalled();

      logger.mockRestore();
    });
  });

  describe('list', () => {
    it('returns paginated jobs with metadata', async () => {
      prisma.job.count.mockResolvedValue(3);
      prisma.job.findMany.mockResolvedValue([
        { ...createJob(), _count: { clips: 2 } },
      ]);

      const result = await service.list({
        page: 1,
        limit: 20,
      } as JobListQueryDto);

      expect(result.data).toHaveLength(1);
      expect(result.data[0]?.clipCount).toBe(2);
      expect(result.meta).toEqual({
        page: 1,
        limit: 20,
        total: 3,
        totalPages: 1,
      });
    });
  });

  describe('startJob', () => {
    it('returns null when the Job is not queued', async () => {
      prisma.job.updateMany.mockResolvedValue({ count: 0 });

      await expect(service.startJob(JOB_ID)).resolves.toBeNull();
      expect(prisma.job.findUnique).not.toHaveBeenCalled();
    });

    it('moves a queued Job to running', async () => {
      const running = createJob({ status: 'running', stage: 'prepare' });
      prisma.job.updateMany.mockResolvedValue({ count: 1 });
      prisma.job.findUnique.mockResolvedValue(running);

      await expect(service.startJob(JOB_ID)).resolves.toBe(running);
      expect(prisma.job.updateMany).toHaveBeenCalledWith({
        where: { id: JOB_ID, status: 'queued' },
        data: expect.objectContaining({
          status: 'running',
          stage: 'prepare',
          progress: 0,
        }),
      });
    });

    it('ignores an invalid Job id', async () => {
      await expect(service.startJob('invalid')).resolves.toBeNull();
      expect(prisma.job.updateMany).not.toHaveBeenCalled();
    });
  });

  describe('applyProgress', () => {
    it('fails the Job when the video exceeds MAX_VIDEO_MINUTES', async () => {
      prisma.job.updateMany.mockResolvedValue({ count: 1 });

      const result = await service.applyProgress(JOB_ID, {
        stage: 'prepare',
        progress: 5,
        sourceDurationSeconds: 61 * 60,
      });

      expect(result).toBe('duration-exceeded');
      expect(prisma.job.updateMany).toHaveBeenCalledWith({
        where: { id: JOB_ID, status: { in: ['queued', 'running'] } },
        data: expect.objectContaining({
          status: 'error',
          errorMessage: 'Durasi video melebihi batas maksimal 60 menit.',
        }),
      });
    });

    it('accepts a progress update for a running Job', async () => {
      prisma.job.updateMany.mockResolvedValue({ count: 1 });

      const result = await service.applyProgress(JOB_ID, {
        stage: 'transcribe',
        progress: 40,
      });

      expect(result).toBe('accepted');
      expect(prisma.job.updateMany).toHaveBeenCalledWith({
        where: { id: JOB_ID, status: 'running' },
        data: { stage: 'transcribe', progress: 40 },
      });
    });

    it('stores the source title and thumbnail reported while running', async () => {
      prisma.job.updateMany.mockResolvedValue({ count: 1 });

      const result = await service.applyProgress(JOB_ID, {
        stage: 'prepare',
        progress: 0,
        title: '  Judul Video Asli  ',
        thumbnailPath: 'source-thumbnail.jpg',
      });

      expect(result).toBe('accepted');
      expect(files.assertStoredFileName).toHaveBeenCalledWith(
        'source-thumbnail.jpg',
      );
      expect(prisma.job.updateMany).toHaveBeenCalledWith({
        where: { id: JOB_ID, status: 'running' },
        data: {
          stage: 'prepare',
          progress: 0,
          title: 'Judul Video Asli',
          thumbnailPath: 'source-thumbnail.jpg',
        },
      });
    });

    it('ignores progress for a Job that is not running', async () => {
      prisma.job.updateMany.mockResolvedValue({ count: 0 });

      await expect(
        service.applyProgress(JOB_ID, { stage: 'render', progress: 80 }),
      ).resolves.toBe('ignored');
    });
  });

  describe('saveClips', () => {
    it('upserts clips with caption and hashtags for a running Job', async () => {
      prisma.job.findUnique.mockResolvedValue({ status: 'running' });
      prisma.clip.upsert.mockResolvedValue({});

      const accepted = await service.saveClips(JOB_ID, [
        {
          order: 1,
          title: 'Klip',
          reason: 'Alasan',
          caption: 'Caption posting.',
          hashtags: ['#bisnis', '#mindset'],
          score: 8,
          startSeconds: 0,
          endSeconds: 10,
          fileName: 'clip-01.mp4',
        },
      ]);

      expect(accepted).toBe(true);
      expect(files.assertStoredFileName).toHaveBeenCalledWith('clip-01.mp4');
      expect(prisma.clip.upsert).toHaveBeenCalledWith({
        where: { jobId_order: { jobId: JOB_ID, order: 1 } },
        create: expect.objectContaining({
          jobId: JOB_ID,
          order: 1,
          caption: 'Caption posting.',
          hashtags: ['#bisnis', '#mindset'],
        }),
        update: expect.objectContaining({
          caption: 'Caption posting.',
          hashtags: ['#bisnis', '#mindset'],
        }),
      });
    });

    it('defaults missing caption and hashtags for older Worker payloads', async () => {
      prisma.job.findUnique.mockResolvedValue({ status: 'running' });
      prisma.clip.upsert.mockResolvedValue({});

      const accepted = await service.saveClips(JOB_ID, [
        {
          order: 1,
          title: 'Klip',
          reason: 'Alasan',
          score: 8,
          startSeconds: 0,
          endSeconds: 10,
          fileName: 'clip-01.mp4',
        },
      ]);

      expect(accepted).toBe(true);
      expect(prisma.clip.upsert).toHaveBeenCalledWith({
        where: { jobId_order: { jobId: JOB_ID, order: 1 } },
        create: expect.objectContaining({
          caption: null,
          hashtags: [],
        }),
        update: expect.objectContaining({
          caption: null,
          hashtags: [],
        }),
      });
    });

    it('ignores clips for a Job that is not running', async () => {
      prisma.job.findUnique.mockResolvedValue({ status: 'done' });

      await expect(service.saveClips(JOB_ID, [])).resolves.toBe(false);
      expect(prisma.clip.upsert).not.toHaveBeenCalled();
    });

    it('rejects an invalid clip range', async () => {
      prisma.job.findUnique.mockResolvedValue({ status: 'running' });

      await expect(
        service.saveClips(JOB_ID, [
          {
            order: 1,
            score: 8,
            startSeconds: 10,
            endSeconds: 10,
            fileName: 'clip-01.mp4',
          },
        ]),
      ).rejects.toThrow(BadRequestException);
    });
  });

  describe('markDone', () => {
    it('stores the final metadata and completes the Job', async () => {
      prisma.job.findUnique.mockResolvedValue({
        status: 'running',
        title: null,
      });
      prisma.job.updateMany.mockResolvedValue({ count: 1 });

      const accepted = await service.markDone(JOB_ID, {
        title: 'Judul',
        thumbnailPath: 'thumbnail.jpg',
        engine: 'ollama',
      });

      expect(accepted).toBe(true);
      expect(prisma.job.updateMany).toHaveBeenCalledWith({
        where: { id: JOB_ID, status: 'running' },
        data: expect.objectContaining({
          status: 'done',
          stage: 'done',
          progress: 100,
          title: 'Judul',
          thumbnailPath: 'thumbnail.jpg',
          engine: 'ollama',
        }),
      });
    });

    it('keeps the source video title that was stored earlier', async () => {
      prisma.job.findUnique.mockResolvedValue({
        status: 'running',
        title: 'Judul Video Asli',
      });
      prisma.job.updateMany.mockResolvedValue({ count: 1 });

      const accepted = await service.markDone(JOB_ID, {
        title: 'Judul Klip AI',
        thumbnailPath: 'thumbnail.jpg',
        engine: 'ollama',
      });

      expect(accepted).toBe(true);

      const call = prisma.job.updateMany.mock.calls[0]?.[0] as {
        data: Record<string, unknown>;
      };

      expect(call.data.title).toBeUndefined();
      expect(call.data.thumbnailPath).toBe('thumbnail.jpg');
    });

    it('ignores completion for a Job that is not running', async () => {
      prisma.job.findUnique.mockResolvedValue({
        status: 'done',
        title: 'Judul',
      });

      await expect(
        service.markDone(JOB_ID, { title: 'Judul Baru' }),
      ).resolves.toBe(false);
      expect(prisma.job.updateMany).not.toHaveBeenCalled();
    });
  });

  describe('markError', () => {
    it('trims and caps the error message', async () => {
      prisma.job.updateMany.mockResolvedValue({ count: 1 });

      await service.markError(JOB_ID, `  ${'x'.repeat(600)}  `);

      const call = prisma.job.updateMany.mock.calls[0]?.[0] as {
        data: { errorMessage: string };
      };

      expect(call.data.errorMessage).toHaveLength(500);
    });

    it('falls back to a default message when the message is empty', async () => {
      prisma.job.updateMany.mockResolvedValue({ count: 1 });

      await service.markError(JOB_ID, '   ');

      expect(prisma.job.updateMany).toHaveBeenCalledWith({
        where: { id: JOB_ID, status: { in: ['queued', 'running'] } },
        data: expect.objectContaining({ errorMessage: 'Job gagal diproses.' }),
      });
    });
  });
});
