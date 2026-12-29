import type { Campaign } from '../generated/prisma/client.js';
import {
  MAX_CAMPAIGN_DURATION_SECONDS,
  MIN_CAMPAIGN_DURATION_SECONDS,
  type CampaignCaptionModeValue,
  type CampaignCtaTimingValue,
} from './campaign-rules.js';

export const CAMPAIGN_SNAPSHOT_VERSION = 1;

export interface CampaignSnapshot {
  version: typeof CAMPAIGN_SNAPSHOT_VERSION;
  campaignId: string;
  name: string;
  brief: string;
  minDurationSeconds: number;
  maxDurationSeconds: number;
  requiredHashtags: string[];
  captionMode: CampaignCaptionModeValue;
  captionTemplate: string | null;
  ctaText: string | null;
  ctaTiming: CampaignCtaTimingValue;
  hookMaxPercent: number | null;
  postingChecklist: string[];
  logoFile: string | null;
  posterFile: string | null;
}

export interface CampaignSnapshotAssets {
  logoFile: string | null;
  posterFile: string | null;
}

export interface JobCampaignResponse {
  id: string | null;
  name: string;
  minDurationSeconds: number;
  maxDurationSeconds: number;
  requiredHashtags: string[];
  captionMode: CampaignCaptionModeValue;
  ctaText: string | null;
  ctaTiming: CampaignCtaTimingValue;
  hasLogo: boolean;
  hasPoster: boolean;
  hookMaxPercent: number | null;
  postingChecklist: string[];
}

export interface WorkerCampaignPayload {
  name: string;
  brief: string;
  minDurationSeconds: number;
  maxDurationSeconds: number;
  requiredHashtags: string[];
  captionMode: CampaignCaptionModeValue;
  captionTemplate: string | null;
  ctaText: string | null;
  ctaTiming: CampaignCtaTimingValue;
  hookMaxPercent: number | null;
  logoFile: string | null;
  posterFile: string | null;
}

type SnapshotSource = Pick<
  Campaign,
  | 'id'
  | 'name'
  | 'brief'
  | 'minDurationSeconds'
  | 'maxDurationSeconds'
  | 'requiredHashtags'
  | 'captionMode'
  | 'captionTemplate'
  | 'ctaText'
  | 'ctaTiming'
  | 'hookMaxPercent'
  | 'postingChecklist'
>;

export function buildCampaignSnapshot(
  campaign: SnapshotSource,
  assets: CampaignSnapshotAssets,
): CampaignSnapshot {
  return {
    version: CAMPAIGN_SNAPSHOT_VERSION,
    campaignId: campaign.id,
    name: campaign.name,
    brief: campaign.brief,
    minDurationSeconds: campaign.minDurationSeconds,
    maxDurationSeconds: campaign.maxDurationSeconds,
    requiredHashtags: [...campaign.requiredHashtags],
    captionMode: campaign.captionMode,
    captionTemplate: campaign.captionTemplate,
    ctaText: campaign.ctaText,
    ctaTiming: campaign.ctaTiming,
    hookMaxPercent: campaign.hookMaxPercent,
    postingChecklist: [...campaign.postingChecklist],
    logoFile: assets.logoFile,
    posterFile: assets.posterFile,
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isPlainFileName(value: unknown): value is string {
  return (
    typeof value === 'string' &&
    value.length > 0 &&
    value.length <= 255 &&
    value !== '.' &&
    value !== '..' &&
    !value.includes('/') &&
    !value.includes('\\') &&
    !value.includes('\0')
  );
}

function readStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) {
    return [];
  }

  return value.filter((item): item is string => typeof item === 'string');
}

function isDuration(value: unknown): value is number {
  return (
    typeof value === 'number' &&
    Number.isInteger(value) &&
    value >= MIN_CAMPAIGN_DURATION_SECONDS &&
    value <= MAX_CAMPAIGN_DURATION_SECONDS
  );
}

