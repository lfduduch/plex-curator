import type { DiscoverItem } from '../types/curator';

export type CuratorAxis = 'visual' | 'rhythm' | 'canon';
export type CuratorScope = 'all' | 'plex' | 'discover';
export type CuratorMediaFilter = 'all' | 'movie' | 'show';

export interface CuratorCriterion {
  id: string;
  axis: CuratorAxis;
  label: string;
  thesis: string;
  keywords: readonly string[];
  minImdb?: number;
  minRt?: number;
  maxYear?: number;
  minYear?: number;
  antiHype?: boolean;
}

export const CURATOR_AXES: readonly { id: CuratorAxis; label: string; hint: string }[] = [
  {
    id: 'visual',
    label: 'Fotografia & Direção de Arte',
    hint: 'Mise-en-scène, paleta de luz, texturas e arquitetura de cena.',
  },
  {
    id: 'rhythm',
    label: 'Ritmo & Atmosfera',
    hint: 'Tempo fílmico, montagem, respiração dramática e registro emocional.',
  },
  {
    id: 'canon',
    label: 'Crítica & Cânone',
    hint: 'Consenso crítico, resgate histórico, autoria e descobertas fora do hype.',
  },
];

export const CURATOR_CRITERIA: readonly CuratorCriterion[] = [
  // I. Fotografia & Direção de Arte
  {
    id: 'luz-quente',
    axis: 'visual',
    label: 'Luz Quente & Natural',
    thesis: 'Obras guiadas por paleta âmbar, luz solar/natural, intimismo e textura orgânica.',
    keywords: [
      'romance',
      'drama',
      'história',
      'history',
      'desert',
      'sol',
      'verão',
      'summer',
      'warm',
      'tungsten',
      'candle',
      'amor',
      'love',
      'família',
      'ital',
      'chimera',
      'paisagem',
      'poetic',
      'sunset',
    ],
  },
  {
    id: 'chiaroscuro-noir',
    axis: 'visual',
    label: 'Chiaroscuro & Neo-Noir',
    thesis: 'Contrastes marcados, sombras densas, atmosfera urbana e ambiguidade moral.',
    keywords: [
      'crime',
      'noir',
      'mistério',
      'mystery',
      'suspense',
      'thriller',
      'detetive',
      'detective',
      'sombra',
      'shadow',
      'noite',
      'night',
      'assassin',
      'policial',
      'investigação',
      'segredo',
      'ozark',
      'blade runner',
    ],
  },
  {
    id: 'tatil-artesanal',
    axis: 'visual',
    label: 'Tátil & Animação Autoral',
    thesis: 'Direção de arte palpável, animação artesanal, miniaturas e estilização autoral.',
    keywords: [
      'animação',
      'animation',
      'anime',
      'stop-motion',
      'fantasia',
      'fantasy',
      'flow',
      'ghibli',
      'miyazaki',
      'fábula',
      'fable',
      'cor',
      'pintura',
      'visual',
      'sakura',
      'spider',
    ],
  },
  {
    id: 'arquitetura-scifi',
    axis: 'visual',
    label: 'Arquitetura & Sci-Fi',
    thesis: 'Design de produção monumental, mundos construídos, hard-surface e escala épica.',
    keywords: [
      'ficção',
      'sci-fi',
      'science fiction',
      'futuro',
      'future',
      'espaço',
      'space',
      'distopia',
      'brutalist',
      'arquitetura',
      'cyber',
      'máquina',
      'planeta',
      'guerra',
      'odisseia',
      'duna',
      'dune',
      'anéis',
    ],
  },

  // II. Ritmo & Atmosfera
  {
    id: 'slow-cinema',
    axis: 'rhythm',
    label: 'Slow Cinema & Contemplativo',
    thesis: 'Tempo dilatado, silêncios eloquentes e foco na observação psicológica e espacial.',
    keywords: [
      'drama',
      'documentário',
      'documentary',
      'contemplativ',
      'jornada',
      'journey',
      'memória',
      'memory',
      'silêncio',
      'luto',
      'vida',
      'retrato',
      'íntimo',
      'intimate',
      'existencial',
      'chimera',
      'flow',
    ],
  },
  {
    id: 'tensao-psicologica',
    axis: 'rhythm',
    label: 'Tensão & Pulso Cinético',
    thesis: 'Montagem precisa, escalada de tensão psicológica e energia dramática constante.',
    keywords: [
      'suspense',
      'thriller',
      'terror',
      'horror',
      'ação',
      'action',
      'crime',
      'whiplash',
      'obsessão',
      'perseguição',
      'sobrevivência',
      'prison',
      'prisão',
      'caça',
      'conflito',
      'tensão',
    ],
  },
  {
    id: 'onirico-poetico',
    axis: 'rhythm',
    label: 'Onírico & Fantástico',
    thesis: 'Narrativas que desafiam o realismo literal por meio do sonho, mito ou fábula.',
    keywords: [
      'fantasia',
      'fantasy',
      'mistério',
      'mystery',
      'mito',
      'deuses',
      'sonho',
      'dream',
      'bruxas',
      'criaturas',
      'mágico',
      'surreal',
      'sobrenatural',
      'odisseia',
      'origem',
    ],
  },

  // III. Crítica & Cânone
  {
    id: 'consenso-critica',
    axis: 'canon',
    label: 'Consenso da Crítica',
    thesis: 'Obras com aclamação consistente em agregadores críticos (RT ≥ 85% ou IMDb ≥ 8.0).',
    keywords: [],
    minImdb: 8.0,
    minRt: 85,
  },
  {
    id: 'joias-ocultas',
    axis: 'canon',
    label: 'Joias Fora do Hype',
    thesis: 'Alta qualidade artística fora do topo comercial — descobertas no espírito MUBI.',
    keywords: [],
    minImdb: 7.4,
    minRt: 80,
    antiHype: true,
  },
  {
    id: 'canone-classicos',
    axis: 'canon',
    label: 'Cânone & Resgate (< 2005)',
    thesis: 'Obras de repertório histórico que moldaram a linguagem do cinema moderno.',
    keywords: [],
    maxYear: 2004,
  },
  {
    id: 'vanguarda-atual',
    axis: 'canon',
    label: 'Cinema Contemporâneo (2020s)',
    thesis: 'Recorte das vozes mais relevantes e formalmente ousadas desta década.',
    keywords: [],
    minYear: 2020,
  },
];

