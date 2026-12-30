import { useEffect, useState } from 'react';
import { cn } from '../utils/cn';
import type { DiscoverItem } from '../types/curator';
import { resolveImageUrl } from '../api/client';
import { ChevronLeftIcon, ChevronRightIcon, PlayIcon } from './Icons';

interface HeroCarouselProps {
  slides: DiscoverItem[];
  onSelect: (item: DiscoverItem) => void;
}

export function HeroCarousel({ slides, onSelect }: HeroCarouselProps) {
  const [index, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);

  const safeSlides = slides.slice(0, 6);
  const current = safeSlides[index] ?? safeSlides[0];

  useEffect(() => {
    if (safeSlides.length <= 1 || paused) return;
    const timer = window.setInterval(() => {
      setIndex((i) => (i + 1) % safeSlides.length);
    }, 7500);
    return () => window.clearInterval(timer);
  }, [safeSlides.length, paused]);

  if (!current) return null;

  const backdropSrc = resolveImageUrl(current.art_url ?? current.poster_url, 'backdrop_hero');
  const imdb = current.ratings?.imdb ?? current.imdb_rating;
  const rt = current.ratings?.rt_critic ?? current.rt_critic;
  const owned = Boolean(current.in_library || current.in_plex);
  const typeLabel = current.media_type === 'show' ? 'SÉRIE' : 'FILME';

  return (
    <section
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      className="relative w-full overflow-hidden bg-[#09090F]"
    >
      <div className="relative min-h-[520px] sm:min-h-[580px] lg:min-h-[640px]">
        {backdropSrc && (
          <img
            key={backdropSrc}
            src={backdropSrc}
            alt=""
            decoding="async"
            fetchPriority="high"
            className="absolute inset-0 h-full w-full object-cover object-center opacity-70"
          />
        )}

        {/* HBO Max Obsidian-Violet atmospheric vignette (Ref #1 + Ref #2) */}
        <div
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              'radial-gradient(60% 75% at 12% 38%, rgba(116,84,255,0.26) 0%, transparent 62%), linear-gradient(90deg, rgba(9,9,15,0.96) 0%, rgba(9,9,15,0.78) 42%, rgba(9,9,15,0.18) 100%), linear-gradient(180deg, rgba(9,9,15,0.58) 0%, rgba(9,9,15,0.12) 28%, rgba(9,9,15,0.72) 78%, #09090F 100%)',
          }}
        />

        {/* Editorial Hero Content */}
        <div className="relative z-10 mx-auto flex min-h-[520px] max-w-[1440px] flex-col justify-end px-5 pb-20 pt-28 sm:min-h-[580px] sm:px-8 sm:pb-24 sm:pt-32 lg:min-h-[640px] lg:px-12 lg:pb-28">
          <div className="max-w-2xl">
            <div className="flex flex-wrap items-center gap-2.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-[#C4B5FD]">
              <span>
                {typeLabel}
                {current.genres?.[0] ? ` / ${current.genres[0]}` : ''}
              </span>
              {current.rank && (
                <span className="rounded-full border border-[#7454FF]/50 bg-[#7454FF]/20 px-2.5 py-0.5 font-mono-tech text-[10px] tracking-[0.12em] text-white">
                  #{current.rank} BRASIL &amp; MUNDO
                </span>
              )}
            </div>

            <h1 className="mt-3 font-display text-4xl font-extrabold leading-[1.04] tracking-[-0.025em] text-white [text-wrap:balance] sm:text-5xl lg:text-6xl">
              {current.title}
            </h1>

            <div className="mt-3.5 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono-tech text-xs text-[#C7C9DA]">
              {current.year && <span>{current.year}</span>}
              {imdb != null && (
                <span className="font-semibold text-[#F5C518]">★ IMDb {Number(imdb).toFixed(1)}</span>
              )}
              {rt != null && <span className="text-white/90">🍅 {Math.round(rt)}%</span>}
              {current.genres && current.genres.length > 1 && (
                <span className="font-sans text-[#A4A6BC]">
                  {current.genres.slice(0, 3).join(' · ')}
                </span>
              )}
            </div>

            {current.summary && (
              <p className="mt-3.5 line-clamp-3 max-w-xl text-sm leading-relaxed text-[#D8DAE8] sm:text-[15px]">
                {current.summary}
              </p>
            )}

            <div className="mt-6 flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={() => onSelect(current)}
                className="pressable focus-ring inline-flex items-center gap-2 rounded-full bg-[#7454FF] px-6 py-3 text-xs font-bold tracking-wide text-white shadow-[0_10px_28px_-8px_rgba(116,84,255,0.75)] hover:bg-[#8A6EFF]"
              >
                <PlayIcon className="h-3.5 w-3.5" />
                Ver Detalhes &amp; 4K HDR
              </button>

              {owned && (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/35 bg-emerald-500/15 px-4 py-2.5 font-mono-tech text-xs text-emerald-300 backdrop-blur-sm">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                  No seu Plex
                </span>
              )}
            </div>
          </div>

          {/* Bottom-right Carousel Controls */}
          {safeSlides.length > 1 && (
            <div className="mt-7 flex items-center justify-between gap-4 sm:mt-0 sm:justify-end">
              <div className="flex items-center gap-1.5">
                {safeSlides.map((slide, idx) => (
                  <button
                    key={slide.rating_key ?? slide.title + idx}
                    type="button"
                    onClick={() => setIndex(idx)}
                    aria-label={`Destaque ${idx + 1}: ${slide.title}`}
                    className={cn(
                      'h-1.5 rounded-full transition-[width,background-color] duration-200',
                      idx === index ? 'w-7 bg-[#8A6EFF]' : 'w-2 bg-white/30 hover:bg-white/55',
                    )}
                  />
                ))}
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setIndex((i) => (i - 1 + safeSlides.length) % safeSlides.length)}
                  aria-label="Destaque anterior"
                  className="pressable focus-ring flex h-9 w-9 items-center justify-center rounded-full border border-white/15 bg-black/45 text-white/85 backdrop-blur-md hover:border-white/35 hover:text-white"
                >
                  <ChevronLeftIcon className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  onClick={() => setIndex((i) => (i + 1) % safeSlides.length)}
                  aria-label="Próximo destaque"
                  className="pressable focus-ring flex h-9 w-9 items-center justify-center rounded-full border border-white/15 bg-black/45 text-white/85 backdrop-blur-md hover:border-white/35 hover:text-white"
                >
                  <ChevronRightIcon className="h-4 w-4" />
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
