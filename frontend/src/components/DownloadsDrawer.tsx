import { useEffect, useState } from 'react';
import {
  ApiError,
  cancelDownload,
  getDownloads,
  pauseDownload,
  resumeDownload,
  startHomeDownload,
} from '../api/client';
import type { DownloadJob, NextEpisodeOffer } from '../types/curator';
import { CloseIcon, PauseIcon, PlayIcon } from './Icons';
import { toast } from './Toast';

export interface PendingDownloadNotice {
  title: string;
  label?: string;
  mediaType: 'movie' | 'show';
  statusText?: string;
}

export interface NextEpisodesPromptState {
  title: string;
  originalTitle?: string | null;
  year?: number | null;
  imdbId?: string | null;
  ep1Label: string;
  nextEpisodes: NextEpisodeOffer[];
  chosenResolution: number | null;
  allowWithoutVpn: boolean;
}

interface DownloadsDrawerProps {
  open: boolean;
  onClose: () => void;
  pendingDownload?: PendingDownloadNotice | null;
  nextEpisodesPrompt?: NextEpisodesPromptState | null;
  refreshSignal?: number;
  onDismissNextEpisodes?: () => void;
  onNextEpisodesQueued?: () => void;
}

function formatEpisodeLabel(job: DownloadJob): string {
  if (job.episode_code) return job.episode_code;
  if (job.media_type === 'movie') {
    return job.show_year ? `(${job.show_year})` : 'Filme';
  }
  if (job.season != null && job.episode != null && (job.season > 0 || job.episode > 0)) {
    return `S${String(job.season).padStart(2, '0')}E${String(job.episode).padStart(2, '0')}`;
  }
  return '';
}

function priorityBadgeInfo(priority?: number): { label: string; tone: string } | null {
  if (!priority || priority <= 0) return null;
  if (priority === 1) {
    return {
      label: '1ª Prioridade · Máxima',
      tone: 'border-[#E5A93B]/50 bg-[#E5A93B]/15 text-[#F5C518]',
    };
  }
  if (priority === 2) {
    return {
      label: '2ª Prioridade',
      tone: 'border-[#7454FF]/45 bg-[#7454FF]/15 text-[#C4B5FD]',
    };
  }
  return {
    label: `${priority}ª Prioridade`,
    tone: 'border-white/15 bg-white/[0.06] text-[#A4A6BC]',
  };
}