export interface CuratorEntry {
  item: DiscoverItem;
  score: number;
  curatorNote: string;
  tags: string[];
}

export interface DoubleFeature {
  companion: CuratorEntry;
  dialogueNote: string;
}

export interface CuratorProgram {
  title: string;
  thesis: string;
  featured: CuratorEntry | null;
  doubleFeature: DoubleFeature | null;
  selection: CuratorEntry[];
  totalMatched: number;
}

function norm(input: string): string {
  return input
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '');
}

const CINEPHILE_SYNONYMS: Record<string, string[]> = {
  fotografia: ['visual', 'luz', 'cor', 'paisagem', 'retrato', 'noir', 'cinematografia'],
  luz: ['warm', 'sol', 'sombra', 'noite', 'tungsten', 'noir'],
  lento: ['drama', 'contemplativ', 'silêncio', 'íntimo', 'documentário'],
  ritmo: ['suspense', 'thriller', 'whiplash', 'ação', 'drama'],
  classico: ['história', 'drama', 'cânone'],
  autoral: ['drama', 'documentário', 'animação', 'mistério'],
  arquitetura: ['ficção', 'sci-fi', 'futuro', 'espaço', 'odisseia'],
  tatil: ['animação', 'fantasia', 'flow', 'stop-motion'],
};

function getImdb(item: DiscoverItem): number | null {
  const v = item.ratings?.imdb ?? item.imdb_rating;
  return typeof v === 'number' && Number.isFinite(v) && v > 0 ? v : null;
}

function getRt(item: DiscoverItem): number | null {
  const v = item.ratings?.rt_critic ?? item.rt_critic;
  return typeof v === 'number' && Number.isFinite(v) && v > 0 ? Math.round(v) : null;
}

