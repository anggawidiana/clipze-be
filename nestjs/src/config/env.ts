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
  get dataDir(): string {
    return resolve(process.cwd(), process.env.DATA_DIR?.trim() || '../data');
  },
  get workerUrl(): string | undefined {
    return process.env.WORKER_URL?.trim() || undefined;
  },
  get corsOrigin(): string {
    return process.env.CORS_ORIGIN?.trim() || '*';
  },
};
