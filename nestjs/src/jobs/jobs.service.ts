import {
  BadRequestException,
  ConflictException,
  forwardRef,
  Inject,
  Injectable,
  InternalServerErrorException,
  Logger,
  NotFoundException,
} from '@nestjs/common';
import { randomBytes } from 'node:crypto';
import { basename, extname } from 'node:path';
import {
  buildCampaignSnapshot,
  type CampaignSnapshot,
} from '../campaigns/campaign-snapshot.js';
import {
  CampaignAssetMissingError,
  CampaignFilesService,
} from '../campaigns/campaign-files.service.js';
import { ApiResult } from '../common/api-result.js';
import { env } from '../config/env.js';
import {
  Prisma,
  type Campaign,
  type Clip,
  type Job,
} from '../generated/prisma/client.js';
import { PrismaService } from '../prisma/prisma.service.js';
import type { CreateJobDto } from './dto/create-job.dto.js';
import type { JobListQueryDto } from './dto/job-list-query.dto.js';
import type {
  JobClipUpdate,
  JobCompletionResult,
  JobProgressUpdate,
  ProgressApplyResult,
} from './job-callback.types.js';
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
const MAX_ERROR_MESSAGE_LENGTH = 500;
const MAX_TITLE_LENGTH = 200;

function titleFromFileName(originalName: string): string | undefined {
  const fileName = basename(originalName).trim();
  const extension = extname(fileName);
  const withoutExtension = (
    extension ? fileName.slice(0, -extension.length) : fileName
  ).trim();

  if (!withoutExtension) {
    return undefined;
  }

  return withoutExtension.slice(0, MAX_TITLE_LENGTH);
}

@Injectable()
export class JobsService {
  private readonly logger = new Logger(JobsService.name);

