import {
  parseCampaignSnapshot,
  toJobCampaignResponse,
  type JobCampaignResponse,
} from '../campaigns/campaign-snapshot.js';
import type { Clip, Job } from '../generated/prisma/client.js';
import {
  jobBaseUrl,
  toClipResponse,
  type ClipResponse,
} from '../clips/clip.mapper.js';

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
  framingMode: Job['framingMode'];
  clipTemplate: Job['clipTemplate'];
  subtitlePreset: Job['subtitlePreset'];
  campaignId: string | null;
  campaignName: string | null;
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
  campaign: JobCampaignResponse | null;
  clips: ClipResponse[];
}

function thumbnailUrl(job: Job): string | null {
  return job.thumbnailPath ? `${jobBaseUrl(job.id)}/thumbnail` : null;
}

export function toJobSummary(
  job: Job & { _count: { clips: number } },
): JobSummaryResponse {
  const campaignSnapshot = parseCampaignSnapshot(job.campaignSnapshot);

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
    framingMode: job.framingMode,
    clipTemplate: job.clipTemplate,
    subtitlePreset: job.subtitlePreset,
    campaignId: job.campaignId,
    campaignName: campaignSnapshot?.name ?? null,
    errorMessage: job.errorMessage,
    createdAt: job.createdAt.toISOString(),
    updatedAt: job.updatedAt.toISOString(),
    clipCount: job._count.clips,
  };
}

export function toJobDetail(job: Job & { clips: Clip[] }): JobDetailResponse {
  const campaignSnapshot = parseCampaignSnapshot(job.campaignSnapshot);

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
    framingMode: job.framingMode,
    clipTemplate: job.clipTemplate,
    subtitlePreset: job.subtitlePreset,
    campaignId: job.campaignId,
    campaignName: campaignSnapshot?.name ?? null,
    errorMessage: job.errorMessage,
    createdAt: job.createdAt.toISOString(),
    updatedAt: job.updatedAt.toISOString(),
    engine: job.engine,
    startedAt: job.startedAt?.toISOString() ?? null,
    finishedAt: job.finishedAt?.toISOString() ?? null,
    campaign: toJobCampaignResponse(job.campaignId, campaignSnapshot),
    clips: job.clips.map(toClipResponse),
  };
}
