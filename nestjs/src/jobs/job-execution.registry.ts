import { Injectable, Logger, OnModuleDestroy } from '@nestjs/common';

export class WorkerJobTimeoutError extends Error {
  constructor(jobId: string, timeoutMs: number) {
    super(`Job ${jobId} melebihi batas waktu pemrosesan (${timeoutMs} ms).`);
    this.name = 'WorkerJobTimeoutError';
  }
}

interface PendingExecution {
  resolve: () => void;
  reject: (error: Error) => void;
  timer: NodeJS.Timeout;
}

/**
 * Tracks the Jobs that are currently being processed by the Worker.
 *
 * The in-memory queue must process one Job at a time, but the Worker reports
 * completion through an asynchronous callback. `wait()` therefore blocks the
 * queue until the Worker calls `settle()` (Job finished or failed) or the
 * configured timeout expires.
 */
@Injectable()
export class JobExecutionRegistry implements OnModuleDestroy {
  private readonly logger = new Logger(JobExecutionRegistry.name);
  private readonly pending = new Map<string, PendingExecution>();

  wait(jobId: string, timeoutMs: number): Promise<void> {
    this.discard(jobId);

    return new Promise<void>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(jobId);
        reject(new WorkerJobTimeoutError(jobId, timeoutMs));
      }, timeoutMs);
      timer.unref?.();

      this.pending.set(jobId, { resolve, reject, timer });
    });
  }

  /** Releases a waiting Job after the Worker reported a terminal state. */
  settle(jobId: string): boolean {
    const entry = this.pending.get(jobId);

    if (!entry) {
      return false;
    }

    this.pending.delete(jobId);
    clearTimeout(entry.timer);
    entry.resolve();

    return true;
  }

  /** Removes a pending wait without settling it (used on dispatch failure). */
  discard(jobId: string): void {
    const entry = this.pending.get(jobId);

    if (!entry) {
      return;
    }

    this.pending.delete(jobId);
    clearTimeout(entry.timer);
  }

  get pendingCount(): number {
    return this.pending.size;
  }

  onModuleDestroy(): void {
    for (const [jobId, entry] of this.pending) {
      this.logger.warn(
        `Melepas Job ${jobId} dari antrean karena aplikasi berhenti.`,
      );
      clearTimeout(entry.timer);
      entry.resolve();
    }

    this.pending.clear();
  }
}
