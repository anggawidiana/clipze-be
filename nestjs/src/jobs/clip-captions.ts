import type { Clip, Job } from '../generated/prisma/client.js';

export const CAPTIONS_FILE_NAME = 'captions.txt';
export const MISSING_CAPTION_PLACEHOLDER =
  '(Caption belum tersedia untuk klip ini.)';

const HEADER_RULE = '='.repeat(60);
const CLIP_RULE = '-'.repeat(60);

type CaptionClip = Pick<
  Clip,
  'order' | 'title' | 'score' | 'caption' | 'hashtags'
>;

/**
 * Builds the plain-text `captions.txt` entry included in the Job ZIP download.
 * Clips are ordered by `order` ascending; clips without caption or hashtags get
 * a placeholder line so old Jobs still produce a readable file.
 */
export function buildCaptionsTxt(
  job: Pick<Job, 'id' | 'title'>,
  clips: ReadonlyArray<CaptionClip>,
): string {
  const ordered = [...clips].sort((left, right) => left.order - right.order);
  const jobTitle = job.title?.trim() || 'Tanpa judul';
  const lines: string[] = [
    'CLIPZE - CAPTION POSTING',
    `Job: ${job.id} - ${jobTitle}`,
    `Total klip: ${ordered.length}`,
    HEADER_RULE,
  ];

  for (const clip of ordered) {
    const order = String(clip.order).padStart(2, '0');
    const title = clip.title?.trim() || `Klip ${clip.order}`;
    const caption = clip.caption?.trim() ?? '';
    const hashtags = clip.hashtags.join(' ').trim();

    lines.push('', `Klip ${order} - ${title} (skor ${clip.score}/10)`);

    if (!caption && !hashtags) {
      lines.push(MISSING_CAPTION_PLACEHOLDER);
    } else {
      if (caption) {
        lines.push(caption);
      }

      if (hashtags) {
        if (caption) {
          lines.push('');
        }

        lines.push(hashtags);
      }
    }

    lines.push('', CLIP_RULE);
  }

  return `${lines.join('\n')}\n`;
}
