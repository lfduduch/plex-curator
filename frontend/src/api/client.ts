import type { HealthResponse, MoviesResponse, SyncResponse } from '../types/media';
import type {
  AppConfigResponse,
  AppStatusResponse,
  DownloadJob,
  DownloadOptionsResponse,
  EpisodeDetail,
  ExploreResponse,
  HomeFeedResponse,
  InboxResponse,
  LibraryStorageResponse,
  QualityPreset,
  RichDetailsResponse,
  SearchResponse,
  StartHomeDownloadResponse,
} from '../types/curator';

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

function getCsrfToken(): string {
  if (typeof document === 'undefined') return '';
  const meta = document.querySelector<HTMLMetaElement>('meta[name="pc-csrf"]');
  if (meta?.content) return meta.content;
  const match = document.cookie.match(/(?:^|;\s*)pc_csrf=([^;]+)/);
  return match && match[1] ? decodeURIComponent(match[1]) : '';
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const csrf = getCsrfToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(csrf ? { 'X-PC-Token': csrf } : {}),
    ...((init?.headers as Record<string, string> | undefined) ?? {}),
  };

  const response = await fetch(url, {
    ...init,
    headers,
    credentials: 'same-origin',
  });

  const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
  if (!response.ok) {
    const det = data.detail;
    const code =
      typeof det === 'object' && det && 'code' in det
        ? String((det as { code: unknown }).code)
        : undefined;
    const msg =
      typeof det === 'string'
        ? det
        : typeof det === 'object' && det && 'message' in det
          ? String((det as { message: unknown }).message)
          : `API ${response.status}: ${response.statusText}`;
    throw new ApiError(msg, response.status, code);
  }
  return data as T;
}

export function resolveImageUrl(path: string | null | undefined): string | null {
  if (!path) return null;
  const trimmed = path.trim();
  if (!trimmed) return null;
  if (
    trimmed.startsWith('http://') ||
    trimmed.startsWith('https://') ||
    trimmed.startsWith('data:image/') ||
    trimmed.startsWith('/api/plex/image')
  ) {
    return trimmed;
  }
  if (trimmed.startsWith('/library/') || trimmed.startsWith('/photo/')) {
    return `/api/plex/image?path=${encodeURIComponent(trimmed)}`;
  }
  return null;
}

// --- Core Plex Curator Backend API (backend/app.py) ---

export function getStatus(): Promise<AppStatusResponse> {
  return fetchJson<AppStatusResponse>('/api/status');
}

export function getHomeFeed(refresh = false): Promise<HomeFeedResponse> {
  return fetchJson<HomeFeedResponse>(refresh ? '/api/home?refresh=true' : '/api/home');
}

export function getExplorePage(params: {
  page?: number;
  mediaType?: 'all' | 'movie' | 'show';
  collection?: 'recommended' | 'trending' | 'must_watch';
  genre?: string;
  sort?: 'recommended' | 'latest' | 'year' | 'alpha' | 'rating' | 'trending';
  minRating?: number;
  pageSize?: number;
}): Promise<ExploreResponse> {
  const q = new URLSearchParams();
  q.set('page', String(params.page ?? 1));
  q.set('media_type', params.mediaType ?? 'all');
  q.set('collection', params.collection ?? 'recommended');
  if (params.genre) q.set('genre', params.genre);
  q.set('sort', params.sort ?? 'recommended');
  if (params.minRating && params.minRating > 0) q.set('min_rating', String(params.minRating));
  q.set('page_size', String(params.pageSize ?? 24));
  return fetchJson<ExploreResponse>(`/api/explore?${q.toString()}`);
}

export function getRichDetails(params: {
  title: string;
  mediaType?: string;
  year?: number | null;
  ratingKey?: string | null;
  guidId?: string | null;
  originalTitle?: string | null;
  imdbId?: string | null;
}): Promise<RichDetailsResponse> {
  const q = new URLSearchParams();
  q.set('title', params.title);
  q.set('media_type', params.mediaType === 'show' ? 'show' : 'movie');
  if (params.year) q.set('year', String(params.year));
  if (params.ratingKey) q.set('rating_key', params.ratingKey);
  if (params.guidId) q.set('guid_id', params.guidId);
  if (params.originalTitle) q.set('original_title', params.originalTitle);
  if (params.imdbId) q.set('imdb_id', params.imdbId);
  return fetchJson<RichDetailsResponse>(`/api/details?${q.toString()}`);
}

export function getSeasonEpisodes(params: {
  seasonKey: string;
  showTitle: string;
  seasonNumber: number;
}): Promise<{ season_number: number; episodes: EpisodeDetail[] }> {
  const q = new URLSearchParams({
    season_key: params.seasonKey,
    show_title: params.showTitle,
    season_number: String(params.seasonNumber),
  });
  return fetchJson(`/api/details/season?${q.toString()}`);
}

export function getTrailer(params: {
  title: string;
  year?: number | null;
  mediaType?: string;
}): Promise<{
  video_id?: string | null;
  youtube_id?: string | null;
  embed_url?: string | null;
  watch_url?: string | null;
  search_url?: string | null;
}> {
  const q = new URLSearchParams({
    title: params.title,
    media_type: params.mediaType === 'show' ? 'show' : 'movie',
  });
  if (params.year) q.set('year', String(params.year));
  return fetchJson(`/api/trailer?${q.toString()}`);
}

export function searchUnified(query: string): Promise<SearchResponse> {
  return fetchJson<SearchResponse>(`/api/search?q=${encodeURIComponent(query)}`);
}

export function getLibraryStorage(): Promise<LibraryStorageResponse> {
  return fetchJson<LibraryStorageResponse>('/api/library/storage');
}

