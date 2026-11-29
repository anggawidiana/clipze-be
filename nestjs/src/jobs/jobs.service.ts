import {
  BadRequestException,
  Injectable,
  NotFoundException,
} from '@nestjs/common';
import { randomBytes } from 'node:crypto';
import type { Clip, Job } from '../generated/prisma/client.js';
import { ApiResult } from '../common/api-result.js';
import { PrismaService } from '../prisma/prisma.service.js';
import type { CreateJobDto } from './dto/create-job.dto.js';
import type { JobListQueryDto } from './dto/job-list-query.dto.js';
import { JOB_ID_PATTERN } from './job-file.constants.js';
import { JobFilesService } from './job-files.service.js';
import { JobQueueService } from './job-queue.service.js';
import {
  toJobDetail,
  toJobSummary,
  type JobDetailResponse,
  type JobSummaryResponse,
} from './job.mapper.js';

const MAX_ID_ATTEMPTS = 5;

@Injectable()
export class JobsService {
  constructor(
    private readonly prisma: PrismaService,
    private readonly files: JobFilesService,
    private readonly queue: JobQueueService,
  ) {}

  async create(
    dto: CreateJobDto,
    file?: Express.Multer.File,
  ): Promise<ApiResult<JobDetailResponse>> {
    const hasFile = Boolean(file);
    const hasUrl = Boolean(dto.sourceUrl);

    if (hasFile === hasUrl) {
      throw new BadRequestException({
        code: 'INVALID_SOURCE',
        message:
          'Sertakan tepat satu sumber video: file unggahan atau URL video.',
      });
    }

    const jobId = await this.generateJobId();
    await this.files.createJobDir(jobId);

    try {
      const sourceFileName = file
        ? await this.files.moveUploadedFile(file, jobId)
        : null;

      const job = await this.prisma.job.create({
        data: {
          id: jobId,
          inputType: hasFile ? 'upload' : 'url',
          sourceUrl: hasUrl ? (dto.sourceUrl ?? null) : null,
          sourceFileName,
          durationSeconds: dto.durationSeconds ?? null,
          language: dto.language ?? null,
          aspectRatio: dto.aspectRatio ?? null,
        },
        include: { clips: true },
      });

      this.queue.enqueue(job.id);

      return new ApiResult(toJobDetail(job));
    } catch (error) {
      await this.files.removeJobDir(jobId);
      throw error;
    } finally {
      if (file) {
        await this.files.removeTempFile(file.path);
      }
    }
  }

  async list(query: JobListQueryDto): Promise<ApiResult<JobSummaryResponse[]>> {
    const { page, limit } = query;

    const [total, jobs] = await this.prisma.$transaction([
      this.prisma.job.count(),
      this.prisma.job.findMany({
        orderBy: { createdAt: 'desc' },
        skip: (page - 1) * limit,
        take: limit,
        include: { _count: { select: { clips: true } } },
      }),
    ]);

    return ApiResult.withMeta(jobs.map(toJobSummary), {
      page,
      limit,
      total,
      totalPages: Math.ceil(total / limit),
    });
  }

  async findOne(id: string): Promise<ApiResult<JobDetailResponse>> {
    this.assertJobId(id);

    const job = await this.prisma.job.findUnique({
      where: { id },
      include: { clips: { orderBy: { order: 'asc' } } },
    });

    if (!job) {
      throw this.jobNotFound();
    }

    return new ApiResult(toJobDetail(job));
  }

  async findClip(jobId: string, clipId: string): Promise<Clip> {
    this.assertJobId(jobId);

    const clip = await this.prisma.clip.findFirst({
      where: { id: clipId, jobId },
    });

    if (!clip) {
      throw new NotFoundException({
        code: 'CLIP_NOT_FOUND',
        message: 'Klip tidak ditemukan.',
      });
    }

    return clip;
  }

  async findClipsForDownload(jobId: string): Promise<Job & { clips: Clip[] }> {
    this.assertJobId(jobId);

    const job = await this.prisma.job.findUnique({
      where: { id: jobId },
      include: { clips: { orderBy: { order: 'asc' } } },
    });

    if (!job) {
      throw this.jobNotFound();
    }

    if (job.clips.length === 0) {
      throw new NotFoundException({
        code: 'CLIP_NOT_FOUND',
        message: 'Belum ada klip yang dapat diunduh untuk Job ini.',
      });
    }

    return job;
  }

  async findThumbnail(
    jobId: string,
  ): Promise<{ jobId: string; thumbnailPath: string }> {
    this.assertJobId(jobId);

    const job = await this.prisma.job.findUnique({
      where: { id: jobId },
      select: { id: true, thumbnailPath: true },
    });

    if (!job) {
      throw this.jobNotFound();
    }

    if (!job.thumbnailPath) {
      throw new NotFoundException({
        code: 'FILE_NOT_FOUND',
        message: 'Thumbnail belum tersedia untuk Job ini.',
      });
    }

    return { jobId: job.id, thumbnailPath: job.thumbnailPath };
  }

  private async generateJobId(): Promise<string> {
    for (let attempt = 0; attempt < MAX_ID_ATTEMPTS; attempt += 1) {
      const id = randomBytes(6).toString('hex');
      const existing = await this.prisma.job.findUnique({
        where: { id },
        select: { id: true },
      });

      if (!existing) {
        return id;
      }
    }

    throw new Error('Gagal membuat ID Job yang unik.');
  }

  private assertJobId(jobId: string): void {
    if (!JOB_ID_PATTERN.test(jobId)) {
      throw this.jobNotFound();
    }
  }

  private jobNotFound(): NotFoundException {
    return new NotFoundException({
      code: 'JOB_NOT_FOUND',
      message: 'Job tidak ditemukan.',
    });
  }
}
