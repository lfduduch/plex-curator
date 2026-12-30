import { useEffect, useState } from 'react';
import { cn } from './utils/cn';
import { getHomeFeed, getStatus, rediscoverPlex } from './api/client';
import type { AppStatusResponse, DiscoverItem, HomeFeedResponse } from './types/curator';
import { CinephileCuradoriaView } from './components/CinephileCuradoriaView';
import {
  DownloadsDrawer,
  type NextEpisodesPromptState,
  type PendingDownloadNotice,
} from './components/DownloadsDrawer';
import { ExploreView, type ExploreCollection } from './components/ExploreView';
import { HomeView } from './components/HomeView';
import {
  BellIcon,
  CompassIcon,
  DownloadIcon,
  FilmIcon,
  HomeIcon,
  SearchIcon,
  SettingsIcon,
  SparklesIcon,
} from './components/Icons';
import { InboxView } from './components/InboxView';
import { OnboardingModal } from './components/OnboardingModal';
import { PlexLibraryView } from './components/PlexLibraryView';
import { RichDetailDrawer } from './components/RichDetailDrawer';
import { SettingsView } from './components/SettingsView';
import { SpotlightSearch } from './components/SpotlightSearch';
import { ToastViewport, toast } from './components/Toast';

type NavTab = 'home' | 'explore' | 'curadoria' | 'library' | 'inbox' | 'settings';

