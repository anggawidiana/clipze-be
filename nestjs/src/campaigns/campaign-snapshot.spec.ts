import type { Campaign } from '../generated/prisma/client.js';
import {
  buildCampaignSnapshot,
  CAMPAIGN_SNAPSHOT_VERSION,
  parseCampaignSnapshot,
  toJobCampaignResponse,
  toWorkerCampaignPayload,
  type CampaignSnapshot,
} from './campaign-snapshot.js';

const CAMPAIGN_ID = 'b1c2d3e4f5a6';

function createCampaign(overrides: Partial<Campaign> = {}): Campaign {
  return {
    id: CAMPAIGN_ID,
    name: 'David Noah - TikTok only',
    brief: 'Fokus: podcast.',
    minDurationSeconds: 30,
    maxDurationSeconds: 90,
    requiredHashtags: ['#davidnoah', '#fortiscircle'],
    captionMode: 'ai',
    captionTemplate: null,
    ctaText: 'Cek Fortis Circle di bio',
    ctaTiming: 'end',
    logoFile: 'logo.png',
    posterFile: 'poster.jpg',
    hookMaxPercent: 20,
    postingChecklist: ['Tag akun @davidnoah'],
    createdAt: new Date('2026-01-01T00:00:00.000Z'),
    updatedAt: new Date('2026-01-01T00:00:00.000Z'),
    ...overrides,
  };
}

function snapshot(overrides: Partial<CampaignSnapshot> = {}): CampaignSnapshot {
  return {
    version: CAMPAIGN_SNAPSHOT_VERSION,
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
    ...overrides,
  };
}

