import { UnauthorizedException } from '@nestjs/common';
import type { ExecutionContext } from '@nestjs/common';
import { InternalTokenGuard } from './internal-token.guard.js';

function createContext(token?: string): ExecutionContext {
  const headers: Record<string, string> = {};

  if (token !== undefined) {
    headers['x-internal-token'] = token;
  }

  return {
    switchToHttp: () => ({ getRequest: () => ({ headers }) }),
  } as unknown as ExecutionContext;
}

describe('InternalTokenGuard', () => {
  const originalToken = process.env.INTERNAL_API_TOKEN;

  afterEach(() => {
    if (originalToken === undefined) {
      delete process.env.INTERNAL_API_TOKEN;
    } else {
      process.env.INTERNAL_API_TOKEN = originalToken;
    }
  });

  it('rejects every request when the token is not configured', () => {
    delete process.env.INTERNAL_API_TOKEN;
    const guard = new InternalTokenGuard();

    expect(() => guard.canActivate(createContext('anything'))).toThrow(
      UnauthorizedException,
    );
  });

  it('rejects a request without the internal token', () => {
    process.env.INTERNAL_API_TOKEN = 'secret-token';
    const guard = new InternalTokenGuard();

    expect(() => guard.canActivate(createContext())).toThrow(
      UnauthorizedException,
    );
  });

  it('rejects a request with a different token', () => {
    process.env.INTERNAL_API_TOKEN = 'secret-token';
    const guard = new InternalTokenGuard();

    expect(() => guard.canActivate(createContext('wrong-token'))).toThrow(
      UnauthorizedException,
    );
  });

  it('accepts a request with the configured token', () => {
    process.env.INTERNAL_API_TOKEN = 'secret-token';
    const guard = new InternalTokenGuard();

    expect(guard.canActivate(createContext('secret-token'))).toBe(true);
  });
});
