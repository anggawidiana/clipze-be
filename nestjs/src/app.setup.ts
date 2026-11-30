import {
  INestApplication,
  RequestMethod,
  ValidationPipe,
} from '@nestjs/common';
import { Reflector } from '@nestjs/core';
import { AllExceptionsFilter } from './common/filters/all-exceptions.filter.js';
import { ResponseInterceptor } from './common/interceptors/response.interceptor.js';
import { env } from './config/env.js';
import { INTERNAL_EXCLUDED_ROUTES } from './internal/internal.routes.js';

/** Applies the same HTTP configuration for bootstrap and e2e tests. */
export function configureApp(app: INestApplication): void {
  app.setGlobalPrefix(env.apiPrefix, {
    exclude: INTERNAL_EXCLUDED_ROUTES.map((path) => ({
      path,
      method: RequestMethod.ALL,
    })),
  });
  app.enableCors({
    origin:
      env.corsOrigin === '*'
        ? true
        : env.corsOrigin
            .split(',')
            .map((origin) => origin.trim())
            .filter(Boolean),
  });
  app.useGlobalPipes(
    new ValidationPipe({
      whitelist: true,
      forbidNonWhitelisted: true,
      transform: true,
    }),
  );
  app.useGlobalFilters(new AllExceptionsFilter());
  app.useGlobalInterceptors(new ResponseInterceptor(app.get(Reflector)));
  app.enableShutdownHooks();
}
