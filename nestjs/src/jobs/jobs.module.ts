import { Module } from '@nestjs/common';
import { JobExecutionRegistry } from './job-execution.registry.js';
import { JobFilesService } from './job-files.service.js';
import { JobQueueService } from './job-queue.service.js';
import { JobsController } from './jobs.controller.js';
import { JobsService } from './jobs.service.js';
import { UploadCleanupInterceptor } from './upload-cleanup.interceptor.js';
import { WorkerDispatchService } from './worker-dispatch.service.js';

@Module({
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
