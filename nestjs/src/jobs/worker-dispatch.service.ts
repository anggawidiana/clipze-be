import { forwardRef, Inject, Injectable, Logger } from '@nestjs/common';
import {
  parseCampaignSnapshot,
  toWorkerCampaignPayload,
  type WorkerCampaignPayload,
} from '../campaigns/campaign-snapshot.js';
import { env } from '../config/env.js';
import type { Job } from '../generated/prisma/client.js';
import {
  JobExecutionRegistry,
  WorkerJobTimeoutError,
} from './job-execution.registry.js';
import { JobsService } from './jobs.service.js';

export class WorkerNotConfiguredError extends Error {
  constructor() {
    super('WORKER_URL belum dikonfigurasi.');
    this.name = 'WorkerNotConfiguredError';
  }
}

export class WorkerRejectedError extends Error {
  constructor(readonly status: number) {
    super(`Worker menolak Job dengan status HTTP ${status}.`);
    this.name = 'WorkerRejectedError';
  }
}

export interface SourcePreviewResult {
  title: string | null;
  thumbnailUrl: string | null;
}

export interface WorkerJobPayload {
  jobId: string;
  inputType: Job['inputType'];
  sourcePath: string | null;
  sourceUrl: string | null;
  options: {
    durationSeconds: number | null;
    language: string | null;
    aspectRatio: string | null;
    framingMode: Job['framingMode'];
    clipTemplate: Job['clipTemplate'];
    subtitlePreset: Job['subtitlePreset'];
    campaign: WorkerCampaignPayload | null;
  };
}

/**
 * Sends a Job to the Python Worker through the internal HTTP contract and
 * waits until the Worker reports a terminal state (complete/fail callback).
 *
 * The contract lives in ARCHITECTURE.md: NestJS calls `POST /internal/jobs`,
 * and the Worker calls back the `/internal/jobs/:id/*` endpoints. Only the Job
 * ID, source location, and processing options are sent; media files stay on
 * the shared filesystem.
 */
@Injectable()
export class WorkerDispatchService {
  private readonly logger = new Logger(WorkerDispatchService.name);
  private hasWarned = false;

  constructor(
    @Inject(forwardRef(() => JobsService))
    private readonly jobs: Pick<JobsService, 'startJob' | 'markError'>,
    private readonly registry: JobExecutionRegistry,
  ) {}

  async dispatch(jobId: string): Promise<void> {
    if (!env.workerUrl) {
      this.warnMissingWorker();
      return;
    }

    const job = await this.jobs.startJob(jobId);

    if (!job) {
      this.logger.warn(
        `Job ${jobId} dilewati karena tidak lagi berstatus queued.`,
      );
      return;
    }

    const completion = this.registry.wait(job.id, env.workerJobTimeoutMs);
    // Avoid an unhandled rejection if the timeout fires while the request is
    // still in flight; the error is handled by the try/catch below.
    completion.catch(() => undefined);

    try {
      await this.requestWorker(job);
      await completion;
    } catch (error) {
      this.registry.discard(job.id);

      if (error instanceof WorkerJobTimeoutError) {
        await this.cancel(job.id);
      }

      await this.handleFailure(job.id, error);
    }
  }

  /**
   * Asks the Worker for the source video title and thumbnail before a Job is
   * created. Failures are non-fatal: the Pre-processing form falls back to its
   * placeholder while the Job itself still resolves metadata during prepare.
   */
  async fetchSourcePreview(sourceUrl: string): Promise<SourcePreviewResult> {
    const workerUrl = env.workerUrl;

    if (!workerUrl) {
      return { title: null, thumbnailUrl: null };
    }

    try {
      const response = await fetch(new URL('/internal/source-preview', workerUrl), {
        method: 'POST',
        headers: {
          'content-type': 'application/json',
          ...this.internalHeaders(),
        },
        body: JSON.stringify({ url: sourceUrl }),
        signal: AbortSignal.timeout(env.workerDispatchTimeoutMs),
      });

      if (!response.ok) {
        this.logger.warn(
          `Worker menolak pratinjau sumber dengan status HTTP ${response.status}.`,
        );
        return { title: null, thumbnailUrl: null };
      }

      const payload = (await response.json()) as {
        title?: unknown;
        thumbnailUrl?: unknown;
      };
      const rawTitle =
        typeof payload.title === 'string' ? payload.title.trim() : '';
      const thumbnailUrl =
        typeof payload.thumbnailUrl === 'string' &&
        payload.thumbnailUrl.startsWith('data:image/jpeg;base64,')
          ? payload.thumbnailUrl
          : null;

      return {
        title: rawTitle ? rawTitle.slice(0, 200) : null,
        thumbnailUrl,
      };
    } catch (error) {
      this.logger.warn(
        `Gagal mengambil pratinjau sumber dari Worker: ${
          error instanceof Error ? error.message : String(error)
        }`,
      );
      return { title: null, thumbnailUrl: null };
    }
  }

