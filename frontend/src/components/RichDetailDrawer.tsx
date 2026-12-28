import { useEffect, useRef, useState } from 'react';
import { cn } from '../utils/cn';
import {
  getDownloadOptions,
  getRichDetails,
  getSeasonEpisodes,
  getTrailer,
  resolveImageUrl,
  startHomeDownload,
} from '../api/client';
import type {
  CastMember,
  DiscoverItem,
  DownloadCandidate,
  EpisodeDetail,
  RichDetailsResponse,
} from '../types/curator';
import { DiscoverPosterCard } from './DiscoverPosterCard';
import { ArrowUpRightIcon, ChevronLeftIcon, CloseIcon, DownloadIcon, PlayIcon } from './Icons';
import { toast } from './Toast';

interface RichDetailDrawerProps {
  item: DiscoverItem | null;
  onClose: () => void;
  onSelectSimilar: (item: DiscoverItem) => void;
  onDownloadStarted: () => void;
}

function normalizeCast(entries?: Array<string | CastMember>): CastMember[] {
  if (!entries) return [];
  return entries
    .map((entry): CastMember | null => {
      if (typeof entry === 'string') return { name: entry };
      if (entry && entry.name) return entry;
      return null;
    })
    .filter((m): m is CastMember => m !== null);
}

type RawEpisode = EpisodeDetail & { season?: number; episode?: number; air_date?: string };

function normalizeEpisodes(list?: RawEpisode[]): EpisodeDetail[] {
  if (!list) return [];
  return list.map((ep, idx) => ({
    ...ep,
    season_number: ep.season_number ?? ep.season ?? 0,
    episode_number: ep.episode_number ?? ep.episode ?? idx + 1,
  }));
}

function formatMinutes(total: number): string {
  const h = Math.floor(total / 60);
  const m = total % 60;
  if (h === 0) return `${m} min`;
  return m === 0 ? `${h}h` : `${h}h ${m}m`;
}

const FACT_LABELS: Record<string, string> = {
  countries: 'País de Origem',
  original_language: 'Idioma Original',
  language: 'Idioma',
  network: 'Emissora',
  budget: 'Orçamento',
  revenue: 'Bilheteria',
  status: 'Status',
};

function initialsOf(name: string): string {
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? '')
    .join('');
}

