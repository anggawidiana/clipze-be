import { Transform } from 'class-transformer';
import { IsIn, IsOptional, IsUrl, Matches, MaxLength } from 'class-validator';
import {
  ASPECT_RATIOS,
  CLIP_DURATIONS,
  CLIP_TEMPLATES,
  FRAMING_MODES,
  LANGUAGES,
  SUBTITLE_PRESETS,
} from '../job-options.js';

export class CreateJobDto {
  @IsOptional()
  @Transform(({ value }) => (typeof value === 'string' ? value.trim() : value))
  @IsUrl(
    { protocols: ['http', 'https'], require_protocol: true },
    { message: 'sourceUrl harus berupa URL HTTP/HTTPS yang valid.' },
  )
  @MaxLength(2048, { message: 'sourceUrl maksimal 2048 karakter.' })
  sourceUrl?: string;

  @IsOptional()
  @Transform(({ value }) => {
    if (value === '' || value === null || value === undefined) {
      return undefined;
    }

    const parsed = Number(value);
    return Number.isNaN(parsed) ? value : parsed;
  })
  @IsIn(CLIP_DURATIONS, {
    message: 'durationSeconds harus salah satu dari 15, 30, atau 60.',
  })
  durationSeconds?: number;

  @IsOptional()
  @IsIn(LANGUAGES, {
    message: 'language harus salah satu dari auto, id, atau en.',
  })
  language?: string;

  @IsOptional()
  @IsIn(ASPECT_RATIOS, {
    message: 'aspectRatio harus salah satu dari 9:16, 1:1, atau 16:9.',
  })
  aspectRatio?: string;

  @IsOptional()
  @IsIn(FRAMING_MODES, {
    message: 'framingMode harus salah satu dari pad, smart, atau blur.',
  })
  framingMode?: string;

  @IsOptional()
  @IsIn(CLIP_TEMPLATES, {
    message: 'clipTemplate harus salah satu dari none atau title_card.',
  })
  clipTemplate?: string;

  @IsOptional()
  @IsIn(SUBTITLE_PRESETS, {
    message:
      'subtitlePreset harus salah satu dari none, bold, clean, atau classic.',
  })
  subtitlePreset?: string;

  @IsOptional()
  @Transform(({ value }) => (typeof value === 'string' ? value.trim() : value))
  @Matches(/^[a-f0-9]{12}$/, { message: 'campaignId tidak valid.' })
  campaignId?: string;
}