export function App() {
  const [tab, setTab] = useState<NavTab>('home');
  const [scrolled, setScrolled] = useState(false);
  const [status, setStatus] = useState<AppStatusResponse | null>(null);
  const [home, setHome] = useState<HomeFeedResponse | null>(null);
  const [homeLoading, setHomeLoading] = useState(true);
  const [homeError, setHomeError] = useState<string | null>(null);

  const [exploreCollection, setExploreCollection] = useState<ExploreCollection>('recommended');
  const [exploreGenre, setExploreGenre] = useState('');

  const [selectedItem, setSelectedItem] = useState<DiscoverItem | null>(null);
  const [downloadsOpen, setDownloadsOpen] = useState(false);
  const [pendingDownload, setPendingDownload] = useState<PendingDownloadNotice | null>(null);
  const [nextEpisodesPrompt, setNextEpisodesPrompt] = useState<NextEpisodesPromptState | null>(null);
  const [downloadsRefreshSignal, setDownloadsRefreshSignal] = useState(0);
  const [spotlightOpen, setSpotlightOpen] = useState(false);
  const [onboardingOpen, setOnboardingOpen] = useState(false);

  async function loadStatus() {
    try {
      const s = await getStatus();
      setStatus(s);
      if (!s.onboarding_completed) {
        setOnboardingOpen(true);
      }
    } catch {
      // silent
    }
  }

  async function loadHome(refresh = false) {
    setHomeLoading(true);
    setHomeError(null);
    try {
      const data = await getHomeFeed(refresh);
      setHome(data);
    } catch (err) {
      setHomeError(err instanceof Error ? err.message : 'Erro ao carregar página inicial');
    } finally {
      setHomeLoading(false);
    }
  }

  useEffect(() => {
    void loadStatus();
    void loadHome();
  }, []);

  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [tab]);

  useEffect(() => {
    function onScroll() {
      setScrolled(window.scrollY > 24);
    }
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  // Global Ctrl+K / ⌘K shortcut (zero animation on open/close)
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setSpotlightOpen((prev) => !prev);
      }
    }
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  async function handleReconnectPlex() {
    try {
      await rediscoverPlex();
      await Promise.all([loadStatus(), loadHome(true)]);
      toast.success('Plex reconectado com sucesso');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Não foi possível reconectar ao Plex');
    }
  }

  function handleJumpExplore(opts: { collection?: ExploreCollection; genre?: string }) {
    if (opts.collection) setExploreCollection(opts.collection);
    setExploreGenre(opts.genre ?? '');
    setTab('explore');
  }

  const activeJobs = status?.active_jobs ?? 0;
  const pendingCleanup = status?.pending_cleanup_count ?? 0;
  const isHeroOverlay = tab === 'home' && !scrolled;

  const primaryNav: { id: NavTab; label: string; icon: typeof HomeIcon }[] = [
    { id: 'home', label: 'Home', icon: HomeIcon },
    { id: 'explore', label: 'Explorar', icon: CompassIcon },
    { id: 'curadoria', label: 'Curadoria', icon: SparklesIcon },
    { id: 'library', label: 'Biblioteca', icon: FilmIcon },
  ];

  return (
    <div className="min-h-screen bg-[#09090F] text-[#F4F4F8]">
      <ToastViewport />

      {/* Overlaid Translucent Cinema Topbar (Ref #1 + Ref #2) */}
      <header
        className={cn(
          'fixed inset-x-0 top-0 z-30 transition-[background-color,border-color] duration-200',
          isHeroOverlay
            ? 'border-b border-transparent bg-gradient-to-b from-[#09090F]/85 via-[#09090F]/40 to-transparent'
            : 'border-b border-white/[0.08] bg-[#09090F]/88 backdrop-blur-xl',
        )}
      >
        <div className="mx-auto flex max-w-[1440px] items-center justify-between gap-3 px-5 py-3.5 sm:px-8 lg:px-12">
          {/* Left: Brand + Nav Links (Ref #1 + #2) */}
          <div className="flex items-center gap-6 lg:gap-8">
            <button
              type="button"
              onClick={() => setTab('home')}
              className="focus-ring flex shrink-0 items-center gap-2.5 text-left"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#7454FF] font-display text-xs font-extrabold text-white shadow-[0_0_20px_rgba(116,84,255,0.55)]">
                ▶
              </span>
              <span className="font-display text-sm font-extrabold tracking-tight text-white">
                Plex<span className="text-[#A78BFA]">Curator</span>
              </span>
            </button>

            <nav aria-label="Navegação principal" className="hidden items-center gap-1.5 md:flex">
              {primaryNav.map(({ id, label }) => {
                const active = tab === id;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setTab(id)}
                    className={cn(
                      'pressable focus-ring rounded-full px-4 py-1.5 text-xs font-semibold',
                      active
                        ? 'bg-[#7454FF] text-white shadow-[0_4px_18px_-4px_rgba(116,84,255,0.8)]'
                        : 'text-white/75 hover:bg-white/[0.07] hover:text-white',
                    )}
                  >
                    {label}
                  </button>
                );
              })}
            </nav>
          </div>

          {/* Right: Search pill, Downloads pill, Bell icon, Settings gear (Ref #1 + #2) */}
          <div className="flex items-center gap-1.5 sm:gap-2">
            <button
              type="button"
              onClick={() => setSpotlightOpen(true)}
              aria-label="Pesquisar filmes, séries e seu Plex"
              className="pressable focus-ring inline-flex items-center gap-2 rounded-full border border-white/[0.12] bg-white/[0.06] px-3 py-1.5 text-xs text-white/85 backdrop-blur-md hover:border-white/25 hover:bg-white/[0.1] hover:text-white"
            >
              <SearchIcon className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Pesquisar</span>
              <kbd className="hidden rounded bg-black/35 px-1.5 py-0.5 font-mono-tech text-[10px] text-white/60 lg:inline">
                Ctrl K
              </kbd>
            </button>

            <button
              type="button"
              onClick={() => setDownloadsOpen(true)}
              aria-label="Abrir fila de downloads"
              className="pressable focus-ring inline-flex items-center gap-1.5 rounded-full border border-white/[0.12] bg-white/[0.06] px-3 py-1.5 text-xs text-white/85 backdrop-blur-md hover:border-white/25 hover:bg-white/[0.1] hover:text-white"
            >
              {activeJobs > 0 && <span className="h-1.5 w-1.5 rounded-full bg-[#8A6EFF]" />}
              <DownloadIcon className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Downloads</span>
              {activeJobs > 0 && (
                <span className="font-mono-tech text-[10px] text-[#C4B5FD]">{activeJobs}</span>
              )}
            </button>

            <button
              type="button"
              onClick={() => setTab('inbox')}
              aria-label="Notificações e Limpeza"
              title="Notificações e Limpeza"
              className={cn(
                'pressable focus-ring relative flex h-8 w-8 items-center justify-center rounded-full border backdrop-blur-md',
                tab === 'inbox'
                  ? 'border-[#7454FF] bg-[#7454FF]/25 text-white'
                  : 'border-white/[0.12] bg-white/[0.06] text-white/80 hover:border-white/25 hover:text-white',
              )}
            >
              <BellIcon className="h-3.5 w-3.5" />
              {pendingCleanup > 0 && (
                <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-[#7454FF] px-1 font-mono-tech text-[9px] font-bold text-white">
                  {pendingCleanup > 99 ? '99+' : pendingCleanup}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={() => setTab('settings')}
              aria-label="Ajustes"
              title="Ajustes"
              className={cn(
                'pressable focus-ring flex h-8 w-8 items-center justify-center rounded-full border backdrop-blur-md',
                tab === 'settings'
                  ? 'border-[#7454FF] bg-[#7454FF]/25 text-white'
                  : 'border-white/[0.12] bg-white/[0.06] text-white/80 hover:border-white/25 hover:text-white',
              )}
            >
              <SettingsIcon className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Mobile Segmented Navigation */}
        <nav
          aria-label="Navegação mobile"
          className="grid grid-cols-4 border-t border-white/[0.06] bg-[#09090F]/85 px-2 py-1.5 backdrop-blur-lg md:hidden"
        >
          {primaryNav.map(({ id, label, icon: Icon }) => {
            const active = tab === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => setTab(id)}
                className={cn(
                  'pressable focus-ring inline-flex items-center justify-center gap-1.5 rounded-full py-1.5 text-xs font-semibold',
                  active ? 'bg-[#7454FF] text-white' : 'text-[#A4A6BC]',
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
              </button>
            );
          })}
        </nav>
      </header>

      {/* Main Content */}
      <main>
        {tab === 'home' && (
          <HomeView
            home={home}
            loading={homeLoading}
            error={homeError}
            onSelectItem={setSelectedItem}
            onJumpExplore={handleJumpExplore}
            onOpenLibrary={() => setTab('library')}
            onOpenSettings={() => setTab('settings')}
            onReconnectPlex={() => void handleReconnectPlex()}
          />
        )}

        {tab !== 'home' && (
          <div className="mx-auto max-w-[1440px] px-5 pb-20 pt-28 sm:px-8 md:pt-24 lg:px-12">
            {tab === 'explore' && (
              <ExploreView
                availableGenres={home?.available_genres ?? []}
                tasteProfile={home?.taste_profile}
                collection={exploreCollection}
                genre={exploreGenre}
                onCollectionChange={setExploreCollection}
                onGenreChange={setExploreGenre}
                onSelectItem={setSelectedItem}
              />
            )}

            {tab === 'curadoria' && (
              <CinephileCuradoriaView home={home} onSelectItem={setSelectedItem} />
            )}

            {tab === 'library' && <PlexLibraryView onSelectItem={setSelectedItem} />}

            {tab === 'inbox' && <InboxView />}

            {tab === 'settings' && (
              <SettingsView
                status={status}
                onRefreshStatus={() => void loadStatus()}
                onOpenOnboarding={() => setOnboardingOpen(true)}
              />
            )}
          </div>
        )}
      </main>

      {/* Full-Page Detail Overlay (Ref #2 HBO Max + Ref #3 Rewind) */}
      <RichDetailDrawer
        item={selectedItem}
        onClose={() => setSelectedItem(null)}
        onSelectSimilar={(next) => setSelectedItem(next)}
        onDownloadStarting={(notice) => {
          setPendingDownload(notice);
          setNextEpisodesPrompt(null);
          setDownloadsOpen(true);
        }}
        onDownloadFinished={({ startedCount, nextEpisodesPrompt: offer }) => {
          setPendingDownload(null);
          if (startedCount > 0) {
            void loadStatus();
            setDownloadsRefreshSignal((n) => n + 1);
            setDownloadsOpen(true);
          }
          setNextEpisodesPrompt(offer ?? null);
        }}
      />

      {/* First-Run Installation & Quality Standard Setup Modal */}
      <OnboardingModal
        open={onboardingOpen}
        canDismiss={Boolean(status?.onboarding_completed)}
        onClose={() => setOnboardingOpen(false)}
        onCompleted={() => {
          setOnboardingOpen(false);
          void loadStatus();
          void loadHome(true);
        }}
      />

      {/* Live Downloads Drawer */}
      <DownloadsDrawer
        open={downloadsOpen}
        onClose={() => setDownloadsOpen(false)}
        pendingDownload={pendingDownload}
        nextEpisodesPrompt={nextEpisodesPrompt}
        refreshSignal={downloadsRefreshSignal}
        onDismissNextEpisodes={() => setNextEpisodesPrompt(null)}
        onNextEpisodesQueued={() => {
          void loadStatus();
          setDownloadsRefreshSignal((n) => n + 1);
        }}
      />

      {/* Instant Spotlight Search (Ctrl+K) */}
      <SpotlightSearch
        open={spotlightOpen}
        onClose={() => setSpotlightOpen(false)}
        onSelectItem={setSelectedItem}
      />
    </div>
  );
}
