import { Module } from '@nestjs/common';
import { JobsModule } from '../jobs/jobs.module.js';
import { InternalJobsController } from './internal-jobs.controller.js';
import { InternalTokenGuard } from './internal-token.guard.js';

@Module({
  imports: [JobsModule],
  controllers: [InternalJobsController],
  providers: [InternalTokenGuard],
})
export class InternalModule {}
