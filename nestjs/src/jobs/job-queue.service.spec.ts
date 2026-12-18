import { Logger } from '@nestjs/common';
import { JobQueueService } from './job-queue.service.js';
import type { WorkerDispatchService } from './worker-dispatch.service.js';

function createDispatcher(
  dispatch: (jobId: string) => Promise<void>,
): WorkerDispatchService {
  return { dispatch: vi.fn(dispatch) } as unknown as WorkerDispatchService;
}

describe('JobQueueService', () => {
  it('processes jobs one at a time in FIFO order', async () => {
    const calls: string[] = [];
    let releaseFirst!: () => void;
    const firstGate = new Promise<void>((resolve) => {
      releaseFirst = resolve;
    });
    const dispatcher = createDispatcher(async (jobId) => {
      calls.push(jobId);
      if (jobId === 'a') {
        await firstGate;
      }
    });
    const queue = new JobQueueService(dispatcher);

    queue.enqueue('a');
    queue.enqueue('b');

    await Promise.resolve();
    expect(calls).toEqual(['a']);

    releaseFirst();
    await queue.whenIdle();

    expect(calls).toEqual(['a', 'b']);
    expect(queue.pendingCount).toBe(0);
  });

  it('removes a pending job before it is dispatched', async () => {
    const calls: string[] = [];
    let releaseFirst!: () => void;
    const firstGate = new Promise<void>((resolve) => {
      releaseFirst = resolve;
    });
    const dispatcher = createDispatcher(async (jobId) => {
      calls.push(jobId);
      if (jobId === 'a') {
        await firstGate;
      }
    });
    const queue = new JobQueueService(dispatcher);

    queue.enqueue('a');
    queue.enqueue('b');
    await Promise.resolve();
    expect(queue.pendingCount).toBe(1);

    expect(queue.remove('b')).toBe(true);
    expect(queue.remove('b')).toBe(false);
    expect(queue.pendingCount).toBe(0);

    releaseFirst();
    await queue.whenIdle();

    expect(calls).toEqual(['a']);
    expect(queue.pendingCount).toBe(0);
  });

  it('continues with the next job when a dispatch fails', async () => {
    const calls: string[] = [];
    const logger = vi
      .spyOn(Logger.prototype, 'error')
      .mockImplementation(() => undefined);
    const dispatcher = createDispatcher(async (jobId) => {
      calls.push(jobId);
      if (jobId === 'a') {
        throw new Error('dispatch failed');
      }
    });
    const queue = new JobQueueService(dispatcher);

    queue.enqueue('a');
    queue.enqueue('b');
    await queue.whenIdle();

    expect(calls).toEqual(['a', 'b']);
    expect(logger).toHaveBeenCalled();

    logger.mockRestore();
  });
});
