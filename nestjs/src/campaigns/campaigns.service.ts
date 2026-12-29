import {
  Injectable,
  InternalServerErrorException,
  Logger,
  NotFoundException,
} from '@nestjs/common';
import { randomBytes } from 'node:crypto';
import { stat } from 'node:fs/promises';
import { extname } from 'node:path';
import { ApiResult } from '../common/api-result.js';
import type { Campaign } from '../generated/prisma/client.js';
import { PrismaService } from '../prisma/prisma.service.js';
import {
  CAMPAIGN_ID_PATTERN,
  IMAGE_CONTENT_TYPES,
  type CampaignAssetKind,
} from './campaign-file.constants.js';
import {
  buildCampaignValues,
  mergeCampaignValues,
  type CampaignValues,
} from './campaign-rules.js';
import {
  toCampaignResponse,
  type CampaignResponse,
} from './campaign.mapper.js';
import { CampaignFilesService } from './campaign-files.service.js';
import type { CreateCampaignDto } from './dto/create-campaign.dto.js';
import type { UpdateCampaignDto } from './dto/update-campaign.dto.js';

const MAX_ID_ATTEMPTS = 5;

export interface CampaignUploadedFiles {
  logo?: Express.Multer.File[];
  poster?: Express.Multer.File[];
}

export interface CampaignAssetResponse {
  filePath: string;
  fileName: string;
  size: number;
  contentType: string;
}

function firstFile(
  files: Express.Multer.File[] | undefined,
): Express.Multer.File | undefined {
  return files && files.length > 0 ? files[0] : undefined;
}

function campaignValues(campaign: Campaign): CampaignValues {
  return {
    name: campaign.name,
    brief: campaign.brief,
    minDurationSeconds: campaign.minDurationSeconds,
    maxDurationSeconds: campaign.maxDurationSeconds,
    requiredHashtags: [...campaign.requiredHashtags],
    captionMode: campaign.captionMode,
    captionTemplate: campaign.captionTemplate,
    ctaText: campaign.ctaText,
    ctaTiming: campaign.ctaTiming,
    hookMaxPercent: campaign.hookMaxPercent,
    postingChecklist: [...campaign.postingChecklist],
  };
}

@Injectable()
export class CampaignsService {
  private readonly logger = new Logger(CampaignsService.name);

  constructor(
    private readonly prisma: PrismaService,
    private readonly files: CampaignFilesService,
  ) {}

  async list(): Promise<ApiResult<CampaignResponse[]>> {
    const campaigns = await this.prisma.campaign.findMany({
      orderBy: { updatedAt: 'desc' },
    });

    return new ApiResult(campaigns.map(toCampaignResponse));
  }

  async findOne(id: string): Promise<ApiResult<CampaignResponse>> {
    const campaign = await this.loadCampaign(id);

    return new ApiResult(toCampaignResponse(campaign));
  }

  async create(
    dto: CreateCampaignDto,
    files?: CampaignUploadedFiles,
  ): Promise<ApiResult<CampaignResponse>> {
    const logoUpload = firstFile(files?.logo);
    const posterUpload = firstFile(files?.poster);

    try {
      const values = buildCampaignValues(dto);
      const logoExtension = logoUpload
        ? await this.files.assertImageFile(logoUpload.path, 'logo')
        : null;
      const posterExtension = posterUpload
        ? await this.files.assertImageFile(posterUpload.path, 'poster')
        : null;

      const campaignId = await this.generateCampaignId();
      await this.files.createCampaignDir(campaignId);

      try {
        const logoFile =
          logoUpload && logoExtension
            ? await this.files.moveUploadedAsset(
                logoUpload.path,
                campaignId,
                'logo',
                logoExtension,
              )
            : null;
        const posterFile =
          posterUpload && posterExtension
            ? await this.files.moveUploadedAsset(
                posterUpload.path,
                campaignId,
                'poster',
                posterExtension,
              )
            : null;

        const campaign = await this.prisma.campaign.create({
          data: {
            id: campaignId,
            ...values,
            logoFile,
            posterFile,
          },
        });

        return new ApiResult(toCampaignResponse(campaign));
      } catch (error) {
        await this.files.removeCampaignDir(campaignId).catch(() => undefined);
        throw error;
      }
    } finally {
      if (logoUpload) {
        await this.files.removeTempFile(logoUpload.path);
      }

      if (posterUpload) {
        await this.files.removeTempFile(posterUpload.path);
      }
    }
  }

