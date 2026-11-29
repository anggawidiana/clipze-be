import { BadRequestException, NotFoundException } from '@nestjs/common';
import type { Clip, Job } from '../generated/prisma/client.js';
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
    errorMessage: null,
    createdAt: new Date('2026-01-01T00:00:00.000Z'),
    updatedAt: new Date('2026-01-01T00:00:00.000Z'),
    startedAt: null,
    finishedAt: null,
    ...overrides,
    clips: [],
  };
}

interface PrismaMock {
  job: {
    findUnique: ReturnType<typeof vi.fn>;
    create: ReturnType<typeof vi.fn>;
    count: ReturnType<typeof vi.fn>;
    findMany: ReturnType<typeof vi.fn>;
  };
  clip: { findFirst: ReturnType<typeof vi.fn> };
  $transaction: ReturnType<typeof vi.fn>;
}

describe('JobsService', () => {
  let prisma: PrismaMock;
  let files: {
    createJobDir: ReturnType<typeof vi.fn>;
    removeJobDir: ReturnType<typeof vi.fn>;
    moveUploadedFile: ReturnType<typeof vi.fn>;
    removeTempFile: ReturnType<typeof vi.fn>;
  };
  let queue: { enqueue: ReturnType<typeof vi.fn> };
  let service: JobsService;

  beforeEach(() => {
    prisma = {
      job: {
        findUnique: vi.fn(),
        create: vi.fn(),
        count: vi.fn(),
        findMany: vi.fn(),
      },
      clip: { findFirst: vi.fn() },
      $transaction: vi.fn(async (operations: Promise<unknown>[]) =>
        Promise.all(operations),
      ),
    };
    files = {
      createJobDir: vi.fn().mockResolvedValue('job-dir'),
      removeJobDir: vi.fn().mockResolvedValue(undefined),
      moveUploadedFile: vi.fn().mockResolvedValue('source.mp4'),
      removeTempFile: vi.fn().mockResolvedValue(undefined),
    };
    queue = { enqueue: vi.fn() };
    service = new JobsService(
      prisma as unknown as PrismaService,
      files as unknown as JobFilesService,
      queue as unknown as JobQueueService,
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
          }),
        }),
      );
      expect(queue.enqueue).toHaveBeenCalledWith(JOB_ID);
      expect(result.data.id).toBe(JOB_ID);
      expect(result.data.clips).toEqual([]);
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
          }),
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

  describe('findClip', () => {
    it('returns 404 when the clip does not belong to the job', async () => {
      prisma.clip.findFirst.mockResolvedValue(null);

      const error = await service
        .findClip(JOB_ID, '00000000-0000-0000-0000-000000000000')
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(NotFoundException);
      expect((error as NotFoundException).getResponse()).toMatchObject({
        code: 'CLIP_NOT_FOUND',
      });
    });
  });
});
