import {
  Body,
  Controller,
  HttpCode,
  Logger,
  Param,
  Post,
  UseGuards,
} from '@nestjs/common';
import { SkipResponseWrap } from '../common/decorators/skip-response-wrap.decorator.js';
import { JobExecutionRegistry } from '../jobs/job-execution.registry.js';
import { JobsService } from '../jobs/jobs.service.js';
import { WorkerDispatchService } from '../jobs/worker-dispatch.service.js';
import { JobClipsDto } from './dto/job-clips.dto.js';
import { JobCompleteDto } from './dto/job-complete.dto.js';
import { JobFailDto } from './dto/job-fail.dto.js';
import { JobProgressDto } from './dto/job-progress.dto.js';
import { InternalTokenGuard } from './internal-token.guard.js';
import { INTERNAL_JOBS_CONTROLLER } from './internal.routes.js';

export interface InternalAck {
  accepted: boolean;
  status?: string;
}

/**
 * Callback endpoints used by the Python Worker. They live outside the public
 * `API_PREFIX`, require the shared internal token, and are never called by the
 * frontend.
 */
@Controller(INTERNAL_JOBS_CONTROLLER)
@UseGuards(InternalTokenGuard)
export class InternalJobsController {
  private readonly logger = new Logger(InternalJobsController.name);

  constructor(
    private readonly jobs: JobsService,
    private readonly registry: JobExecutionRegistry,
    private readonly dispatch: WorkerDispatchService,
  ) {}

  @Post(':id/progress')
  @HttpCode(200)
  @SkipResponseWrap()
  async progress(
    @Param('id') id: string,
    @Body() dto: JobProgressDto,
  ): Promise<InternalAck> {
    const result = await this.jobs.applyProgress(id, dto);

    if (result === 'duration-exceeded') {
      this.registry.settle(id);
      void this.dispatch.cancel(id);
      return { accepted: true, status: 'error' };
    }

    return { accepted: result === 'accepted', status: result };
  }

  @Post(':id/clips')
  @HttpCode(200)
  @SkipResponseWrap()
  async clips(
    @Param('id') id: string,
    @Body() dto: JobClipsDto,
  ): Promise<InternalAck> {
    const accepted = await this.jobs.saveClips(id, dto.clips);

    if (!accepted) {
      this.logger.warn(
        `Klip untuk Job ${id} diabaikan karena Job tidak sedang diproses.`,
      );
    }

    return { accepted };
  }

  @Post(':id/complete')
  @HttpCode(200)
  @SkipResponseWrap()
  async complete(
    @Param('id') id: string,
    @Body() dto: JobCompleteDto,
  ): Promise<InternalAck> {
    const accepted = await this.jobs.markDone(id, dto);

    if (!accepted) {
      this.logger.warn(
        `Penyelesaian Job ${id} diabaikan karena Job tidak sedang diproses.`,
      );
    }

    this.registry.settle(id);

    return { accepted };
  }

  @Post(':id/fail')
  @HttpCode(200)
  @SkipResponseWrap()
  async fail(
    @Param('id') id: string,
    @Body() dto: JobFailDto,
  ): Promise<InternalAck> {
    const accepted = await this.jobs.markError(id, dto.message);

    if (!accepted) {
      this.logger.warn(
        `Kegagalan Job ${id} diabaikan karena Job sudah selesai atau tidak ada.`,
      );
    }

    this.registry.settle(id);

    return { accepted };
  }
}