function buildCuratorNote(
  item: DiscoverItem,
  criterion: CuratorCriterion | null,
  matchedKeywords: string[],
): string {
  const imdb = getImdb(item);
  const rt = getRt(item);
  const parts: string[] = [];

  if (criterion) {
    parts.push(criterion.thesis);
  } else {
    parts.push('Selecionado pelo equilíbrio entre assinatura formal, recepção crítica e repertório.');
  }

  if (rt != null && rt >= 85 && imdb != null && imdb >= 7.8) {
    parts.push(`Forte consenso crítico (RT ${rt}% · IMDb ${imdb.toFixed(1)}).`);
  } else if (rt != null && rt >= 85) {
    parts.push(`Recepção crítica de destaque (${rt}% no Rotten Tomatoes).`);
  } else if (imdb != null && imdb >= 8.0) {
    parts.push(`Avaliação de referência pelo público e cinéfilos (IMDb ${imdb.toFixed(1)}).`);
  }

  if (matchedKeywords.length > 0) {
    parts.push(`Eixos presentes: ${matchedKeywords.slice(0, 3).join(', ')}.`);
  }

  return parts.join(' ');
}

function buildDialogueNote(main: DiscoverItem, companion: DiscoverItem): string {
  const mainYear = main.year ?? 0;
  const compYear = companion.year ?? 0;
  const yearGap = mainYear && compYear ? Math.abs(mainYear - compYear) : 0;

  if (yearGap >= 12) {
    return `Diálogo entre épocas (${Math.min(mainYear, compYear)} × ${Math.max(mainYear, compYear)}): coloca em conversa duas gerações sob a mesma chave temática e visual.`;
  }
  const sharedGenre = (main.genres ?? []).find((g) => (companion.genres ?? []).includes(g));
  if (sharedGenre) {
    return `Contraste formal dentro de ${sharedGenre}: duas abordagens distintas de mise-en-scène e ritmo para uma sessão dupla coerente.`;
  }
  return 'Pareamento curatorial por contraste de tom e afinidade estética — pensado como programa duplo de cinemateca.';
}

