import { Module } from '@nestjs/common';
import { PrismaModule } from '../prisma/prisma.module.js';
import { CampaignAssetCleanupInterceptor } from './campaign-asset-cleanup.interceptor.js';
import { CampaignFilesService } from './campaign-files.service.js';
import { CampaignsController } from './campaigns.controller.js';
import { CampaignsService } from './campaigns.service.js';

@Module({
  imports: [PrismaModule],
  controllers: [CampaignsController],
  providers: [
    CampaignsService,
    CampaignFilesService,
    CampaignAssetCleanupInterceptor,
  ],
  exports: [CampaignsService, CampaignFilesService],
})
export class CampaignsModule {}
