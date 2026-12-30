import { useEffect, useState } from 'react';
import { cn } from '../utils/cn';
import { applyQualityPreset, getConfig, rediscoverPlex } from '../api/client';
import type { AppConfigResponse, AppStatusResponse, QualityPreset } from '../types/curator';
import { QUALITY_PRESET_OPTIONS } from './OnboardingModal';
import { toast } from './Toast';

interface SettingsViewProps {
  status: AppStatusResponse | null;
  onRefreshStatus: () => void;
  onOpenOnboarding: () => void;
}

function resolveActivePreset(config: AppConfigResponse | null): QualityPreset {
  const explicit = config?.quality?.quality_preset;
  if (explicit) return explicit;
  if (config?.quality?.preferred_resolution === 720) return '720p';
  if (config?.quality?.prefer_2160p === false) return '1080p';
  if (config?.quality?.penalize_remux === false) return '4k_remux';
  return '4k_hdr';
}

export function SettingsView({ status, onRefreshStatus, onOpenOnboarding }: SettingsViewProps) {
  const [config, setConfig] = useState<AppConfigResponse | null>(null);
  const [savingPreset, setSavingPreset] = useState<string | null>(null);
  const [reconnecting, setReconnecting] = useState(false);

  useEffect(() => {
    getConfig()
      .then(setConfig)
      .catch(() => {});
  }, [status?.quality_preset, status?.onboarding_completed]);

  async function handleSelectPreset(presetId: QualityPreset) {
    setSavingPreset(presetId);
    try {
      const updated = await applyQualityPreset(presetId);
      setConfig(updated);
      onRefreshStatus();
      toast.success('Padrão de qualidade atualizado');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Erro ao salvar perfil');
    } finally {
      setSavingPreset(null);
    }
  }

  async function handleReconnectPlex() {
    setReconnecting(true);
    try {
      await rediscoverPlex();
      onRefreshStatus();
      toast.success('Conexão com o Plex Media Server verificada');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Não foi possível reconectar ao Plex');
    } finally {
      setReconnecting(false);
    }
  }

  const activePreset = resolveActivePreset(config);

  return (
    <div className="space-y-7">
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="font-mono-tech text-[11px] uppercase tracking-[0.2em] text-[#7454FF]">
            Preferências &amp; Conexões
          </p>
          <h1 className="mt-1 font-display text-3xl leading-[1.1] text-[#F4F4F8] sm:text-4xl">
            Ajustes do Plex Curator
          </h1>
        </div>
        <button
          type="button"
          onClick={onOpenOnboarding}
          className="pressable focus-ring rounded-full border border-white/15 bg-white/[0.06] px-4 py-2 text-xs font-semibold text-white hover:border-[#7454FF]/55 hover:bg-[#7454FF]/15"
        >
          Assistente de Instalação
        </button>
      </section>

      {/* Quality Presets */}
      <section className="rounded-2xl border border-white/[0.08] bg-[#12121D] p-5 sm:p-6">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h2 className="text-sm font-medium text-[#F4F4F8]">Padrão de Qualidade &amp; TV</h2>
            <p className="mt-1 text-xs text-[#A4A6BC]">
              Define qual resolução o ranqueador prioriza por padrão ao baixar filmes e séries.
            </p>
          </div>
          <span className="font-mono-tech text-[11px] text-[#E5A93B]">
            Recomendado: 4K HDR (2160p)
          </span>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {QUALITY_PRESET_OPTIONS.map((preset) => {
            const active = activePreset === preset.id;
            return (
              <button
                key={preset.id}
                type="button"
                aria-pressed={active}
                disabled={savingPreset === preset.id}
                onClick={() => void handleSelectPreset(preset.id)}
                className={cn(
                  'pressable focus-ring flex flex-col items-start rounded-xl border p-4 text-left',
                  active
                    ? 'border-[#7454FF] bg-[#7454FF]/14 shadow-[0_0_0_1px_rgba(116,84,255,0.35)]'
                    : 'border-white/[0.08] bg-[#09090F] hover:border-white/20',
                )}
              >
                <div className="flex w-full items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-[#F4F4F8]">{preset.title}</span>
                  {preset.recommended && (
                    <span className="rounded-full border border-[#E5A93B]/45 bg-[#E5A93B]/15 px-2 py-0.5 font-mono-tech text-[9.5px] font-semibold text-[#F5C518]">
                      Recomendado
                    </span>
                  )}
                </div>
                <span className="mt-1 font-mono-tech text-[10.5px] text-[#C4B5FD]">
                  {preset.resolutionBadge}
                </span>
                <span className="mt-2 text-xs leading-relaxed text-[#A4A6BC]">{preset.desc}</span>
              </button>
            );
          })}
        </div>
      </section>

      {/* Plex & Download Engine / VPN */}
      <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-2xl border border-white/[0.08] bg-[#12121D] p-5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-medium text-[#F4F4F8]">Plex Media Server</h2>
            <span
              className={cn(
                'rounded-full border px-2.5 py-0.5 font-mono-tech text-[10px]',
                status?.configured.plex
                  ? 'border-emerald-400/30 bg-emerald-500/10 text-emerald-300'
                  : 'border-white/15 bg-white/5 text-[#A4A6BC]',
              )}
            >
              {status?.configured.plex ? 'CONECTADO' : 'NÃO CONFIGURADO'}
            </span>
          </div>
          <p className="mt-2 text-xs text-[#A4A6BC]">
            {config?.plex?.url || 'Detectado automaticamente na rede local.'}
          </p>
          <button
            type="button"
            disabled={reconnecting}
            onClick={() => void handleReconnectPlex()}
            className="pressable focus-ring mt-4 rounded-lg border border-white/[0.12] bg-[#191928] px-4 py-2 text-xs font-medium text-[#F4F4F8] hover:border-[#7454FF]/45 hover:text-[#C4B5FD]"
          >
            {reconnecting ? 'Reconectando...' : 'Reconectar Servidor Plex'}
          </button>
        </div>

        <div className="rounded-2xl border border-white/[0.08] bg-[#12121D] p-5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-medium text-[#F4F4F8]">Motor de Download &amp; VPN</h2>
            <span
              className={cn(
                'rounded-full border px-2.5 py-0.5 font-mono-tech text-[10px]',
                status?.vpn.connected
                  ? 'border-emerald-400/30 bg-emerald-500/10 text-emerald-300'
                  : 'border-rose-400/30 bg-rose-500/10 text-rose-300',
              )}
            >
              {status?.vpn.connected ? `VPN: ${status.vpn.active_name ?? 'ATIVA'}` : 'VPN DESCONECTADA'}
            </span>
          </div>
          <p className="mt-2 text-xs text-[#A4A6BC]">
            {status?.vpn.message || 'Motor embutido com proteção de interface VPN.'}
          </p>
          <div className="mt-3 flex flex-wrap gap-2 font-mono-tech text-[11px] text-[#6D7088]">
            <span className="rounded bg-white/[0.04] px-2 py-1">
              Motor: {status?.embedded_backend ?? status?.active_engine ?? 'libtorrent'}
            </span>
            <span className="rounded bg-white/[0.04] px-2 py-1">
              Discos permitidos: {status?.disks_allowed ?? 0}
            </span>
            <span className="rounded bg-white/[0.04] px-2 py-1">
              Versão: v{status?.version ?? '1.2.3'}
            </span>
          </div>
        </div>
      </section>
    </div>
  );
}
