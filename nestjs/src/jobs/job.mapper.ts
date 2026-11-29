import type { Clip, Job } from '../generated/prisma/client.js';
import { env } from '../config/env.js';

export interface ClipResponse {
  id: string;
  order: number;
  title: string | null;
  reason: string | null;
  score: number;
  startSeconds: number;
  endSeconds: number;
  streamUrl: string;
  downloadUrl: string;
  createdAt: string;
}

export interface JobSummaryResponse {
  id: string;
  inputType: Job['inputType'];
  sourceUrl: string | null;
  title: string | null;
  thumbnailUrl: string | null;
  status: Job['status'];
  stage: Job['stage'];
  progress: number;
  durationSeconds: number | null;
  language: string | null;
  aspectRatio: string | null;
  errorMessage: string | null;
  createdAt: string;
  updatedAt: string;
  clipCount: number;
}

export interface JobDetailResponse extends Omit<
  JobSummaryResponse,
  'clipCount'
> {
  engine: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  clips: ClipResponse[];
}

function jobBaseUrl(jobId: string): string {
  return `/${env.apiPrefix}/jobs/${jobId}`;
}

function thumbnailUrl(job: Job): string | null {
  return job.thumbnailPath ? `${jobBaseUrl(job.id)}/thumbnail` : null;
}

export function toJobSummary(
  job: Job & { _count: { clips: number } },
): JobSummaryResponse {
  return {
    id: job.id,
    inputType: job.inputType,
    sourceUrl: job.sourceUrl,
    title: job.title,
    thumbnailUrl: thumbnailUrl(job),
    status: job.status,
    stage: job.stage,
    progress: job.progress,
    durationSeconds: job.durationSeconds,
    language: job.language,
    aspectRatio: job.aspectRatio,
    errorMessage: job.errorMessage,
    createdAt: job.createdAt.toISOString(),
    updatedAt: job.updatedAt.toISOString(),
    clipCount: job._count.clips,
  };
}

export function toClipResponse(clip: Clip): ClipResponse {
  const base = jobBaseUrl(clip.jobId);

  return {
    id: clip.id,
    order: clip.order,
    title: clip.title,
    reason: clip.reason,
    score: clip.score,
    startSeconds: clip.startSeconds,
    endSeconds: clip.endSeconds,
    streamUrl: `${base}/clips/${clip.id}/stream`,
    downloadUrl: `${base}/clips/${clip.id}/download`,
    createdAt: clip.createdAt.toISOString(),
  };
}

export function toJobDetail(job: Job & { clips: Clip[] }): JobDetailResponse {
  return {
    id: job.id,
    inputType: job.inputType,
    sourceUrl: job.sourceUrl,
    title: job.title,
    thumbnailUrl: thumbnailUrl(job),
    status: job.status,
    stage: job.stage,
    progress: job.progress,
    durationSeconds: job.durationSeconds,
    language: job.language,
    aspectRatio: job.aspectRatio,
    errorMessage: job.errorMessage,
    createdAt: job.createdAt.toISOString(),
    updatedAt: job.updatedAt.toISOString(),
    engine: job.engine,
    startedAt: job.startedAt?.toISOString() ?? null,
    finishedAt: job.finishedAt?.toISOString() ?? null,
    clips: job.clips.map(toClipResponse),
  };
}
