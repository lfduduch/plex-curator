import { useCallback, useEffect, useRef, useState } from 'react';
import { cn } from '../utils/cn';
import { getExplorePage } from '../api/client';
import type { DiscoverItem, GenreRef, TasteProfile } from '../types/curator';
import { DiscoverPosterCard } from './DiscoverPosterCard';
import { RefreshIcon } from './Icons';

export type ExploreCollection = 'recommended' | 'trending' | 'must_watch';
export type ExploreMediaType = 'all' | 'movie' | 'show';
export type ExploreSort = 'recommended' | 'latest' | 'year' | 'alpha' | 'rating' | 'trending';

const FALLBACK_GENRES: GenreRef[] = [
  { slug: 'action', label: 'Ação' },
  { slug: 'adventure', label: 'Aventura' },
  { slug: 'animation', label: 'Animação' },
  { slug: 'comedy', label: 'Comédia' },
  { slug: 'crime', label: 'Crime' },
  { slug: 'documentary', label: 'Documentário' },
  { slug: 'drama', label: 'Drama' },
  { slug: 'sci-fi-and-fantasy', label: 'Ficção & Fantasia' },
  { slug: 'horror', label: 'Terror' },
  { slug: 'mystery', label: 'Mistério' },
  { slug: 'romance', label: 'Romance' },
  { slug: 'thriller', label: 'Suspense' },
];

interface ExploreViewProps {
  availableGenres: GenreRef[];
  tasteProfile?: TasteProfile | null;
  collection: ExploreCollection;
  genre: string;
  onCollectionChange: (c: ExploreCollection) => void;
  onGenreChange: (g: string) => void;
  onSelectItem: (item: DiscoverItem) => void;
}

