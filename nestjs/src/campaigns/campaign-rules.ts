import { BadRequestException } from '@nestjs/common';

export const MAX_CAMPAIGN_NAME_CHARS = 80;
export const MAX_CAMPAIGN_BRIEF_CHARS = 4000;
export const MIN_CAMPAIGN_DURATION_SECONDS = 5;
export const MAX_CAMPAIGN_DURATION_SECONDS = 180;
export const MAX_REQUIRED_HASHTAGS = 10;
export const MAX_REQUIRED_HASHTAG_CHARS = 30;
export const MAX_CAPTION_TEMPLATE_CHARS = 1000;
export const MAX_CTA_CHARS = 160;
export const HOOK_MAX_PERCENT_MIN = 10;
export const HOOK_MAX_PERCENT_MAX = 100;
export const MAX_CHECKLIST_ITEMS = 10;
export const MAX_CHECKLIST_ITEM_CHARS = 200;

export const CAMPAIGN_CAPTION_MODES = ['ai', 'template'] as const;
export const CAMPAIGN_CTA_TIMINGS = ['end', 'full'] as const;

export type CampaignCaptionModeValue = (typeof CAMPAIGN_CAPTION_MODES)[number];
export type CampaignCtaTimingValue = (typeof CAMPAIGN_CTA_TIMINGS)[number];

export const CAMPAIGN_MESSAGES = {
  nameRequired: 'Nama campaign wajib diisi.',
  nameTooLong: `Nama campaign maksimal ${MAX_CAMPAIGN_NAME_CHARS} karakter.`,
  briefRequired: 'Brief campaign wajib diisi.',
  briefTooLong: `Brief campaign maksimal ${MAX_CAMPAIGN_BRIEF_CHARS} karakter.`,
  durationRange: `Durasi campaign harus antara ${MIN_CAMPAIGN_DURATION_SECONDS} dan ${MAX_CAMPAIGN_DURATION_SECONDS} detik.`,
  durationOrder: 'Durasi minimum harus lebih kecil dari durasi maksimum.',
  hashtag:
    'Hashtag wajib maksimal 10 dan hanya boleh berisi huruf, angka, atau underscore (maks 30 karakter).',
  captionMode: 'Mode caption harus ai atau template.',
  captionTemplateRequired:
    'Template caption wajib diisi saat mode template dipilih.',
  captionTemplateTooLong: `Template caption maksimal ${MAX_CAPTION_TEMPLATE_CHARS} karakter.`,
  ctaInvalid: 'Teks CTA tidak valid.',
  ctaTooLong: `Teks CTA maksimal ${MAX_CTA_CHARS} karakter.`,
  ctaTiming: 'Waktu tampil CTA harus end atau full.',
  hookMaxPercent: `Batas hook harus antara ${HOOK_MAX_PERCENT_MIN} dan ${HOOK_MAX_PERCENT_MAX} persen.`,
  checklist: `Checklist posting maksimal ${MAX_CHECKLIST_ITEMS} item, masing-masing maksimal ${MAX_CHECKLIST_ITEM_CHARS} karakter.`,
} as const;

export interface CampaignValues {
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
}

export interface CampaignInput {
  name?: unknown;
  brief?: unknown;
  minDurationSeconds?: unknown;
  maxDurationSeconds?: unknown;
  requiredHashtags?: unknown;
  captionMode?: unknown;
  captionTemplate?: unknown;
  ctaText?: unknown;
  ctaTiming?: unknown;
  hookMaxPercent?: unknown;
  postingChecklist?: unknown;
}

export interface CampaignUpdateInput extends CampaignInput {
  removeLogo?: unknown;
  removePoster?: unknown;
}

function badRequest(message: string): BadRequestException {
  return new BadRequestException({ message });
}

function toInteger(value: unknown): number | null {
  if (typeof value === 'number') {
    return Number.isInteger(value) ? value : null;
  }

  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value);
    return Number.isInteger(parsed) ? parsed : null;
  }

  return null;
}

export function normalizeCampaignName(value: unknown): string {
  if (typeof value !== 'string') {
    throw badRequest(CAMPAIGN_MESSAGES.nameRequired);
  }

  const trimmed = value.trim();

  if (!trimmed) {
    throw badRequest(CAMPAIGN_MESSAGES.nameRequired);
  }

  if (trimmed.length > MAX_CAMPAIGN_NAME_CHARS) {
    throw badRequest(CAMPAIGN_MESSAGES.nameTooLong);
  }

  return trimmed;
}

