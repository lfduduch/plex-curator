export interface MediaRatings {
  imdb?: number | null;
  rt_critic?: number | null;
  rt_audience?: number | null;
  tmdb?: number | null;
}

export interface DiscoverItem {
  rating_key?: string | null;
  key?: string | null;
  guid_id?: string | null;
  imdb_id?: string | null;
  title: string;
  original_title?: string | null;
  year?: number | null;
  media_type?: 'movie' | 'show' | string;
  poster_url?: string | null;
  art_url?: string | null;
  thumb?: string | null;
  summary?: string;
  genres?: string[];
  ratings?: MediaRatings;
  imdb_rating?: number | null;
  rt_critic?: number | null;
  rt_audience?: number | null;
  hype?: boolean;
  match_score?: number | null;
  reason?: string | null;
  rank?: number | null;
  in_library?: boolean;
  in_plex?: boolean;
  watched?: boolean;
  file_path?: string | null;
  status_label?: string | null;
  badge?: string | null;
  progress_pct?: number | null;
  // Upcoming fields
  is_upcoming?: boolean;
  season_label?: string | null;
  release_date?: string | null;
  release_date_br?: string | null;
  release_date_full_br?: string | null;
  countdown_label?: string | null;
  days_until?: number | null;
  release_channel?: 'cinema' | 'vod' | string | null;
  release_channel_label?: string | null;
  release_provider?: string | null;
}

export interface GenreRef {
  slug: string;
  label: string;
  score?: number;
}

export interface TasteProfile {
  total_movies: number;
  total_shows: number;
  watched_movies: number;
  watched_shows: number;
  top_genres: GenreRef[];
  seed_titles: string[];
}

export interface GenreLane {
  title: string;
  slug: string;
  items: DiscoverItem[];
}

export interface HomeFeedResponse {
  generated_at?: string;
  plex_server_offline?: boolean;
  plex_server_error?: string | null;
  taste_profile?: TasteProfile | null;
  hero_slides: DiscoverItem[];
  continue_and_recent: DiscoverItem[];
  in_my_plex?: DiscoverItem[];
  owned_titles?: string[];
  trending_now: DiscoverItem[];
  top_10_movies: DiscoverItem[];
  top_10_shows: DiscoverItem[];
  coming_soon: DiscoverItem[];
  genre_lanes: GenreLane[];
  available_genres: GenreRef[];
  top_shows?: DiscoverItem[];
  top_movies?: DiscoverItem[];
  recent_acclaimed?: DiscoverItem[];
  explore_initial?: DiscoverItem[];
  explore_has_more?: boolean;
}

export interface ExploreResponse {
  items: DiscoverItem[];
  page: number;
  has_more: boolean;
  total?: number;
  taste_profile?: TasteProfile | null;
}

export interface SeasonSummary {
  season_number: number;
  title?: string;
  season_key?: string;
  episode_count?: number;
}

export interface CastMember {
  name: string;
  role?: string | null;
  thumb?: string | null;
}

export interface ReviewItem {
  author?: string | null;
  source?: string | null;
  fresh?: boolean | null;
  critic_score?: string | number | null;
  verdict?: string | null;
  text: string;
  link?: string | null;
}

export interface EpisodeDetail {
  episode_number: number;
  season_number: number;
  title: string;
  summary?: string;
  duration_minutes?: number | null;
  aired_at?: string | null;
  release_date_br?: string | null;
  thumb_url?: string | null;
  thumb?: string | null;
  watched?: boolean;
  in_library?: boolean;
}

