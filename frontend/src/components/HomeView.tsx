import type { DiscoverItem, HomeFeedResponse } from '../types/curator';
import { ContinueWatchingCard, DiscoverPosterCard } from './DiscoverPosterCard';
import { HeroCarousel } from './HeroCarousel';
import { MediaRail } from './MediaRail';

interface HomeViewProps {
  home: HomeFeedResponse | null;
  loading: boolean;
  error: string | null;
  onSelectItem: (item: DiscoverItem) => void;
  onJumpExplore: (opts: { collection?: 'recommended' | 'trending' | 'must_watch'; genre?: string }) => void;
  onOpenLibrary: () => void;
  onOpenSettings: () => void;
  onReconnectPlex: () => void;
}

export function HomeView({
  home,
  loading,
  error,
  onSelectItem,
  onJumpExplore,
  onOpenLibrary,
  onOpenSettings,
  onReconnectPlex,
}: HomeViewProps) {
  if (loading && !home) {
    return (
      <div className="space-y-10">
        <div className="h-[560px] w-full bg-white/[0.03]" />
        <div className="mx-auto max-w-[1440px] space-y-4 px-5 sm:px-8 lg:px-12">
          <div className="h-6 w-56 rounded bg-white/[0.05]" />
          <div className="flex gap-4 overflow-hidden">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="w-[174px] shrink-0 space-y-2.5">
                <div className="aspect-[2/3] w-full rounded-lg bg-white/[0.04]" />
                <div className="h-3.5 w-3/4 rounded bg-white/[0.05]" />
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (!home) {
    return (
      <div className="mx-auto max-w-[1440px] px-5 pt-28 sm:px-8 lg:px-12">
        <section className="rounded-2xl border border-white/[0.08] bg-[#12121D] px-6 py-16 text-center">
          <p className="font-mono-tech text-[11px] uppercase tracking-[0.2em] text-[#A78BFA]">
            Plex Curator
          </p>
          <h1 className="mt-2 font-display text-3xl font-bold text-white">
            Conecte seu Plex para carregar o catálogo personalizado
          </h1>
          <p className="mx-auto mt-2 max-w-md text-sm text-[#A4A6BC]">
            {error ??
              'Configure o Plex Media Server em Ajustes para liberar o Top 10 Brasil & Mundo, próximos lançamentos e recomendações pelo seu gosto.'}
          </p>
          <button
            type="button"
            onClick={onOpenSettings}
            className="pressable focus-ring mt-6 rounded-full bg-[#7454FF] px-6 py-2.5 text-xs font-semibold text-white hover:bg-[#8A6EFF]"
          >
            Abrir Ajustes do Plex
          </button>
        </section>
      </div>
    );
  }

  const heroSlides =
    home.hero_slides?.length > 0 ? home.hero_slides : home.recent_acclaimed ?? [];
  const trending =
    home.trending_now?.length > 0 ? home.trending_now : home.recent_acclaimed ?? [];
  const top10Movies = home.top_10_movies ?? [];
  const top10Shows = home.top_10_shows ?? [];
  const comingSoon = home.coming_soon ?? [];
  const continueWatching = home.continue_and_recent ?? [];
  const recommended = home.explore_initial ?? [];
  const genreLanes = (home.genre_lanes ?? []).filter((l) => l.items && l.items.length > 0);
  const topGenres = home.taste_profile?.top_genres ?? [];

  return (
    <div className="pb-20">
      {/* Full-Bleed Top Hero Banner (Ref #1 + Ref #2) */}
      {heroSlides.length > 0 && <HeroCarousel slides={heroSlides} onSelect={onSelectItem} />}

      <div className="relative z-20 mx-auto -mt-8 max-w-[1440px] space-y-11 px-5 sm:-mt-10 sm:px-8 lg:px-12">
        {/* Offline Plex Alert */}
        {home.plex_server_offline && (
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[#7454FF]/40 bg-[#151226]/95 px-5 py-3.5 text-xs text-[#E4DEFF] backdrop-blur-md">
            <div>
              <p className="font-semibold">Servidor Plex Media Server offline ou inacessível</p>
              <p className="mt-0.5 text-[#A4A6BC]">
                Você pode navegar normalmente pelo catálogo, mas abra o Plex no PC para sincronizar
                sua biblioteca.
              </p>
            </div>
            <button
              type="button"
              onClick={onReconnectPlex}
              className="pressable focus-ring rounded-full bg-[#7454FF] px-4 py-2 font-semibold text-white"
            >
              Reconectar Plex
            </button>
          </div>
        )}

        {/* 1. Compact 1-row Continuar Assistindo (Ref #1) */}
        {continueWatching.length > 0 && (
          <MediaRail
            title="Continuar Assistindo"
            ctaLabel="Minha Biblioteca →"
            onCtaClick={onOpenLibrary}
          >
            {continueWatching.map((item, idx) => (
              <ContinueWatchingCard
                key={item.rating_key ?? item.title + idx}
                item={item}
                onSelect={onSelectItem}
              />
            ))}
          </MediaRail>
        )}

        {/* 2. Em Alta no Brasil & no Mundo (Ref #1 + #4) */}
        {trending.length > 0 && (
          <MediaRail
            eyebrow="Populares do Momento"
            title="Em Alta no Brasil & no Mundo"
            subtitle="Títulos ganhando mais tração nas plataformas de streaming agora."
            ctaLabel="Ver tudo em alta →"
            onCtaClick={() => onJumpExplore({ collection: 'trending' })}
          >
            {trending.map((item, idx) => (
              <DiscoverPosterCard
                key={item.rating_key ?? item.title + idx}
                item={item}
                onSelect={onSelectItem}
              />
            ))}
          </MediaRail>
        )}

        {/* 3. Recomendado para o seu gosto */}
        {recommended.length > 0 && (
          <MediaRail
            eyebrow="Baseado no seu Perfil Plex"
            title="Recomendado para Você"
            subtitle={
              topGenres.length > 0
                ? `Calibrado pelos seus gêneros favoritos: ${topGenres
                    .slice(0, 4)
                    .map((g) => g.label)
                    .join(', ')}.`
                : 'Seleção personalizada com base no que você assiste no Plex.'
            }
            ctaLabel="Explorar Para Você →"
            onCtaClick={() => onJumpExplore({ collection: 'recommended' })}
          >
            {recommended.slice(0, 14).map((item, idx) => (
              <DiscoverPosterCard
                key={item.rating_key ?? item.title + idx}
                item={item}
                onSelect={onSelectItem}
              />
            ))}
          </MediaRail>
        )}

        {/* 4. Top 10 Filmes — Brasil & Mundo (Ref #4) */}
        {top10Movies.length > 0 && (
          <MediaRail
            eyebrow="Ranking"
            title="Top 10 Filmes — Brasil & Mundo"
            subtitle="Os filmes mais populares agora no Brasil e no mundo com notas IMDb e Rotten Tomatoes."
          >
            {top10Movies.slice(0, 10).map((item, idx) => (
              <DiscoverPosterCard
                key={item.rating_key ?? item.title + idx}
                item={item}
                rank={idx + 1}
                onSelect={onSelectItem}
              />
            ))}
          </MediaRail>
        )}

        {/* 5. Top 10 Séries — Brasil & Mundo (Ref #4) */}
        {top10Shows.length > 0 && (
          <MediaRail
            eyebrow="Ranking"
            title="Top 10 Séries — Brasil & Mundo"
            subtitle="As séries mais assistidas e comentadas agora no Brasil e no mundo."
          >
            {top10Shows.slice(0, 10).map((item, idx) => (
              <DiscoverPosterCard
                key={item.rating_key ?? item.title + idx}
                item={item}
                rank={idx + 1}
                onSelect={onSelectItem}
              />
            ))}
          </MediaRail>
        )}

        {/* 6. Em Breve — Próximas Semanas */}
        {comingSoon.length > 0 && (
          <MediaRail
            eyebrow="Próximos Lançamentos"
            title="Em Breve — Próximas Semanas"
            subtitle="Principais estreias nos cinemas, VOD e novas temporadas com data marcada."
          >
            {comingSoon.map((item, idx) => (
              <DiscoverPosterCard
                key={item.rating_key ?? item.title + idx}
                item={item}
                onSelect={onSelectItem}
              />
            ))}
          </MediaRail>
        )}

        {/* 7. Gêneros Principais (Ref #4) */}
        {genreLanes.length > 0 && (
          <div className="space-y-11 border-t border-white/[0.07] pt-10">
            {genreLanes.map((lane) => (
              <MediaRail
                key={lane.slug}
                eyebrow="Gêneros Principais"
                title={lane.title}
                ctaLabel={`Explorar ${lane.title} →`}
                onCtaClick={() => onJumpExplore({ genre: lane.slug })}
              >
                {lane.items.map((item, idx) => (
                  <DiscoverPosterCard
                    key={item.rating_key ?? item.title + idx}
                    item={item}
                    onSelect={onSelectItem}
                  />
                ))}
              </MediaRail>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
