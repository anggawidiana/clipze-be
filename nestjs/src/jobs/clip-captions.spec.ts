import {
  buildCaptionsTxt,
  MISSING_CAPTION_PLACEHOLDER,
} from './clip-captions.js';

const JOB_ID = 'a1b2c3d4e5f6';

interface CaptionClipFixture {
  order: number;
  title: string | null;
  score: number;
  caption: string | null;
  hashtags: string[];
}

function createClip(
  overrides: Partial<CaptionClipFixture> = {},
): CaptionClipFixture {
  return {
    order: 1,
    title: 'Klip uji',
    score: 8,
    caption: null,
    hashtags: [],
    ...overrides,
  };
}

describe('buildCaptionsTxt', () => {
  it('formats clips ordered by order with captions and hashtags', () => {
    const text = buildCaptionsTxt({ id: JOB_ID, title: 'Podcast bisnis' }, [
      createClip({
        order: 2,
        title: 'Kedua',
        score: 9,
        caption: 'Caption kedua.',
        hashtags: ['#bisnis', '#mindset'],
      }),
      createClip({
        order: 1,
        title: 'Pertama',
        score: 8,
        caption: 'Caption pertama.',
        hashtags: ['#satu'],
      }),
    ]);

    expect(text).toBe(
      [
        'CLIPZE - CAPTION POSTING',
        `Job: ${JOB_ID} - Podcast bisnis`,
        'Total klip: 2',
        '='.repeat(60),
        '',
        'Klip 01 - Pertama (skor 8/10)',
        'Caption pertama.',
        '',
        '#satu',
        '',
        '-'.repeat(60),
        '',
        'Klip 02 - Kedua (skor 9/10)',
        'Caption kedua.',
        '',
        '#bisnis #mindset',
        '',
        '-'.repeat(60),
        '',
      ].join('\n'),
    );
  });

  it('uses placeholders and fallback titles for clips without captions', () => {
    const text = buildCaptionsTxt({ id: JOB_ID, title: null }, [
      createClip({
        order: 1,
        title: null,
        score: 7,
        caption: null,
        hashtags: [],
      }),
    ]);

    expect(text).toContain(`Job: ${JOB_ID} - Tanpa judul`);
    expect(text).toContain('Klip 01 - Klip 1 (skor 7/10)');
    expect(text).toContain(
      `Klip 01 - Klip 1 (skor 7/10)\n${MISSING_CAPTION_PLACEHOLDER}\n`,
    );
  });

  it('omits the hashtag line when hashtags are empty', () => {
    const text = buildCaptionsTxt({ id: JOB_ID, title: 'Judul' }, [
      createClip({ caption: 'Caption saja.', hashtags: [] }),
    ]);

    expect(text).toContain(
      'Klip 01 - Klip uji (skor 8/10)\nCaption saja.\n\n' + '-'.repeat(60),
    );
    expect(text).not.toContain(MISSING_CAPTION_PLACEHOLDER);
  });

  it('shows hashtags only when the caption is missing', () => {
    const text = buildCaptionsTxt({ id: JOB_ID, title: 'Judul' }, [
      createClip({ caption: null, hashtags: ['#bisnis', '#mindset'] }),
    ]);

    expect(text).toContain(
      'Klip 01 - Klip uji (skor 8/10)\n#bisnis #mindset\n\n' + '-'.repeat(60),
    );
    expect(text).not.toContain(MISSING_CAPTION_PLACEHOLDER);
  });
});