export function scanPlexShows(): Promise<Record<string, unknown>> {
  return fetchJson('/api/shows/scan', { method: 'POST' });
}

export function getDownloads(live = true): Promise<{ jobs: DownloadJob[] }> {
  return fetchJson(live ? '/api/downloads?live=true' : '/api/downloads');
}

export function pauseDownload(jobId: number | string): Promise<Record<string, unknown>> {
  return fetchJson(`/api/downloads/${jobId}/pause`, { method: 'POST' });
}

export function resumeDownload(
  jobId: number | string,
  allowWithoutVpn = false,
): Promise<Record<string, unknown>> {
  return fetchJson(`/api/downloads/${jobId}/resume`, {
    method: 'POST',
    body: JSON.stringify({ allow_without_vpn: allowWithoutVpn }),
  });
}

export function cancelDownload(jobId: number | string): Promise<Record<string, unknown>> {
  return fetchJson(`/api/downloads/${jobId}/cancel`, { method: 'POST' });
}

export function restartDownload(
  jobId: number | string,
  allowWithoutVpn = false,
): Promise<DownloadJob> {
  return fetchJson<DownloadJob>(`/api/downloads/${jobId}/restart`, {
    method: 'POST',
    body: JSON.stringify({ allow_without_vpn: allowWithoutVpn }),
  });
}

export function openFolder(path: string): Promise<{ ok: boolean; opened: string }> {
  return fetchJson('/api/system/open-folder', {
    method: 'POST',
    body: JSON.stringify({ path }),
  });
}

export function getDownloadOptions(payload: {
  title: string;
  year?: number | null;
  media_type: 'movie' | 'show';
  imdb_id?: string | null;
}): Promise<DownloadOptionsResponse> {
  return fetchJson<DownloadOptionsResponse>('/api/home/download-options', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function startHomeDownload(payload: {
  title: string;
  year?: number | null;
  media_type: 'movie' | 'show';
  imdb_id?: string | null;
  allow_without_vpn?: boolean;
  chosen_candidate_id?: string | null;
  chosen_need_key?: string | null;
  remember_auto_pick?: boolean;
  episode_count?: number;
  episode_offset?: number;
  preferred_resolution?: number | null;
}): Promise<StartHomeDownloadResponse> {
  return fetchJson<StartHomeDownloadResponse>('/api/home/start-download', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function getInbox(): Promise<InboxResponse> {
  return fetchJson<InboxResponse>('/api/inbox');
}

export function runMaintenance(): Promise<Record<string, unknown>> {
  return fetchJson('/api/maintenance/run', { method: 'POST' });
}

export function getConfig(): Promise<AppConfigResponse> {
  return fetchJson<AppConfigResponse>('/api/config');
}

export function applyQualityPreset(preset: QualityPreset | string): Promise<AppConfigResponse> {
  return fetchJson<AppConfigResponse>('/api/config/preset', {
    method: 'POST',
    body: JSON.stringify({ quality_preset: preset }),
  });
}

export function setAutoInstallUpdates(enabled: boolean): Promise<AppConfigResponse> {
  return fetchJson<AppConfigResponse>('/api/config/preset', {
    method: 'POST',
    body: JSON.stringify({ auto_install_updates: enabled }),
  });
}

export function checkForUpdates(): Promise<{
  configured?: boolean;
  current_version?: string;
  latest_version?: string;
  update_available?: boolean;
  release_url?: string;
  message?: string;
}> {
  return fetchJson('/api/update/check');
}

export function applyUpdateNow(): Promise<{
  applied?: boolean;
  restarting?: boolean;
  message?: string;
}> {
  return fetchJson('/api/update/apply', { method: 'POST' });
}

export function completeOnboarding(payload: {
  tv_brand: 'samsung' | 'other';
  quality_preset: QualityPreset;
  download_engine: 'auto' | 'embedded' | 'qbittorrent';
  enable_cleanup: boolean;
  enable_windows_startup: boolean;
}): Promise<{ ok: boolean; config: AppConfigResponse }> {
  return fetchJson('/api/onboarding/complete', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function startPlexOAuth(): Promise<{ pin_id: number; auth_url: string }> {
  return fetchJson('/api/plex/oauth/start', { method: 'POST' });
}

export function pollPlexOAuth(pinId: number): Promise<{
  authorized: boolean;
  reachable?: boolean;
  server_name?: string;
  server_url?: string;
}> {
  return fetchJson(`/api/plex/oauth/poll/${pinId}`);
}

export function autodetectConfig(): Promise<{
  config: AppConfigResponse;
  report?: { plex?: { message?: string } };
}> {
  return fetchJson('/api/config/autodetect', { method: 'POST' });
}

export function rediscoverPlex(): Promise<Record<string, unknown>> {
  return fetchJson('/api/plex/rediscover', { method: 'POST' });
}

// --- Local v2 SQLite Cache Endpoints (kept for scaffold compatibility) ---

export function getHealth(): Promise<HealthResponse> {
  return fetchJson<HealthResponse>('/api/health');
}

export function getMovies(params?: {
  unwatchedOnly?: boolean;
  resolution?: string;
}): Promise<MoviesResponse> {
  const query = new URLSearchParams();
  if (params?.unwatchedOnly) query.set('unwatched_only', 'true');
  if (params?.resolution) query.set('resolution', params.resolution);
  const qs = query.toString();
  return fetchJson<MoviesResponse>(qs ? `/api/movies?${qs}` : '/api/movies');
}

export function syncMockLibrary(): Promise<SyncResponse> {
  return fetchJson<SyncResponse>('/api/sync?mock=true', { method: 'POST' });
}
