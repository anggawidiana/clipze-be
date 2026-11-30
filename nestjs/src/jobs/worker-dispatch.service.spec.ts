import type { Job } from '../generated/prisma/client.js';
import { JobExecutionRegistry } from './job-execution.registry.js';
import type { JobsService } from './jobs.service.js';
import { WorkerDispatchService } from './worker-dispatch.service.js';

const JOB_ID = 'a1b2c3d4e5f6';
const ORIGINAL_ENV = {
  workerUrl: process.env.WORKER_URL,
  token: process.env.INTERNAL_API_TOKEN,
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
    const { service, registry, jobs } = createService(createJob());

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
      },
    });

    registry.settle(JOB_ID);
    await dispatchPromise;

    expect(jobs.markError).not.toHaveBeenCalled();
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

  it('skips a Job that is no longer queued', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { service, jobs } = createService(null);

    await service.dispatch(JOB_ID);

    expect(fetchMock).not.toHaveBeenCalled();
    expect(jobs.markError).not.toHaveBeenCalled();
  });
});
