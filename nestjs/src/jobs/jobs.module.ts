import { Module } from '@nestjs/common';
import { CampaignsModule } from '../campaigns/campaigns.module.js';
import { JobExecutionRegistry } from './job-execution.registry.js';
import { JobFilesService } from './job-files.service.js';
import { JobQueueService } from './job-queue.service.js';
import { JobsController } from './jobs.controller.js';
import { JobsService } from './jobs.service.js';
import { UploadCleanupInterceptor } from './upload-cleanup.interceptor.js';
import { WorkerDispatchService } from './worker-dispatch.service.js';

@Module({
  imports: [CampaignsModule],
  controllers: [JobsController],
  providers: [
    JobsService,
    JobFilesService,
    JobQueueService,
    JobExecutionRegistry,
    WorkerDispatchService,
    UploadCleanupInterceptor,
  ],
  exports: [
    JobFilesService,
    JobsService,
    JobExecutionRegistry,
    WorkerDispatchService,
  ],
})
export class JobsModule {}
