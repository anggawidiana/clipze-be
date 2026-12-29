import { randomUUID } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { extname, join } from 'node:path';
import multer from 'multer';
import { env } from '../config/env.js';
import {
  IMAGE_MIME_TYPES_BY_EXTENSION,
  isGenericBinaryMime,
  MAX_CAMPAIGN_UPLOAD_BYTES,
  MAX_CAMPAIGN_UPLOAD_FILES,
  unsupportedImageException,
  type CampaignAssetKind,
} from './campaign-file.constants.js';

function assetKindFromField(fieldName: string): CampaignAssetKind {
  return fieldName === 'poster' ? 'poster' : 'logo';
}

/**
 * Multer options for campaign logo/poster uploads. Files are written to
 * `data/tmp` first and moved into `data/campaigns/<id>/` by the service after
 * validation. The generic 10 MB limit is used here; the stricter 5 MB logo
 * limit is enforced in the service after the request body is parsed.
 */
export const campaignUploadOptions = {
  storage: multer.diskStorage({
    destination: (_request, _file, callback) => {
      const directory = join(env.dataDir, 'tmp');
      mkdirSync(directory, { recursive: true });
      callback(null, directory);
    },
    filename: (_request, file, callback) => {
      callback(
        null,
        `${randomUUID()}${extname(file.originalname).toLowerCase()}`,
      );
    },
  }),
  limits: {
    fileSize: MAX_CAMPAIGN_UPLOAD_BYTES,
    files: MAX_CAMPAIGN_UPLOAD_FILES,
  },
  fileFilter: (
    _request: unknown,
    file: Express.Multer.File,
    callback: (error: Error | null, acceptFile: boolean) => void,
  ) => {
    const kind = assetKindFromField(file.fieldname);
    const extension = extname(file.originalname).toLowerCase();
    const mime = file.mimetype.toLowerCase().trim();
    const allowedMimes = IMAGE_MIME_TYPES_BY_EXTENSION[extension];

    if (
      !allowedMimes ||
      !(allowedMimes.includes(mime) || isGenericBinaryMime(mime))
    ) {
      callback(unsupportedImageException(kind), false);
      return;
    }

    callback(null, true);
  },
};