/**
 * Defensively parses the JSON snapshot stored on a Job. Optional fields fall
 * back to safe defaults; an unusable core shape yields `null`.
 */
export function parseCampaignSnapshot(value: unknown): CampaignSnapshot | null {
  if (!isRecord(value)) {
    return null;
  }

  if (
    value.version !== undefined &&
    value.version !== CAMPAIGN_SNAPSHOT_VERSION
  ) {
    return null;
  }

  const name = value.name;
  const minDurationSeconds = value.minDurationSeconds;
  const maxDurationSeconds = value.maxDurationSeconds;

  if (
    typeof name !== 'string' ||
    name.trim() === '' ||
    !isDuration(minDurationSeconds) ||
    !isDuration(maxDurationSeconds) ||
    minDurationSeconds >= maxDurationSeconds
  ) {
    return null;
  }

  const rawTemplate =
    typeof value.captionTemplate === 'string' &&
    value.captionTemplate.trim() !== ''
      ? value.captionTemplate
      : null;
  const captionMode: CampaignCaptionModeValue =
    value.captionMode === 'template' && rawTemplate !== null
      ? 'template'
      : 'ai';
  const captionTemplate = captionMode === 'template' ? rawTemplate : null;
  const ctaText =
    typeof value.ctaText === 'string' && value.ctaText.trim() !== ''
      ? value.ctaText
      : null;
  const ctaTiming: CampaignCtaTimingValue =
    ctaText !== null && value.ctaTiming === 'full' ? 'full' : 'end';
  const hookMaxPercent =
    typeof value.hookMaxPercent === 'number' &&
    Number.isInteger(value.hookMaxPercent) &&
    value.hookMaxPercent >= 10 &&
    value.hookMaxPercent <= 100
      ? value.hookMaxPercent
      : null;

  return {
    version: CAMPAIGN_SNAPSHOT_VERSION,
    campaignId: typeof value.campaignId === 'string' ? value.campaignId : '',
    name,
    brief: typeof value.brief === 'string' ? value.brief : '',
    minDurationSeconds,
    maxDurationSeconds,
    requiredHashtags: readStringArray(value.requiredHashtags),
    captionMode,
    captionTemplate,
    ctaText,
    ctaTiming,
    hookMaxPercent,
    postingChecklist: readStringArray(value.postingChecklist),
    logoFile: isPlainFileName(value.logoFile) ? value.logoFile : null,
    posterFile: isPlainFileName(value.posterFile) ? value.posterFile : null,
  };
}

export function toJobCampaignResponse(
  campaignId: string | null,
  snapshot: CampaignSnapshot | null,
): JobCampaignResponse | null {
  if (!snapshot) {
    return null;
  }

  return {
    id: campaignId,
    name: snapshot.name,
    minDurationSeconds: snapshot.minDurationSeconds,
    maxDurationSeconds: snapshot.maxDurationSeconds,
    requiredHashtags: [...snapshot.requiredHashtags],
    captionMode: snapshot.captionMode,
    ctaText: snapshot.ctaText,
    ctaTiming: snapshot.ctaTiming,
    hasLogo: snapshot.logoFile !== null,
    hasPoster: snapshot.posterFile !== null,
    hookMaxPercent: snapshot.hookMaxPercent,
    postingChecklist: [...snapshot.postingChecklist],
  };
}

export function toWorkerCampaignPayload(
  snapshot: CampaignSnapshot,
): WorkerCampaignPayload {
  return {
    name: snapshot.name,
    brief: snapshot.brief,
    minDurationSeconds: snapshot.minDurationSeconds,
    maxDurationSeconds: snapshot.maxDurationSeconds,
    requiredHashtags: [...snapshot.requiredHashtags],
    captionMode: snapshot.captionMode,
    captionTemplate: snapshot.captionTemplate,
    ctaText: snapshot.ctaText,
    ctaTiming: snapshot.ctaTiming,
    hookMaxPercent: snapshot.hookMaxPercent,
    logoFile: snapshot.logoFile,
    posterFile: snapshot.posterFile,
  };
}
