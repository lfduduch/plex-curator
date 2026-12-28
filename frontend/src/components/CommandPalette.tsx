import { useEffect, useMemo, useRef, useState } from 'react';
import type { MediaItem } from '../types/media';
import { formatCompactSpec } from '../domain/media';
import { CURATION_PRESETS } from '../domain/curation';
import { CloseIcon, SearchIcon, SparklesIcon } from './Icons';

export type ActiveTab = 'curadoria' | 'biblioteca' | 'auditoria';

interface CommandPaletteProps {
  open: boolean;
  movies: MediaItem[];
  onClose: () => void;
  onSelectMovie: (movie: MediaItem) => void;
  onNavigate: (tab: ActiveTab) => void;
  onApplyPreset: (presetId: string) => void;
}

/**
 * Keyboard-initiated Command Palette (⌘K / Ctrl+K).
 * Per emil-design-eng & animate skills: 100+ times/day keyboard actions
 * have ZERO open/close animation for instant responsiveness.
 */
export function CommandPalette({
  open,
  movies,
  onClose,
  onSelectMovie,
  onNavigate,
  onApplyPreset,
}: CommandPaletteProps) {
  const [query, setQuery] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    inputRef.current?.focus();
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      }
    }
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  const matchingMovies = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return movies.slice(0, 6);
    return movies
      .filter((m) => {
        const hay = `${m.title} ${m.original_title ?? ''} ${m.directors.join(' ')} ${m.genres.join(' ')} ${m.year ?? ''}`.toLowerCase();
        return hay.includes(q);
      })
      .slice(0, 8);
  }, [movies, query]);

  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Busca rápida"
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/75 px-4 pt-[12vh] backdrop-blur-[2px]"
      onClick={onClose}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-xl overflow-hidden rounded-xl border border-white/[0.12] bg-[#12141A] shadow-2xl"
      >
        <div className="flex items-center gap-3 border-b border-white/[0.08] px-4 py-3.5">
          <SearchIcon className="h-4 w-4 shrink-0 text-[#E5A93B]" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Buscar filme, diretor, ano ou referência..."
            className="min-w-0 flex-1 bg-transparent text-sm text-[#F3F4F6] placeholder-[#6E7585] focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            aria-label="Fechar busca rápida"
            className="rounded p-1 text-[#6E7585] hover:bg-white/[0.06] hover:text-white"
          >
            <CloseIcon className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-[60vh] overflow-y-auto p-2">
          {!query.trim() && (
            <div className="mb-2 px-2 pt-1">
              <p className="mb-1.5 text-[10px] font-medium uppercase tracking-[0.16em] text-[#6E7585]">
                Navegação &amp; Atalhos de Direção de Arte
              </p>
              <div className="flex flex-wrap gap-1.5">
                {(
                  [
                    ['curadoria', 'Curadoria'],
                    ['biblioteca', 'Explorar Biblioteca'],
                    ['auditoria', 'Auditoria'],
                  ] as const
                ).map(([tabId, label]) => (
                  <button
                    key={tabId}
                    type="button"
                    onClick={() => {
                      onNavigate(tabId);
                      onClose();
                    }}
                    className="rounded-md border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-xs text-[#D1D5DB] hover:border-[#E5A93B]/40 hover:text-[#F8D891]"
                  >
                    {label}
                  </button>
                ))}
                {CURATION_PRESETS.slice(0, 3).map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => {
                      onApplyPreset(preset.id);
                      onNavigate('curadoria');
                      onClose();
                    }}
                    className="inline-flex items-center gap-1 rounded-md border border-[#E5A93B]/25 bg-[#E5A93B]/10 px-2.5 py-1 text-xs text-[#F8D891] hover:bg-[#E5A93B]/20"
                  >
                    <SparklesIcon className="h-3 w-3" />
                    {preset.label}
                  </button>
                ))}
              </div>
            </div>
          )}

          <p className="px-2 pb-1 pt-2 text-[10px] font-medium uppercase tracking-[0.16em] text-[#6E7585]">
            Catálogo Local
          </p>

          {matchingMovies.length === 0 ? (
            <p className="px-3 py-6 text-center text-xs text-[#6E7585]">
              Nenhum filme encontrado para “{query}”.
            </p>
          ) : (
            <ul className="space-y-0.5">
              {matchingMovies.map((movie) => (
                <li key={movie.rating_key}>
                  <button
                    type="button"
                    onClick={() => {
                      onSelectMovie(movie);
                      onClose();
                    }}
                    className="flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-left hover:bg-white/[0.05]"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-[#F3F4F6]">{movie.title}</p>
                      <p className="truncate text-xs text-[#6E7585]">
                        {[movie.directors[0], movie.year].filter(Boolean).join(' · ') ||
                          'Acervo Local'}
                      </p>
                    </div>
                    <span className="shrink-0 font-mono-tech text-[11px] text-[#A1A7B5]">
                      {formatCompactSpec(movie) || '—'}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="flex items-center justify-between border-t border-white/[0.07] bg-[#0E1015] px-4 py-2 text-[11px] text-[#6E7585]">
          <span>Clique para abrir a ficha técnica</span>
          <span className="font-mono-tech">ESC para fechar</span>
        </div>
      </div>
    </div>
  );
}
