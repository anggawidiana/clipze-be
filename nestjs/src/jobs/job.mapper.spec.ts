import type { Clip, Job } from '../generated/prisma/client.js';
import {
  parseCampaignSnapshot,
  type CampaignSnapshot,
} from '../campaigns/campaign-snapshot.js';
import { toJobDetail, toJobSummary } from './job.mapper.js';

const JOB_ID = 'a1b2c3d4e5f6';
const CAMPAIGN_ID = 'b1c2d3e4f5a6';

const SNAPSHOT: CampaignSnapshot = {
  version: 1,
  campaignId: CAMPAIGN_ID,
  name: 'David Noah - TikTok only',
  brief: 'Fokus: podcast.',
  minDurationSeconds: 30,
  maxDurationSeconds: 90,
  requiredHashtags: ['#davidnoah', '#fortiscircle'],
  captionMode: 'ai',
  captionTemplate: null,
  ctaText: 'Cek Fortis Circle di bio',
  ctaTiming: 'end',
  hookMaxPercent: 20,
  postingChecklist: ['Tag akun @davidnoah'],
  logoFile: 'campaign-logo.png',
  posterFile: 'campaign-poster.jpg',
};

function createJob(overrides: Partial<Job> = {}): Job {
  return {
    id: JOB_ID,
    inputType: 'url',
    sourceUrl: 'https://example.com/video.mp4',
    sourceFileName: null,
    title: 'Judul',
    thumbnailPath: null,
    status: 'done',
    stage: 'done',
    progress: 100,
    engine: 'mock',
    durationSeconds: null,
    language: 'auto',
    aspectRatio: '9:16',
    framingMode: 'smart',
    clipTemplate: 'none',
    subtitlePreset: 'none',
    campaignId: null,
    campaignSnapshot: null,
    errorMessage: null,
    createdAt: new Date('2026-01-01T00:00:00.000Z'),
    updatedAt: new Date('2026-01-02T00:00:00.000Z'),
    startedAt: new Date('2026-01-01T00:01:00.000Z'),
    finishedAt: new Date('2026-01-01T00:05:00.000Z'),
    ...overrides,
  };
}

const CLIP: Clip = {
  id: '00000000-0000-0000-0000-000000000001',
  jobId: JOB_ID,
  order: 1,
  title: 'Klip',
  reason: 'Alasan',
  caption: 'Caption',
  hashtags: ['#tag'],
  score: 8,
  startSeconds: 0,
  endSeconds: 30,
  fileName: 'clip-01.mp4',
  createdAt: new Date('2026-01-01T00:02:00.000Z'),
};

describe('job.mapper', () => {
  describe('toJobSummary', () => {
    it('returns null campaign fields for legacy / non-campaign Jobs', () => {
      const summary = toJobSummary({ ...createJob(), _count: { clips: 0 } });

      expect(summary.campaignId).toBeNull();
      expect(summary.campaignName).toBeNull();
      expect(summary.subtitlePreset).toBe('none');
    });

    it('returns the stored subtitle preset', () => {
      const summary = toJobSummary({
        ...createJob({ subtitlePreset: 'classic' }),
        _count: { clips: 0 },
      });

      expect(summary.subtitlePreset).toBe('classic');
    });

    it('returns the live campaign id and snapshot name', () => {
      const summary = toJobSummary({
        ...createJob({ campaignId: CAMPAIGN_ID, campaignSnapshot: SNAPSHOT }),
        _count: { clips: 0 },
      });

      expect(summary.campaignId).toBe(CAMPAIGN_ID);
      expect(summary.campaignName).toBe('David Noah - TikTok only');
    });

    it('keeps the snapshot name after the campaign relation is gone', () => {
      const summary = toJobSummary({
        ...createJob({ campaignId: null, campaignSnapshot: SNAPSHOT }),
        _count: { clips: 0 },
      });

      expect(summary.campaignId).toBeNull();
      expect(summary.campaignName).toBe('David Noah - TikTok only');
    });
  });

  describe('toJobDetail', () => {
    it('returns campaign: null for Job without a snapshot', () => {
      const detail = toJobDetail({ ...createJob(), clips: [] });

      expect(detail.campaignId).toBeNull();
      expect(detail.campaignName).toBeNull();
      expect(detail.campaign).toBeNull();
      expect(detail.subtitlePreset).toBe('none');
    });

    it('returns the stored subtitle preset', () => {
      const detail = toJobDetail({
        ...createJob({ subtitlePreset: 'clean' }),
        clips: [],
      });

      expect(detail.subtitlePreset).toBe('clean');
    });

    it('returns the campaign summary without internal files or brief', () => {
      const detail = toJobDetail({
        ...createJob({
          campaignId: CAMPAIGN_ID,
          campaignSnapshot: JSON.parse(
            JSON.stringify(SNAPSHOT),
          ) as Job['campaignSnapshot'],
        }),
        clips: [CLIP],
      });

      expect(detail.campaign).toEqual({
        id: CAMPAIGN_ID,
        name: 'David Noah - TikTok only',
        minDurationSeconds: 30,
        maxDurationSeconds: 90,
        requiredHashtags: ['#davidnoah', '#fortiscircle'],
        captionMode: 'ai',
        ctaText: 'Cek Fortis Circle di bio',
        ctaTiming: 'end',
        hasLogo: true,
        hasPoster: true,
        hookMaxPercent: 20,
        postingChecklist: ['Tag akun @davidnoah'],
      });
      expect(detail.campaign).not.toHaveProperty('brief');
      expect(detail.campaign).not.toHaveProperty('logoFile');
      expect(detail.campaign).not.toHaveProperty('posterFile');
      expect(detail.clips).toHaveLength(1);
    });

    it('keeps snapshot data with id null after the campaign was deleted', () => {
      const detail = toJobDetail({
        ...createJob({ campaignId: null, campaignSnapshot: SNAPSHOT }),
        clips: [],
      });

      expect(detail.campaign).toMatchObject({
        id: null,
        name: 'David Noah - TikTok only',
        hasLogo: true,
        hasPoster: true,
        postingChecklist: ['Tag akun @davidnoah'],
      });
      expect(detail.campaignName).toBe('David Noah - TikTok only');
    });

    it('treats a corrupt snapshot like a non-campaign Job', () => {
      const detail = toJobDetail({
        ...createJob({
          campaignId: CAMPAIGN_ID,
          campaignSnapshot: { broken: true },
        }),
        clips: [],
      });

      expect(parseCampaignSnapshot({ broken: true })).toBeNull();
      expect(detail.campaign).toBeNull();
      expect(detail.campaignName).toBeNull();
    });
  });
});
