import {
  forwardRef,
  Inject,
  Injectable,
  Logger,
  OnModuleDestroy,
} from '@nestjs/common';
import { WorkerDispatchService } from './worker-dispatch.service.js';

/**
 * In-memory FIFO queue that processes one Job at a time, as required by the
 * MVP architecture. It is intentionally not persistent: Jobs that are still
 * queued when the process stops are not resumed automatically.
 */
@Injectable()
export class JobQueueService implements OnModuleDestroy {
  private readonly logger = new Logger(JobQueueService.name);
  private readonly queue: string[] = [];
  private drainPromise: Promise<void> | null = null;
  private stopped = false;

  constructor(
    @Inject(forwardRef(() => WorkerDispatchService))
    private readonly dispatcher: Pick<WorkerDispatchService, 'dispatch'>,
  ) {}

  enqueue(jobId: string): void {
    this.queue.push(jobId);
    this.logger.log(
      `Job ${jobId} masuk antrean (${this.queue.length} menunggu).`,
    );

    if (!this.drainPromise) {
      this.drainPromise = this.drain().finally(() => {
        this.drainPromise = null;
      });
    }
  }

  /** Resolves when the current drain loop has finished (used by tests/shutdown). */
  async whenIdle(): Promise<void> {
    await this.drainPromise;
  }

  /**
   * Drops a Job that has not started yet, used when the Job is deleted.
   * Returns `false` when the Job is no longer pending in the queue.
   */
  remove(jobId: string): boolean {
    const index = this.queue.indexOf(jobId);

    if (index === -1) {
      return false;
    }

    this.queue.splice(index, 1);
    this.logger.log(`Job ${jobId} dikeluarkan dari antrean.`);

    return true;
  }

  get pendingCount(): number {
    return this.queue.length;
  }

  get isProcessing(): boolean {
    return this.drainPromise !== null;
  }

  async onModuleDestroy(): Promise<void> {
    this.stopped = true;
    this.queue.length = 0;
    // Do not wait for a running dispatch here: the JobExecutionRegistry
    // releases pending waits during shutdown, so the process can stop.
  }

  private async drain(): Promise<void> {
    while (this.queue.length > 0 && !this.stopped) {
      const jobId = this.queue.shift();

      if (!jobId) {
        continue;
      }

      try {
        await this.dispatcher.dispatch(jobId);
      } catch (error) {
        this.logger.error(
          `Gagal memproses antrean untuk Job ${jobId}.`,
          error instanceof Error ? error.stack : String(error),
        );
      }
    }
  }
}
