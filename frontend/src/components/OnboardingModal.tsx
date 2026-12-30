import { useEffect, useRef, useState } from 'react';
import { cn } from '../utils/cn';
import {
  autodetectConfig,
  completeOnboarding,
  getConfig,
  pollPlexOAuth,
  startPlexOAuth,
} from '../api/client';
import type { QualityPreset } from '../types/curator';
import { CloseIcon } from './Icons';
import { toast } from './Toast';

interface OnboardingModalProps {
  open: boolean;
  canDismiss?: boolean;
  onClose: () => void;
  onCompleted: () => void;
}

export const QUALITY_PRESET_OPTIONS: Array<{
  id: QualityPreset;
  title: string;
  resolutionBadge: string;
  recommended?: boolean;
  desc: string;
}> = [
  {
    id: '4k_hdr',
    title: '4K HDR Balanceado',
    resolutionBadge: '2160p · HDR',
    recommended: true,
    desc: 'Melhor equilíbrio entre qualidade de cinema em 4K HDR e tamanho de arquivo (~3–9 GB/h).',
  },
  {
    id: '4k_remux',
    title: '4K Qualidade Máxima',
    resolutionBadge: '2160p · Remux',
    desc: 'Sem limite para Blu-Ray 4K Remux sem compressão quando houver bastante espaço em disco.',
  },
  {
    id: '1080p',
    title: '1080p Full HD',
    resolutionBadge: '1080p · Leve',
    desc: 'Arquivos menores e downloads mais rápidos mantendo ótima nitidez em Full HD.',
  },
  {
    id: '720p',
    title: '720p HD Compacto',
    resolutionBadge: '720p · Econômico',
    desc: 'Economia máxima de espaço em disco e largura de banda para bibliotecas compactas.',
  },
];

