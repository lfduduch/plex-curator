import { useEffect, useState } from 'react';
import { getInbox, runMaintenance } from '../api/client';
import type { InboxResponse } from '../types/curator';
import { formatNumber } from '../domain/media';
import { LockIcon, RefreshIcon } from './Icons';
import { toast } from './Toast';

export function InboxView() {
  const [inbox, setInbox] = useState<InboxResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);

  async function loadInbox() {
    setLoading(true);
    try {
      const res = await getInbox();
      setInbox(res);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Erro ao carregar notificações');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadInbox();
  }, []);

  async function handleRunMaintenance() {
    setRunning(true);
    try {
      await runMaintenance();
      await loadInbox();
      toast.success('Verificação de manutenção concluída');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Erro ao executar manutenção');
    } finally {
      setRunning(false);
    }
  }

  const cleanup = inbox?.pending_cleanup ?? [];
  const totalReclaimGb = cleanup.reduce((acc, item) => acc + (item.size_gb ?? 0), 0);

  return (
    <div className="space-y-7">
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/25 bg-emerald-500/10 px-2.5 py-0.5 font-mono-tech text-[10px] uppercase tracking-[0.14em] text-emerald-300">
            <LockIcon className="h-3 w-3" />
            Revisão Manual Segura
          </span>
          <h1 className="mt-2 font-display text-3xl leading-[1.1] text-[#F4F4F8] sm:text-4xl">
            Notificações &amp; Limpeza
          </h1>
          <p className="mt-1.5 max-w-2xl text-sm text-[#A4A6BC]">
            Itens assistidos há mais de 2 dias, alertas de disco e séries acompanhadas no Buffer +2.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void handleRunMaintenance()}
          disabled={running}
          className="pressable focus-ring inline-flex items-center gap-2 rounded-full bg-[#7454FF] px-4 py-2 text-xs font-semibold text-white hover:bg-[#8A6EFF] disabled:opacity-50"
        >
          <RefreshIcon className={running ? 'h-3.5 w-3.5 animate-spin' : 'h-3.5 w-3.5'} />
          {running ? 'Verificando...' : 'Verificar Agora'}
        </button>
      </section>

      {loading && !inbox ? (
        <div className="h-56 rounded-2xl bg-white/[0.04]" />
      ) : (
        <>
          {/* Disk Alerts */}
          {(inbox?.disk_alerts ?? []).length > 0 && (
            <div className="space-y-2">
              {inbox!.disk_alerts.map((alert, idx) => (
                <div
                  key={idx}
                  className="rounded-xl border border-[#7454FF]/35 bg-[#7454FF]/10 px-4 py-3 text-xs text-[#C4B5FD]"
                >
                  {alert.message}
                </div>
              ))}
            </div>
          )}

          {/* Cleanup Candidates */}
          <section className="overflow-hidden rounded-2xl border border-white/[0.08] bg-[#12121D]">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.08] px-5 py-4">
              <div>
                <h2 className="text-sm font-medium text-[#F4F4F8]">
                  Assistidos há +2 dias (Prontos para Revisão)
                </h2>
                <p className="mt-0.5 text-xs text-[#6D7088]">
                  Nenhum arquivo é apagado automaticamente.
                </p>
              </div>
              <span className="font-mono-tech text-xs text-[#7454FF]">
                {formatNumber(cleanup.length)} itens · ~{totalReclaimGb.toFixed(1)} GB
              </span>
            </div>

            {cleanup.length === 0 ? (
              <p className="px-5 py-12 text-center text-sm text-[#6D7088]">
                Tudo limpo! Nenhum item aguardando revisão.
              </p>
            ) : (
              <ul className="divide-y divide-white/[0.06]">
                {cleanup.slice(0, 30).map((item) => (
                  <li
                    key={item.id}
                    className="flex flex-col gap-1 px-5 py-3.5 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-[#F4F4F8]">
                        {item.series_title ? `${item.series_title} · ${item.title}` : item.title}
                      </p>
                      {item.file_path && (
                        <p className="truncate font-mono-tech text-[11px] text-[#6D7088]">
                          {item.file_path}
                        </p>
                      )}
                    </div>
                    <div className="flex shrink-0 items-center gap-3 font-mono-tech text-xs">
                      {item.episode_code && (
                        <span className="rounded bg-white/[0.05] px-2 py-0.5 text-[#A4A6BC]">
                          {item.episode_code}
                        </span>
                      )}
                      {item.size_gb != null && (
                        <span className="text-[#7454FF]">{item.size_gb.toFixed(1)} GB</span>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* Tracked Series + Recent Events */}
          <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-2xl border border-white/[0.08] bg-[#12121D] p-5">
              <h2 className="text-sm font-medium text-[#F4F4F8]">
                Séries com Buffer Automático (+2 eps)
              </h2>
              {(inbox?.tracked_series ?? []).length === 0 ? (
                <p className="mt-4 text-xs text-[#6D7088]">
                  Nenhuma série sendo acompanhada no buffer automático.
                </p>
              ) : (
                <ul className="mt-3 divide-y divide-white/[0.06]">
                  {inbox!.tracked_series.map((s, idx) => (
                    <li key={idx} className="flex items-center justify-between gap-2 py-2.5 text-xs">
                      <span className="truncate font-medium text-[#D1D5DB]">{s.title}</span>
                      <span className="shrink-0 font-mono-tech text-[#A4A6BC]">
                        {s.next_episode ?? s.status ?? 'Ativo'}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="rounded-2xl border border-white/[0.08] bg-[#12121D] p-5">
              <h2 className="text-sm font-medium text-[#F4F4F8]">Atividade Recente</h2>
              {(inbox?.recent_events ?? []).length === 0 ? (
                <p className="mt-4 text-xs text-[#6D7088]">Sem eventos recentes.</p>
              ) : (
                <ul className="mt-3 space-y-2.5">
                  {inbox!.recent_events.slice(0, 8).map((ev, idx) => (
                    <li key={idx} className="text-xs leading-relaxed text-[#A4A6BC]">
                      <span className="text-[#D1D5DB]">{ev.message}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
