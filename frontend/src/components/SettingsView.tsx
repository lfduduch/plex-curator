import { useEffect, useState } from 'react';
import { cn } from '../utils/cn';
import { applyQualityPreset, getConfig, rediscoverPlex } from '../api/client';
import type { AppConfigResponse, AppStatusResponse } from '../types/curator';
import { toast } from './Toast';

interface SettingsViewProps {
  status: AppStatusResponse | null;
  onRefreshStatus: () => void;
}

const PRESETS = [
  {
    id: 'samsung_4k_hdr',
    title: '4K HDR Balanceado (TV Samsung)',
    desc: 'Prioriza 2160p HDR10 / HDR10+ / Híbrido, bloqueia DoVi-Only e evita Remux gigante.',
  },
  {
    id: 'full_hd',
    title: '1080p Leve & Rápido',
    desc: 'Ideal para economizar disco e baixar mais rápido mantendo ótima nitidez em Full HD.',
  },
  {
    id: 'max_quality',
    title: 'Qualidade Máxima (4K Remux)',
    desc: 'Sem penalidade para arquivos grandes 4K BluRay Remux quando houver espaço livre.',
  },
];

export function SettingsView({ status, onRefreshStatus }: SettingsViewProps) {
  const [config, setConfig] = useState<AppConfigResponse | null>(null);
  const [savingPreset, setSavingPreset] = useState<string | null>(null);
  const [reconnecting, setReconnecting] = useState(false);

  useEffect(() => {
    getConfig()
      .then(setConfig)
      .catch(() => {});
  }, []);

  async function handleSelectPreset(presetId: string) {
    setSavingPreset(presetId);
    try {
      await applyQualityPreset(presetId);
      const updated = await getConfig();
      setConfig(updated);
      toast.success('Perfil de qualidade atualizado');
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

  const activePreset = config?.quality?.preset ?? 'samsung_4k_hdr';

  return (
    <div className="space-y-7">
      <section>
        <p className="font-mono-tech text-[11px] uppercase tracking-[0.2em] text-[#7454FF]">
          Preferências &amp; Conexões
        </p>
        <h1 className="mt-1 font-display text-3xl leading-[1.1] text-[#F4F4F8] sm:text-4xl">
          Ajustes do Plex Curator
        </h1>
      </section>

      {/* Quality Presets */}
      <section className="rounded-2xl border border-white/[0.08] bg-[#12121D] p-5 sm:p-6">
        <h2 className="text-sm font-medium text-[#F4F4F8]">Perfil de Qualidade &amp; TV</h2>
        <p className="mt-1 text-xs text-[#A4A6BC]">
          Define como o ranqueador escolhe o melhor arquivo 4K HDR ou 1080p para sua TV.
        </p>

        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
          {PRESETS.map((preset) => {
            const active = activePreset === preset.id;
            return (
              <button
                key={preset.id}
                type="button"
                disabled={savingPreset === preset.id}
                onClick={() => void handleSelectPreset(preset.id)}
                className={cn(
                  'pressable focus-ring flex flex-col items-start rounded-xl border p-4 text-left',
                  active
                    ? 'border-[#7454FF]/65 bg-[#7454FF]/10'
                    : 'border-white/[0.08] bg-[#09090F] hover:border-white/20',
                )}
              >
                <span className="text-xs font-semibold text-[#F4F4F8]">{preset.title}</span>
                <span className="mt-1.5 text-xs leading-relaxed text-[#A4A6BC]">{preset.desc}</span>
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
              Versão: v{status?.version ?? '1.2.2'}
            </span>
          </div>
        </div>
      </section>
    </div>
  );
}
