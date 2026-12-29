import {
  BadRequestException,
  UnsupportedMediaTypeException,
} from '@nestjs/common';
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import {
  CampaignAssetMissingError,
  CampaignFilesService,
} from './campaign-files.service.js';

const CAMPAIGN_ID = 'b1c2d3e4f5a6';
const PNG_BYTES = Buffer.from([
  0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00,
]);
const JPEG_BYTES = Buffer.from([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10]);
const WEBP_BYTES = Buffer.concat([
  Buffer.from('RIFF'),
  Buffer.from([0x24, 0x00, 0x00, 0x00]),
  Buffer.from('WEBP'),
  Buffer.from([0x56, 0x50, 0x38, 0x20]),
]);

describe('CampaignFilesService', () => {
  const originalDataDir = process.env.DATA_DIR;
  let dataDir: string;
  let service: CampaignFilesService;

  beforeEach(async () => {
    dataDir = await mkdtemp(join(tmpdir(), 'clipze-campaign-files-'));
    process.env.DATA_DIR = dataDir;
    service = new CampaignFilesService();
  });

  afterEach(async () => {
    if (originalDataDir === undefined) {
      delete process.env.DATA_DIR;
    } else {
      process.env.DATA_DIR = originalDataDir;
    }

    await rm(dataDir, { recursive: true, force: true });
  });

  async function writeTempFile(name: string, content: Buffer): Promise<string> {
    const directory = join(dataDir, 'tmp');
    await mkdir(directory, { recursive: true });
    const filePath = join(directory, name);
    await writeFile(filePath, content);
    return filePath;
  }

  describe('assertImageFile', () => {
    it.each([
      ['logo.png', PNG_BYTES, 'logo', '.png'],
      ['logo.JPG', JPEG_BYTES, 'logo', '.jpg'],
      ['poster.jpeg', JPEG_BYTES, 'poster', '.jpeg'],
      ['poster.webp', WEBP_BYTES, 'poster', '.webp'],
    ])('accepts %s', async (name, content, kind, expectedExtension) => {
      const filePath = await writeTempFile(name, content);

      await expect(
        service.assertImageFile(filePath, kind as 'logo' | 'poster'),
      ).resolves.toBe(expectedExtension);
    });

    it.each([
      ['fake-png.png', Buffer.from('not really a png'), 'logo'],
      ['empty.png', Buffer.alloc(0), 'logo'],
      ['image.gif', PNG_BYTES, 'logo'],
      ['mismatched.png', JPEG_BYTES, 'poster'],
      ['fake-webp.webp', Buffer.from('RIFF0000AVI '), 'poster'],
    ])('rejects %s with 415', async (name, content, kind) => {
      const filePath = await writeTempFile(name, content);

      await expect(
        service.assertImageFile(filePath, kind as 'logo' | 'poster'),
      ).rejects.toBeInstanceOf(UnsupportedMediaTypeException);
    });

    it('rejects a missing file with 415', async () => {
      await expect(
        service.assertImageFile(join(dataDir, 'tmp', 'missing.png'), 'logo'),
      ).rejects.toBeInstanceOf(UnsupportedMediaTypeException);
    });

    it('rejects a logo larger than 5 MB with 400 FILE_TOO_LARGE', async () => {
      const oversized = Buffer.concat([
        PNG_BYTES,
        Buffer.alloc(5 * 1024 * 1024),
      ]);
      const filePath = await writeTempFile('large.png', oversized);

      const error = await service
        .assertImageFile(filePath, 'logo')
        .catch((caught: unknown) => caught);

      expect(error).toBeInstanceOf(BadRequestException);
      expect((error as BadRequestException).getResponse()).toMatchObject({
        code: 'FILE_TOO_LARGE',
        message: 'Ukuran logo maksimal 5 MB.',
      });
    });

    it('accepts a poster larger than 5 MB up to 10 MB', async () => {
      const allowed = Buffer.concat([PNG_BYTES, Buffer.alloc(6 * 1024 * 1024)]);
      const filePath = await writeTempFile('large.png', allowed);

      await expect(service.assertImageFile(filePath, 'poster')).resolves.toBe(
        '.png',
      );
    });

    it('rejects a poster larger than 10 MB', async () => {
      const oversized = Buffer.concat([
        PNG_BYTES,
        Buffer.alloc(10 * 1024 * 1024),
      ]);
      const filePath = await writeTempFile('huge.png', oversized);

      await expect(service.assertImageFile(filePath, 'poster')).rejects.toThrow(
        'Ukuran poster maksimal 10 MB.',
      );
    });
  });

  describe('moveUploadedAsset', () => {
    it('moves a validated upload to the canonical asset name', async () => {
      await service.createCampaignDir(CAMPAIGN_ID);
      const tempPath = await writeTempFile('upload.png', PNG_BYTES);

      const fileName = await service.moveUploadedAsset(
        tempPath,
        CAMPAIGN_ID,
        'logo',
        '.png',
      );

      expect(fileName).toBe('logo.png');
      const target = join(service.campaignsDir, CAMPAIGN_ID, 'logo.png');
      await expect(readFile(target)).resolves.toEqual(PNG_BYTES);
    });
  });

  describe('resolveCampaignAsset', () => {
    it('resolves a plain file name inside the campaign directory', () => {
      expect(service.resolveCampaignAsset(CAMPAIGN_ID, 'logo.png')).toBe(
        join(service.campaignsDir, CAMPAIGN_ID, 'logo.png'),
      );
    });

    it.each([
      '',
      '.',
      '..',
      '../escape.png',
      'nested/logo.png',
      'nested\\logo.png',
    ])('rejects an unsafe file name: %j', (fileName) => {
      expect(() =>
        service.resolveCampaignAsset(CAMPAIGN_ID, fileName),
      ).toThrow();
    });
  });

  describe('copyAssetToJob', () => {
    it('copies the campaign asset into the job directory', async () => {
      const campaignDir = await service.createCampaignDir(CAMPAIGN_ID);
      await writeFile(join(campaignDir, 'logo.png'), PNG_BYTES);
      const jobDir = join(dataDir, 'jobs', 'a1b2c3d4e5f6');
      await mkdir(jobDir, { recursive: true });

      await service.copyAssetToJob(
        CAMPAIGN_ID,
        'logo.png',
        jobDir,
        'campaign-logo.png',
      );

      await expect(
        readFile(join(jobDir, 'campaign-logo.png')),
      ).resolves.toEqual(PNG_BYTES);
    });

    it('throws CampaignAssetMissingError when the source file is missing', async () => {
      const jobDir = join(dataDir, 'jobs', 'a1b2c3d4e5f6');
      await mkdir(jobDir, { recursive: true });

      await expect(
        service.copyAssetToJob(
          CAMPAIGN_ID,
          'logo.png',
          jobDir,
          'campaign-logo.png',
        ),
      ).rejects.toBeInstanceOf(CampaignAssetMissingError);
    });

    it('rejects unsafe destination names', async () => {
      const jobDir = join(dataDir, 'jobs', 'a1b2c3d4e5f6');
      await mkdir(jobDir, { recursive: true });

      await expect(
        service.copyAssetToJob(CAMPAIGN_ID, 'logo.png', jobDir, '../out.png'),
      ).rejects.toThrow();
    });
  });

  describe('deleteCampaignAsset', () => {
    it('deletes an existing file and ignores ENOENT', async () => {
      const campaignDir = await service.createCampaignDir(CAMPAIGN_ID);
      await writeFile(join(campaignDir, 'logo.png'), PNG_BYTES);

      await service.deleteCampaignAsset(CAMPAIGN_ID, 'logo.png');
      await expect(
        service.deleteCampaignAsset(CAMPAIGN_ID, 'logo.png'),
      ).resolves.toBeUndefined();
    });
  });

  describe('removeTempFile', () => {
    it('removes a temp file and ignores missing files', async () => {
      const tempPath = await writeTempFile('temp.png', PNG_BYTES);

      await service.removeTempFile(tempPath);
      await expect(service.removeTempFile(tempPath)).resolves.toBeUndefined();
    });
  });
});
