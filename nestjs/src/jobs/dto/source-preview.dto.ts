import { Transform } from 'class-transformer';
import { IsUrl, MaxLength } from 'class-validator';

export class SourcePreviewDto {
  @Transform(({ value }) => (typeof value === 'string' ? value.trim() : value))
  @IsUrl(
    { protocols: ['http', 'https'], require_protocol: true },
    { message: 'sourceUrl harus berupa URL HTTP/HTTPS yang valid.' },
  )
  @MaxLength(2048, { message: 'sourceUrl maksimal 2048 karakter.' })
  sourceUrl!: string;
}
