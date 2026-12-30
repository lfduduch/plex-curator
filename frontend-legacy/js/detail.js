/* ==========================================================================
   Plex Curator — Full-Page Immersive Detail Controller (Ref #2 + #3 Blend)
   Handles backdrop hero, inline YouTube trailer (with strict AbortController),
   critic aggregator ratings, seasons & 16:9 episodes, circular cast avatars,
   technical sheet, recent critic reviews, similar titles & back-stack.
   ========================================================================== */

(function () {
  const _detailCache = new Map();
  const _seasonCache = new Map();
  let _detailStack = [];
  let _detailReqId = 0;
  let _detailAbort = null;
  let _trailerReqId = 0;
  let _trailerAbort = null;
  let _activeDetails = null;
  let _savedScrollY = 0;
  let _pushedHistoryDepth = 0;

  function _serializeHistoryItem(item) {
    if (!item || typeof item !== "object") return null;
    return {
      title: item.title || "",
      original_title: item.original_title || "",
      year: item.year || null,
      media_type: item.media_type || "movie",
      rating_key: item.rating_key || "",
      guid_id: item.guid_id || "",
      imdb_id: item.imdb_id || "",
      poster_url: item.poster_url || "",
      art_url: item.art_url || "",
      thumb_path: item.thumb_path || "",
      summary: item.summary || "",
      genres: Array.isArray(item.genres) ? item.genres.slice(0, 6) : [],
      ratings: item.ratings || null,
      imdb_rating: item.imdb_rating ?? null,
      rt_critic: item.rt_critic ?? null,
      rt_audience: item.rt_audience ?? null,
      is_upcoming: Boolean(item.is_upcoming),
      release_date_br: item.release_date_br || "",
      release_date_full_br: item.release_date_full_br || "",
      countdown_label: item.countdown_label || "",
      release_channel: item.release_channel || "",
      release_channel_label: item.release_channel_label || "",
      release_provider: item.release_provider || "",
      season_label: item.season_label || "",
      in_library: Boolean(item.in_library),
      in_plex: Boolean(item.in_plex),
    };
  }

  function _initials(name) {
    const parts = String(name || "?").trim().split(/\s+/);
    const raw = ((parts[0]?.[0] || "") + (parts[1]?.[0] || "")).toUpperCase();
    return raw.replace(/[^A-Z0-9À-ÖØ-Þ]/g, "") || "?";
  }

  function _fmtRuntime(mins) {
    const m = parseInt(mins, 10);
    if (!m || m <= 0) return "";
    if (m < 60) return `${m}min`;
    const h = Math.floor(m / 60);
    const rem = m % 60;
    return rem ? `${h}h ${rem}min` : `${h}h`;
  }

  function _safeHttpUrl(url) {
    const s = String(url || "").trim();
    if (s.startsWith("http://") || s.startsWith("https://")) return s;
    return "";
  }

  function stopDetailTrailer(hideTheater = true) {
    _trailerReqId += 1;
    if (_trailerAbort) {
      _trailerAbort.abort();
      _trailerAbort = null;
    }
    const theater = document.getElementById("detail-trailer-theater");
    const box = document.getElementById("detail-trailer-box");
    const ytLink = document.getElementById("detail-yt-link");
    if (box) {
      box.querySelectorAll("iframe").forEach((fr) => {
        try {
          fr.src = "about:blank";
        } catch {
          // ignore cross-origin
        }
      });
      box.innerHTML = "";
    }
    if (ytLink) ytLink.classList.add("hidden");
    if (hideTheater && theater) theater.classList.add("hidden");
  }

  async function openDetailTrailer(item) {
    stopDetailTrailer(false);
    const theater = document.getElementById("detail-trailer-theater");
    const box = document.getElementById("detail-trailer-box");
    const ytLink = document.getElementById("detail-yt-link");
    const page = document.getElementById("detail-page");
    if (!theater || !box || !page || page.classList.contains("hidden")) return;

    const reqId = ++_trailerReqId;
    const ctrl = new AbortController();
    _trailerAbort = ctrl;

    theater.classList.remove("hidden");
    box.innerHTML = `<div class="empty-state" style="height:100%; display:grid; place-items:center; border:none;">Carregando trailer oficial...</div>`;
    theater.scrollIntoView({ behavior: "smooth", block: "center" });

    try {
      const qs = new URLSearchParams({
        title: item.title,
        media_type: item.media_type || "movie",
        ...(item.year ? { year: String(item.year) } : {}),
      });
      const tr = await api(`/api/trailer?${qs.toString()}`, { signal: ctrl.signal });
      if (_trailerReqId !== reqId || page.classList.contains("hidden") || theater.classList.contains("hidden")) {
        return;
      }
      if (tr.embed_url && _safeHttpUrl(tr.embed_url)) {
        box.innerHTML = `<iframe src="${esc(tr.embed_url)}" title="${esc(`Trailer de ${item.title || "vídeo"}`)}" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe>`;
      } else {
        box.innerHTML = `<div class="empty-state" style="height:100%; display:grid; place-items:center; border:none;">Trailer incorporado indisponível. Use o botão "Abrir no YouTube".</div>`;
      }
      if (tr.watch_url && _safeHttpUrl(tr.watch_url)) {
        ytLink.href = tr.watch_url;
        ytLink.classList.remove("hidden");
      }
    } catch (err) {
      if (err?.name === "AbortError" || _trailerReqId !== reqId || page.classList.contains("hidden")) {
        return;
      }
      box.innerHTML = `<div class="empty-state" style="height:100%; display:grid; place-items:center; border:none;">Não foi possível carregar o trailer agora.</div>`;
    } finally {
      if (_trailerAbort === ctrl) _trailerAbort = null;
    }
  }

  function _getLocalEpisodeStatusMap(showTitle) {
    const map = new Map(); // "S:E" -> { watched, file_path }
    const norm = normTitle(showTitle);
    const st = state.storage;
    if (!st || !norm) return map;
    const sh = (st.shows || []).find(
      (s) => normTitle(s.title) === norm || normTitle(s.original_title) === norm
    );
    if (!sh) return map;
    for (const sea of sh.seasons || []) {
      for (const ep of sea.episodes || []) {
        const key = `${ep.season}:${ep.episode}`;
        map.set(key, {
          watched: Boolean(ep.watched),
          file_path: ep.files?.[0]?.path || null,
        });
      }
    }
    return map;
  }

  function _renderEpisodesGrid(showTitle, episodes) {
    const grid = document.getElementById("detail-episodes-grid");
    if (!grid) return;
    if (!episodes || !episodes.length) {
      grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">Nenhum episódio detalhado disponível para esta temporada ainda.</div>`;
      return;
    }
    const localMap = _getLocalEpisodeStatusMap(showTitle);
    grid.innerHTML = episodes
      .map((ep) => {
        const key = `${ep.season}:${ep.episode}`;
        const local = localMap.get(key);
        const durTxt = _fmtRuntime(ep.duration_minutes);
        const thumbUrl = _safeHttpUrl(ep.thumb);
        const badgeHtml = local
          ? local.watched
            ? `<span class="poster-chip green">✓ Assistido</span>`
            : `<span class="poster-chip green">✓ No Plex</span>`
          : "";

        return `
          <article class="ep-card">
            <div class="ep-still">
              ${
                thumbUrl
                  ? `<img src="${esc(thumbUrl)}" alt="${esc(ep.title)}" loading="lazy" />`
                  : `<div class="ep-still-fallback">S${String(ep.season).padStart(2, "0")}E${String(ep.episode).padStart(2, "0")}</div>`
              }
              ${badgeHtml ? `<div class="ep-still-badge">${badgeHtml}</div>` : ""}
            </div>
            <div class="ep-card-body">
              <div class="ep-card-head">
                <span class="ep-card-num">Episódio ${ep.episode}</span>
                ${durTxt ? `<span class="ep-card-dur">⏱ ${esc(durTxt)}</span>` : ""}
              </div>
              <div class="ep-card-title">${esc(ep.title || `Episódio ${ep.episode}`)}</div>
              ${ep.summary ? `<p class="ep-card-summary">${esc(ep.summary)}</p>` : ""}
              ${
                local?.file_path
                  ? `<div style="margin-top:auto; padding-top:6px;"><button type="button" class="btn btn-sm btn-secondary" data-open-path="${esc(local.file_path)}">📂 Abrir Pasta</button></div>`
                  : ""
              }
            </div>
          </article>`;
      })
      .join("");
  }

  async function _loadSeasonEpisodes(seasonKey, showTitle, seasonNumber, reqId) {
    const grid = document.getElementById("detail-episodes-grid");
    if (!grid) return;
    const cached = _seasonCache.get(seasonKey);
    if (cached) {
      _renderEpisodesGrid(showTitle, cached);
      return;
    }
    grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;"><span class="spinner" style="display:inline-block; vertical-align:middle; margin-right:8px;"></span>Carregando episódios da Temporada ${seasonNumber}...</div>`;
    try {
      const qs = new URLSearchParams({
        season_key: seasonKey,
        show_title: showTitle,
        season_number: String(seasonNumber),
      });
      const res = await api(`/api/details/season?${qs.toString()}`);
      if (_detailReqId !== reqId) return;
      const eps = res.episodes || [];
      _seasonCache.set(seasonKey, eps);
      _renderEpisodesGrid(showTitle, eps);
    } catch {
      if (_detailReqId !== reqId) return;
      grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">Não foi possível carregar os episódios desta temporada.</div>`;
    }
  }

  function _renderRatingsStrip(details) {
    const strip = document.getElementById("detail-ratings-strip");
    if (!strip) return;
    const r = details.ratings || {};
    const imdbVal = r.imdb ?? details.imdb_rating;
    const rtCVal = r.rt_critic ?? details.rt_critic;
    const rtAVal = r.rt_audience ?? details.rt_audience;
    const tmdbVal = r.tmdb;

    const urls = details.aggregator_urls || {};
    const titleQuery = encodeURIComponent(details.original_title || details.title || "");
    const imdbUrl =
      _safeHttpUrl(urls.imdb) ||
      (details.imdb_id
        ? `https://www.imdb.com/title/${encodeURIComponent(details.imdb_id)}/`
        : titleQuery
        ? `https://www.imdb.com/find/?q=${titleQuery}`
        : "");
    const rtUrl =
      _safeHttpUrl(urls.rotten_tomatoes) ||
      (titleQuery ? `https://www.rottentomatoes.com/search?search=${titleQuery}` : "");
    const tmdbUrl =
      _safeHttpUrl(urls.tmdb) ||
      (titleQuery ? `https://www.themoviedb.org/search?query=${titleQuery}` : "");

    const makeBox = (url, titleHint, iconHtml, scoreHtml, labelText) => {
      const inner = `
        ${iconHtml}
        <div>
          ${scoreHtml}
          <div class="rating-box-label">${esc(labelText)}${url ? ' <span class="rating-ext-icon">↗</span>' : ""}</div>
        </div>`;
      if (url) {
        return `<a class="rating-box rating-box-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer" title="${esc(titleHint)}">${inner}</a>`;
      }
      return `<div class="rating-box">${inner}</div>`;
    };

    const boxes = [];
    if (imdbVal != null) {
      boxes.push(
        makeBox(
          imdbUrl,
          "Abrir no IMDb",
          `<span style="font-size:20px; color:#f5c518;">★</span>`,
          `<div class="rating-box-score" style="color:#f5c518;">${Number(imdbVal).toFixed(1)}<span style="font-size:12px; color:var(--muted);">/10</span></div>`,
          "IMDb"
        )
      );
    }
    if (rtCVal != null) {
      boxes.push(
        makeBox(
          rtUrl,
          "Abrir no Rotten Tomatoes",
          `<span style="font-size:20px;">🍅</span>`,
          `<div class="rating-box-score" style="color:#ff8066;">${rtCVal}%</div>`,
          "Rotten Crítica"
        )
      );
    }
    if (rtAVal != null) {
      boxes.push(
        makeBox(
          rtUrl,
          "Abrir no Rotten Tomatoes",
          `<span style="font-size:20px;">🍿</span>`,
          `<div class="rating-box-score" style="color:#7dd3fc;">${rtAVal}%</div>`,
          "RT Audiência"
        )
      );
    }
    if (tmdbVal != null) {
      const tmdbPct = Number(tmdbVal) <= 10 ? Math.round(Number(tmdbVal) * 10) : Math.round(Number(tmdbVal));
      boxes.push(
        makeBox(
          tmdbUrl,
          "Abrir no TMDB",
          `<span style="font-size:18px; color:#4ade80;">●</span>`,
          `<div class="rating-box-score" style="color:#86efac;">${tmdbPct}%</div>`,
          "TMDB"
        )
      );
    }
    if (!boxes.length) {
      strip.classList.add("hidden");
      return;
    }
    strip.classList.remove("hidden");
    strip.innerHTML = `
      <div style="width:100%;">
        <div class="row-between" style="flex-wrap:wrap; gap:6px;">
          <div style="font-size:12px; font-weight:800; text-transform:uppercase; letter-spacing:0.8px; color:var(--muted);">Avaliações da Crítica &amp; Público</div>
          <span class="muted" style="font-size:11.5px;">Clique em qualquer nota para abrir o agregador ↗</span>
        </div>
        <div class="rating-cards-row" style="margin-top:10px;">${boxes.join("")}</div>
      </div>`;
  }

  function _renderRichSections(item, details, reqId) {
    // 1. Update backdrop, poster, tagline, meta-line & synopsis if richer data arrived
    const bgEl = document.getElementById("detail-hero-bg");
    const posterEl = document.getElementById("detail-poster");
    const art = plexImgUrl(details.art_url || item.art_url || details.poster_url || item.poster_url);
    const hasArt = Boolean(details.art_url || item.art_url);
    if (bgEl && art) {
      bgEl.style.backgroundImage = `url('${art.replace(/'/g, "%27")}')`;
      bgEl.classList.toggle("poster-fallback", !hasArt);
    }
    const poster = plexImgUrl(details.poster_url || item.poster_url || item.thumb_path);
    if (posterEl && poster) {
      posterEl.src = poster;
      posterEl.alt = details.title || item.title;
      posterEl.classList.remove("hidden");
    }

    const taglineEl = document.getElementById("detail-tagline");
    if (taglineEl) {
      if (details.tagline) {
        taglineEl.textContent = `"${details.tagline}"`;
        taglineEl.classList.remove("hidden");
      } else {
        taglineEl.classList.add("hidden");
      }
    }

    const metaParts = [];
    const yr = details.year || item.year;
    if (yr) metaParts.push(String(yr));
    const rt = _fmtRuntime(details.duration_minutes);
    if (rt) metaParts.push(rt);
    if (details.content_rating) metaParts.push(`<span class="pill pill-muted">${esc(details.content_rating)}</span>`);
    if (details.media_type === "show" && details.season_count) {
      metaParts.push(`${details.season_count} ${details.season_count === 1 ? "Temporada" : "Temporadas"}`);
    }
    if (details.media_type === "show" && details.episode_count) {
      metaParts.push(`${details.episode_count} Episódios`);
    }
    if (details.facts?.studio) metaParts.push(esc(details.facts.studio));
    document.getElementById("detail-meta-line").innerHTML = metaParts.join(' <span class="muted">·</span> ');

    if (details.summary) {
      document.getElementById("detail-synopsis").textContent = details.summary;
    }

    // Update genres badges cleanly
    const genres = details.genres?.length ? details.genres : item.genres || [];
    const lib = resolveItemLibraryState({ ...item, ...details });
    document.getElementById("detail-badges").innerHTML = `
      <span class="pill pill-purple">${details.media_type === "movie" ? "Filme" : "Série"}</span>
      ${item.is_upcoming && item.release_date_full_br ? `<span class="pill pill-blue">📅 Estreia: ${esc(item.release_date_full_br)} (${esc(item.countdown_label || "")})</span>` : ""}
      ${item.is_upcoming && item.release_channel === "cinema" ? `<span class="pill pill-purple">🎟️ Estreia nos Cinemas</span>` : ""}
      ${item.is_upcoming && item.release_channel === "vod" ? `<span class="pill pill-green">${esc(item.release_channel_label || "📺 Lançamento VOD")}</span>` : ""}
      ${genres.slice(0, 4).map((g) => `<span class="pill pill-muted">${esc(g)}</span>`).join("")}
      ${lib.inLibrary ? `<span class="pill pill-green">✓ No seu Plex</span>` : ""}
      ${lib.activeJob && !lib.inLibrary ? `<span class="pill ${lib.activeJob.status === "paused" ? "pill-purple" : "pill-amber"}">${lib.activeJob.status === "paused" ? "⏸ Pausado" : "⬇ Baixando"} (${Math.round(lib.activeJob.progress || 0)}%)</span>` : ""}
      ${lib.watched ? `<span class="pill pill-blue">✓ Já assistido</span>` : ""}`;

    // 2. Critic Aggregator Ratings Strip (Ref #3)
    _renderRatingsStrip(details);

    // 3. Seasons & Episodes (Ref #2 — for Series!)
    const seasonsSec = document.getElementById("detail-seasons-section");
    const seasonTabs = document.getElementById("detail-season-tabs");
    const seasonsSub = document.getElementById("detail-seasons-sub");
    if (details.media_type === "show" && details.seasons?.length) {
      seasonsSec.classList.remove("hidden");
      seasonsSub.textContent = `${details.seasons.length} temporada(s) · ${details.episode_count || 0} episódio(s)`;
      seasonTabs.innerHTML = details.seasons
        .map(
          (s, idx) =>
            `<button type="button" class="season-tab ${idx === 0 ? "active" : ""}" data-season-key="${esc(s.rating_key)}" data-season-num="${s.season_number}">Temporada ${s.season_number}</button>`
        )
        .join("");
      if (details.seasons[0]?.rating_key && details.initial_episodes?.length) {
        _seasonCache.set(details.seasons[0].rating_key, details.initial_episodes);
      }
      _renderEpisodesGrid(details.title || item.title, details.initial_episodes || []);

      seasonTabs.querySelectorAll(".season-tab").forEach((tabBtn) => {
        tabBtn.addEventListener("click", () => {
          seasonTabs.querySelectorAll(".season-tab").forEach((b) => b.classList.remove("active"));
          tabBtn.classList.add("active");
          _loadSeasonEpisodes(
            tabBtn.dataset.seasonKey,
            details.title || item.title,
            parseInt(tabBtn.dataset.seasonNum, 10) || 1,
            reqId
          );
        });
      });
    } else {
      seasonsSec.classList.add("hidden");
    }

    // 4. Cast & Crew Circular Avatars (Ref #3)
    const castSec = document.getElementById("detail-cast-section");
    const castRail = document.getElementById("detail-cast-rail");
    const people = [
      ...(details.crew?.directors || []).map((d) => ({ ...d, role: "Direção" })),
      ...(details.cast || []),
    ];
    if (people.length) {
      castSec.classList.remove("hidden");
      castRail.innerHTML = people
        .slice(0, 16)
        .map((p) => {
          const avatarUrl = _safeHttpUrl(p.thumb);
          const initTxt = esc(_initials(p.name));
          return `
            <div class="cast-person">
              ${
                avatarUrl
                  ? `<img class="cast-avatar" src="${esc(avatarUrl)}" alt="${esc(p.name)}" loading="lazy" data-fallback-initials="${initTxt}" />`
                  : `<div class="cast-avatar">${initTxt}</div>`
              }
              <div class="cast-name">${esc(p.name)}</div>
              ${p.role ? `<div class="cast-role">${esc(p.role)}</div>` : ""}
            </div>`;
        })
        .join("");
      if (!castRail.dataset.errBound) {
        castRail.dataset.errBound = "1";
        castRail.addEventListener(
          "error",
          (ev) => {
            const img = ev.target;
            if (img && img.tagName === "IMG" && img.dataset.fallbackInitials) {
              const fallback = document.createElement("div");
              fallback.className = "cast-avatar";
              fallback.textContent = img.dataset.fallbackInitials;
              img.replaceWith(fallback);
            }
          },
          true
        );
      }
    } else {
      castSec.classList.add("hidden");
    }

    // 5. Technical Sheet (Ref #3)
    const factsSec = document.getElementById("detail-facts-section");
    const factsGrid = document.getElementById("detail-facts-grid");
    const factEntries = [];
    if (details.crew?.directors?.length) {
      factEntries.push(["Direção", details.crew.directors.map((d) => d.name).join(", ")]);
    }
    if (details.crew?.writers?.length) {
      factEntries.push(["Roteiro", details.crew.writers.map((w) => w.name).join(", ")]);
    }
    if (details.crew?.producers?.length) {
      factEntries.push(["Produção", details.crew.producers.map((p) => p.name).join(", ")]);
    }
    if (details.facts?.studio) factEntries.push(["Estúdio / Rede", details.facts.studio]);
    if (details.facts?.release_date_br) factEntries.push(["Estreia", details.facts.release_date_br]);
    if (rt) factEntries.push(["Duração", rt]);
    if (details.facts?.content_rating) factEntries.push(["Classificação", details.facts.content_rating]);
    if (details.facts?.countries?.length) factEntries.push(["País", details.facts.countries.join(", ")]);
    if (genres.length) factEntries.push(["Gêneros", genres.join(" · ")]);

    if (factEntries.length) {
      factsSec.classList.remove("hidden");
      factsGrid.innerHTML = factEntries
        .map(
          ([lbl, val]) => `
          <div class="fact-box">
            <div class="fact-label">${esc(lbl)}</div>
            <div class="fact-val">${esc(val)}</div>
          </div>`
        )
        .join("");
    } else {
      factsSec.classList.add("hidden");
    }

    // 6. Recent Critic Reviews (Ref #3 — with Publication Source + Critic Score/Verdict)
    const revSec = document.getElementById("detail-reviews-section");
    const revGrid = document.getElementById("detail-reviews-grid");
    if (details.reviews?.length) {
      revSec.classList.remove("hidden");
      revGrid.innerHTML = details.reviews
        .slice(0, 6)
        .map((rv) => {
          const safeLink = _safeHttpUrl(rv.link);
          const srcLabel = rv.source || "Crítica Especializada";
          const scoreTxt = rv.critic_score ? String(rv.critic_score).trim() : "";
          const verdictBadge = scoreTxt
            ? `${rv.fresh ? "🍅" : "🤢"} ${esc(scoreTxt)} · ${rv.fresh ? "Fresh" : "Rotten"}`
            : rv.verdict
            ? `${rv.fresh ? "🍅" : "🤢"} ${esc(rv.verdict)}`
            : rv.fresh
            ? "🍅 Fresh · Positiva"
            : "🤢 Rotten · Negativa";
          return `
            <article class="review-card">
              <div class="review-head">
                <div class="row gap-sm" style="min-width:0;">
                  <div class="review-avatar">${esc(_initials(rv.author))}</div>
                  <div style="min-width:0;">
                    <div style="font-weight:700; font-size:13.5px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${esc(rv.author)}</div>
                    <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap; margin-top:2px;">
                      <span class="pill pill-muted" style="font-size:11px; padding:2px 8px;">📰 ${esc(srcLabel)}</span>
                    </div>
                  </div>
                </div>
                <span class="pill ${rv.fresh ? "pill-green" : "pill-red"}" style="flex-shrink:0;">${verdictBadge}</span>
              </div>
              <p class="review-text">"${esc(rv.text)}"</p>
              ${
                safeLink
                  ? `<a href="${esc(safeLink)}" target="_blank" rel="noopener noreferrer" class="muted" style="font-size:11.5px; text-decoration:underline; margin-top:auto;">Ler crítica completa em ${esc(srcLabel)} ↗</a>`
                  : ""
              }
            </article>`;
        })
        .join("");
    } else {
      revSec.classList.add("hidden");
    }

    // 7. Similar Movies & Series (Ref #2 + #3)
    const simSec = document.getElementById("detail-similar-section");
    const simRail = document.getElementById("detail-similar-rail");
    const simTitle = document.getElementById("detail-similar-title");
    if (details.similar?.length) {
      simSec.classList.remove("hidden");
      simTitle.textContent = `✨ Porque você viu "${details.title || item.title}"`;
      simRail.innerHTML = details.similar.map((s) => renderPosterCard(s)).join("");
    } else {
      simSec.classList.add("hidden");
    }
  }

  async function openDetailModal(item, opts = {}) {
    if (!item) return;
    stopDetailTrailer(true);

    if (_detailAbort) {
      _detailAbort.abort();
      _detailAbort = null;
    }

    const page = document.getElementById("detail-page");
    const wasHidden = page.classList.contains("hidden");
    if (wasHidden) {
      _savedScrollY = window.scrollY;
      _detailStack = [item];
      document.body.style.overflow = "hidden";
    } else if (!opts.fromBack && !opts.fromPopState) {
      _detailStack.push(item);
    }

    if (!opts.fromBack && !opts.fromPopState && window.history?.pushState) {
      try {
        window.history.pushState(
          {
            pcView: "detail",
            depth: _detailStack.length,
            tab: typeof state !== "undefined" ? state.tab : "home",
            item: _serializeHistoryItem(item),
          },
          ""
        );
        _pushedHistoryDepth += 1;
      } catch {
        // ignore history error
      }
    }

    const backBtn = document.getElementById("btn-detail-back");
    if (backBtn) {
      backBtn.textContent = _detailStack.length > 1 ? "← Anterior" : "← Voltar";
    }

    page.classList.remove("hidden");
    page.scrollTop = 0;

    const reqId = ++_detailReqId;
    const ctrl = new AbortController();
    _detailAbort = ctrl;
    state.detailItem = item;
    _activeDetails = item;

    // Immediate skeleton/instant render from the card item so opening feels 0ms instant!
    const lib = resolveItemLibraryState(item);
    const bgEl = document.getElementById("detail-hero-bg");
    const posterEl = document.getElementById("detail-poster");
    const art = plexImgUrl(item.art_url || item.poster_url || item.thumb_path);
    bgEl.style.backgroundImage = art ? `url('${art.replace(/'/g, "%27")}')` : "none";
    bgEl.classList.toggle("poster-fallback", !item.art_url);

    const poster = plexImgUrl(item.poster_url || item.thumb_path);
    if (poster) {
      posterEl.src = poster;
      posterEl.alt = item.title;
      posterEl.classList.remove("hidden");
    } else {
      posterEl.classList.add("hidden");
    }

    document.getElementById("detail-title").textContent = `${item.title}${item.season_label ? ` — ${item.season_label}` : ""}`;
    document.getElementById("detail-tagline").classList.add("hidden");
    document.getElementById("detail-meta-line").textContent = item.year ? String(item.year) : "";
    document.getElementById("detail-synopsis").textContent = item.summary || "Carregando sinopse e ficha completa...";

    document.getElementById("detail-badges").innerHTML = `
      <span class="pill pill-purple">${item.media_type === "movie" ? "Filme" : "Série"}</span>
      ${item.is_upcoming && item.release_date_full_br ? `<span class="pill pill-blue">📅 Estreia: ${esc(item.release_date_full_br)} (${esc(item.countdown_label || "")})</span>` : ""}
      ${item.is_upcoming && item.release_channel === "cinema" ? `<span class="pill pill-purple">🎟️ Estreia nos Cinemas</span>` : ""}
      ${item.is_upcoming && item.release_channel === "vod" ? `<span class="pill pill-green">${esc(item.release_channel_label || "📺 Lançamento VOD")}</span>` : ""}
      ${(item.genres || []).slice(0, 4).map((g) => `<span class="pill pill-muted">${esc(g)}</span>`).join("")}
      ${lib.inLibrary ? `<span class="pill pill-green">✓ No seu Plex</span>` : ""}
      ${lib.activeJob && !lib.inLibrary ? `<span class="pill ${lib.activeJob.status === "paused" ? "pill-purple" : "pill-amber"}">${lib.activeJob.status === "paused" ? "⏸ Pausado" : "⬇ Baixando"} (${Math.round(lib.activeJob.progress || 0)}%)</span>` : ""}
      ${lib.watched ? `<span class="pill pill-blue">✓ Já assistido</span>` : ""}`;

    // Primary Action Bar (strictly hides download buttons if already in Plex!)
    const actionBtns = document.getElementById("detail-action-buttons");
    const actionSub = document.getElementById("detail-action-sub");

    if (lib.inLibrary) {
      actionBtns.innerHTML = `
        ${lib.filePath ? `<button type="button" class="btn btn-primary btn-lg" data-open-path="${esc(lib.filePath)}">📂 Abrir Pasta</button>` : ""}
        <button type="button" class="btn btn-secondary btn-lg" id="btn-detail-open-library">📁 Ver na Biblioteca</button>
        <button type="button" class="btn btn-secondary btn-lg" id="btn-detail-watch-trailer">▶ Assistir Trailer</button>`;
      actionSub.textContent = lib.filePath || "✓ Já disponível na sua biblioteca Plex.";
    } else if (lib.activeJob) {
      const pct = Math.round(lib.activeJob.progress || 0);
      const isPausedManual = lib.activeJob.status === "paused";
      actionBtns.innerHTML = `
        <button type="button" class="btn btn-primary btn-lg" id="btn-detail-open-downloads">${isPausedManual ? `⏸ Pausado (${pct}%) · Continuar nos Downloads` : `⬇ Baixando (${pct}%) · Ver Progresso`}</button>
        <button type="button" class="btn btn-secondary btn-lg" id="btn-detail-watch-trailer">▶ Assistir Trailer</button>`;
      actionSub.textContent =
        lib.activeJob.status === "paused_vpn"
          ? "🔒 Download pausado aguardando VPN."
          : isPausedManual
          ? "⏸ Download pausado por você — abra a lista de downloads para continuar."
          : "Este título já está sendo baixado pelo motor integrado.";
    } else if (item.is_upcoming) {
      const channelHint =
        item.release_channel === "cinema"
          ? "Estreia primeiro nos cinemas — versões 4K HDR costumam sair semanas depois no lançamento VOD."
          : item.release_channel === "vod"
          ? `Lançamento em VOD/Streaming${item.release_provider ? ` (${item.release_provider})` : ""}.`
          : "Ainda não lançado — volte na data de estreia para baixar em 4K HDR.";
      actionBtns.innerHTML = `
        <button type="button" class="btn btn-primary btn-lg" id="btn-detail-watch-trailer">▶ Assistir Trailer</button>
        <button type="button" class="btn btn-secondary btn-lg" id="btn-detail-download">🔎 Tentar buscar mesmo assim</button>`;
      actionSub.textContent = `📅 ${item.release_date_full_br || item.release_date_br || "Em breve"} · ${channelHint}`;
    } else if (item.media_type === "movie") {
      actionBtns.innerHTML = `
        <button type="button" class="btn btn-primary btn-lg" id="btn-detail-download">⬇ Download</button>
        <button type="button" class="btn btn-secondary btn-lg" id="btn-detail-watch-trailer">▶ Assistir Trailer</button>`;
      actionSub.textContent = "Mostra até 3 opções 4K HDR compatíveis com TV Samsung (ou baixa direto a melhor) no melhor disco local.";
    } else {
      actionBtns.innerHTML = `
        <button type="button" class="btn btn-primary btn-lg" id="btn-detail-download">⬇ Download</button>
        <button type="button" class="btn btn-secondary btn-lg" id="btn-detail-watch-trailer">▶ Assistir Trailer</button>`;
      actionSub.textContent = "Baixa apenas o 1º episódio primeiro e pergunta se deseja enfileirar os outros 2 em ordem de prioridade (1º → 2º → 3º).";
    }

    const dlBtn = document.getElementById("btn-detail-download");
    if (dlBtn) {
      dlBtn.addEventListener("click", () => triggerQuickDownload(dlBtn, _activeDetails || item));
    }
    const trBtn = document.getElementById("btn-detail-watch-trailer");
    if (trBtn) {
      trBtn.addEventListener("click", () => openDetailTrailer(_activeDetails || item));
    }
    const libBtn = document.getElementById("btn-detail-open-library");
    if (libBtn) {
      libBtn.addEventListener("click", () => focusItemInLibrary(_activeDetails || item));
    }
    const dlProgBtn = document.getElementById("btn-detail-open-downloads");
    if (dlProgBtn) {
      dlProgBtn.addEventListener("click", () => {
        closeDetailModal();
        openDownloadsDrawer();
      });
    }

    // Show immediate ratings strip if card already had IMDb/RT, hide deep sections until loaded
    _renderRatingsStrip(item);
    ["detail-seasons-section", "detail-cast-section", "detail-facts-section", "detail-reviews-section", "detail-similar-section"].forEach(
      (id) => document.getElementById(id)?.classList.add("hidden")
    );

    if (opts.autoplayTrailer) {
      openDetailTrailer(item);
    }

    // Fetch full rich details from /api/details (cached for instant reopen!)
    const cacheKey = `${item.media_type || "movie"}:${item.guid_id || ""}:${item.rating_key || ""}:${normTitle(item.original_title || item.title)}:${item.year || ""}`;
    if (_detailCache.has(cacheKey)) {
      const cached = _detailCache.get(cacheKey);
      _activeDetails = { ...item, ...cached };
      _renderRichSections(item, cached, reqId);
      return;
    }

    try {
      const qs = new URLSearchParams({
        title: item.title,
        media_type: item.media_type || "movie",
        ...(item.year ? { year: String(item.year) } : {}),
        ...(item.rating_key ? { rating_key: String(item.rating_key) } : {}),
        ...(item.guid_id ? { guid_id: String(item.guid_id) } : {}),
        ...(item.original_title ? { original_title: String(item.original_title) } : {}),
        ...(item.imdb_id ? { imdb_id: String(item.imdb_id) } : {}),
      });
      const details = await api(`/api/details?${qs.toString()}`, { signal: ctrl.signal });
      if (_detailReqId !== reqId || page.classList.contains("hidden")) return;
      _detailCache.set(cacheKey, details);
      _activeDetails = { ...item, ...details };
      _renderRichSections(item, details, reqId);
    } catch (err) {
      if (err?.name === "AbortError" || _detailReqId !== reqId) return;
    } finally {
      if (_detailAbort === ctrl) _detailAbort = null;
    }
  }

  function stepBackDetailModal() {
    if (_pushedHistoryDepth > 0 && window.history?.back) {
      window.history.back();
      return;
    }
    if (_detailStack.length > 1) {
      _detailStack.pop();
      const prev = _detailStack[_detailStack.length - 1];
      openDetailModal(prev, { fromBack: true });
    } else {
      closeDetailModal();
    }
  }

  function closeDetailModal(opts = {}) {
    const page = document.getElementById("detail-page");
    const wasVisible = Boolean(page && !page.classList.contains("hidden"));

    if (opts.fromCloseBtn && wasVisible && _pushedHistoryDepth === 1 && window.history?.back) {
      window.history.back();
      return;
    }

    _detailReqId += 1;
    if (_detailAbort) {
      _detailAbort.abort();
      _detailAbort = null;
    }
    stopDetailTrailer(true);
    _detailStack = [];
    _activeDetails = null;
    if (opts.fromPopState) {
      _pushedHistoryDepth = 0;
    } else if (wasVisible && opts.fromCloseBtn) {
      _pushedHistoryDepth = 0;
      try {
        window.history.replaceState(
          { pcView: "tab", tab: typeof state !== "undefined" ? state.tab : "home" },
          ""
        );
      } catch {
        // ignore
      }
    } else if (wasVisible) {
      _pushedHistoryDepth = 0;
    }

    if (typeof state !== "undefined") state.detailItem = null;
    if (page) page.classList.add("hidden");
    document.body.style.overflow = "";
    if (wasVisible && typeof _savedScrollY === "number") {
      window.scrollTo({ top: _savedScrollY, behavior: "instant" });
    }
  }

  function handleDetailPopState(st) {
    const page = document.getElementById("detail-page");
    const isOpen = Boolean(page && !page.classList.contains("hidden"));

    if (st && st.pcView === "detail") {
      const targetDepth = Math.max(1, Number(st.depth) || 1);
      if (_pushedHistoryDepth > targetDepth) {
        _pushedHistoryDepth = targetDepth;
      } else if (!isOpen) {
        _pushedHistoryDepth = targetDepth;
      }
      if (isOpen && _detailStack.length > targetDepth) {
        _detailStack = _detailStack.slice(0, targetDepth);
        const prev = _detailStack[_detailStack.length - 1] || st.item;
        if (prev) {
          openDetailModal(prev, { fromBack: true, fromPopState: true });
          return true;
        }
      } else if (!isOpen && st.item) {
        openDetailModal(st.item, { fromPopState: true });
        return true;
      }
    }

    if (isOpen) {
      closeDetailModal({ fromPopState: true });
      if (!st || (st.pcView === "tab" && typeof state !== "undefined" && st.tab === state.tab)) {
        return true;
      }
      return false;
    }
    return false;
  }

  // Expose cleanly on window for app.js
  window.openDetailModal = openDetailModal;
  window.closeDetailModal = closeDetailModal;
  window.stepBackDetailModal = stepBackDetailModal;
  window.stopDetailTrailer = stopDetailTrailer;
  window.handleDetailPopState = handleDetailPopState;
})();
