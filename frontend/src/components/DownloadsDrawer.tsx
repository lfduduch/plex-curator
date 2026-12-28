import { useEffect, useState } from 'react';
import { cancelDownload, getDownloads, pauseDownload, resumeDownload } from '../api/client';
import type { DownloadJob } from '../types/curator';
import { CloseIcon, PauseIcon, PlayIcon } from './Icons';
import { toast } from './Toast';

interface DownloadsDrawerProps {
  open: boolean;
  onClose: () => void;
}

export function DownloadsDrawer({ open, onClose }: DownloadsDrawerProps) {
  const [jobs, setJobs] = useState<DownloadJob[]>([]);
  const [loading, setLoading] = useState(false);

  async function refresh() {
    try {
      const res = await getDownloads();
      setJobs(res.jobs ?? []);
    } catch {
      // silent
    }
  }

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    void refresh().finally(() => setLoading(false));
    const timer = window.setInterval(() => void refresh(), 3000);
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose();
    }
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [open, onClose]);

  if (!open) return null;

  async function handleAction(id: number | string, action: 'pause' | 'resume' | 'cancel') {
    try {
      if (action === 'pause') await pauseDownload(id);
      else if (action === 'resume') await resumeDownload(id);
      else await cancelDownload(id);
      await refresh();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Erro na ação de download');
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Downloads e Atividade"
      className="fixed inset-0 z-50 flex justify-end"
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

        <div className="flex-1 overflow-y-auto p-5">
          {loading && jobs.length === 0 ? (
            <p className="text-xs text-[#6D7088]">Carregando fila...</p>
          ) : jobs.length === 0 ? (
            <div className="rounded-xl border border-white/[0.07] bg-[#141422] px-5 py-12 text-center">
              <p className="font-display text-lg text-[#F4F4F8]">Nenhum download ativo</p>
              <p className="mt-1 text-xs text-[#A4A6BC]">
                Escolha um título no Início ou Explorar para buscar opções 4K HDR.
              </p>
            </div>
          ) : (
            <ul className="space-y-3">
              {jobs.map((job) => {
                const pct = Math.max(0, Math.min(100, Math.round(job.progress ?? 0)));
                const isPaused = job.status === 'paused' || job.status === 'paused_vpn';
                const isActive = ['queued', 'inspecting', 'downloading', 'organizing'].includes(
                  job.status,
                );
                return (
                  <li
                    key={job.id}
                    className="rounded-xl border border-white/[0.08] bg-[#141422] p-4"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-[#F4F4F8]">
                          {job.show_title} {job.episode_code ?? ''}
                        </p>
                        <p className="mt-0.5 font-mono-tech text-[11px] uppercase text-[#A4A6BC]">
                          {job.status}
                          {job.speed_mbps ? ` · ${job.speed_mbps.toFixed(1)} MB/s` : ''}
                        </p>
                      </div>
                      <span className="shrink-0 font-mono-tech text-xs text-[#7454FF]">
                        {pct}%
                      </span>
                    </div>

                    <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-white/10">
                      <div
                        className="h-full bg-[#7454FF]"
                        style={{ width: `${pct}%` }}
                      />
                    </div>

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