  constructor(
    private readonly prisma: PrismaService,
    private readonly files: JobFilesService,
    @Inject(forwardRef(() => JobQueueService))
    private readonly queue: Pick<JobQueueService, 'enqueue' | 'remove'>,
    private readonly campaignFiles: CampaignFilesService,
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

    try {
      const campaign = dto.campaignId
        ? await this.findCampaignForJob(dto.campaignId)
        : null;
      const jobId = await this.generateJobId();
      await this.files.createJobDir(jobId);

      try {
        const sourceFileName = file
          ? await this.files.moveUploadedFile(file, jobId)
          : null;
        const uploadTitle = file ? titleFromFileName(file.originalname) : undefined;
        const jobDir = campaign ? this.files.jobDir(jobId) : null;
        const logoFile =
          campaign && jobDir
            ? await this.copyCampaignAsset(
                campaign.id,
                campaign.logoFile,
                jobDir,
                'campaign-logo',
              )
            : null;
        const posterFile =
          campaign && jobDir
            ? await this.copyCampaignAsset(
                campaign.id,
                campaign.posterFile,
                jobDir,
                'campaign-poster',
              )
            : null;
        const snapshot: CampaignSnapshot | null = campaign
          ? buildCampaignSnapshot(campaign, { logoFile, posterFile })
          : null;

        const job = await this.prisma.job.create({
          data: {
            id: jobId,
            inputType: hasFile ? 'upload' : 'url',
            sourceUrl: hasUrl ? (dto.sourceUrl ?? null) : null,
            sourceFileName,
            ...(uploadTitle !== undefined ? { title: uploadTitle } : {}),
            durationSeconds: campaign ? null : (dto.durationSeconds ?? null),
            language: dto.language ?? null,
            aspectRatio: dto.aspectRatio ?? null,
            framingMode:
              dto.framingMode === 'smart' || dto.framingMode === 'blur'
                ? dto.framingMode
                : 'pad',
            clipTemplate:
              dto.clipTemplate === 'title_card' ? 'title_card' : 'none',
            subtitlePreset:
              dto.subtitlePreset === 'bold' ||
              dto.subtitlePreset === 'clean' ||
              dto.subtitlePreset === 'classic'
                ? dto.subtitlePreset
                : 'none',
            campaignId: campaign?.id ?? null,
            campaignSnapshot: snapshot
              ? (snapshot as unknown as Prisma.InputJsonValue)
              : undefined,
          },
          include: { clips: true },
        });

        this.queue.enqueue(job.id);

        return new ApiResult(toJobDetail(job));
      } catch (error) {
        await this.files.removeJobDir(jobId);
        throw error;
      }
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

  /**
   * Deletes a Job with its Clips and its directory under `data/jobs`.
   * Files are removed first: when that fails the metadata is kept so the user
   * can retry and no Job is left pointing at missing media.
   */
  async remove(id: string): Promise<ApiResult<{ id: string }>> {
    this.assertJobId(id);

    const job = await this.prisma.job.findUnique({
      where: { id },
      select: { id: true, status: true },
    });

    if (!job) {
      throw this.jobNotFound();
    }

    if (job.status === 'running') {
      throw new ConflictException({
        code: 'JOB_NOT_DELETABLE',
        message: 'Job sedang diproses dan belum dapat dihapus.',
      });
    }

    this.queue.remove(id);

    try {
      await this.files.removeJobDir(id);
    } catch (error) {
      this.logger.error(
        `Gagal menghapus direktori Job ${id}.`,
        error instanceof Error ? error.stack : String(error),
      );

      throw new InternalServerErrorException({
        code: 'JOB_DELETE_FAILED',
        message: 'Job gagal dihapus. Silakan coba lagi.',
      });
    }

    // A concurrent second delete finds the files already gone; deleting the row
    // with `deleteMany` keeps that request successful instead of raising P2025.
    await this.prisma.job.deleteMany({ where: { id } });

    return new ApiResult({ id });
  }

  /**
   * Moves a queued Job to `running`. Returns `null` when the Job is not queued
   * anymore, so a duplicated dispatch cannot process it twice.
   */
  async startJob(jobId: string): Promise<Job | null> {
    if (!JOB_ID_PATTERN.test(jobId)) {
      return null;
    }

    const updated = await this.prisma.job.updateMany({
      where: { id: jobId, status: 'queued' },
      data: {
        status: 'running',
        stage: 'prepare',
        progress: 0,
        errorMessage: null,
        startedAt: new Date(),
        finishedAt: null,
      },
    });

    if (updated.count === 0) {
      return null;
    }

    return this.prisma.job.findUnique({ where: { id: jobId } });
  }

  /**
   * Applies a progress update from the Worker. A source video that exceeds
   * `MAX_VIDEO_MINUTES` fails the Job instead of continuing the pipeline.
   */
  async applyProgress(
    jobId: string,
    update: JobProgressUpdate,
  ): Promise<ProgressApplyResult> {
    if (!JOB_ID_PATTERN.test(jobId)) {
      return 'ignored';
    }

    if (update.sourceDurationSeconds !== undefined) {
      const maxSeconds = env.maxVideoMinutes * 60;

      if (update.sourceDurationSeconds > maxSeconds) {
        const failed = await this.markError(
          jobId,
          `Durasi video melebihi batas maksimal ${env.maxVideoMinutes} menit.`,
        );

        return failed ? 'duration-exceeded' : 'ignored';
      }
    }

    const data: Prisma.JobUpdateManyMutationInput = {
      stage: update.stage,
      progress: Math.min(100, Math.max(0, Math.trunc(update.progress))),
    };

    if (update.title !== undefined) {
      const title = update.title.trim().slice(0, MAX_TITLE_LENGTH);

      if (title) {
        data.title = title;
      }
    }

    if (update.thumbnailPath !== undefined) {
      data.thumbnailPath = this.files.assertStoredFileName(
        update.thumbnailPath,
      );
    }

    const updated = await this.prisma.job.updateMany({
      where: { id: jobId, status: 'running' },
      data,
    });

    return updated.count > 0 ? 'accepted' : 'ignored';
  }

  /** Upserts the rendered Clips reported by the Worker. */
  async saveClips(jobId: string, clips: JobClipUpdate[]): Promise<boolean> {
    if (!JOB_ID_PATTERN.test(jobId) || clips.length === 0) {
      return false;
    }

    const job = await this.prisma.job.findUnique({
      where: { id: jobId },
      select: { status: true },
    });

    if (!job || job.status !== 'running') {
      return false;
    }

    const operations = clips.map((clip) => {
      if (clip.endSeconds <= clip.startSeconds) {
        throw new BadRequestException({
          code: 'INVALID_CLIP_RANGE',
          message: 'endSeconds harus lebih besar dari startSeconds.',
        });
      }

      const fileName = this.files.assertStoredFileName(clip.fileName);
      const data = {
        title: clip.title ?? null,
        reason: clip.reason ?? null,
        caption: clip.caption ?? null,
        hashtags: clip.hashtags ?? [],
        score: clip.score,
        startSeconds: clip.startSeconds,
        endSeconds: clip.endSeconds,
        fileName,
      };

      return this.prisma.clip.upsert({
        where: { jobId_order: { jobId, order: clip.order } },
        create: { jobId, order: clip.order, ...data },
        update: data,
      });
    });

    await this.prisma.$transaction(operations);

    return true;
  }

  /** Marks a running Job as `done` with the final metadata from the Worker. */
  async markDone(jobId: string, result: JobCompletionResult): Promise<boolean> {
    if (!JOB_ID_PATTERN.test(jobId)) {
      return false;
    }

    const existing = await this.prisma.job.findUnique({
      where: { id: jobId },
      select: { status: true, title: true },
    });

    if (!existing || existing.status !== 'running') {
      return false;
    }

    const thumbnailPath =
      result.thumbnailPath === undefined
        ? undefined
        : this.files.assertStoredFileName(result.thumbnailPath);
    const title = existing.title?.trim() ? undefined : result.title;

    const updated = await this.prisma.job.updateMany({
      where: { id: jobId, status: 'running' },
      data: {
        status: 'done',
        stage: 'done',
        progress: 100,
        finishedAt: new Date(),
        ...(title !== undefined ? { title } : {}),
        ...(thumbnailPath !== undefined ? { thumbnailPath } : {}),
        ...(result.engine !== undefined ? { engine: result.engine } : {}),
      },
    });

    return updated.count > 0;
  }

  /** Marks a queued or running Job as `error` with a user-facing message. */
  async markError(jobId: string, message: string): Promise<boolean> {
    if (!JOB_ID_PATTERN.test(jobId)) {
      return false;
    }

    const errorMessage = message.trim().slice(0, MAX_ERROR_MESSAGE_LENGTH);

    const updated = await this.prisma.job.updateMany({
      where: { id: jobId, status: { in: ['queued', 'running'] } },
      data: {
        status: 'error',
        errorMessage: errorMessage || 'Job gagal diproses.',
        finishedAt: new Date(),
      },
    });

    return updated.count > 0;
  }

  private async findCampaignForJob(campaignId: string): Promise<Campaign> {
    const campaign = await this.prisma.campaign.findUnique({
      where: { id: campaignId },
    });

    if (!campaign) {
      throw new BadRequestException({
        code: 'CAMPAIGN_NOT_FOUND',
        message: 'Campaign yang dipilih tidak ditemukan.',
      });
    }

    return campaign;
  }

  private async copyCampaignAsset(
    campaignId: string,
    sourceFile: string | null,
    jobDir: string,
    baseName: 'campaign-logo' | 'campaign-poster',
  ): Promise<string | null> {
    if (!sourceFile) {
      return null;
    }

    const destinationName = `${baseName}${extname(sourceFile).toLowerCase()}`;

    try {
      await this.campaignFiles.copyAssetToJob(
        campaignId,
        sourceFile,
        jobDir,
        destinationName,
      );
    } catch (error) {
      if (error instanceof CampaignAssetMissingError) {
        throw new InternalServerErrorException({
          code: 'CAMPAIGN_ASSET_UNAVAILABLE',
          message:
            'Aset campaign tidak ditemukan di penyimpanan. Perbarui campaign lalu coba lagi.',
        });
      }

      throw error;
    }

    return destinationName;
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
