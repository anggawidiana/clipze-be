/** Internal (NestJS <-> Python Worker) routes. These are not public API routes. */
export const INTERNAL_JOBS_CONTROLLER = 'internal/jobs';

export const INTERNAL_JOB_ROUTE_PATHS = {
  progress: 'internal/jobs/:id/progress',
  clips: 'internal/jobs/:id/clips',
  complete: 'internal/jobs/:id/complete',
  fail: 'internal/jobs/:id/fail',
} as const;

/** Routes that must stay outside the public `API_PREFIX`. */
export const INTERNAL_EXCLUDED_ROUTES: string[] = Object.values(
  INTERNAL_JOB_ROUTE_PATHS,
);
