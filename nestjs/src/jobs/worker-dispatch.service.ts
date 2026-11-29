import { Injectable, Logger } from '@nestjs/common';
import { env } from '../config/env.js';

/**
 * Placeholder for the internal HTTP call to the Python Worker.
 *
 * The Worker contract (endpoint paths, payload, authentication, timeout) is
 * still an open decision in ARCHITECTURE.md, so no HTTP call is made yet. Jobs
 * stay `queued` until the integration is implemented.
 */
@Injectable()
export class WorkerDispatchService {
  private readonly logger = new Logger(WorkerDispatchService.name);
  private hasWarned = false;

  async dispatch(jobId: string): Promise<void> {
    if (!this.hasWarned) {
      this.hasWarned = true;
      this.logger.warn(
        env.workerUrl
          ? 'WORKER_URL diset, tetapi kontrak internal NestJS-Worker belum ditetapkan. Job tetap berstatus queued.'
          : 'WORKER_URL belum diset. Job tetap berstatus queued sampai integrasi Worker tersedia.',
      );
    }

    this.logger.log(`Job ${jobId} menunggu integrasi Python Worker.`);
  }
}
