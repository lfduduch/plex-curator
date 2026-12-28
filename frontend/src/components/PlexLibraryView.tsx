import { useEffect, useMemo, useState } from 'react';
import { cn } from '../utils/cn';
import { getLibraryStorage, scanPlexShows } from '../api/client';
import type { DiscoverItem, LibraryStorageResponse } from '../types/curator';
import { formatNumber, pluralize } from '../domain/media';
import { DiscoverPosterCard } from './DiscoverPosterCard';
import { CloseIcon, RefreshIcon, SearchIcon } from './Icons';
import { toast } from './Toast';

interface PlexLibraryViewProps {
  onSelectItem: (item: DiscoverItem) => void;
}

type LibraryScope = 'all' | 'movie' | 'show' | 'unwatched';

export function PlexLibraryView({ onSelectItem }: PlexLibraryViewProps) {
  const [storage, setStorage] = useState<LibraryStorageResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [scope, setScope] = useState<LibraryScope>('all');
  const [query, setQuery] = useState('');
  const [visibleCount, setVisibleCount] = useState(40);

  async function loadStorage() {
    setLoading(true);
    try {
      const res = await getLibraryStorage();
      setStorage(res);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Erro ao carregar biblioteca');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadStorage();
  }, []);

  async function handleSyncPlex() {
    setScanning(true);
    try {
      await scanPlexShows();
      await loadStorage();
      toast.success('Biblioteca Plex sincronizada');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Falha ao sincronizar Plex');
    } finally {
      setScanning(false);
    }
  }

  const allItems = useMemo<DiscoverItem[]>(() => {
    if (!storage) return [];
    const movies: DiscoverItem[] = (storage.movies ?? []).map((m) => ({
      rating_key: m.rating_key ?? m.title,
      title: m.title,
      original_title: m.original_title,
      year: m.year,
      media_type: 'movie',
      poster_url: m.poster_url ?? m.thumb,
      in_library: true,
      in_plex: true,
      watched: m.watched,
      file_path: m.files?.[0]?.path ?? null,
      genres: m.resolution ? [String(m.resolution).toUpperCase()] : [],
    }));
    const shows: DiscoverItem[] = (storage.shows ?? []).map((s) => ({
      rating_key: s.rating_key ?? s.title,
      title: s.title,
      original_title: s.original_title,
      year: s.year,
      media_type: 'show',
      poster_url: s.poster_url ?? s.thumb,
      in_library: true,
      in_plex: true,
      genres: s.episode_count ? [`${s.episode_count} eps`] : [],
    }));
    return [...shows, ...movies];
  }, [storage]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return allItems.filter((item) => {
      if (scope === 'movie' && item.media_type !== 'movie') return false;
      if (scope === 'show' && item.media_type !== 'show') return false;
      if (scope === 'unwatched' && item.watched) return false;
      if (q) {
        const hay = `${item.title} ${item.original_title ?? ''} ${item.year ?? ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [allItems, scope, query]);

  const totalGb = useMemo(() => {
    if (!storage) return 0;
    const mGb = (storage.movies ?? []).reduce((a, m) => a + (m.size_gb ?? 0), 0);
    const sGb = (storage.shows ?? []).reduce((a, s) => a + (s.size_gb ?? 0), 0);
    return mGb + sGb;
  }, [storage]);

  const visible = filtered.slice(0, visibleCount);
  const remaining = filtered.length - visible.length;

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="font-mono-tech text-[11px] uppercase tracking-[0.2em] text-[#7454FF]">
            Acervo Local nos Discos
          </p>
          <h1 className="mt-1 font-display text-3xl leading-[1.1] text-[#F4F4F8] sm:text-4xl">
            Minha Biblioteca
          </h1>
          {storage && (
            <p className="mt-1.5 text-xs text-[#A4A6BC]">
              {pluralize(storage.movies.length, 'filme', 'filmes')} ·{' '}
              {pluralize(storage.shows.length, 'série', 'séries')}
              {totalGb > 0 && (
                <span className="font-mono-tech text-[#D1D5DB]">
                  {' '}
                  · {formatNumber(Math.round(totalGb))} GB em disco
                </span>
              )}
            </p>
          )}
        </div>

        <button
          type="button"
          onClick={() => void handleSyncPlex()}
          disabled={scanning}
          className="pressable focus-ring inline-flex items-center gap-2 rounded-lg border border-white/[0.1] bg-[#12121D] px-3.5 py-2 text-xs font-medium text-[#F4F4F8] hover:border-[#7454FF]/50 hover:text-[#C4B5FD] disabled:opacity-50"
        >
          <RefreshIcon className={cn('h-3.5 w-3.5', scanning && 'animate-spin')} />
          {scanning ? 'Sincronizando Plex...' : 'Sincronizar Plex'}
        </button>
      </section>

      {/* Filter Bar */}
      <section className="flex flex-col gap-3 rounded-2xl border border-white/[0.08] bg-[#12121D] p-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-1 rounded-lg border border-white/[0.07] bg-[#09090F] p-1">
          {(
            [
              ['all', 'Tudo'],
              ['show', 'Séries'],
              ['movie', 'Filmes'],
              ['unwatched', 'Não vistos'],
            ] as const
          ).map(([val, label]) => (
            <button
              key={val}
              type="button"
              onClick={() => {
                setScope(val);
                setVisibleCount(40);
              }}
              className={cn(
                'pressable rounded-md px-3 py-1 text-xs font-medium',
                scope === val
                  ? 'bg-[#7454FF]/18 text-[#C4B5FD]'
                  : 'text-[#A4A6BC] hover:text-white',
              )}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="relative flex min-w-0 flex-1 items-center rounded-lg border border-white/[0.09] bg-[#09090F] sm:max-w-xs">
          <SearchIcon className="pointer-events-none ml-3 h-3.5 w-3.5 shrink-0 text-[#6D7088]" />
          <input
            type="text"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setVisibleCount(40);
            }}
            placeholder="Filtrar biblioteca..."
            className="min-w-0 flex-1 bg-transparent px-2.5 py-2 text-xs text-[#F4F4F8] placeholder-[#6D7088] focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery('')}
              aria-label="Limpar busca"
              className="mr-2 text-[#6D7088] hover:text-white"
            >
              <CloseIcon className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </section>

      {loading ? (
        <div className="grid grid-cols-2 gap-x-4 gap-y-7 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5">
          {Array.from({ length: 10 }).map((_, idx) => (
            <div key={idx} className="space-y-2.5">
              <div className="aspect-[2/3] w-full rounded-lg bg-white/[0.04]" />
              <div className="h-3.5 w-3/4 rounded bg-white/[0.05]" />
            </div>
          ))}
        </div>
      ) : visible.length === 0 ? (
        <section className="rounded-2xl border border-white/[0.08] bg-[#12121D] px-6 py-16 text-center">
          <p className="font-display text-xl text-[#F4F4F8]">Nenhum título encontrado</p>
          <p className="mt-1.5 text-sm text-[#A4A6BC]">
            Verifique se o Plex Media Server está conectado ou limpe os filtros.
          </p>
        </section>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-x-4 gap-y-7 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5">
            {visible.map((item, idx) => (
              <DiscoverPosterCard
                key={item.rating_key ?? `${item.title}-${idx}`}
                item={item}
                variant="grid"
                onSelect={onSelectItem}
              />
            ))}
          </div>

          {remaining > 0 && (
            <div className="flex justify-center pt-4">
              <button
                type="button"
                onClick={() => setVisibleCount((c) => c + 40)}
                className="pressable focus-ring rounded-lg border border-white/[0.12] bg-[#12121D] px-5 py-2.5 text-xs font-medium text-[#F4F4F8] hover:border-[#7454FF]/50 hover:text-[#C4B5FD]"
              >
                Mostrar mais ({Math.min(remaining, 40)} de {remaining} restantes)
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