export function OnboardingModal({
  open,
  canDismiss = true,
  onClose,
  onCompleted,
}: OnboardingModalProps) {
  const [qualityPreset, setQualityPreset] = useState<QualityPreset>('4k_hdr');
  const [tvBrand, setTvBrand] = useState<'samsung' | 'other'>('samsung');
  const [downloadEngine, setDownloadEngine] = useState<'auto' | 'embedded' | 'qbittorrent'>('auto');
  const [enableCleanup, setEnableCleanup] = useState(true);
  const [enableStartup, setEnableStartup] = useState(true);
  const [plexMessage, setPlexMessage] = useState<string | null>(null);
  const [connectingPlex, setConnectingPlex] = useState(false);
  const [saving, setSaving] = useState(false);
  const pollTimerRef = useRef<number | null>(null);

  useEffect(() => {
    if (!open) return;
    getConfig()
      .then((cfg) => {
        const current = cfg.quality?.quality_preset;
        if (current) setQualityPreset(current);
        if (cfg.tv_brand === 'samsung' || cfg.tv_brand === 'other') {
          setTvBrand(cfg.tv_brand);
        }
        const eng = cfg.qbittorrent?.engine;
        if (eng === 'auto' || eng === 'embedded' || eng === 'qbittorrent') {
          setDownloadEngine(eng);
        }
        if (cfg.automation?.enable_watched_cleanup != null) {
          setEnableCleanup(Boolean(cfg.automation.enable_watched_cleanup));
        }
        if (cfg.plex?.token) {
          setPlexMessage(`Plex conectado (${cfg.plex.url || 'servidor local'}).`);
        }
      })
      .catch(() => {});

    return () => {
      if (pollTimerRef.current) {
        window.clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape' && canDismiss) onClose();
    }
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, canDismiss, onClose]);

  if (!open) return null;

  async function handlePlexOAuth() {
    setConnectingPlex(true);
    try {
      const res = await startPlexOAuth();
      window.open(res.auth_url, '_blank', 'noopener,noreferrer');
      setPlexMessage('Aguardando autorização na aba aberta do plex.tv...');

      if (pollTimerRef.current) window.clearInterval(pollTimerRef.current);
      let tries = 0;
      pollTimerRef.current = window.setInterval(async () => {
        tries += 1;
        if (tries > 60 && pollTimerRef.current) {
          window.clearInterval(pollTimerRef.current);
          pollTimerRef.current = null;
          setConnectingPlex(false);
          return;
        }
        try {
          const poll = await pollPlexOAuth(res.pin_id);
          if (poll.authorized) {
            if (pollTimerRef.current) {
              window.clearInterval(pollTimerRef.current);
              pollTimerRef.current = null;
            }
            setConnectingPlex(false);
            setPlexMessage(
              poll.reachable
                ? `Conectado ao servidor "${poll.server_name ?? 'Plex'}" (${poll.server_url ?? ''}).`
                : `Conta conectada. Abra o Plex Media Server no PC para finalizar a sincronização.`,
            );
            toast.success('Conta Plex conectada!');
          }
        } catch {
          // continue polling
        }
      }, 2500);
    } catch (err) {
      setConnectingPlex(false);
      toast.error(err instanceof Error ? err.message : 'Erro ao iniciar login Plex');
    }
  }

  async function handleAutodetect() {
    setConnectingPlex(true);
    try {
      const res = await autodetectConfig();
      setPlexMessage(res.report?.plex?.message ?? 'Auto-detecção concluída no PC.');
      toast.success('Auto-detecção concluída');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Falha na auto-detecção');
    } finally {
      setConnectingPlex(false);
    }
  }

  async function handleFinish() {
    setSaving(true);
    try {
      await completeOnboarding({
        tv_brand: tvBrand,
        quality_preset: qualityPreset,
        download_engine: downloadEngine,
        enable_cleanup: enableCleanup,
        enable_windows_startup: enableStartup,
      });
      const chosenLabel =
        QUALITY_PRESET_OPTIONS.find((q) => q.id === qualityPreset)?.title ?? '4K HDR';
      toast.success(`Instalação concluída — padrão ${chosenLabel} ativado!`);
      onCompleted();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Erro ao concluir configuração');
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="onboarding-title"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-6"
    >
      <div
        onClick={() => canDismiss && onClose()}
        className="fixed inset-0 bg-black/80 backdrop-blur-sm"
      />

      <div className="relative z-10 flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-white/[0.12] bg-[#10101A] shadow-[0_32px_80px_-24px_rgba(0,0,0,0.95)]">
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-white/[0.08] px-6 py-5">
          <div>
            <p className="font-mono-tech text-[10.5px] uppercase tracking-[0.2em] text-[#A78BFA]">
              Configuração de Instalação
            </p>
            <h2
              id="onboarding-title"
              className="mt-1 font-display text-2xl font-bold tracking-tight text-white"
            >
              Bem-vindo ao Plex Curator
            </h2>
            <p className="mt-1 text-xs text-[#A4A6BC]">
              Escolha o padrão de qualidade dos seus downloads e conecte o Plex em menos de 1 minuto.
            </p>
          </div>
          {canDismiss && (
            <button
              type="button"
              onClick={onClose}
              aria-label="Fechar configuração inicial"
              className="pressable focus-ring flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-white/[0.1] text-[#A4A6BC] hover:text-white"
            >
              <CloseIcon className="h-4 w-4" />
            </button>
          )}
        </div>

        {/* Body */}
        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          {/* Step 1: Quality Standard (Required choice — 4K Recommended) */}
          <section>
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-sm font-semibold text-white">
                1. Padrão de Qualidade dos Downloads
              </h3>
              <span className="font-mono-tech text-[11px] text-[#E5A93B]">
                Recomendamos 4K HDR
              </span>
            </div>
            <p className="mt-1 text-xs text-[#A4A6BC]">
              Qual resolução o Plex Curator deve priorizar por padrão ao baixar filmes e séries?
            </p>

            <div className="mt-3.5 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              {QUALITY_PRESET_OPTIONS.map((opt) => {
                const selected = qualityPreset === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => setQualityPreset(opt.id)}
                    className={cn(
                      'pressable focus-ring relative flex flex-col items-start rounded-xl border p-4 text-left',
                      selected
                        ? 'border-[#7454FF] bg-[#7454FF]/14 shadow-[0_0_0_1px_rgba(116,84,255,0.4)]'
                        : 'border-white/[0.08] bg-[#0B0B13] hover:border-white/20',
                    )}
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <span className="text-xs font-bold text-white">{opt.title}</span>
                      {opt.recommended && (
                        <span className="rounded-full border border-[#E5A93B]/45 bg-[#E5A93B]/15 px-2 py-0.5 font-mono-tech text-[10px] font-semibold text-[#F5C518]">
                          Recomendado
                        </span>
                      )}
                    </div>
                    <span className="mt-1 font-mono-tech text-[10px] text-[#C4B5FD]">
                      {opt.resolutionBadge}
                    </span>
                    <span className="mt-2 text-[11.5px] leading-relaxed text-[#A4A6BC]">
                      {opt.desc}
                    </span>
                  </button>
                );
              })}
            </div>
          </section>

          {/* Step 2: TV Compatibility */}
          <section className="rounded-xl border border-white/[0.08] bg-[#0B0B13] p-4">
            <h3 className="text-sm font-semibold text-white">2. Compatibilidade da TV</h3>
            <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
              <button
                type="button"
                aria-pressed={tvBrand === 'samsung'}
                onClick={() => setTvBrand('samsung')}
                className={cn(
                  'pressable focus-ring rounded-lg border px-3.5 py-2.5 text-left',
                  tvBrand === 'samsung'
                    ? 'border-[#7454FF] bg-[#7454FF]/14 text-white'
                    : 'border-white/[0.08] bg-[#12121D] text-[#A4A6BC] hover:border-white/20',
                )}
              >
                <p className="text-xs font-semibold text-white">TV Samsung (Bloquear DoVi-Only)</p>
                <p className="mt-0.5 text-[11px] text-[#A4A6BC]">
                  Evita tela verde/roxa; aceita HDR10, HDR10+ e híbridos HDR+DoVi.
                </p>
              </button>
              <button
                type="button"
                aria-pressed={tvBrand === 'other'}
                onClick={() => setTvBrand('other')}
                className={cn(
                  'pressable focus-ring rounded-lg border px-3.5 py-2.5 text-left',
                  tvBrand === 'other'
                    ? 'border-[#7454FF] bg-[#7454FF]/14 text-white'
                    : 'border-white/[0.08] bg-[#12121D] text-[#A4A6BC] hover:border-white/20',
                )}
              >
                <p className="text-xs font-semibold text-white">Outra TV (LG / Sony / Apple TV)</p>
                <p className="mt-0.5 text-[11px] text-[#A4A6BC]">
                  Permite todos os formatos HDR e Dolby Vision disponíveis.
                </p>
              </button>
            </div>
          </section>

          {/* Step 3: Plex Connection & Automation */}
          <section className="rounded-xl border border-white/[0.08] bg-[#0B0B13] p-4">
            <h3 className="text-sm font-semibold text-white">3. Plex &amp; Automação</h3>
            <div className="mt-3 flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                disabled={connectingPlex}
                onClick={() => void handlePlexOAuth()}
                className="pressable focus-ring rounded-full bg-[#7454FF] px-4 py-2 text-xs font-semibold text-white hover:bg-[#8A6EFF] disabled:opacity-50"
              >
                {connectingPlex ? 'Conectando...' : 'Entrar com Plex (1 clique)'}
              </button>
              <button
                type="button"
                disabled={connectingPlex}
                onClick={() => void handleAutodetect()}
                className="pressable focus-ring rounded-full border border-white/15 bg-white/[0.05] px-4 py-2 text-xs font-medium text-white hover:border-white/30 disabled:opacity-50"
              >
                Auto-Detectar no PC
              </button>
            </div>
            {plexMessage && (
              <p className="mt-2 font-mono-tech text-[11px] text-emerald-300">{plexMessage}</p>
            )}

            <div className="mt-4 space-y-2.5 border-t border-white/[0.07] pt-3.5 text-xs text-[#D8DAE8]">
              <label className="flex cursor-pointer items-center gap-2.5">
                <input
                  type="checkbox"
                  checked={enableCleanup}
                  onChange={(e) => setEnableCleanup(e.target.checked)}
                  className="h-4 w-4 rounded accent-[#7454FF]"
                />
                <span>Avisar para liberar espaço 2 dias após assistir</span>
              </label>
              <label className="flex cursor-pointer items-center gap-2.5">
                <input
                  type="checkbox"
                  checked={enableStartup}
                  onChange={(e) => setEnableStartup(e.target.checked)}
                  className="h-4 w-4 rounded accent-[#7454FF]"
                />
                <span>Iniciar automaticamente junto com o sistema</span>
              </label>
            </div>
          </section>
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.08] bg-[#0B0B13] px-6 py-4">
          <span className="text-[11.5px] text-[#A4A6BC]">
            Você pode mudar o padrão de qualidade depois em Ajustes.
          </span>
          <button
            type="button"
            disabled={saving}
            onClick={() => void handleFinish()}
            className="pressable focus-ring rounded-full bg-[#7454FF] px-6 py-2.5 text-xs font-bold text-white shadow-[0_10px_28px_-8px_rgba(116,84,255,0.75)] hover:bg-[#8A6EFF] disabled:opacity-50"
          >
            {saving ? 'Salvando...' : 'Concluir e Começar'}
          </button>
        </div>
      </div>
    </div>
  );
}