  async update(
    id: string,
    dto: UpdateCampaignDto,
    files?: CampaignUploadedFiles,
  ): Promise<ApiResult<CampaignResponse>> {
    const logoUpload = firstFile(files?.logo);
    const posterUpload = firstFile(files?.poster);

    try {
      const existing = await this.loadCampaign(id);
      const values = mergeCampaignValues(campaignValues(existing), dto);
      const logoExtension = logoUpload
        ? await this.files.assertImageFile(logoUpload.path, 'logo')
        : null;
      const posterExtension = posterUpload
        ? await this.files.assertImageFile(posterUpload.path, 'poster')
        : null;

      const moved: Array<{
        kind: CampaignAssetKind;
        fileName: string;
        previousFileName: string | null;
      }> = [];

      try {
        let logoFile = existing.logoFile;
        let posterFile = existing.posterFile;

        if (logoUpload && logoExtension) {
          const fileName = await this.files.moveUploadedAsset(
            logoUpload.path,
            id,
            'logo',
            logoExtension,
          );
          moved.push({
            kind: 'logo',
            fileName,
            previousFileName: existing.logoFile,
          });
          logoFile = fileName;
        } else if (dto.removeLogo === true) {
          logoFile = null;
        }

        if (posterUpload && posterExtension) {
          const fileName = await this.files.moveUploadedAsset(
            posterUpload.path,
            id,
            'poster',
            posterExtension,
          );
          moved.push({
            kind: 'poster',
            fileName,
            previousFileName: existing.posterFile,
          });
          posterFile = fileName;
        } else if (dto.removePoster === true) {
          posterFile = null;
        }

        const staleFiles: string[] = [];

        if (existing.logoFile && existing.logoFile !== logoFile) {
          staleFiles.push(existing.logoFile);
        }

        if (existing.posterFile && existing.posterFile !== posterFile) {
          staleFiles.push(existing.posterFile);
        }

        const campaign = await this.prisma.campaign.update({
          where: { id },
          data: {
            ...values,
            logoFile,
            posterFile,
          },
        });

        for (const staleFile of staleFiles) {
          await this.files.deleteCampaignAsset(id, staleFile).catch((error) => {
            this.logger.warn(
              `Gagal menghapus aset campaign lama ${staleFile}: ${
                error instanceof Error ? error.message : String(error)
              }`,
            );
          });
        }

        return new ApiResult(toCampaignResponse(campaign));
      } catch (error) {
        for (const item of moved) {
          if (item.fileName !== item.previousFileName) {
            await this.files
              .deleteCampaignAsset(id, item.fileName)
              .catch(() => undefined);
          }
        }

        throw error;
      }
    } finally {
      if (logoUpload) {
        await this.files.removeTempFile(logoUpload.path);
      }

      if (posterUpload) {
        await this.files.removeTempFile(posterUpload.path);
      }
    }
  }

  /**
   * Deletes a Campaign with its asset directory. Existing Jobs keep their
   * snapshot and copied assets; the live `Job.campaignId` becomes `null` via
   * the `ON DELETE SET NULL` foreign key.
   */
  async remove(id: string): Promise<ApiResult<{ id: string }>> {
    await this.loadCampaign(id);

    try {
      await this.files.removeCampaignDir(id);
    } catch (error) {
      this.logger.error(
        `Gagal menghapus direktori Campaign ${id}.`,
        error instanceof Error ? error.stack : String(error),
      );

      throw new InternalServerErrorException({
        code: 'CAMPAIGN_DELETE_FAILED',
        message: 'Campaign gagal dihapus. Silakan coba lagi.',
      });
    }

    await this.prisma.campaign.deleteMany({ where: { id } });

    return new ApiResult({ id });
  }

  async findAsset(
    id: string,
    kind: CampaignAssetKind,
  ): Promise<CampaignAssetResponse> {
    if (!CAMPAIGN_ID_PATTERN.test(id)) {
      throw this.assetNotFound(kind);
    }

    const campaign = await this.prisma.campaign.findUnique({
      where: { id },
      select: { logoFile: true, posterFile: true },
    });
    const fileName = campaign
      ? kind === 'logo'
        ? campaign.logoFile
        : campaign.posterFile
      : null;

    if (!fileName) {
      throw this.assetNotFound(kind);
    }

    const filePath = this.files.resolveCampaignAsset(id, fileName);

    try {
      const fileSize = (await stat(filePath)).size;

      return {
        filePath,
        fileName,
        size: fileSize,
        contentType:
          IMAGE_CONTENT_TYPES[extname(fileName).toLowerCase()] ??
          'application/octet-stream',
      };
    } catch {
      throw this.assetNotFound(kind);
    }
  }

  private async loadCampaign(id: string): Promise<Campaign> {
    if (!CAMPAIGN_ID_PATTERN.test(id)) {
      throw this.campaignNotFound();
    }

    const campaign = await this.prisma.campaign.findUnique({
      where: { id },
    });

    if (!campaign) {
      throw this.campaignNotFound();
    }

    return campaign;
  }

  private async generateCampaignId(): Promise<string> {
    for (let attempt = 0; attempt < MAX_ID_ATTEMPTS; attempt += 1) {
      const id = randomBytes(6).toString('hex');
      const existing = await this.prisma.campaign.findUnique({
        where: { id },
        select: { id: true },
      });

      if (!existing) {
        return id;
      }
    }

    throw new Error('Gagal membuat ID Campaign yang unik.');
  }

  private campaignNotFound(): NotFoundException {
    return new NotFoundException({
      code: 'CAMPAIGN_NOT_FOUND',
      message: 'Campaign tidak ditemukan.',
    });
  }

  private assetNotFound(kind: CampaignAssetKind): NotFoundException {
    return new NotFoundException({
      code: 'FILE_NOT_FOUND',
      message:
        kind === 'logo'
          ? 'Logo campaign tidak ditemukan.'
          : 'Poster campaign tidak ditemukan.',
    });
  }
}
