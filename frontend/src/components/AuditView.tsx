import { useMemo, useState } from 'react';
import { cn } from '../utils/cn';
import { toast } from './Toast';
import type { MediaItem } from '../types/media';
import { computeLibraryAudit, exportAuditChecklistMarkdown } from '../domain/audit';
import {
  formatBitrate,
  formatFileSize,
  formatNumber,
  formatRuntimeMinutes,
  middleTruncatePath,
  resolutionLabel,
} from '../domain/media';
import { CopyIcon, DownloadIcon, LockIcon } from './Icons';

interface AuditViewProps {
  movies: MediaItem[];
  readOnly: boolean;
  onSelectMovie: (movie: MediaItem) => void;
}

type AuditSection = 'unwatched' | 'duplicates' | 'lowQuality' | 'metadataGaps';

export function AuditView({ movies, readOnly, onSelectMovie }: AuditViewProps) {
  const [section, setSection] = useState<AuditSection>('unwatched');
  const report = useMemo(() => computeLibraryAudit(movies), [movies]);

  function handleDownloadMarkdown() {
    const md = exportAuditChecklistMarkdown(report);
    const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'plex-curator-audit-checklist.md';
    a.click();
    URL.revokeObjectURL(url);
    toast.success('Checklist Markdown exportado (somente leitura)');
  }

  async function handleCopyMarkdown() {
    try {
      await navigator.clipboard.writeText(exportAuditChecklistMarkdown(report));
      toast.success('Checklist copiado para a área de transferência');
    } catch {
      toast.error('Não foi possível copiar o checklist');
    }
  }

  const kpis: {
    id: AuditSection;
    label: string;
    count: number;
    sublabel: string;
  }[] = [
    {
      id: 'unwatched',
      label: 'Nunca Vistos',
      count: report.unwatched.length,
      sublabel: formatFileSize(report.unwatchedBytes),
    },
    {
      id: 'duplicates',
      label: 'Duplicados',
      count: report.duplicates.length,
      sublabel: `~${formatFileSize(report.duplicateReclaimableBytes)} estimados`,
    },
    {
      id: 'lowQuality',
      label: 'Baixa Qualidade',
      count: report.lowQuality.length,
      sublabel: 'SD / 720p / < 4 Mbps',
    },
    {
      id: 'metadataGaps',
      label: 'Lacunas Metadados',
      count: report.metadataGaps.length,
      sublabel: 'Campos ausentes',
    },
  ];

  return (
    <div className="space-y-7">
      {/* Header + Export */}
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/25 bg-emerald-500/10 px-2.5 py-0.5 font-mono-tech text-[10px] uppercase tracking-[0.14em] text-emerald-300">
              <LockIcon className="h-3 w-3" />
              Preview / Dry-Run
            </span>
            <span className="font-mono-tech text-[11px] text-[#6E7585]">
              {readOnly ? 'PLEX_READ_ONLY=true' : 'WRITE_ENABLED'}
            </span>
          </div>
          <h1 className="mt-2 font-display text-3xl leading-[1.1] text-[#F3F4F6] sm:text-4xl">
            Auditoria da Biblioteca
          </h1>
          <p className="mt-1.5 max-w-2xl text-sm text-[#A1A7B5]">
            Relatório somente leitura do acervo ({formatNumber(report.totalMovies)} filmes ·{' '}
            <span className="font-mono-tech text-[#D1D5DB]">
              {formatFileSize(report.totalBytes)}
            </span>
            ). Nenhum arquivo físico ou metadado é modificado automaticamente.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void handleCopyMarkdown()}
            className="pressable focus-ring inline-flex items-center gap-1.5 rounded-lg border border-white/[0.1] bg-[#12141A] px-3.5 py-2 text-xs font-medium text-[#D1D5DB] hover:border-white/25 hover:text-white"
          >
            <CopyIcon className="h-3.5 w-3.5" />
            Copiar Checklist
          </button>
          <button
            type="button"
            onClick={handleDownloadMarkdown}
            className="pressable focus-ring inline-flex items-center gap-1.5 rounded-lg bg-[#E5A93B] px-3.5 py-2 text-xs font-semibold text-[#0B0C0F] hover:bg-[#F0BC58]"
          >
            <DownloadIcon className="h-3.5 w-3.5" />
            Exportar .md
          </button>
        </div>
      </section>

      {/* 4 Summary KPI Cards */}
      <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {kpis.map((kpi) => {
          const active = section === kpi.id;
          return (
            <button
              key={kpi.id}
              type="button"
              onClick={() => setSection(kpi.id)}
              className={cn(
                'pressable focus-ring flex flex-col items-start rounded-xl border p-4 text-left',
                active
                  ? 'border-[#E5A93B]/60 bg-[#181B23]'
                  : 'border-white/[0.08] bg-[#12141A] hover:border-white/[0.18]',
              )}
            >
              <span className="text-xs font-medium text-[#A1A7B5]">{kpi.label}</span>
              <span className="mt-2 font-mono-tech text-2xl font-medium text-[#F3F4F6] sm:text-3xl">
                {formatNumber(kpi.count)}
              </span>
              <span className="mt-1 font-mono-tech text-[11px] text-[#6E7585]">
                {kpi.sublabel}
              </span>
            </button>
          );
        })}
      </section>

      {/* Inspectable Table */}
      <section className="overflow-hidden rounded-2xl border border-white/[0.08] bg-[#12141A]">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.08] px-5 py-3.5">
          <h2 className="text-sm font-medium text-[#F3F4F6]">
            {kpis.find((k) => k.id === section)?.label}
          </h2>
          <span className="font-mono-tech text-[11px] text-[#6E7585]">
            Clique em um item para abrir a ficha técnica
          </span>
        </div>

        {/* Unwatched */}
        {section === 'unwatched' && (
          <div className="divide-y divide-white/[0.06]">
            {report.unwatched.length === 0 ? (
              <p className="px-5 py-12 text-center text-sm text-[#6E7585]">
                Todos os filmes do acervo já foram assistidos.
              </p>
            ) : (
              report.unwatched.slice(0, 60).map((movie) => (
                <button
                  key={movie.rating_key}
                  type="button"
                  onClick={() => onSelectMovie(movie)}
                  className="flex w-full flex-col gap-1.5 px-5 py-3.5 text-left hover:bg-white/[0.03] sm:flex-row sm:items-center sm:justify-between sm:gap-4"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-[#F3F4F6]">{movie.title}</p>
                    <p className="truncate text-xs text-[#6E7585]">
                      {[movie.directors[0], movie.year, formatRuntimeMinutes(movie.duration_ms)]
                        .filter(Boolean)
                        .join(' · ') || 'Sem metadados'}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-3 font-mono-tech text-xs">
                    <span className="rounded bg-white/[0.05] px-2 py-0.5 text-[11px] text-[#A1A7B5]">
                      {resolutionLabel(movie.video_resolution) ?? 'N/A'}
                    </span>
                    <span className="w-20 text-right text-[#E5A93B]">
                      {formatFileSize(movie.file_size_bytes)}
                    </span>
                  </div>
                </button>
              ))
            )}
          </div>
        )}

        {/* Duplicates */}
        {section === 'duplicates' && (
          <div className="divide-y divide-white/[0.06]">
            {report.duplicates.length === 0 ? (
              <p className="px-5 py-12 text-center text-sm text-[#6E7585]">
                Nenhum filme duplicado detectado no cache local.
              </p>
            ) : (
              report.duplicates.map((group) => (
                <button
                  key={group.key}
                  type="button"
                  onClick={() => {
                    const first = group.items[0];
                    if (first) onSelectMovie(first);
                  }}
                  className="flex w-full flex-col gap-2 px-5 py-4 text-left hover:bg-white/[0.03]"
                >
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <p className="min-w-0 text-sm font-medium text-[#F3F4F6] [overflow-wrap:anywhere]">
                      {group.title}{' '}
                      <span className="font-mono-tech text-xs text-[#6E7585]">
                        ({group.year ?? 's/ano'})
                      </span>
                    </p>
                    <span className="shrink-0 font-mono-tech text-xs text-[#E5A93B]">
                      {group.filePaths.length} arquivos · ~{formatFileSize(group.reclaimableBytes)}{' '}
                      recuperáveis
                    </span>
                  </div>
                  <ul className="space-y-1">
                    {group.filePaths.map((path) => (
                      <li
                        key={path}
                        title={path}
                        className="font-mono-tech text-[11px] text-[#A1A7B5] [overflow-wrap:anywhere]"
                      >
                        {middleTruncatePath(path, 76)}
                      </li>
                    ))}
                  </ul>
                </button>
              ))
            )}
          </div>
        )}

        {/* Low Quality */}
        {section === 'lowQuality' && (
          <div className="divide-y divide-white/[0.06]">
            {report.lowQuality.length === 0 ? (
              <p className="px-5 py-12 text-center text-sm text-[#6E7585]">
                Nenhum candidato a upgrade (SD, 720p ou bitrate &lt; 4 Mbps) encontrado.
              </p>
            ) : (
              report.lowQuality.map(({ movie, reason }) => (
                <button
                  key={movie.rating_key}
                  type="button"
                  onClick={() => onSelectMovie(movie)}
                  className="flex w-full flex-col gap-1.5 px-5 py-3.5 text-left hover:bg-white/[0.03] sm:flex-row sm:items-center sm:justify-between sm:gap-4"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-[#F3F4F6]">{movie.title}</p>
                    <p className="text-xs text-[#A1A7B5]">{reason}</p>
                  </div>
                  <div className="flex shrink-0 items-center gap-3 font-mono-tech text-xs text-[#6E7585]">
                    <span>{formatBitrate(movie.bitrate_kbps) ?? '—'}</span>
                    <span className="rounded bg-[#E5A93B]/15 px-2 py-0.5 text-[11px] text-[#E5A93B]">
                      {resolutionLabel(movie.video_resolution) ?? 'N/A'}
                    </span>
                  </div>
                </button>
              ))
            )}
          </div>
        )}

        {/* Metadata Gaps */}
        {section === 'metadataGaps' && (
          <div className="divide-y divide-white/[0.06]">
            {report.metadataGaps.length === 0 ? (
              <p className="px-5 py-12 text-center text-sm text-[#6E7585]">
                Todos os filmes possuem metadados essenciais completos.
              </p>
            ) : (
              report.metadataGaps.map(({ movie, missingFields }) => (
                <button
                  key={movie.rating_key}
                  type="button"
                  onClick={() => onSelectMovie(movie)}
                  className="flex w-full flex-col gap-2 px-5 py-3.5 text-left hover:bg-white/[0.03] sm:flex-row sm:items-center sm:justify-between sm:gap-4"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-[#F3F4F6]">{movie.title}</p>
                    <p className="font-mono-tech text-[11px] text-[#6E7585]">
                      rating_key #{movie.rating_key}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {missingFields.map((field) => (
                      <span
                        key={field}
                        className="whitespace-nowrap rounded border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[11px] text-[#D1D5DB]"
                      >
                        {field}
                      </span>
                    ))}
                  </div>
                </button>
              ))
            )}
          </div>
        )}
      </section>
    </div>
  );
}
