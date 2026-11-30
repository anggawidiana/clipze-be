import {
  JobExecutionRegistry,
  WorkerJobTimeoutError,
} from './job-execution.registry.js';

describe('JobExecutionRegistry', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('resolves a waiting Job when the Worker settles it', async () => {
    const registry = new JobExecutionRegistry();
    const wait = registry.wait('job-1', 1000);

    expect(registry.pendingCount).toBe(1);
    expect(registry.settle('job-1')).toBe(true);

    await expect(wait).resolves.toBeUndefined();
    expect(registry.pendingCount).toBe(0);
  });

  it('ignores a settle for a Job that is not waiting', () => {
    const registry = new JobExecutionRegistry();

    expect(registry.settle('missing')).toBe(false);
  });

  it('rejects when the processing timeout expires', async () => {
    vi.useFakeTimers();
    const registry = new JobExecutionRegistry();
    const wait = registry.wait('job-1', 5000);
    const assertion = expect(wait).rejects.toBeInstanceOf(
      WorkerJobTimeoutError,
    );

    await vi.advanceTimersByTimeAsync(5000);
    await assertion;
    expect(registry.pendingCount).toBe(0);
  });

  it('discards a wait without settling it', () => {
    const registry = new JobExecutionRegistry();
    void registry.wait('job-1', 1000).catch(() => undefined);

    registry.discard('job-1');

    expect(registry.pendingCount).toBe(0);
    expect(registry.settle('job-1')).toBe(false);
  });

  it('releases pending waits when the application stops', async () => {
    const registry = new JobExecutionRegistry();
    const wait = registry.wait('job-1', 60_000);

    registry.onModuleDestroy();

    await expect(wait).resolves.toBeUndefined();
    expect(registry.pendingCount).toBe(0);
  });
});
