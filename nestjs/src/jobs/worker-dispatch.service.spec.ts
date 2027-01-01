import type { Job } from '../generated/prisma/client.js';
import { JobExecutionRegistry } from './job-execution.registry.js';
import type { JobsService } from './jobs.service.js';
import { WorkerDispatchService } from './worker-dispatch.service.js';

const JOB_ID = 'a1b2c3d4e5f6';
const ORIGINAL_ENV = {
  workerUrl: process.env.WORKER_URL,
  token: process.env.INTERNAL_API_TOKEN,
  jobTimeoutMs: process.env.WORKER_JOB_TIMEOUT_MS,
};

function createJob(overrides: Partial<Job> = {}): Job {
  return {
    id: JOB_ID,
    inputType: 'upload',
    sourceUrl: null,
    sourceFileName: 'source.mp4',
    title: null,
    thumbnailPath: null,
    status: 'running',
    stage: 'prepare',
    progress: 0,
    engine: null,
    durationSeconds: 30,
    language: 'id',
    aspectRatio: '9:16',
    framingMode: 'pad',
    clipTemplate: 'none',
    subtitlePreset: 'none',
    campaignId: null,
    campaignSnapshot: null,
    errorMessage: null,
    createdAt: new Date('2026-01-01T00:00:00.000Z'),
    updatedAt: new Date('2026-01-01T00:00:00.000Z'),
    startedAt: new Date('2026-01-01T00:00:00.000Z'),
    finishedAt: null,
    ...overrides,
  };
}

function createService(job: Job | null): {
  service: WorkerDispatchService;
  registry: JobExecutionRegistry;
  jobs: {
    startJob: ReturnType<typeof vi.fn>;
    markError: ReturnType<typeof vi.fn>;
  };
} {
  const registry = new JobExecutionRegistry();
  const jobs = {
    startJob: vi.fn().mockResolvedValue(job),
    markError: vi.fn().mockResolvedValue(true),
  };

  return {
    service: new WorkerDispatchService(
      jobs as unknown as JobsService,
      registry,
    ),
    registry,
    jobs,
  };
}

