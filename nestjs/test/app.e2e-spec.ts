import 'dotenv/config';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { INestApplication } from '@nestjs/common';
import { Test, type TestingModule } from '@nestjs/testing';
import request from 'supertest';
import type { App } from 'supertest/types';
import { configureApp } from '../src/app.setup.js';
import { env } from '../src/config/env.js';

describe('AppController (e2e)', () => {
  let app: INestApplication<App>;
  let dataDir: string;

  beforeAll(async () => {
    dataDir = await mkdtemp(join(tmpdir(), 'clipze-app-e2e-'));
    process.env.DATA_DIR = dataDir;
    const { AppModule } = await import('../src/app.module.js');
    const moduleFixture: TestingModule = await Test.createTestingModule({
      imports: [AppModule],
    }).compile();

    app = moduleFixture.createNestApplication();
    configureApp(app);
    await app.init();
  });

  afterAll(async () => {
    await app?.close();
    await rm(dataDir, { recursive: true, force: true });
  });

  it(`/${env.apiPrefix} (GET)`, () => {
    return request(app.getHttpServer())
      .get(`/${env.apiPrefix}`)
      .expect(200)
      .expect({ success: true, data: 'Hello World!', meta: null });
  });
});
