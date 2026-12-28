import { useRef, type ReactNode } from 'react';
import { ChevronLeftIcon, ChevronRightIcon } from './Icons';

interface MediaRailProps {
  title: string;
  subtitle?: string;
  eyebrow?: string;
  ctaLabel?: string;
  onCtaClick?: () => void;
  children: ReactNode;
}

export function MediaRail({
  title,
  subtitle,
  eyebrow,
  ctaLabel,
  onCtaClick,
  children,
}: MediaRailProps) {
  const scrollerRef = useRef<HTMLDivElement>(null);

  function scrollByDir(dir: -1 | 1) {
    const el = scrollerRef.current;
    if (!el) return;
    const distance = Math.max(320, el.clientWidth * 0.78);
    el.scrollBy({ left: dir * distance, behavior: 'smooth' });
  }

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          {eyebrow && (
            <p className="font-mono-tech text-[10.5px] font-medium uppercase tracking-[0.18em] text-[#A78BFA]">
              {eyebrow}
            </p>
          )}
          <h2 className="mt-0.5 font-display text-xl font-bold leading-tight tracking-[-0.015em] text-[#F4F4F8] sm:text-[23px]">
            {title}
          </h2>
          {subtitle && <p className="mt-1 text-xs text-[#A4A6BC]">{subtitle}</p>}
        </div>

        <div className="flex items-center gap-2.5">
          {ctaLabel && onCtaClick && (
            <button
              type="button"
              onClick={onCtaClick}
              className="pressable focus-ring whitespace-nowrap text-xs font-semibold text-[#A78BFA] hover:text-white"
            >
              {ctaLabel}
            </button>
          )}

          <div className="hidden items-center gap-1 sm:flex">
            <button
              type="button"
              onClick={() => scrollByDir(-1)}
              aria-label={`Rolar ${title} para a esquerda`}
              className="pressable focus-ring flex h-8 w-8 items-center justify-center rounded-full border border-white/[0.08] bg-[#12121D] text-[#A4A6BC] hover:border-white/25 hover:text-white"
            >
              <ChevronLeftIcon className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => scrollByDir(1)}
              aria-label={`Rolar ${title} para a direita`}
              className="pressable focus-ring flex h-8 w-8 items-center justify-center rounded-full border border-white/[0.08] bg-[#12121D] text-[#A4A6BC] hover:border-white/25 hover:text-white"
            >
              <ChevronRightIcon className="h-4 w-4" />
            </button>
          </div>
        </div>
      </div>

      <div
        ref={scrollerRef}
        className="-mx-5 flex gap-4 overflow-x-auto px-5 pb-2 sm:-mx-8 sm:px-8 lg:-mx-12 lg:px-12"
        style={{ scrollbarWidth: 'none' }}
      >
        {children}
      </div>
    </section>
  );
}
