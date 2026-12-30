/* ==========================================================================
   Plex Curator — Obsidian-Violet UI Controller (v3)
   Clean, fast, secure frontend wired to FastAPI + libtorrent backend.
   ========================================================================== */

const DEFAULT_GENRES = [
  { slug: "action", label: "Ação" },
  { slug: "adventure", label: "Aventura" },
  { slug: "animation", label: "Animação" },
  { slug: "comedy", label: "Comédia" },
  { slug: "crime", label: "Crime" },
  { slug: "documentary", label: "Documentário" },
  { slug: "drama", label: "Drama" },
  { slug: "family", label: "Família" },
  { slug: "sci-fi-and-fantasy", label: "Ficção & Fantasia" },
  { slug: "horror", label: "Terror" },
  { slug: "mystery", label: "Mistério" },
  { slug: "romance", label: "Romance" },
  { slug: "thriller", label: "Suspense" },
  { slug: "war", label: "Guerra" },
  { slug: "western", label: "Faroeste" },
];

const state = {
  tab: "home",
  config: null,
  status: null,
  home: null,
  heroSlides: [],
  heroIndex: 0,
  heroTimer: null,
  heroPaused: false,
  heroManualPause: false,
  // Explorar filters & infinite scroll
  exploreFilter: "all",
  exploreCollection: "recommended",
  exploreGenre: "",
  exploreSort: "recommended",
  exploreMinRating: 0.0,
  exploreItems: [],
  exploreSeen: new Set(),
  explorePage: 0,
  exploreHasMore: true,
  exploreLoading: false,
  exploreRequestSeq: 0,
  // Library, Inbox, Downloads
  shows: [],
  storage: null,
  libraryFilter: "all",
  libraryQuery: "",
  inbox: null,
  jobs: [],
  disks: [],
  cards: {},
  cardSeq: 0,
  libItems: {},
  detailItem: null,
  spotlightQuery: "",
  spotlightData: null,
  spotlightFilter: "all",
  drawerOpen: false,
  downloadsLoading: false,
  oauthTimer: null,
};

// === Core Helpers ===
function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function toast(msg, type = "ok") {
  const box = document.getElementById("toast-container");
  if (!box) return;
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transition = "opacity 0.25s";
    setTimeout(() => el.remove(), 260);
  }, 4200);
}

function getCsrfToken() {
  const meta = document.querySelector('meta[name="pc-csrf"]');
  if (meta && meta.content) return meta.content;
  const match = document.cookie.match(/(?:^|;\s*)pc_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

async function api(url, opts = {}) {
  const csrf = getCsrfToken();
  const headers = {
    "Content-Type": "application/json",
    ...(csrf ? { "X-PC-Token": csrf } : {}),
    ...(opts.headers || {}),
  };
  const res = await fetch(url, {
    ...opts,
    headers,
    credentials: "same-origin",
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const det = data.detail;
    if (res.status === 409 && det && typeof det === "object" && det.code === "VPN_REQUIRED") {
      const err = new Error(det.message || "Nenhuma VPN ativa detectada neste computador.");
      err.code = "VPN_REQUIRED";
      throw err;
    }
    const msg = typeof det === "string" ? det : det?.message || `Erro HTTP ${res.status}`;
    throw new Error(msg);
  }
  return data;
}

let _vpnConfirmResolve = null;

function askDownloadWithoutVpn(customMessage = null) {
  const modal = document.getElementById("vpn-confirm-modal");
  const msgEl = document.getElementById("vpn-modal-msg");
  msgEl.textContent =
    customMessage ||
    "Nenhuma VPN ativa foi detectada neste computador. Deseja fazer este download mesmo assim sem VPN?";
  modal.classList.remove("hidden");
  return new Promise((resolve) => {
    _vpnConfirmResolve = resolve;
  });
}

function closeVpnConfirm(answer) {
  const modal = document.getElementById("vpn-confirm-modal");
  if (modal) modal.classList.add("hidden");
  if (_vpnConfirmResolve) {
    const fn = _vpnConfirmResolve;
    _vpnConfirmResolve = null;
    fn(Boolean(answer));
  }
}

let _nextEpisodesResolve = null;

function askQueueNextEpisodes(title, ep1Label, nextEpisodes) {
  const modal = document.getElementById("next-episodes-modal");
  if (!modal) return Promise.resolve(false);
  const labels = (nextEpisodes || []).map((e) => e.label).join(" e ");
  const titleEl = document.getElementById("next-ep-modal-title");
  const msgEl = document.getElementById("next-ep-modal-msg");
  const yesBtn = document.getElementById("btn-next-ep-yes");
  if (titleEl) titleEl.textContent = `📺 ${title} (${ep1Label}) iniciado!`;
  if (msgEl) {
    msgEl.textContent = `O primeiro episódio já está baixando com prioridade máxima. Quer já deixar baixando os outros ${nextEpisodes.length} episódios (${labels})?`;
  }
  if (yesBtn) yesBtn.textContent = `⬇ Sim, baixar ${labels}`;
  modal.classList.remove("hidden");
  return new Promise((resolve) => {
    _nextEpisodesResolve = resolve;
  });
}

function closeNextEpisodesModal(answer) {
  const modal = document.getElementById("next-episodes-modal");
  if (modal) modal.classList.add("hidden");
  if (_nextEpisodesResolve) {
    const fn = _nextEpisodesResolve;
    _nextEpisodesResolve = null;
    fn(Boolean(answer));
  }
}

function formatEta(seconds) {
  if (seconds == null || seconds <= 0) return "";
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}min`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

function normTitle(val) {
  return String(val || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]/g, "");
}

function plexImgUrl(thumbPath) {
  if (!thumbPath) return "";
  const s = String(thumbPath).trim();
  if (s.startsWith("http://") || s.startsWith("https://") || s.startsWith("/api/plex/image?")) {
    return s;
  }
  if (s.startsWith("/library/") || s.startsWith("/photo/")) {
    return `/api/plex/image?path=${encodeURIComponent(s)}`;
  }
  return "";
}

function resolveItemLibraryState(item, forceLocal = false) {
  let inLibrary = Boolean(forceLocal || item?.in_library || item?.in_plex || item?._local);
  let filePath = item?.file_path || null;
  let watched = Boolean(item?.watched);
  let activeJob = null;

  const targetKeys = new Set(
    [normTitle(item?.title), normTitle(item?.original_title)].filter(Boolean)
  );
  const mType = item?.media_type || null;

  const matchesTitle = (candTitle, candOrig, candType) => {
    if (mType && candType && mType !== candType) return false;
    const n1 = normTitle(candTitle);
    const n2 = normTitle(candOrig);
    return (n1 && targetKeys.has(n1)) || (n2 && targetKeys.has(n2));
  };

  if (targetKeys.size) {
    const st = state.storage;
    if (st) {
      if (!mType || mType === "movie") {
        const mv = (st.movies || []).find((m) => matchesTitle(m.title, m.original_title, "movie"));
        if (mv) {
          inLibrary = true;
          if (mv.watched) watched = true;
          if (!filePath && mv.files && mv.files[0]?.path) filePath = mv.files[0].path;
        }
      }
      if (!mType || mType === "show") {
        const sh = (st.shows || []).find((s) => matchesTitle(s.title, s.original_title, "show"));
        if (sh) {
          inLibrary = true;
          if (!filePath) {
            const firstFile = sh.seasons?.[0]?.episodes?.[0]?.files?.[0]?.path;
            if (firstFile) filePath = firstFile;
          }
        }
      }
    }

    const ownedSet = state.home?.owned_titles ? new Set(state.home.owned_titles) : null;
    if (ownedSet) {
      for (const k of targetKeys) {
        if (ownedSet.has(k)) {
          inLibrary = true;
          break;
        }
      }
    }

    const homeLocal = [
      ...(state.home?.in_my_plex || []),
      ...(state.home?.continue_and_recent || []),
    ];
    for (const loc of homeLocal) {
      if (matchesTitle(loc.title, loc.original_title, loc.media_type)) {
        inLibrary = true;
        if (loc.watched) watched = true;
        if (!filePath && loc.file_path) filePath = loc.file_path;
        break;
      }
    }

    const activeStatuses = new Set(["queued", "inspecting", "downloading", "organizing", "paused", "paused_vpn"]);
    const nowMs = Date.now();
    for (const j of state.jobs || []) {
      if (!matchesTitle(j.show_title, null, j.media_type)) continue;
      if (activeStatuses.has(j.status) && !activeJob) {
        activeJob = j;
      } else if (j.status === "completed" && !item?.previously_watched) {
        const ts = Date.parse(j.updated_at || j.created_at || "");
        if (!Number.isNaN(ts) && nowMs - ts < 10 * 60 * 1000) {
          inLibrary = true;
          if (!filePath && j.final_path) filePath = j.final_path;
        }
      }
    }
  }

  return { inLibrary, filePath, activeJob, watched };
}

function registerCard(item, opts = {}) {
  const id = `c${++state.cardSeq}`;
  state.cards[id] = opts.local ? { ...item, in_library: true, in_plex: true, _local: true } : item;
  return id;
}

function hdrPill(hdrType) {
  if (hdrType === "HDR10+") return `<span class="pill pill-green">HDR10+ Samsung ★</span>`;
  if (hdrType === "HDR + DoVi") return `<span class="pill pill-green">HDR + DoVi ✓</span>`;
  if (hdrType === "HDR10") return `<span class="pill pill-green">HDR10 ✓</span>`;
  if (hdrType === "HLG") return `<span class="pill pill-blue">HLG</span>`;
  if (hdrType === "DoVi Only") return `<span class="pill pill-red">DoVi Only ✗</span>`;
  return `<span class="pill pill-muted">SDR</span>`;
}

function resPill(res) {
  if (res >= 2160) return `<span class="pill pill-amber">4K 2160p</span>`;
  if (res >= 1080) return `<span class="pill pill-blue">1080p</span>`;
  if (res >= 720) return `<span class="pill pill-muted">720p</span>`;
  return res ? `<span class="pill pill-muted">${res}p</span>` : "";
}

function ratingsHtml(item) {
  const r = item.ratings || {};
  const imdb = r.imdb ?? item.imdb_rating;
  const rtC = r.rt_critic ?? item.rt_critic;
  const rtA = r.rt_audience ?? item.rt_audience;
  const parts = [];
  if (imdb != null) parts.push(`<span class="pill rating-imdb">★ IMDb ${Number(imdb).toFixed(1)}</span>`);
  if (rtC != null) parts.push(`<span class="pill rating-rt">🍅 ${rtC}%</span>`);
  if (rtA != null) parts.push(`<span class="pill pill-blue">🍿 ${rtA}%</span>`);
  return parts.join("");
}

function compactRatingsHtml(item) {
  const r = item.ratings || {};
  const imdb = r.imdb ?? item.imdb_rating;
  const rtC = r.rt_critic ?? item.rt_critic;
  const parts = [];
  if (imdb != null) parts.push(`<span class="star-val">★ ${Number(imdb).toFixed(1)}</span>`);
  if (rtC != null) parts.push(`<span class="rt-val">🍅 ${rtC}%</span>`);
  return parts.join("");
}

function hasActiveJobs() {
  return (state.jobs || []).some((j) =>
    ["queued", "inspecting", "downloading", "paused_vpn", "organizing"].includes(j.status)
  );
}

// === Overlaid Topbar Scroll Handling ===
function syncTopbarAppearance() {
  const nav = document.getElementById("main-topnav");
  if (!nav) return;
  const isHome = state.tab === "home";
  nav.classList.toggle("solid", !isHome);
  nav.classList.toggle("scrolled", window.scrollY > 36);
}
window.addEventListener("scroll", syncTopbarAppearance, { passive: true });

// === Navigation (with full Browser & Mouse Back Button support!) ===
function switchTab(tab, opts = {}) {
  closeDetailModal({ fromPopState: Boolean(opts.fromPopState) });
  const prevTab = state.tab;
  state.tab = tab;

  if (!opts.fromPopState && prevTab !== tab && window.history?.pushState) {
    try {
      window.history.pushState({ pcView: "tab", tab }, "");
    } catch {
      // ignore
    }
  }

  document.querySelectorAll(".nav-link[data-nav]").forEach((b) => {
    b.classList.toggle("active", b.dataset.nav === tab);
  });
  document.getElementById("btn-nav-inbox")?.classList.toggle("active", tab === "inbox");
  document.getElementById("btn-nav-settings")?.classList.toggle("active", tab === "settings");

  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tab}`);
  });
  syncTopbarAppearance();

  if (!opts.skipScrollTop) {
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  if (tab === "home" && !state.home) loadHome(false);
  if (tab === "explore") {
    renderExploreGenreBar();
    renderExploreProfilePills();
    if (!state.exploreItems.length && !opts.skipExploreAuto) {
      resetAndLoadExplore(false);
    }
  }
  if (tab === "library" && !opts.skipAutoLoad) loadLibrary();
  if (tab === "inbox") loadInbox();
  if (tab === "settings") {
    loadConfig();
    loadDisks();
  }
}

async function focusItemInLibrary(item) {
  closeDetailModal();

  state.libraryFilter = "all";
  state.libraryQuery = "";
  const filterInput = document.getElementById("library-filter-input");
  if (filterInput) filterInput.value = "";
  document.querySelectorAll("#library-scope-filter .seg-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.lfilter === "all");
  });

  switchTab("library", { skipScrollTop: true, skipAutoLoad: true });

  if (!state.storage) {
    await loadLibrary(false);
  } else {
    renderLibrary();
  }

  const targetKeys = new Set(
    [normTitle(item?.title), normTitle(item?.original_title)].filter(Boolean)
  );
  const targetRk = String(item?.rating_key || item?.key || "").trim();
  const targetType = item?.media_type === "movie" ? "movie" : item?.media_type === "show" ? "show" : null;

  const findMatchingElement = () => {
    if (targetRk && targetType) {
      const exact = document.querySelector(
        `#library-storage-section .poster-card[data-lib-open="${CSS.escape(`${targetType}_${targetRk}`)}"]`
      );
      if (exact) return exact;
    }
    const cards = [...document.querySelectorAll("#library-storage-section .poster-card[data-lib-open]")];
    for (const card of cards) {
      const libObj = state.libItems[card.dataset.libOpen];
      if (!libObj) continue;
      if (targetType && libObj._kind && libObj._kind !== targetType) continue;
      const n1 = normTitle(libObj.title);
      const n2 = normTitle(libObj.original_title);
      if ((n1 && targetKeys.has(n1)) || (n2 && targetKeys.has(n2))) {
        return card;
      }
    }
    const watchCards = [...document.querySelectorAll("#library-watching-section .card[data-watching-title]")];
    for (const wc of watchCards) {
      if (targetKeys.has(wc.dataset.watchingTitle)) return wc;
    }
    return null;
  };

  let targetEl = findMatchingElement();
  if (!targetEl) {
    await loadLibrary(false);
    targetEl = findMatchingElement();
  }

  document.querySelectorAll(".library-focus-highlight").forEach((el) => {
    el.classList.remove("library-focus-highlight");
  });

  if (targetEl) {
    requestAnimationFrame(() => {
      targetEl.scrollIntoView({ behavior: "smooth", block: "center" });
      targetEl.classList.add("library-focus-highlight");
      setTimeout(() => targetEl.classList.remove("library-focus-highlight"), 4200);
    });
  } else if (item?.title) {
    state.libraryQuery = item.title;
    if (filterInput) filterInput.value = item.title;
    renderLibrary();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
}

// === Global Status & Badges ===
async function loadStatus() {
  try {
    const s = await api("/api/status");
    state.status = s;

    const libBadge = document.getElementById("badge-library");
    const libCount = s.needs_count || 0;
    if (libBadge) {
      libBadge.textContent = libCount;
      libBadge.classList.toggle("zero", libCount === 0);
    }

    const inboxBadge = document.getElementById("badge-inbox");
    const inboxCount = s.pending_cleanup_count || 0;
    if (inboxBadge) {
      inboxBadge.textContent = inboxCount;
      inboxBadge.classList.toggle("zero", inboxCount === 0);
    }

    const inboxBanner = document.getElementById("inbox-alert-banner");
    if (inboxBanner) {
      if (inboxCount > 0) {
        inboxBanner.classList.remove("hidden");
        document.getElementById("inbox-alert-title").textContent =
          `🔔 ${inboxCount} item(ns) assistidos há +2 dias aguardando confirmação`;
        document.getElementById("inbox-alert-desc").textContent =
          "Libere espaço nos seus discos locais com segurança pelo painel de Notificações.";
      } else {
        inboxBanner.classList.add("hidden");
      }
    }

    const upd = s.update_info;
    const updBanner = document.getElementById("update-banner");
    if (upd && upd.update_available && updBanner) {
      updBanner.classList.remove("hidden");
      document.getElementById("update-banner-title").textContent = `🚀 Plex Curator v${upd.latest_version} disponível`;
      document.getElementById("update-banner-desc").textContent = upd.release_notes
        ? upd.release_notes.slice(0, 140)
        : "Nova versão pronta para atualização automática em 1 clique.";
      const link = document.getElementById("update-banner-link");
      if (link && upd.release_url) link.href = upd.release_url;
    }

    const advVer = document.getElementById("adv-version-pill");
    if (advVer && s.version) advVer.textContent = `v${s.version}`;

    const qp = document.getElementById("quick-plex-status");
    if (qp) {
      qp.textContent = s.configured?.plex ? "✓ Conectado" : "Pendente";
      qp.className = `pill ${s.configured?.plex ? "pill-green" : "pill-amber"}`;
    }
    const qe = document.getElementById("quick-engine-status");
    if (qe) {
      if (s.active_engine === "embedded") {
        qe.textContent =
          s.embedded_backend === "libtorrent"
            ? "⚡ Embutido (libtorrent · TCP+uTP)"
            : "⚡ Motor Embutido (aria2)";
      } else {
        qe.textContent = "qBittorrent";
      }
      qe.className = "pill pill-blue";
    }
    const qv = document.getElementById("quick-vpn-status");
    if (qv && s.vpn) {
      if (s.vpn.connected) {
        qv.textContent = `🔒 VPN: ${s.vpn.active_name || "Ativa"}`;
        qv.className = "pill pill-green";
      } else {
        qv.textContent = "⚠ Sem VPN";
        qv.className = s.vpn.require_vpn ? "pill pill-red" : "pill pill-muted";
      }
    }

    if (!s.onboarding_completed && !s.configured?.plex) {
      document.getElementById("onboarding-modal").classList.remove("hidden");
    }
  } catch (e) {
    console.warn("Status error:", e);
  }
}

