import type { MediaItem } from '../types/media';

export type DevDatasetMode = 'live' | 'worst' | 'empty' | 'one' | 'huge';

export function readDevDatasetMode(): DevDatasetMode {
  if (typeof window === 'undefined') return 'live';
  const param = new URLSearchParams(window.location.search).get('data');
  if (param === 'worst' || param === 'empty' || param === 'one' || param === 'huge') {
    return param;
  }
  return 'live';
}

export function writeDevDatasetMode(mode: DevDatasetMode): void {
  if (typeof window === 'undefined') return;
  const url = new URL(window.location.href);
  if (mode === 'live') {
    url.searchParams.delete('data');
  } else {
    url.searchParams.set('data', mode);
  }
  window.history.replaceState({}, '', url.toString());
}

const WORST_CASE_MOVIES: MediaItem[] = [
  {
    rating_key: 'wc-01',
    guid: 'plex://movie/wc-strangelove',
    title: 'Dr. Strangelove or: How I Learned to Stop Worrying and Love the Bomb',
    original_title: 'Dr. Strangelove or: How I Learned to Stop Worrying and Love the Bomb',
    year: 1964,
    library_section: 'Movies',
    summary:
      'An insane American general orders a bombing attack on the Soviet Union, triggering a path to nuclear holocaust that a war room full of politicians and generals frantically tries to stop inside Ken Adam’s iconic geometric expressionist war room.',
    tagline: 'The hot-line suspense comedy with stark chiaroscuro lighting.',
    genres: ['Comedy', 'War', 'Satire', 'Classic', 'Black & White'],
    directors: ['Stanley Kubrick'],
    actors: ['Peter Sellers', 'George C. Scott', 'Sterling Hayden', 'Keenan Wynn', 'Slim Pickens'],
    studio: 'Hawk Films / Columbia Pictures Corporation International',
    duration_ms: 5700000,
    content_rating: 'PG',
    audience_rating: 8.4,
    thumb_url: null,
    art_url: null,
    view_count: 0,
    last_viewed_at: null,
    added_at: '2024-01-12T10:00:00Z',
    updated_at: '2024-01-12T10:00:00Z',
    video_resolution: '4k',
    video_codec: 'hevc',
    bitrate_kbps: 48900,
    audio_codec: 'dts-hd ma',
    audio_channels: 6,
    file_size_bytes: 98400000000,
    file_paths: [
      '/mnt/nas_storage_01/media_archive/Movies_4K_Remux_HDR_Reference/Dr.Strangelove.or.How.I.Learned.to.Stop.Worrying.and.Love.the.Bomb.1964.2160p.UHD.BluRay.REMUX.HEVC.DTS-HD.MA.5.1-GROUPNAME.mkv',
      '/mnt/nas_storage_01/media_archive/Movies_1080p_Backup/Dr.Strangelove.1964.1080p.Criterion.mkv',
    ],
  },
  {
    rating_key: 'wc-02',
    guid: null,
    title: 'M',
    original_title: 'M — Eine Stadt sucht einen Mörder',
    year: 1931,
    library_section: 'Movies',
    summary: '',
    tagline: null,
    genres: [],
    directors: [],
    actors: [],
    studio: null,
    duration_ms: 0,
    content_rating: null,
    audience_rating: null,
    thumb_url: null,
    art_url: null,
    view_count: 0,
    last_viewed_at: null,
    added_at: '2023-05-02T08:00:00Z',
    updated_at: '2023-05-02T08:00:00Z',
    video_resolution: 'sd',
    video_codec: 'mpeg4',
    bitrate_kbps: 1450,
    audio_codec: 'mp3',
    audio_channels: 1,
    file_size_bytes: 720000000,
    file_paths: ['/media/unmatched/M_1931_DVDrip_XviD.avi'],
  },
  {
    rating_key: 'wc-03',
    guid: 'plex://movie/wc-cjk',
    title: '花樣年華 · In the Mood for Love (Restauração 4K Tungstênio & Corredores)',
    original_title: 'Fa yeung nin wah / 花樣年華',
    year: 2000,
    library_section: 'Movies',
    summary:
      'Fotografia em tungstênio quente 3200K por Christopher Doyle e Mark Lee Ping-bing, com enquadramentos claustrofóbicos, tecidos táteis e câmera lenta hipnótica.',
    tagline: 'Luz quente, silêncio e cor saturada.',
    genres: ['Drama', 'Romance'],
    directors: ['Wong Kar-wai'],
    actors: ['Tony Leung Chiu-wai', 'Maggie Cheung'],
    studio: 'Jet Tone',
    duration_ms: 5880000,
    content_rating: 'PG',
    audience_rating: 8.9,
    thumb_url: null,
    art_url: null,
    view_count: 14,
    last_viewed_at: '2026-11-01T23:00:00Z',
    added_at: '2024-02-10T12:00:00Z',
    updated_at: '2026-11-01T23:00:00Z',
    video_resolution: '720p',
    video_codec: 'h264',
    bitrate_kbps: 3100,
    audio_codec: 'aac',
    audio_channels: 2,
    file_size_bytes: 2400000000,
    file_paths: ['/media/Movies/InTheMoodForLove_720p.mp4'],
  },
  {
    rating_key: 'wc-04',
    guid: 'plex://movie/wc-unbreakable',
    title: 'SUPERLONGTITLEWITHOUTSPACESFOROVERFLOWTESTING2049DIRECTORSCUTEDITION',
    original_title: null,
    year: null,
    library_section: 'Movies',
    summary:
      'UnbreakableStringTest_https://plex-curator.local/assets/very/long/reference/path/without/spaces/to/verify/overflow-wrap-anywhere-works-everywhere.',
    tagline: null,
    genres: ['Sci-Fi', 'Experimental'],
    directors: ['Jean-Pierre Jeunet', 'Marc Caro', 'Christopher Nolan', 'Denis Villeneuve'],
    actors: [],
    studio: null,
    duration_ms: 14520000,
    content_rating: null,
    audience_rating: 7.4,
    thumb_url: null,
    art_url: null,
    view_count: 1,
    last_viewed_at: '2026-01-01T00:00:00Z',
    added_at: '2025-01-01T00:00:00Z',
    updated_at: '2025-01-01T00:00:00Z',
    video_resolution: null,
    video_codec: null,
    bitrate_kbps: null,
    audio_codec: null,
    audio_channels: null,
    file_size_bytes: 0,
    file_paths: [],
  },
];

function buildHugeDataset(seed: MediaItem[]): MediaItem[] {
  const base = seed.length > 0 ? seed : WORST_CASE_MOVIES;
  const out: MediaItem[] = [];
  for (let i = 0; i < 1000; i += 1) {
    const template = base[i % base.length];
    if (!template) continue;
    out.push({
      ...template,
      rating_key: `huge-${i + 1}`,
      title: i < base.length ? template.title : `${template.title} · Cópia #${i + 1}`,
      view_count: i % 3 === 0 ? 0 : (i % 5) + 1,
    });
  }
  return out;
}

export function applyDevDatasetMode(liveItems: MediaItem[], mode: DevDatasetMode): MediaItem[] {
  switch (mode) {
    case 'worst':
      return WORST_CASE_MOVIES;
    case 'empty':
      return [];
    case 'one': {
      const single = liveItems[0] ?? WORST_CASE_MOVIES[0];
      return single ? [single] : [];
    }
    case 'huge':
      return buildHugeDataset(liveItems);
    case 'live':
    default:
      return liveItems;
  }
}
