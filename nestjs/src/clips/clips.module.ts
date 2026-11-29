import { Module } from '@nestjs/common';
import { JobsModule } from '../jobs/jobs.module.js';
import { ClipsController } from './clips.controller.js';
import { ClipsService } from './clips.service.js';

@Module({
  imports: [JobsModule],
  controllers: [ClipsController],
  providers: [ClipsService],
})
export class ClipsModule {}
