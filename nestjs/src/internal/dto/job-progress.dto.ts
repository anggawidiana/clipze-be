import { Type } from 'class-transformer';
import {
  IsIn,
  IsInt,
  IsOptional,
  IsString,
  Max,
  MaxLength,
  Min,
} from 'class-validator';
import { JobStage } from '../../generated/prisma/client.js';
import type { JobProgressUpdate } from '../../jobs/job-callback.types.js';

export class JobProgressDto implements JobProgressUpdate {
  @IsIn(Object.values(JobStage), {
    message:
      'stage harus salah satu dari prepare, transcribe, analyze, render.',
  })
  stage!: JobStage;

  @Type(() => Number)
  @IsInt({ message: 'progress harus berupa bilangan bulat.' })
  @Min(0, { message: 'progress minimal 0.' })
  @Max(100, { message: 'progress maksimal 100.' })
  progress!: number;

  @IsOptional()
  @Type(() => Number)
  @IsInt({ message: 'sourceDurationSeconds harus berupa bilangan bulat.' })
  @Min(1, { message: 'sourceDurationSeconds minimal 1.' })
  sourceDurationSeconds?: number;

  @IsOptional()
  @IsString({ message: 'title harus berupa teks.' })
  @MaxLength(200, { message: 'title maksimal 200 karakter.' })
  title?: string;

  @IsOptional()
  @IsString({ message: 'thumbnailPath harus berupa teks.' })
  @MaxLength(255, { message: 'thumbnailPath maksimal 255 karakter.' })
  thumbnailPath?: string;
}
