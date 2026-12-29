import { Transform } from 'class-transformer';
import {
  IsArray,
  IsIn,
  IsInt,
  IsNotEmpty,
  IsOptional,
  IsString,
  Max,
  MaxLength,
  Min,
} from 'class-validator';
import {
  CAMPAIGN_CAPTION_MODES,
  CAMPAIGN_CTA_TIMINGS,
  CAMPAIGN_MESSAGES,
  HOOK_MAX_PERCENT_MAX,
  HOOK_MAX_PERCENT_MIN,
  MAX_CAMPAIGN_BRIEF_CHARS,
  MAX_CAMPAIGN_DURATION_SECONDS,
  MAX_CAMPAIGN_NAME_CHARS,
  MAX_CAPTION_TEMPLATE_CHARS,
  MAX_CTA_CHARS,
  MIN_CAMPAIGN_DURATION_SECONDS,
  type CampaignCaptionModeValue,
  type CampaignCtaTimingValue,
} from '../campaign-rules.js';
import {
  parseJsonArray,
  parseNullableInt,
  parseNullableString,
  trimString,
} from './campaign-transforms.js';

export class CreateCampaignDto {
  @Transform(({ value }) => trimString(value))
  @IsString({ message: CAMPAIGN_MESSAGES.nameRequired })
  @IsNotEmpty({ message: CAMPAIGN_MESSAGES.nameRequired })
  @MaxLength(MAX_CAMPAIGN_NAME_CHARS, {
    message: CAMPAIGN_MESSAGES.nameTooLong,
  })
  name: string;

  @Transform(({ value }) => trimString(value))
  @IsString({ message: CAMPAIGN_MESSAGES.briefRequired })
  @IsNotEmpty({ message: CAMPAIGN_MESSAGES.briefRequired })
  @MaxLength(MAX_CAMPAIGN_BRIEF_CHARS, {
    message: CAMPAIGN_MESSAGES.briefTooLong,
  })
  brief: string;

  @Transform(({ value }) => parseNullableInt(value))
  @IsInt({ message: CAMPAIGN_MESSAGES.durationRange })
  @Min(MIN_CAMPAIGN_DURATION_SECONDS, {
    message: CAMPAIGN_MESSAGES.durationRange,
  })
  @Max(MAX_CAMPAIGN_DURATION_SECONDS, {
    message: CAMPAIGN_MESSAGES.durationRange,
  })
  minDurationSeconds: number;

  @Transform(({ value }) => parseNullableInt(value))
  @IsInt({ message: CAMPAIGN_MESSAGES.durationRange })
  @Min(MIN_CAMPAIGN_DURATION_SECONDS, {
    message: CAMPAIGN_MESSAGES.durationRange,
  })
  @Max(MAX_CAMPAIGN_DURATION_SECONDS, {
    message: CAMPAIGN_MESSAGES.durationRange,
  })
  maxDurationSeconds: number;

  @IsOptional()
  @Transform(({ value }) => parseJsonArray(value))
  @IsArray({ message: CAMPAIGN_MESSAGES.hashtag })
  @IsString({ each: true, message: CAMPAIGN_MESSAGES.hashtag })
  requiredHashtags?: string[];

  @IsOptional()
  @Transform(({ value }) => trimString(value))
  @IsIn(CAMPAIGN_CAPTION_MODES, { message: CAMPAIGN_MESSAGES.captionMode })
  captionMode?: CampaignCaptionModeValue;

  @IsOptional()
  @Transform(({ value }) => parseNullableString(value))
  @IsString({ message: CAMPAIGN_MESSAGES.captionTemplateRequired })
  @MaxLength(MAX_CAPTION_TEMPLATE_CHARS, {
    message: CAMPAIGN_MESSAGES.captionTemplateTooLong,
  })
  captionTemplate?: string | null;

  @IsOptional()
  @Transform(({ value }) => parseNullableString(value))
  @IsString({ message: CAMPAIGN_MESSAGES.ctaInvalid })
  @MaxLength(MAX_CTA_CHARS, { message: CAMPAIGN_MESSAGES.ctaTooLong })
  ctaText?: string | null;

  @IsOptional()
  @Transform(({ value }) => trimString(value))
  @IsIn(CAMPAIGN_CTA_TIMINGS, { message: CAMPAIGN_MESSAGES.ctaTiming })
  ctaTiming?: CampaignCtaTimingValue;

  @IsOptional()
  @Transform(({ value }) => parseNullableInt(value))
  @IsInt({ message: CAMPAIGN_MESSAGES.hookMaxPercent })
  @Min(HOOK_MAX_PERCENT_MIN, { message: CAMPAIGN_MESSAGES.hookMaxPercent })
  @Max(HOOK_MAX_PERCENT_MAX, { message: CAMPAIGN_MESSAGES.hookMaxPercent })
  hookMaxPercent?: number | null;

  @IsOptional()
  @Transform(({ value }) => parseJsonArray(value))
  @IsArray({ message: CAMPAIGN_MESSAGES.checklist })
  @IsString({ each: true, message: CAMPAIGN_MESSAGES.checklist })
  postingChecklist?: string[];
}
