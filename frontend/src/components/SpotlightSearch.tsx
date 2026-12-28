import { useEffect, useRef, useState } from 'react';
import { resolveImageUrl, searchUnified } from '../api/client';
import type { DiscoverItem } from '../types/curator';
import { CloseIcon, SearchIcon } from './Icons';

interface SpotlightSearchProps {
  open: boolean;
  onClose: () => void;
  onSelectItem: (item: DiscoverItem) => void;
}

/**
 * Keyboard-initiated Spotlight Search (Ctrl+K / ⌘K).
 * Zero open/close animation per emil-design-eng & animate skills.
 */
export function SpotlightSearch({ open, onClose, onSelectItem }: SpotlightSearchProps) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<DiscoverItem[]>([]);
  const [loading, setLoading] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setResults([]);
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

  useEffect(() => {
    if (!open) return;
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setResults([]);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      setLoading(true);
      searchUnified(trimmed)
        .then((res) => {
          if (cancelled) return;
          const combined = [...(res.in_plex ?? []), ...(res.results ?? [])];
          const seen = new Set<string>();
          const unique = combined.filter((it) => {
            const k = `${it.title.toLowerCase()}::${it.year ?? ''}`;
            if (seen.has(k)) return false;
            seen.add(k);
            return true;
          });
          setResults(unique.slice(0, 12));
        })
        .catch(() => {
          if (!cancelled) setResults([]);
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, 240);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query, open]);

  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Pesquisar filmes, séries e seu Plex"
      onClick={onClose}
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/75 px-4 pt-[11vh] backdrop-blur-[2px]"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-xl overflow-hidden rounded-xl border border-white/[0.12] bg-[#12121D] shadow-2xl"
      >
        <div className="flex items-center gap-3 border-b border-white/[0.08] px-4 py-3.5">
          <SearchIcon className="h-4 w-4 shrink-0 text-[#7454FF]" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Pesquisar filmes, séries e seu Plex..."
            className="min-w-0 flex-1 bg-transparent text-sm text-[#F4F4F8] placeholder-[#6D7088] focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            aria-label="Fechar pesquisa"
            className="rounded p-1 text-[#6D7088] hover:text-white"
          >
            <CloseIcon className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-[60vh] overflow-y-auto p-2">
          {query.trim().length < 2 ? (
            <p className="px-4 py-8 text-center text-xs text-[#6D7088]">
              Digite pelo menos 2 caracteres para buscar no seu Plex e no catálogo global.
            </p>
          ) : loading ? (
            <p className="px-4 py-8 text-center text-xs text-[#A4A6BC]">Pesquisando...</p>
          ) : results.length === 0 ? (
            <p className="px-4 py-8 text-center text-xs text-[#6D7088]">
              Nenhum título encontrado para “{query}”.
            </p>
          ) : (
            <ul className="space-y-1">
              {results.map((item, idx) => {
                const thumb = resolveImageUrl(item.poster_url ?? item.thumb);
                const owned = Boolean(item.in_library || item.in_plex);
                return (
                  <li key={item.rating_key ?? item.title + idx}>
                    <button
                      type="button"
                      onClick={() => {
                        onSelectItem(item);
                        onClose();
                      }}
                      className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left hover:bg-white/[0.05]"
                    >
                      <div className="h-12 w-8 shrink-0 overflow-hidden rounded bg-[#191928]">
                        {thumb && (
                          <img src={thumb} alt="" className="h-full w-full object-cover" />
                        )}
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium text-[#F4F4F8]">{item.title}</p>
                        <p className="truncate text-xs text-[#6D7088]">
                          {[
                            item.media_type === 'show' ? 'Série' : 'Filme',
                            item.year,
                            item.ratings?.imdb ? `★ ${item.ratings.imdb.toFixed(1)}` : null,
                          ]
                            .filter(Boolean)
                            .join(' · ')}
                        </p>
                      </div>
                      {owned && (
                        <span className="shrink-0 rounded-full border border-emerald-400/25 bg-emerald-500/10 px-2 py-0.5 font-mono-tech text-[10px] text-emerald-300">
                          No Plex
                        </span>
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <div className="flex items-center justify-between border-t border-white/[0.07] bg-[#0E1015] px-4 py-2 text-[11px] text-[#6D7088]">
          <span>Busca unificada (Plex + Catálogo Global)</span>
          <span className="font-mono-tech">ESC</span>
        </div>
      </div>
    </div>
  );
}
