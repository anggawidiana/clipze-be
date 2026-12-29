import { env } from '../config/env.js';
import type { Campaign } from '../generated/prisma/client.js';
import type {
  CampaignCaptionModeValue,
  CampaignCtaTimingValue,
} from './campaign-rules.js';

export interface CampaignResponse {
  id: string;
  name: string;
  brief: string;
  minDurationSeconds: number;
  maxDurationSeconds: number;
  requiredHashtags: string[];
  captionMode: CampaignCaptionModeValue;
  captionTemplate: string | null;
  ctaText: string | null;
  ctaTiming: CampaignCtaTimingValue;
  logoUrl: string | null;
  posterUrl: string | null;
  hookMaxPercent: number | null;
  postingChecklist: string[];
  createdAt: string;
  updatedAt: string;
}

export function campaignBaseUrl(campaignId: string): string {
  return `/${env.apiPrefix}/campaigns/${campaignId}`;
}

export function toCampaignResponse(campaign: Campaign): CampaignResponse {
  const base = campaignBaseUrl(campaign.id);

  return {
    id: campaign.id,
    name: campaign.name,
    brief: campaign.brief,
    minDurationSeconds: campaign.minDurationSeconds,
    maxDurationSeconds: campaign.maxDurationSeconds,
    requiredHashtags: [...campaign.requiredHashtags],
    captionMode: campaign.captionMode,
    captionTemplate: campaign.captionTemplate,
    ctaText: campaign.ctaText,
    ctaTiming: campaign.ctaTiming,
    logoUrl: campaign.logoFile ? `${base}/logo` : null,
    posterUrl: campaign.posterFile ? `${base}/poster` : null,
    hookMaxPercent: campaign.hookMaxPercent,
    postingChecklist: [...campaign.postingChecklist],
    createdAt: campaign.createdAt.toISOString(),
    updatedAt: campaign.updatedAt.toISOString(),
  };
}
