import { useEffect, useMemo, useState } from 'react';
import { cn } from '../utils/cn';
import { getExplorePage, getLibraryStorage, resolveImageUrl, searchUnified } from '../api/client';
import type { DiscoverItem, HomeFeedResponse } from '../types/curator';
import {
  buildCuratorProgram,
  CURATOR_AXES,
  CURATOR_CRITERIA,
  mergeCuratorCatalog,
  type CuratorAxis,
  type CuratorMediaFilter,
  type CuratorScope,
} from '../domain/cinephileCuration';
import { pluralize } from '../domain/media';
import { DiscoverPosterCard } from './DiscoverPosterCard';
import { ArrowUpRightIcon, CloseIcon, SearchIcon, SparklesIcon } from './Icons';

interface CinephileCuradoriaViewProps {
  home: HomeFeedResponse | null;
  onSelectItem: (item: DiscoverItem) => void;
}

export function CinephileCuradoriaView({ home, onSelectItem }: CinephileCuradoriaViewProps) {
  const [query, setQuery] = useState('');
  const [activeAxis, setActiveAxis] = useState<CuratorAxis>('visual');
  const [criterionId, setCriterionId] = useState<string | null>(null);
  const [scope, setScope] = useState<CuratorScope>('all');
  const [mediaType, setMediaType] = useState<CuratorMediaFilter>('all');

  const [extraCatalog, setExtraCatalog] = useState<DiscoverItem[]>([]);
  const [plexItems, setPlexItems] = useState<DiscoverItem[]>([]);
  const [remoteSearchItems, setRemoteSearchItems] = useState<DiscoverItem[]>([]);
  const [enriching, setEnriching] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setEnriching(true);

    Promise.allSettled([
      getExplorePage({ collection: 'must_watch', page: 1, pageSize: 48 }),
      getLibraryStorage(),
    ])
      .then(([mustWatchRes, storageRes]) => {
        if (cancelled) return;
        if (mustWatchRes.status === 'fulfilled') {
          setExtraCatalog(mustWatchRes.value.items ?? []);
        }
        if (storageRes.status === 'fulfilled') {
          const st = storageRes.value;
          const mapped: DiscoverItem[] = [
            ...(st.movies ?? []).map((m) => ({
              rating_key: m.rating_key ?? m.title,
              title: m.title,
              original_title: m.original_title,
              year: m.year,
              media_type: 'movie',
              poster_url: m.poster_url ?? m.thumb,
              in_library: true,
              in_plex: true,
              watched: m.watched,
            })),
            ...(st.shows ?? []).map((s) => ({
              rating_key: s.rating_key ?? s.title,
              title: s.title,
              original_title: s.original_title,
              year: s.year,
              media_type: 'show',
              poster_url: s.poster_url ?? s.thumb,
              in_library: true,
              in_plex: true,
            })),
          ];
          setPlexItems(mapped);
        }
      })
      .finally(() => {
        if (!cancelled) setEnriching(false);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setRemoteSearchItems([]);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      searchUnified(trimmed)
        .then((res) => {
          if (cancelled) return;
          const local = res.in_plex ?? res.local_items ?? [];
          const global = res.results ?? res.discover_items ?? [];
          setRemoteSearchItems([...local, ...global]);
        })
        .catch(() => {
          if (!cancelled) setRemoteSearchItems([]);
        });
    }, 260);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query]);

  const catalogPool = useMemo(() => {
    const homeItems: DiscoverItem[] = home
      ? [
          ...(home.hero_slides ?? []),
          ...(home.explore_initial ?? []),
          ...(home.trending_now ?? []),
          ...(home.top_10_movies ?? []),
          ...(home.top_10_shows ?? []),
          ...(home.continue_and_recent ?? []),
          ...(home.in_my_plex ?? []),
          ...(home.genre_lanes ?? []).flatMap((l) => l.items ?? []),
        ]
      : [];
    return mergeCuratorCatalog([homeItems, extraCatalog, plexItems, remoteSearchItems]);
  }, [home, extraCatalog, plexItems, remoteSearchItems]);

  const program = useMemo(
    () =>
      buildCuratorProgram(catalogPool, {
        query,
        criterionId,
        scope,
        mediaType,
      }),
    [catalogPool, query, criterionId, scope, mediaType],
  );

  const visibleCriteria = CURATOR_CRITERIA.filter((c) => c.axis === activeAxis);
  const activeAxisMeta = CURATOR_AXES.find((a) => a.id === activeAxis);
  const hasFilters = Boolean(query.trim() || criterionId || scope !== 'all' || mediaType !== 'all');

  function clearAll() {
    setQuery('');
    setCriterionId(null);
    setScope('all');
    setMediaType('all');
  }

  const featured = program.featured;
  const featuredBackdrop = featured
    ? resolveImageUrl(featured.item.art_url ?? featured.item.poster_url, 'backdrop_card')
    : null;
  const featuredPoster = featured
    ? resolveImageUrl(featured.item.poster_url ?? featured.item.thumb, 'poster_card')
    : null;

  const companion = program.doubleFeature?.companion ?? null;
  const companionPoster = companion
    ? resolveImageUrl(companion.item.poster_url ?? companion.item.thumb, 'poster_sm')
    : null;

  return (
    <div className="space-y-9">
      {/* Header & Cinephile Prompt */}
      <section className="space-y-5">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="max-w-2xl">
            <p className="inline-flex items-center gap-2 font-mono-tech text-[11px] font-medium uppercase tracking-[0.18em] text-[#A78BFA]">
              <SparklesIcon className="h-3.5 w-3.5" />
              Curadoria Cinéfila · Programa &amp; Repertório
            </p>
            <h1 className="mt-1.5 font-display text-3xl font-extrabold leading-[1.08] tracking-[-0.02em] text-white [text-wrap:balance] sm:text-4xl">
              Curadoria por fotografia, ritmo e olhar crítico.
            </h1>
          </div>

          {/* Scope & Media Type */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1 rounded-full border border-white/[0.08] bg-[#12121D] p-1">
              {(
                [
                  ['all', 'Tudo'],
                  ['plex', 'No meu Plex'],
                  ['discover', 'Descobrir'],
                ] as const
              ).map(([val, label]) => (
                <button
                  key={val}
                  type="button"
                  onClick={() => setScope(val)}
                  className={cn(
                    'pressable rounded-full px-3 py-1 text-xs font-semibold',
                    scope === val ? 'bg-[#7454FF] text-white' : 'text-[#A4A6BC] hover:text-white',
                  )}
                >
                  {label}
                </button>
              ))}
            </div>

            <div className="flex items-center gap-1 rounded-full border border-white/[0.08] bg-[#12121D] p-1">
              {(
                [
                  ['all', 'Todos'],
                  ['movie', 'Filmes'],
                  ['show', 'Séries'],
                ] as const
              ).map(([val, label]) => (
                <button
                  key={val}
                  type="button"
                  onClick={() => setMediaType(val)}
                  className={cn(
                    'pressable rounded-full px-3 py-1 text-xs font-semibold',
                    mediaType === val ? 'bg-white text-[#09090F]' : 'text-[#A4A6BC] hover:text-white',
                  )}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Curatorial Prompt + 3 Research-Backed Axes */}
        <div className="space-y-4 rounded-2xl border border-white/[0.08] bg-[#12121D] p-4 sm:p-5">
          <div className="relative flex items-center rounded-xl border border-white/[0.09] bg-[#09090F] focus-within:border-[#7454FF]">
            <SearchIcon className="pointer-events-none ml-4 h-4 w-4 shrink-0 text-[#6D7088]" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Ex.: luz quente, slow cinema, chiaroscuro, arquitetura sci-fi, tensão psicológica..."
              className="min-w-0 flex-1 bg-transparent px-3.5 py-3 text-sm text-[#F4F4F8] placeholder-[#6D7088] focus:outline-none"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery('')}
                aria-label="Limpar busca curatorial"
                className="pressable mr-2.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[#6D7088] hover:bg-white/[0.06] hover:text-white"
              >
                <CloseIcon className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          {/* 3 Curatorial Axes Tabs */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] pb-3">
            <div className="flex flex-wrap items-center gap-2">
              {CURATOR_AXES.map((axis) => {
                const active = activeAxis === axis.id;
                return (
                  <button
                    key={axis.id}
                    type="button"
                    onClick={() => setActiveAxis(axis.id)}
                    className={cn(
                      'pressable focus-ring rounded-full px-3.5 py-1.5 text-xs font-semibold',
                      active
                        ? 'bg-white/[0.12] text-white'
                        : 'text-[#A4A6BC] hover:bg-white/[0.04] hover:text-white',
                    )}
                  >
                    {axis.label}
                  </button>
                );
              })}
            </div>

            {activeAxisMeta && (
              <p className="hidden text-xs text-[#6D7088] lg:block">{activeAxisMeta.hint}</p>
            )}
          </div>

          {/* Active Axis Criteria Chips */}
          <div className="flex flex-wrap items-center gap-2">
            {visibleCriteria.map((crit) => {
              const active = criterionId === crit.id;
              return (
                <button
                  key={crit.id}
                  type="button"
                  onClick={() => setCriterionId((curr) => (curr === crit.id ? null : crit.id))}
                  className={cn(
                    'pressable focus-ring whitespace-nowrap rounded-full border px-4 py-1.5 text-xs font-semibold',
                    active
                      ? 'border-[#7454FF] bg-[#7454FF] text-white shadow-[0_6px_18px_-6px_rgba(116,84,255,0.85)]'
                      : 'border-white/[0.09] bg-[#09090F] text-[#C7C9DA] hover:border-white/25 hover:text-white',
                  )}
                >
                  {crit.label}
                </button>
              );
            })}

            {hasFilters && (
              <button
                type="button"
                onClick={clearAll}
                className="pressable ml-auto text-xs font-medium text-[#A78BFA] hover:text-white"
              >
                Limpar curadoria
              </button>
            )}
          </div>
        </div>
      </section>

      {/* Program Thesis + Featured + Double Feature */}
      {!featured ? (
        <section className="rounded-2xl border border-white/[0.08] bg-[#12121D] px-6 py-16 text-center">
          <p className="font-display text-xl font-bold text-white">
            {enriching
              ? 'Montando programa curatorial...'
              : 'Nenhuma obra encontrada para este recorte.'}
          </p>
          <p className="mx-auto mt-2 max-w-md text-sm text-[#A4A6BC]">
            Experimente ampliar o escopo para “Tudo” ou combinar outro critério de fotografia,
            ritmo ou cânone.
          </p>
          {hasFilters && (
            <button
              type="button"
              onClick={clearAll}
              className="pressable focus-ring mt-5 rounded-full bg-[#7454FF] px-5 py-2 text-xs font-semibold text-white"
            >
              Limpar filtros
            </button>
          )}
        </section>
      ) : (
        <>
          <section className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]">
            {/* Main Curatorial Pick */}
            <article className="relative overflow-hidden rounded-2xl border border-white/[0.1] bg-[#12121D]">
              {featuredBackdrop && (
                <img
                  src={featuredBackdrop}
                  alt=""
                  decoding="async"
                  className="pointer-events-none absolute inset-0 h-full w-full object-cover opacity-30"
                />
              )}
              <div
                className="pointer-events-none absolute inset-0"
                style={{
                  background:
                    'radial-gradient(75% 90% at 12% 22%, rgba(116,84,255,0.28) 0%, transparent 60%), linear-gradient(180deg, rgba(18,18,29,0.58) 0%, rgba(18,18,29,0.96) 100%)',
                }}
              />

              <div className="relative z-10 flex h-full flex-col justify-between gap-6 p-6 sm:flex-row sm:p-7">
                <button
                  type="button"
                  onClick={() => onSelectItem(featured.item)}
                  className="poster-card focus-ring mx-auto w-40 shrink-0 sm:mx-0 sm:w-44"
                >
                  <div className="poster-frame aspect-[2/3] w-full overflow-hidden rounded-xl border border-white/15 bg-[#09090F] shadow-2xl">
                    {featuredPoster ? (
                      <img
                        src={featuredPoster}
                        alt={featured.item.title}
                        decoding="async"
                        className="poster-media h-full w-full object-cover"
                      />
                    ) : (
                      <div className="flex h-full w-full items-center justify-center p-3 text-center font-display text-sm font-bold text-white/85">
                        {featured.item.title}
                      </div>
                    )}
                  </div>
                </button>

                <div className="flex min-w-0 flex-1 flex-col justify-between">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-full border border-[#7454FF]/50 bg-[#7454FF]/20 px-2.5 py-0.5 font-mono-tech text-[10px] font-semibold uppercase tracking-[0.14em] text-[#DDD6FE]">
                        Sessão Principal
                      </span>
                      <span className="text-xs text-[#A4A6BC]">{program.title}</span>
                    </div>

                    <h2 className="mt-2.5 font-display text-2xl font-extrabold leading-tight text-white [overflow-wrap:anywhere] sm:text-3xl">
                      {featured.item.title}
                    </h2>

                    <div className="mt-2 flex flex-wrap items-center gap-2.5 font-mono-tech text-xs text-[#C7C9DA]">
                      {featured.item.year && <span>{featured.item.year}</span>}
                      {featured.item.ratings?.imdb != null && (
                        <span className="text-[#F5C518]">
                          ★ {Number(featured.item.ratings.imdb).toFixed(1)}
                        </span>
                      )}
                      {featured.item.ratings?.rt_critic != null && (
                        <span>🍅 {Math.round(featured.item.ratings.rt_critic)}%</span>
                      )}
                    </div>

                    <p className="mt-3.5 text-sm leading-relaxed text-[#D8DAE8]">
                      {featured.curatorNote}
                    </p>

                    {featured.tags.length > 0 && (
                      <div className="mt-4 flex flex-wrap gap-1.5">
                        {featured.tags.map((t) => (
                          <span
                            key={t}
                            className="rounded-full border border-white/[0.1] bg-white/[0.05] px-2.5 py-0.5 text-[11px] text-[#E2E4F0]"
                          >
                            {t}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="mt-6 flex items-center justify-between gap-3 border-t border-white/[0.08] pt-4">
                    <span className="font-mono-tech text-[11px] text-[#A4A6BC]">
                      {featured.item.in_library || featured.item.in_plex
                        ? 'Disponível no seu Plex'
                        : 'Pronto para buscar 4K HDR'}
                    </span>
                    <button
                      type="button"
                      onClick={() => onSelectItem(featured.item)}
                      className="pressable focus-ring inline-flex shrink-0 items-center gap-1.5 rounded-full bg-[#7454FF] px-5 py-2.5 text-xs font-bold text-white hover:bg-[#8A6EFF]"
                    >
                      Ver Ficha &amp; 4K HDR
                      <ArrowUpRightIcon className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            </article>

            {/* Double Feature Companion Card (Criterion / MUBI Dialogue) */}
            {companion && program.doubleFeature && (
              <aside className="flex flex-col justify-between rounded-2xl border border-white/[0.08] bg-[#12121D] p-5 sm:p-6">
                <div>
                  <span className="font-mono-tech text-[10.5px] font-semibold uppercase tracking-[0.16em] text-[#A78BFA]">
                    Sessão Dupla · Em Diálogo
                  </span>

                  <div className="mt-4 flex items-start gap-4">
                    <button
                      type="button"
                      onClick={() => onSelectItem(companion.item)}
                      className="poster-card focus-ring w-24 shrink-0"
                    >
                      <div className="poster-frame aspect-[2/3] w-full overflow-hidden rounded-lg border border-white/10 bg-[#09090F]">
                        {companionPoster ? (
                          <img
                            src={companionPoster}
                            alt={companion.item.title}
                            loading="lazy"
                            decoding="async"
                            className="poster-media h-full w-full object-cover"
                          />
                        ) : (
                          <div className="flex h-full w-full items-center justify-center p-2 text-center font-display text-xs font-bold text-white/80">
                            {companion.item.title}
                          </div>
                        )}
                      </div>
                    </button>

                    <div className="min-w-0 flex-1">
                      <h3 className="font-display text-lg font-bold leading-snug text-white [overflow-wrap:anywhere]">
                        {companion.item.title}
                      </h3>
                      <p className="mt-1 font-mono-tech text-xs text-[#A4A6BC]">
                        {companion.item.year ?? ''}
                        {companion.item.ratings?.imdb != null
                          ? ` · ★ ${Number(companion.item.ratings.imdb).toFixed(1)}`
                          : ''}
                        {companion.item.ratings?.rt_critic != null
                          ? ` · 🍅 ${Math.round(companion.item.ratings.rt_critic)}%`
                          : ''}
                      </p>
                      <p className="mt-2.5 text-xs leading-relaxed text-[#C7C9DA]">
                        {program.doubleFeature.dialogueNote}
                      </p>
                    </div>
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() => onSelectItem(companion.item)}
                  className="pressable focus-ring mt-5 inline-flex w-full items-center justify-center gap-1.5 rounded-full border border-white/[0.12] bg-white/[0.04] px-4 py-2 text-xs font-semibold text-white hover:border-[#7454FF] hover:bg-[#7454FF]/15"
                >
                  Abrir Segundo Filme da Sessão
                  <ArrowUpRightIcon className="h-3.5 w-3.5" />
                </button>
              </aside>
            )}
          </section>

          {/* Curated Showcase Grid */}
          {program.selection.length > 0 && (
            <section className="space-y-5">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <div>
                  <h2 className="font-display text-xl font-bold text-white sm:text-2xl">
                    Seleção da Mostra
                  </h2>
                  <p className="mt-0.5 text-xs text-[#A4A6BC]">{program.thesis}</p>
                </div>
                <span className="font-mono-tech text-xs text-[#6D7088]">
                  {pluralize(program.totalMatched, 'obra curada', 'obras curadas')}
                </span>
              </div>

              <div className="grid grid-cols-2 gap-x-4 gap-y-7 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
                {program.selection.map((entry, idx) => (
                  <DiscoverPosterCard
                    key={entry.item.rating_key ?? `${entry.item.title}-${idx}`}
                    item={entry.item}
                    variant="grid"
                    onSelect={onSelectItem}
                  />
                ))}
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
