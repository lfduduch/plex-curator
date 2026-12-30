import { useState } from 'react';
import { cn } from '../utils/cn';
import type { MediaItem } from '../types/media';
import { buildPosterTheme } from '../domain/media';
import { resolveImageUrl } from '../api/client';

interface PosterArtworkProps {
  movie: MediaItem;
  size?: 'card' | 'featured' | 'drawer';
  className?: string;
}

function canLoadImageUrl(url: string | null): boolean {
  if (!url) return false;
  // In mock mode, thumb_url is "/library/metadata/.../thumb" which is not served locally.
  // Only attempt live <img> when an absolute URL or explicit /api/ proxy image is provided.
  return /^(https?:\/\/|data:image\/|\/api\/)/i.test(url);
}

export function PosterArtwork({ movie, size = 'card', className }: PosterArtworkProps) {
  const [imgFailed, setImgFailed] = useState(false);
  const theme = buildPosterTheme(movie);
  const canLoad = canLoadImageUrl(movie.thumb_url);
  const resolvedSrc = canLoad
    ? resolveImageUrl(movie.thumb_url, size === 'featured' ? 'poster_grid' : 'poster_card')
    : null;
  const showImage = Boolean(resolvedSrc) && !imgFailed;

  const directorLine = movie.directors[0] ?? movie.studio ?? '';
  const genreLine =
    size === 'drawer' ? (movie.genres[0] ?? '') : movie.genres.slice(0, 2).join(' / ');
  const isCompact = size === 'drawer';

  return (
    <div
      className={cn(
        'poster-frame relative aspect-[2/3] w-full shrink-0 overflow-hidden rounded-lg border border-white/[0.08] bg-[#12141A]',
        className,
      )}
    >
      {showImage ? (
        <img
          src={resolvedSrc ?? ''}
          alt={movie.title}
          loading="lazy"
          decoding="async"
          onError={() => setImgFailed(true)}
          className="poster-media h-full w-full object-cover"
        />
      ) : (
        <div
          className={cn(
            'poster-media film-grain relative flex h-full w-full flex-col justify-between select-none',
            isCompact ? 'p-3' : 'p-4',
          )}
          style={{
            background: `radial-gradient(120% 85% at 78% 18%, ${theme.glow} 0%, transparent 56%), linear-gradient(160deg, ${theme.bgFrom} 0%, ${theme.bgVia} 48%, ${theme.bgTo} 100%)`,
          }}
        >
          {/* Subtle inner editorial frame */}
          <div
            className={cn(
              'pointer-events-none absolute rounded-[5px] border border-white/[0.07]',
              isCompact ? 'inset-2' : 'inset-2.5',
            )}
          />

          {/* Top catalog header */}
          <div
            className={cn(
              'relative z-10 flex items-center justify-between gap-1.5 font-mono-tech uppercase text-white/55',
              isCompact ? 'text-[9px] tracking-[0.14em]' : 'text-[10px] tracking-[0.18em]',
            )}
          >
            <span className="truncate">{movie.year ?? 'S/ANO'}</span>
            <span className="shrink-0" style={{ color: theme.accent }}>
              {theme.label}
            </span>
          </div>

          {/* Centerpiece editorial typography */}
          <div className={cn('relative z-10 my-auto', isCompact ? 'py-2' : 'py-3')}>
            {genreLine && (
              <p
                className={cn(
                  'truncate uppercase text-white/45',
                  isCompact ? 'mb-1 text-[8.5px] tracking-[0.14em]' : 'mb-2 text-[10px] tracking-[0.16em]',
                )}
              >
                {genreLine}
              </p>
            )}
            <p
              className={cn(
                'font-display leading-[1.1] tracking-[-0.01em] text-white/95 [overflow-wrap:anywhere]',
                size === 'featured' && 'line-clamp-4 text-2xl sm:text-3xl',
                size === 'drawer' && 'line-clamp-4 text-[15px] sm:text-[17px]',
                size === 'card' && 'line-clamp-4 text-lg sm:text-[19px]',
              )}
            >
              {movie.title}
            </p>
            {!isCompact && movie.original_title && movie.original_title !== movie.title && (
              <p className="mt-1.5 line-clamp-1 text-[11px] italic text-white/45">
                {movie.original_title}
              </p>
            )}
          </div>

          {/* Bottom director credit & accent bar */}
          <div className="relative z-10 flex items-end justify-between gap-2 pt-1.5">
            <p
              className={cn(
                'min-w-0 truncate uppercase text-white/60',
                isCompact ? 'text-[9px] tracking-[0.12em]' : 'text-[10px] tracking-[0.14em]',
              )}
            >
              {directorLine || 'Acervo Local'}
            </p>
            <span
              className={cn('h-0.5 shrink-0 rounded-full opacity-80', isCompact ? 'w-4' : 'w-6')}
              style={{ backgroundColor: theme.accent }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
