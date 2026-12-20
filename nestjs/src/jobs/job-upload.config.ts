import { UnsupportedMediaTypeException } from '@nestjs/common';
import { randomUUID } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { extname, join } from 'node:path';
import multer from 'multer';
import { env } from '../config/env.js';
import {
  ALLOWED_VIDEO_EXTENSIONS,
  ALLOWED_VIDEO_MIME_PREFIX,
} from './job-file.constants.js';

/**
 * Multer options for `POST /api/jobs`.
 *
 * Files are written to a temporary directory first. `JobsService` moves the
 * accepted file into `data/jobs/<job-id>/source.<ext>` once the request has
 * been validated.
 */
export const jobUploadOptions = {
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
    fileSize: env.maxUploadMb * 1024 * 1024,
    files: 1,
  },
  fileFilter: (
    _request: unknown,
    file: Express.Multer.File,
    callback: (error: Error | null, acceptFile: boolean) => void,
  ) => {
    const extension = extname(file.originalname).toLowerCase();
    const mime = file.mimetype.toLowerCase().trim();
    const isVideoMime = mime.startsWith(ALLOWED_VIDEO_MIME_PREFIX);
    // Some clients (for example curl) send valid video files as generic
    // binary data instead of a `video/*` MIME type.
    const isGenericBinaryMime =
      mime === 'application/octet-stream' || mime === 'binary/octet-stream';

    if (
      !ALLOWED_VIDEO_EXTENSIONS.has(extension) ||
      !(isVideoMime || isGenericBinaryMime || mime === '')
    ) {
      callback(
        new UnsupportedMediaTypeException({
          code: 'UNSUPPORTED_MEDIA_TYPE',
          message:
            'Format video tidak didukung. Gunakan MP4, MOV, MKV, WEBM, atau M4V.',
        }),
        false,
      );
      return;
    }

    callback(null, true);
  },
};
