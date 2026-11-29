import { CallHandler, ExecutionContext, StreamableFile } from '@nestjs/common';
import { Reflector } from '@nestjs/core';
import { Readable } from 'node:stream';
import { firstValueFrom, of } from 'rxjs';
import { ApiResult } from '../api-result.js';
import { ResponseInterceptor } from './response.interceptor.js';

function createContext(): ExecutionContext {
  return {
    getHandler: () => ({}),
    getClass: () => class {},
  } as unknown as ExecutionContext;
}

function createHandler(value: unknown): CallHandler {
  return { handle: () => of(value) };
}

describe('ResponseInterceptor', () => {
  it('wraps a plain payload in the success envelope', async () => {
    const interceptor = new ResponseInterceptor(new Reflector());

    const result = await firstValueFrom(
      interceptor.intercept(createContext(), createHandler({ id: 'job-1' })),
    );

    expect(result).toEqual({
      success: true,
      data: { id: 'job-1' },
      meta: null,
    });
  });

  it('uses metadata from ApiResult', async () => {
    const interceptor = new ResponseInterceptor(new Reflector());

    const result = await firstValueFrom(
      interceptor.intercept(
        createContext(),
        createHandler(ApiResult.withMeta([{ id: 'job-1' }], { total: 1 })),
      ),
    );

    expect(result).toEqual({
      success: true,
      data: [{ id: 'job-1' }],
      meta: { total: 1 },
    });
  });

  it('does not wrap routes marked with SkipResponseWrap', async () => {
    const reflector = {
      getAllAndOverride: () => true,
    } as unknown as Reflector;
    const interceptor = new ResponseInterceptor(reflector);

    const result = await firstValueFrom(
      interceptor.intercept(createContext(), createHandler('raw')),
    );

    expect(result).toBe('raw');
  });

  it('leaves StreamableFile responses untouched', async () => {
    const interceptor = new ResponseInterceptor(new Reflector());
    const stream = new StreamableFile(Readable.from('data'));

    const result = await firstValueFrom(
      interceptor.intercept(createContext(), createHandler(stream)),
    );

    expect(result).toBe(stream);
  });
});
