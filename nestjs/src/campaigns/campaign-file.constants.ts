import { UnsupportedMediaTypeException } from '@nestjs/common';
import { JOB_ID_PATTERN } from '../jobs/job-file.constants.js';

export const CAMPAIGN_ID_PATTERN = JOB_ID_PATTERN;

export type CampaignAssetKind = 'logo' | 'poster';

export const CAMPAIGN_ASSET_KINDS: CampaignAssetKind[] = ['logo', 'poster'];

export const ALLOWED_IMAGE_EXTENSIONS = new Set([
  '.png',
  '.jpg',
  '.jpeg',
  '.webp',
]);

export const IMAGE_CONTENT_TYPES: Record<string, string> = {
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.webp': 'image/webp',
};

export const IMAGE_MIME_TYPES_BY_EXTENSION: Record<string, string[]> = {
  '.png': ['image/png'],
  '.jpg': ['image/jpeg', 'image/jpg'],
  '.jpeg': ['image/jpeg', 'image/jpg'],
  '.webp': ['image/webp'],
};

export const LOGO_MAX_BYTES = 5 * 1024 * 1024;
export const POSTER_MAX_BYTES = 10 * 1024 * 1024;

export const CAMPAIGN_ASSET_MAX_BYTES: Record<CampaignAssetKind, number> = {
  logo: LOGO_MAX_BYTES,
  poster: POSTER_MAX_BYTES,
};

export const CAMPAIGN_ASSET_MAX_MB: Record<CampaignAssetKind, number> = {
  logo: 5,
  poster: 10,
};

export const CAMPAIGN_ASSET_LABELS: Record<CampaignAssetKind, string> = {
  logo: 'logo',
  poster: 'poster',
};

/** Multer per-file limit; the stricter 5 MB logo limit is checked in the service. */
export const MAX_CAMPAIGN_UPLOAD_BYTES = POSTER_MAX_BYTES;
export const MAX_CAMPAIGN_UPLOAD_FILES = 2;

export function unsupportedImageException(
  kind: CampaignAssetKind,
): UnsupportedMediaTypeException {
  return new UnsupportedMediaTypeException({
    code: 'UNSUPPORTED_MEDIA_TYPE',
    message: `Format ${CAMPAIGN_ASSET_LABELS[kind]} tidak didukung. Gunakan PNG, JPG, atau WebP.`,
  });
}

function startsWithSignature(header: Buffer, signature: number[]): boolean {
  if (header.length < signature.length) {
    return false;
  }

  return signature.every((byte, index) => header[index] === byte);
}

/** Checks the magic bytes against the file extension family. */
export function imageSignatureMatches(
  header: Buffer,
  extension: string,
): boolean {
  switch (extension) {
    case '.png':
      return startsWithSignature(header, [0x89, 0x50, 0x4e, 0x47]);
    case '.jpg':
    case '.jpeg':
      return startsWithSignature(header, [0xff, 0xd8, 0xff]);
    case '.webp':
      return (
        header.length >= 12 &&
        header.subarray(0, 4).toString('ascii') === 'RIFF' &&
        header.subarray(8, 12).toString('ascii') === 'WEBP'
      );
    default:
      return false;
  }
}

export function isGenericBinaryMime(mime: string): boolean {
  return (
    mime === '' ||
    mime === 'application/octet-stream' ||
    mime === 'binary/octet-stream'
  );
}
