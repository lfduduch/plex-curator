import type { MediaItem } from '../types/media';
import { formatBitrate, formatFileSize, normalizeResolution, resolutionLabel } from './media';

export interface DuplicateGroup {
  key: string;
  title: string;
  year: number | null;
  items: MediaItem[];
  filePaths: string[];
  totalBytes: number;
  reclaimableBytes: number;
}

export interface LowQualityItem {
  movie: MediaItem;
  reason: string;
}

export interface MetadataGapItem {
  movie: MediaItem;
  missingFields: string[];
}

export interface LibraryAuditReport {
  totalMovies: number;
  totalBytes: number;
  unwatched: MediaItem[];
  unwatchedBytes: number;
  duplicates: DuplicateGroup[];
  duplicateReclaimableBytes: number;
  lowQuality: LowQualityItem[];
  metadataGaps: MetadataGapItem[];
}

export function computeLibraryAudit(items: MediaItem[]): LibraryAuditReport {
  const totalBytes = items.reduce((acc, item) => acc + Math.max(0, item.file_size_bytes || 0), 0);

  const unwatched = items
    .filter((item) => item.view_count === 0)
    .sort((a, b) => (b.file_size_bytes || 0) - (a.file_size_bytes || 0));
  const unwatchedBytes = unwatched.reduce(
    (acc, item) => acc + Math.max(0, item.file_size_bytes || 0),
    0,
  );

  // Duplicates: either multiple file_paths on one rating_key OR same normalized title+year
  const byTitleYear = new Map<string, MediaItem[]>();
  for (const item of items) {
    const key = `${item.title.trim().toLowerCase()}::${item.year ?? 'unknown'}`;
    const existing = byTitleYear.get(key) ?? [];
    existing.push(item);
    byTitleYear.set(key, existing);
  }

  const duplicates: DuplicateGroup[] = [];
  for (const [key, group] of byTitleYear.entries()) {
    const allPaths = group.flatMap((m) => m.file_paths);
    if (group.length > 1 || allPaths.length > 1) {
      const groupBytes = group.reduce((acc, m) => acc + Math.max(0, m.file_size_bytes || 0), 0);
      let reclaimable = 0;
      if (group.length > 1) {
        const largest = Math.max(...group.map((m) => m.file_size_bytes || 0));
        reclaimable = Math.max(0, groupBytes - largest);
      } else if (allPaths.length > 1) {
        // Conservative estimate when multiple versions live under one Plex item
        reclaimable = Math.round(groupBytes * ((allPaths.length - 1) / allPaths.length) * 0.45);
      }
      const primary = group[0];
      if (!primary) continue;
      duplicates.push({
        key,
        title: primary.title,
        year: primary.year,
        items: group,
        filePaths: allPaths,
        totalBytes: groupBytes,
        reclaimableBytes: reclaimable,
      });
    }
  }
  duplicates.sort((a, b) => b.reclaimableBytes - a.reclaimableBytes);
  const duplicateReclaimableBytes = duplicates.reduce((acc, g) => acc + g.reclaimableBytes, 0);

  // Low quality: SD / 720p or bitrate < 4000 kbps
  const lowQuality: LowQualityItem[] = [];
  for (const movie of items) {
    const tier = normalizeResolution(movie.video_resolution);
    const reasons: string[] = [];
    if (tier === 'sd') reasons.push('Resolução SD');
    else if (tier === '720p') reasons.push('Resolução 720p');
    if (movie.bitrate_kbps != null && movie.bitrate_kbps > 0 && movie.bitrate_kbps < 4000) {
      reasons.push(`Bitrate baixo (${formatBitrate(movie.bitrate_kbps)})`);
    }
    if (reasons.length > 0) {
      lowQuality.push({ movie, reason: reasons.join(' · ') });
    }
  }
  lowQuality.sort((a, b) => (a.movie.bitrate_kbps ?? 0) - (b.movie.bitrate_kbps ?? 0));

  // Metadata gaps: missing guid, summary, directors, year, rating, or resolution
  const metadataGaps: MetadataGapItem[] = [];
  for (const movie of items) {
    const missingFields: string[] = [];
    if (!movie.guid) missingFields.push('GUID (Unmatched)');
    if (!movie.summary?.trim()) missingFields.push('Sinopse');
    if (!movie.directors || movie.directors.length === 0) missingFields.push('Diretor');
    if (!movie.year) missingFields.push('Ano');
    if (movie.audience_rating == null) missingFields.push('Avaliação');
    if (!resolutionLabel(movie.video_resolution)) missingFields.push('Resolução');
    if (missingFields.length > 0) {
      metadataGaps.push({ movie, missingFields });
    }
  }
  metadataGaps.sort((a, b) => b.missingFields.length - a.missingFields.length);

  return {
    totalMovies: items.length,
    totalBytes,
    unwatched,
    unwatchedBytes,
    duplicates,
    duplicateReclaimableBytes,
    lowQuality,
    metadataGaps,
  };
}

export function exportAuditChecklistMarkdown(report: LibraryAuditReport): string {
  const lines: string[] = [
    '# Plex Curator — Checklist de Auditoria (Somente Leitura)',
    '',
    '> Exportado em modo **Preview / Dry-Run**. Nenhuma alteração ou remoção foi executada no servidor Plex ou no disco.',
    '',
    `- **Catálogo analisado:** ${report.totalMovies} filmes (${formatFileSize(report.totalBytes)})`,
    `- **Nunca vistos:** ${report.unwatched.length} (${formatFileSize(report.unwatchedBytes)})`,
    `- **Duplicados:** ${report.duplicates.length} grupos (~${formatFileSize(report.duplicateReclaimableBytes)} estimados)`,
    `- **Candidatos a upgrade (SD/720p/baixo bitrate):** ${report.lowQuality.length}`,
    `- **Lacunas de metadados:** ${report.metadataGaps.length}`,
    '',
  ];

  if (report.duplicates.length > 0) {
    lines.push('## Duplicados para Revisão Manual');
    for (const group of report.duplicates) {
      lines.push(`- [ ] **${group.title}** (${group.year ?? 's/ano'}) — ${group.filePaths.length} arquivos`);
      for (const path of group.filePaths) {
        lines.push(`  - \`${path}\``);
      }
    }
    lines.push('');
  }

  if (report.lowQuality.length > 0) {
    lines.push('## Candidatos a Upgrade de Qualidade');
    for (const entry of report.lowQuality) {
      lines.push(`- [ ] **${entry.movie.title}** (${entry.movie.year ?? 's/ano'}) — ${entry.reason}`);
    }
    lines.push('');
  }

  if (report.metadataGaps.length > 0) {
    lines.push('## Lacunas de Metadados');
    for (const entry of report.metadataGaps) {
      lines.push(
        `- [ ] **${entry.movie.title}** (${entry.movie.year ?? 's/ano'}) — Faltando: ${entry.missingFields.join(', ')}`,
      );
    }
    lines.push('');
  }

  return lines.join('\n');
}
