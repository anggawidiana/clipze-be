import { INestApplication, ValidationPipe } from '@nestjs/common';
import { Reflector } from '@nestjs/core';
import { AllExceptionsFilter } from './common/filters/all-exceptions.filter.js';
import { ResponseInterceptor } from './common/interceptors/response.interceptor.js';
import { env } from './config/env.js';

/** Applies the same HTTP configuration for bootstrap and e2e tests. */
export function configureApp(app: INestApplication): void {
  app.setGlobalPrefix(env.apiPrefix);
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