export function ExploreView({
  availableGenres,
  tasteProfile,
  collection,
  genre,
  onCollectionChange,
  onGenreChange,
  onSelectItem,
}: ExploreViewProps) {
  const [mediaType, setMediaType] = useState<ExploreMediaType>('all');
  const [sort, setSort] = useState<ExploreSort>('recommended');
  const [minRating, setMinRating] = useState(0);

  const [items, setItems] = useState<DiscoverItem[]>([]);
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadSeq, setReloadSeq] = useState(0);

  const sentinelRef = useRef<HTMLDivElement>(null);
  const genres = availableGenres.length > 0 ? availableGenres : FALLBACK_GENRES;

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    setPage(1);

    getExplorePage({
      page: 1,
      mediaType,
      collection,
      genre,
      sort,
      minRating,
      pageSize: 24,
    })
      .then((res) => {
        if (cancelled) return;
        setItems(res.items ?? []);
        setHasMore(Boolean(res.has_more));
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : 'Erro ao carregar catálogo');
        setItems([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [mediaType, collection, genre, sort, minRating, reloadSeq]);

  const handleLoadMore = useCallback(async () => {
    if (loadingMore || !hasMore || loading) return;
    setLoadingMore(true);
    const nextPage = page + 1;
    try {
      const res = await getExplorePage({
        page: nextPage,
        mediaType,
        collection,
        genre,
        sort,
        minRating,
        pageSize: 24,
      });
      setItems((prev) => {
        const seen = new Set(prev.map((p) => p.rating_key ?? p.title));
        const incoming = (res.items ?? []).filter((it) => !seen.has(it.rating_key ?? it.title));
        return [...prev, ...incoming];
      });
      setPage(nextPage);
      setHasMore(Boolean(res.has_more));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao carregar mais títulos');
    } finally {
      setLoadingMore(false);
    }
  }, [loadingMore, hasMore, loading, page, mediaType, collection, genre, sort, minRating]);

  // Ref #5 Infinite Vertical Scroll
  useEffect(() => {
    const el = sentinelRef.current;
    if (!el || !hasMore || loading) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          void handleLoadMore();
        }
      },
      { rootMargin: '320px' },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [hasMore, loading, handleLoadMore]);

  return (
    <div className="space-y-6">
      {/* Header & Collection Tabs (Ref #5) */}
      <section className="flex flex-wrap items-center justify-between gap-4 border-b border-white/[0.08] pb-5">
        <div className="flex flex-wrap items-center gap-2">
          {(
            [
              ['recommended', 'Para Você'],
              ['trending', 'Em Alta Agora'],
              ['must_watch', 'Imperdíveis de Todos os Tempos'],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => onCollectionChange(id)}
              className={cn(
                'pressable focus-ring rounded-full px-4 py-2 text-xs font-semibold',
                collection === id
                  ? 'bg-[#7454FF] text-white shadow-[0_6px_20px_-6px_rgba(116,84,255,0.85)]'
                  : 'border border-white/[0.08] bg-[#12121D] text-[#A4A6BC] hover:border-white/20 hover:text-white',
              )}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1 rounded-full border border-white/[0.08] bg-[#12121D] p-1">
            {(
              [
                ['all', 'Tudo'],
                ['movie', 'Filmes'],
                ['show', 'Séries'],
              ] as const
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                onClick={() => setMediaType(val)}
                className={cn(
                  'pressable rounded-full px-3.5 py-1 text-xs font-semibold',
                  mediaType === val ? 'bg-white text-[#09090F]' : 'text-[#A4A6BC] hover:text-white',
                )}
              >
                {label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => setReloadSeq((s) => s + 1)}
            aria-label="Atualizar catálogo"
            className="pressable focus-ring flex h-9 w-9 items-center justify-center rounded-full border border-white/[0.08] bg-[#12121D] text-[#A4A6BC] hover:border-white/20 hover:text-white"
          >
            <RefreshIcon className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
          </button>
        </div>
      </section>

      {/* Ref #5 Genre Pill Bar + Sort & Star Rating Slider */}
      <section className="space-y-4">
        <div
          className="flex gap-2 overflow-x-auto pb-1 sm:flex-wrap sm:overflow-visible"
          style={{ scrollbarWidth: 'none' }}
        >
          <button
            type="button"
            onClick={() => onGenreChange('')}
            className={cn(
              'pressable shrink-0 whitespace-nowrap rounded-full px-4 py-1.5 text-xs font-semibold',
              genre === ''
                ? 'bg-[#7454FF] text-white'
                : 'border border-white/[0.08] bg-[#12121D] text-[#A4A6BC] hover:border-white/20 hover:text-white',
            )}
          >
            Todos os Gêneros
          </button>
          {genres.map((g) => (
            <button
              key={g.slug}
              type="button"
              onClick={() => onGenreChange(g.slug)}
              className={cn(
                'pressable shrink-0 whitespace-nowrap rounded-full px-4 py-1.5 text-xs font-semibold',
                genre === g.slug
                  ? 'bg-[#7454FF] text-white'
                  : 'border border-white/[0.08] bg-[#12121D] text-[#A4A6BC] hover:border-white/20 hover:text-white',
              )}
            >
              {g.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-white/[0.08] bg-[#12121D] px-4 py-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 text-xs font-medium text-[#6D7088]">Ordenar por:</span>
            {(
              [
                ['recommended', 'Relevância'],
                ['latest', 'Mais Recentes'],
                ['year', 'Ano'],
                ['alpha', 'A–Z'],
                ['rating', 'Nota da Crítica'],
                ['trending', 'Tendência'],
              ] as const
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                onClick={() => setSort(val)}
                className={cn(
                  'pressable rounded-full px-3 py-1 text-xs font-medium',
                  sort === val
                    ? 'bg-[#7454FF]/25 text-[#C4B5FD]'
                    : 'text-[#A4A6BC] hover:text-white',
                )}
              >
                {label}
              </button>
            ))}
          </div>

          <label className="flex items-center gap-2.5 text-xs text-[#A4A6BC]">
            <span className="text-[#F5C518]">★</span>
            <span>Nota mínima:</span>
            <input
              type="range"
              min={0}
              max={8.5}
              step={0.5}
              value={minRating}
              onChange={(e) => setMinRating(Number(e.target.value))}
              className="w-28 accent-[#7454FF]"
            />
            <span className="w-12 text-right font-mono-tech font-semibold text-[#F5C518]">
              {minRating > 0 ? minRating.toFixed(1) : 'Todas'}
            </span>
          </label>
        </div>

        {collection === 'recommended' && tasteProfile && tasteProfile.top_genres.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-xs text-[#A4A6BC]">
            <span className="font-mono-tech text-[10.5px] uppercase tracking-wider text-[#6D7088]">
              Seu Perfil Plex:
            </span>
            {tasteProfile.top_genres.slice(0, 5).map((g) => (
              <button
                key={g.slug}
                type="button"
                onClick={() => onGenreChange(g.slug)}
                className="rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-0.5 text-[11px] text-[#D8DAE8] hover:border-[#7454FF]/50 hover:text-white"
              >
                {g.label}
              </button>
            ))}
          </div>
        )}
      </section>

      {error && (
        <div className="rounded-xl border border-rose-400/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
          {error}
        </div>
      )}

      {/* Infinite Scroll Poster Grid */}
      {loading ? (
        <div className="grid grid-cols-2 gap-x-4 gap-y-7 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
          {Array.from({ length: 12 }).map((_, idx) => (
            <div key={idx} className="space-y-2.5">
              <div className="aspect-[2/3] w-full rounded-lg bg-white/[0.04]" />
              <div className="h-3.5 w-3/4 rounded bg-white/[0.05]" />
              <div className="h-3 w-1/2 rounded bg-white/[0.03]" />
            </div>
          ))}
        </div>
      ) : items.length === 0 ? (
        <section className="rounded-2xl border border-white/[0.08] bg-[#12121D] px-6 py-16 text-center">
          <p className="font-display text-xl font-bold text-white">Nenhum título encontrado</p>
          <p className="mt-1.5 text-sm text-[#A4A6BC]">
            Reduza a nota mínima ou selecione outro gênero.
          </p>
        </section>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-x-4 gap-y-7 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
            {items.map((item, idx) => (
              <DiscoverPosterCard
                key={item.rating_key ?? `${item.title}-${idx}`}
                item={item}
                variant="grid"
                onSelect={onSelectItem}
              />
            ))}
          </div>

          <div ref={sentinelRef} className="flex flex-col items-center justify-center py-6">
            {loadingMore && (
              <p className="font-mono-tech text-xs text-[#A78BFA]">
                Carregando mais títulos do catálogo...
              </p>
            )}
            {!loadingMore && hasMore && (
              <button
                type="button"
                onClick={() => void handleLoadMore()}
                className="pressable focus-ring rounded-full border border-white/[0.12] bg-[#12121D] px-6 py-2.5 text-xs font-semibold text-white hover:border-[#7454FF]"
              >
                Carregar mais
              </button>
            )}
          </div>
        </>
      )}
    </div>
  );
}