// ==========================================================================
// TAB 1: HOME (Ref #1 Full-Bleed Hero + Compact CW + Ref #4 Top 10 & Genres)
// ==========================================================================
async function loadHome(forceRefresh = false) {
  const shelvesEl = document.getElementById("home-shelves");
  if (forceRefresh) {
    shelvesEl.innerHTML = `<div class="empty-state">Atualizando catálogo, Top 10 e seu Plex...</div>`;
  }
  try {
    state.home = await api(`/api/home${forceRefresh ? "?refresh=true" : ""}`);
    renderHome();
    renderExploreGenreBar();
    renderExploreProfilePills();
  } catch (e) {
    document.getElementById("home-hero-container").innerHTML = "";
    shelvesEl.innerHTML = `<div class="empty-state">
      <p>${esc(e.message)}</p>
      <button type="button" class="btn btn-primary" style="margin-top:10px;" data-nav="settings">Conectar meu Plex</button>
    </div>`;
  }
}

function renderPosterCard(item, opts = {}) {
  const cardId = registerCard(item, opts);
  const imgUrl = plexImgUrl(item.poster_url || item.thumb_path);
  const lib = resolveItemLibraryState(item, Boolean(opts.local));
  const inPlex = lib.inLibrary;
  const activeJob = lib.activeJob;
  const isUpcoming = Boolean(item.is_upcoming);

  let topRight = "";
  if (isUpcoming && item.season_label) {
    topRight = `<span class="poster-chip amber">${esc(item.season_label)}</span>`;
  } else if (isUpcoming && item.release_channel === "vod") {
    topRight = `<span class="poster-chip green">${esc(item.release_channel_label || "📺 VOD")}</span>`;
  } else if (isUpcoming && item.release_channel === "cinema") {
    topRight = `<span class="poster-chip violet">🎟️ Cinemas</span>`;
  } else if (isUpcoming) {
    topRight = `<span class="poster-chip">Em Breve</span>`;
  } else if (activeJob) {
    topRight = `<span class="poster-chip amber">⬇ ${Math.round(activeJob.progress || 0)}%</span>`;
  } else if (lib.watched) {
    topRight = `<span class="poster-chip green">✓ Visto</span>`;
  } else if (inPlex) {
    topRight = `<span class="poster-chip green">✓ No Plex</span>`;
  } else if (item.hype) {
    topRight = `<span class="poster-chip amber">🔥 Em Alta</span>`;
  }

  const actionButtons = inPlex
    ? `<button type="button" class="btn btn-secondary" data-action="detail" data-card-id="${cardId}">ℹ Detalhes</button>
       ${lib.filePath ? `<button type="button" class="btn btn-primary" data-open-path="${esc(lib.filePath)}">📂 Pasta</button>` : ""}`
    : activeJob
    ? `<button type="button" class="btn btn-primary" data-action="open-downloads" data-card-id="${cardId}">⬇ Baixando (${Math.round(activeJob.progress || 0)}%)</button>
       <button type="button" class="btn btn-secondary" data-action="detail" data-card-id="${cardId}">ℹ Detalhes</button>`
    : isUpcoming
    ? `<button type="button" class="btn btn-secondary" data-action="detail" data-card-id="${cardId}">▶ Trailer &amp; Data</button>`
    : `<button type="button" class="btn btn-primary" data-action="download" data-card-id="${cardId}">⬇ Download</button>
       <button type="button" class="btn btn-secondary" data-action="detail" data-card-id="${cardId}">ℹ Detalhes</button>`;

  const dateRibbon =
    isUpcoming && item.release_date_br
      ? `<div class="poster-date-ribbon">
           <span>📅 ${esc(item.release_date_br)}</span>
           <span class="countdown">${esc(item.countdown_label || "")}</span>
         </div>`
      : "";

  const ratingsLine = compactRatingsHtml(item);

  return `
    <article class="poster-card" data-card-id="${cardId}">
      <div class="poster-media">
        ${
          imgUrl
            ? `<img src="${esc(imgUrl)}" alt="${esc(item.title)}" loading="lazy" />`
            : `<div class="poster-placeholder">${esc(item.title)}</div>`
        }
        <div class="poster-top-badges">
          <span class="poster-chip">${item.media_type === "movie" ? "Filme" : "Série"}</span>
          ${topRight}
        </div>
        ${dateRibbon}
        <div class="poster-hover-cta">${actionButtons}</div>
      </div>
      <div class="poster-info">
        <div class="poster-title" title="${esc(item.title)}">${esc(item.title)}</div>
        <div class="poster-foot">
          <span>${item.year || (item.media_type === "movie" ? "Filme" : "Série")}</span>
          <span class="poster-foot-ratings">${ratingsLine}</span>
        </div>
      </div>
    </article>`;
}

function renderContinueCard(item) {
  const cardId = registerCard(item, { local: true });
  const imgUrl = plexImgUrl(item.art_url || item.poster_url || item.thumb_path);
  const pct = Math.max(8, Math.min(100, Number(item.progress_pct || 0) || (item.watched ? 100 : 18)));
  return `
    <article class="cw-card" data-card-id="${cardId}">
      <div class="cw-thumb">
        ${imgUrl ? `<img src="${esc(imgUrl)}" alt="${esc(item.title)}" loading="lazy" />` : `<div class="poster-placeholder">${esc(item.title)}</div>`}
        <div class="cw-scrim"></div>
        <div class="cw-overlay">
          <div class="cw-title" title="${esc(item.title)}">${esc(item.title)}</div>
          <div class="cw-sub">${esc(item.status_label || (item.watched ? "Assistido" : "Continuar"))}</div>
        </div>
      </div>
      <div class="cw-progress-track"><div class="cw-progress-fill" style="width:${pct}%"></div></div>
    </article>`;
}

function renderTop10Card(item, rank) {
  const cardHtml = renderPosterCard(item);
  return `
    <div class="top10-card">
      <div class="top10-rank">${rank}</div>
      ${cardHtml}
    </div>`;
}

function renderRailSection({ title, sub = "", ctaHtml = "", cardsHtml = "" }) {
  if (!cardsHtml) return "";
  return `
    <section class="shelf-section">
      <div class="shelf-header">
        <div>
          <h2 class="shelf-title">${esc(title)}</h2>
          ${sub ? `<span class="shelf-sub">${esc(sub)}</span>` : ""}
        </div>
        ${ctaHtml}
      </div>
      <div class="rail-wrap">
        <button type="button" class="rail-arrow prev" data-rail-step="-1" aria-label="Rolar para esquerda">‹</button>
        <div class="rail-track">${cardsHtml}</div>
        <button type="button" class="rail-arrow next" data-rail-step="1" aria-label="Rolar para direita">›</button>
      </div>
    </section>`;
}

function renderHeroSlide(index) {
  const slides = state.heroSlides || [];
  const heroBox = document.getElementById("home-hero-container");
  if (!slides.length) {
    heroBox.innerHTML = "";
    return;
  }
  state.heroIndex = ((index % slides.length) + slides.length) % slides.length;
  const hero = slides[state.heroIndex];
  const heroId = registerCard(hero);
  const lib = resolveItemLibraryState(hero);
  const bgUrl = plexImgUrl(hero.art_url || hero.poster_url);
  const usingArt = Boolean(hero.art_url);

  const typeLabel = hero.media_type === "movie" ? "FILME" : "SÉRIE";
  const topGenre = (hero.genres || [])[0] ? ` · ${hero.genres[0].toUpperCase()}` : "";
  const ctaLabel = "⬇ Download";

  const heroPrimaryBtn = lib.inLibrary
    ? lib.filePath
      ? `<button type="button" class="btn btn-gold btn-lg" data-open-path="${esc(lib.filePath)}">📂 Abrir Pasta no Disco</button>`
      : `<button type="button" class="btn btn-gold btn-lg" data-action="open-library" data-card-id="${heroId}">📁 Ver na Biblioteca</button>`
    : lib.activeJob
    ? `<button type="button" class="btn btn-primary btn-lg" data-action="open-downloads" data-card-id="${heroId}">⬇ Baixando (${Math.round(lib.activeJob.progress || 0)}%)</button>`
    : `<button type="button" class="btn btn-gold btn-lg" data-action="download" data-card-id="${heroId}">${ctaLabel}</button>`;

  const dotsHtml = slides
    .map(
      (s, idx) =>
        `<button type="button" class="hero-dot ${idx === state.heroIndex ? "active" : ""}" data-hero-dot="${idx}" title="${esc(s.title)}"></button>`
    )
    .join("");

  heroBox.innerHTML = `
    <div class="hero-fullbleed" id="hero-carousel-box">
      ${bgUrl ? `<div class="hero-backdrop ${usingArt ? "" : "poster-fallback"}" style="background-image:url('${esc(bgUrl)}')"></div>` : ""}
      <div class="hero-vignette-left"></div>
      <div class="hero-vignette-bottom"></div>

      <div class="hero-content-wrap">
        <div class="hero-meta">
          <div class="hero-eyebrow">${esc(typeLabel + topGenre)}${hero.hype ? " · 🔥 EM ALTA" : ""}</div>
          <h1 class="hero-title">${esc(hero.title)}</h1>
          <div class="hero-subline">
            ${hero.year ? `<span>${hero.year}</span>` : ""}
            ${ratingsHtml(hero)}
            ${(hero.genres || []).slice(0, 3).map((g) => `<span class="pill pill-muted">${esc(g)}</span>`).join("")}
            ${lib.inLibrary ? `<span class="pill pill-green">✓ No seu Plex</span>` : ""}
          </div>
          <p class="hero-synopsis">${esc(hero.summary || "Lançamento em alta pronto para baixar em 4K HDR compatível com TV Samsung.")}</p>
          <div class="hero-actions">
            ${heroPrimaryBtn}
            <button type="button" class="btn btn-secondary btn-lg" data-action="detail" data-card-id="${heroId}">▶ Trailer &amp; Detalhes</button>
          </div>
        </div>

        ${
          slides.length > 1
            ? `<div class="hero-controls">
                 <div class="hero-ctrl-btns">
                   <button type="button" class="hero-circle-btn" data-hero-step="-1" title="Banner anterior">‹</button>
                   <button type="button" class="hero-circle-btn" data-hero-toggle="1" title="${state.heroManualPause ? "Retomar rotação" : "Pausar rotação"}">${state.heroManualPause ? "▶" : "❚❚"}</button>
                   <button type="button" class="hero-circle-btn" data-hero-step="1" title="Próximo banner">›</button>
                 </div>
                 <div class="hero-dots-track">${dotsHtml}</div>
               </div>`
            : ""
        }
      </div>
    </div>`;

  const box = document.getElementById("hero-carousel-box");
  if (box) {
    box.addEventListener("mouseenter", () => (state.heroPaused = true));
    box.addEventListener("mouseleave", () => (state.heroPaused = false));
  }
}

function startHeroCarouselTimer() {
  clearInterval(state.heroTimer);
  if ((state.heroSlides || []).length <= 1) return;
  state.heroTimer = setInterval(() => {
    if (document.hidden || state.tab !== "home" || state.heroPaused || state.heroManualPause) return;
    renderHeroSlide(state.heroIndex + 1);
  }, 8000);
}

function renderHome() {
  const data = state.home;
  if (!data) return;

  // Full-bleed Hero slides (top 6 trending/recent titles with widescreen backdrop art)
  state.heroSlides = (data.hero_slides?.length ? data.hero_slides : data.recent_acclaimed || []).slice(0, 6);
  state.heroIndex = 0;
  renderHeroSlide(0);
  startHeroCarouselTimer();

  const sections = [];

  if (data.plex_server_offline) {
    sections.push(`
      <div class="alert-strip" style="margin-bottom:8px;">
        <div>
          <strong>📡 Servidor Plex Media Server offline ou inacessível</strong>
          <div class="muted" style="font-size:12px; margin-top:2px;">
            Você pode navegar normalmente pelo catálogo, mas abra o Plex Media Server no PC e clique em Reconectar para carregar sua biblioteca e baixar.
          </div>
        </div>
        <button type="button" class="btn btn-sm btn-primary" data-rediscover-plex="1">🔄 Reconectar Plex</button>
      </div>`);
  }

  // 1. Compact 1-row "O que você está assistindo" (Ref #1 — 16:9 landscape with thin progress bar)
  const cwItems = data.continue_and_recent || [];
  if (cwItems.length) {
    sections.push(
      renderRailSection({
        title: "O que você está assistindo",
        ctaHtml: `<button type="button" class="shelf-link-btn" data-nav="library">Minha Biblioteca →</button>`,
        cardsHtml: cwItems.map(renderContinueCard).join(""),
      })
    );
  }

  // 2. Populares do Momento (Trending Now Brasil & Mundo — Ref #1 + #4)
  const trending = data.trending_now?.length ? data.trending_now : data.recent_acclaimed || [];
  if (trending.length) {
    sections.push(
      renderRailSection({
        title: "🔥 Em Alta no Brasil & no Mundo",
        sub: "Títulos subindo mais rápido nas plataformas de streaming agora",
        ctaHtml: `<button type="button" class="shelf-link-btn" data-jump-explore-coll="trending">Ver tudo em alta →</button>`,
        cardsHtml: trending.map((it) => renderPosterCard(it)).join(""),
      })
    );
  }

  // 3. Top 10 Filmes — Brasil & Mundo (Ref #4 — iconic giant numbers 1..10!)
  const top10Movies = data.top_10_movies || [];
  if (top10Movies.length) {
    sections.push(
      renderRailSection({
        title: "🏆 Top 10 Filmes — Brasil & Mundo",
        sub: "Os filmes mais populares agora no Brasil e no mundo com notas IMDb & Rotten Tomatoes",
        cardsHtml: top10Movies.slice(0, 10).map((it, idx) => renderTop10Card(it, idx + 1)).join(""),
      })
    );
  }

  // 4. Top 10 Séries — Brasil & Mundo (Ref #4 — iconic giant numbers 1..10!)
  const top10Shows = data.top_10_shows || [];
  if (top10Shows.length) {
    sections.push(
      renderRailSection({
        title: "🏆 Top 10 Séries — Brasil & Mundo",
        sub: "As séries mais assistidas e comentadas agora no Brasil e no mundo",
        cardsHtml: top10Shows.slice(0, 10).map((it, idx) => renderTop10Card(it, idx + 1)).join(""),
      })
    );
  }

  // 5. Em Breve — Próximas Semanas (with Cinema vs VOD badges!)
  const comingSoon = data.coming_soon || [];
  if (comingSoon.length) {
    sections.push(
      renderRailSection({
        title: "📅 Em Breve — Próximas Semanas",
        sub: "Principais estreias nos cinemas, VOD e novas temporadas com data marcada",
        cardsHtml: comingSoon.map((it) => renderPosterCard(it)).join(""),
      })
    );
  }

  // 6. Gêneros Principais (Ref #4 — horizontal genre shelves!)
  const validGenreLanes = (data.genre_lanes || []).filter((l) => l.items?.length);
  if (validGenreLanes.length) {
    sections.push(
      `<div style="margin-bottom:-20px;">
         <div class="hero-eyebrow" style="font-size:11px; opacity:0.85;">EXPLORE POR ESTILO</div>
         <h2 style="margin:4px 0 0; font-size:23px; font-weight:900; letter-spacing:-0.4px;">Gêneros Principais</h2>
       </div>`
    );
    for (const lane of validGenreLanes) {
      sections.push(
        renderRailSection({
          title: lane.title,
          ctaHtml: `<button type="button" class="shelf-link-btn" data-jump-explore-genre="${esc(lane.slug)}">Explorar ${esc(lane.title)} →</button>`,
          cardsHtml: lane.items.map((it) => renderPosterCard(it)).join(""),
        })
      );
    }
  }

  document.getElementById("home-shelves").innerHTML =
    sections.join("") || `<div class="empty-state">Conecte seu Plex nos Ajustes (⚙) para carregar o catálogo personalizado.</div>`;
}

