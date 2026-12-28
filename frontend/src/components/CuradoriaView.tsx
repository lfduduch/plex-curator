import { useMemo } from 'react';
import { cn } from '../utils/cn';
import type { MediaItem } from '../types/media';
import { CURATION_PRESETS, curateLibrary } from '../domain/curation';
import { buildPosterTheme, formatTechSpec, pluralize } from '../domain/media';
import { ArrowUpRightIcon, CloseIcon, SearchIcon, SparklesIcon } from './Icons';
import { PosterArtwork } from './PosterArtwork';
import { PosterCard } from './PosterCard';

interface CuradoriaViewProps {
  movies: MediaItem[];
  query: string;
  activePresetId: string | null;
  onQueryChange: (value: string) => void;
  onPresetToggle: (presetId: string) => void;
  onClearFilters: () => void;
  onSelectMovie: (movie: MediaItem) => void;
}

export function CuradoriaView({
  movies,
  query,
  activePresetId,
  onQueryChange,
  onPresetToggle,
  onClearFilters,
  onSelectMovie,
}: CuradoriaViewProps) {
  const result = useMemo(
    () => curateLibrary(movies, query, activePresetId),
    [movies, query, activePresetId],
  );

  const featured = result.featured;
  const featuredTheme = featured ? buildPosterTheme(featured.movie) : null;
  const hasFilters = Boolean(query.trim() || activePresetId);

  return (
    <div className="space-y-10">
      {/* Editorial Hero & Reference Prompt */}
      <section className="space-y-5">
        <div className="max-w-2xl">
          <p className="inline-flex items-center gap-2 font-mono-tech text-[11px] uppercase tracking-[0.2em] text-[#E5A93B]">
            <SparklesIcon className="h-3.5 w-3.5" />
            Hoje à Noite &amp; Referências
          </p>
          <h1 className="mt-2 font-display text-3xl leading-[1.1] tracking-[-0.015em] text-[#F3F4F6] [text-wrap:balance] sm:text-4xl">
            Curadoria por fotografia, direção de arte e ritmo.
          </h1>
        </div>

        {/* Prompt Input */}
        <div className="max-w-3xl">
          <label htmlFor="curation-prompt" className="sr-only">
            Descreva iluminação, clima, direção de arte ou duração
          </label>
          <div className="relative flex items-center rounded-xl border border-white/[0.1] bg-[#12141A] transition-[border-color] duration-150 focus-within:border-[#E5A93B]/60">
            <SearchIcon className="pointer-events-none ml-4 h-4 w-4 shrink-0 text-[#6E7585]" />
            <input
              id="curation-prompt"
              type="text"
              value={query}
              onChange={(e) => onQueryChange(e.target.value)}
              placeholder="Ex.: luz quente 3200K, arquitetura brutalista, Wong Kar-wai, < 105 min..."
              className="min-w-0 flex-1 bg-transparent px-3.5 py-3.5 text-sm text-[#F3F4F6] placeholder-[#6E7585] focus:outline-none"
            />
            {query && (
              <button
                type="button"
                onClick={() => onQueryChange('')}
                aria-label="Limpar busca de curadoria"
                className="pressable mr-2.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-[#6E7585] hover:bg-white/[0.06] hover:text-white"
              >
                <CloseIcon className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          {/* Art-Direction Quick Chips */}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {CURATION_PRESETS.map((preset) => {
              const active = activePresetId === preset.id;
              return (
                <button
                  key={preset.id}
                  type="button"
                  onClick={() => onPresetToggle(preset.id)}
                  className={cn(
                    'pressable focus-ring whitespace-nowrap rounded-full border px-3.5 py-1.5 text-xs font-medium',
                    active
                      ? 'border-[#E5A93B]/70 bg-[#E5A93B]/15 text-[#F8D891]'
                      : 'border-white/[0.08] bg-[#12141A] text-[#A1A7B5] hover:border-white/20 hover:text-[#F3F4F6]',
                  )}
                >
                  {preset.label}
                </button>
              );
            })}
            {hasFilters && (
              <button
                type="button"
                onClick={onClearFilters}
                className="pressable focus-ring whitespace-nowrap rounded-full px-2.5 py-1.5 text-xs text-[#6E7585] hover:text-[#F3F4F6]"
              >
                Limpar
              </button>
            )}
          </div>
        </div>
      </section>

      {/* Empty State */}
      {!featured ? (
        <section className="rounded-2xl border border-white/[0.08] bg-[#12141A] px-6 py-14 text-center">
          <p className="font-display text-xl text-[#F3F4F6]">
            {movies.length === 0
              ? 'Nenhum filme no cache local ainda.'
              : 'Nenhuma referência encontrada para esse recorte.'}
          </p>
          <p className="mx-auto mt-2 max-w-md text-sm text-[#A1A7B5]">
            {movies.length === 0
              ? 'Use o botão Sincronizar no topo para carregar o acervo local.'
              : 'Tente termos mais amplos de atmosfera, diretor ou limpe o filtro ativo.'}
          </p>
          {hasFilters && (
            <button
              type="button"
              onClick={onClearFilters}
              className="pressable focus-ring mt-5 rounded-lg border border-[#E5A93B]/40 bg-[#E5A93B]/15 px-4 py-2 text-xs font-medium text-[#F8D891] hover:bg-[#E5A93B]/25"
            >
              Limpar filtros de curadoria
            </button>
          )}
        </section>
      ) : (
        <>
          {/* Featured Editorial Pick */}
          <section
            className="relative overflow-hidden rounded-2xl border border-white/[0.09] bg-[#12141A]"
            style={{
              backgroundImage: featuredTheme
                ? `radial-gradient(85% 95% at 12% 20%, ${featuredTheme.glow} 0%, transparent 58%)`
                : undefined,
            }}
          >
            <div className="grid grid-cols-1 gap-6 p-5 sm:p-8 lg:grid-cols-[240px_minmax(0,1fr)] lg:gap-10">
              <button
                type="button"
                onClick={() => onSelectMovie(featured.movie)}
                className="poster-card focus-ring mx-auto w-52 sm:w-60 lg:mx-0 lg:w-full"
              >
                <PosterArtwork movie={featured.movie} size="featured" />
              </button>

              <div className="flex min-w-0 flex-col justify-between">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded-full border border-[#E5A93B]/35 bg-[#E5A93B]/12 px-2.5 py-0.5 font-mono-tech text-[10px] uppercase tracking-[0.16em] text-[#E5A93B]">
                      Destaque Editorial
                    </span>
                    <span className="text-xs text-[#A1A7B5]">{result.activeLabel}</span>
                  </div>

                  <h2 className="mt-3 font-display text-3xl leading-[1.12] text-[#F3F4F6] [overflow-wrap:anywhere] sm:text-4xl">
                    {featured.movie.title}
                  </h2>

                  <p className="mt-2 text-sm text-[#A1A7B5]">
                    {[
                      featured.movie.directors.join(', '),
                      featured.movie.year,
                      featured.movie.studio,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </p>

                  <p className="mt-4 max-w-2xl text-sm leading-relaxed text-[#D1D5DB] [overflow-wrap:anywhere]">
                    {featured.rationale}
                  </p>

                  {featured.matchTags.length > 0 && (
                    <div className="mt-4 flex flex-wrap gap-1.5">
                      {featured.matchTags.map((tag) => (
                        <span
                          key={tag}
                          className="whitespace-nowrap rounded-md border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-[11px] text-[#A1A7B5]"
                        >
                          {tag}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <div className="mt-6 flex flex-wrap items-center justify-between gap-4 border-t border-white/[0.08] pt-5">
                  <div className="min-w-0">
                    <p className="font-mono-tech text-xs text-[#F3F4F6]">
                      {formatTechSpec(featured.movie)}
                    </p>
                    <p className="mt-0.5 text-xs text-[#6E7585]">
                      {featured.movie.view_count === 0
                        ? 'Nunca visto na sua biblioteca'
                        : `Assistido ${featured.movie.view_count}×`}
                      {featured.movie.audience_rating != null &&
                        ` · Nota ${featured.movie.audience_rating.toFixed(1)}`}
                    </p>
                  </div>

                  <button
                    type="button"
                    onClick={() => onSelectMovie(featured.movie)}
                    className="pressable focus-ring inline-flex shrink-0 items-center gap-2 rounded-lg bg-[#E5A93B] px-4 py-2.5 text-xs font-semibold text-[#0B0C0F] hover:bg-[#F0BC58]"
                  >
                    Inspecionar Ficha
                    <ArrowUpRightIcon className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            </div>
          </section>

          {/* Curated Rail */}
          {result.rail.length > 0 && (
            <section className="space-y-5">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <div>
                  <h2 className="font-display text-2xl text-[#F3F4F6]">Trilha Curada</h2>
                  <p className="mt-0.5 text-xs text-[#A1A7B5]">{result.activeDescription}</p>
                </div>
                <span className="font-mono-tech text-xs text-[#6E7585]">
                  {pluralize(result.totalMatched, 'candidato', 'candidatos')}
                </span>
              </div>

              <div className="grid grid-cols-2 gap-x-4 gap-y-7 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5">
                {result.rail.map((pick) => (
                  <PosterCard
                    key={pick.movie.rating_key}
                    movie={pick.movie}
                    onSelect={onSelectMovie}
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