export function buildCuratorProgram(
  pool: DiscoverItem[],
  opts: {
    query: string;
    criterionId: string | null;
    scope: CuratorScope;
    mediaType: CuratorMediaFilter;
  },
): CuratorProgram {
  const criterion = CURATOR_CRITERIA.find((c) => c.id === opts.criterionId) ?? null;
  const trimmed = opts.query.trim();
  const baseTerms = norm(trimmed)
    .split(/[^a-z0-9]+/)
    .filter((t) => t.length >= 2);
  const expandedTerms = new Set<string>(baseTerms);
  for (const t of baseTerms) {
    for (const extra of CINEPHILE_SYNONYMS[t] ?? []) expandedTerms.add(norm(extra));
  }
  const queryTerms = Array.from(expandedTerms);

  const entries: CuratorEntry[] = [];

  for (const item of pool) {
    const owned = Boolean(item.in_library || item.in_plex);
    if (opts.scope === 'plex' && !owned) continue;
    if (opts.scope === 'discover' && owned) continue;
    if (opts.mediaType === 'movie' && item.media_type !== 'movie') continue;
    if (opts.mediaType === 'show' && item.media_type !== 'show') continue;

    const imdb = getImdb(item);
    const rt = getRt(item);

    if (criterion) {
      if (criterion.maxYear != null && (!item.year || item.year > criterion.maxYear)) continue;
      if (criterion.minYear != null && (!item.year || item.year < criterion.minYear)) continue;
      if (criterion.minImdb != null || criterion.minRt != null) {
        const passesImdb = criterion.minImdb != null && imdb != null && imdb >= criterion.minImdb;
        const passesRt = criterion.minRt != null && rt != null && rt >= criterion.minRt;
        if (!passesImdb && !passesRt) continue;
      }
      if (criterion.antiHype && item.rank != null && item.rank <= 5) continue;
    }

    const haystack = norm(
      [
        item.title,
        item.original_title ?? '',
        item.summary ?? '',
        (item.genres ?? []).join(' '),
        item.reason ?? '',
      ].join(' '),
    );

    let score = 0;
    const matchedKeywords: string[] = [];

    if (criterion && criterion.keywords.length > 0) {
      for (const kw of criterion.keywords) {
        if (haystack.includes(norm(kw))) {
          score += 18;
          if (!matchedKeywords.includes(kw)) matchedKeywords.push(kw);
        }
      }
      if (score === 0 && queryTerms.length === 0) continue;
    }

    if (queryTerms.length > 0) {
      let hits = 0;
      for (const term of queryTerms) {
        if (haystack.includes(term)) {
          hits += 1;
          score += 24;
          if (!matchedKeywords.includes(term)) matchedKeywords.push(term);
        }
      }
      if (hits === 0) continue;
    }

    // Cinephile & critic weighting (favors critical acclaim & non-empty editorial richness)
    if (rt != null) score += (rt / 100) * 26;
    if (imdb != null) score += imdb * 3.2;
    if (item.summary && item.summary.length > 40) score += 6;
    if (item.art_url) score += 4;
    if (criterion?.antiHype && !item.hype) score += 10;

    const tags: string[] = [];
    if (rt != null && rt >= 85) tags.push(`RT ${rt}%`);
    if (imdb != null && imdb >= 7.8) tags.push(`IMDb ${imdb.toFixed(1)}`);
    if (owned) tags.push('No seu Plex');
    if (item.genres?.[0]) tags.push(item.genres[0]);

    entries.push({
      item,
      score,
      curatorNote: buildCuratorNote(item, criterion, matchedKeywords),
      tags: tags.slice(0, 3),
    });
  }

  entries.sort((a, b) => b.score - a.score);

  const featured = entries[0] ?? null;

  // Pick a thoughtful Double Feature companion (preferring contrasting year or complementary tone)
  let doubleFeature: DoubleFeature | null = null;
  if (featured && entries.length >= 2) {
    const candidates = entries.slice(1, 8);
    const companion =
      candidates.find(
        (c) =>
          c.item.year != null &&
          featured.item.year != null &&
          Math.abs(c.item.year - featured.item.year) >= 8,
      ) ??
      candidates[0] ??
      null;
    if (companion) {
      doubleFeature = {
        companion,
        dialogueNote: buildDialogueNote(featured.item, companion.item),
      };
    }
  }

  const selection = entries
    .filter(
      (e) =>
        e.item !== featured?.item &&
        e.item !== doubleFeature?.companion.item,
    )
    .slice(0, 18);

  const title = trimmed
    ? `Mostra: “${trimmed}”`
    : criterion
      ? criterion.label
      : 'Programa da Noite · Olhar Cinéfilo';

  const thesis = trimmed
    ? 'Recorte curatorial por linguagem visual, ritmo, temática e consenso crítico.'
    : criterion
      ? criterion.thesis
      : 'Curadoria orientada por mise-en-scène, ritmo fílmico, consenso crítico e diálogo entre obras — além da popularidade do momento.';

  return {
    title,
    thesis,
    featured,
    doubleFeature,
    selection,
    totalMatched: entries.length,
  };
}

export function mergeCuratorCatalog(sources: DiscoverItem[][]): DiscoverItem[] {
  const seen = new Map<string, DiscoverItem>();
  for (const list of sources) {
    for (const item of list) {
      if (!item?.title) continue;
      const key = `${norm(item.title)}::${item.year ?? ''}`;
      const existing = seen.get(key);
      if (!existing) {
        seen.set(key, item);
      } else {
        // Merge Plex ownership and richer metadata/art
        seen.set(key, {
          ...existing,
          in_library: Boolean(existing.in_library || item.in_library),
          in_plex: Boolean(existing.in_plex || item.in_plex),
          summary: existing.summary || item.summary,
          art_url: existing.art_url || item.art_url,
          poster_url: existing.poster_url || item.poster_url,
          ratings: {
            imdb: existing.ratings?.imdb ?? item.ratings?.imdb,
            rt_critic: existing.ratings?.rt_critic ?? item.ratings?.rt_critic,
            rt_audience: existing.ratings?.rt_audience ?? item.ratings?.rt_audience,
            tmdb: existing.ratings?.tmdb ?? item.ratings?.tmdb,
          },
          genres: existing.genres?.length ? existing.genres : item.genres,
        });
      }
    }
  }
  return Array.from(seen.values());
}
