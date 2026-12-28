import type { Clip } from '../generated/prisma/client.js';
import { env } from '../config/env.js';

export interface ClipResponse {
  id: string;
  order: number;
  title: string | null;
  reason: string | null;
  caption: string | null;
  hashtags: string[];
  score: number;
  startSeconds: number;
  endSeconds: number;
  streamUrl: string;
  downloadUrl: string;
  createdAt: string;
}

export interface ClipDetailResponse extends ClipResponse {
  jobId: string;
}

export function jobBaseUrl(jobId: string): string {
  return `/${env.apiPrefix}/jobs/${jobId}`;
}

export function toClipResponse(clip: Clip): ClipResponse {
  const base = jobBaseUrl(clip.jobId);

  return {
    id: clip.id,
    order: clip.order,
    title: clip.title,
    reason: clip.reason,
    caption: clip.caption,
    hashtags: clip.hashtags,
    score: clip.score,
    startSeconds: clip.startSeconds,
    endSeconds: clip.endSeconds,
    streamUrl: `${base}/clips/${clip.id}/stream`,
    downloadUrl: `${base}/clips/${clip.id}/download`,
    createdAt: clip.createdAt.toISOString(),
  };
}

export function toClipDetail(clip: Clip): ClipDetailResponse {
  return {
    jobId: clip.jobId,
    ...toClipResponse(clip),
  };
}