// ==========================================================================
// TAB 2: EXPLORAR (Ref #5 — Rich Filters, Genres, Sort, Star Slider + Infinite Scroll)
// ==========================================================================
function renderExploreGenreBar() {
  const bar = document.getElementById("explore-genre-bar");
  if (!bar) return;
  const genres = state.home?.available_genres?.length ? state.home.available_genres : DEFAULT_GENRES;
  const allBtn = `<button type="button" class="genre-pill ${state.exploreGenre === "" ? "active" : ""}" data-egenre="">Todos os Gêneros</button>`;
  bar.innerHTML =
    allBtn +
    genres
      .map(
        (g) =>
          `<button type="button" class="genre-pill ${state.exploreGenre === g.slug ? "active" : ""}" data-egenre="${esc(g.slug)}">${esc(g.label)}</button>`
      )
      .join("");
}

function renderExploreProfilePills() {
  const profileEl = document.getElementById("explore-profile-pills");
  if (!profileEl) return;
  const tp = state.home?.taste_profile || {};
  const genres = tp.top_genres || [];
  if (state.exploreCollection === "must_watch") {
    profileEl.innerHTML = `<span class="muted" style="font-size:12.5px;">🏆 Seleção dos filmes e séries mais aclamados de todos os tempos (IMDb &amp; Rotten Tomatoes).</span>`;
  } else if (state.exploreCollection === "trending") {
    profileEl.innerHTML = `<span class="muted" style="font-size:12.5px;">🔥 Títulos que estão dominando as listas globais nesta semana.</span>`;
  } else if (genres.length) {
    profileEl.innerHTML =
      `<span class="muted" style="font-size:12.5px;">Personalizado pelo seu Plex (${tp.watched_shows || 0} séries · ${tp.watched_movies || 0} filmes vistos):</span>` +
      genres
        .slice(0, 5)
        .map((g) => `<span class="pill pill-muted">${esc(typeof g === "string" ? g : g.label || g.slug)}</span>`)
        .join("");
  } else {
    profileEl.innerHTML = "";
  }
}

function syncExploreFilterUI() {
  document.querySelectorAll("#explore-collection-tabs .col-tab").forEach((b) => {
    b.classList.toggle("active", b.dataset.ecoll === state.exploreCollection);
  });
  document.querySelectorAll("#explore-type-filter .seg-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.filter === state.exploreFilter);
  });
  document.querySelectorAll("#explore-sort-bar .sort-pill").forEach((b) => {
    b.classList.toggle("active", b.dataset.esort === state.exploreSort);
  });
  renderExploreGenreBar();
  renderExploreProfilePills();
}

async function resetAndLoadExplore(forceRefreshHome = false) {
  if (forceRefreshHome) {
    try {
      state.home = await api("/api/home?refresh=true");
      renderHome();
    } catch {
      // ignore
    }
  }
  state.exploreRequestSeq += 1;
  state.exploreLoading = false;
  state.exploreItems = [];
  state.exploreSeen = new Set();
  state.explorePage = 0;
  state.exploreHasMore = true;
  document.getElementById("explore-grid").innerHTML = "";
  document.getElementById("explore-footer-meta").textContent = "";
  syncExploreFilterUI();
  await loadNextExplorePage();
}

async function loadNextExplorePage() {
  if (state.exploreLoading || !state.exploreHasMore) return;
  state.exploreLoading = true;
  const reqSeq = state.exploreRequestSeq;

  const loader = document.getElementById("explore-loader");
  const moreBtn = document.getElementById("btn-explore-more");
  const metaEl = document.getElementById("explore-footer-meta");
  loader.classList.remove("hidden");
  moreBtn.classList.add("hidden");

  const nextPage = state.explorePage + 1;
  try {
    const qs = new URLSearchParams({
      page: String(nextPage),
      media_type: state.exploreFilter,
      collection: state.exploreCollection,
      genre: state.exploreGenre,
      sort: state.exploreSort,
      min_rating: String(state.exploreMinRating),
      page_size: "24",
    });
    const res = await api(`/api/explore?${qs.toString()}`);
    if (reqSeq !== state.exploreRequestSeq) return;

    const items = res.items || [];
    state.explorePage = nextPage;
    state.exploreHasMore = Boolean(res.has_more);

    const grid = document.getElementById("explore-grid");
    const fragmentHtml = [];
    for (const it of items) {
      const dedupKey = it.rating_key || `${it.media_type}:${it.title}:${it.year || ""}`;
      if (state.exploreSeen.has(dedupKey)) continue;
      state.exploreSeen.add(dedupKey);
      state.exploreItems.push(it);
      fragmentHtml.push(renderPosterCard(it));
    }

    if (fragmentHtml.length) {
      grid.insertAdjacentHTML("beforeend", fragmentHtml.join(""));
    } else if (state.exploreItems.length === 0) {
      grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">Nenhum título encontrado com esses filtros. Experimente reduzir a nota mínima ou trocar o gênero.</div>`;
    }

    if (state.exploreHasMore) {
      metaEl.textContent = `${state.exploreItems.length} títulos carregados · role para ver mais`;
      moreBtn.classList.remove("hidden");
    } else {
      metaEl.textContent = `${state.exploreItems.length} títulos exibidos para esta seleção.`;
    }
  } catch (e) {
    if (reqSeq !== state.exploreRequestSeq) return;
    metaEl.textContent = `Erro ao carregar catálogo: ${e.message}`;
    moreBtn.classList.remove("hidden");
  } finally {
    if (reqSeq === state.exploreRequestSeq) {
      state.exploreLoading = false;
      loader.classList.add("hidden");
    }
  }
}

function setupExploreInfiniteScroll() {
  const sentinel = document.getElementById("explore-sentinel");
  if (!sentinel || typeof IntersectionObserver === "undefined") return;
  const observer = new IntersectionObserver(
    (entries) => {
      if (state.tab !== "explore") return;
      if (entries.some((en) => en.isIntersecting) && state.exploreHasMore && !state.exploreLoading) {
        loadNextExplorePage();
      }
    },
    { rootMargin: "420px 0px" }
  );
  observer.observe(sentinel);
}

// === Top-3 Download Options Picker & Quick Download ===
let _pickerContext = null;

function closeDownloadPicker() {
  document.getElementById("download-picker-modal")?.classList.add("hidden");
  _pickerContext = null;
}