describe('WorkerDispatchService', () => {
  beforeEach(() => {
    process.env.WORKER_URL = 'http://worker.test';
    process.env.INTERNAL_API_TOKEN = 'secret-token';
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();

    if (ORIGINAL_ENV.workerUrl === undefined) {
      delete process.env.WORKER_URL;
    } else {
      process.env.WORKER_URL = ORIGINAL_ENV.workerUrl;
    }

    if (ORIGINAL_ENV.token === undefined) {
      delete process.env.INTERNAL_API_TOKEN;
    } else {
      process.env.INTERNAL_API_TOKEN = ORIGINAL_ENV.token;
    }

    if (ORIGINAL_ENV.jobTimeoutMs === undefined) {
      delete process.env.WORKER_JOB_TIMEOUT_MS;
    } else {
      process.env.WORKER_JOB_TIMEOUT_MS = ORIGINAL_ENV.jobTimeoutMs;
    }
  });

  it('fetches a source preview from the Worker', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        title: '  Judul Video  ',
        thumbnailUrl: 'data:image/jpeg;base64,anBlZw==',
      }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const { service } = createService(createJob());

    await expect(
      service.fetchSourcePreview('https://example.com/video'),
    ).resolves.toEqual({
      title: 'Judul Video',
      thumbnailUrl: 'data:image/jpeg;base64,anBlZw==',
    });

    const [url, init] = fetchMock.mock.calls[0] as [
      URL,
      { method: string; headers: Record<string, string>; body: string },
    ];
    expect(String(url)).toBe('http://worker.test/internal/source-preview');
    expect(init.method).toBe('POST');
    expect(init.headers['x-internal-token']).toBe('secret-token');
    expect(JSON.parse(init.body)).toEqual({
      url: 'https://example.com/video',
    });
  });

  it('falls back to an empty source preview when the Worker fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));
    const { service } = createService(createJob());

    await expect(
      service.fetchSourcePreview('https://example.com/video'),
    ).resolves.toEqual({ title: null, thumbnailUrl: null });
  });

  it('falls back to an empty source preview when the Worker is not configured', async () => {
    delete process.env.WORKER_URL;
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { service } = createService(createJob());

    await expect(
      service.fetchSourcePreview('https://example.com/video'),
    ).resolves.toEqual({ title: null, thumbnailUrl: null });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('keeps Jobs queued when the Worker is not configured', async () => {
    delete process.env.WORKER_URL;
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { service, jobs } = createService(createJob());

    await service.dispatch(JOB_ID);

    expect(jobs.startJob).not.toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(jobs.markError).not.toHaveBeenCalled();
  });

  it('sends the Job payload and waits for the completion callback', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 202 });
    vi.stubGlobal('fetch', fetchMock);
    const { service, registry, jobs } = createService(
      createJob({
        framingMode: 'smart',
        clipTemplate: 'title_card',
        subtitlePreset: 'bold',
      }),
    );

    const dispatchPromise = service.dispatch(JOB_ID);

    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));

    const [url, init] = fetchMock.mock.calls[0] as [
      URL,
      { method: string; headers: Record<string, string>; body: string },
    ];

    expect(String(url)).toBe('http://worker.test/internal/jobs');
    expect(init.method).toBe('POST');
    expect(init.headers['x-internal-token']).toBe('secret-token');
    expect(JSON.parse(init.body)).toMatchObject({
      jobId: JOB_ID,
      inputType: 'upload',
      sourcePath: `jobs/${JOB_ID}/source.mp4`,
      sourceUrl: null,
      options: {
        durationSeconds: 30,
        language: 'id',
        aspectRatio: '9:16',
        framingMode: 'smart',
        clipTemplate: 'title_card',
        subtitlePreset: 'bold',
        campaign: null,
      },
    });

    registry.settle(JOB_ID);
    await dispatchPromise;

    expect(jobs.markError).not.toHaveBeenCalled();
  });

  it('sends the campaign snapshot options and omits NestJS-only fields', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 202 });
    vi.stubGlobal('fetch', fetchMock);
    const { service, registry } = createService(
      createJob({
        durationSeconds: null,
        campaignId: 'b1c2d3e4f5a6',
        campaignSnapshot: {
          version: 1,
          campaignId: 'b1c2d3e4f5a6',
          name: 'David Noah - TikTok only',
          brief: 'Fokus: podcast.',
          minDurationSeconds: 30,
          maxDurationSeconds: 90,
          requiredHashtags: ['#davidnoah', '#fortiscircle'],
          captionMode: 'template',
          captionTemplate: '{hook}\n\nSimak lengkapnya.',
          ctaText: 'Cek Fortis Circle di bio',
          ctaTiming: 'end',
          hookMaxPercent: 20,
          postingChecklist: ['Tag akun @davidnoah'],
          logoFile: 'campaign-logo.png',
          posterFile: null,
        },
      }),
    );

    const dispatchPromise = service.dispatch(JOB_ID);

    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));

    const [, init] = fetchMock.mock.calls[0] as [URL, { body: string }];
    const payload = JSON.parse(init.body) as {
      options: {
        durationSeconds: number | null;
        campaign: Record<string, unknown> | null;
      };
    };

    expect(payload.options.durationSeconds).toBeNull();
    expect(payload.options.campaign).toEqual({
      name: 'David Noah - TikTok only',
      brief: 'Fokus: podcast.',
      minDurationSeconds: 30,
      maxDurationSeconds: 90,
      requiredHashtags: ['#davidnoah', '#fortiscircle'],
      captionMode: 'template',
      captionTemplate: '{hook}\n\nSimak lengkapnya.',
      ctaText: 'Cek Fortis Circle di bio',
      ctaTiming: 'end',
      hookMaxPercent: 20,
      logoFile: 'campaign-logo.png',
      posterFile: null,
    });
    expect(payload.options.campaign).not.toHaveProperty('postingChecklist');
    expect(payload.options.campaign).not.toHaveProperty('campaignId');

    registry.settle(JOB_ID);
    await dispatchPromise;
  });

  it('treats an unparsable campaign snapshot as a non-campaign Job', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 202 });
    vi.stubGlobal('fetch', fetchMock);
    const { service, registry } = createService(
      createJob({ campaignSnapshot: { broken: true } }),
    );

    const dispatchPromise = service.dispatch(JOB_ID);

    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));

    const [, init] = fetchMock.mock.calls[0] as [URL, { body: string }];
    const payload = JSON.parse(init.body) as {
      options: { campaign: unknown };
    };

    expect(payload.options.campaign).toBeNull();

    registry.settle(JOB_ID);
    await dispatchPromise;
  });

  it('marks the Job as error when the Worker rejects the request', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({ ok: false, status: 503 }),
    );
    const { service, jobs } = createService(createJob());

    await service.dispatch(JOB_ID);

    expect(jobs.markError).toHaveBeenCalledWith(
      JOB_ID,
      'Worker menolak Job (status 503).',
    );
  });

  it('marks the Job as error when the Worker does not respond', async () => {
    const timeoutError = new Error('timed out');
    timeoutError.name = 'TimeoutError';
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(timeoutError));
    const { service, jobs } = createService(createJob());

    await service.dispatch(JOB_ID);

    expect(jobs.markError).toHaveBeenCalledWith(
      JOB_ID,
      'Worker tidak merespons tepat waktu.',
    );
  });

  it('cancels the Worker job when the processing timeout expires', async () => {
    process.env.WORKER_JOB_TIMEOUT_MS = '10';
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: true, status: 202 })
      .mockResolvedValueOnce({ ok: true, status: 202 });
    vi.stubGlobal('fetch', fetchMock);
    const { service, jobs } = createService(createJob());

    await service.dispatch(JOB_ID);

    expect(fetchMock).toHaveBeenCalledTimes(2);
    const [cancelUrl, cancelInit] = fetchMock.mock.calls[1] as [
      URL,
      { method: string; headers: Record<string, string> },
    ];

    expect(String(cancelUrl)).toBe(
      `http://worker.test/internal/jobs/${JOB_ID}/cancel`,
    );
    expect(cancelInit.method).toBe('POST');
    expect(cancelInit.headers['x-internal-token']).toBe('secret-token');
    expect(jobs.markError).toHaveBeenCalledWith(
      JOB_ID,
      'Pemrosesan video melebihi batas waktu. Silakan coba lagi.',
    );
  });

  it('still marks the Job as error when the cancel request fails', async () => {
    process.env.WORKER_JOB_TIMEOUT_MS = '10';
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: true, status: 202 })
      .mockRejectedValueOnce(new Error('network down'));
    vi.stubGlobal('fetch', fetchMock);
    const { service, jobs } = createService(createJob());

    await expect(service.dispatch(JOB_ID)).resolves.toBeUndefined();

    expect(jobs.markError).toHaveBeenCalledWith(
      JOB_ID,
      'Pemrosesan video melebihi batas waktu. Silakan coba lagi.',
    );
  });

  it('skips a Job that is no longer queued', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { service, jobs } = createService(null);

    await service.dispatch(JOB_ID);

    expect(fetchMock).not.toHaveBeenCalled();
    expect(jobs.markError).not.toHaveBeenCalled();
  });
});
