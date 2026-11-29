import { Injectable, NotFoundException } from '@nestjs/common';
import type { Clip } from '../generated/prisma/client.js';
import { ApiResult } from '../common/api-result.js';
import { PrismaService } from '../prisma/prisma.service.js';
import { JOB_ID_PATTERN } from '../jobs/job-file.constants.js';
import {
  toClipDetail,
  toClipResponse,
  type ClipDetailResponse,
  type ClipResponse,
} from './clip.mapper.js';

@Injectable()
export class ClipsService {
  constructor(private readonly prisma: PrismaService) {}

  async listByJob(jobId: string): Promise<ApiResult<ClipResponse[]>> {
    this.assertJobId(jobId);

    const job = await this.prisma.job.findUnique({
      where: { id: jobId },
      select: { clips: { orderBy: { order: 'asc' } } },
    });

    if (!job) {
      throw this.jobNotFound();
    }

    return new ApiResult(job.clips.map(toClipResponse));
  }

  async findOne(
    jobId: string,
    clipId: string,
  ): Promise<ApiResult<ClipDetailResponse>> {
    const clip = await this.findClip(jobId, clipId);

    return new ApiResult(toClipDetail(clip));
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
