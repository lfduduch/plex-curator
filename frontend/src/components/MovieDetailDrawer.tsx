import { useEffect, useState } from 'react';
import { toast } from './Toast';
import type { MediaItem } from '../types/media';
import {
  formatAudioSpec,
  formatBitrate,
  formatFileSize,
  formatIsoDate,
  formatRuntime,
  formatTechSpec,
  resolutionLabel,
} from '../domain/media';
import { CloseIcon, CopyIcon, LockIcon } from './Icons';
import { PosterArtwork } from './PosterArtwork';

interface MovieDetailDrawerProps {
  movie: MediaItem | null;
  readOnly: boolean;
  onClose: () => void;
}

export function MovieDetailDrawer({ movie, readOnly, onClose }: MovieDetailDrawerProps) {
  const [renderedMovie, setRenderedMovie] = useState<MediaItem | null>(movie);
  const [isOpen, setIsOpen] = useState(false);

  useEffect(() => {
    if (movie) {
      setRenderedMovie(movie);
      const frame = requestAnimationFrame(() => setIsOpen(true));
      return () => cancelAnimationFrame(frame);
    }
    setIsOpen(false);
    const timeout = window.setTimeout(() => setRenderedMovie(null), 220);
    return () => window.clearTimeout(timeout);
  }, [movie]);

  useEffect(() => {
    if (!movie) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose();
    }
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [movie, onClose]);

  if (!renderedMovie) return null;

  const techSpecs: { label: string; value: string }[] = [
    { label: 'Resolução', value: resolutionLabel(renderedMovie.video_resolution) ?? '—' },
    { label: 'Codec Vídeo', value: renderedMovie.video_codec?.toUpperCase() ?? '—' },
    { label: 'Bitrate', value: formatBitrate(renderedMovie.bitrate_kbps) ?? '—' },
    { label: 'Áudio', value: formatAudioSpec(renderedMovie) ?? '—' },
    { label: 'Duração', value: formatRuntime(renderedMovie.duration_ms) ?? '—' },
    { label: 'Tamanho', value: formatFileSize(renderedMovie.file_size_bytes) },
    {
      label: 'Sessões',
      value: renderedMovie.view_count === 0 ? 'Nunca visto' : `${renderedMovie.view_count}× assistido`,
    },
    { label: 'Adicionado', value: formatIsoDate(renderedMovie.added_at) },
  ];

  async function handleCopyPath(path: string) {
    try {
      await navigator.clipboard.writeText(path);
      toast.success('Caminho copiado para a área de transferência');
    } catch {
      toast.error('Não foi possível copiar o caminho');
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Ficha de ${renderedMovie.title}`}
      className="fixed inset-0 z-50 flex justify-end"
    >
      <div
        data-open={isOpen}
        onClick={onClose}
        className="drawer-backdrop fixed inset-0 bg-black/75 backdrop-blur-[2px]"
      />

      <div
        data-open={isOpen}
        className="drawer-panel relative z-10 flex h-full w-full max-w-[540px] flex-col border-l border-white/[0.08] bg-[#101217] shadow-2xl"
      >
        {/* Top bar */}
        <div className="flex items-center justify-between gap-3 border-b border-white/[0.08] px-5 py-4 sm:px-6">
          <div className="min-w-0">
            <p className="font-mono-tech text-[11px] uppercase tracking-[0.18em] text-[#E5A93B]">
              Ficha Técnica · #{renderedMovie.rating_key}
            </p>
            <p className="mt-0.5 truncate font-mono-tech text-xs text-[#A1A7B5]">
              {formatTechSpec(renderedMovie)}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Fechar ficha"
            className="pressable focus-ring flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-white/[0.08] bg-white/[0.03] text-[#A1A7B5] hover:border-white/20 hover:text-white"
          >
            <CloseIcon className="h-4 w-4" />
          </button>
        </div>

        {/* Scrollable body */}
        <div className="flex-1 overflow-y-auto px-5 py-6 sm:px-6">
          <div className="flex flex-col gap-5 sm:flex-row sm:items-start">
            <div className="w-36 shrink-0 sm:w-40">
              <PosterArtwork movie={renderedMovie} size="drawer" />
            </div>

            <div className="min-w-0 flex-1">
              <h2 className="font-display text-2xl leading-[1.15] text-[#F3F4F6] [overflow-wrap:anywhere]">
                {renderedMovie.title}
              </h2>
              {renderedMovie.original_title &&
                renderedMovie.original_title !== renderedMovie.title && (
                  <p className="mt-1 text-xs italic text-[#A1A7B5] [overflow-wrap:anywhere]">
                    {renderedMovie.original_title}
                  </p>
                )}

              <div className="mt-3 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-[#A1A7B5]">
                {renderedMovie.year != null && (
                  <span className="font-mono-tech text-[#F3F4F6]">{renderedMovie.year}</span>
                )}
                {renderedMovie.content_rating && (
                  <span className="rounded border border-white/15 px-1.5 py-0.5 font-mono-tech text-[10px] text-[#A1A7B5]">
                    {renderedMovie.content_rating}
                  </span>
                )}
                {renderedMovie.audience_rating != null && (
                  <span className="font-mono-tech text-[#E5A93B]">
                    ★ {renderedMovie.audience_rating.toFixed(1)}
                  </span>
                )}
                {renderedMovie.studio && (
                  <span className="text-[#A1A7B5]">{renderedMovie.studio}</span>
                )}
              </div>

              {renderedMovie.directors.length > 0 && (
                <p className="mt-3 text-xs text-[#A1A7B5]">
                  <span className="text-[#6E7585]">Direção: </span>
                  <span className="text-[#F3F4F6]">{renderedMovie.directors.join(', ')}</span>
                </p>
              )}

              {renderedMovie.genres.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {renderedMovie.genres.map((genre) => (
                    <span
                      key={genre}
                      className="whitespace-nowrap rounded-full border border-white/[0.09] bg-white/[0.03] px-2.5 py-0.5 text-[11px] text-[#A1A7B5]"
                    >
                      {genre}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>

          {renderedMovie.tagline && (
            <blockquote className="mt-6 border-l-2 border-[#E5A93B]/60 pl-3.5 font-display text-sm italic text-[#F8D891]/90">
              “{renderedMovie.tagline}”
            </blockquote>
          )}

          {renderedMovie.summary && (
            <section className="mt-5">
              <h3 className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#6E7585]">
                Sinopse &amp; Atmosfera
              </h3>
              <p className="mt-2 text-sm leading-relaxed text-[#D1D5DB] [overflow-wrap:anywhere]">
                {renderedMovie.summary}
              </p>
            </section>
          )}

          {renderedMovie.actors.length > 0 && (
            <section className="mt-5">
              <h3 className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#6E7585]">
                Elenco Principal
              </h3>
              <p className="mt-1.5 text-sm text-[#A1A7B5]">{renderedMovie.actors.join(' · ')}</p>
            </section>
          )}

          {/* Technical Specs */}
          <section className="mt-6">
            <h3 className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#6E7585]">
              Especificações de Mídia
            </h3>
            <dl className="mt-2.5 grid grid-cols-2 gap-2.5">
              {techSpecs.map((spec) => (
                <div
                  key={spec.label}
                  className="rounded-lg border border-white/[0.07] bg-[#151820] px-3.5 py-2.5"
                >
                  <dt className="text-[11px] text-[#6E7585]">{spec.label}</dt>
                  <dd className="mt-0.5 font-mono-tech text-xs font-medium text-[#F3F4F6]">
                    {spec.value}
                  </dd>
                </div>
              ))}
            </dl>
          </section>

          {/* File paths */}
          <section className="mt-6">
            <div className="flex items-center justify-between">
              <h3 className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#6E7585]">
                Arquivos no Servidor ({renderedMovie.file_paths.length})
              </h3>
              {renderedMovie.file_paths.length > 1 && (
                <span className="rounded bg-[#E5A93B]/15 px-2 py-0.5 font-mono-tech text-[10px] text-[#E5A93B]">
                  Múltiplas versões
                </span>
              )}
            </div>
            {renderedMovie.file_paths.length === 0 ? (
              <p className="mt-2 text-xs text-[#6E7585]">Nenhum caminho de arquivo registrado.</p>
            ) : (
              <ul className="mt-2 space-y-2">
                {renderedMovie.file_paths.map((path) => (
                  <li
                    key={path}
                    className="flex items-start justify-between gap-2 rounded-lg border border-white/[0.07] bg-[#0B0C0F] px-3 py-2.5"
                  >
                    <code className="min-w-0 flex-1 font-mono-tech text-[11px] leading-relaxed text-[#A1A7B5] [overflow-wrap:anywhere]">
                      {path}
                    </code>
                    <button
                      type="button"
                      onClick={() => void handleCopyPath(path)}
                      title="Copiar caminho"
                      className="pressable focus-ring shrink-0 rounded p-1.5 text-[#6E7585] hover:bg-white/[0.06] hover:text-white"
                    >
                      <CopyIcon className="h-3.5 w-3.5" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* Safe Preview / Dry-Run Contract */}
          <section className="mt-6 rounded-xl border border-white/[0.08] bg-[#141720] p-4">
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 font-mono-tech text-[11px] uppercase tracking-[0.14em] text-[#E5A93B]">
                <LockIcon className="h-3.5 w-3.5" />
                Preview / Dry-Run
              </span>
              <span className="rounded-full border border-emerald-400/25 bg-emerald-500/10 px-2 py-0.5 font-mono-tech text-[10px] text-emerald-300">
                {readOnly ? 'PLEX_READ_ONLY' : 'WRITE_ENABLED'}
              </span>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-[#A1A7B5]">
              Ações de coleção ou tag no Plex operam exclusivamente em modo de aprovação em duas
              etapas. Nenhuma alteração ou deleção física de arquivos é executada pela interface.
            </p>
            <button
              type="button"
              disabled={readOnly}
              className="mt-3 w-full rounded-lg border border-white/10 bg-white/[0.04] px-3 py-2 text-xs font-medium text-[#A1A7B5] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {readOnly
                ? 'Escrita bloqueada (PLEX_READ_ONLY=true)'
                : 'Gerar PreviewPlan de Coleção'}
            </button>
          </section>
        </div>
      </div>
    </div>
  );
}
