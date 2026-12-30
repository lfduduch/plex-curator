export type ImagePreset =
  | 'spotlight'      // 32x48 CSS  (Spotlight search mini-thumb)
  | 'avatar'         // 80x80 CSS  (Cast & Crew circular avatar, face-centered cover)
  | 'poster_sm'      // 96x144 CSS (Curadoria double-feature companion poster)
  | 'poster_card'    // 174x261 CSS rail cards & 176x264 detail drawer poster
  | 'poster_grid'    // 210–256px CSS 5/6-col grid cards (Explore, Library, Curadoria)
  | 'landscape_card' // 248x140 CSS 16:9 Continue Watching card
  | 'episode'        // 296x166 CSS 16:9 Episode still card
  | 'backdrop_card'  // ~820px CSS Curadoria card atmospheric backdrop (30% opacity)
  | 'backdrop_hero'; // Full-bleed 4K Hero Carousel & Detail Drawer backdrop

interface PresetSpec {
  standard: { w: number; h: number };
  hiDpi: { w: number; h: number };
  fit?: 'contain' | 'cover';
}

/**
 * Exact target pixel dimensions per UI slot.
 * - hiDpi tier guarantees razor-sharp pixels on 4K (3840x2160) displays at 100%–200% scaling.
 * - standard tier serves crisp >1.35x oversampled thumbnails on 1x 1080p/1440p displays.
 * Only 2 discrete tiers exist so browser & local SSD cache hit rates stay near 100%.
 */
export const IMAGE_PRESETS: Record<ImagePreset, PresetSpec> = {
  spotlight: {
    standard: { w: 64, h: 96 },
    hiDpi: { w: 96, h: 144 },
  },
  avatar: {
    standard: { w: 120, h: 120 },
    hiDpi: { w: 180, h: 180 },
    fit: 'cover',
  },
  poster_sm: {
    standard: { w: 160, h: 240 },
    hiDpi: { w: 240, h: 360 },
  },
  poster_card: {
    standard: { w: 260, h: 390 },
    hiDpi: { w: 360, h: 540 },
  },
  poster_grid: {
    standard: { w: 340, h: 510 },
    hiDpi: { w: 480, h: 720 },
  },
  landscape_card: {
    standard: { w: 400, h: 225 },
    hiDpi: { w: 560, h: 315 },
  },
  episode: {
    standard: { w: 480, h: 270 },
    hiDpi: { w: 640, h: 360 },
  },
  backdrop_card: {
    standard: { w: 720, h: 405 },
    hiDpi: { w: 960, h: 540 },
  },
  backdrop_hero: {
    standard: { w: 1280, h: 720 },
    hiDpi: { w: 1920, h: 1080 },
  },
};

const PROXY_ALLOWED_HOST_SUFFIXES = [
  'plex.tv',
  'justwatch.com',
  'tmdb.org',
  'thetvdb.com',
  'tvmaze.com',
  'media-amazon.com',
  'fanart.tv',
  'gracenote.com',
] as const;

function isHiDpiDisplay(): boolean {
  if (typeof window === 'undefined') return true;
  const dpr = window.devicePixelRatio || 1;
  const screenW = window.screen?.width ?? window.innerWidth ?? 1920;
  return dpr > 1.25 || screenW >= 2560;
}

function isProxyableRemoteUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== 'https:') return false;
    const host = parsed.hostname.toLowerCase().replace(/\.$/, '');
    return PROXY_ALLOWED_HOST_SUFFIXES.some(
      (suffix) => host === suffix || host.endsWith(`.${suffix}`),
    );
  } catch {
    return false;
  }
}

/**
 * If a TMDB URL requests `/t/p/original/...`, pre-downsize the upstream path to the
 * smallest TMDB native bucket >= target width so the backend downloads kilobytes instead of megabytes.
 */
