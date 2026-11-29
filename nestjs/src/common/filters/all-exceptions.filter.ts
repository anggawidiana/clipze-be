import {
  ArgumentsHost,
  Catch,
  ExceptionFilter,
  HttpException,
  HttpStatus,
  Logger,
} from '@nestjs/common';
import type { Request, Response } from 'express';
import multer from 'multer';
import { Prisma } from '../../generated/prisma/client.js';

interface ApiErrorBody {
  code: string;
  message: string;
}

interface MappedError {
  status: number;
  body: ApiErrorBody;
}

const DEFAULT_CODES: Record<number, string> = {
  [HttpStatus.BAD_REQUEST]: 'VALIDATION_ERROR',
  [HttpStatus.UNAUTHORIZED]: 'UNAUTHORIZED',
  [HttpStatus.FORBIDDEN]: 'FORBIDDEN',
  [HttpStatus.NOT_FOUND]: 'NOT_FOUND',
  [HttpStatus.CONFLICT]: 'CONFLICT',
  [HttpStatus.PAYLOAD_TOO_LARGE]: 'FILE_TOO_LARGE',
  [HttpStatus.UNSUPPORTED_MEDIA_TYPE]: 'UNSUPPORTED_MEDIA_TYPE',
  [HttpStatus.INTERNAL_SERVER_ERROR]: 'INTERNAL_ERROR',
};

const DEFAULT_MESSAGES: Record<number, string> = {
  [HttpStatus.BAD_REQUEST]: 'Permintaan tidak valid.',
  [HttpStatus.NOT_FOUND]: 'Data tidak ditemukan.',
  [HttpStatus.CONFLICT]: 'Data sudah ada.',
  [HttpStatus.PAYLOAD_TOO_LARGE]: 'Ukuran file melebihi batas maksimal.',
  [HttpStatus.UNSUPPORTED_MEDIA_TYPE]: 'Format file tidak didukung.',
  [HttpStatus.INTERNAL_SERVER_ERROR]: 'Terjadi kesalahan pada server.',
};

@Catch()
export class AllExceptionsFilter implements ExceptionFilter {
  private readonly logger = new Logger(AllExceptionsFilter.name);

  catch(exception: unknown, host: ArgumentsHost): void {
    const context = host.switchToHttp();
    const response = context.getResponse<Response>();
    const request = context.getRequest<Request>();
    const { status, body } = this.mapException(exception);

    if (status >= HttpStatus.INTERNAL_SERVER_ERROR) {
      this.logger.error(
        `[${request.method} ${request.url}] ${body.code}: ${body.message}`,
        exception instanceof Error ? exception.stack : undefined,
      );
    }

    if (response.headersSent) {
      return;
    }

    response.status(status).json({ success: false, error: body });
  }

  private mapException(exception: unknown): MappedError {
    if (exception instanceof HttpException) {
      const status = exception.getStatus();

      return {
        status,
        body: this.mapHttpPayload(status, exception.getResponse()),
      };
    }

    if (exception instanceof multer.MulterError) {
      if (exception.code === 'LIMIT_FILE_SIZE') {
        return {
          status: HttpStatus.PAYLOAD_TOO_LARGE,
          body: {
            code: 'FILE_TOO_LARGE',
            message: 'Ukuran file melebihi batas maksimal.',
          },
        };
      }

      return {
        status: HttpStatus.BAD_REQUEST,
        body: { code: 'UPLOAD_ERROR', message: 'File gagal diunggah.' },
      };
    }

    if (exception instanceof Prisma.PrismaClientKnownRequestError) {
      if (exception.code === 'P2025') {
        return {
          status: HttpStatus.NOT_FOUND,
          body: { code: 'NOT_FOUND', message: 'Data tidak ditemukan.' },
        };
      }

      if (exception.code === 'P2002') {
        return {
          status: HttpStatus.CONFLICT,
          body: { code: 'CONFLICT', message: 'Data sudah ada.' },
        };
      }
    }

    return {
      status: HttpStatus.INTERNAL_SERVER_ERROR,
      body: {
        code: 'INTERNAL_ERROR',
        message: 'Terjadi kesalahan pada server.',
      },
    };
  }

  private mapHttpPayload(
    status: number,
    payload: string | object,
  ): ApiErrorBody {
    const fallbackCode = DEFAULT_CODES[status] ?? 'ERROR';
    const fallbackMessage = DEFAULT_MESSAGES[status] ?? 'Terjadi kesalahan.';

    if (typeof payload === 'string') {
      return { code: fallbackCode, message: payload };
    }

    const body = payload as { code?: unknown; message?: unknown };
    const message = Array.isArray(body.message)
      ? body.message.join(', ')
      : typeof body.message === 'string'
        ? body.message
        : fallbackMessage;
    const code = typeof body.code === 'string' ? body.code : fallbackCode;

    return { code, message };
  }
}
