import { BadRequestException, Injectable, OnModuleInit } from '@nestjs/common';
import {
  copyFile,
  mkdir,
  open,
  rename,
  rm,
  stat,
  unlink,
} from 'node:fs/promises';
import { basename, extname, join } from 'node:path';
import { env } from '../config/env.js';
import {
  ALLOWED_IMAGE_EXTENSIONS,
  CAMPAIGN_ASSET_LABELS,
  CAMPAIGN_ASSET_MAX_BYTES,
  CAMPAIGN_ASSET_MAX_MB,
  CAMPAIGN_ID_PATTERN,
  imageSignatureMatches,
  unsupportedImageException,
  type CampaignAssetKind,
} from './campaign-file.constants.js';

export class CampaignAssetMissingError extends Error {
  constructor(
    readonly campaignId: string,
    readonly fileName: string,
  ) {
    super(`Aset campaign ${fileName} tidak ditemukan.`);
    this.name = 'CampaignAssetMissingError';
  }
}

async function readHeader(filePath: string, length: number): Promise<Buffer> {
  const handle = await open(filePath, 'r');

  try {
    const buffer = Buffer.alloc(length);
    const { bytesRead } = await handle.read(buffer, 0, length, 0);
    return buffer.subarray(0, bytesRead);
  } finally {
    await handle.close();
  }
}

@Injectable()
export class CampaignFilesService implements OnModuleInit {
  async onModuleInit(): Promise<void> {
    await mkdir(this.campaignsDir, { recursive: true });
    await mkdir(this.tempDir, { recursive: true });
  }

  get dataDir(): string {
    return env.dataDir;
  }

  get campaignsDir(): string {
    return join(this.dataDir, 'campaigns');
  }

  get tempDir(): string {
    return join(this.dataDir, 'tmp');
  }

  campaignDir(campaignId: string): string {
    if (!CAMPAIGN_ID_PATTERN.test(campaignId)) {
      throw new Error(`Campaign ID tidak valid: ${campaignId}`);
    }

    return join(this.campaignsDir, campaignId);
  }

  async createCampaignDir(campaignId: string): Promise<string> {
    const directory = this.campaignDir(campaignId);
    await mkdir(directory, { recursive: true });
    return directory;
  }

  async removeCampaignDir(campaignId: string): Promise<void> {
    await rm(this.campaignDir(campaignId), { recursive: true, force: true });
  }

  /**
   * Validates an uploaded image asset (extension, size limit, and magic bytes)
   * and returns its lowercase extension.
   */
  async assertImageFile(
    filePath: string,
    kind: CampaignAssetKind,
  ): Promise<string> {
    const extension = extname(filePath).toLowerCase();

    if (!ALLOWED_IMAGE_EXTENSIONS.has(extension)) {
      throw unsupportedImageException(kind);
    }

    let size: number;

    try {
      size = (await stat(filePath)).size;
    } catch {
      throw unsupportedImageException(kind);
    }

    if (size > CAMPAIGN_ASSET_MAX_BYTES[kind]) {
      throw new BadRequestException({
        code: 'FILE_TOO_LARGE',
        message: `Ukuran ${CAMPAIGN_ASSET_LABELS[kind]} maksimal ${CAMPAIGN_ASSET_MAX_MB[kind]} MB.`,
      });
    }

    if (size === 0) {
      throw unsupportedImageException(kind);
    }

    const header = await readHeader(filePath, 12);

    if (!imageSignatureMatches(header, extension)) {
      throw unsupportedImageException(kind);
    }

    return extension;
  }

  async moveUploadedAsset(
    tempPath: string,
    campaignId: string,
    kind: CampaignAssetKind,
    extension: string,
  ): Promise<string> {
    if (!ALLOWED_IMAGE_EXTENSIONS.has(extension)) {
      throw unsupportedImageException(kind);
    }

    const fileName = `${kind}${extension}`;
    const targetPath = join(this.campaignDir(campaignId), fileName);

    try {
      await rename(tempPath, targetPath);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'EXDEV') {
        throw error;
      }

      await copyFile(tempPath, targetPath);
      await unlink(tempPath).catch(() => undefined);
    }

    return fileName;
  }

  /** Resolves a plain file name inside a campaign directory. */
  resolveCampaignAsset(campaignId: string, fileName: string): string {
    const base = basename(fileName);

    if (
      !fileName ||
      base !== fileName ||
      base === '.' ||
      base === '..' ||
      base.includes('\\') ||
      base.includes('/')
    ) {
      throw new Error(`Nama file campaign tidak valid: ${fileName}`);
    }

    return join(this.campaignDir(campaignId), base);
  }

  async copyAssetToJob(
    campaignId: string,
    sourceFile: string,
    jobDirectory: string,
    destinationName: string,
  ): Promise<void> {
    const sourcePath = this.resolveCampaignAsset(campaignId, sourceFile);
    const destinationBase = basename(destinationName);

    if (!destinationName || destinationBase !== destinationName) {
      throw new Error(`Nama file tujuan tidak valid: ${destinationName}`);
    }

    const destinationPath = join(jobDirectory, destinationBase);

    try {
      await copyFile(sourcePath, destinationPath);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === 'ENOENT') {
        throw new CampaignAssetMissingError(campaignId, sourceFile);
      }

      throw error;
    }
  }

  async deleteCampaignAsset(
    campaignId: string,
    fileName: string,
  ): Promise<void> {
    const filePath = this.resolveCampaignAsset(campaignId, fileName);

    try {
      await unlink(filePath);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'ENOENT') {
        throw error;
      }
    }
  }

  async removeTempFile(filePath: string): Promise<void> {
    await unlink(filePath).catch(() => undefined);
  }
}