export function DownloadsDrawer({
  open,
  onClose,
  pendingDownload,
  nextEpisodesPrompt,
  refreshSignal = 0,
  onDismissNextEpisodes,
  onNextEpisodesQueued,
}: DownloadsDrawerProps) {
  const [jobs, setJobs] = useState<DownloadJob[]>([]);
  const [loading, setLoading] = useState(false);
  const [queuingNext, setQueuingNext] = useState(false);

  async function refresh() {
    try {
      const res = await getDownloads(true);
      setJobs(res.jobs ?? []);
    } catch {
      // silent
    }
  }

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    void refresh().finally(() => setLoading(false));
    const timer = window.setInterval(() => void refresh(), 2500);
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose();
    }
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [open, onClose]);

  useEffect(() => {
    if (!open || refreshSignal === 0) return;
    void refresh();
  }, [open, refreshSignal]);

  if (!open) return null;

  async function handleQueueNextEpisodes(allowWithoutVpnOverride?: boolean) {
    if (!nextEpisodesPrompt) return;
    const allowNoVpn = allowWithoutVpnOverride ?? nextEpisodesPrompt.allowWithoutVpn;
    setQueuingNext(true);
    try {
      const res = await startHomeDownload({
        title: nextEpisodesPrompt.originalTitle || nextEpisodesPrompt.title,
        year: nextEpisodesPrompt.year,
        media_type: 'show',
        imdb_id: nextEpisodesPrompt.imdbId ?? null,
        allow_without_vpn: allowNoVpn,
        episode_offset: 1,
        episode_count: nextEpisodesPrompt.nextEpisodes.length,
        preferred_resolution: nextEpisodesPrompt.chosenResolution,
      });
      const startedCount = res.started?.length ?? 0;
      if (startedCount > 0) {
        toast.success(
          `+${startedCount} episódio(s) na fila! Prioridade: 1º Ep (Máxima) → 2º Ep → 3º Ep.`,
        );
      } else {
        toast.error(res.failed?.join(' · ') || 'Não foi possível adicionar os próximos episódios');
      }
      onDismissNextEpisodes?.();
      onNextEpisodesQueued?.();
      await refresh();
    } catch (err) {
      if (err instanceof ApiError && err.code === 'VPN_REQUIRED' && !allowNoVpn) {
        if (
          window.confirm(
            'Nenhuma VPN ativa detectada. Deseja baixar os próximos episódios mesmo sem VPN?',
          )
        ) {
          await handleQueueNextEpisodes(true);
          return;
        }
        return;
      }
      toast.error(err instanceof Error ? err.message : 'Erro ao enfileirar próximos episódios');
    } finally {
      setQueuingNext(false);
    }
  }

  async function handleAction(
    id: number | string,
    action: 'pause' | 'resume' | 'cancel',
    allowWithoutVpn = false,
  ) {
    try {
      if (action === 'pause') await pauseDownload(id);
      else if (action === 'resume') await resumeDownload(id, allowWithoutVpn);
      else await cancelDownload(id);
      await refresh();
    } catch (err) {
      if (
        action === 'resume' &&
        err instanceof ApiError &&
        err.code === 'VPN_REQUIRED' &&
        !allowWithoutVpn
      ) {
        if (
          window.confirm(
            'Nenhuma VPN ativa detectada. Deseja retomar este download mesmo sem VPN?',
          )
        ) {
          await handleAction(id, 'resume', true);
          return;
        }
        return;
      }
      toast.error(err instanceof Error ? err.message : 'Erro na ação de download');
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Downloads e Atividade"
      className="fixed inset-0 z-[65] flex justify-end"
    >
      <div
        data-open="true"
        onClick={onClose}
        className="drawer-backdrop fixed inset-0 bg-black/70 backdrop-blur-[2px]"
      />
      <div
        data-open="true"
        className="drawer-panel relative z-10 flex h-full w-full max-w-md flex-col border-l border-white/[0.08] bg-[#0E0E18] shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-white/[0.08] px-5 py-4">
          <div>
            <p className="font-mono-tech text-[10.5px] uppercase tracking-[0.18em] text-[#7454FF]">
              Atividade ao Vivo
            </p>
            <h2 className="mt-0.5 font-display text-xl text-[#F4F4F8]">Downloads</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Fechar downloads"
            className="pressable focus-ring flex h-8 w-8 items-center justify-center rounded-lg border border-white/[0.08] text-[#A4A6BC] hover:text-white"
          >
            <CloseIcon className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-5">
          {/* Instant visual feedback card right when the user clicks Download */}
          {pendingDownload && (
            <div className="rounded-xl border border-[#7454FF]/55 bg-[#7454FF]/12 p-4">
              <div className="flex items-center gap-2.5">
                <span className="h-2.5 w-2.5 shrink-0 animate-pulse rounded-full bg-[#A78BFA]" />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold text-white">
                    Iniciando {pendingDownload.title}{' '}
                    {pendingDownload.label && (
                      <span className="font-mono-tech text-xs text-[#C4B5FD]">
                        {pendingDownload.label}
                      </span>
                    )}
                  </p>
                  <p className="mt-0.5 font-mono-tech text-[11px] text-[#C7C9DA]">
                    {pendingDownload.statusText ||
                      'Enviando magnet ao motor e filtrando apenas o arquivo de vídeo...'}
                  </p>
                </div>
              </div>
            </div>
          )}

          {/* Optional +2 Episodes Prompt pinned right inside the Downloads drawer */}
          {nextEpisodesPrompt && (
            <div className="rounded-xl border border-[#E5A93B]/45 bg-[#161426] p-4 shadow-lg">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E5A93B]/45 bg-[#E5A93B]/15 px-2.5 py-0.5 font-mono-tech text-[10px] font-semibold text-[#F5C518]">
                {nextEpisodesPrompt.ep1Label} em download · 1ª Prioridade (Máxima)
              </span>
              <h3 className="mt-2.5 font-display text-sm font-bold text-white">
                Quer já deixar baixando os outros {nextEpisodesPrompt.nextEpisodes.length}{' '}
                episódios?
              </h3>
              <p className="mt-1 text-xs leading-relaxed text-[#C7C9DA]">
                Adicione{' '}
                <strong className="text-white">
                  {nextEpisodesPrompt.nextEpisodes.map((ep) => ep.label).join(' e ')}
                </strong>{' '}
                na fila agora. Prioridade automática:{' '}
                <span className="font-mono-tech text-[#E2E4F0]">
                  1º Ep (Máxima) → 2º Ep → 3º Ep
                </span>
                .
              </p>
              <div className="mt-3.5 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={queuingNext}
                  onClick={() => void handleQueueNextEpisodes()}
                  className="pressable focus-ring rounded-full bg-[#7454FF] px-4 py-1.5 text-xs font-bold text-white hover:bg-[#8A6EFF] disabled:opacity-50"
                >
                  {queuingNext
                    ? 'Enfileirando...'
                    : `Sim, baixar ${nextEpisodesPrompt.nextEpisodes.map((ep) => ep.label).join(' e ')}`}
                </button>
                <button
                  type="button"
                  disabled={queuingNext}
                  onClick={() => onDismissNextEpisodes?.()}
                  className="pressable focus-ring rounded-full border border-white/15 bg-white/[0.05] px-3.5 py-1.5 text-xs font-medium text-[#D8DAE8] hover:border-white/30 hover:text-white disabled:opacity-50"
                >
                  Não, só o Ep 1
                </button>
              </div>
            </div>
          )}

          {loading && jobs.length === 0 && !pendingDownload ? (
            <p className="text-xs text-[#6D7088]">Carregando fila...</p>
          ) : jobs.length === 0 && !pendingDownload ? (
            <div className="rounded-xl border border-white/[0.07] bg-[#141422] px-5 py-12 text-center">
              <p className="font-display text-lg text-[#F4F4F8]">Nenhum download ativo</p>
              <p className="mt-1 text-xs text-[#A4A6BC]">
                Escolha um título no Início ou Explorar para iniciar um download.
              </p>
            </div>
          ) : (
            <ul className="space-y-3">
              {jobs.map((job) => {
                const pct = Math.max(0, Math.min(100, Math.round(job.progress ?? 0)));
                const speed = job.download_speed_mb_s ?? job.speed_mbps ?? 0;
                const epLabel = formatEpisodeLabel(job);
                const isPaused = job.status === 'paused' || job.status === 'paused_vpn';
                const isActive = ['queued', 'inspecting', 'downloading', 'organizing'].includes(
                  job.status,
                );
                const prioBadge =
                  isActive || isPaused ? priorityBadgeInfo(job.download_priority) : null;
                const errText = job.error_message ?? job.error;

                return (
                  <li
                    key={job.id}
                    className="rounded-xl border border-white/[0.08] bg-[#141422] p-4"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-semibold text-[#F4F4F8]">
                          {job.show_title}{' '}
                          {epLabel && (
                            <span className="font-mono-tech text-xs text-[#C4B5FD]">{epLabel}</span>
                          )}
                        </p>
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5 font-mono-tech text-[10px]">
                          <span className="uppercase text-[#A4A6BC]">
                            {job.status}
                            {speed > 0 ? ` · ${speed.toFixed(1)} MB/s` : ''}
                          </span>
                          {job.resolution != null && job.resolution > 0 && (
                            <span className="rounded bg-white/[0.06] px-1.5 py-0.5 text-[#E2E4F0]">
                              {job.resolution}p
                            </span>
                          )}
                          {job.hdr_type && job.hdr_type !== 'SDR' && (
                            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-emerald-300">
                              {job.hdr_type}
                            </span>
                          )}
                          {prioBadge && (
                            <span
                              className={`rounded-full border px-2 py-0.5 font-semibold ${prioBadge.tone}`}
                            >
                              {prioBadge.label}
                            </span>
                          )}
                        </div>
                      </div>
                      <span className="shrink-0 font-mono-tech text-xs font-semibold text-[#A78BFA]">
                        {pct}%
                      </span>
                    </div>

                    <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-white/10">
                      <div className="h-full bg-[#7454FF]" style={{ width: `${pct}%` }} />
                    </div>

                    {(job.torrent_title || job.release_title) && (
                      <p className="mt-2 truncate font-mono-tech text-[10.5px] text-[#6D7088]">
                        {job.torrent_title || job.release_title}
                      </p>
                    )}

                    {errText && <p className="mt-1.5 text-[11px] text-rose-300">{errText}</p>}

                    {(isActive || isPaused) && (
                      <div className="mt-3 flex items-center gap-2">
                        {isPaused ? (
                          <button
                            type="button"
                            onClick={() => void handleAction(job.id, 'resume')}
                            className="pressable inline-flex items-center gap-1 rounded-md border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] text-[#F4F4F8]"
                          >
                            <PlayIcon className="h-3 w-3" /> Retomar
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={() => void handleAction(job.id, 'pause')}
                            className="pressable inline-flex items-center gap-1 rounded-md border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] text-[#F4F4F8]"
                          >
                            <PauseIcon className="h-3 w-3" /> Pausar
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => void handleAction(job.id, 'cancel')}
                          className="pressable rounded-md px-2.5 py-1 text-[11px] text-rose-300 hover:bg-rose-500/10"
                        >
                          Cancelar
                        </button>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
