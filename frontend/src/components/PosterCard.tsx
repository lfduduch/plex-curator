import { cn } from '../utils/cn';
import type { MediaItem } from '../types/media';
import { formatCompactSpec } from '../domain/media';
import { PosterArtwork } from './PosterArtwork';

interface PosterCardProps {
  movie: MediaItem;
  onSelect: (movie: MediaItem) => void;
  subtitleTag?: string;
}

export function PosterCard({ movie, onSelect, subtitleTag }: PosterCardProps) {
  const compactSpec = formatCompactSpec(movie);
  const directorText = movie.directors.length > 0 ? movie.directors.slice(0, 2).join(', ') : null;
  const isUnwatched = movie.view_count === 0;

  return (
    <button
      type="button"
      onClick={() => onSelect(movie)}
      className="poster-card focus-ring group flex w-full min-w-0 flex-col text-left"
    >
      <PosterArtwork movie={movie} size="card" />

      <div className="mt-3 flex min-w-0 flex-col gap-1 px-0.5">
        <div className="flex items-start justify-between gap-2">
          <h3
            title={movie.title}
            className="min-w-0 line-clamp-2 text-[14px] font-medium leading-[1.35] text-[#F3F4F6] [overflow-wrap:anywhere] group-hover:text-[#F8D891]"
          >
            {movie.title}
          </h3>
          {movie.audience_rating != null && (
            <span className="shrink-0 pt-0.5 font-mono-tech text-[11px] text-[#E5A93B]">
              {movie.audience_rating.toFixed(1)}
            </span>
          )}
        </div>

        {(directorText || movie.year != null) && (
          <p
            title={[directorText, movie.year].filter(Boolean).join(' · ')}
            className="truncate text-xs text-[#A1A7B5]"
          >
            {[directorText, movie.year].filter(Boolean).join(' · ')}
          </p>
        )}

        <div className="mt-0.5 flex items-center justify-between gap-2 text-[11px] text-[#6E7585]">
          <span className="min-w-0 truncate font-mono-tech">
            {compactSpec || 'Sem spec'}
          </span>
          <span
            className={cn(
              'inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap',
              isUnwatched ? 'text-[#E5A93B]/90' : 'text-[#6E7585]',
            )}
          >
            {isUnwatched && <span className="h-1.5 w-1.5 rounded-full bg-[#E5A93B]" />}
            {subtitleTag ?? (isUnwatched ? 'Inédito' : `${movie.view_count}×`)}
          </span>
        </div>
      </div>
    </button>
  );
}
