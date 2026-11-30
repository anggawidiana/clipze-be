import { Type } from 'class-transformer';
import { IsInt, IsOptional, IsString, MaxLength, Min } from 'class-validator';
import type { JobCompletionResult } from '../../jobs/job-callback.types.js';

export class JobCompleteDto implements JobCompletionResult {
  @IsOptional()
  @IsString({ message: 'title harus berupa teks.' })
  @MaxLength(200, { message: 'title maksimal 200 karakter.' })
  title?: string;

  @IsOptional()
  @IsString({ message: 'thumbnailPath harus berupa teks.' })
  @MaxLength(255, { message: 'thumbnailPath maksimal 255 karakter.' })
  thumbnailPath?: string;

  @IsOptional()
  @IsString({ message: 'engine harus berupa teks.' })
  @MaxLength(100, { message: 'engine maksimal 100 karakter.' })
  engine?: string;

  @IsOptional()
  @Type(() => Number)
  @IsInt({ message: 'durationSeconds harus berupa bilangan bulat.' })
  @Min(1, { message: 'durationSeconds minimal 1.' })
  durationSeconds?: number;
}
