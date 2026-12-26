export interface MediaItem {
  rating_key: string;
  guid: string | null;
  title: string;
  original_title: string | null;
  year: number | null;
  library_section: string;
  summary: string;
  tagline: string | null;
  genres: string[];
  directors: string[];
  actors: string[];
  studio: string | null;
  duration_ms: number;
  content_rating: string | null;
  audience_rating: number | null;
  thumb_url: string | null;
  art_url: string | null;
  view_count: number;
  last_viewed_at: string | null;
  added_at: string;
  updated_at: string;
  video_resolution: string | null;
  video_codec: string | null;
  bitrate_kbps: number | null;
  audio_codec: string | null;
  audio_channels: number | null;
  file_size_bytes: number;
  file_paths: string[];
}

export interface HealthResponse {
  status: 'ok';
  read_only: boolean;
  movie_count: number;
}

export interface MoviesResponse {
  total: number;
  items: MediaItem[];
}

export interface SyncResponse {
  mode: 'mock';
  read_only: boolean;
  inserted: number;
  updated: number;
  skipped: number;
  total: number;
}
