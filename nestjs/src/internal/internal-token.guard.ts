import {
  CanActivate,
  ExecutionContext,
  Injectable,
  UnauthorizedException,
} from '@nestjs/common';
import { timingSafeEqual } from 'node:crypto';
import { env } from '../config/env.js';

interface RequestWithHeaders {
  headers: Record<string, string | string[] | undefined>;
}

function tokensMatch(provided: string, expected: string): boolean {
  const providedBuffer = Buffer.from(provided);
  const expectedBuffer = Buffer.from(expected);

  if (providedBuffer.length !== expectedBuffer.length) {
    return false;
  }

  return timingSafeEqual(providedBuffer, expectedBuffer);
}

/**
 * Protects the internal Worker endpoints with the shared `INTERNAL_API_TOKEN`.
 * When the token is not configured the endpoints fail closed, so a deployment
 * can never expose them unintentionally.
 */
@Injectable()
export class InternalTokenGuard implements CanActivate {
  canActivate(context: ExecutionContext): boolean {
    const expected = env.internalApiToken;

    if (!expected) {
      throw new UnauthorizedException({
        code: 'INTERNAL_API_UNAUTHORIZED',
        message: 'Endpoint internal belum dikonfigurasi.',
      });
    }

    const request = context.switchToHttp().getRequest<RequestWithHeaders>();
    const provided = request.headers['x-internal-token'];

    if (typeof provided !== 'string' || !tokensMatch(provided, expected)) {
      throw new UnauthorizedException({
        code: 'INTERNAL_API_UNAUTHORIZED',
        message: 'Token internal tidak valid.',
      });
    }

    return true;
  }
}
