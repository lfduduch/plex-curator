import { useState } from 'react';
import { cn } from '../utils/cn';
import type { DiscoverItem } from '../types/curator';
import { resolveImageUrl } from '../api/client';

function getImdb(item: DiscoverItem): number | null {
  const v = item.ratings?.imdb ?? item.imdb_rating;
  return typeof v === 'number' && Number.isFinite(v) && v > 0 ? v : null;
}

function getRt(item: DiscoverItem): number | null {
  const v = item.ratings?.rt_critic ?? item.rt_critic;
  return typeof v === 'number' && Number.isFinite(v) && v > 0 ? Math.round(v) : null;
}

interface DiscoverPosterCardProps {
  item: DiscoverItem;
  onSelect: (item: DiscoverItem) => void;
  rank?: number;
  variant?: 'rail' | 'grid';
}

export function DiscoverPosterCard({
  item,
  onSelect,
  rank,
  variant = 'rail',
}: DiscoverPosterCardProps) {
  const [imgErr, setImgErr] = useState(false);
  const posterSrc = resolveImageUrl(
    item.poster_url ?? item.thumb,
    variant === 'grid' ? 'poster_grid' : 'poster_card',
  );
  const imdb = getImdb(item);
  const rt = getRt(item);
  const owned = Boolean(item.in_library || item.in_plex);
  const isUpcoming = Boolean(item.is_upcoming);

  const metaBits: string[] = [];
  if (item.year) metaBits.push(String(item.year));
  if (item.media_type === 'show') metaBits.push('Série');
  else if (item.media_type === 'movie') metaBits.push('Filme');

  return (
    <button
      type="button"
      onClick={() => onSelect(item)}
      className={cn(
        'poster-card focus-ring group flex min-w-0 flex-col text-left',
        variant === 'rail' ? 'w-[152px] shrink-0 sm:w-[174px]' : 'w-full',
      )}
    >
      {/* Ref #4 Top 10 architectural numeral directly above poster top-left */}
      {rank != null && (
        <span
          aria-hidden="true"
          className="font-display mb-1.5 pl-0.5 text-3xl font-bold leading-none tracking-tight text-white/35 sm:text-[38px]"
        >
          {rank}
        </span>
      )}

      <div className="poster-frame relative aspect-[2/3] w-full shrink-0 overflow-hidden rounded-lg border border-white/[0.08] bg-[#12121D]">
        {posterSrc && !imgErr ? (
          <img
            src={posterSrc}
            alt={item.title}
            loading="lazy"
            decoding="async"
            onError={() => setImgErr(true)}
            className="poster-media h-full w-full object-cover"
          />
        ) : (
          <div className="poster-media film-grain flex h-full w-full flex-col justify-between bg-gradient-to-br from-[#1b1530] via-[#12121d] to-[#09090f] p-3.5">
            <span className="font-mono-tech text-[10px] uppercase tracking-[0.16em] text-[#A78BFA]">
              {item.year ?? 'CATÁLOGO'}
            </span>
            <p className="font-display line-clamp-4 text-base font-bold leading-tight text-white/90 [overflow-wrap:anywhere]">
              {item.title}
            </p>
            <span className="h-0.5 w-5 rounded-full bg-[#7454FF]" />
          </div>
        )}
      </div>

      {/* Clean metadata strictly below poster */}
      <div className="mt-2.5 flex min-w-0 flex-col gap-1 px-0.5">
        <h3
          title={item.title}
          className="line-clamp-2 text-[13.5px] font-semibold leading-[1.3] text-[#F4F4F8] [overflow-wrap:anywhere] group-hover:text-white"
        >
          {item.title}
        </h3>

        {isUpcoming ? (
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px]">
            {item.release_date_br && (
              <span className="font-mono-tech font-medium text-[#A78BFA]">
                {item.release_date_br}
              </span>
            )}
            {item.countdown_label && (
              <span className="text-[#A4A6BC]">{item.countdown_label}</span>
            )}
          </div>
        ) : (
          <div className="flex items-center justify-between gap-2 text-[11px] text-[#A4A6BC]">
            <span className="truncate">{metaBits.join(' · ') || 'Título'}</span>
            {imdb != null && (
              <span className="shrink-0 font-mono-tech font-medium text-[#F5C518]">
                ★ {imdb.toFixed(1)}
              </span>
            )}
          </div>
        )}

        <div className="flex items-center justify-between gap-2 text-[11px] text-[#6D7088]">
          {isUpcoming ? (
            <span className="truncate font-mono-tech text-[10.5px] text-[#A4A6BC]">
              {item.release_channel === 'cinema'
                ? 'Cinemas'
                : item.release_provider
                  ? `VOD · ${item.release_provider}`
                  : item.season_label || 'Estreia'}
            </span>
          ) : (
            <span className="truncate font-mono-tech text-[10.5px]">
              {rt != null ? `🍅 ${rt}%` : item.genres?.[0] ?? ''}
            </span>
          )}

          {owned && (
            <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap font-mono-tech text-[10px] text-emerald-300">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
              No Plex
            </span>
          )}
        </div>
      </div>
    </button>
  );
}

/**
 * Ref #1 Compact 1-row "Continuar Assistindo" 16:9 card with thin progress bar.
 */
export function ContinueWatchingCard({
  item,
  onSelect,
}: {
  item: DiscoverItem;
  onSelect: (item: DiscoverItem) => void;
}) {
  const [imgErr, setImgErr] = useState(false);
  const artSrc = resolveImageUrl(item.art_url ?? item.poster_url, 'landscape_card');
  const progress = Math.max(0, Math.min(100, item.progress_pct ?? 0));

  return (
    <button
      type="button"
      onClick={() => onSelect(item)}
      className="poster-card focus-ring group flex w-[224px] shrink-0 flex-col text-left sm:w-[248px]"
    >
      <div className="poster-frame relative aspect-[16/9] w-full overflow-hidden rounded-lg border border-white/[0.08] bg-[#12121D]">
        {artSrc && !imgErr ? (
          <img
            src={artSrc}
            alt={item.title}
            loading="lazy"
            decoding="async"
            onError={() => setImgErr(true)}
            className="poster-media h-full w-full object-cover"
          />
        ) : (
          <div className="poster-media film-grain flex h-full w-full items-end bg-gradient-to-tr from-[#18142a] to-[#0f101a] p-3">
            <span className="font-display text-sm font-semibold text-white/90">{item.title}</span>
          </div>
        )}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-[3px] bg-white/15">
          <div
            className="h-full bg-[#8A6EFF]"
            style={{ width: `${Math.max(progress, 10)}%` }}
          />
        </div>
      </div>

      <div className="mt-2 min-w-0 px-0.5">
        <h3 className="truncate text-[13px] font-semibold text-[#F4F4F8] group-hover:text-white">
          {item.title}
        </h3>
        <p className="mt-0.5 truncate text-[11.5px] text-[#A4A6BC]">
          {item.status_label || (item.media_type === 'show' ? 'Série no Plex' : 'Filme no Plex')}
        </p>
      </div>
    </button>
  );
}
