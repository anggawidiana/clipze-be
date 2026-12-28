import { NotFoundException } from '@nestjs/common';
import type { Clip } from '../generated/prisma/client.js';
import type { PrismaService } from '../prisma/prisma.service.js';
import { ClipsService } from './clips.service.js';

const JOB_ID = 'a1b2c3d4e5f6';
const CLIP_ID = '11111111-1111-1111-1111-111111111111';

function createClip(overrides: Partial<Clip> = {}): Clip {
  return {
    id: CLIP_ID,
    jobId: JOB_ID,
    order: 1,
    title: 'Klip uji',
    reason: 'Alasan klip.',
    caption: null,
    hashtags: [],
    score: 8,
    startSeconds: 12.5,
    endSeconds: 42.5,
    fileName: 'clip-01.mp4',
    createdAt: new Date('2026-01-01T00:00:00.000Z'),
    ...overrides,
  };
}

interface PrismaMock {
  job: { findUnique: ReturnType<typeof vi.fn> };
  clip: { findFirst: ReturnType<typeof vi.fn> };
}

describe('ClipsService', () => {
  let prisma: PrismaMock;
  let service: ClipsService;

  beforeEach(() => {
    prisma = {
      job: { findUnique: vi.fn() },
      clip: { findFirst: vi.fn() },
    };
    service = new ClipsService(prisma as unknown as PrismaService);
  });

  describe('listByJob', () => {
    it('returns 404 for an invalid job id without querying the database', async () => {
      const error = await service
        .listByJob('not-a-job')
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
        .listByJob(JOB_ID)
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(NotFoundException);
      expect((error as NotFoundException).getResponse()).toMatchObject({
        code: 'JOB_NOT_FOUND',
      });
    });

    it('returns clips ordered by their position with file URLs', async () => {
      prisma.job.findUnique.mockResolvedValue({
        clips: [
          createClip({
            caption: 'Caption posting.',
            hashtags: ['#bisnis', '#mindset'],
          }),
          createClip({ id: 'clip-2', order: 2 }),
        ],
      });

      const result = await service.listByJob(JOB_ID);

      expect(result.data).toHaveLength(2);
      expect(result.data[0]).toMatchObject({
        id: CLIP_ID,
        order: 1,
        score: 8,
        caption: 'Caption posting.',
        hashtags: ['#bisnis', '#mindset'],
        streamUrl: `/api/jobs/${JOB_ID}/clips/${CLIP_ID}/stream`,
        downloadUrl: `/api/jobs/${JOB_ID}/clips/${CLIP_ID}/download`,
      });
      expect(result.data[1]).toMatchObject({
        caption: null,
        hashtags: [],
      });
      expect(prisma.job.findUnique).toHaveBeenCalledWith({
        where: { id: JOB_ID },
        select: { clips: { orderBy: { order: 'asc' } } },
      });
    });
  });

  describe('findOne', () => {
    it('returns 404 when the clip does not belong to the job', async () => {
      prisma.clip.findFirst.mockResolvedValue(null);

      const error = await service
        .findOne(JOB_ID, CLIP_ID)
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(NotFoundException);
      expect((error as NotFoundException).getResponse()).toMatchObject({
        code: 'CLIP_NOT_FOUND',
      });
    });

    it('returns the clip detail with its job id, caption, and hashtags', async () => {
      prisma.clip.findFirst.mockResolvedValue(
        createClip({
          caption: 'Caption posting.',
          hashtags: ['#bisnis', '#mindset'],
        }),
      );

      const result = await service.findOne(JOB_ID, CLIP_ID);

      expect(result.data).toMatchObject({
        id: CLIP_ID,
        jobId: JOB_ID,
        caption: 'Caption posting.',
        hashtags: ['#bisnis', '#mindset'],
        streamUrl: `/api/jobs/${JOB_ID}/clips/${CLIP_ID}/stream`,
      });
      expect(result.data).not.toHaveProperty('fileName');
    });

    it('returns null caption and empty hashtags for legacy clips', async () => {
      prisma.clip.findFirst.mockResolvedValue(createClip());

      const result = await service.findOne(JOB_ID, CLIP_ID);

      expect(result.data).toMatchObject({
        caption: null,
        hashtags: [],
      });
    });
  });
});
