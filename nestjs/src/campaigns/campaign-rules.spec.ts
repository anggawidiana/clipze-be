import { BadRequestException } from '@nestjs/common';
import {
  buildCampaignValues,
  CAMPAIGN_MESSAGES,
  mergeCampaignValues,
  normalizeCaptionTemplate,
  normalizeCtaText,
  normalizeCtaTiming,
  normalizeDurationRange,
  normalizeHookMaxPercent,
  normalizePostingChecklist,
  normalizeRequiredHashtags,
  type CampaignValues,
} from './campaign-rules.js';

function baseInput(): Record<string, unknown> {
  return {
    name: '  David Noah - TikTok only  ',
    brief: '  Fokus: podcast.\nWajib: sebut nama tamu.  ',
    minDurationSeconds: 30,
    maxDurationSeconds: 90,
  };
}

function baseValues(overrides: Partial<CampaignValues> = {}): CampaignValues {
  return {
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
    ...overrides,
  };
}

function catchError(fn: () => unknown): BadRequestException {
  try {
    fn();
  } catch (error) {
    if (error instanceof BadRequestException) {
      return error;
    }

    throw error;
  }

  throw new Error('Expected BadRequestException');
}

describe('campaign-rules', () => {
  describe('buildCampaignValues', () => {
    it('trims name and brief and applies defaults', () => {
      const values = buildCampaignValues(baseInput());

      expect(values).toEqual({
        name: 'David Noah - TikTok only',
        brief: 'Fokus: podcast.\nWajib: sebut nama tamu.',
        minDurationSeconds: 30,
        maxDurationSeconds: 90,
        requiredHashtags: [],
        captionMode: 'ai',
        captionTemplate: null,
        ctaText: null,
        ctaTiming: 'end',
        hookMaxPercent: null,
        postingChecklist: [],
      });
    });

    it('accepts numeric strings from multipart', () => {
      const values = buildCampaignValues({
        ...baseInput(),
        minDurationSeconds: '15',
        maxDurationSeconds: '45',
        hookMaxPercent: '25',
      });

      expect(values.minDurationSeconds).toBe(15);
      expect(values.maxDurationSeconds).toBe(45);
      expect(values.hookMaxPercent).toBe(25);
    });

    it.each([
      [
        'missing name',
        { ...baseInput(), name: undefined },
        CAMPAIGN_MESSAGES.nameRequired,
      ],
      [
        'blank name',
        { ...baseInput(), name: '   ' },
        CAMPAIGN_MESSAGES.nameRequired,
      ],
      [
        '82-char name',
        { ...baseInput(), name: 'a'.repeat(81) },
        CAMPAIGN_MESSAGES.nameTooLong,
      ],
    ])('rejects %s', (_label, input, message) => {
      expect(
        catchError(() => buildCampaignValues(input)).getResponse(),
      ).toMatchObject({
        message,
      });
    });

    it.each([
      ['missing brief', { ...baseInput(), brief: undefined }],
      ['blank brief', { ...baseInput(), brief: ' \n ' }],
      ['4001-char brief', { ...baseInput(), brief: 'a'.repeat(4001) }],
    ])('rejects %s', (_label, input) => {
      const error = catchError(() => buildCampaignValues(input));

      expect([
        CAMPAIGN_MESSAGES.briefRequired,
        CAMPAIGN_MESSAGES.briefTooLong,
      ]).toContain((error.getResponse() as { message: string }).message);
    });

    it('accepts boundary lengths for name and brief', () => {
      const values = buildCampaignValues({
        ...baseInput(),
        name: 'a'.repeat(80),
        brief: 'b'.repeat(4000),
      });

      expect(values.name).toHaveLength(80);
      expect(values.brief).toHaveLength(4000);
    });
  });

  describe('normalizeDurationRange', () => {
    it.each([
      [5, 6],
      [179, 180],
      [30, 90],
    ])('accepts min=%s max=%s', (min, max) => {
      expect(normalizeDurationRange(min, max)).toEqual({
        minDurationSeconds: min,
        maxDurationSeconds: max,
      });
    });

    it('treats min === max as out of order', () => {
      expect(
        catchError(() => normalizeDurationRange(30, 30)).getResponse(),
      ).toMatchObject({
        message: CAMPAIGN_MESSAGES.durationOrder,
      });
    });

    it.each([
      [4, 30],
      [5, 181],
      [30, 20],
      [30.5, 90],
      ['abc', 90],
      [null, 90],
      [30, undefined],
    ])('rejects min=%j max=%j', (min, max) => {
      expect(
        catchError(() => normalizeDurationRange(min, max)).getResponse(),
      ).toMatchObject({
        message: expect.stringMatching(
          /^(Durasi campaign harus antara 5 dan 180 detik\.|Durasi minimum harus lebih kecil dari durasi maksimum\.)$/,
        ),
      });
    });
  });

  describe('normalizeRequiredHashtags', () => {
    it('adds the hash prefix, lowercases, trims, and dedupes in order', () => {
      expect(
        normalizeRequiredHashtags([
          '#DavidNoah',
          'fortiscircle',
          '#davidnoah',
          '  #Fortis_Circle  ',
        ]),
      ).toEqual(['#davidnoah', '#fortiscircle', '#fortis_circle']);
    });

    it('returns an empty array for null/undefined', () => {
      expect(normalizeRequiredHashtags(undefined)).toEqual([]);
      expect(normalizeRequiredHashtags(null)).toEqual([]);
    });

    it('accepts unicode letters, numbers, and underscores', () => {
      expect(normalizeRequiredHashtags(['#kopi_enak', '#café2026'])).toEqual([
        '#kopi_enak',
        '#café2026',
      ]);
    });

    it.each([
      ['with spaces', ['#bad tag']],
      ['empty hash', ['#']],
      ['31 chars', [`#${'a'.repeat(31)}`]],
      ['punctuation', ['#bad-tag']],
      ['not an array', '#davidnoah'],
      ['non-string item', [42]],
    ])('rejects invalid input: %s', (_label, value) => {
      const error = catchError(() => normalizeRequiredHashtags(value));

      expect(error).toBeInstanceOf(BadRequestException);
    });

    it('mentions the offending hashtag in the message', () => {
      expect(
        catchError(() => normalizeRequiredHashtags(['#bad tag'])).getResponse(),
      ).toMatchObject({
        message:
          'Hashtag tidak valid: #bad tag. Gunakan huruf, angka, atau underscore maksimal 30 karakter setelah #.',
      });
    });

    it('rejects more than 10 unique hashtags', () => {
      const eleven = Array.from({ length: 11 }, (_, index) => `#tag${index}`);

      expect(
        catchError(() => normalizeRequiredHashtags(eleven)).getResponse(),
      ).toMatchObject({
        message: CAMPAIGN_MESSAGES.hashtag,
      });
    });

    it('accepts 10 hashtags and collapses duplicates before counting', () => {
      const ten = Array.from({ length: 10 }, (_, index) => `#tag${index}`);

      expect(normalizeRequiredHashtags(ten)).toHaveLength(10);
      expect(normalizeRequiredHashtags([...ten, '#tag0'])).toHaveLength(10);
    });
  });

  describe('caption mode and template', () => {
    it('defaults captionMode to ai', () => {
      expect(buildCampaignValues(baseInput()).captionMode).toBe('ai');
    });

    it('rejects an unknown captionMode', () => {
      expect(
        catchError(() =>
          buildCampaignValues({ ...baseInput(), captionMode: 'magic' }),
        ).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.captionMode });
    });

    it('forces captionTemplate to null in ai mode', () => {
      expect(normalizeCaptionTemplate('{hook}\n\nHalo', 'ai')).toBeNull();
    });

    it('requires a non-empty template in template mode', () => {
      expect(
        catchError(() =>
          normalizeCaptionTemplate('   \n ', 'template'),
        ).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.captionTemplateRequired });
      expect(
        catchError(() =>
          normalizeCaptionTemplate(undefined, 'template'),
        ).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.captionTemplateRequired });
    });

    it('preserves newlines, double spaces, and emoji in template mode', () => {
      expect(
        normalizeCaptionTemplate('  {hook} 🚀\n\nBaris  dua\n', 'template'),
      ).toBe('{hook} 🚀\n\nBaris  dua');
    });

    it('rejects templates longer than 1000 characters', () => {
      expect(
        catchError(() =>
          normalizeCaptionTemplate('a'.repeat(1001), 'template'),
        ).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.captionTemplateTooLong });
      expect(
        normalizeCaptionTemplate('a'.repeat(1000), 'template'),
      ).toHaveLength(1000);
    });
  });

  describe('ctaText and ctaTiming', () => {
    it('returns null for empty or missing values', () => {
      expect(normalizeCtaText(undefined)).toBeNull();
      expect(normalizeCtaText(null)).toBeNull();
      expect(normalizeCtaText('   ')).toBeNull();
    });

    it('collapses newlines and whitespace into single spaces', () => {
      expect(normalizeCtaText('  Cek   kini\n\ndi bio\tkami ')).toBe(
        'Cek kini di bio kami',
      );
    });

    it('strips emoji and symbol characters', () => {
      expect(normalizeCtaText('Cek 🔥 promo ✨ di bio ➡️')).toBe(
        'Cek promo di bio',
      );
    });

    it('returns null when nothing remains after stripping symbols', () => {
      expect(normalizeCtaText('🔥✨🚀')).toBeNull();
    });

    it('rejects text longer than 160 characters', () => {
      expect(
        catchError(() => normalizeCtaText('a'.repeat(161))).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.ctaTooLong });
      expect(normalizeCtaText('a'.repeat(160))).toHaveLength(160);
    });

    it('defaults ctaTiming to end and forces end when ctaText is null', () => {
      expect(normalizeCtaTiming(undefined, 'Cek bio')).toBe('end');
      expect(normalizeCtaTiming('full', 'Cek bio')).toBe('full');
      expect(normalizeCtaTiming('full', null)).toBe('end');
    });

    it('rejects an unknown ctaTiming', () => {
      expect(
        catchError(() => normalizeCtaTiming('middle', 'Cek bio')).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.ctaTiming });
    });
  });

  describe('normalizeHookMaxPercent', () => {
    it.each([10, 20, 100, '20'])('accepts %j', (value) => {
      expect(normalizeHookMaxPercent(value)).toBe(Number(value));
    });

    it.each([undefined, null, ''])('returns null for %j', (value) => {
      expect(normalizeHookMaxPercent(value)).toBeNull();
    });

    it.each([9, 101, 12.5, 'abc', 0])('rejects %j', (value) => {
      expect(
        catchError(() => normalizeHookMaxPercent(value)).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.hookMaxPercent });
    });
  });

  describe('normalizePostingChecklist', () => {
    it('trims items and drops empty ones', () => {
      expect(
        normalizePostingChecklist([' Tag akun ', '', '   ', 'Link bio']),
      ).toEqual(['Tag akun', 'Link bio']);
    });

    it('returns an empty array for null/undefined', () => {
      expect(normalizePostingChecklist(undefined)).toEqual([]);
      expect(normalizePostingChecklist(null)).toEqual([]);
    });

    it('rejects non-arrays and non-string items', () => {
      expect(
        catchError(() => normalizePostingChecklist('Tag akun')).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.checklist });
      expect(
        catchError(() => normalizePostingChecklist([1])).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.checklist });
    });

    it('rejects items longer than 200 characters', () => {
      expect(
        catchError(() =>
          normalizePostingChecklist(['a'.repeat(201)]),
        ).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.checklist });
      expect(normalizePostingChecklist(['a'.repeat(200)])).toEqual([
        'a'.repeat(200),
      ]);
    });

    it('rejects more than 10 items after dropping empty ones', () => {
      const eleven = Array.from({ length: 11 }, (_, index) => `item ${index}`);

      expect(
        catchError(() => normalizePostingChecklist(eleven)).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.checklist });
      expect(
        normalizePostingChecklist([...eleven.slice(0, 10), '  ']),
      ).toHaveLength(10);
    });
  });

  describe('mergeCampaignValues', () => {
    it('keeps existing values for fields not present in the patch', () => {
      const merged = mergeCampaignValues(baseValues(), {});

      expect(merged).toEqual(baseValues());
    });

    it('applies a partial patch without touching other fields', () => {
      const merged = mergeCampaignValues(baseValues(), {
        ctaText: '  CTA baru  ',
      });

      expect(merged.ctaText).toBe('CTA baru');
      expect(merged.name).toBe('David Noah - TikTok only');
      expect(merged.requiredHashtags).toEqual(['#davidnoah', '#fortiscircle']);
      expect(merged.postingChecklist).toEqual(['Tag akun @davidnoah']);
    });

    it('clears the template when switching to ai mode', () => {
      const template = baseValues({
        captionMode: 'template',
        captionTemplate: '{hook}\n\nHalo',
      });
      const merged = mergeCampaignValues(template, { captionMode: 'ai' });

      expect(merged.captionMode).toBe('ai');
      expect(merged.captionTemplate).toBeNull();
    });

    it('requires a template when switching to template mode without one', () => {
      expect(
        catchError(() =>
          mergeCampaignValues(baseValues(), { captionMode: 'template' }),
        ).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.captionTemplateRequired });
    });

    it('keeps an existing template when updating other fields in template mode', () => {
      const template = baseValues({
        captionMode: 'template',
        captionTemplate: '{hook}\n\nHalo',
      });
      const merged = mergeCampaignValues(template, { name: 'Nama baru' });

      expect(merged.captionMode).toBe('template');
      expect(merged.captionTemplate).toBe('{hook}\n\nHalo');
    });

    it('clears ctaText when null is sent and forces ctaTiming to end', () => {
      const full = baseValues({ ctaTiming: 'full' });
      const merged = mergeCampaignValues(full, { ctaText: null });

      expect(merged.ctaText).toBeNull();
      expect(merged.ctaTiming).toBe('end');
    });

    it('validates the cross-field range for a partial update', () => {
      expect(
        catchError(() =>
          mergeCampaignValues(baseValues(), { minDurationSeconds: 90 }),
        ).getResponse(),
      ).toMatchObject({ message: CAMPAIGN_MESSAGES.durationOrder });
    });

    it('clears hookMaxPercent with null', () => {
      const merged = mergeCampaignValues(baseValues(), {
        hookMaxPercent: null,
      });

      expect(merged.hookMaxPercent).toBeNull();
    });

    it('replaces arrays atomically', () => {
      const merged = mergeCampaignValues(baseValues(), {
        requiredHashtags: ['#baru'],
        postingChecklist: [],
      });

      expect(merged.requiredHashtags).toEqual(['#baru']);
      expect(merged.postingChecklist).toEqual([]);
    });
  });
});