export function RichDetailDrawer({
  item,
  onClose,
  onSelectSimilar,
  onDownloadStarted,
}: RichDetailDrawerProps) {
  const [rendered, setRendered] = useState<DiscoverItem | null>(item);
  const [isOpen, setIsOpen] = useState(false);
  const scrollContainerRef = useRef<HTMLDivElement>(null);

  const [details, setDetails] = useState<RichDetailsResponse | null>(null);
  const [loadingDetails, setLoadingDetails] = useState(false);

  const [trailerUrl, setTrailerUrl] = useState<string | null>(null);
  const [loadingTrailer, setLoadingTrailer] = useState(false);

  const [candidates, setCandidates] = useState<DownloadCandidate[] | null>(null);
  const [loadingCandidates, setLoadingCandidates] = useState(false);
  const [startingTitle, setStartingTitle] = useState<string | null>(null);

  const [activeSeason, setActiveSeason] = useState<number | null>(null);
  const [episodes, setEpisodes] = useState<EpisodeDetail[]>([]);
  const [loadingEpisodes, setLoadingEpisodes] = useState(false);

  useEffect(() => {
    if (item) {
      setRendered(item);
      setDetails(null);
      setTrailerUrl(null);
      setCandidates(null);
      setActiveSeason(null);
      setEpisodes([]);
      scrollContainerRef.current?.scrollTo({ top: 0 });
      const frame = requestAnimationFrame(() => setIsOpen(true));
      return () => cancelAnimationFrame(frame);
    }
    setIsOpen(false);
    const timeout = window.setTimeout(() => setRendered(null), 200);
    return () => window.clearTimeout(timeout);
  }, [item]);

  useEffect(() => {
    if (!item) return;
    let cancelled = false;
    setLoadingDetails(true);
    getRichDetails({
      title: item.title,
      mediaType: item.media_type,
      year: item.year,
      ratingKey: item.rating_key,
      guidId: item.guid_id,
      originalTitle: item.original_title,
      imdbId: item.imdb_id,
    })
      .then((res) => {
        if (cancelled) return;
        setDetails(res);
        const initial = normalizeEpisodes(res.initial_episodes as RawEpisode[] | undefined);
        if (initial.length > 0) {
          setEpisodes(initial);
          setActiveSeason(initial[0]?.season_number ?? res.seasons?.[0]?.season_number ?? 1);
        } else if (res.seasons && res.seasons.length > 0) {
          const firstSeason = res.seasons[0];
          if (firstSeason) {
            setActiveSeason(firstSeason.season_number);
          }
        }
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setLoadingDetails(false);
      });

    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose();
    }
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    window.addEventListener('keydown', onKeyDown);
    return () => {
      cancelled = true;
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [item, onClose]);

  if (!rendered) return null;

  const title = details?.title ?? rendered.title;
  const originalTitle = details?.original_title ?? rendered.original_title;
  const year = details?.year ?? rendered.year;
  const mediaType: 'movie' | 'show' =
    (details?.media_type ?? rendered.media_type) === 'show' ? 'show' : 'movie';
  const summary = details?.summary || rendered.summary || '';
  const tagline = details?.tagline ?? null;
  const genres = details?.genres?.length ? details.genres : rendered.genres ?? [];
  const cast = normalizeCast(details?.cast?.length ? details.cast : details?.actors);
  const crew = normalizeCast(details?.crew?.length ? details.crew : details?.directors);
  const people = [...crew.slice(0, 2), ...cast].slice(0, 10);
  const reviews = details?.reviews ?? [];
  const similar = details?.similar ?? [];
  const seasons = details?.seasons ?? [];
  const durationMin = details?.duration_minutes ?? details?.duration_min ?? null;
  const backdrop = resolveImageUrl(details?.art_url ?? rendered.art_url);
  const poster = resolveImageUrl(details?.poster_url ?? rendered.poster_url ?? rendered.thumb);

  const imdb = details?.ratings?.imdb ?? rendered.ratings?.imdb ?? rendered.imdb_rating;
  const rtCritic = details?.ratings?.rt_critic ?? rendered.ratings?.rt_critic ?? rendered.rt_critic;
  const rtAudience =
    details?.ratings?.rt_audience ?? rendered.ratings?.rt_audience ?? rendered.rt_audience;
  const tmdb = details?.ratings?.tmdb ?? rendered.ratings?.tmdb;
  const owned = Boolean(details?.in_library || rendered.in_library || rendered.in_plex);

  const factEntries: Array<{ label: string; value: string }> = [];
  if (details?.release_date_br || details?.release_date) {
    factEntries.push({
      label: 'Lançamento',
      value: (() => {
        const raw = String(details.release_date_br ?? details.release_date);
        const m = raw.match(/^(\d{4})-(\d{2})-(\d{2})/);
        return m ? `${m[3]}/${m[2]}/${m[1]}` : raw;
      })(),
    });
  }
  if (durationMin && mediaType === 'movie') {
    factEntries.push({ label: 'Duração', value: formatMinutes(durationMin) });
  } else if (durationMin) {
    factEntries.push({ label: 'Duração por Episódio', value: formatMinutes(durationMin) });
  }
  if (details?.season_count) {
    factEntries.push({
      label: 'Temporadas',
      value: `${details.season_count} ${details.season_count === 1 ? 'temporada' : 'temporadas'}`,
    });
  }
  if (details?.episode_count) {
    factEntries.push({ label: 'Episódios', value: String(details.episode_count) });
  }
  if (details?.content_rating) {
    factEntries.push({ label: 'Classificação', value: details.content_rating });
  }
  const factsRaw = (details?.facts ?? {}) as Record<string, unknown>;
  const studio = details?.studio ?? (typeof factsRaw.studio === 'string' ? factsRaw.studio : null);
  if (studio) {
    factEntries.push({ label: 'Estúdio', value: studio });
  }
  for (const [k, label] of Object.entries(FACT_LABELS)) {
    const v = factsRaw[k];
    if (v == null) continue;
    const value = Array.isArray(v) ? v.filter(Boolean).join(', ') : String(v).trim();
    if (value) factEntries.push({ label, value });
  }

  async function handleLoadTrailer() {
    if (trailerUrl) {
      setTrailerUrl(null);
      return;
    }
    setLoadingTrailer(true);
    try {
      const res = await getTrailer({ title, year, mediaType });
      const embed =
        res.embed_url ??
        (res.youtube_id
          ? `https://www.youtube-nocookie.com/embed/${res.youtube_id}?autoplay=1`
          : null);
      if (embed) {
        setTrailerUrl(embed);
      } else {
        toast.error('Trailer não encontrado no YouTube');
      }
    } catch {
      toast.error('Não foi possível carregar o trailer');
    } finally {
      setLoadingTrailer(false);
    }
  }

  async function handleFindOptions() {
    setLoadingCandidates(true);
    try {
      const res = await getDownloadOptions({
        title,
        original_title: originalTitle,
        year,
        media_type: mediaType,
      });
      setCandidates(res.candidates ?? []);
      if ((res.candidates ?? []).length === 0) {
        toast.error('Nenhuma opção 4K/1080p encontrada nos indexadores agora');
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Erro ao buscar opções de download');
    } finally {
      setLoadingCandidates(false);
    }
  }

  async function handleStartDownload(candidate: DownloadCandidate) {
    setStartingTitle(candidate.title);
    try {
      await startHomeDownload({
        title,
        media_type: mediaType,
        candidate,
      });
      toast.success(`Download iniciado: ${title}`);
      onDownloadStarted();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Erro ao iniciar download');
    } finally {
      setStartingTitle(null);
    }
  }

  async function handleSelectSeason(seasonNumber: number, seasonKey?: string) {
    setActiveSeason(seasonNumber);
    if (!seasonKey) return;
    setLoadingEpisodes(true);
    try {
      const res = await getSeasonEpisodes({
        seasonKey,
        showTitle: title,
        seasonNumber,
      });
      setEpisodes(normalizeEpisodes(res.episodes as RawEpisode[] | undefined));
    } catch {
      setEpisodes([]);
    } finally {
      setLoadingEpisodes(false);
    }
  }

  return (
    <div
      ref={scrollContainerRef}
      role="dialog"
      aria-modal="true"
      aria-label={`Detalhes de ${title}`}
      data-open={isOpen}
      className="detail-overlay fixed inset-0 z-50 overflow-y-auto bg-[#09090F]"
    >
      {/* Floating Top Return Bar (Ref #2) */}
      <div className="sticky top-0 z-30 flex items-center justify-between px-5 py-4 sm:px-8 lg:px-12">
        <button
          type="button"
          onClick={onClose}
          className="pressable focus-ring inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-[#09090F]/75 px-4 py-2 text-xs font-semibold text-white backdrop-blur-md hover:border-white/30"
        >
          <ChevronLeftIcon className="h-4 w-4" />
          Voltar
        </button>

        <button
          type="button"
          onClick={onClose}
          aria-label="Fechar página de detalhes"
          className="pressable focus-ring flex h-9 w-9 items-center justify-center rounded-full border border-white/15 bg-[#09090F]/75 text-white/85 backdrop-blur-md hover:border-white/30 hover:text-white"
        >
          <CloseIcon className="h-4 w-4" />
        </button>
      </div>

      {/* Full-Bleed Atmospheric Hero (Ref #2 HBO Max + Ref #3 Rewind) */}
      <section className="relative -mt-[68px] w-full overflow-hidden">
        <div className="relative min-h-[460px] sm:min-h-[520px]">
          {backdrop && (
            <img
              src={backdrop}
              alt=""
              className="absolute inset-0 h-full w-full object-cover object-top opacity-65"
            />
          )}
          <div
            className="pointer-events-none absolute inset-0"
            style={{
              background:
                'radial-gradient(65% 85% at 14% 40%, rgba(116,84,255,0.34) 0%, transparent 62%), linear-gradient(90deg, rgba(9,9,15,0.95) 0%, rgba(9,9,15,0.72) 48%, rgba(9,9,15,0.22) 100%), linear-gradient(180deg, rgba(9,9,15,0.5) 0%, rgba(9,9,15,0.18) 32%, rgba(9,9,15,0.85) 82%, #09090F 100%)',
            }}
          />

          <div className="relative z-10 mx-auto max-w-[1280px] px-5 pb-10 pt-28 sm:px-8 lg:px-12">
            <div className="flex flex-col gap-7 sm:flex-row sm:items-end">
              {/* Poster + Watch Trailer button directly beneath (Ref #3) */}
              <div className="flex w-36 shrink-0 flex-col gap-3 sm:w-44">
                <div className="aspect-[2/3] w-full overflow-hidden rounded-xl border border-white/15 bg-[#12121D] shadow-2xl">
                  {poster ? (
                    <img src={poster} alt={title} className="h-full w-full object-cover" />
                  ) : (
                    <div className="flex h-full w-full items-center justify-center p-3 text-center font-display text-base font-bold text-white/85">
                      {title}
                    </div>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => void handleLoadTrailer()}
                  disabled={loadingTrailer}
                  className="pressable focus-ring inline-flex w-full items-center justify-center gap-2 rounded-full bg-white px-4 py-2.5 text-xs font-bold text-[#09090F] hover:bg-white/90 disabled:opacity-50"
                >
                  <PlayIcon className="h-3.5 w-3.5" />
                  {loadingTrailer ? 'Buscando...' : trailerUrl ? 'Fechar Trailer' : 'Ver Trailer'}
                </button>
              </div>

              {/* Title, Meta, Synopsis, Primary CTA (Ref #2 + #3) */}
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2.5 font-mono-tech text-xs text-[#C7C9DA]">
                  <span className="uppercase tracking-[0.16em] text-[#C4B5FD]">
                    {mediaType === 'show' ? 'Série' : 'Filme'}
                  </span>
                  {year && <span>{year}</span>}
                  {durationMin != null && durationMin > 0 && mediaType === 'movie' && (
                    <span>{formatMinutes(durationMin)}</span>
                  )}
                  {details?.season_count != null && details.season_count > 0 && (
                    <span>
                      {details.season_count}{' '}
                      {details.season_count === 1 ? 'Temporada' : 'Temporadas'}
                    </span>
                  )}
                  {details?.content_rating && (
                    <span className="rounded border border-white/20 px-1.5 py-0.5 text-[10px]">
                      {details.content_rating}
                    </span>
                  )}
                </div>

                <h1 className="mt-2 font-display text-3xl font-extrabold leading-[1.06] tracking-[-0.025em] text-white [text-wrap:balance] sm:text-5xl">
                  {title}
                </h1>

                {originalTitle && originalTitle !== title && (
                  <p className="mt-1 text-sm italic text-[#A4A6BC]">{originalTitle}</p>
                )}

                {tagline && (
                  <p className="mt-3 text-sm font-medium text-[#C4B5FD]">“{tagline}”</p>
                )}

                {summary && (
                  <p className="mt-3 max-w-2xl text-sm leading-relaxed text-[#D8DAE8] sm:text-[15px]">
                    {summary}
                  </p>
                )}

                {/* Genre Pills */}
                {genres.length > 0 && (
                  <div className="mt-4 flex flex-wrap gap-1.5">
                    {genres.map((g) => (
                      <span
                        key={g}
                        className="rounded-full border border-white/[0.12] bg-white/[0.06] px-3 py-1 text-xs font-medium text-[#E2E4F0] backdrop-blur-sm"
                      >
                        {g}
                      </span>
                    ))}
                  </div>
                )}

                {/* Primary Actions */}
                <div className="mt-6 flex flex-wrap items-center gap-3">
                  <button
                    type="button"
                    onClick={() => void handleFindOptions()}
                    disabled={loadingCandidates}
                    className="pressable focus-ring inline-flex items-center gap-2 rounded-full bg-[#7454FF] px-6 py-3 text-xs font-bold text-white shadow-[0_10px_28px_-8px_rgba(116,84,255,0.75)] hover:bg-[#8A6EFF] disabled:opacity-50"
                  >
                    <DownloadIcon className="h-4 w-4" />
                    {loadingCandidates ? 'Buscando 4K HDR...' : 'Buscar Opções 4K HDR'}
                  </button>

                  {owned && (
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/35 bg-emerald-500/15 px-4 py-2.5 font-mono-tech text-xs text-emerald-300">
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                      Disponível no seu Plex
                    </span>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Main Detail Body */}
      <div className="mx-auto max-w-[1280px] space-y-12 px-5 pb-20 pt-4 sm:px-8 lg:px-12">
        {/* Inline YouTube Trailer */}
        {trailerUrl && (
          <section className="overflow-hidden rounded-2xl border border-white/10 bg-black shadow-2xl">
            <div className="aspect-video w-full">
              <iframe
                src={trailerUrl}
                title={`Trailer de ${title}`}
                allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                allowFullScreen
                className="h-full w-full"
              />
            </div>
          </section>
        )}

        {/* Download Candidates Panel */}
        {candidates && (
          <section className="space-y-3 rounded-2xl border border-[#7454FF]/35 bg-[#12121D] p-5 sm:p-6">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-display text-base font-bold text-white">
                Opções 4K HDR &amp; 1080p Ranqueadas ({candidates.length})
              </h2>
              <span className="font-mono-tech text-[11px] text-[#A4A6BC]">
                Compatibilidade TV Samsung verificada
              </span>
            </div>
            {candidates.length === 0 ? (
              <p className="text-xs text-[#A4A6BC]">Nenhuma versão encontrada no momento.</p>
            ) : (
              <ul className="space-y-2">
                {candidates.slice(0, 8).map((cand, idx) => (
                  <li
                    key={cand.title + idx}
                    className="flex flex-col gap-2.5 rounded-xl border border-white/[0.07] bg-[#09090F] p-3.5 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-mono-tech text-xs text-[#F4F4F8]">{cand.title}</p>
                      <div className="mt-1 flex flex-wrap items-center gap-2.5 font-mono-tech text-[11px] text-[#A4A6BC]">
                        {cand.resolution && <span>{cand.resolution}p</span>}
                        {cand.hdr_type && (
                          <span
                            className={cn(
                              cand.hdr_type === 'DoVi Only'
                                ? 'text-rose-400'
                                : 'text-emerald-300',
                            )}
                          >
                            {cand.hdr_type}
                          </span>
                        )}
                        {cand.size_gb != null && <span>{cand.size_gb.toFixed(1)} GB</span>}
                        {cand.seeders != null && <span>{cand.seeders} seeds</span>}
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={startingTitle === cand.title}
                      onClick={() => void handleStartDownload(cand)}
                      className="pressable focus-ring shrink-0 rounded-full bg-[#7454FF] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#8A6EFF] disabled:opacity-50"
                    >
                      {startingTitle === cand.title ? 'Enviando...' : 'Baixar'}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}

        {/* Ratings Strip (Ref #3 Rewind) */}
        {(imdb != null || rtCritic != null || rtAudience != null || tmdb != null) && (
          <section className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-white/[0.08] bg-[#12121D] px-6 py-4">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.14em] text-[#A4A6BC]">
                Avaliações da Crítica &amp; Público
              </p>
              {imdb != null && (
                <p className="mt-1 font-mono-tech text-2xl font-bold text-[#F5C518]">
                  ★ {Number(imdb).toFixed(1)}
                  <span className="text-xs font-normal text-[#6D7088]"> / 10</span>
                </p>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              {imdb != null && (
                <div className="flex items-center gap-2 rounded-full border border-[#F5C518]/30 bg-[#F5C518]/10 px-3.5 py-1.5 font-mono-tech text-xs text-[#F5C518]">
                  <span className="font-bold">IMDb</span>
                  <span>{Number(imdb).toFixed(1)}</span>
                </div>
              )}
              {rtCritic != null && (
                <div className="flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3.5 py-1.5 font-mono-tech text-xs text-white">
                  <span>🍅 Crítica</span>
                  <span className="font-semibold">{Math.round(rtCritic)}%</span>
                </div>
              )}
              {rtAudience != null && (
                <div className="flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3.5 py-1.5 font-mono-tech text-xs text-white">
                  <span>🍿 Público</span>
                  <span className="font-semibold">{Math.round(rtAudience)}%</span>
                </div>
              )}
              {tmdb != null && (
                <div className="flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3.5 py-1.5 font-mono-tech text-xs text-[#C7C9DA]">
                  <span>TMDb</span>
                  <span className="font-semibold">{Number(tmdb).toFixed(1)}</span>
                </div>
              )}
            </div>
          </section>
        )}

        {/* HBO Max Seasons & 16:9 Episodes Rail (Ref #2) */}
        {seasons.length > 0 && (
          <section className="space-y-5">
            <div className="flex flex-wrap items-center gap-5 border-b border-white/[0.08] pb-3">
              {seasons.map((s) => {
                const active = activeSeason === s.season_number;
                return (
                  <button
                    key={s.season_number}
                    type="button"
                    onClick={() =>
                      void handleSelectSeason(
                        s.season_number,
                        s.season_key ?? (s as { rating_key?: string }).rating_key,
                      )
                    }
                    className={cn(
                      'pressable focus-ring text-sm transition-colors',
                      active
                        ? 'font-bold text-white'
                        : 'font-medium text-[#6D7088] hover:text-[#C7C9DA]',
                    )}
                  >
                    Temporada {s.season_number}
                  </button>
                );
              })}
            </div>

            {loadingEpisodes ? (
              <p className="text-xs text-[#A4A6BC]">Carregando episódios...</p>
            ) : episodes.length > 0 ? (
              <div
                className="-mx-5 flex gap-4 overflow-x-auto px-5 pb-2 sm:-mx-8 sm:px-8 lg:-mx-12 lg:px-12"
                style={{ scrollbarWidth: 'none' }}
              >
                {episodes.map((ep, epIdx) => {
                  const thumb = resolveImageUrl(ep.thumb_url ?? ep.thumb);
                  return (
                    <article
                      key={`${ep.season_number}-${ep.episode_number}-${epIdx}`}
                      className="flex w-[264px] shrink-0 flex-col sm:w-[296px]"
                    >
                      <div className="relative aspect-[16/9] w-full overflow-hidden rounded-xl border border-white/[0.08] bg-[#12121D]">
                        {thumb ? (
                          <img
                            src={thumb}
                            alt={ep.title}
                            loading="lazy"
                            className="h-full w-full object-cover"
                          />
                        ) : (
                          <div className="flex h-full w-full items-center justify-center font-mono-tech text-xs text-[#6D7088]">
                            T{ep.season_number} · E{String(ep.episode_number).padStart(2, '0')}
                          </div>
                        )}
                        {ep.in_library && (
                          <span className="absolute right-2.5 top-2.5 rounded-full bg-emerald-500/90 px-2 py-0.5 font-mono-tech text-[10px] font-semibold text-[#09090F]">
                            No Plex
                          </span>
                        )}
                      </div>
                      <div className="mt-2.5 flex items-baseline justify-between gap-2">
                        <h3 className="truncate text-sm font-semibold text-white">
                          Episódio {ep.episode_number} · {ep.title}
                        </h3>
                        {ep.duration_minutes != null && ep.duration_minutes > 0 && (
                          <span className="shrink-0 font-mono-tech text-[11px] text-[#A4A6BC]">
                            {ep.duration_minutes} min
                          </span>
                        )}
                      </div>
                      {ep.summary && (
                        <p className="mt-1 line-clamp-3 text-xs leading-relaxed text-[#A4A6BC]">
                          {ep.summary}
                        </p>
                      )}
                    </article>
                  );
                })}
              </div>
            ) : (
              <p className="text-xs text-[#6D7088]">
                Selecione uma temporada acima para listar os episódios.
              </p>
            )}
          </section>
        )}

        {/* Circular Cast & Crew Row (Ref #3 Rewind) */}
        {people.length > 0 && (
          <section className="space-y-4">
            <h2 className="font-display text-lg font-bold text-white">Elenco &amp; Equipe</h2>
            <div
              className="-mx-5 flex gap-5 overflow-x-auto px-5 pb-2 sm:-mx-8 sm:px-8 lg:-mx-12 lg:px-12"
              style={{ scrollbarWidth: 'none' }}
            >
              {people.map((person, idx) => {
                const avatar = resolveImageUrl(person.thumb);
                return (
                  <div
                    key={`${person.name}-${idx}`}
                    className="flex w-24 shrink-0 flex-col items-center text-center"
                  >
                    <div className="h-20 w-20 overflow-hidden rounded-full border border-white/[0.12] bg-[#161626]">
                      {avatar ? (
                        <img
                          src={avatar}
                          alt={person.name}
                          loading="lazy"
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <div className="flex h-full w-full items-center justify-center font-mono-tech text-sm font-semibold text-[#A78BFA]">
                          {initialsOf(person.name)}
                        </div>
                      )}
                    </div>
                    <p className="mt-2 line-clamp-2 text-xs font-semibold leading-snug text-[#F4F4F8]">
                      {person.name}
                    </p>
                    {person.role && (
                      <p className="mt-0.5 line-clamp-1 text-[11px] text-[#6D7088]">
                        {person.role}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
        )}

        {/* Recent Critic Reviews (Ref #3 Rewind) */}
        {reviews.length > 0 && (
          <section className="space-y-4">
            <h2 className="font-display text-lg font-bold text-white">Críticas Recentes</h2>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {reviews.slice(0, 4).map((rev, idx) => (
                <article
                  key={`${rev.author ?? 'critic'}-${idx}`}
                  className="flex flex-col justify-between rounded-2xl border border-white/[0.08] bg-[#12121D] p-5"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-semibold text-white">
                          {rev.author || 'Crítico'}
                        </p>
                        {rev.source && (
                          <p className="truncate text-xs text-[#6D7088]">{rev.source}</p>
                        )}
                      </div>
                      {rev.verdict && (
                        <span
                          className={cn(
                            'shrink-0 rounded-full px-2.5 py-0.5 font-mono-tech text-[10px] font-semibold',
                            rev.fresh === false
                              ? 'bg-rose-500/15 text-rose-300'
                              : 'bg-emerald-500/15 text-emerald-300',
                          )}
                        >
                          {rev.verdict}
                        </span>
                      )}
                    </div>
                    <p className="mt-3 text-xs leading-relaxed text-[#D8DAE8] sm:text-[13px]">
                      “{rev.text}”
                    </p>
                  </div>
                  {rev.link && (
                    <a
                      href={rev.link}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mt-4 inline-flex items-center gap-1 text-xs font-medium text-[#A78BFA] hover:text-white"
                    >
                      Ler crítica completa
                      <ArrowUpRightIcon className="h-3.5 w-3.5" />
                    </a>
                  )}
                </article>
              ))}
            </div>
          </section>
        )}

        {/* Technical Fact Sheet (Ref #3) */}
        {factEntries.length > 0 && (
          <section className="space-y-4">
            <h2 className="font-display text-lg font-bold text-white">Ficha Técnica</h2>
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {factEntries.map((fact) => (
                <div
                  key={fact.label}
                  className="rounded-xl border border-white/[0.07] bg-[#12121D] px-4 py-3"
                >
                  <dt className="text-[11px] uppercase tracking-wider text-[#6D7088]">
                    {fact.label}
                  </dt>
                  <dd className="mt-1 text-sm font-medium text-[#F4F4F8]">{fact.value}</dd>
                </div>
              ))}
            </dl>
          </section>
        )}

        {/* Similar Titles Rail — "Porque você gostou de ..." (Ref #2 & #3) */}
        {similar.length > 0 && (
          <section className="space-y-4 border-t border-white/[0.07] pt-10">
            <h2 className="font-display text-lg font-bold text-white">
              Porque você gostou de “{title}”
            </h2>
            <div
              className="-mx-5 flex gap-4 overflow-x-auto px-5 pb-2 sm:-mx-8 sm:px-8 lg:-mx-12 lg:px-12"
              style={{ scrollbarWidth: 'none' }}
            >
              {similar.slice(0, 12).map((sim, idx) => (
                <DiscoverPosterCard
                  key={sim.rating_key ?? sim.title + idx}
                  item={sim}
                  onSelect={(next) => onSelectSimilar(next)}
                />
              ))}
            </div>
          </section>
        )}

        {loadingDetails && (
          <p className="font-mono-tech text-xs text-[#6D7088]">
            Carregando ficha técnica, elenco e críticas...
          </p>
        )}
      </div>
    </div>
  );
}