function downsizeTmdbSourceUrl(rawUrl: string, targetWidth: number): string {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.hostname.toLowerCase() !== 'image.tmdb.org') return rawUrl;
    const match = parsed.pathname.match(/^\/t\/p\/(original|w\d+)(\/.+)$/i);
    if (!match) return rawUrl;
    const suffix = match[2];
    let bucket = 'w1280';
    if (targetWidth <= 185) bucket = 'w185';
    else if (targetWidth <= 342) bucket = 'w342';
    else if (targetWidth <= 500) bucket = 'w500';
    else if (targetWidth <= 780) bucket = 'w780';
    else if (targetWidth <= 1280) bucket = 'w1280';
    else bucket = 'original';
    parsed.pathname = `/t/p/${bucket}${suffix}`;
    return parsed.toString();
  } catch {
    return rawUrl;
  }
}

export function getPresetDimensions(
  preset: ImagePreset,
  hiDpi: boolean = isHiDpiDisplay(),
): { w: number; h: number; fit: 'contain' | 'cover' } {
  const spec = IMAGE_PRESETS[preset];
  const dims = hiDpi ? spec.hiDpi : spec.standard;
  return { w: dims.w, h: dims.h, fit: spec.fit ?? 'contain' };
}

/**
 * Resolve any Plex local path, /api/plex/image URL, or external artwork URL
 * to an optimized, preset-sized WebP endpoint URL.
 */
export function resolveImageUrl(
  path: string | null | undefined,
  preset: ImagePreset = 'poster_card',
  options?: { hiDpi?: boolean },
): string | null {
  if (!path) return null;
  const trimmed = path.trim();
  if (!trimmed) return null;

  if (trimmed.startsWith('data:image/')) {
    return trimmed;
  }

  const { w, h, fit } = getPresetDimensions(preset, options?.hiDpi);

  // Local Plex image proxy URL already formatted by backend -> apply slot preset dimensions
  if (trimmed.startsWith('/api/plex/image')) {
    try {
      const parsed = new URL(trimmed, 'http://localhost');
      const plexPath = parsed.searchParams.get('path');
      if (!plexPath) return trimmed;
      const q = new URLSearchParams({
        path: plexPath,
        w: String(w),
        h: String(h),
      });
      if (fit === 'cover') q.set('fit', 'cover');
      return `/api/plex/image?${q.toString()}`;
    } catch {
      return trimmed;
    }
  }

  // Already routed through our generic image optimizer -> update dimensions if needed
  if (trimmed.startsWith('/api/image/proxy')) {
    try {
      const parsed = new URL(trimmed, 'http://localhost');
      const innerUrl = parsed.searchParams.get('url');
      if (!innerUrl) return trimmed;
      const q = new URLSearchParams({
        url: innerUrl,
        w: String(w),
        h: String(h),
      });
      if (fit === 'cover') q.set('fit', 'cover');
      return `/api/image/proxy?${q.toString()}`;
    } catch {
      return trimmed;
    }
  }

  // Raw Plex metadata path -> route through /api/plex/image with preset size
  if (trimmed.startsWith('/library/') || trimmed.startsWith('/photo/')) {
    const q = new URLSearchParams({
      path: trimmed,
      w: String(w),
      h: String(h),
    });
    if (fit === 'cover') q.set('fit', 'cover');
    return `/api/plex/image?${q.toString()}`;
  }

  // External artwork URL -> route allowlisted CDNs through backend WebP optimizer + SSD cache
  if (trimmed.startsWith('https://') || trimmed.startsWith('http://')) {
    if (isProxyableRemoteUrl(trimmed)) {
      const upstream = downsizeTmdbSourceUrl(trimmed, w);
      const q = new URLSearchParams({
        url: upstream,
        w: String(w),
        h: String(h),
      });
      if (fit === 'cover') q.set('fit', 'cover');
      return `/api/image/proxy?${q.toString()}`;
    }
    return trimmed;
  }

  return null;
}
