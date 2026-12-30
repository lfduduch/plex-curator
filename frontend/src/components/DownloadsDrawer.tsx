import { useEffect, useState } from 'react';
import {
  ApiError,
  cancelDownload,
  getDownloads,
  openFolder,
  pauseDownload,
  restartDownload,
  resumeDownload,
  startHomeDownload,
} from '../api/client';
import type { DownloadJob, NextEpisodeOffer } from '../types/curator';
import { CloseIcon, FolderIcon, PauseIcon, PlayIcon, RefreshIcon } from './Icons';
import { toast } from './Toast';

export interface PendingDownloadNotice {
  title: string;
  label?: string;
  mediaType: 'movie' | 'show';
  resolution?: number;
  hdrType?: string;
  torrentTitle?: string;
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

function formatEta(seconds?: number | null): string {
  if (seconds == null || seconds <= 0) return '';
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}min`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

function formatStatusBadge(status: string): { label: string; tone: string } {
  switch (status) {
    case 'queued':
      return { label: 'Na fila', tone: 'bg-white/[0.08] text-[#C7C9DA]' };
    case 'inspecting':
      return { label: 'Baixando metadados', tone: 'bg-[#7454FF]/20 text-[#C4B5FD]' };
    case 'downloading':
      return { label: 'Baixando', tone: 'bg-sky-500/20 text-sky-300' };
    case 'organizing':
      return { label: 'Organizando', tone: 'bg-amber-500/20 text-amber-300' };
    case 'paused':
      return { label: 'Pausado', tone: 'bg-[#7454FF]/15 text-[#C4B5FD]' };
    case 'paused_vpn':
      return { label: 'Pausado (VPN)', tone: 'bg-amber-500/20 text-amber-300' };
    case 'completed':
      return { label: 'No Plex', tone: 'bg-emerald-500/15 text-emerald-300' };
    case 'failed':
      return { label: 'Falhou', tone: 'bg-rose-500/15 text-rose-300' };
    case 'cancelled':
      return { label: 'Cancelado', tone: 'bg-white/[0.06] text-[#8E91A8]' };
    default:
      return { label: status, tone: 'bg-white/[0.06] text-[#A4A6BC]' };
  }
}

function formatJobFooterStatus(job: DownloadJob): { text: string; isActivePulse?: boolean; isError?: boolean } {
  const speed = job.download_speed_mb_s ?? job.speed_mbps ?? 0;
  const peers = job.peers ?? 0;
  const seeders = job.seeders ?? 0;
  const eta = formatEta(job.eta_seconds);
  const peerParts: string[] = [];
  if (peers > 0) peerParts.push(`${peers} ${peers === 1 ? 'peer' : 'peers'}`);
  if (seeders > 0) peerParts.push(`${seeders} ${seeders === 1 ? 'seeder' : 'seeders'}`);
  const peerText = peerParts.join(' · ');

  switch (job.status) {
    case 'queued':
      return {
        text: 'Na fila — procurando seeders e preparando início do download...',
        isActivePulse: true,
      };
    case 'inspecting':
      return {
        text: peerText
          ? `Baixando metadados do magnet (${peerText})...`
          : 'Procurando seeders e baixando metadados do magnet (DHT/trackers)...',
        isActivePulse: true,
      };
    case 'downloading':
      if (speed > 0) {
        return {
          text: `${speed.toFixed(2)} MB/s${eta ? ` · restante ~${eta}` : ''}${peerText ? ` · ${peerText}` : ''}`,
        };
      }
      return {
        text: peerText
          ? `Conectado a ${peerText} — iniciando transferência...`
          : 'Procurando seeders e conectando aos peers...',
        isActivePulse: true,
      };
    case 'organizing':
      return {
        text: 'Download concluído — organizando arquivo na biblioteca do Plex...',
        isActivePulse: true,
      };
    case 'paused_vpn':
      return {
        text: job.error_message || 'Pausado: aguardando conexão VPN para retomar automaticamente.',
      };
    case 'paused':
      return { text: 'Pausado pelo usuário.' };
    case 'completed':
      return { text: 'Concluído e disponível na sua biblioteca do Plex.' };
    case 'failed':
      return { text: job.error_message || job.error || 'Erro ao baixar.', isError: true };
    case 'cancelled':
      return { text: job.error_message || 'Cancelado pelo usuário.' };
    default:
      return { text: job.error_message || '' };
  }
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
  const [busyJobId, setBusyJobId] = useState<string | number | null>(null);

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

  function resolveJobFolderPath(job: DownloadJob): string | null {
    // Once completed, always point to the moved final Plex path; while downloading, point to staging
    if (job.status === 'completed') {
      return job.final_path || job.staging_path || job.library_path || null;
    }
    return job.staging_path || job.final_path || job.library_path || null;
  }

  async function handleOpenFolder(job: DownloadJob) {
    const targetPath = resolveJobFolderPath(job);
    if (!targetPath) return;
    try {
      await openFolder(targetPath);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Não foi possível abrir a pasta');
    }
  }

  async function handleAction(
    id: number | string,
    action: 'pause' | 'resume' | 'cancel' | 'restart',
    allowWithoutVpn = false,
  ) {
    setBusyJobId(id);
    try {
      if (action === 'pause') await pauseDownload(id);
      else if (action === 'resume') await resumeDownload(id, allowWithoutVpn);
      else if (action === 'restart') {
        await restartDownload(id, allowWithoutVpn);
        toast.success('Download reiniciado!');
        onNextEpisodesQueued?.();
      } else await cancelDownload(id);
      await refresh();
    } catch (err) {
      if (
        (action === 'resume' || action === 'restart') &&
        err instanceof ApiError &&
        err.code === 'VPN_REQUIRED' &&
        !allowWithoutVpn
      ) {
        if (
          window.confirm(
            `Nenhuma VPN ativa detectada. Deseja ${action === 'restart' ? 'reiniciar' : 'retomar'} este download mesmo sem VPN?`,
          )
        ) {
          await handleAction(id, action, true);
          return;
        }
        return;
      }
      toast.error(err instanceof Error ? err.message : 'Erro na ação de download');
    } finally {
      setBusyJobId(null);
    }
  }

  const hasAnyItem = Boolean(pendingDownload) || jobs.length > 0;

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
          {/* Optional +2 Episodes Prompt pinned right inside the Downloads drawer */}
          {nextEpisodesPrompt && (
            <div className="rounded-xl border border-[#E5A93B]/45 bg-[#161426] p-4 shadow-lg">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E5A93B]/45 bg-[#E5A93B]/15 px-2.5 py-0.5 font-mono-tech text-[10px] font-semibold text-[#F5C518]">
                {nextEpisodesPrompt.ep1Label} na fila · 1ª Prioridade (Máxima)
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

          {loading && !hasAnyItem ? (
            <p className="text-xs text-[#6D7088]">Carregando fila...</p>
          ) : !hasAnyItem ? (
            <div className="rounded-xl border border-white/[0.07] bg-[#141422] px-5 py-12 text-center">
              <p className="font-display text-lg text-[#F4F4F8]">Nenhum download ativo</p>
              <p className="mt-1 text-xs text-[#A4A6BC]">
                Escolha um título no Início ou Explorar para iniciar um download.
              </p>
            </div>
          ) : (
            <ul className="space-y-3">
              {/* Immediate Download List Item right when user clicks Download (before DB job persists) */}
              {pendingDownload && (
                <li className="rounded-xl border border-[#7454FF]/55 bg-[#151328] p-4 shadow-[0_0_24px_-12px_rgba(116,84,255,0.65)]">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-white">
                        {pendingDownload.title}{' '}
                        {pendingDownload.label && (
                          <span className="font-mono-tech text-xs text-[#C4B5FD]">
                            {pendingDownload.label}
                          </span>
                        )}
                      </p>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1.5 font-mono-tech text-[10px]">
                        <span className="rounded bg-[#7454FF]/25 px-1.5 py-0.5 font-semibold text-[#C4B5FD]">
                          Iniciando
                        </span>
                        {pendingDownload.resolution != null && pendingDownload.resolution > 0 && (
                          <span className="rounded bg-white/[0.06] px-1.5 py-0.5 text-[#E2E4F0]">
                            {pendingDownload.resolution}p
                          </span>
                        )}
                        {pendingDownload.hdrType && pendingDownload.hdrType !== 'SDR' && (
                          <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-emerald-300">
                            {pendingDownload.hdrType}
                          </span>
                        )}
                        {pendingDownload.mediaType === 'show' && (
                          <span className="rounded-full border border-[#E5A93B]/50 bg-[#E5A93B]/15 px-2 py-0.5 font-semibold text-[#F5C518]">
                            1ª Prioridade · Máxima
                          </span>
                        )}
                      </div>
                    </div>
                    <span className="shrink-0 font-mono-tech text-xs font-semibold text-[#A78BFA]">
                      0%
                    </span>
                  </div>

                  <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-white/10">
                    <div className="h-full w-1/4 animate-pulse rounded-full bg-[#7454FF]" />
                  </div>

                  {pendingDownload.torrentTitle && (
                    <p className="mt-2 truncate font-mono-tech text-[10.5px] text-[#6D7088]">
                      {pendingDownload.torrentTitle}
                    </p>
                  )}

                  <div className="mt-2.5 flex items-center gap-2 border-t border-white/[0.07] pt-2.5 text-[11px] text-[#C7C9DA]">
                    <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-[#A78BFA]" />
                    <span>
                      {pendingDownload.statusText ||
                        'Procurando seeders e baixando metadados do magnet...'}
                    </span>
                  </div>
                </li>
              )}

              {jobs.map((job) => {
                const pct = Math.max(0, Math.min(100, Math.round(job.progress ?? 0)));
                const epLabel = formatEpisodeLabel(job);
                const isPaused = job.status === 'paused' || job.status === 'paused_vpn';
                const isActive = ['queued', 'inspecting', 'downloading', 'organizing'].includes(
                  job.status,
                );
                const canRestart = job.status === 'cancelled' || job.status === 'failed';
                const folderPath = resolveJobFolderPath(job);
                const isBusy = busyJobId === job.id;
                const statusBadge = formatStatusBadge(job.status);
                const prioBadge =
                  isActive || isPaused ? priorityBadgeInfo(job.download_priority) : null;
                const footer = formatJobFooterStatus(job);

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
                          <span className={`rounded px-1.5 py-0.5 font-semibold ${statusBadge.tone}`}>
                            {statusBadge.label}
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
                      <div
                        className={`h-full ${
                          job.status === 'completed'
                            ? 'bg-emerald-400'
                            : isActive && pct === 0
                              ? 'w-1/5 animate-pulse bg-[#7454FF]'
                              : 'bg-[#7454FF]'
                        }`}
                        style={isActive && pct === 0 ? undefined : { width: `${pct}%` }}
                      />
                    </div>

                    {(job.torrent_title || job.release_title) && (
                      <p className="mt-2 truncate font-mono-tech text-[10.5px] text-[#6D7088]">
                        {job.torrent_title || job.release_title}
                      </p>
                    )}

                    {/* Detailed live footer status (procurando seeders / baixando metadados / velocidade / erro) */}
                    {footer.text && (
                      <div
                        className={`mt-2.5 flex items-center gap-2 border-t border-white/[0.06] pt-2 text-[11px] ${
                          footer.isError ? 'text-rose-300' : 'text-[#C7C9DA]'
                        }`}
                      >
                        {footer.isActivePulse && (
                          <span className="h-1.5 w-1.5 shrink-0 animate-pulse rounded-full bg-[#A78BFA]" />
                        )}
                        <span className="leading-snug">{footer.text}</span>
                      </div>
                    )}

                    {(isActive || isPaused || canRestart || folderPath) && (
                      <div className="mt-3 flex flex-wrap items-center gap-2">
                        {(isActive || isPaused) &&
                          (isPaused ? (
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void handleAction(job.id, 'resume')}
                              className="pressable focus-ring inline-flex items-center gap-1 rounded-md border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] text-[#F4F4F8] hover:border-white/20 disabled:opacity-50"
                            >
                              <PlayIcon className="h-3 w-3" /> Retomar
                            </button>
                          ) : (
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void handleAction(job.id, 'pause')}
                              className="pressable focus-ring inline-flex items-center gap-1 rounded-md border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] text-[#F4F4F8] hover:border-white/20 disabled:opacity-50"
                            >
                              <PauseIcon className="h-3 w-3" /> Pausar
                            </button>
                          ))}

                        {canRestart && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleAction(job.id, 'restart')}
                            className="pressable focus-ring inline-flex items-center gap-1 rounded-md border border-[#7454FF]/50 bg-[#7454FF]/15 px-2.5 py-1 text-[11px] font-medium text-[#E4DEFF] hover:bg-[#7454FF]/25 disabled:opacity-50"
                          >
                            <RefreshIcon className="h-3 w-3" />
                            {isBusy ? 'Reiniciando...' : 'Reiniciar download'}
                          </button>
                        )}

                        {folderPath && (
                          <button
                            type="button"
                            onClick={() => void handleOpenFolder(job)}
                            title={folderPath}
                            className="pressable focus-ring inline-flex items-center gap-1 rounded-md border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] text-[#D8DAE8] hover:border-white/25 hover:text-white"
                          >
                            <FolderIcon className="h-3 w-3" /> Abrir pasta
                          </button>
                        )}

                        {(isActive || isPaused) && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleAction(job.id, 'cancel')}
                            className="pressable focus-ring rounded-md px-2.5 py-1 text-[11px] text-rose-300 hover:bg-rose-500/10 disabled:opacity-50"
                          >
                            Cancelar
                          </button>
                        )}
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
