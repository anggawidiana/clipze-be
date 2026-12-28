import { Type } from 'class-transformer';
import {
  ArrayMaxSize,
  ArrayMinSize,
  IsArray,
  IsInt,
  IsNumber,
  IsOptional,
  IsString,
  Max,
  MaxLength,
  Min,
  ValidateNested,
} from 'class-validator';
import type { JobClipUpdate } from '../../jobs/job-callback.types.js';

export class JobClipDto implements JobClipUpdate {
  @Type(() => Number)
  @IsInt({ message: 'order harus berupa bilangan bulat.' })
  @Min(1, { message: 'order minimal 1.' })
  order!: number;

  @IsOptional()
  @IsString({ message: 'title harus berupa teks.' })
  @MaxLength(200, { message: 'title maksimal 200 karakter.' })
  title?: string;

  @IsOptional()
  @IsString({ message: 'reason harus berupa teks.' })
  @MaxLength(1000, { message: 'reason maksimal 1000 karakter.' })
  reason?: string;

  @IsOptional()
  @IsString({ message: 'caption harus berupa teks.' })
  @MaxLength(1000, { message: 'caption maksimal 1000 karakter.' })
  caption?: string;

  @IsOptional()
  @IsArray({ message: 'hashtags harus berupa array.' })
  @ArrayMaxSize(10, { message: 'hashtags maksimal 10 tag.' })
  @IsString({ each: true, message: 'hashtags harus berupa teks.' })
  @MaxLength(31, {
    each: true,
    message: 'setiap hashtag maksimal 31 karakter.',
  })
  hashtags?: string[];

  @Type(() => Number)
  @IsInt({ message: 'score harus berupa bilangan bulat.' })
  @Min(1, { message: 'score minimal 1.' })
  @Max(10, { message: 'score maksimal 10.' })
  score!: number;

  @Type(() => Number)
  @IsNumber({}, { message: 'startSeconds harus berupa angka.' })
  @Min(0, { message: 'startSeconds minimal 0.' })
  startSeconds!: number;

  @Type(() => Number)
  @IsNumber({}, { message: 'endSeconds harus berupa angka.' })
  @Min(0, { message: 'endSeconds minimal 0.' })
  endSeconds!: number;

  @IsString({ message: 'fileName harus berupa teks.' })
  @MaxLength(255, { message: 'fileName maksimal 255 karakter.' })
  fileName!: string;
}

export class JobClipsDto {
  @IsArray({ message: 'clips harus berupa array.' })
  @ArrayMinSize(1, { message: 'clips minimal berisi satu klip.' })
  @ArrayMaxSize(100, { message: 'clips maksimal 100 klip.' })
  @ValidateNested({ each: true })
  @Type(() => JobClipDto)
  clips!: JobClipDto[];
}
