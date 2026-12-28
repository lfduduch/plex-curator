import type { MediaItem } from '../types/media';

const numberFormatter = new Intl.NumberFormat('pt-BR');
const decimalFormatter = new Intl.NumberFormat('pt-BR', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

export function formatNumber(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '0';
  return numberFormatter.format(value);
}

export function pluralize(count: number, singular: string, plural: string): string {
  return `${formatNumber(count)} ${count === 1 ? singular : plural}`;
}

export function getRuntimeMinutes(durationMs: number | null | undefined): number | null {
  if (durationMs == null || !Number.isFinite(durationMs) || durationMs <= 0) return null;
  return Math.round(durationMs / 60000);
}

export function formatRuntime(durationMs: number | null | undefined): string | null {
  const mins = getRuntimeMinutes(durationMs);
  if (mins === null) return null;
  if (mins < 60) return `${mins}m`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m === 0 ? `${h}h` : `${h}h ${m}m`;
}

export function formatRuntimeMinutes(durationMs: number | null | undefined): string | null {
  const mins = getRuntimeMinutes(durationMs);
  return mins === null ? null : `${mins}m`;
}

export function formatBitrate(bitrateKbps: number | null | undefined): string | null {
  if (bitrateKbps == null || !Number.isFinite(bitrateKbps) || bitrateKbps <= 0) return null;
  if (bitrateKbps >= 1000) {
    return `${decimalFormatter.format(bitrateKbps / 1000)} Mbps`;
  }
  return `${formatNumber(Math.round(bitrateKbps))} kbps`;
}

export function formatFileSize(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes <= 0) return '—';
  const gb = bytes / 1_000_000_000;
  if (gb >= 1000) {
    return `${decimalFormatter.format(gb / 1000)} TB`;
  }
  if (gb >= 1) {
    return `${decimalFormatter.format(gb)} GB`;
  }
  const mb = bytes / 1_000_000;
  return `${formatNumber(Math.round(mb))} MB`;
}

export type ResolutionTier = '4k' | '1080p' | '720p' | 'sd' | 'unknown';

export function normalizeResolution(res: string | null | undefined): ResolutionTier {
  if (!res) return 'unknown';
  const v = res.trim().toLowerCase();
  if (v === '4k' || v === '2160' || v === '2160p' || v === 'uhd') return '4k';
  if (v === '1080' || v === '1080p' || v === 'fhd') return '1080p';
  if (v === '720' || v === '720p' || v === 'hd') return '720p';
  if (v === 'sd' || v === '480' || v === '480p' || v === '576' || v === '576p') return 'sd';
  return 'unknown';
}

export function resolutionLabel(res: string | null | undefined): string | null {
  const tier = normalizeResolution(res);
  switch (tier) {
    case '4k':
      return '4K';
    case '1080p':
      return '1080p';
    case '720p':
      return '720p';
    case 'sd':
      return 'SD';
    default:
      return null;
  }
}

export function formatAudioSpec(item: MediaItem): string | null {
  const codec = item.audio_codec?.trim().toUpperCase();
  const ch = item.audio_channels;
  if (!codec && !ch) return null;
  const chLabel =
    ch === 8 ? '7.1' : ch === 6 ? '5.1' : ch === 2 ? '2.0' : ch === 1 ? '1.0' : ch ? `${ch}ch` : null;
  if (codec && chLabel) return `${codec} ${chLabel}`;
  return codec ?? chLabel;
}

export function formatTechSpec(item: MediaItem): string {
  const parts: string[] = [];
  const res = resolutionLabel(item.video_resolution);
  if (res) parts.push(res);
  if (item.video_codec) parts.push(item.video_codec.trim().toUpperCase());
  const bitrate = formatBitrate(item.bitrate_kbps);
  if (bitrate) parts.push(bitrate);
  const mins = formatRuntimeMinutes(item.duration_ms);
  if (mins) parts.push(mins);
  return parts.length > 0 ? parts.join(' · ') : 'Sem dados técnicos';
}

export function formatCompactSpec(item: MediaItem): string {
  const parts: string[] = [];
  const res = resolutionLabel(item.video_resolution);
  if (res) parts.push(res);
  const runtime = formatRuntimeMinutes(item.duration_ms);
  if (runtime) parts.push(runtime);
  return parts.join(' · ');
}

