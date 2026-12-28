import { useMemo, useState } from 'react';
import { cn } from '../utils/cn';
import type { MediaItem } from '../types/media';
import {
  getDecadeBucket,
  getRuntimeMinutes,
  normalizeResolution,
  pluralize,
  type DecadeBucket,
  type ResolutionTier,
} from '../domain/media';
import { CloseIcon, SearchIcon, SlidersIcon } from './Icons';
import { PosterCard } from './PosterCard';

interface LibraryViewProps {
  movies: MediaItem[];
  onSelectMovie: (movie: MediaItem) => void;
}

type WatchFilter = 'all' | 'unwatched' | 'watched';
type RuntimeFilter = 'all' | 'short' | 'medium' | 'long';
type SortOption = 'rating' | 'year_desc' | 'title' | 'runtime_asc' | 'bitrate_desc' | 'added_desc';

const PAGE_SIZE = 48;

export function LibraryView({ movies, onSelectMovie }: LibraryViewProps) {
  const [search, setSearch] = useState('');
  const [resolution, setResolution] = useState<'all' | ResolutionTier>('all');
  const [watchFilter, setWatchFilter] = useState<WatchFilter>('all');
  const [decade, setDecade] = useState<'all' | DecadeBucket>('all');
  const [runtime, setRuntime] = useState<RuntimeFilter>('all');
  const [sortBy, setSortBy] = useState<SortOption>('rating');
  const [visibleCount, setVisibleCount] = useState(PAGE_SIZE);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();

    const matches = movies.filter((movie) => {
      if (q) {
        const hay = [
          movie.title,
          movie.original_title ?? '',
          movie.directors.join(' '),
          movie.genres.join(' '),
          movie.studio ?? '',
          movie.year ?? '',
        ]
          .join(' ')
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }

      if (resolution !== 'all' && normalizeResolution(movie.video_resolution) !== resolution) {
        return false;
      }

      if (watchFilter === 'unwatched' && movie.view_count > 0) return false;
      if (watchFilter === 'watched' && movie.view_count === 0) return false;

      if (decade !== 'all' && getDecadeBucket(movie.year) !== decade) return false;

      if (runtime !== 'all') {
        const mins = getRuntimeMinutes(movie.duration_ms);
        if (mins === null) return false;
        if (runtime === 'short' && mins > 105) return false;
        if (runtime === 'medium' && (mins <= 105 || mins > 150)) return false;
        if (runtime === 'long' && mins <= 150) return false;
      }

      return true;
    });

    const sorted = [...matches];
    sorted.sort((a, b) => {
      switch (sortBy) {
        case 'rating':
          return (b.audience_rating ?? -1) - (a.audience_rating ?? -1);
        case 'year_desc':
          return (b.year ?? 0) - (a.year ?? 0);
        case 'title':
          return a.title.localeCompare(b.title, 'pt-BR');
        case 'runtime_asc':
          return (a.duration_ms || Number.MAX_SAFE_INTEGER) - (b.duration_ms || Number.MAX_SAFE_INTEGER);
        case 'bitrate_desc':
          return (b.bitrate_kbps ?? 0) - (a.bitrate_kbps ?? 0);
        case 'added_desc':
          return b.added_at.localeCompare(a.added_at);
        default:
          return 0;
      }
    });

    return sorted;
  }, [movies, search, resolution, watchFilter, decade, runtime, sortBy]);

  const hasFilters = Boolean(
    search.trim() ||
      resolution !== 'all' ||
      watchFilter !== 'all' ||
      decade !== 'all' ||
      runtime !== 'all',
  );

  function resetFilters() {
    setSearch('');
    setResolution('all');
    setWatchFilter('all');
    setDecade('all');
    setRuntime('all');
    setVisibleCount(PAGE_SIZE);
  }

  const visibleMovies = filtered.slice(0, visibleCount);
  const remaining = filtered.length - visibleMovies.length;

  return (
    <div className="space-y-7">
      {/* Header */}
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="font-mono-tech text-[11px] uppercase tracking-[0.2em] text-[#E5A93B]">
            Catálogo SQLite Local
          </p>
          <h1 className="mt-1.5 font-display text-3xl leading-[1.1] text-[#F3F4F6] sm:text-4xl">
            Explorar Biblioteca
          </h1>
        </div>
        <p className="font-mono-tech text-xs text-[#A1A7B5]">
          {pluralize(filtered.length, 'filme', 'filmes')}
          {hasFilters ? ` de ${movies.length}` : ''}
        </p>
      </section>

      {/* Search + Facets */}
      <section className="space-y-3 rounded-2xl border border-white/[0.08] bg-[#12141A] p-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
          <div className="relative flex min-w-0 flex-1 items-center rounded-lg border border-white/[0.09] bg-[#0B0C0F] focus-within:border-[#E5A93B]/60">
            <SearchIcon className="pointer-events-none ml-3.5 h-4 w-4 shrink-0 text-[#6E7585]" />
            <input
              type="text"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setVisibleCount(PAGE_SIZE);
              }}
              placeholder="Filtrar por título, diretor, estúdio ou gênero..."
              className="min-w-0 flex-1 bg-transparent px-3 py-2.5 text-sm text-[#F3F4F6] placeholder-[#6E7585] focus:outline-none"
            />
            {search && (
              <button
                type="button"
                onClick={() => setSearch('')}
                aria-label="Limpar busca"
                className="pressable mr-2 flex h-7 w-7 shrink-0 items-center justify-center rounded text-[#6E7585] hover:text-white"
              >
                <CloseIcon className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          <div className="flex items-center gap-2">
            <SlidersIcon className="h-3.5 w-3.5 shrink-0 text-[#6E7585]" />
            <label htmlFor="library-sort" className="sr-only">
              Ordenar por
            </label>
            <select
              id="library-sort"
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as SortOption)}
              className="focus-ring rounded-lg border border-white/[0.09] bg-[#0B0C0F] px-3 py-2.5 text-xs text-[#F3F4F6]"
            >
              <option value="rating">Maior avaliação</option>
              <option value="year_desc">Mais recentes (ano)</option>
              <option value="bitrate_desc">Maior bitrate</option>
              <option value="runtime_asc">Menor duração</option>
              <option value="added_desc">Adicionados por último</option>
              <option value="title">Ordem alfabética</option>
            </select>
          </div>
        </div>

        {/* Facet Row */}
        <div className="flex flex-wrap items-center gap-2 pt-1">
          {/* Resolution pills */}
          <div className="flex flex-wrap items-center gap-1 rounded-lg border border-white/[0.07] bg-[#0B0C0F] p-1">
            {(
              [
                ['all', 'Resolução'],
                ['4k', '4K'],
                ['1080p', '1080p'],
                ['720p', '720p'],
                ['sd', 'SD'],
              ] as const
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                onClick={() => {
                  setResolution(val);
                  setVisibleCount(PAGE_SIZE);
                }}
                className={cn(
                  'pressable whitespace-nowrap rounded-md px-2.5 py-1 text-xs font-medium',
                  resolution === val
                    ? 'bg-[#E5A93B]/18 text-[#F8D891]'
                    : 'text-[#A1A7B5] hover:text-[#F3F4F6]',
                )}
              >
                {label}
              </button>
            ))}
          </div>

          {/* Watch status */}
          <div className="flex items-center gap-1 rounded-lg border border-white/[0.07] bg-[#0B0C0F] p-1">
            {(
              [
                ['all', 'Todos'],
                ['unwatched', 'Nunca vistos'],
                ['watched', 'Vistos'],
              ] as const
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                onClick={() => {
                  setWatchFilter(val);
                  setVisibleCount(PAGE_SIZE);
                }}
                className={cn(
                  'pressable whitespace-nowrap rounded-md px-2.5 py-1 text-xs font-medium',
                  watchFilter === val
                    ? 'bg-[#E5A93B]/18 text-[#F8D891]'
                    : 'text-[#A1A7B5] hover:text-[#F3F4F6]',
                )}
              >
                {label}
              </button>
            ))}
          </div>

          {/* Decade select */}
          <select
            aria-label="Filtrar por década"
            value={decade}
            onChange={(e) => {
              setDecade(e.target.value as 'all' | DecadeBucket);
              setVisibleCount(PAGE_SIZE);
            }}
            className="focus-ring rounded-lg border border-white/[0.08] bg-[#0B0C0F] px-2.5 py-1.5 text-xs text-[#D1D5DB]"
          >
            <option value="all">Todas as décadas</option>
            <option value="2020s">2020s</option>
            <option value="2010s">2010s</option>
            <option value="2000s">2000s</option>
            <option value="1990s">1990s</option>
            <option value="classic">Clássicos (&lt; 1990)</option>
          </select>

          {/* Runtime select */}
          <select
            aria-label="Filtrar por duração"
            value={runtime}
            onChange={(e) => {
              setRuntime(e.target.value as RuntimeFilter);
              setVisibleCount(PAGE_SIZE);
            }}
            className="focus-ring rounded-lg border border-white/[0.08] bg-[#0B0C0F] px-2.5 py-1.5 text-xs text-[#D1D5DB]"
          >
            <option value="all">Qualquer duração</option>
            <option value="short">&lt; 105 min</option>
            <option value="medium">105 – 150 min</option>
            <option value="long">&gt; 150 min</option>
          </select>

          {hasFilters && (
            <button
              type="button"
              onClick={resetFilters}
              className="pressable focus-ring ml-auto whitespace-nowrap text-xs text-[#E5A93B] hover:text-[#F8D891]"
            >
              Limpar filtros
            </button>
          )}
        </div>
      </section>

      {/* Poster Grid */}
      {visibleMovies.length === 0 ? (
        <section className="rounded-2xl border border-white/[0.08] bg-[#12141A] px-6 py-16 text-center">
          <p className="font-display text-xl text-[#F3F4F6]">Nenhum filme neste recorte</p>
          <p className="mt-2 text-sm text-[#A1A7B5]">
            {movies.length === 0
              ? 'Sincronize a biblioteca para visualizar seu acervo.'
              : 'Ajuste os filtros de resolução, década ou duração.'}
          </p>
          {hasFilters && (
            <button
              type="button"
              onClick={resetFilters}
              className="pressable focus-ring mt-5 rounded-lg border border-[#E5A93B]/40 bg-[#E5A93B]/15 px-4 py-2 text-xs font-medium text-[#F8D891]"
            >
              Limpar todos os filtros
            </button>
          )}
        </section>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-x-4 gap-y-7 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5">
            {visibleMovies.map((movie) => (
              <PosterCard key={movie.rating_key} movie={movie} onSelect={onSelectMovie} />
            ))}
          </div>

          {remaining > 0 && (
            <div className="flex justify-center pt-4">
              <button
                type="button"
                onClick={() => setVisibleCount((c) => c + PAGE_SIZE)}
                className="pressable focus-ring rounded-lg border border-white/[0.12] bg-[#12141A] px-5 py-2.5 text-xs font-medium text-[#F3F4F6] hover:border-[#E5A93B]/50 hover:text-[#F8D891]"
              >
                Mostrar mais ({Math.min(remaining, PAGE_SIZE)} de {remaining} restantes)
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
