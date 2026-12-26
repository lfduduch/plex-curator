import type { HealthResponse, MoviesResponse, SyncResponse } from '../types/media';

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    throw new Error(`API ${response.status}: ${response.statusText}`);
  }
  return (await response.json()) as T;
}

export function getHealth(): Promise<HealthResponse> {
  return fetchJson<HealthResponse>('/api/health');
}

export function getMovies(params?: { unwatchedOnly?: boolean; resolution?: string }): Promise<MoviesResponse> {
  const query = new URLSearchParams();
  if (params?.unwatchedOnly) {
    query.set('unwatched_only', 'true');
  }
  if (params?.resolution) {
    query.set('resolution', params.resolution);
  }
  const qs = query.toString();
  return fetchJson<MoviesResponse>(qs ? `/api/movies?${qs}` : '/api/movies');
}

export function syncMockLibrary(): Promise<SyncResponse> {
  return fetchJson<SyncResponse>('/api/sync?mock=true', { method: 'POST' });
}
