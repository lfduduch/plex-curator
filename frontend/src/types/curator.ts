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

export type QualityPreset = '4k_hdr' | '4k_remux' | '1080p' | '720p';

export interface ParsedReleaseInfo {
  raw_title?: string;
  resolution?: number;
  hdr_type?: string;
  samsung_compatible?: boolean;
  source?: string;
  video_codec?: string;
  audio_codec?: string;
}

export interface DownloadCandidate {
  id: string;
  title: string;
  indexer?: string;
  size_gb?: number;
  seeders?: number;
  leechers?: number;
  resolution?: number;
  hdr_type?: string;
  score?: number;
  status?: 'recommended' | 'eligible' | 'rejected' | string;
  rejection_reason?: string | null;
  parsed?: ParsedReleaseInfo;
  breakdown?: {
    gb_per_hour?: number;
    notes?: string[];
  };
  magnet_url?: string | null;
  download_url?: string | null;
}

export interface DownloadOptionsResponse {
  title: string;
  year?: number | null;
  media_type: 'movie' | 'show' | string;
  need_key: string;
  episode_label?: string | null;
  initial_episodes?: number;
  disk?: {
    drive_root: string;
    volume_label?: string;
    free_gb: number;
  } | null;
  options: DownloadCandidate[];
  candidates?: DownloadCandidate[];
  total_eligible?: number;
  error?: string | null;
}

export interface NextEpisodeOffer {
  season: number;
  episode: number;
  label: string;
  title?: string;
}

export interface StartHomeDownloadResponse {
  media_type: 'movie' | 'show' | string;
  title: string;
  initial_target?: number;
  episode_offset?: number;
  episode_count?: number;
  started: DownloadJob[];
  failed: string[];
  next_episodes_available?: NextEpisodeOffer[];
  can_offer_next_episodes?: boolean;
  chosen_resolution?: number | null;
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
  engine?: string;
  media_type?: string;
  show_title: string;
  show_year?: number | null;
  season?: number;
  episode?: number;
  episode_title?: string;
  episode_code?: string | null;
  torrent_title?: string;
  release_title?: string;
  status: string;
  download_priority?: number;
  progress?: number;
  download_speed_mb_s?: number;
  speed_mbps?: number;
  eta_seconds?: number | null;
  peers?: number;
  seeders?: number;
  size_gb?: number;
  resolution?: number;
  hdr_type?: string;
  library_path?: string | null;
  staging_path?: string | null;
  final_path?: string | null;
  selected_video_name?: string | null;
  error_message?: string | null;
  error?: string | null;
}

export interface AppStatusResponse {
  version: string;
  platform?: string;
  onboarding_completed: boolean;
  quality_preset?: QualityPreset;
  preferred_resolution?: number;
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
  system_startup?: boolean;
  update_info?: {
    configured?: boolean;
    current_version?: string;
    latest_version?: string;
    update_available?: boolean;
    release_name?: string;
    release_notes?: string;
    release_url?: string;
    message?: string;
  } | null;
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
  results?: DiscoverItem[];
  in_plex?: DiscoverItem[];
  discover_items?: DiscoverItem[];
  local_items?: DiscoverItem[];
}

export interface AppConfigResponse {
  onboarding_completed?: boolean;
  tv_brand?: 'samsung' | 'other';
  plex?: { url?: string; token?: string; server_name?: string };
  quality?: {
    quality_preset?: QualityPreset;
    preferred_resolution?: number;
    prefer_2160p?: boolean;
    prefer_hdr?: boolean;
    block_dovi_only?: boolean;
    penalize_remux?: boolean;
  };
  qbittorrent?: {
    engine?: string;
    require_vpn?: boolean;
  };
  automation?: {
    mode?: string;
    enable_watched_cleanup?: boolean;
    enable_smart_buffer?: boolean;
    auto_pick_best_torrent?: boolean;
    initial_series_episodes?: number;
  };
  updates?: {
    github_repo?: string;
    auto_check_updates?: boolean;
    auto_install_updates?: boolean;
    remote_sources_url?: string;
  };
}
