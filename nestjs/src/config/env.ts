import { resolve } from 'node:path';

function readPositiveInt(name: string, fallback: number): number {
  const raw = process.env[name];

  if (!raw) {
    return fallback;
  }

  const value = Number.parseInt(raw, 10);

  return Number.isFinite(value) && value > 0 ? value : fallback;
}

export const env = {
  get apiPrefix(): string {
    return process.env.API_PREFIX?.trim() || 'api';
  },
  get port(): number {
    return readPositiveInt('PORT', 3000);
  },
  get maxUploadMb(): number {
    return readPositiveInt('MAX_UPLOAD_MB', 500);
  },
  get maxVideoMinutes(): number {
    return readPositiveInt('MAX_VIDEO_MINUTES', 60);
  },
  get dataDir(): string {
    return resolve(process.cwd(), process.env.DATA_DIR?.trim() || '../data');
  },
  get workerUrl(): string | undefined {
    return process.env.WORKER_URL?.trim() || undefined;
  },
  get workerDispatchTimeoutMs(): number {
    return readPositiveInt('WORKER_DISPATCH_TIMEOUT_MS', 15_000);
  },
  get workerJobTimeoutMs(): number {
    return readPositiveInt('WORKER_JOB_TIMEOUT_MS', 3_600_000);
  },
  get internalApiToken(): string | undefined {
    return process.env.INTERNAL_API_TOKEN?.trim() || undefined;
  },
  get corsOrigin(): string {
    return process.env.CORS_ORIGIN?.trim() || '*';
  },
};
