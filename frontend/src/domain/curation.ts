import type { MediaItem } from '../types/media';
import { getRuntimeMinutes, normalizeResolution } from './media';

export interface CurationPreset {
  id: string;
  label: string;
  description: string;
  keywords: readonly string[];
  maxMinutes?: number;
  unwatchedOnly?: boolean;
  require4k?: boolean;
}

export const CURATION_PRESETS: readonly CurationPreset[] = [
  {
    id: 'luz-quente',
    label: 'Luz Quente',
    description: 'Tungstênio, luz de vela, paleta âmbar e atmosferas intimistas.',
    keywords: [
      'tungsten',
      'warm',
      'candlelight',
      'daylight',
      'gold',
      'amber',
      'desert',
      'wong kar-wai',
      'kubrick',
      'romance',
      'hong kong',
      'sun',
      'ochre',
      'sepia',
    ],
  },
  {
    id: 'stop-motion',
    label: 'Stop-Motion / Tátil',
    description: 'Texturas físicas, miniaturas, animação artesanal e direção de arte palpável.',
    keywords: [
      'stop-motion',
      'animation',
      'tactile',
      'miniature',
      'clay',
      'puppet',
      'practical',
      'fantasy',
      'hand-drawn',
      'wes anderson',
      'miyazaki',
      'selick',
      'laika',
      'ghibli',
      'coraline',
      'fox',
      'isle of dogs',
      'spirited',
    ],
  },
  {
    id: 'scifi-hardsurface',
    label: 'Sci-Fi Hard-Surface',
    description: 'Arquitetura brutalista, design industrial, naves e iluminação volumétrica.',
    keywords: [
      'sci-fi',
      'brutalist',
      'megastructure',
      'volumetric',
      'cyberpunk',
      'space',
      'mecha',
      'industrial',
      'villeneuve',
      'ridley scott',
      'akira',
      'ghost in the shell',
      'blade runner',
      'dune',
      'alien',
      'ex machina',
      '2001',
    ],
  },
  {
    id: 'curto',
    label: '< 105 min',
    description: 'Sessões enxutas para assistir hoje à noite sem comprometer o sono.',
    keywords: [],
    maxMinutes: 105,
  },
  {
    id: 'nao-vistos',
    label: 'Nunca Vistos',
    description: 'Joias paradas na sua biblioteca aguardando a primeira sessão.',
    keywords: [],
    unwatchedOnly: true,
  },
  {
    id: 'referencia-4k',
    label: '4K Referência',
    description: 'Transferências UHD de alto bitrate para estudo de luz e textura.',
    keywords: [],
    require4k: true,
  },
];

export interface CuratedPick {
  movie: MediaItem;
  score: number;
  rationale: string;
  matchTags: string[];
}

export interface CurationResult {
  featured: CuratedPick | null;
  rail: CuratedPick[];
  activeLabel: string;
  activeDescription: string;
  totalMatched: number;
}

function tokenize(text: string): string[] {
  return text
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .split(/[^a-z0-9]+/)
    .filter((token) => token.length >= 2);
}

function normalizeText(text: string): string {
  return text
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '');
}

const PORTUGUESE_SYNONYMS: Record<string, string[]> = {
  quente: ['warm', 'tungsten', 'amber', 'candlelight', 'desert', 'gold'],
  luz: ['light', 'lighting', 'volumetric', 'daylight', 'candlelight', 'neon', 'shadow'],
  tatil: ['tactile', 'stop-motion', 'practical', 'miniature', 'clay', 'animation'],
  animacao: ['animation', 'stop-motion', 'anime', 'ghibli', 'miyazaki'],
  futuro: ['sci-fi', 'cyberpunk', 'future', 'brutalist', 'space'],
  curto: ['short'],
  lento: ['slow', 'contemplative', 'meditative', 'atmospheric'],
  cor: ['color', 'palette', 'vibrant', 'saturated', 'technicolor'],
  arquitetura: ['architectural', 'brutalist', 'megastructure', 'symmetry', 'corridors'],
  noir: ['noir', 'neo-noir', 'shadow', 'rain', 'detective'],
};

function expandQueryTerms(query: string): string[] {
  const base = tokenize(query);
  const expanded = new Set<string>(base);
  for (const term of base) {
    const extras = PORTUGUESE_SYNONYMS[term];
    if (extras) {
      for (const extra of extras) expanded.add(extra);
    }
  }
  return Array.from(expanded);
}

