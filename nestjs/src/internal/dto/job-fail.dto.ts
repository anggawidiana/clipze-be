import { IsString, MaxLength, MinLength } from 'class-validator';

export class JobFailDto {
  @IsString({ message: 'message harus berupa teks.' })
  @MinLength(1, { message: 'message tidak boleh kosong.' })
  @MaxLength(500, { message: 'message maksimal 500 karakter.' })
  message!: string;
}
