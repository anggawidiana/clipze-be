import {
  CallHandler,
  ExecutionContext,
  Injectable,
  NestInterceptor,
  StreamableFile,
} from '@nestjs/common';
import { Reflector } from '@nestjs/core';
import { Observable, map } from 'rxjs';
import { ApiResult, type ApiMeta } from '../api-result.js';
import { SKIP_RESPONSE_WRAP_KEY } from '../decorators/skip-response-wrap.decorator.js';

export interface ApiSuccessBody {
  success: true;
  data: unknown;
  meta: ApiMeta | null;
}

@Injectable()
export class ResponseInterceptor implements NestInterceptor {
  constructor(private readonly reflector: Reflector) {}

  intercept(
    context: ExecutionContext,
    next: CallHandler,
  ): Observable<ApiSuccessBody | StreamableFile> {
    const skip = this.reflector.getAllAndOverride<boolean>(
      SKIP_RESPONSE_WRAP_KEY,
      [context.getHandler(), context.getClass()],
    );

    if (skip) {
      return next.handle();
    }

    return next.handle().pipe(
      map((payload: unknown) => {
        if (payload instanceof StreamableFile) {
          return payload;
        }

        if (payload instanceof ApiResult) {
          return { success: true, data: payload.data, meta: payload.meta };
        }

        return { success: true, data: payload, meta: null };
      }),
    );
  }
}