export type DecadeBucket = '2020s' | '2010s' | '2000s' | '1990s' | 'classic' | 'unknown';

export function getDecadeBucket(year: number | null | undefined): DecadeBucket {
  if (year == null || !Number.isFinite(year)) return 'unknown';
  if (year >= 2020) return '2020s';
  if (year >= 2010) return '2010s';
  if (year >= 2000) return '2000s';
  if (year >= 1990) return '1990s';
  return 'classic';
}

export function middleTruncatePath(filePath: string, maxLength = 54): string {
  if (filePath.length <= maxLength) return filePath;
  const keepStart = Math.floor((maxLength - 1) * 0.38);
  const keepEnd = maxLength - 1 - keepStart;
  return `${filePath.slice(0, keepStart)}…${filePath.slice(filePath.length - keepEnd)}`;
}

export function formatIsoDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '—';
  return new Intl.DateTimeFormat('pt-BR', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  }).format(parsed);
}

export interface PosterTheme {
  bgFrom: string;
  bgVia: string;
  bgTo: string;
  accent: string;
  glow: string;
  label: string;
}

const POSTER_THEMES: readonly PosterTheme[] = [
  {
    bgFrom: '#1c140d',
    bgVia: '#2d1c10',
    bgTo: '#0e0c0b',
    accent: '#e5a93b',
    glow: 'rgba(229, 169, 59, 0.24)',
    label: 'TUNGSTEN',
  },
  {
    bgFrom: '#0d1820',
    bgVia: '#142632',
    bgTo: '#090d11',
    accent: '#78b8cc',
    glow: 'rgba(120, 184, 204, 0.22)',
    label: 'NOIR TEAL',
  },
  {
    bgFrom: '#201014',
    bgVia: '#33151c',
    bgTo: '#0e0a0b',
    accent: '#d97a73',
    glow: 'rgba(217, 122, 115, 0.22)',
    label: 'VELVET',
  },
  {
    bgFrom: '#16181c',
    bgVia: '#242830',
    bgTo: '#0c0d10',
    accent: '#c8cfd9',
    glow: 'rgba(200, 207, 217, 0.18)',
    label: 'SILVER',
  },
  {
    bgFrom: '#121b15',
    bgVia: '#1b2b20',
    bgTo: '#0a0e0c',
    accent: '#86b896',
    glow: 'rgba(134, 184, 150, 0.2)',
    label: 'DUSK',
  },
  {
    bgFrom: '#1d160f',
    bgVia: '#302315',
    bgTo: '#0d0b09',
    accent: '#d49a56',
    glow: 'rgba(212, 154, 86, 0.22)',
    label: 'OCHRE',
  },
];

function hashString(input: string): number {
  let hash = 2166136261;
  for (let i = 0; i < input.length; i += 1) {
    hash ^= input.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return Math.abs(hash);
}

const DEFAULT_POSTER_THEME: PosterTheme = {
  bgFrom: '#1c140d',
  bgVia: '#2d1c10',
  bgTo: '#0e0c0b',
  accent: '#e5a93b',
  glow: 'rgba(229, 169, 59, 0.24)',
  label: 'TUNGSTEN',
};

export function buildPosterTheme(item: MediaItem): PosterTheme {
  const haystack = `${item.title} ${item.genres.join(' ')} ${item.summary}`.toLowerCase();
  if (/(tungsten|candle|warm|desert|gold|amber|hong kong|18th)/.test(haystack)) {
    return POSTER_THEMES[0] ?? DEFAULT_POSTER_THEME;
  }
  if (/(sci-fi|noir|cyber|brutalist|blade|space|rain|ocean|neon)/.test(haystack)) {
    return POSTER_THEMES[1] ?? DEFAULT_POSTER_THEME;
  }
  if (/(romance|crimson|horror|passion|opera|blood)/.test(haystack)) {
    return POSTER_THEMES[2] ?? DEFAULT_POSTER_THEME;
  }
  if (/(animation|stop-motion|fantasy|forest|nature|tactile|ghibli)/.test(haystack)) {
    return POSTER_THEMES[4] ?? DEFAULT_POSTER_THEME;
  }
  return (
    POSTER_THEMES[hashString(item.rating_key + item.title) % POSTER_THEMES.length] ??
    DEFAULT_POSTER_THEME
  );
}