async function openDownloadPickerModal(item, triggerBtn = null) {
  const modal = document.getElementById("download-picker-modal");
  const titleEl = document.getElementById("picker-modal-title");
  const subEl = document.getElementById("picker-modal-sub");
  const bodyEl = document.getElementById("picker-modal-body");
  const chk = document.getElementById("chk-picker-auto-best");
  if (!modal) return executeDirectDownload(triggerBtn, item);

  if (chk) chk.checked = Boolean(state.config?.automation?.auto_pick_best_torrent);
  titleEl.textContent = `⬇ Download — ${item.title}${item.year ? ` (${item.year})` : ""}`;
  subEl.textContent =
    item.media_type === "show"
      ? "Buscando as 3 melhores versões para os primeiros episódios (compatíveis com TV Samsung)..."
      : "Buscando as 3 melhores versões ranqueadas pelas suas regras (4K HDR · TV Samsung · tamanho × seeders)...";
  bodyEl.innerHTML = `<div class="empty-state"><span class="spinner" style="display:inline-block; vertical-align:middle; margin-right:10px;"></span>Analisando trackers e ranqueando as 3 melhores opções...</div>`;
  modal.classList.remove("hidden");

  try {
    const res = await api("/api/home/download-options", {
      method: "POST",
      body: JSON.stringify({
        title: item.original_title || item.title,
        year: item.year || null,
        media_type: item.media_type || "movie",
        imdb_id: item.imdb_id || null,
      }),
    });

    const opts = res.options || [];
    const diskNote = res.disk
      ? `Destino: ${res.disk.drive_root}${res.disk.volume_label ? ` (${res.disk.volume_label})` : ""} · ${res.disk.free_gb.toFixed(0)} GB livres`
      : "";
    subEl.textContent =
      item.media_type === "show"
        ? `Baixa primeiro o ${res.episode_label || "S01E01"} (os próximos 2 episódios são opcionais) · ${diskNote}`
        : `As ${opts.length} melhores versões compatíveis com suas regras · ${diskNote}`;

    if (!opts.length) {
      bodyEl.innerHTML = `<div class="empty-state">${esc(res.error || "Nenhuma opção compatível (TV Samsung / seeders) encontrada nos indexadores agora.")}</div>`;
      return;
    }

    _pickerContext = { item, triggerBtn, needKey: res.need_key };
    bodyEl.innerHTML = `<div class="stack">${opts
      .map((c, idx) => {
        const scoreCls = c.score >= 75 ? "score-high" : "score-mid";
        const gbPerH = c.breakdown?.gb_per_hour ? `${c.breakdown.gb_per_hour.toFixed(1)} GB/h` : "";
        const rankBadge = idx === 0 ? `<span class="pill pill-amber">★ #1 Recomendado</span>` : `<span class="pill pill-muted">Opção #${idx + 1}</span>`;
        return `
          <div class="card" style="padding:14px 16px; ${idx === 0 ? "border-color:rgba(139,92,246,0.58);" : ""}">
            <div class="row between gap-md wrap">
              <div class="row gap-md" style="min-width:0; flex:1;">
                <div class="score-circle ${scoreCls}">${Math.round(c.score)}</div>
                <div style="min-width:0; flex:1;">
                  <div class="row gap-xs wrap" style="margin-bottom:5px;">
                    ${rankBadge}
                    ${resPill(c.parsed?.resolution || 0)}
                    ${hdrPill(c.parsed?.hdr_type || "SDR")}
                    <span class="pill pill-muted">${c.size_gb.toFixed(2)} GB${gbPerH ? ` (${gbPerH})` : ""}</span>
                    <span class="pill pill-green">${c.seeders} seeders</span>
                    ${c.indexer ? `<span class="pill pill-muted">${esc(c.indexer)}</span>` : ""}
                  </div>
                  <div style="font-size:12.5px; font-weight:600; color:var(--text-soft); word-break:break-word;">${esc(c.title)}</div>
                </div>
              </div>
              <button type="button" class="btn btn-primary btn-sm" data-pick-home-opt="${esc(c.id)}">⬇ Escolher</button>
            </div>
          </div>`;
      })
      .join("")}</div>`;
  } catch (e) {
    bodyEl.innerHTML = `<div class="empty-state">${esc(e.message)}</div>`;
  }
}

async function executeDirectDownload(btn, item, opts = {}) {
  const allowWithoutVpn = Boolean(opts.allowWithoutVpn);
  const origText = btn ? btn.dataset.origLabel || btn.textContent : "⬇ Download";
  if (btn) {
    btn.dataset.origLabel = origText;
    btn.disabled = true;
    btn.textContent = "⏳ Iniciando...";
  }
  // Open Downloads drawer immediately on click for instant visual feedback
  closeDownloadPicker();
  state.pendingDownloadTitle = item.title;
  openDownloadsDrawer();
  try {
    const res = await api("/api/home/start-download", {
      method: "POST",
      body: JSON.stringify({
        title: item.original_title || item.title,
        year: item.year || null,
        media_type: item.media_type || "movie",
        imdb_id: item.imdb_id || null,
        allow_without_vpn: allowWithoutVpn,
        chosen_candidate_id: opts.chosenCandidateId || null,
        chosen_need_key: opts.chosenNeedKey || null,
        remember_auto_pick: Boolean(opts.rememberAutoPick),
        episode_count: opts.episodeCount ?? 1,
        episode_offset: opts.episodeOffset ?? 0,
        preferred_resolution: opts.preferredResolution ?? null,
      }),
    });
    if (opts.rememberAutoPick && state.config?.automation) {
      state.config.automation.auto_pick_best_torrent = true;
      const tgl = document.getElementById("quick-auto-pick-best");
      if (tgl) tgl.checked = true;
    }
    const started = (res.started || []).length;
    const failed = res.failed || [];
    if (started > 0) {
      const isFollowUp = (opts.episodeOffset ?? 0) > 0;
      toast(
        item.media_type === "movie"
          ? `🎬 Download iniciado: ${item.title}`
          : isFollowUp
          ? `📺 +${started} episódio(s) de ${item.title} na fila (Prioridade: 1º → 2º → 3º)!`
          : `📺 ${item.title} — Episódio 1 iniciado com prioridade máxima!`
      );
      if (btn) btn.textContent = "✓ Baixando";
      state.pendingDownloadTitle = null;
      await loadDownloads(true);
      renderDownloadsDrawer();

      if (
        !isFollowUp &&
        item.media_type === "show" &&
        res.can_offer_next_episodes &&
        (res.next_episodes_available || []).length > 0
      ) {
        const ep1 = res.started[0];
        const ep1Label =
          ep1 && ep1.season != null && ep1.episode != null
            ? `S${String(ep1.season).padStart(2, "0")}E${String(ep1.episode).padStart(2, "0")}`
            : "S01E01";
        const wantMore = await askQueueNextEpisodes(item.title, ep1Label, res.next_episodes_available);
        if (wantMore) {
          await executeDirectDownload(null, item, {
            allowWithoutVpn,
            episodeOffset: 1,
            episodeCount: res.next_episodes_available.length,
            preferredResolution: res.chosen_resolution || null,
          });
          return;
        }
      }

      openDownloadsDrawer();
    } else {
      state.pendingDownloadTitle = null;
      renderDownloadsDrawer();
      toast(`Nenhum download iniciado: ${failed.join(" · ") || "sem torrent compatível"}`, "err");
      if (btn) {
        btn.disabled = false;
        btn.textContent = origText;
      }
    }
  } catch (e) {
    state.pendingDownloadTitle = null;
    renderDownloadsDrawer();
    if (e.code === "VPN_REQUIRED" && !allowWithoutVpn) {
      const ok = await askDownloadWithoutVpn(
        `Nenhuma VPN ativa foi detectada. Deseja baixar "${item.title}" mesmo assim sem VPN?`
      );
      if (ok) {
        return executeDirectDownload(btn, item, { ...opts, allowWithoutVpn: true });
      }
      if (btn) {
        btn.disabled = false;
        btn.textContent = origText;
      }
      return;
    }
    toast(e.message, "err");
    if (btn) {
      btn.disabled = false;
      btn.textContent = origText;
    }
  }
}

async function triggerQuickDownload(btn, item) {
  if (!state.config) {
    try {
      state.config = await api("/api/config");
    } catch {
      // fallback to picker
    }
  }
  if (state.config?.automation?.auto_pick_best_torrent) {
    return executeDirectDownload(btn, item);
  }
  return openDownloadPickerModal(item, btn);
}

// ==========================================================================
// TAB 3: BIBLIOTECA
// ==========================================================================
async function loadLibrary(forceScan = false) {
  const storageBox = document.getElementById("library-storage-section");
  if (forceScan) {
    toast("Sincronizando bibliotecas e episódios do Plex...");
    try {
      await api("/api/shows/scan", { method: "POST" });
    } catch (e) {
      toast(e.message, "err");
    }
  }
  try {
    state.libraryError = null;
    const [showsRes, storageRes] = await Promise.all([
      api("/api/shows"),
      api("/api/library/storage").catch((err) => {
        state.libraryError = err?.message || "Não foi possível conectar ao servidor Plex.";
        return null;
      }),
    ]);
    state.shows = showsRes.shows || [];
    state.storage = storageRes;
    renderLibrary();
  } catch (e) {
    storageBox.innerHTML = `<div class="empty-state">${esc(e.message)}</div>`;
  }
}

function renderLibrary() {
  const q = (state.libraryQuery || "").toLowerCase().trim();
  const f = state.libraryFilter;
  state.libItems = {};

  const watchingBox = document.getElementById("library-watching-section");
  const storageBox = document.getElementById("library-storage-section");

  const st = state.storage;
  const totalShows = (st?.shows || []).length;
  const totalMovies = (st?.movies || []).length;
  const totalGb =
    (st?.shows || []).reduce((acc, s) => acc + Number(s.total_gb ?? s.total_size_gb ?? 0), 0) +
    (st?.movies || []).reduce((acc, m) => acc + Number(m.total_gb ?? m.size_gb ?? 0), 0);
  document.getElementById("library-summary-line").textContent =
    `${state.shows.length} série(s) em andamento · ${totalShows} série(s) e ${totalMovies} filme(s) no disco (${totalGb.toFixed(1)} GB)`;

  const matchingWatching = (state.shows || []).filter(
    (s) => (!q || s.title.toLowerCase().includes(q)) && (f === "all" || f === "watching")
  );
  if (matchingWatching.length) {
    watchingBox.innerHTML = `
      <div class="shelf-header" style="margin-bottom:4px;">
        <h3 class="shelf-title">📺 Séries em Andamento</h3>
        <span class="shelf-sub">Baixe os próximos episódios com 1 clique</span>
      </div>
      ${matchingWatching
        .map((sh) => {
          const missing = (sh.needs || []).filter((n) => n.need_type === "missing");
          const upgrades = (sh.needs || []).filter((n) => n.need_type !== "missing");
          const needsHtml = (sh.needs || [])
            .slice(0, 6)
            .map((n, idx) => {
              const epTag = `S${String(n.season).padStart(2, "0")}E${String(n.episode).padStart(2, "0")}`;
              const nKey = `need_${sh.rating_key}_${idx}`;
              state.libItems[nKey] = n;
              return `
                <div class="ep-mini-row">
                  <div style="min-width:0; flex:1;">
                    <strong>${epTag}</strong> ${esc(n.episode_title || "")}
                    <span class="muted"> · ${esc(n.reason || "")}</span>
                  </div>
                  <button type="button" class="btn btn-sm btn-primary" data-dl-need="${nKey}">⬇ Baixar</button>
                </div>`;
            })
            .join("");

          return `
            <div class="card" data-watching-title="${esc(normTitle(sh.title))}">
              <div class="card-header" style="margin-bottom:${needsHtml ? "10px" : "0"};">
                <div>
                  <div class="row gap-sm wrap">
                    <h3>${esc(sh.title)} ${sh.year ? `<span class="muted">(${sh.year})</span>` : ""}</h3>
                    <span class="pill pill-muted">Parou em S${String(sh.current_season).padStart(2, "0")}E${String(sh.current_episode).padStart(2, "0")}</span>
                    <span class="pill pill-green">${sh.available_episodes} no Plex</span>
                    ${missing.length ? `<span class="pill pill-amber">${missing.length} faltante(s)</span>` : ""}
                    ${upgrades.length ? `<span class="pill pill-purple">${upgrades.length} upgrade(s) 4K/HDR</span>` : ""}
                  </div>
                </div>
                ${
                  (sh.needs || []).length
                    ? `<button type="button" class="btn btn-sm btn-primary" data-dl-next="${esc(sh.rating_key)}">⬇ Baixar Próximos ${Math.min(3, sh.needs.length)}</button>`
                    : `<span class="pill pill-green">✓ Em dia</span>`
                }
              </div>
              ${
                needsHtml
                  ? `<details><summary class="muted" style="cursor:pointer; font-size:12.5px;">Ver ${sh.needs.length} episódio(s) pendente(s) ou com upgrade</summary><div class="stack" style="margin-top:10px;">${needsHtml}</div></details>`
                  : ""
              }
            </div>`;
        })
        .join("")}`;
  } else {
    watchingBox.innerHTML = "";
  }

  if (f === "watching") {
    storageBox.innerHTML = matchingWatching.length
      ? ""
      : `<div class="empty-state">Nenhuma série em andamento encontrada.</div>`;
    return;
  }

  if (!st) {
    if (state.status?.configured?.plex || state.libraryError) {
      const errTxt =
        state.libraryError ||
        "Não foi possível conectar ao Plex Media Server. Verifique se ele está aberto neste computador.";
      storageBox.innerHTML = `
        <div class="empty-state" style="max-width:640px; margin:20px auto; text-align:center;">
          <div style="font-size:28px; margin-bottom:8px;">📡</div>
          <strong style="display:block; font-size:15px; margin-bottom:6px;">Plex Media Server não encontrado no endereço configurado</strong>
          <div class="muted" style="font-size:13px; margin-bottom:14px;">${esc(errTxt)}</div>
          <div class="muted" style="font-size:12px; margin-bottom:16px;">
            Dica: certifique-se de que o <strong>Plex Media Server</strong> está instalado e rodando no computador (ícone ao lado do relógio do Windows).
          </div>
          <div class="row gap-sm wrap" style="justify-content:center;">
            <button type="button" class="btn btn-primary" data-rediscover-plex="1">🔄 Reconectar Plex Automaticamente</button>
            <button type="button" class="btn btn-secondary" data-nav="settings">⚙ Abrir Ajustes</button>
          </div>
        </div>`;
    } else {
      storageBox.innerHTML = `<div class="empty-state">Conecte seu Plex nos Ajustes (⚙) para gerenciar seus arquivos locais.</div>`;
    }
    return;
  }

  const shows = f === "movie" ? [] : (st.shows || []).filter((s) => !q || s.title.toLowerCase().includes(q));
  const movies = f === "show" ? [] : (st.movies || []).filter((m) => !q || m.title.toLowerCase().includes(q));
  const parts = [];

  if (shows.length) {
    parts.push(`
      <section>
        <div class="shelf-header">
          <h3 class="shelf-title">📁 Séries no Disco (${shows.length})</h3>
          <span class="shelf-sub">Clique no pôster para gerenciar episódios, abrir pasta ou liberar espaço</span>
        </div>
        <div class="poster-grid">
          ${shows
            .map((sh) => {
              const key = `show_${sh.rating_key}`;
              state.libItems[key] = { ...sh, _kind: "show" };
              const img = plexImgUrl(sh.thumb_path);
              const shGb = Number(sh.total_gb ?? sh.total_size_gb ?? 0);
              return `
                <article class="poster-card" data-lib-open="${key}">
                  <div class="poster-media">
                    ${img ? `<img src="${esc(img)}" alt="${esc(sh.title)}" loading="lazy" />` : `<div class="poster-placeholder">${esc(sh.title)}</div>`}
                    <div class="poster-top-badges">
                      <span class="poster-chip">${sh.episode_count || 0} ep(s)</span>
                      <span class="poster-chip amber">${shGb.toFixed(1)} GB</span>
                    </div>
                  </div>
                  <div class="poster-info">
                    <div class="poster-title">${esc(sh.title)}</div>
                    <div class="poster-foot"><span>${(sh.seasons || []).length} temporada(s)</span><span>Gerenciar</span></div>
                  </div>
                </article>`;
            })
            .join("")}
        </div>
      </section>`);
  }

  if (movies.length) {
    parts.push(`
      <section>
        <div class="shelf-header">
          <h3 class="shelf-title">🎬 Filmes no Disco (${movies.length})</h3>
          <span class="shelf-sub">Clique no pôster para abrir pasta ou apagar do disco</span>
        </div>
        <div class="poster-grid">
          ${movies
            .map((m) => {
              const key = `movie_${m.rating_key}`;
              state.libItems[key] = { ...m, _kind: "movie" };
              const img = plexImgUrl(m.thumb_path);
              const mGb = Number(m.total_gb ?? m.size_gb ?? 0);
              return `
                <article class="poster-card" data-lib-open="${key}">
                  <div class="poster-media">
                    ${img ? `<img src="${esc(img)}" alt="${esc(m.title)}" loading="lazy" />` : `<div class="poster-placeholder">${esc(m.title)}</div>`}
                    <div class="poster-top-badges">
                      <span class="poster-chip">${m.year || "Filme"}</span>
                      <span class="poster-chip ${m.watched ? "green" : "amber"}">${m.watched ? "✓ Visto · " : ""}${mGb.toFixed(1)} GB</span>
                    </div>
                  </div>
                  <div class="poster-info">
                    <div class="poster-title">${esc(m.title)}</div>
                    <div class="poster-foot"><span>${m.watched ? "Já assistido" : "Pronto no Plex"}</span><span>${mGb.toFixed(1)} GB</span></div>
                  </div>
                </article>`;
            })
            .join("")}
        </div>
      </section>`);
  }

  storageBox.innerHTML =
    parts.join("") || `<div class="empty-state">Nenhum item encontrado na biblioteca para esse filtro.</div>`;
}

// === Library Item Modal ===
function openLibraryItemModal(item) {
  const modal = document.getElementById("library-modal");
  modal.classList.remove("hidden");
  const titleEl = document.getElementById("lib-modal-title");
  const badgesEl = document.getElementById("lib-modal-badges");
  const bodyEl = document.getElementById("lib-modal-body");
  const footerEl = document.getElementById("lib-modal-footer");

  if (item._kind === "movie") {
    const paths = (item.files || []).map((f) => f.path);
    const mGb = Number(item.total_gb ?? item.size_gb ?? 0);
    titleEl.textContent = `${item.title}${item.year ? ` (${item.year})` : ""}`;
    badgesEl.innerHTML = `
      <span class="pill pill-blue">Filme</span>
      <span class="pill pill-amber">${mGb.toFixed(2)} GB</span>
      ${item.watched ? `<span class="pill pill-green">✓ Assistido</span>` : ""}`;
    bodyEl.innerHTML = `
      <div class="stack">
        ${paths.map((p) => `<div class="ep-mini-row"><code>${esc(p)}</code><button type="button" class="btn btn-sm btn-secondary" data-open-path="${esc(p)}">📂 Pasta</button></div>`).join("") || `<div class="muted">Sem arquivos locais listados.</div>`}
      </div>`;
    footerEl.innerHTML = `
      <button type="button" class="btn btn-secondary" id="btn-lib-open-rich">ℹ Ver Ficha &amp; Trailer</button>
      <button type="button" class="btn btn-danger" id="btn-lib-delete-movie">🗑 Deletar Filme (${mGb.toFixed(2)} GB)</button>`;
    document.getElementById("btn-lib-open-rich").addEventListener("click", () => {
      modal.classList.add("hidden");
      openDetailModal({ ...item, media_type: "movie", in_library: true, file_path: paths[0] || null });
    });
    document.getElementById("btn-lib-delete-movie").addEventListener("click", () =>
      confirmDeleteLibraryTarget({
        media_type: "movie",
        rating_key: item.rating_key,
        season: null,
        title: item.title,
        file_paths: paths,
        library_section_id: item.library_section_id,
        label: `o filme "${item.title}" (${mGb.toFixed(2)} GB)`,
      })
    );
    return;
  }

  const allPaths = [];
  const shTotalGb = Number(item.total_gb ?? item.total_size_gb ?? 0);
  titleEl.textContent = `${item.title}${item.year ? ` (${item.year})` : ""}`;
  badgesEl.innerHTML = `
    <span class="pill pill-purple">Série</span>
    <span class="pill pill-muted">${item.episode_count || 0} episódio(s)</span>
    <span class="pill pill-amber">${shTotalGb.toFixed(2)} GB no disco</span>`;

  const seasonsHtml = (item.seasons || [])
    .map((se) => {
      const seasonPaths = [];
      const seGb = Number(se.total_gb ?? se.size_gb ?? 0);
      const epsHtml = (se.episodes || [])
        .map((ep) => {
          const epPaths = (ep.files || []).map((f) => f.path);
          const epGb = Number(ep.size_gb ?? ep.total_gb ?? 0);
          seasonPaths.push(...epPaths);
          allPaths.push(...epPaths);
          const delId = `del_ep_${ep.rating_key}`;
          state.libItems[delId] = {
            media_type: "episode",
            rating_key: ep.rating_key,
            season: null,
            title: `${item.title} S${String(ep.season).padStart(2, "0")}E${String(ep.episode).padStart(2, "0")}`,
            file_paths: epPaths,
            library_section_id: item.library_section_id,
            label: `${item.title} S${String(ep.season).padStart(2, "0")}E${String(ep.episode).padStart(2, "0")} (${epGb.toFixed(2)} GB)`,
          };
          return `
            <div class="ep-mini-row">
              <div style="min-width:0; flex:1;">
                <strong>S${String(ep.season).padStart(2, "0")}E${String(ep.episode).padStart(2, "0")}</strong>
                <span>${esc(ep.title)}</span>
                <span class="muted"> · ${epGb.toFixed(2)} GB ${ep.watched ? "· ✓ Visto" : ""}</span>
              </div>
              <div class="row gap-xs">
                ${epPaths[0] ? `<button type="button" class="btn btn-sm btn-secondary" data-open-path="${esc(epPaths[0])}" title="Abrir pasta">📂 Pasta</button>` : ""}
                <button type="button" class="btn btn-sm btn-danger" data-lib-del="${delId}">🗑</button>
              </div>
            </div>`;
        })
        .join("");

      const sDelId = `del_sea_${item.rating_key}_${se.season}`;
      state.libItems[sDelId] = {
        media_type: "season",
        rating_key: item.rating_key,
        season: se.season,
        title: `${item.title} — Temporada ${se.season}`,
        file_paths: seasonPaths,
        library_section_id: item.library_section_id,
        label: `toda a Temporada ${String(se.season).padStart(2, "0")} de "${item.title}" (${se.episodes.length} eps · ${seGb.toFixed(2)} GB)`,
      };
      return `
        <div class="card" style="padding:14px;">
          <div class="row between wrap gap-sm" style="margin-bottom:10px;">
            <strong>Temporada ${String(se.season).padStart(2, "0")} <span class="muted">(${se.episodes.length} eps · ${seGb.toFixed(2)} GB)</span></strong>
            <button type="button" class="btn btn-sm btn-danger" data-lib-del="${sDelId}">🗑 Deletar Temporada</button>
          </div>
          <div class="stack">${epsHtml}</div>
        </div>`;
    })
    .join("");

  bodyEl.innerHTML = `<div class="stack">${seasonsHtml}</div>`;
  footerEl.innerHTML = `
    <button type="button" class="btn btn-secondary" id="btn-lib-open-rich">ℹ Ver Ficha &amp; Trailer</button>
    <button type="button" class="btn btn-danger" id="btn-lib-delete-show">🗑 Deletar Série Inteira (${shTotalGb.toFixed(2)} GB)</button>`;

  document.getElementById("btn-lib-open-rich").addEventListener("click", () => {
    modal.classList.add("hidden");
    openDetailModal({ ...item, media_type: "show", in_library: true, file_path: allPaths[0] || null });
  });
  document.getElementById("btn-lib-delete-show").addEventListener("click", () =>
    confirmDeleteLibraryTarget({
      media_type: "show",
      rating_key: item.rating_key,
      season: null,
      title: item.title,
      file_paths: allPaths,
      library_section_id: item.library_section_id,
      label: `TODA a série "${item.title}" (${item.episode_count} episódios · ${shTotalGb.toFixed(2)} GB)`,
    })
  );
}

async function confirmDeleteLibraryTarget(target) {
  if (!confirm(`Confirmar exclusão permanente do disco de ${target.label}?`)) return;
  try {
    const res = await api("/api/library/delete", {
      method: "POST",
      body: JSON.stringify({
        media_type: target.media_type,
        rating_key: target.rating_key,
        season: target.season,
        fallback_paths: target.file_paths || [],
        fallback_title: target.title || "",
        fallback_section_id: target.library_section_id || "",
      }),
    });
    toast(`✓ Removido! ${res.deleted_count} arquivo(s) deletados (${res.freed_gb} GB liberados).`);
    document.getElementById("library-modal").classList.add("hidden");
    await loadLibrary(false);
    await loadStatus();
  } catch (e) {
    toast(e.message, "err");
  }
}

// ==========================================================================
// TAB 4: NOTIFICAÇÕES & LIMPEZA (BELL ICON)
// ==========================================================================
async function loadInbox() {
  try {
    state.inbox = await api("/api/inbox");
    renderInbox();
  } catch (e) {
    toast(e.message, "err");
  }
}

function renderInbox() {
  const data = state.inbox;
  if (!data) return;

  const sched = document.getElementById("inbox-schedule-line");
  if (sched) {
    const last = data.last_maintenance_at ? `Última verificação: ${data.last_maintenance_at.replace("T", " ")}` : "Verificação automática 2x/dia ativa";
    const next = data.next_maintenance_at ? ` · Próxima: ${data.next_maintenance_at.replace("T", " ")}` : "";
    sched.textContent = last + next;
  }

  const alertsEl = document.getElementById("inbox-disk-alerts");
  const alerts = data.disk_alerts || [];
  alertsEl.innerHTML = alerts
    .map(
      (a) => `
      <div class="alert-strip red">
        <div>
          <strong>⚠ Disco quase cheio: ${esc(a.drive_root)} ${a.volume_label ? `(${esc(a.volume_label)})` : ""}</strong>
          <div class="muted" style="font-size:12px;">Apenas ${a.free_gb.toFixed(1)} GB livres (${a.used_percent}% usado) em ${esc(a.library_title)}.</div>
        </div>
        <button type="button" class="btn btn-sm btn-secondary" data-nav="library">Liberar Espaço</button>
      </div>`
    )
    .join("");

  const items = data.pending_cleanup || [];
  document.getElementById("inbox-cleanup-count").textContent = items.length
    ? `${items.length} arquivo(s) · ${items.reduce((a, b) => a + (b.file_size_gb || 0), 0).toFixed(2)} GB`
    : "";

  const listEl = document.getElementById("inbox-cleanup-list");
  if (!items.length) {
    listEl.innerHTML = `<div class="empty-state">✓ Tudo limpo! Nenhum episódio ou filme assistido há +2 dias aguardando confirmação.</div>`;
  } else {
    const groups = new Map();
    for (const it of items) {
      const gKey = it.series_key || `movie_${it.id}`;
      if (!groups.has(gKey)) {
        groups.set(gKey, {
          key: gKey,
          media_type: it.media_type,
          title: it.series_title || it.title,
          thumb: it.thumb_path,
          items: [],
        });
      }
      groups.get(gKey).items.push(it);
    }

    listEl.innerHTML = [...groups.values()]
      .map((g) => {
        const totalGb = g.items.reduce((a, b) => a + (b.file_size_gb || 0), 0);
        const img = plexImgUrl(g.thumb);
        const safeKey = g.key.replace(/[^a-zA-Z0-9_-]/g, "_");

        if (g.media_type === "movie" && g.items.length === 1) {
          const it = g.items[0];
          return `
            <div class="media-row-card">
              ${img ? `<img class="media-row-poster" src="${esc(img)}" alt="${esc(g.title)}" />` : `<div class="media-row-poster"></div>`}
              <div class="media-row-body">
                <div class="row between wrap gap-sm">
                  <div>
                    <strong style="font-size:15.5px;">${esc(it.title)}</strong>
                    <div class="row gap-xs wrap" style="margin-top:4px;">
                      <span class="pill pill-blue">Filme</span>
                      <span class="pill pill-amber">${it.file_size_gb.toFixed(2)} GB</span>
                      <span class="pill pill-muted">Visto em ${esc(String(it.viewed_at || "").slice(0, 10))}</span>
                    </div>
                  </div>
                  <div class="row gap-xs">
                    <button type="button" class="btn btn-sm btn-secondary" data-open-path="${esc(it.file_path)}">📂 Pasta</button>
                    <button type="button" class="btn btn-sm btn-secondary" data-clean-item="${esc(it.id)}" data-clean-act="keep">Manter</button>
                    <button type="button" class="btn btn-sm btn-danger" data-clean-item="${esc(it.id)}" data-clean-act="delete">🗑 Deletar</button>
                  </div>
                </div>
              </div>
            </div>`;
        }

        const epsHtml = g.items
          .map(
            (ep) => `
          <div class="ep-mini-row">
            <div>
              <strong>S${String(ep.season).padStart(2, "0")}E${String(ep.episode).padStart(2, "0")}</strong>
              <span>${esc(ep.title)}</span>
              <span class="muted"> · ${ep.file_size_gb.toFixed(2)} GB</span>
            </div>
            <div class="row gap-xs">
              <button type="button" class="btn btn-sm btn-secondary" data-open-path="${esc(ep.file_path)}">📂</button>
              <button type="button" class="btn btn-sm btn-secondary" data-clean-item="${esc(ep.id)}" data-clean-act="keep">Manter</button>
              <button type="button" class="btn btn-sm btn-danger" data-clean-item="${esc(ep.id)}" data-clean-act="delete" data-clean-safe="${safeKey}">🗑</button>
            </div>
          </div>`
          )
          .join("");

        return `
          <div class="media-row-card">
            ${img ? `<img class="media-row-poster" src="${esc(img)}" alt="${esc(g.title)}" />` : `<div class="media-row-poster"></div>`}
            <div class="media-row-body">
              <div class="row between wrap gap-sm">
                <div>
                  <strong style="font-size:16px;">${esc(g.title)}</strong>
                  <div class="row gap-xs wrap" style="margin-top:5px;">
                    <span class="pill pill-purple">Série</span>
                    <span class="pill pill-amber">${g.items.length} episódio(s) · ${totalGb.toFixed(2)} GB</span>
                  </div>
                </div>
                <div class="row gap-xs wrap">
                  <button type="button" class="btn btn-sm btn-secondary" data-clean-series="${esc(g.key)}" data-clean-act="keep" data-clean-safe="${safeKey}">Manter Todos</button>
                  <button type="button" class="btn btn-sm btn-danger" data-clean-series="${esc(g.key)}" data-clean-act="delete" data-clean-safe="${safeKey}">🗑 Deletar Tudo (${totalGb.toFixed(2)} GB)</button>
                </div>
              </div>
              <label class="check-inline">
                <input type="checkbox" id="chk-${safeKey}" />
                Não perguntar novamente para "${esc(g.title)}" (auto-deletar após 2 dias assistido)
              </label>
              <details>
                <summary class="muted" style="cursor:pointer; font-size:12.5px;">Analisar ${g.items.length} episódio(s) individualmente</summary>
                <div class="stack" style="margin-top:8px;">${epsHtml}</div>
              </details>
            </div>
          </div>`;
      })
      .join("");
  }

  const trEl = document.getElementById("inbox-tracked-list");
  const tracked = data.tracked_series || [];
  trEl.innerHTML = tracked.length
    ? tracked
        .map(
          (t) => `
        <div class="ep-mini-row">
          <div>
            <strong>${esc(t.show_title)}</strong>
            <span class="muted"> · ${t.last_watched_count || 0} ep(s) assistidos</span>
          </div>
          <span class="pill pill-green">Buffer +2 ativo</span>
        </div>`
        )
        .join("")
    : `<div class="muted" style="font-size:13px;">Nenhuma série no buffer ainda.</div>`;

  const evEl = document.getElementById("inbox-events-list");
  const events = data.recent_events || [];
  evEl.innerHTML = events.length
    ? events
        .slice(0, 8)
        .map(
          (ev) => `
        <div class="ep-mini-row">
          <div style="min-width:0; flex:1;">
            <span class="pill pill-muted" style="margin-right:6px;">${esc(ev.category)}</span>
            <span>${esc(ev.message)}</span>
          </div>
          <span class="muted" style="font-size:11px; white-space:nowrap;">${esc((ev.created_at || "").slice(11, 16))}</span>
        </div>`
        )
        .join("")
    : `<div class="muted" style="font-size:13px;">Sem eventos recentes.</div>`;
}

// ==========================================================================
// LIVE DOWNLOADS PILL & SLIDE-OVER DRAWER
// ==========================================================================
async function loadDownloads(live = false) {
  if (state.downloadsLoading) return;
  state.downloadsLoading = true;
  try {
    const res = await api(`/api/downloads${live ? "?live=true" : ""}`);
    state.jobs = res.jobs || [];
    updateDownloadIndicators();
    if (state.drawerOpen) renderDownloadsDrawer();
  } catch {
    // ignore transient poll errors
  } finally {
    state.downloadsLoading = false;
  }
}

function updateDownloadIndicators() {
  const active = (state.jobs || []).filter((j) =>
    ["queued", "inspecting", "downloading", "paused", "paused_vpn", "organizing"].includes(j.status)
  );
  const topBtn = document.getElementById("btn-open-downloads");
  const topDot = document.getElementById("top-dl-dot");
  const topLbl = document.getElementById("top-dl-label");
  const pill = document.getElementById("floating-dl-pill");

  if (!active.length) {
    topBtn.classList.remove("has-active");
    topDot.classList.add("hidden");
    topLbl.textContent = "Downloads";
    pill.classList.add("hidden");
    return;
  }

  const totalSpeed = active.reduce((a, b) => a + (b.download_speed_mb_s || 0), 0);
  const avgProg = active.reduce((a, b) => a + (b.progress || 0), 0) / active.length;
  const allPausedVpn = active.every((j) => j.status === "paused_vpn");
  const allPausedManual = active.every((j) => j.status === "paused");
  const etas = active.map((j) => j.eta_seconds).filter((x) => x != null && x > 0);
  const minEta = etas.length ? formatEta(Math.min(...etas)) : "";

  topBtn.classList.add("has-active");
  topDot.classList.remove("hidden");
  topLbl.textContent = allPausedVpn
    ? `${active.length} pausado (VPN)`
    : allPausedManual
    ? `⏸ ${active.length} pausado(s)`
    : totalSpeed > 0
    ? `${active.length} · ${totalSpeed.toFixed(1)} MB/s`
    : `${active.length} ativo(s) · ${avgProg.toFixed(0)}%`;

  if (state.drawerOpen) {
    pill.classList.add("hidden");
    return;
  }

  pill.classList.remove("hidden");
  document.getElementById("pill-dl-title").textContent =
    active.length === 1 ? active[0].show_title : `${active.length} downloads ativos`;
  document.getElementById("pill-dl-speed").textContent = allPausedVpn
    ? "🔒 Sem VPN"
    : allPausedManual
    ? "⏸ Pausado"
    : totalSpeed > 0
    ? `${totalSpeed.toFixed(2)} MB/s`
    : "Conectando...";
  document.getElementById("pill-dl-bar").style.width = `${Math.min(100, avgProg).toFixed(1)}%`;
  document.getElementById("pill-dl-sub").textContent = allPausedVpn
    ? `${avgProg.toFixed(1)}% · Pausado aguardando VPN (clique para ver)`
    : allPausedManual
    ? `${avgProg.toFixed(1)}% · Pausado por você (clique para continuar)`
    : `${avgProg.toFixed(1)}%${minEta ? ` · ⏳ ${minEta}` : ""} · Clique para ver detalhes`;
}

function openDownloadsDrawer() {
  state.drawerOpen = true;
  document.getElementById("downloads-drawer").classList.remove("hidden");
  document.getElementById("floating-dl-pill").classList.add("hidden");
  loadDownloads(true).then(renderDownloadsDrawer);
}

function closeDownloadsDrawer() {
  state.drawerOpen = false;
  document.getElementById("downloads-drawer").classList.add("hidden");
  updateDownloadIndicators();
}

function renderDownloadsDrawer() {
  const listEl = document.getElementById("downloads-list");
  const pendingHtml = state.pendingDownloadTitle
    ? `<div class="card" style="padding:14px 16px; border-color:rgba(116,84,255,0.6); background:rgba(116,84,255,0.12);">
         <div class="row gap-sm">
           <span class="pulse-dot"></span>
           <div style="min-width:0; flex:1;">
             <strong style="font-size:13.5px;">Iniciando download: ${esc(state.pendingDownloadTitle)}</strong>
             <div class="muted" style="font-size:11.5px; margin-top:2px;">Enviando magnet ao motor e filtrando o arquivo de vídeo...</div>
           </div>
         </div>
       </div>`
    : "";
  if (!state.jobs.length && !pendingHtml) {
    listEl.innerHTML = `<div class="empty-state">Nenhum download ainda. Escolha um filme ou série no Home ou em Explorar!</div>`;
    return;
  }

  const statusPill = (st) => {
    if (st === "completed") return `<span class="pill pill-green">✓ No Plex</span>`;
    if (st === "paused") return `<span class="pill pill-purple">⏸ Pausado</span>`;
    if (st === "paused_vpn") return `<span class="pill pill-amber">🔒 Pausado (Sem VPN)</span>`;
    if (st === "inspecting") return `<span class="pill pill-purple">🔎 Filtrando vídeo...</span>`;
    if (st === "downloading") return `<span class="pill pill-blue">⬇ Baixando</span>`;
    if (st === "organizing") return `<span class="pill pill-amber">⚙ Organizando...</span>`;
    if (st === "cancelled") return `<span class="pill pill-muted">✕ Cancelado</span>`;
    if (st === "failed") return `<span class="pill pill-red">✖ Falhou</span>`;
    return `<span class="pill pill-muted">${esc(st)}</span>`;
  };

  listEl.innerHTML =
    pendingHtml +
    state.jobs
      .map((j) => {
      const epCode =
        j.media_type === "movie"
          ? `${j.show_year ? `(${j.show_year}) · ` : ""}Filme`
          : `S${String(j.season).padStart(2, "0")}E${String(j.episode).padStart(2, "0")}`;
      const isActive = ["queued", "inspecting", "downloading", "paused", "paused_vpn"].includes(j.status);
      const canPause = ["queued", "inspecting", "downloading"].includes(j.status);
      const canResume = ["paused", "paused_vpn"].includes(j.status);
      const eta = formatEta(j.eta_seconds);
      const peersStr =
        j.peers > 0 || j.seeders > 0
          ? `${j.peers || 0} peer${j.peers === 1 ? "" : "s"}${j.seeders ? ` · ${j.seeders} seed${j.seeders === 1 ? "" : "s"}` : ""}`
          : "";

      const liveLine =
        j.status === "downloading"
          ? `<div class="row between" style="font-size:12px;">
               <span>${j.download_speed_mb_s > 0 ? `<strong>${j.download_speed_mb_s.toFixed(2)} MB/s</strong>` : peersStr ? `Conectado a ${peersStr} — iniciando transferência...` : "Procurando seeders e conectando aos peers..."}${eta ? ` · ⏳ ${eta}` : ""}</span>
               <span class="muted">${peersStr || `${j.progress.toFixed(1)}%`}</span>
             </div>`
          : j.status === "inspecting"
          ? `<div class="muted" style="font-size:11.5px;">${peersStr ? `Baixando metadados do magnet (${peersStr})...` : "Procurando seeders e baixando metadados do magnet (DHT/trackers)..."}</div>`
          : j.status === "queued"
          ? `<div class="muted" style="font-size:11.5px;">Na fila — procurando seeders e preparando início do download...</div>`
          : "";

      const engBadge = j.engine === "embedded" ? "⚡ libtorrent" : "qBittorrent";
      const prioBadge =
        isActive && j.download_priority > 0
          ? j.download_priority === 1
            ? `<span class="pill pill-amber">★ 1ª Prioridade (Máxima)</span>`
            : `<span class="pill pill-purple">${j.download_priority}ª Prioridade</span>`
          : "";

      return `
        <div class="card" style="padding:14px 16px;">
          <div class="row between gap-sm" style="align-items:flex-start;">
            <div style="min-width:0; flex:1;">
              <div style="font-weight:800; font-size:14.5px;">${esc(j.show_title)} <span class="muted">— ${epCode}</span></div>
              <div class="row gap-xs wrap" style="margin-top:6px;">
                ${statusPill(j.status)}
                ${prioBadge}
                ${resPill(j.resolution)}
                ${hdrPill(j.hdr_type)}
                <span class="pill pill-muted">${j.size_gb.toFixed(2)} GB</span>
                <span class="pill pill-muted">${engBadge}</span>
                ${j.files_filtered ? `<span class="pill pill-green">🎬 Só vídeo</span>` : ""}
              </div>
            </div>
            <strong style="font-size:14px;">${j.progress.toFixed(1)}%</strong>
          </div>

          <div class="progress-track">
            <span class="progress-fill ${j.status === "completed" ? "green" : "blue"}" style="width:${j.progress}%"></span>
          </div>
          ${liveLine}
          <div class="muted" style="font-size:11px; margin-top:4px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${esc(j.torrent_title)}">${esc(j.torrent_title)}</div>
          ${j.error_message ? `<div style="color:#fca5a5; font-size:11.5px; margin-top:4px;">${esc(j.error_message)}</div>` : ""}

          <div class="row gap-xs wrap" style="margin-top:10px;">
            ${canPause ? `<button type="button" class="btn btn-sm btn-secondary" data-pause-job="${esc(j.id)}">⏸ Pausar</button>` : ""}
            ${canResume ? `<button type="button" class="btn btn-sm btn-primary" data-resume-job="${esc(j.id)}">▶ Continuar</button>` : ""}
            ${j.status === "cancelled" || j.status === "failed" ? `<button type="button" class="btn btn-sm btn-primary" data-restart-job="${esc(j.id)}">↻ Reiniciar download</button>` : ""}
            ${(j.status === "completed" ? (j.final_path || j.staging_path || j.library_path) : (j.staging_path || j.final_path || j.library_path)) ? `<button type="button" class="btn btn-sm btn-secondary" data-open-path="${esc(j.status === "completed" ? (j.final_path || j.staging_path || j.library_path) : (j.staging_path || j.final_path || j.library_path))}">📂 Abrir pasta</button>` : ""}
            ${isActive || j.status === "failed" ? `<button type="button" class="btn btn-sm btn-secondary" data-switch-job="${esc(j.id)}">⇄ Trocar versão</button>` : ""}
            ${isActive ? `<button type="button" class="btn btn-sm btn-danger" data-cancel-job="${esc(j.id)}">✕ Cancelar</button>` : ""}
          </div>
        </div>`;
    })
    .join("");
}

// === 1-Click "Trocar Versão" Modal ===
async function openSwitchVersionModal(jobId) {
  const modal = document.getElementById("switch-modal");
  const body = document.getElementById("switch-modal-body");
  modal.classList.remove("hidden");
  body.innerHTML = `<div class="empty-state">Buscando e ranqueando versões alternativas compatíveis...</div>`;

  try {
    const data = await api(`/api/downloads/${encodeURIComponent(jobId)}/alternatives`);
    const job = data.job;
    document.getElementById("switch-modal-title").textContent = `⇄ Trocar Versão — ${job.show_title}`;
    const cands = data.candidates || [];
    if (!cands.length) {
      body.innerHTML = `<div class="empty-state">${esc(data.error || "Nenhuma outra versão encontrada nos indexadores.")}</div>`;
      return;
    }

    body.innerHTML = `<div class="stack">${cands
      .map((c) => {
        const isRejected = c.status === "rejected";
        const scoreCls = isRejected ? "score-low" : c.score >= 75 ? "score-high" : "score-mid";
        const isCurrent = c.title === job.torrent_title;
        const gbPerH = c.breakdown?.gb_per_hour ? `${c.breakdown.gb_per_hour.toFixed(1)} GB/h` : "";
        return `
          <div class="card" style="padding:12px 14px; ${isCurrent ? "border-color:#8b5cf6;" : ""}">
            <div class="row between gap-md">
              <div class="score-circle ${scoreCls}">${isRejected ? "✗" : Math.round(c.score)}</div>
              <div style="min-width:0; flex:1;">
                <div style="font-size:13px; font-weight:700; word-break:break-word;">${esc(c.title)}</div>
                <div class="row gap-xs wrap" style="margin-top:6px;">
                  ${resPill(c.parsed?.resolution || 0)}
                  ${hdrPill(c.parsed?.hdr_type || "SDR")}
                  <span class="pill pill-muted">${c.size_gb.toFixed(2)} GB${gbPerH ? ` (${gbPerH})` : ""}</span>
                  <span class="pill pill-muted">${c.seeders} seeders</span>
                  <span class="pill pill-muted">${esc(c.indexer || "")}</span>
                  ${isCurrent ? `<span class="pill pill-amber">Atual</span>` : ""}
                </div>
                ${c.rejection_reason ? `<div style="color:#fca5a5; font-size:11.5px; margin-top:4px;">${esc(c.rejection_reason)}</div>` : ""}
              </div>
              <div>
                ${
                  isRejected
                    ? `<span class="pill pill-red">Bloqueado</span>`
                    : isCurrent
                    ? `<span class="pill pill-muted">Em uso</span>`
                    : `<button type="button" class="btn btn-sm btn-primary" data-pick-version="${esc(jobId)}" data-cand-id="${esc(c.id)}">Escolher</button>`
                }
              </div>
            </div>
          </div>`;
      })
      .join("")}</div>`;
  } catch (e) {
    body.innerHTML = `<div class="empty-state">${esc(e.message)}</div>`;
  }
}

// ==========================================================================
// SPOTLIGHT GLOBAL SEARCH (Ctrl+K)
// ==========================================================================
let _spotlightDebounce = null;

function openSpotlight() {
  closeDetailModal();
  document.getElementById("spotlight-modal").classList.remove("hidden");
  const inp = document.getElementById("spotlight-input");
  inp.focus();
  inp.select();
}

function closeSpotlight() {
  document.getElementById("spotlight-modal").classList.add("hidden");
}

async function runSpotlightSearch(q) {
  const clean = (q || "").trim();
  const statusEl = document.getElementById("spotlight-status");
  const resEl = document.getElementById("spotlight-results");
  if (clean.length < 2) {
    statusEl.textContent = "Digite pelo menos 2 letras...";
    resEl.innerHTML = `<div class="empty-state">Busque filmes, séries ou o que já tem baixado/assistido no seu Plex.</div>`;
    return;
  }
  state.spotlightQuery = clean;
  statusEl.textContent = `Pesquisando "${clean}"...`;
  resEl.innerHTML = `<div class="empty-state">Buscando no seu Plex e no catálogo global...</div>`;
  try {
    state.spotlightData = await api(`/api/search?q=${encodeURIComponent(clean)}`);
    renderSpotlightResults();
  } catch (e) {
    statusEl.textContent = "Erro na busca";
    resEl.innerHTML = `<div class="empty-state">${esc(e.message)}</div>`;
  }
}

function renderSpotlightResults() {
  const data = state.spotlightData;
  const resEl = document.getElementById("spotlight-results");
  const statusEl = document.getElementById("spotlight-status");
  if (!data) return;

  const f = state.spotlightFilter;
  const matchType = (it) => (f !== "show" && f !== "movie" ? true : it.media_type === f);
  const local = f === "discover" ? [] : (data.local_items || []).filter(matchType);
  const disc = f === "local" ? [] : (data.discover_items || []).filter(matchType);

  statusEl.textContent = `${local.length} no seu Plex · ${disc.length} para baixar`;
  const parts = [];
  if (local.length) {
    parts.push(`
      <div style="margin-bottom:20px;">
        <div class="shelf-header"><h3 class="shelf-title" style="font-size:16px;">✓ Já no seu Plex / Assistidos (${local.length})</h3></div>
        <div class="poster-grid">${local.map((it) => renderPosterCard(it, { local: true })).join("")}</div>
      </div>`);
  }
  if (disc.length) {
    parts.push(`
      <div>
        <div class="shelf-header"><h3 class="shelf-title" style="font-size:16px;">⬇ Disponíveis para Baixar no Plex (${disc.length})</h3></div>
        <div class="poster-grid">${disc.map((it) => renderPosterCard(it)).join("")}</div>
      </div>`);
  }
  resEl.innerHTML = parts.join("") || `<div class="empty-state">Nenhum resultado encontrado para "${esc(state.spotlightQuery)}".</div>`;
}

// ==========================================================================
// TAB 5: AJUSTES + MODO AVANÇADO
// ==========================================================================
async function loadConfig() {
  try {
    const cfg = await api("/api/config");
    state.config = cfg;

    let activePreset = cfg.quality.quality_preset || "4k_hdr";
    if (!cfg.quality.quality_preset) {
      if (cfg.quality.preferred_resolution === 720) activePreset = "720p";
      else if (!cfg.quality.prefer_2160p) activePreset = "1080p";
      else if (!cfg.quality.penalize_remux) activePreset = "4k_remux";
    }
    document.querySelectorAll("#quality-preset-grid .preset-card").forEach((c) => {
      c.classList.toggle("active", c.dataset.preset === activePreset);
    });
    const wizQualityEl = document.getElementById("wiz-quality");
    if (wizQualityEl) wizQualityEl.value = activePreset;

    document.getElementById("quick-samsung-tv").checked = cfg.quality.block_dovi_only;
    document.getElementById("quick-engine-select").value = cfg.qbittorrent.engine || "auto";
    document.getElementById("quick-require-vpn").checked = cfg.qbittorrent.require_vpn !== false;
    const autoPickEl = document.getElementById("quick-auto-pick-best");
    if (autoPickEl) autoPickEl.checked = Boolean(cfg.automation.auto_pick_best_torrent);
    document.getElementById("quick-smart-buffer").checked = cfg.automation.enable_smart_buffer;
    document.getElementById("quick-watched-cleanup").checked = cfg.automation.enable_watched_cleanup;
    const autoInstallEl = document.getElementById("quick-auto-install-updates");
    if (autoInstallEl) autoInstallEl.checked = cfg.updates?.auto_install_updates !== false;

    api("/api/system/startup")
      .then((r) => (document.getElementById("quick-win-startup").checked = Boolean(r.enabled)))
      .catch(() => {});

    document.getElementById("cfg-plex-url").value = cfg.plex.url || "";
    document.getElementById("cfg-plex-token").value = cfg.plex.token || "";
    document.getElementById("cfg-idx-provider").value = cfg.indexer.provider || "direct";
    document.getElementById("cfg-idx-use-qb").checked = Boolean(cfg.indexer.use_qbittorrent_plugins);
    document.getElementById("cfg-idx-url").value = cfg.indexer.url || "";
    document.getElementById("cfg-idx-key").value = cfg.indexer.api_key || "";
    document.getElementById("cfg-qb-url").value = cfg.qbittorrent.url || "";
    document.getElementById("cfg-qb-user").value = cfg.qbittorrent.username || "";
    document.getElementById("cfg-qb-pass").value = cfg.qbittorrent.password || "";
    document.getElementById("cfg-qb-link").value = cfg.qbittorrent.link_mode || "hardlink";
    document.getElementById("cfg-upd-repo").value = cfg.updates.github_repo || "";
    document.getElementById("cfg-upd-auto").checked = Boolean(cfg.updates.auto_check_updates);

    document.getElementById("cfg-q-2160").checked = cfg.quality.prefer_2160p;
    document.getElementById("cfg-q-hdr").checked = cfg.quality.prefer_hdr;
    document.getElementById("cfg-q-dovi").checked = cfg.quality.block_dovi_only;
    document.getElementById("cfg-q-hybrid").checked = cfg.quality.allow_hybrid_hdr_dovi;
    document.getElementById("cfg-q-multi").checked = cfg.quality.penalize_multi_audio;
    document.getElementById("cfg-q-remux").checked = cfg.quality.penalize_remux;
    document.getElementById("cfg-q-seeders").value = cfg.quality.min_seeders;
    document.getElementById("cfg-q-4k-min").value = cfg.quality.ideal_2160p_min_gb_per_hour;
    document.getElementById("cfg-q-4k-max").value = cfg.quality.ideal_2160p_max_gb_per_hour;

    const wFree = Math.round((cfg.disks.free_space_weight || 0.55) * 100);
    document.getElementById("cfg-d-wfree").value = wFree;
    document.getElementById("lbl-w-free").textContent = `${wFree}%`;
    document.getElementById("cfg-d-minfree").value = cfg.disks.min_free_gb_after_download;
    document.getElementById("cfg-buf-initial").value = cfg.automation.initial_series_episodes;
    document.getElementById("cfg-buf-per-watched").value = cfg.automation.buffer_episodes_per_watched;
    document.getElementById("cfg-clean-days").value = cfg.automation.cleanup_after_days;
    document.getElementById("cfg-auto-mode").value = cfg.automation.mode;
    document.getElementById("cfg-d-keep-season").checked = cfg.disks.keep_season_together;
    document.getElementById("cfg-auto-plex-scan").checked = cfg.automation.auto_trigger_plex_scan;
  } catch (e) {
    toast(e.message, "err");
  }
}

async function saveAdvancedConfig() {
  if (!state.config) return;
  const cfg = structuredClone(state.config);
  cfg.plex.url = document.getElementById("cfg-plex-url").value.trim();
  cfg.plex.token = document.getElementById("cfg-plex-token").value.trim();
  cfg.indexer.provider = document.getElementById("cfg-idx-provider").value;
  cfg.indexer.use_qbittorrent_plugins = document.getElementById("cfg-idx-use-qb").checked;
  cfg.indexer.url = document.getElementById("cfg-idx-url").value.trim();
  cfg.indexer.api_key = document.getElementById("cfg-idx-key").value.trim();
  cfg.qbittorrent.engine = document.getElementById("quick-engine-select").value;
  cfg.qbittorrent.url = document.getElementById("cfg-qb-url").value.trim();
  cfg.qbittorrent.username = document.getElementById("cfg-qb-user").value.trim();
  cfg.qbittorrent.password = document.getElementById("cfg-qb-pass").value;
  cfg.qbittorrent.link_mode = document.getElementById("cfg-qb-link").value;
  cfg.updates.github_repo = document.getElementById("cfg-upd-repo").value.trim();
  cfg.updates.auto_check_updates = document.getElementById("cfg-upd-auto").checked;

  cfg.quality.prefer_2160p = document.getElementById("cfg-q-2160").checked;
  cfg.quality.prefer_hdr = document.getElementById("cfg-q-hdr").checked;
  cfg.quality.block_dovi_only = document.getElementById("cfg-q-dovi").checked;
  cfg.quality.allow_hybrid_hdr_dovi = document.getElementById("cfg-q-hybrid").checked;
  cfg.quality.penalize_multi_audio = document.getElementById("cfg-q-multi").checked;
  cfg.quality.penalize_remux = document.getElementById("cfg-q-remux").checked;
  cfg.quality.min_seeders = parseInt(document.getElementById("cfg-q-seeders").value, 10) || 2;
  cfg.quality.ideal_2160p_min_gb_per_hour = parseFloat(document.getElementById("cfg-q-4k-min").value) || 3.2;
  cfg.quality.ideal_2160p_max_gb_per_hour = parseFloat(document.getElementById("cfg-q-4k-max").value) || 9.5;

  const wFree = parseInt(document.getElementById("cfg-d-wfree").value, 10) || 55;
  cfg.disks.free_space_weight = wFree / 100;
  cfg.disks.speed_weight = (100 - wFree) / 100;
  cfg.disks.min_free_gb_after_download = parseFloat(document.getElementById("cfg-d-minfree").value) || 25;
  cfg.disks.keep_season_together = document.getElementById("cfg-d-keep-season").checked;
  cfg.automation.initial_series_episodes = parseInt(document.getElementById("cfg-buf-initial").value, 10) || 3;
  cfg.automation.buffer_episodes_per_watched = parseInt(document.getElementById("cfg-buf-per-watched").value, 10) || 2;
  cfg.automation.cleanup_after_days = parseInt(document.getElementById("cfg-clean-days").value, 10) || 2;
  cfg.automation.mode = document.getElementById("cfg-auto-mode").value;
  cfg.automation.auto_trigger_plex_scan = document.getElementById("cfg-auto-plex-scan").checked;

  try {
    state.config = await api("/api/config", { method: "PUT", body: JSON.stringify(cfg) });
    toast("✓ Ajustes avançados salvos!");
    await loadStatus();
  } catch (e) {
    toast(e.message, "err");
  }
}

async function loadDisks(refresh = false) {
  const box = document.getElementById("disks-container");
  try {
    const res = await api(refresh ? "/api/disks/refresh" : "/api/disks", { method: refresh ? "POST" : "GET" });
    state.disks = res.disks || [];
    if (!state.disks.length) {
      box.innerHTML = `<div class="muted">Nenhum disco carregado. Clique em "Atualizar Discos".</div>`;
      return;
    }
    box.innerHTML = state.disks
      .map((d) => {
        if (!d.is_local_allowed) {
          return `
            <div class="card" style="padding:12px; border-color:rgba(239,68,68,0.4);">
              <div class="row between">
                <strong>${esc(d.drive_root)} (${esc(d.library_title)})</strong>
                <span class="pill pill-red">Bloqueado</span>
              </div>
              <div class="muted" style="font-size:12px; margin-top:4px;">${esc(d.block_reason)} · <code>${esc(d.library_path)}</code></div>
            </div>`;
        }
        return `
          <div class="card" style="padding:14px;">
            <div class="row between wrap gap-sm">
              <div class="row gap-xs wrap">
                <strong>${esc(d.drive_root)} ${d.volume_label ? `(${esc(d.volume_label)})` : ""}</strong>
                <span class="pill pill-green">${esc(d.media_type)}</span>
                <span class="pill pill-muted">${esc(d.library_title)}</span>
                <span class="pill pill-amber">Prioridade ${d.composite_score}</span>
              </div>
              <button type="button" class="btn btn-sm btn-secondary" data-bench-path="${esc(d.library_path)}">⏱ Medir Velocidade</button>
            </div>
            <div class="progress-track"><span class="progress-fill ${d.used_percent >= 85 ? "red" : ""}" style="width:${d.used_percent}%"></span></div>
            <div class="row between wrap gap-sm muted" style="font-size:12px;">
              <span><strong>${d.free_gb.toFixed(1)} GB livres</strong> de ${d.total_gb.toFixed(0)} GB (${d.used_percent}%)</span>
              <span>Leitura ${d.read_mb_s || "—"} MB/s · Escrita ${d.write_mb_s || "—"} MB/s</span>
            </div>
          </div>`;
      })
      .join("");
  } catch (e) {
    box.innerHTML = `<div class="muted">${esc(e.message)}</div>`;
  }
}

async function loadLogs() {
  const box = document.getElementById("logs-container");
  try {
    const res = await api("/api/logs");
    const logs = res.logs || [];
    box.innerHTML = logs.length
      ? logs
          .map(
            (l) => `
          <div class="ep-mini-row">
            <div><span class="pill pill-muted">${esc(l.category)}</span> ${esc(l.message)}</div>
            <span class="muted" style="font-size:11px; white-space:nowrap;">${esc((l.created_at || "").replace("T", " "))}</span>
          </div>`
          )
          .join("")
      : `<div class="muted">Sem logs registrados.</div>`;
  } catch (e) {
    box.innerHTML = `<div class="muted">${esc(e.message)}</div>`;
  }
}

// === Simulator ===
const DEMO_SIM = [
  { title: "Severance.S02E04.2160p.ATVP.WEB-DL.DDP5.1.Atmos.HDR10Plus.H.265-NTb", size_gb: 5.8, seeders: 28 },
  { title: "Severance.S02E04.2160p.ATVP.WEB-DL.DDP5.1.Atmos.DV.HDR.H.265-FLUX", size_gb: 6.1, seeders: 45 },
  { title: "Severance.S02E04.2160p.ATVP.WEB-DL.DDP5.1.Atmos.DV.H.265-FLUX", size_gb: 5.9, seeders: 92 },
  { title: "Severance.S02E04.2160p.UHD.BluRay.REMUX.MULTI.HDR.TrueHD.HEVC-FraMeSToR", size_gb: 26.4, seeders: 18 },
  { title: "Severance.S02E04.2160p.WEBRip.HDR.x265-MiniMe", size_gb: 1.15, seeders: 64 },
];

function addSimRow(item = { title: "", size_gb: 5.5, seeders: 20 }) {
  const row = document.createElement("div");
  row.className = "sim-row";
  row.innerHTML = `
    <input type="text" class="sim-title" placeholder="Nome do release" value="${esc(item.title)}" />
    <input type="number" step="0.1" class="sim-size" placeholder="GB" value="${item.size_gb}" />
    <input type="number" class="sim-seeders" placeholder="Seeds" value="${item.seeders}" />
    <button type="button" class="btn btn-sm btn-secondary" data-remove-sim-row="1">✕</button>`;
  document.getElementById("sim-rows").appendChild(row);
}

async function runSimulator() {
  const rows = [...document.querySelectorAll("#sim-rows .sim-row")];
  const epStr = document.getElementById("sim-ep").value.trim().toUpperCase();
  const m = epStr.match(/S(\d+)E(\d+)/);
  const candidates = rows
    .map((r) => ({
      title: r.querySelector(".sim-title").value.trim(),
      size_gb: parseFloat(r.querySelector(".sim-size").value) || 0,
      seeders: parseInt(r.querySelector(".sim-seeders").value, 10) || 0,
    }))
    .filter((c) => c.title);

  try {
    const res = await api("/api/simulator/score", {
      method: "POST",
      body: JSON.stringify({
        show_title: document.getElementById("sim-show").value.trim() || "Show",
        season: m ? parseInt(m[1], 10) : 1,
        episode: m ? parseInt(m[2], 10) : 1,
        runtime_minutes: parseFloat(document.getElementById("sim-runtime").value) || 52,
        candidates,
      }),
    });
    document.getElementById("sim-results").innerHTML = `<div class="stack">${res.candidates
      .map((c) => {
        const isRejected = c.status === "rejected";
        return `
      <div class="ep-mini-row">
        <div class="row gap-sm" style="min-width:0; flex:1;">
          <div class="score-circle ${isRejected ? "score-low" : c.score >= 75 ? "score-high" : "score-mid"}">${isRejected ? "✗" : Math.round(c.score)}</div>
          <div style="min-width:0; flex:1;">
            <div style="font-weight:700; word-break:break-word;">${esc(c.title)}</div>
            <div class="row gap-xs wrap" style="margin-top:4px;">${resPill(c.parsed.resolution)} ${hdrPill(c.parsed.hdr_type)} <span class="pill pill-muted">${c.size_gb} GB</span> <span class="pill pill-muted">${c.seeders} seeds</span></div>
            ${c.rejection_reason ? `<div style="color:#fca5a5; font-size:11.5px; margin-top:3px;">${esc(c.rejection_reason)}</div>` : ""}
          </div>
        </div>
      </div>`;
      })
      .join("")}</div>`;
  } catch (e) {
    toast(e.message, "err");
  }
}

// === Plex OAuth PIN Flow ===
async function startPlexOAuth(statusTargetId = null) {
  try {
    const res = await api("/api/plex/oauth/start", { method: "POST" });
    window.open(res.auth_url, "_blank", "noopener");
    const statusEl = statusTargetId ? document.getElementById(statusTargetId) : null;
    if (statusEl) statusEl.textContent = "Aguardando autorização na aba do Plex...";
    toast("Autorize o Plex Curator na aba aberta do plex.tv!");

    clearInterval(state.oauthTimer);
    let tries = 0;
    state.oauthTimer = setInterval(async () => {
      tries += 1;
      if (tries > 60) {
        clearInterval(state.oauthTimer);
        return;
      }
      try {
        const poll = await api(`/api/plex/oauth/poll/${res.pin_id}`);
        if (poll.authorized) {
          clearInterval(state.oauthTimer);
          if (poll.reachable) {
            toast(`✓ Conectado ao Plex "${poll.server_name}"!`);
            if (statusEl) statusEl.textContent = `✓ Conectado a ${poll.server_name} (${poll.server_url})`;
          } else {
            toast(
              `Conta Plex conectada, mas o servidor "${poll.server_name}" não respondeu. Verifique se o Plex Media Server está aberto.`,
              "err"
            );
            if (statusEl) {
              statusEl.textContent = `⚠ Conta conectada, mas o Plex Media Server não respondeu em ${poll.server_url}. Abra o Plex Media Server e clique em Reconectar.`;
            }
          }
          await loadStatus();
          await loadConfig();
          loadHome(true);
          loadLibrary(true);
        }
      } catch {
        // continue polling
      }
    }, 2500);
  } catch (e) {
    toast(e.message, "err");
  }
}

// ==========================================================================
// DELEGATED EVENT WIRING
// ==========================================================================
document.addEventListener("click", async (e) => {
  // 1. Open local folder in Explorer
  const openBtn = e.target.closest("button[data-open-path]");
  if (openBtn) {
    e.stopPropagation();
    try {
      await api("/api/system/open-folder", {
        method: "POST",
        body: JSON.stringify({ path: openBtn.dataset.openPath }),
      });
    } catch (err) {
      toast(err.message, "err");
    }
    return;
  }

  // 2. Horizontal rail smooth scroll arrows
  const railArrow = e.target.closest("button[data-rail-step]");
  if (railArrow) {
    e.stopPropagation();
    const wrap = railArrow.closest(".rail-wrap");
    const track = wrap?.querySelector(".rail-track");
    if (track) {
      const step = parseInt(railArrow.dataset.railStep, 10) || 1;
      track.scrollBy({ left: step * Math.max(420, track.clientWidth * 0.78), behavior: "smooth" });
    }
    return;
  }

  // 3. Jump from Home genre/trending shelf straight into filtered Explorar
  const jumpGenre = e.target.closest("button[data-jump-explore-genre]");
  if (jumpGenre) {
    state.exploreCollection = "recommended";
    state.exploreGenre = jumpGenre.dataset.jumpExploreGenre || "";
    state.exploreFilter = "all";
    switchTab("explore", { skipExploreAuto: true });
    resetAndLoadExplore(false);
    return;
  }
  const jumpColl = e.target.closest("button[data-jump-explore-coll]");
  if (jumpColl) {
    state.exploreCollection = jumpColl.dataset.jumpExploreColl || "trending";
    state.exploreGenre = "";
    state.exploreFilter = "all";
    switchTab("explore", { skipExploreAuto: true });
    resetAndLoadExplore(false);
    return;
  }

  // 4. Navigation links & icon buttons
  const navBtn = e.target.closest("[data-nav]");
  if (navBtn) {
    switchTab(navBtn.dataset.nav);
    return;
  }

  // 5. Hero Carousel controls
  const heroStep = e.target.closest("button[data-hero-step]");
  if (heroStep) {
    e.stopPropagation();
    renderHeroSlide(state.heroIndex + parseInt(heroStep.dataset.heroStep, 10));
    startHeroCarouselTimer();
    return;
  }
  const heroToggle = e.target.closest("button[data-hero-toggle]");
  if (heroToggle) {
    e.stopPropagation();
    state.heroManualPause = !state.heroManualPause;
    renderHeroSlide(state.heroIndex);
    return;
  }
  const heroDot = e.target.closest("button[data-hero-dot]");
  if (heroDot) {
    e.stopPropagation();
    renderHeroSlide(parseInt(heroDot.dataset.heroDot, 10));
    startHeroCarouselTimer();
    return;
  }

  // 6. Card & Hero actions (Download / Open Downloads / Open Library / Detail)
  const actBtn = e.target.closest("button[data-action][data-card-id]");
  if (actBtn) {
    e.stopPropagation();
    const item = state.cards[actBtn.dataset.cardId];
    if (!item) return;
    if (actBtn.dataset.action === "download") {
      await triggerQuickDownload(actBtn, item);
    } else if (actBtn.dataset.action === "open-downloads") {
      closeSpotlight();
      openDownloadsDrawer();
    } else if (actBtn.dataset.action === "open-library") {
      closeSpotlight();
      focusItemInLibrary(item);
    } else {
      closeSpotlight();
      openDetailModal(item);
    }
    return;
  }

  // 7. Poster / Continue Watching card body click -> Full-Page Detail View
  const posterCard = e.target.closest(".poster-card[data-card-id], .cw-card[data-card-id]");
  if (posterCard) {
    const item = state.cards[posterCard.dataset.cardId];
    if (item) {
      closeSpotlight();
      openDetailModal(item);
    }
    return;
  }

  // 8. Library poster card -> Library Item Modal
  const libCard = e.target.closest(".poster-card[data-lib-open]");
  if (libCard) {
    const item = state.libItems[libCard.dataset.libOpen];
    if (item) openLibraryItemModal(item);
    return;
  }

  // 9. Library item deletion buttons
  const libDel = e.target.closest("button[data-lib-del]");
  if (libDel) {
    const target = state.libItems[libDel.dataset.libDel];
    if (target) await confirmDeleteLibraryTarget(target);
    return;
  }

  // 10. Download next episodes for an in-progress show
  const dlNext = e.target.closest("button[data-dl-next]");
  if (dlNext) {
    const runNext = async (allowWithoutVpn = false) => {
      dlNext.disabled = true;
      dlNext.textContent = "⏳ Buscando...";
      try {
        const res = await api("/api/shows/download-next", {
          method: "POST",
          body: JSON.stringify({
            show_rating_key: dlNext.dataset.dlNext,
            max_episodes: 3,
            allow_without_vpn: allowWithoutVpn,
          }),
        });
        toast(`${(res.started || []).length} episódio(s) iniciado(s) para ${res.title}!`);
        await loadDownloads(true);
        openDownloadsDrawer();
      } catch (err) {
        if (err.code === "VPN_REQUIRED" && !allowWithoutVpn) {
          const ok = await askDownloadWithoutVpn();
          if (ok) return runNext(true);
          return;
        }
        toast(err.message, "err");
      } finally {
        dlNext.disabled = false;
        dlNext.textContent = "⬇ Baixar Próximos";
      }
    };
    await runNext(false);
    return;
  }

  // 11. Download single missing/upgrade episode
  const dlNeed = e.target.closest("button[data-dl-need]");
  if (dlNeed) {
    const need = state.libItems[dlNeed.dataset.dlNeed];
    if (!need) return;
    const runSingle = async (allowWithoutVpn = false) => {
      dlNeed.disabled = true;
      dlNeed.textContent = "⏳...";
      try {
        await api(`/api/shows/download-episode${allowWithoutVpn ? "?allow_without_vpn=true" : ""}`, {
          method: "POST",
          body: JSON.stringify(need),
        });
        toast(`Download iniciado: ${need.show_title} S${String(need.season).padStart(2, "0")}E${String(need.episode).padStart(2, "0")}`);
        await loadDownloads(true);
        openDownloadsDrawer();
      } catch (err) {
        if (err.code === "VPN_REQUIRED" && !allowWithoutVpn) {
          const ok = await askDownloadWithoutVpn();
          if (ok) return runSingle(true);
          dlNeed.disabled = false;
          dlNeed.textContent = "⬇ Baixar";
          return;
        }
        toast(err.message, "err");
        dlNeed.disabled = false;
        dlNeed.textContent = "⬇ Baixar";
      }
    };
    await runSingle(false);
    return;
  }

  // 11b. Pause active download
  const pauseBtn = e.target.closest("button[data-pause-job]");
  if (pauseBtn) {
    const jobId = pauseBtn.dataset.pauseJob;
    pauseBtn.disabled = true;
    try {
      await api(`/api/downloads/${encodeURIComponent(jobId)}/pause`, { method: "POST" });
      toast("⏸ Download pausado.");
      await loadDownloads(false);
    } catch (err) {
      toast(err.message, "err");
      pauseBtn.disabled = false;
    }
    return;
  }

  // 12. Continue paused or VPN-paused download
  const resumeBtn = e.target.closest("button[data-resume-job]");
  if (resumeBtn) {
    const jobId = resumeBtn.dataset.resumeJob;
    const runResume = async (allowWithoutVpn = false) => {
      resumeBtn.disabled = true;
      try {
        await api(`/api/downloads/${encodeURIComponent(jobId)}/resume`, {
          method: "POST",
          body: JSON.stringify({ allow_without_vpn: allowWithoutVpn }),
        });
        toast("▶ Download continuando!");
        await loadDownloads(true);
      } catch (err) {
        if (err.code === "VPN_REQUIRED" && !allowWithoutVpn) {
          const ok = await askDownloadWithoutVpn(
            "Sua VPN ainda está desconectada. Deseja continuar este download mesmo assim sem VPN?"
          );
          if (ok) return runResume(true);
        } else {
          toast(err.message, "err");
        }
        resumeBtn.disabled = false;
      }
    };
    await runResume(false);
    return;
  }

  // 13. Cancel download job
  const cancelBtn = e.target.closest("button[data-cancel-job]");
  if (cancelBtn) {
    try {
      await api(`/api/downloads/${encodeURIComponent(cancelBtn.dataset.cancelJob)}/cancel`, { method: "POST" });
      toast("Download cancelado e arquivos parciais limpos.");
      await loadDownloads(true);
      await loadStatus();
    } catch (err) {
      toast(err.message, "err");
    }
    return;
  }

  // 13b. Restart cancelled or failed download job
  const restartBtn = e.target.closest("button[data-restart-job]");
  if (restartBtn) {
    const jobId = restartBtn.dataset.restartJob;
    const runRestart = async (allowWithoutVpn = false) => {
      restartBtn.disabled = true;
      restartBtn.textContent = "⏳ Reiniciando...";
      try {
        await api(`/api/downloads/${encodeURIComponent(jobId)}/restart`, {
          method: "POST",
          body: JSON.stringify({ allow_without_vpn: allowWithoutVpn }),
        });
        toast("↻ Download reiniciado!");
        await loadDownloads(true);
        await loadStatus();
      } catch (err) {
        if (err.code === "VPN_REQUIRED" && !allowWithoutVpn) {
          const ok = await askDownloadWithoutVpn(
            "Nenhuma VPN ativa detectada. Deseja reiniciar este download mesmo assim sem VPN?"
          );
          if (ok) return runRestart(true);
        } else {
          toast(err.message, "err");
        }
        restartBtn.disabled = false;
        restartBtn.textContent = "↻ Reiniciar download";
      }
    };
    await runRestart(false);
    return;
  }

  // 14. Switch Version
  const switchBtn = e.target.closest("button[data-switch-job]");
  if (switchBtn) {
    openSwitchVersionModal(switchBtn.dataset.switchJob);
    return;
  }

  const pickBtn = e.target.closest("button[data-pick-version]");
  if (pickBtn) {
    const runSwitch = async (allowWithoutVpn = false) => {
      pickBtn.disabled = true;
      pickBtn.textContent = "Trocando...";
      try {
        await api(`/api/downloads/${encodeURIComponent(pickBtn.dataset.pickVersion)}/switch-version`, {
          method: "POST",
          body: JSON.stringify({
            candidate_id: pickBtn.dataset.candId,
            allow_without_vpn: allowWithoutVpn,
          }),
        });
        toast("✓ Versão trocada! Novo download iniciado.");
        document.getElementById("switch-modal").classList.add("hidden");
        await loadDownloads(true);
      } catch (err) {
        if (err.code === "VPN_REQUIRED" && !allowWithoutVpn) {
          const ok = await askDownloadWithoutVpn();
          if (ok) return runSwitch(true);
        } else {
          toast(err.message, "err");
        }
        pickBtn.disabled = false;
        pickBtn.textContent = "Escolher";
      }
    };
    await runSwitch(false);
    return;
  }

  // 14b. Pick one of the Top-3 Download Options
  const pickHomeOpt = e.target.closest("button[data-pick-home-opt]");
  if (pickHomeOpt && _pickerContext) {
    const candId = pickHomeOpt.dataset.pickHomeOpt;
    const remember = Boolean(document.getElementById("chk-picker-auto-best")?.checked);
    await executeDirectDownload(pickHomeOpt, _pickerContext.item, {
      chosenCandidateId: candId,
      chosenNeedKey: _pickerContext.needKey,
      rememberAutoPick: remember,
    });
    return;
  }

  // 15. Inbox cleanup item & series bulk actions
  const clItem = e.target.closest("button[data-clean-item]");
  if (clItem) {
    const safe = clItem.dataset.cleanSafe;
    const chk = safe ? document.getElementById(`chk-${safe}`) : null;
    try {
      const res = await api("/api/cleanup/resolve", {
        method: "POST",
        body: JSON.stringify({
          item_id: clItem.dataset.cleanItem,
          action: clItem.dataset.cleanAct,
          dont_ask_again_for_series: Boolean(chk && chk.checked),
        }),
      });
      toast(
        clItem.dataset.cleanAct === "delete"
          ? `✓ ${res.deleted_count} arquivo(s) deletado(s) (${res.freed_gb} GB liberados).`
          : "Arquivo mantido no disco."
      );
      await loadInbox();
      await loadStatus();
    } catch (err) {
      toast(err.message, "err");
    }
    return;
  }

  const clSer = e.target.closest("button[data-clean-series]");
  if (clSer) {
    const act = clSer.dataset.cleanAct || "delete";
    const season = clSer.dataset.cleanSeason ? parseInt(clSer.dataset.cleanSeason, 10) : null;
    if (act === "delete" && !confirm("Confirmar exclusão dos episódios assistidos selecionados?")) return;
    const chk = document.getElementById(`chk-${clSer.dataset.cleanSafe}`);
    try {
      const res = await api("/api/cleanup/resolve-series", {
        method: "POST",
        body: JSON.stringify({
          series_key: clSer.dataset.cleanSeries,
          action: act,
          season,
          dont_ask_again_for_series: Boolean(chk && chk.checked),
        }),
      });
      toast(
        act === "delete"
          ? `✓ ${res.deleted_count} episódio(s) deletado(s) (${res.freed_gb} GB liberados).`
          : `${res.kept_count} episódio(s) mantido(s).`
      );
      await loadInbox();
      await loadStatus();
    } catch (err) {
      toast(err.message, "err");
    }
    return;
  }

  // 16. Quality preset cards
  const presetCard = e.target.closest("#quality-preset-grid .preset-card");
  if (presetCard) {
    try {
      await api("/api/config/preset", {
        method: "POST",
        body: JSON.stringify({ quality_preset: presetCard.dataset.preset }),
      });
      toast("✓ Perfil de qualidade aplicado!");
      await loadConfig();
    } catch (err) {
      toast(err.message, "err");
    }
    return;
  }

  // 17. Explorar Genre Pill Click
  const gPill = e.target.closest("#explore-genre-bar .genre-pill");
  if (gPill) {
    state.exploreGenre = gPill.dataset.egenre || "";
    resetAndLoadExplore(false);
    return;
  }

  // 18. Remove simulator row (CSP-safe without inline onclick)
  const rmSim = e.target.closest("button[data-remove-sim-row]");
  if (rmSim) {
    rmSim.parentElement?.remove();
    return;
  }

  // 18b. Re-discover reachable Plex Media Server automatically
  const redirPlex = e.target.closest("button[data-rediscover-plex]");
  if (redirPlex) {
    const orig = redirPlex.textContent;
    redirPlex.disabled = true;
    redirPlex.textContent = "⏳ Procurando Plex...";
    try {
      const r = await api("/api/plex/rediscover", { method: "POST" });
      toast(r.message, r.ok ? "ok" : "err");
      await loadStatus();
      await loadConfig();
      if (r.ok) {
        loadHome(true);
        loadLibrary(true);
      }
    } catch (err) {
      toast(err.message, "err");
    } finally {
      redirPlex.disabled = false;
      redirPlex.textContent = orig;
    }
    return;
  }

  // 19. Disk benchmark
  const benchBtn = e.target.closest("button[data-bench-path]");
  if (benchBtn) {
    benchBtn.disabled = true;
    benchBtn.textContent = "Medindo...";
    try {
      const res = await api("/api/disks/benchmark", {
        method: "POST",
        body: JSON.stringify({ library_path: benchBtn.dataset.benchPath }),
      });
      toast(`✓ Benchmark: Leitura ${res.disk.read_mb_s} MB/s · Escrita ${res.disk.write_mb_s} MB/s`);
      await loadDisks(false);
    } catch (err) {
      toast(err.message, "err");
      benchBtn.disabled = false;
      benchBtn.textContent = "⏱ Medir Velocidade";
    }
  }
});

// ==========================================================================
// STATIC CONTROLS & KEYBOARD SHORTCUTS
// ==========================================================================
document.getElementById("btn-open-spotlight").addEventListener("click", openSpotlight);
document.getElementById("btn-close-spotlight").addEventListener("click", closeSpotlight);
document.getElementById("spotlight-modal").addEventListener("click", (e) => {
  if (e.target.id === "spotlight-modal") closeSpotlight();
});
document.getElementById("spotlight-input").addEventListener("input", (e) => {
  clearTimeout(_spotlightDebounce);
  _spotlightDebounce = setTimeout(() => runSpotlightSearch(e.target.value), 380);
});
document.getElementById("spotlight-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    clearTimeout(_spotlightDebounce);
    runSpotlightSearch(e.target.value);
  }
});
document.querySelectorAll("#spotlight-filter .seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#spotlight-filter .seg-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.spotlightFilter = btn.dataset.sfilter;
    renderSpotlightResults();
  });
});

// Downloads drawer
document.getElementById("btn-open-downloads").addEventListener("click", openDownloadsDrawer);
document.getElementById("floating-dl-pill").addEventListener("click", openDownloadsDrawer);
document.getElementById("btn-close-downloads").addEventListener("click", closeDownloadsDrawer);
document.getElementById("downloads-drawer").addEventListener("click", (e) => {
  if (e.target.id === "downloads-drawer") closeDownloadsDrawer();
});
document.getElementById("btn-sync-downloads").addEventListener("click", async () => {
  await api("/api/downloads/sync", { method: "POST" });
  await loadDownloads(false);
  toast("Downloads sincronizados.");
});

// Top-3 Download Picker Modal close
document.getElementById("btn-close-picker")?.addEventListener("click", closeDownloadPicker);
document.getElementById("btn-cancel-picker")?.addEventListener("click", closeDownloadPicker);
document.getElementById("download-picker-modal")?.addEventListener("click", (e) => {
  if (e.target.id === "download-picker-modal") closeDownloadPicker();
});

// Detail Page Controls
document.getElementById("btn-close-detail").addEventListener("click", () => closeDetailModal({ fromCloseBtn: true }));
document.getElementById("btn-detail-back").addEventListener("click", () => stepBackDetailModal());
document.getElementById("btn-close-trailer").addEventListener("click", () => stopDetailTrailer(true));

// Browser & Mouse Back Button Support (popstate)
window.addEventListener("popstate", (e) => {
  if (window._pcIgnoreNextPop) {
    window._pcIgnoreNextPop = false;
    return;
  }
  const st = e.state;
  if (window.handleDetailPopState && window.handleDetailPopState(st)) {
    return;
  }
  if (st && st.pcView === "tab" && st.tab) {
    switchTab(st.tab, { fromPopState: true });
  } else if (state.tab !== "home") {
    switchTab("home", { fromPopState: true });
  }
});

// Library & Switch modals
document.getElementById("btn-close-lib-modal").addEventListener("click", () =>
  document.getElementById("library-modal").classList.add("hidden")
);
document.getElementById("library-modal").addEventListener("click", (e) => {
  if (e.target.id === "library-modal") e.target.classList.add("hidden");
});
document.getElementById("btn-close-switch").addEventListener("click", () =>
  document.getElementById("switch-modal").classList.add("hidden")
);
document.getElementById("switch-modal").addEventListener("click", (e) => {
  if (e.target.id === "switch-modal") e.target.classList.add("hidden");
});

// Explorar Controls (Collections, Type, Sort, Star Rating Slider)
document.querySelectorAll("#explore-collection-tabs .col-tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.exploreCollection = btn.dataset.ecoll || "recommended";
    resetAndLoadExplore(false);
  });
});
document.querySelectorAll("#explore-type-filter .seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.exploreFilter = btn.dataset.filter || "all";
    resetAndLoadExplore(false);
  });
});
document.querySelectorAll("#explore-sort-bar .sort-pill").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.exploreSort = btn.dataset.esort || "recommended";
    resetAndLoadExplore(false);
  });
});
let _ratingSliderTimer = null;
document.getElementById("explore-min-rating").addEventListener("input", (e) => {
  const val = parseFloat(e.target.value) || 0;
  document.getElementById("explore-min-rating-label").textContent = val > 0 ? `${val.toFixed(1)}+` : "Todas";
  clearTimeout(_ratingSliderTimer);
  _ratingSliderTimer = setTimeout(() => {
    state.exploreMinRating = val;
    resetAndLoadExplore(false);
  }, 240);
});
document.getElementById("btn-refresh-explore").addEventListener("click", () => resetAndLoadExplore(true));
document.getElementById("btn-explore-more").addEventListener("click", () => loadNextExplorePage());

// Library filters
document.querySelectorAll("#library-scope-filter .seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#library-scope-filter .seg-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.libraryFilter = btn.dataset.lfilter;
    renderLibrary();
  });
});
document.getElementById("library-filter-input").addEventListener("input", (e) => {
  state.libraryQuery = e.target.value;
  renderLibrary();
});
document.getElementById("btn-refresh-library").addEventListener("click", () => loadLibrary(true));

// Inbox maintenance
document.getElementById("btn-run-maintenance").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = "Verificando...";
  try {
    const res = await api("/api/maintenance/run", { method: "POST" });
    toast(`Verificação concluída: ${res.buffer.downloads_started} ep(s) no buffer · ${res.cleanup.pending_confirmation} para limpeza.`);
    await loadInbox();
    await loadStatus();
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "⚡ Verificar Agora";
  }
});

// Settings Quick Toggles
document.getElementById("quick-samsung-tv").addEventListener("change", async (e) => {
  await api("/api/config/preset", {
    method: "POST",
    body: JSON.stringify({ tv_brand: e.target.checked ? "samsung" : "other" }),
  });
  toast(e.target.checked ? "✓ Proteção TV Samsung (bloqueio DoVi-Only) ativada." : "Modo TV genérica ativado.");
  loadConfig();
});
document.getElementById("quick-engine-select").addEventListener("change", async (e) => {
  await api("/api/config/preset", {
    method: "POST",
    body: JSON.stringify({ download_engine: e.target.value }),
  });
  toast("✓ Motor de download atualizado.");
  loadStatus();
});
document.getElementById("quick-require-vpn").addEventListener("change", async (e) => {
  await api("/api/config/preset", {
    method: "POST",
    body: JSON.stringify({ require_vpn: e.target.checked }),
  });
  toast(
    e.target.checked
      ? "🔒 Proteção de VPN ativada (sockets vinculados à VPN)."
      : "⚠ Proteção de VPN desativada (downloads liberados sem VPN)."
  );
  await loadStatus();
  await loadDownloads(true);
});

document.getElementById("btn-next-ep-no")?.addEventListener("click", () => closeNextEpisodesModal(false));
document.getElementById("btn-close-next-ep")?.addEventListener("click", () => closeNextEpisodesModal(false));
document.getElementById("btn-next-ep-yes")?.addEventListener("click", () => closeNextEpisodesModal(true));
document.getElementById("next-episodes-modal")?.addEventListener("click", (e) => {
  if (e.target.id === "next-episodes-modal") closeNextEpisodesModal(false);
});

document.getElementById("btn-vpn-cancel").addEventListener("click", () => closeVpnConfirm(false));
document.getElementById("btn-close-vpn-modal").addEventListener("click", () => closeVpnConfirm(false));
document.getElementById("btn-vpn-proceed").addEventListener("click", () => closeVpnConfirm(true));
document.getElementById("vpn-confirm-modal").addEventListener("click", (e) => {
  if (e.target.id === "vpn-confirm-modal") closeVpnConfirm(false);
});
document.getElementById("quick-auto-pick-best")?.addEventListener("change", async (e) => {
  await api("/api/config/preset", {
    method: "POST",
    body: JSON.stringify({ auto_pick_best_torrent: e.target.checked }),
  });
  if (state.config?.automation) {
    state.config.automation.auto_pick_best_torrent = e.target.checked;
  }
  toast(
    e.target.checked
      ? "⚡ Seleção automática ativada (pula a escolha das 3 opções)."
      : "✓ Tela de escolha das 3 opções de download ativada."
  );
});
document.getElementById("quick-smart-buffer").addEventListener("change", async (e) => {
  await api("/api/config/preset", {
    method: "POST",
    body: JSON.stringify({ enable_smart_buffer: e.target.checked }),
  });
  toast(e.target.checked ? "✓ Buffer Inteligente +2 ativado." : "Buffer Inteligente pausado.");
});
document.getElementById("quick-watched-cleanup").addEventListener("change", async (e) => {
  await api("/api/config/preset", {
    method: "POST",
    body: JSON.stringify({ enable_watched_cleanup: e.target.checked }),
  });
  toast(e.target.checked ? "✓ Sugestões de limpeza (+2 dias) ativadas." : "Limpeza automática desativada.");
});
document.getElementById("quick-auto-install-updates")?.addEventListener("change", async (e) => {
  await api("/api/config/preset", {
    method: "POST",
    body: JSON.stringify({ auto_install_updates: e.target.checked }),
  });
  toast(
    e.target.checked
      ? "✓ Atualização automática ativada (baixa e instala novas versões sozinho)."
      : "✓ Atualização manual ativada (você decide quando baixar e instalar)."
  );
});
document.getElementById("quick-win-startup").addEventListener("change", async (e) => {
  try {
    await api("/api/system/startup", { method: "POST", body: JSON.stringify({ enabled: e.target.checked }) });
    toast(e.target.checked ? "✓ Plex Curator iniciará junto com o Windows." : "Inicialização com o Windows desativada.");
  } catch (err) {
    toast(err.message, "err");
  }
});

document.getElementById("btn-plex-oauth").addEventListener("click", () => startPlexOAuth());
document.getElementById("btn-autodetect").addEventListener("click", async () => {
  try {
    const res = await api("/api/config/autodetect", { method: "POST" });
    toast(res.report?.plex?.message || "Auto-detecção concluída!");
    await loadConfig();
    await loadStatus();
  } catch (e) {
    toast(e.message, "err");
  }
});
document.getElementById("btn-test-plex").addEventListener("click", async () => {
  const r = await api("/api/test/plex", { method: "POST" });
  toast(r.message, r.ok ? "ok" : "err");
});
document.getElementById("btn-test-indexer").addEventListener("click", async () => {
  const r = await api("/api/test/indexer", { method: "POST" });
  toast(r.message, r.ok ? "ok" : "err");
});
document.getElementById("btn-test-engine").addEventListener("click", async () => {
  const eng = document.getElementById("quick-engine-select").value;
  const r = await api(eng === "qbittorrent" ? "/api/test/qbittorrent" : "/api/test/embedded", { method: "POST" });
  toast(r.message, r.ok ? "ok" : "err");
});
document.getElementById("btn-save-advanced").addEventListener("click", saveAdvancedConfig);
document.getElementById("btn-save-quality")?.addEventListener("click", saveAdvancedConfig);
document.getElementById("btn-refresh-disks").addEventListener("click", () => loadDisks(true));
document.getElementById("btn-refresh-logs").addEventListener("click", loadLogs);
document.getElementById("cfg-d-wfree").addEventListener("input", (e) => {
  document.getElementById("lbl-w-free").textContent = `${e.target.value}%`;
});

document.querySelectorAll("#adv-subtabs .seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#adv-subtabs .seg-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const target = btn.dataset.adv;
    document.querySelectorAll(".adv-panel").forEach((p) => p.classList.toggle("hidden", p.id !== `adv-${target}`));
    if (target === "disks") loadDisks(false);
    if (target === "logs") loadLogs();
  });
});

document.getElementById("btn-sim-add").addEventListener("click", () => addSimRow());
document.getElementById("btn-sim-run").addEventListener("click", runSimulator);

document.getElementById("btn-check-updates").addEventListener("click", async () => {
  try {
    const r = await api("/api/update/check");
    toast(r.message, "ok");
    document.getElementById("upd-status-text").textContent = r.message;
    loadStatus();
  } catch (e) {
    toast(e.message, "err");
  }
});
document.getElementById("btn-apply-update").addEventListener("click", async (e) => {
  e.currentTarget.disabled = true;
  e.currentTarget.textContent = "Baixando...";
  try {
    const r = await api("/api/update/apply", { method: "POST" });
    toast(r.message);
  } catch (err) {
    toast(err.message, "err");
    e.currentTarget.disabled = false;
    e.currentTarget.textContent = "⬇ Atualizar Agora";
  }
});

// Onboarding Wizard
document.getElementById("btn-open-wizard").addEventListener("click", () =>
  document.getElementById("onboarding-modal").classList.remove("hidden")
);
document.getElementById("btn-close-wizard").addEventListener("click", () =>
  document.getElementById("onboarding-modal").classList.add("hidden")
);
document.getElementById("wiz-btn-oauth").addEventListener("click", () => startPlexOAuth("wiz-plex-status"));
document.getElementById("wiz-btn-detect").addEventListener("click", async () => {
  const res = await api("/api/config/autodetect", { method: "POST" });
  document.getElementById("wiz-plex-status").textContent = res.report?.plex?.message || "Concluído!";
  await loadStatus();
});
document.getElementById("btn-wiz-finish").addEventListener("click", async () => {
  try {
    await api("/api/onboarding/complete", {
      method: "POST",
      body: JSON.stringify({
        tv_brand: document.getElementById("wiz-tv").value,
        quality_preset: document.getElementById("wiz-quality").value,
        download_engine: document.getElementById("wiz-engine").value,
        enable_cleanup: document.getElementById("wiz-cleanup").checked,
        enable_windows_startup: document.getElementById("wiz-startup").checked,
      }),
    });
    document.getElementById("onboarding-modal").classList.add("hidden");
    toast("✓ Tudo pronto! Aproveite o Plex Curator.");
    await loadStatus();
    loadHome(true);
  } catch (e) {
    toast(e.message, "err");
  }
});

// Keyboard shortcuts: Ctrl+K & Escape
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    openSpotlight();
  } else if (e.key === "Escape") {
    closeSpotlight();
    closeDownloadPicker();
    closeDetailModal({ fromCloseBtn: true });
    closeDownloadsDrawer();
    document.getElementById("library-modal").classList.add("hidden");
    document.getElementById("switch-modal").classList.add("hidden");
    document.getElementById("onboarding-modal").classList.add("hidden");
    closeNextEpisodesModal(false);
    closeVpnConfirm(false);
  }
});

// === Bootstrap ===
(async function init() {
  try {
    window.history.replaceState({ pcView: "tab", tab: "home" }, "");
  } catch {
    // ignore
  }
  DEMO_SIM.forEach(addSimRow);
  setupExploreInfiniteScroll();
  syncTopbarAppearance();
  await loadStatus();
  loadConfig();
  loadHome(false);
  loadDownloads(false);
  // Preload library storage quietly in background so "No Plex" / episode badges are 100% instant
  api("/api/library/storage")
    .then((st) => {
      state.storage = st;
    })
    .catch(() => {});

  setInterval(() => {
    if (document.hidden) return;
    if (hasActiveJobs() || state.drawerOpen) {
      loadDownloads(true);
    }
  }, 2000);

  setInterval(() => {
    if (document.hidden) return;
    loadStatus();
  }, 12000);
})();
