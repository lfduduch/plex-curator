import { useEffect, useState } from 'react';
import { getHealth, getMovies, syncMockLibrary } from './api/client';
import type { HealthResponse, MediaItem } from './types/media';

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [movies, setMovies] = useState<MediaItem[]>([]);
  const [status, setStatus] = useState<string>('Carregando biblioteca...');
  const [syncing, setSyncing] = useState<boolean>(false);

  async function loadLibrary(statusOverride?: string) {
    try {
      const [h, m] = await Promise.all([getHealth(), getMovies()]);
      setHealth(h);
      setMovies(m.items);
      setStatus(statusOverride ?? `${m.total} filmes no cache local`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Backend indisponível';
      setStatus(`Aguardando backend FastAPI (${msg})`);
    }
  }

  useEffect(() => {
    void loadLibrary();
  }, []);

  async function handleMockSync() {
    setSyncing(true);
    try {
      const res = await syncMockLibrary();
      await loadLibrary(
        `Sync mock concluído: ${res.total} filmes (${res.inserted} novos, ${res.skipped} inalterados)`,
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Falha no sync mock';
      setStatus(msg);
    } finally {
      setSyncing(false);
    }
  }

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <header className="border-b border-zinc-800/80 px-6 py-5">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4">
          <div>
            <p className="text-xs uppercase tracking-[0.22em] text-amber-400/90">
              Plex Curator · T1 Scaffold
            </p>
            <h1 className="mt-1 text-2xl font-medium tracking-tight text-zinc-50">
              Catálogo Local &amp; Modo Mock
            </h1>
          </div>
          <div className="flex items-center gap-3">
            <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-300">
              {health?.read_only ?? true ? 'PLEX_READ_ONLY' : 'WRITE_ENABLED (UNSAFE)'}
            </span>
            <button
              type="button"
              onClick={() => void handleMockSync()}
              disabled={syncing}
              className="rounded-md bg-zinc-100 px-3.5 py-2 text-xs font-medium text-zinc-950 transition hover:bg-amber-300 disabled:opacity-50"
            >
              {syncing ? 'Sincronizando...' : 'Carregar Mock (40 filmes)'}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-6 py-8">
        <p className="mb-6 text-sm text-zinc-400">{status}</p>
        <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {movies.map((movie) => (
            <li
              key={movie.rating_key}
              className="flex flex-col justify-between rounded-lg border border-zinc-800/80 bg-zinc-900/50 p-4"
            >
              <div>
                <div className="flex items-baseline justify-between gap-2">
                  <h2 className="text-sm font-medium text-zinc-100">{movie.title}</h2>
                  <span className="text-xs text-zinc-500">{movie.year ?? '—'}</span>
                </div>
                <p className="mt-1 text-xs text-zinc-400">
                  {movie.directors.join(', ') || 'Diretor não informado'}
                </p>
              </div>
              <div className="mt-4 flex flex-wrap items-center gap-2 text-[11px] text-zinc-400">
                <span className="rounded bg-zinc-800 px-2 py-0.5 uppercase">
                  {movie.video_resolution ?? 'N/A'}
                </span>
                <span>{movie.view_count === 0 ? 'Nunca visto' : `${movie.view_count}x`}</span>
              </div>
            </li>
          ))}
        </ul>
      </main>
    </div>
  );
}