function extractMaxMinutesFromQuery(query: string): number | null {
  const match = query.match(/(?:<|menos de|ate|até)\s*(\d{2,3})\s*(?:min|m\b)/i);
  if (!match || !match[1]) return null;
  const parsed = Number.parseInt(match[1], 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

function buildRationale(movie: MediaItem, matchedTerms: string[], preset: CurationPreset | null): string {
  const bits: string[] = [];
  if (movie.tagline) {
    bits.push(movie.tagline);
  } else if (movie.summary) {
    const firstSentence = movie.summary.split(/(?<=[.!?])\s+/)[0];
    if (firstSentence) bits.push(firstSentence);
  }

  if (matchedTerms.length > 0) {
    bits.push(`Conexão visual: ${matchedTerms.slice(0, 3).join(', ')}.`);
  } else if (preset) {
    bits.push(preset.description);
  } else if (movie.view_count === 0) {
    bits.push('Ainda não assistido no seu catálogo local.');
  }

  return bits.join(' ');
}

export function curateLibrary(
  items: MediaItem[],
  query: string,
  activePresetId: string | null,
): CurationResult {
  const preset = CURATION_PRESETS.find((p) => p.id === activePresetId) ?? null;
  const trimmedQuery = query.trim();
  const queryTerms = expandQueryTerms(trimmedQuery);
  const queryMaxMin = extractMaxMinutesFromQuery(trimmedQuery);
  const maxMinutes = queryMaxMin ?? preset?.maxMinutes ?? null;

  const scored: CuratedPick[] = [];

  for (const movie of items) {
    const mins = getRuntimeMinutes(movie.duration_ms);
    if (maxMinutes !== null && (mins === null || mins > maxMinutes)) {
      continue;
    }
    if (preset?.unwatchedOnly && movie.view_count > 0) {
      continue;
    }
    if (preset?.require4k && normalizeResolution(movie.video_resolution) !== '4k') {
      continue;
    }

    const haystack = normalizeText(
      [
        movie.title,
        movie.original_title ?? '',
        movie.tagline ?? '',
        movie.summary,
        movie.genres.join(' '),
        movie.directors.join(' '),
        movie.actors.join(' '),
        movie.studio ?? '',
      ].join(' '),
    );

    let score = 0;
    const matchedTerms: string[] = [];

    if (preset && preset.keywords.length > 0) {
      for (const kw of preset.keywords) {
        if (haystack.includes(normalizeText(kw))) {
          score += 18;
          if (!matchedTerms.includes(kw)) matchedTerms.push(kw);
        }
      }
      if (score === 0 && queryTerms.length === 0) {
        continue;
      }
    }

    if (queryTerms.length > 0) {
      let queryHits = 0;
      for (const term of queryTerms) {
        if (haystack.includes(term)) {
          queryHits += 1;
          score += 22;
          if (!matchedTerms.includes(term)) matchedTerms.push(term);
        }
      }
      if (queryHits === 0 && queryMaxMin === null) {
        continue;
      }
    }

    // Editorial quality & studio-grade preference signals
    if (movie.audience_rating) score += movie.audience_rating * 2.5;
    if (normalizeResolution(movie.video_resolution) === '4k') score += 8;
    if (movie.bitrate_kbps && movie.bitrate_kbps >= 20000) score += 5;
    if (movie.view_count === 0) score += 6;

    const matchTags: string[] = [];
    if (normalizeResolution(movie.video_resolution) === '4k') matchTags.push('4K Master');
    if (movie.view_count === 0) matchTags.push('Nunca visto');
    if (mins !== null && mins <= 105) matchTags.push(`${mins} min`);
    if (movie.genres[0]) matchTags.push(movie.genres[0]);

    scored.push({
      movie,
      score,
      rationale: buildRationale(movie, matchedTerms, preset),
      matchTags: matchTags.slice(0, 3),
    });
  }

  scored.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    return (b.movie.audience_rating ?? 0) - (a.movie.audience_rating ?? 0);
  });

  const activeLabel = trimmedQuery
    ? `Referência: “${trimmedQuery}”`
    : preset
      ? preset.label
      : 'Seleção Editorial de Hoje';

  const activeDescription = trimmedQuery
    ? 'Triagem local por direção de arte, fotografia, gêneros e duração.'
    : preset
      ? preset.description
      : 'Priorizando filmes inéditos no catálogo, masters 4K e alta direção de arte.';

  return {
    featured: scored[0] ?? null,
    rail: scored.slice(1, 13),
    activeLabel,
    activeDescription,
    totalMatched: scored.length,
  };
}