export interface RichDetailsResponse {
  title: string;
  original_title?: string | null;
  year?: number | null;
  media_type?: 'movie' | 'show' | string;
  summary?: string;
  tagline?: string | null;
  poster_url?: string | null;
  art_url?: string | null;
  genres?: string[];
  directors?: Array<string | CastMember>;
  cast?: Array<string | CastMember>;
  crew?: Array<string | CastMember>;
  actors?: Array<string | CastMember>;
  studio?: string | null;
  duration_min?: number | null;
  duration_minutes?: number | null;
  content_rating?: string | null;
  release_date?: string | null;
  release_date_br?: string | null;
  ratings?: MediaRatings;
  aggregator_urls?: Record<string, string>;
  reviews?: ReviewItem[];
  seasons?: SeasonSummary[];
  season_count?: number | null;
  episode_count?: number | null;
  initial_episodes?: EpisodeDetail[];
  similar?: DiscoverItem[];
  facts?: Record<string, string | number | null | undefined>;
  in_library?: boolean;
  file_path?: string | null;
  imdb_id?: string | null;
  guid_id?: string | null;
  rating_key?: string | null;
}

export interface DownloadCandidate {
  title: string;
  size_gb?: number;
  seeders?: number;
  resolution?: number;
  hdr_type?: string;
  score?: number;
  source?: string;
  magnet?: string;
  download_url?: string;
  recommended?: boolean;
  rejected_reason?: string | null;
}

export interface StorageFile {
  path: string;
  size_gb?: number;
  resolution?: string | number | null;
  video_codec?: string | null;
}

export interface StorageMovie {
  rating_key?: string;
  title: string;
  original_title?: string | null;
  year?: number | null;
  poster_url?: string | null;
  thumb?: string | null;
  watched?: boolean;
  size_gb?: number;
  resolution?: string | number | null;
  files?: StorageFile[];
}

export interface StorageShow {
  rating_key?: string;
  title: string;
  original_title?: string | null;
  year?: number | null;
  poster_url?: string | null;
  thumb?: string | null;
  size_gb?: number;
  episode_count?: number;
  watched_count?: number;
  seasons?: Array<{
    season_number: number;
    episodes?: Array<{
      episode_number: number;
      title?: string;
      watched?: boolean;
      files?: StorageFile[];
    }>;
  }>;
}

export interface LibraryStorageResponse {
  movies: StorageMovie[];
  shows: StorageShow[];
}

export interface DownloadJob {
  id: number | string;
  show_title: string;
  episode_code?: string | null;
  media_type?: string;
  release_title?: string;
  status: string;
  progress?: number;
  speed_mbps?: number;
  eta_seconds?: number | null;
  size_gb?: number;
  error?: string | null;
}

export interface AppStatusResponse {
  version: string;
  onboarding_completed: boolean;
  active_engine: string;
  embedded_backend: string;
  vpn: {
    connected: boolean;
    active_name?: string | null;
    active_ipv4?: string | null;
    message: string;
    require_vpn: boolean;
  };
  windows_startup: boolean;
  last_scan_at?: string | null;
  last_maintenance_at?: string | null;
  next_maintenance_at?: string | null;
  watched_shows_count: number;
  needs_count: number;
  disks_allowed: number;
  disks_blocked: number;
  active_jobs: number;
  pending_cleanup_count: number;
  tracked_series_count: number;
  mode: string;
  configured: {
    plex: boolean;
    indexer: boolean;
    qbittorrent: boolean;
  };
}

export interface CleanupItem {
  id: number;
  title: string;
  series_title?: string | null;
  media_type?: string;
  episode_code?: string | null;
  size_gb?: number;
  watched_at?: string | null;
  file_path?: string | null;
  status: string;
}

export interface InboxResponse {
  pending_cleanup: CleanupItem[];
  disk_alerts: Array<{ message: string; drive?: string; free_gb?: number }>;
  recent_events: Array<{ level?: string; category?: string; message: string; created_at?: string }>;
  tracked_series: Array<{ title: string; next_episode?: string; status?: string; season?: number }>;
  last_maintenance_at?: string | null;
  next_maintenance_at?: string | null;
}

export interface SearchResponse {
  query: string;
  results: DiscoverItem[];
  in_plex?: DiscoverItem[];
}

export interface AppConfigResponse {
  plex?: { url?: string; token?: string; server_name?: string };
  quality?: {
    preset?: string;
    block_dovi_only?: boolean;
    prefer_4k?: boolean;
  };
  qbittorrent?: {
    engine?: string;
    require_vpn?: boolean;
  };
  automation?: {
    mode?: string;
  };
}
