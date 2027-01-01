import type { JobStage } from '../generated/prisma/client.js';

/** Payload sent by the Worker while a Job is running. */
export interface JobProgressUpdate {
  stage: JobStage;
  progress: number;
  sourceDurationSeconds?: number;
  title?: string;
  thumbnailPath?: string;
}

/** A rendered Clip reported by the Worker. */
export interface JobClipUpdate {
  order: number;
  title?: string;
  reason?: string;
  caption?: string;
  hashtags?: string[];
  score: number;
  startSeconds: number;
  endSeconds: number;
  fileName: string;
}

/** Final metadata reported by the Worker when a Job finishes. */
export interface JobCompletionResult {
  title?: string;
  thumbnailPath?: string;
  engine?: string;
}

export type ProgressApplyResult = 'accepted' | 'ignored' | 'duration-exceeded';