describe('campaign-snapshot', () => {
  describe('buildCampaignSnapshot', () => {
    it('copies campaign fields and job asset file names', () => {
      const built = buildCampaignSnapshot(createCampaign(), {
        logoFile: 'campaign-logo.png',
        posterFile: null,
      });

      expect(built).toEqual({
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
        posterFile: null,
      });
    });

    it('returns copies that do not share arrays with the campaign row', () => {
      const campaign = createCampaign();
      const built = buildCampaignSnapshot(campaign, {
        logoFile: null,
        posterFile: null,
      });

      built.requiredHashtags.push('#extra');
      built.postingChecklist.push('extra');

      expect(campaign.requiredHashtags).toEqual([
        '#davidnoah',
        '#fortiscircle',
      ]);
      expect(campaign.postingChecklist).toEqual(['Tag akun @davidnoah']);
    });
  });

  describe('parseCampaignSnapshot', () => {
    it('round-trips a built snapshot', () => {
      const built = buildCampaignSnapshot(createCampaign(), {
        logoFile: 'campaign-logo.png',
        posterFile: 'campaign-poster.jpg',
      });

      expect(parseCampaignSnapshot(JSON.parse(JSON.stringify(built)))).toEqual(
        built,
      );
    });

    it.each([null, undefined, 'text', 42, [], { broken: true }])(
      'returns null for an unusable value: %j',
      (value) => {
        expect(parseCampaignSnapshot(value)).toBeNull();
      },
    );

    it('ignores unknown fields and an unknown version', () => {
      const parsed = parseCampaignSnapshot({
        ...snapshot(),
        extra: 'ignored',
      });

      expect(parsed).not.toBeNull();
      expect(parsed).not.toHaveProperty('extra');
      expect(parseCampaignSnapshot({ ...snapshot(), version: 2 })).toBeNull();
    });

    it('fills defaults for missing optional fields', () => {
      const parsed = parseCampaignSnapshot({
        version: 1,
        name: 'Minimal',
        minDurationSeconds: 20,
        maxDurationSeconds: 40,
      });

      expect(parsed).toEqual({
        version: 1,
        campaignId: '',
        name: 'Minimal',
        brief: '',
        minDurationSeconds: 20,
        maxDurationSeconds: 40,
        requiredHashtags: [],
        captionMode: 'ai',
        captionTemplate: null,
        ctaText: null,
        ctaTiming: 'end',
        hookMaxPercent: null,
        postingChecklist: [],
        logoFile: null,
        posterFile: null,
      });
    });

    it('coerces wrong-typed optional fields to safe defaults', () => {
      const parsed = parseCampaignSnapshot({
        ...snapshot(),
        requiredHashtags: ['#ok', 42, null],
        postingChecklist: 'not-an-array',
        hookMaxPercent: 500,
        logoFile: '../escape.png',
        posterFile: 'nested/poster.png',
        ctaTiming: 'sideways',
      });

      expect(parsed).toMatchObject({
        requiredHashtags: ['#ok'],
        postingChecklist: [],
        hookMaxPercent: null,
        logoFile: null,
        posterFile: null,
        ctaTiming: 'end',
      });
    });

    it('falls back to ai mode when the template is missing', () => {
      const parsed = parseCampaignSnapshot({
        ...snapshot(),
        captionMode: 'template',
        captionTemplate: '   ',
      });

      expect(parsed?.captionMode).toBe('ai');
      expect(parsed?.captionTemplate).toBeNull();
    });

    it('keeps template mode when the template is present', () => {
      const parsed = parseCampaignSnapshot({
        ...snapshot(),
        captionMode: 'template',
        captionTemplate: '{hook}\n\nHalo',
      });

      expect(parsed?.captionMode).toBe('template');
      expect(parsed?.captionTemplate).toBe('{hook}\n\nHalo');
    });

    it('keeps matching version 1 and rejects invalid ranges', () => {
      expect(parseCampaignSnapshot(snapshot())).not.toBeNull();
      expect(
        parseCampaignSnapshot({
          ...snapshot(),
          minDurationSeconds: 90,
          maxDurationSeconds: 30,
        }),
      ).toBeNull();
      expect(
        parseCampaignSnapshot({
          ...snapshot(),
          minDurationSeconds: 4,
          maxDurationSeconds: 30,
        }),
      ).toBeNull();
      expect(
        parseCampaignSnapshot({
          ...snapshot(),
          minDurationSeconds: 180,
          maxDurationSeconds: 181,
        }),
      ).toBeNull();
    });
  });

  describe('toJobCampaignResponse', () => {
    it('returns null when there is no snapshot', () => {
      expect(toJobCampaignResponse(CAMPAIGN_ID, null)).toBeNull();
    });

    it('maps snapshot fields and flags for existing assets', () => {
      expect(toJobCampaignResponse(CAMPAIGN_ID, snapshot())).toEqual({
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
    });

    it('uses the live relation id (null after campaign deletion) and hides file names', () => {
      const response = toJobCampaignResponse(
        null,
        snapshot({
          logoFile: null,
          posterFile: null,
          ctaText: null,
          ctaTiming: 'end',
        }),
      );

      expect(response).toMatchObject({
        id: null,
        hasLogo: false,
        hasPoster: false,
        ctaText: null,
      });
      expect(response).not.toHaveProperty('logoFile');
      expect(response).not.toHaveProperty('posterFile');
      expect(response).not.toHaveProperty('brief');
    });
  });

  describe('toWorkerCampaignPayload', () => {
    it('includes worker fields and omits checklist and campaign id', () => {
      const payload = toWorkerCampaignPayload(
        snapshot({ captionMode: 'template', captionTemplate: '{hook} 🚀' }),
      );

      expect(payload).toEqual({
        name: 'David Noah - TikTok only',
        brief: 'Fokus: podcast.',
        minDurationSeconds: 30,
        maxDurationSeconds: 90,
        requiredHashtags: ['#davidnoah', '#fortiscircle'],
        captionMode: 'template',
        captionTemplate: '{hook} 🚀',
        ctaText: 'Cek Fortis Circle di bio',
        ctaTiming: 'end',
        hookMaxPercent: 20,
        logoFile: 'campaign-logo.png',
        posterFile: 'campaign-poster.jpg',
      });
      expect(payload).not.toHaveProperty('postingChecklist');
      expect(payload).not.toHaveProperty('campaignId');
      expect(payload).not.toHaveProperty('version');
    });
  });
});