export function normalizeCampaignBrief(value: unknown): string {
  if (typeof value !== 'string') {
    throw badRequest(CAMPAIGN_MESSAGES.briefRequired);
  }

  const trimmed = value.trim();

  if (!trimmed) {
    throw badRequest(CAMPAIGN_MESSAGES.briefRequired);
  }

  if (trimmed.length > MAX_CAMPAIGN_BRIEF_CHARS) {
    throw badRequest(CAMPAIGN_MESSAGES.briefTooLong);
  }

  return trimmed;
}

export function normalizeDurationRange(
  minValue: unknown,
  maxValue: unknown,
): { minDurationSeconds: number; maxDurationSeconds: number } {
  const min = toInteger(minValue);
  const max = toInteger(maxValue);

  if (
    min === null ||
    max === null ||
    min < MIN_CAMPAIGN_DURATION_SECONDS ||
    min > MAX_CAMPAIGN_DURATION_SECONDS ||
    max < MIN_CAMPAIGN_DURATION_SECONDS ||
    max > MAX_CAMPAIGN_DURATION_SECONDS
  ) {
    throw badRequest(CAMPAIGN_MESSAGES.durationRange);
  }

  if (min >= max) {
    throw badRequest(CAMPAIGN_MESSAGES.durationOrder);
  }

  return { minDurationSeconds: min, maxDurationSeconds: max };
}

const HASHTAG_BODY_PATTERN = /^[\p{L}\p{N}\p{M}_]{1,30}$/u;

