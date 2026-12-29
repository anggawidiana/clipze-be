import {
  Body,
  Controller,
  Delete,
  Get,
  HttpCode,
  Param,
  Patch,
  Post,
  Res,
  StreamableFile,
  UploadedFiles,
  UseInterceptors,
} from '@nestjs/common';
import { FileFieldsInterceptor } from '@nestjs/platform-express';
import type { Response } from 'express';
import { createReadStream } from 'node:fs';
import { ApiResult } from '../common/api-result.js';
import { SkipResponseWrap } from '../common/decorators/skip-response-wrap.decorator.js';
import type { CampaignAssetKind } from './campaign-file.constants.js';
import type { CampaignResponse } from './campaign.mapper.js';
import { CampaignAssetCleanupInterceptor } from './campaign-asset-cleanup.interceptor.js';
import { campaignUploadOptions } from './campaign-upload.config.js';
import {
  CampaignsService,
  type CampaignUploadedFiles,
} from './campaigns.service.js';
import { CreateCampaignDto } from './dto/create-campaign.dto.js';
import { UpdateCampaignDto } from './dto/update-campaign.dto.js';

const campaignAssetUpload = FileFieldsInterceptor(
  [
    { name: 'logo', maxCount: 1 },
    { name: 'poster', maxCount: 1 },
  ],
  campaignUploadOptions,
);

@Controller('campaigns')
export class CampaignsController {
  constructor(private readonly campaigns: CampaignsService) {}

  @Get()
  list(): Promise<ApiResult<CampaignResponse[]>> {
    return this.campaigns.list();
  }

  @Get(':id')
  findOne(@Param('id') id: string): Promise<ApiResult<CampaignResponse>> {
    return this.campaigns.findOne(id);
  }

  @Post()
  @UseInterceptors(CampaignAssetCleanupInterceptor, campaignAssetUpload)
  create(
    @Body() dto: CreateCampaignDto,
    @UploadedFiles() files?: CampaignUploadedFiles,
  ): Promise<ApiResult<CampaignResponse>> {
    return this.campaigns.create(dto, files);
  }

  @Patch(':id')
  @UseInterceptors(CampaignAssetCleanupInterceptor, campaignAssetUpload)
  update(
    @Param('id') id: string,
    @Body() dto: UpdateCampaignDto,
    @UploadedFiles() files?: CampaignUploadedFiles,
  ): Promise<ApiResult<CampaignResponse>> {
    return this.campaigns.update(id, dto, files);
  }

  @Delete(':id')
  @HttpCode(200)
  remove(@Param('id') id: string): Promise<ApiResult<{ id: string }>> {
    return this.campaigns.remove(id);
  }

  @Get(':id/logo')
  @SkipResponseWrap()
  logo(
    @Param('id') id: string,
    @Res({ passthrough: true }) response: Response,
  ): Promise<StreamableFile> {
    return this.asset(id, 'logo', response);
  }

  @Get(':id/poster')
  @SkipResponseWrap()
  poster(
    @Param('id') id: string,
    @Res({ passthrough: true }) response: Response,
  ): Promise<StreamableFile> {
    return this.asset(id, 'poster', response);
  }

  private async asset(
    id: string,
    kind: CampaignAssetKind,
    response: Response,
  ): Promise<StreamableFile> {
    const asset = await this.campaigns.findAsset(id, kind);

    response.setHeader('Content-Type', asset.contentType);
    response.setHeader('Content-Length', asset.size);
    response.setHeader('Cache-Control', 'no-store');

    return new StreamableFile(createReadStream(asset.filePath));
  }
}
