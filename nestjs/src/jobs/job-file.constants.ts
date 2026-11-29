export const JOB_ID_PATTERN = /^[a-f0-9]{12}$/;

export const ALLOWED_VIDEO_EXTENSIONS = new Set([
  '.mp4',
  '.mov',
  '.mkv',
  '.webm',
  '.m4v',
]);

export const ALLOWED_VIDEO_MIME_PREFIX = 'video/';

export const VIDEO_CONTENT_TYPE = 'video/mp4';

export const THUMBNAIL_CONTENT_TYPES: Record<string, string> = {
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.webp': 'image/webp',
};