export function normalizeRequiredHashtags(value: unknown): string[] {
  if (value === null || value === undefined) {
    return [];
  }

  if (!Array.isArray(value)) {
    throw badRequest(CAMPAIGN_MESSAGES.hashtag);
  }

  const result: string[] = [];
  const seen = new Set<string>();

  for (const raw of value) {
    if (typeof raw !== 'string') {
      throw badRequest(CAMPAIGN_MESSAGES.hashtag);
    }

    const body = raw.normalize('NFKC').trim().toLowerCase().replace(/^#+/, '');

    if (
      body.length > MAX_REQUIRED_HASHTAG_CHARS ||
      !HASHTAG_BODY_PATTERN.test(body)
    ) {
      throw badRequest(
        `Hashtag tidak valid: ${raw.trim() || '(kosong)'}. Gunakan huruf, angka, atau underscore maksimal ${MAX_REQUIRED_HASHTAG_CHARS} karakter setelah #.`,
      );
    }

    const tag = `#${body}`;

    if (seen.has(tag)) {
      continue;
    }

    seen.add(tag);
    result.push(tag);
  }

  if (result.length > MAX_REQUIRED_HASHTAGS) {
    throw badRequest(CAMPAIGN_MESSAGES.hashtag);
  }

  return result;
}

export function normalizeCaptionMode(value: unknown): CampaignCaptionModeValue {
  if (value === null || value === undefined) {
    return 'ai';
  }

  if (value === 'ai' || value === 'template') {
    return value;
  }

  throw badRequest(CAMPAIGN_MESSAGES.captionMode);
}

export function normalizeCaptionTemplate(
  value: unknown,
  captionMode: CampaignCaptionModeValue,
): string | null {
  if (captionMode === 'ai') {
    return null;
  }

  if (typeof value !== 'string') {
    throw badRequest(CAMPAIGN_MESSAGES.captionTemplateRequired);
  }

  const trimmed = value.trim();

  if (!trimmed) {
    throw badRequest(CAMPAIGN_MESSAGES.captionTemplateRequired);
  }

  if (trimmed.length > MAX_CAPTION_TEMPLATE_CHARS) {
    throw badRequest(CAMPAIGN_MESSAGES.captionTemplateTooLong);
  }

  return trimmed;
}

const CTA_FORBIDDEN_CHARS = /[\p{Cc}\p{Cf}\p{Cs}\p{So}\uFE0E\uFE0F\u20E3]/gu;

export function normalizeCtaText(value: unknown): string | null {
  if (value === null || value === undefined) {
    return null;
  }

  if (typeof value !== 'string') {
    throw badRequest(CAMPAIGN_MESSAGES.ctaInvalid);
  }

  const sanitized = value
    .replace(/[\r\n\t]+/g, ' ')
    .replace(CTA_FORBIDDEN_CHARS, '')
    .replace(/\s+/g, ' ')
    .trim();

  if (!sanitized) {
    return null;
  }

  if (sanitized.length > MAX_CTA_CHARS) {
    throw badRequest(CAMPAIGN_MESSAGES.ctaTooLong);
  }

  return sanitized;
}

export function normalizeCtaTiming(
  value: unknown,
  ctaText: string | null,
): CampaignCtaTimingValue {
  if (ctaText === null) {
    return 'end';
  }

  if (value === null || value === undefined) {
    return 'end';
  }

  if (value === 'end' || value === 'full') {
    return value;
  }

  throw badRequest(CAMPAIGN_MESSAGES.ctaTiming);
}

export function normalizeHookMaxPercent(value: unknown): number | null {
  if (value === null || value === undefined || value === '') {
    return null;
  }

  const parsed = toInteger(value);

  if (
    parsed === null ||
    parsed < HOOK_MAX_PERCENT_MIN ||
    parsed > HOOK_MAX_PERCENT_MAX
  ) {
    throw badRequest(CAMPAIGN_MESSAGES.hookMaxPercent);
  }

  return parsed;
}

export function normalizePostingChecklist(value: unknown): string[] {
  if (value === null || value === undefined) {
    return [];
  }

  if (!Array.isArray(value)) {
    throw badRequest(CAMPAIGN_MESSAGES.checklist);
  }

  const items: string[] = [];

  for (const raw of value) {
    if (typeof raw !== 'string') {
      throw badRequest(CAMPAIGN_MESSAGES.checklist);
    }

    const trimmed = raw.trim();

    if (!trimmed) {
      continue;
    }

    if (trimmed.length > MAX_CHECKLIST_ITEM_CHARS) {
      throw badRequest(CAMPAIGN_MESSAGES.checklist);
    }

    items.push(trimmed);
  }

  if (items.length > MAX_CHECKLIST_ITEMS) {
    throw badRequest(CAMPAIGN_MESSAGES.checklist);
  }

  return items;
}

export function buildCampaignValues(input: CampaignInput): CampaignValues {
  const name = normalizeCampaignName(input.name);
  const brief = normalizeCampaignBrief(input.brief);
  const { minDurationSeconds, maxDurationSeconds } = normalizeDurationRange(
    input.minDurationSeconds,
    input.maxDurationSeconds,
  );
  const requiredHashtags = normalizeRequiredHashtags(input.requiredHashtags);
  const captionMode = normalizeCaptionMode(input.captionMode);
  const captionTemplate = normalizeCaptionTemplate(
    input.captionTemplate,
    captionMode,
  );
  const ctaText = normalizeCtaText(input.ctaText);
  const ctaTiming = normalizeCtaTiming(input.ctaTiming, ctaText);
  const hookMaxPercent = normalizeHookMaxPercent(input.hookMaxPercent);
  const postingChecklist = normalizePostingChecklist(input.postingChecklist);

  return {
    name,
    brief,
    minDurationSeconds,
    maxDurationSeconds,
    requiredHashtags,
    captionMode,
    captionTemplate,
    ctaText,
    ctaTiming,
    hookMaxPercent,
    postingChecklist,
  };
}

export function mergeCampaignValues(
  existing: CampaignValues,
  patch: CampaignUpdateInput,
): CampaignValues {
  const name =
    patch.name !== undefined
      ? normalizeCampaignName(patch.name)
      : normalizeCampaignName(existing.name);
  const brief =
    patch.brief !== undefined
      ? normalizeCampaignBrief(patch.brief)
      : normalizeCampaignBrief(existing.brief);
  const { minDurationSeconds, maxDurationSeconds } = normalizeDurationRange(
    patch.minDurationSeconds !== undefined
      ? patch.minDurationSeconds
      : existing.minDurationSeconds,
    patch.maxDurationSeconds !== undefined
      ? patch.maxDurationSeconds
      : existing.maxDurationSeconds,
  );
  const requiredHashtags =
    patch.requiredHashtags !== undefined
      ? normalizeRequiredHashtags(patch.requiredHashtags)
      : [...existing.requiredHashtags];
  const captionMode =
    patch.captionMode !== undefined
      ? normalizeCaptionMode(patch.captionMode)
      : normalizeCaptionMode(existing.captionMode);
  const rawTemplate =
    patch.captionTemplate !== undefined
      ? patch.captionTemplate
      : existing.captionTemplate;
  const captionTemplate = normalizeCaptionTemplate(rawTemplate, captionMode);
  const ctaText =
    patch.ctaText !== undefined
      ? normalizeCtaText(patch.ctaText)
      : normalizeCtaText(existing.ctaText);
  const ctaTiming = normalizeCtaTiming(
    patch.ctaTiming !== undefined ? patch.ctaTiming : existing.ctaTiming,
    ctaText,
  );
  const hookMaxPercent =
    patch.hookMaxPercent !== undefined
      ? normalizeHookMaxPercent(patch.hookMaxPercent)
      : existing.hookMaxPercent;
  const postingChecklist =
    patch.postingChecklist !== undefined
      ? normalizePostingChecklist(patch.postingChecklist)
      : [...existing.postingChecklist];

  return {
    name,
    brief,
    minDurationSeconds,
    maxDurationSeconds,
    requiredHashtags,
    captionMode,
    captionTemplate,
    ctaText,
    ctaTiming,
    hookMaxPercent,
    postingChecklist,
  };
}
