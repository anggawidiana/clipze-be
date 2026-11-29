import { Module } from '@nestjs/common';
import { AppController } from './app.controller.js';
import { AppService } from './app.service.js';
import { ClipsModule } from './clips/clips.module.js';
import { JobsModule } from './jobs/jobs.module.js';
import { PrismaModule } from './prisma/prisma.module.js';

@Module({
  imports: [PrismaModule, JobsModule, ClipsModule],
  controllers: [AppController],
  providers: [AppService],
})
export class AppModule {}