  /** Best-effort cancellation, used when NestJS stops a Job (e.g. too long). */
  async cancel(jobId: string): Promise<void> {
    const workerUrl = env.workerUrl;

    if (!workerUrl) {
      return;
    }

    try {
      await fetch(new URL(`/internal/jobs/${jobId}/cancel`, workerUrl), {
        method: 'POST',
        headers: this.internalHeaders(),
        signal: AbortSignal.timeout(env.workerDispatchTimeoutMs),
      });
    } catch (error) {
      this.logger.warn(
        `Gagal mengirim pembatalan Job ${jobId} ke Worker: ${
          error instanceof Error ? error.message : String(error)
        }`,
      );
    }
  }

  private async requestWorker(job: Job): Promise<void> {
    const workerUrl = env.workerUrl;

    if (!workerUrl) {
      throw new WorkerNotConfiguredError();
    }

    const response = await fetch(new URL('/internal/jobs', workerUrl), {
      method: 'POST',
      headers: {
        'content-type': 'application/json',
        ...this.internalHeaders(),
      },
      body: JSON.stringify(this.buildPayload(job)),
      signal: AbortSignal.timeout(env.workerDispatchTimeoutMs),
    });

    if (!response.ok) {
      throw new WorkerRejectedError(response.status);
    }
  }

  private buildPayload(job: Job): WorkerJobPayload {
    const campaignSnapshot = parseCampaignSnapshot(job.campaignSnapshot);

    return {
      jobId: job.id,
      inputType: job.inputType,
      sourcePath: job.sourceFileName
        ? `jobs/${job.id}/${job.sourceFileName}`
        : null,
      sourceUrl: job.sourceUrl,
      options: {
        durationSeconds: job.durationSeconds,
        language: job.language,
        aspectRatio: job.aspectRatio,
        framingMode: job.framingMode,
        clipTemplate: job.clipTemplate,
        subtitlePreset: job.subtitlePreset,
        campaign: campaignSnapshot
          ? toWorkerCampaignPayload(campaignSnapshot)
          : null,
      },
    };
  }

  private internalHeaders(): Record<string, string> {
    const token = env.internalApiToken;

    return token ? { 'x-internal-token': token } : {};
  }

  private warnMissingWorker(): void {
    if (this.hasWarned) {
      return;
    }

    this.hasWarned = true;
    this.logger.warn(
      'WORKER_URL belum diset. Job tetap berstatus queued sampai Python Worker dikonfigurasi.',
    );
  }

  private async handleFailure(jobId: string, error: unknown): Promise<void> {
    const message = this.describeFailure(error);

    this.logger.error(
      `Job ${jobId} gagal diproses: ${message}`,
      error instanceof Error ? error.stack : undefined,
    );

    await this.jobs.markError(jobId, message);
  }

  private describeFailure(error: unknown): string {
    if (error instanceof WorkerJobTimeoutError) {
      return 'Pemrosesan video melebihi batas waktu. Silakan coba lagi.';
    }

    if (error instanceof WorkerNotConfiguredError) {
      return 'Worker pemrosesan belum dikonfigurasi. Job tidak dapat diproses.';
    }

    if (error instanceof WorkerRejectedError) {
      return `Worker menolak Job (status ${error.status}).`;
    }

    if (error instanceof Error && error.name === 'TimeoutError') {
      return 'Worker tidak merespons tepat waktu.';
    }

    return 'Worker tidak dapat dihubungi.';
  }
}
