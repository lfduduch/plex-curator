from __future__ import annotations

import asyncio
import re
import time
import urllib.parse
from datetime import datetime
from typing import Any, Optional

import httpx

_JUSTWATCH_GQL = "https://apis.justwatch.com/graphql"
_CINEMETA_BASE = "https://v3-cinemeta.strem.io"
_IMDB_SUGGEST_BASE = "https://v3.sg.media-imdb.com/suggestion"
_TVMAZE_BASE = "https://api.tvmaze.com"

_USER_AGENT = "PlexCurator/1.2 (+https://github.com/plex-curator)"

# Map Plex Curator Explore genre slugs -> JustWatch shortName codes & Cinemeta genre names
_SLUG_TO_JW_GENRES: dict[str, list[str]] = {
    "action": ["act"],
    "adventure": ["act"],
    "animation": ["ani"],
    "comedy": ["cmy"],
    "crime": ["crm"],
    "documentary": ["doc"],
    "drama": ["drm"],
    "family": ["fml"],
    "sci-fi-and-fantasy": ["scf", "fnt"],
    "horror": ["hrr"],
    "mystery": ["trl"],
    "romance": ["rma"],
    "thriller": ["trl"],
    "war": ["war"],
    "western": ["wsn"],
}

_SLUG_TO_CINEMETA_GENRES: dict[str, list[str]] = {
    "action": ["Action"],
    "adventure": ["Adventure"],
    "animation": ["Animation"],
    "comedy": ["Comedy"],
    "crime": ["Crime"],
    "documentary": ["Documentary"],
    "drama": ["Drama"],
    "family": ["Family"],
    "sci-fi-and-fantasy": ["Sci-Fi", "Fantasy"],
    "horror": ["Horror"],
    "mystery": ["Mystery"],
    "romance": ["Romance"],
    "thriller": ["Thriller"],
    "war": ["War"],
    "western": ["Western"],
}

_JW_SHORTNAME_PT_BR: dict[str, str] = {
    "act": "Ação & Aventura",
    "ani": "Animação",
    "cmy": "Comédia",
    "crm": "Crime",
    "doc": "Documentário",
    "drm": "Drama",
    "eur": "Europeu",
    "fml": "Família",
    "fnt": "Fantasia",
    "hst": "História",
    "hrr": "Terror",
    "msc": "Musical",
    "trl": "Suspense",
    "rly": "Reality",
    "rma": "Romance",
    "scf": "Ficção Científica",
    "spt": "Esporte",
    "war": "Guerra",
    "wsn": "Faroeste",
}

_EN_GENRE_PT_BR: dict[str, str] = {
    "action": "Ação",
    "adventure": "Aventura",
    "animation": "Animação",
    "biography": "Biografia",
    "comedy": "Comédia",
    "crime": "Crime",
    "documentary": "Documentário",
    "drama": "Drama",
    "family": "Família",
    "fantasy": "Fantasia",
    "history": "História",
    "horror": "Terror",
    "music": "Música",
    "musical": "Musical",
    "mystery": "Mistério",
    "romance": "Romance",
    "sci-fi": "Ficção Científica",
    "science-fiction": "Ficção Científica",
    "science fiction": "Ficção Científica",
    "sport": "Esporte",
    "thriller": "Suspense",
    "war": "Guerra",
    "western": "Faroeste",
    "reality-tv": "Reality",
}

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _parse_year(raw: Any) -> Optional[int]:
    if raw is None:
        return None
    if isinstance(raw, int):
        return raw if 1888 <= raw <= 2100 else None
    m = re.search(r"(19\d{2}|20\d{2})", str(raw))
    return int(m.group(1)) if m else None


def _translate_genre(raw: str) -> str:
    key = (raw or "").strip().lower()
    return _EN_GENRE_PT_BR.get(key, raw.strip())


def _strip_html(raw: Optional[str]) -> str:
    if not raw:
        return ""
    return _HTML_TAG_RE.sub("", str(raw)).strip()


def _parse_imdb_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        f = float(val)
        return round(f, 1) if 0.0 < f <= 10.0 else None
    except (TypeError, ValueError):
        return None


def _cinemeta_meta_to_card(meta: dict[str, Any], media_type: str) -> Optional[dict[str, Any]]:
    imdb_id = str(meta.get("imdb_id") or meta.get("id") or "").strip()
    if imdb_id and not imdb_id.startswith("tt"):
        imdb_id = ""
    title = str(meta.get("name") or "").strip()
    if not title:
        return None

    year = _parse_year(meta.get("year") or meta.get("releaseInfo"))
    poster = str(meta.get("poster") or "").strip() or None
    art = str(meta.get("background") or "").strip() or None
    imdb_score = _parse_imdb_float(meta.get("imdbRating"))
    ratings: dict[str, Any] = {}
    if imdb_score is not None:
        ratings["imdb"] = imdb_score

    raw_genres = meta.get("genres") or meta.get("genre") or []
    genres = list(dict.fromkeys(_translate_genre(str(g)) for g in raw_genres if g))[:4]
    match_score = round(min(100.0, (imdb_score or 6.8) * 10.0), 1)

    return {
        "rating_key": f"cm:{imdb_id or _norm(title)}",
        "title": title,
        "original_title": title,
        "imdb_id": imdb_id or None,
        "year": year,
        "media_type": media_type,
        "poster_url": poster,
        "art_url": art,
        "summary": str(meta.get("description") or "").strip(),
        "genres": genres,
        "ratings": ratings,
        "match_score": match_score,
        "source": "cinemeta",
    }


def _justwatch_node_to_card(node: dict[str, Any]) -> Optional[dict[str, Any]]:
    obj_type = str(node.get("objectType") or "").upper()
    if obj_type == "MOVIE":
        media_type = "movie"
    elif obj_type == "SHOW":
        media_type = "show"
    else:
        return None

    ct = node.get("content") or {}
    title = str(ct.get("title") or "").strip()
    orig_title = str(ct.get("originalTitle") or "").strip() or None
    if not title:
        return None

    year = _parse_year(ct.get("originalReleaseYear"))
    raw_poster = str(ct.get("posterUrl") or "").strip()
    poster_url = (
        "https://images.justwatch.com"
        + raw_poster.replace("{profile}", "s592").replace("{format}", "jpg")
        if raw_poster
        else None
    )

    art_url = None
    backdrops = ct.get("backdrops") or []
    if backdrops and isinstance(backdrops[0], dict) and backdrops[0].get("backdropUrl"):
        raw_bg = str(backdrops[0]["backdropUrl"]).strip()
        art_url = (
            "https://images.justwatch.com"
            + raw_bg.replace("{profile}", "s1440").replace("{format}", "jpg")
        )

    scoring = ct.get("scoring") or {}
    ratings: dict[str, Any] = {}
    imdb_score = _parse_imdb_float(scoring.get("imdbScore"))
    if imdb_score is not None:
        ratings["imdb"] = imdb_score
    if scoring.get("tomatoMeter") is not None:
        try:
            ratings["rt_critic"] = max(0, min(100, int(round(float(scoring["tomatoMeter"])))))
        except (TypeError, ValueError):
            pass

    imdb_id = str((ct.get("externalIds") or {}).get("imdbId") or "").strip() or None
    genres: list[str] = []
    for g in ct.get("genres") or []:
        short_code = str(g.get("shortName") or "").strip().lower()
        lbl = _JW_SHORTNAME_PT_BR.get(short_code) or str(g.get("translation") or "").strip()
        if lbl and lbl not in genres:
            genres.append(lbl)
        if len(genres) >= 4:
            break

    imdb_val = float(ratings.get("imdb") or 6.6)
    rt_val = float(ratings.get("rt_critic") or 70)
    match_score = round(min(100.0, imdb_val * 7.2 + rt_val * 0.28), 1)

    return {
        "rating_key": f"jw:{node.get('id') or imdb_id or _norm(orig_title or title)}",
        "title": title,
        "original_title": orig_title,
        "imdb_id": imdb_id,
        "year": year,
        "media_type": media_type,
        "poster_url": poster_url,
        "art_url": art_url,
        "summary": str(ct.get("shortDescription") or "").strip(),
        "genres": genres,
        "ratings": ratings,
        "match_score": match_score,
        "source": "justwatch",
    }


def _imdb_suggest_item_to_card(raw: dict[str, Any]) -> Optional[dict[str, Any]]:
    imdb_id = str(raw.get("id") or "").strip()
    if not imdb_id.startswith("tt"):
        return None
    qid = str(raw.get("qid") or raw.get("q") or "").strip().lower()
    if qid in ("movie", "feature", "tvmovie", "short", "video"):
        if qid in ("short", "video"):
            return None
        media_type = "movie"
    elif qid in ("tvseries", "tvminiseries", "tv series", "tv mini-series", "tvspecial"):
        media_type = "show"
    else:
        return None

    title = str(raw.get("l") or "").strip()
    if not title:
        return None

    year = _parse_year(raw.get("y"))
    img_url = str((raw.get("i") or {}).get("imageUrl") or "").strip() or None
    if img_url and "._V1_." in img_url:
        img_url = img_url.replace("._V1_.", "._V1_UX500_.")
    starring = str(raw.get("s") or "").strip()

    return {
        "rating_key": f"imdb:{imdb_id}",
        "title": title,
        "original_title": title,
        "imdb_id": imdb_id,
        "year": year,
        "media_type": media_type,
        "poster_url": img_url,
        "art_url": None,
        "summary": f"Com {starring}." if starring else "",
        "genres": [],
        "ratings": {},
        "match_score": 68.0,
        "source": "imdb",
    }


def _tvmaze_show_to_card(show: dict[str, Any]) -> Optional[dict[str, Any]]:
    title = str(show.get("name") or "").strip()
    if not title:
        return None
    imdb_id = str((show.get("externals") or {}).get("imdb") or "").strip() or None
    year = _parse_year(show.get("premiered"))
    img = show.get("image") or {}
    poster = img.get("original") or img.get("medium")
    rating_avg = _parse_imdb_float((show.get("rating") or {}).get("average"))
    ratings: dict[str, Any] = {}
    if rating_avg is not None:
        ratings["imdb"] = rating_avg
    genres = list(dict.fromkeys(_translate_genre(str(g)) for g in (show.get("genres") or []) if g))[:4]
    return {
        "rating_key": f"tvmaze:{show.get('id') or imdb_id or _norm(title)}",
        "title": title,
        "original_title": title,
        "imdb_id": imdb_id,
        "year": year,
        "media_type": "show",
        "poster_url": poster,
        "art_url": None,
        "summary": _strip_html(show.get("summary")),
        "genres": genres,
        "ratings": ratings,
        "match_score": round(min(100.0, (rating_avg or 6.6) * 10.0), 1),
        "source": "tvmaze",
    }


def merge_catalog_items(
    groups: list[list[dict[str, Any]]],
    *,
    query: Optional[str] = None,
    limit: Optional[int] = None,
) -> list[dict[str, Any]]:
    """
    Merge & deduplicate movie/series items from multiple repositories (Plex Discover,
    JustWatch, Cinemeta/IMDb, IMDb Suggestion, TVMaze).
    Deduplicates primarily by IMDb ID, secondarily by (media_type, normalized title, year),
    and enriches each record with the richest available poster, backdrop, PT-BR title,
    synopsis, genres, and ratings.
    """
    merged: list[dict[str, Any]] = []
    by_imdb: dict[str, int] = {}
    by_title_year: dict[str, int] = {}

    def _absorb(dst: dict[str, Any], src: dict[str, Any]) -> None:
        # Prefer Plex Discover hex ratingKey when present so /api/details hits fast path
        dst_rk = str(dst.get("rating_key") or "")
        src_rk = str(src.get("rating_key") or "")
        if not re.fullmatch(r"[0-9a-f]{24}", dst_rk) and re.fullmatch(r"[0-9a-f]{24}", src_rk):
            dst["rating_key"] = src_rk

        if not dst.get("imdb_id") and src.get("imdb_id"):
            dst["imdb_id"] = src["imdb_id"]
        if not dst.get("original_title") and src.get("original_title"):
            dst["original_title"] = src["original_title"]
        if not dst.get("year") and src.get("year"):
            dst["year"] = src["year"]
        if not dst.get("poster_url") and src.get("poster_url"):
            dst["poster_url"] = src["poster_url"]
        if not dst.get("art_url") and src.get("art_url"):
            dst["art_url"] = src["art_url"]
        # Prefer longer / richer synopsis (avoid overwriting real synopsis with "Com Actor A, Actor B.")
        dst_sum = str(dst.get("summary") or "")
        src_sum = str(src.get("summary") or "")
        if len(src_sum) > len(dst_sum) and not src_sum.startswith("Com "):
            dst["summary"] = src_sum
        if not dst.get("genres") and src.get("genres"):
            dst["genres"] = list(src["genres"])

        # Merge ratings without clobbering existing values
        dst_r = dict(dst.get("ratings") or {})
        src_r = src.get("ratings") or {}
        for k in ("imdb", "rt_critic", "rt_audience", "tmdb"):
            if dst_r.get(k) is None and src_r.get(k) is not None:
                dst_r[k] = src_r[k]
        dst["ratings"] = dst_r

        if (src.get("match_score") or 0) > (dst.get("match_score") or 0):
            dst["match_score"] = src["match_score"]

        # Track corroborating source count for relevance boost
        dst["_hits"] = int(dst.get("_hits") or 1) + 1

    for grp in groups:
        for item in grp:
            if not item or not item.get("title"):
                continue
            imdb_id = str(item.get("imdb_id") or "").strip().lower()
            mtype = str(item.get("media_type") or "movie")
            yr = item.get("year")
            t_keys = []
            for cand_t in (item.get("title"), item.get("original_title")):
                nt = _norm(str(cand_t or ""))
                if nt:
                    t_keys.append(f"{mtype}:{nt}:{yr or ''}")
                    if yr:
                        t_keys.append(f"{mtype}:{nt}:{yr - 1}")
                        t_keys.append(f"{mtype}:{nt}:{yr + 1}")

            existing_idx: Optional[int] = None
            if imdb_id and imdb_id in by_imdb:
                existing_idx = by_imdb[imdb_id]
            else:
                for tk in t_keys:
                    if tk in by_title_year:
                        existing_idx = by_title_year[tk]
                        break

            if existing_idx is not None:
                _absorb(merged[existing_idx], item)
                if imdb_id:
                    by_imdb.setdefault(imdb_id, existing_idx)
                for tk in t_keys:
                    by_title_year.setdefault(tk, existing_idx)
            else:
                copy_item = {**item, "_hits": 1}
                idx = len(merged)
                merged.append(copy_item)
                if imdb_id:
                    by_imdb[imdb_id] = idx
                for tk in t_keys:
                    by_title_year[tk] = idx

    if query:
        q_norm = _norm(query)
        q_tokens = {w for w in re.sub(r"[^a-z0-9\s]", " ", query.lower()).split() if len(w) >= 2}

        def _search_rank(it: dict[str, Any]) -> tuple[int, int, float, int]:
            t1 = _norm(str(it.get("title") or ""))
            t2 = _norm(str(it.get("original_title") or ""))
            exact = 3 if (q_norm and (t1 == q_norm or t2 == q_norm)) else 0
            if not exact and q_norm:
                if t1.startswith(q_norm) or t2.startswith(q_norm):
                    exact = 2
                elif q_norm in t1 or q_norm in t2:
                    exact = 1
                elif q_tokens:
                    combined = f"{it.get('title') or ''} {it.get('original_title') or ''}".lower()
                    if all(tok in combined for tok in q_tokens):
                        exact = 1
            hits = int(it.get("_hits") or 1)
            r = it.get("ratings") or {}
            imdb = float(r.get("imdb") or 0)
            has_poster = 1 if it.get("poster_url") else 0
            return (exact, hits, imdb, has_poster)

        merged.sort(key=_search_rank, reverse=True)

    for it in merged:
        it.pop("_hits", None)

    return merged[:limit] if limit else merged


class MultiRepoCatalogClient:
    """
    Aggregates global movie & series repositories with zero API keys required:
    - JustWatch GraphQL (BR pt-BR localized titles, IMDb + Rotten Tomatoes scores, 1440p backdrops, deep cursor pagination)
    - Cinemeta / Stremio Official IMDb Catalog (movies & series search, deep genre/IMDb-rating/year browsing, rich meta + episodes)
    - IMDb Public Suggestion API (exhaustive multi-million title coverage for any classic, indie, or international title)
    - TVMaze API (exhaustive TV series catalog + aired episodes)
    """

    def __init__(self) -> None:
        self._search_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._search_ttl = 10 * 60
        self._meta_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._meta_ttl = 30 * 60
        self._jw_cursors: dict[str, Optional[str]] = {}

    async def search_all(self, query: str, limit: int = 36) -> list[dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            return []
        cache_key = f"{q.lower()}:{limit}"
        cached = self._search_cache.get(cache_key)
        if cached and (time.time() - cached[0]) < self._search_ttl:
            return list(cached[1])

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=4.0),
            follow_redirects=True,
            headers={"User-Agent": _USER_AGENT},
        ) as client:
            jw_res, cm_mov_res, cm_ser_res, imdb_res, tvm_res = await asyncio.gather(
                self._search_justwatch(client, q, first=16),
                self._search_cinemeta(client, "movie", q),
                self._search_cinemeta(client, "series", q),
                self._search_imdb_suggest(client, q),
                self._search_tvmaze(client, q),
                return_exceptions=True,
            )

        groups = [
            jw_res if isinstance(jw_res, list) else [],
            cm_mov_res if isinstance(cm_mov_res, list) else [],
            cm_ser_res if isinstance(cm_ser_res, list) else [],
            imdb_res if isinstance(imdb_res, list) else [],
            tvm_res if isinstance(tvm_res, list) else [],
        ]
        merged = merge_catalog_items(groups, query=q, limit=limit)
        self._search_cache[cache_key] = (time.time(), merged)
        return list(merged)

    async def browse_wave(
        self,
        *,
        wave: int,
        collection: str = "recommended",
        genre_slug: str = "",
        media_type: str = "all",
        min_imdb: float = 0.0,
    ) -> list[dict[str, Any]]:
        """
        Fetch a deep paginated wave of movies & series from JustWatch GraphQL + Cinemeta
        (supports unlimited scrolling across thousands of titles per genre/collection).
        """
        current_year = datetime.now().year
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(12.0, connect=5.0),
            follow_redirects=True,
            headers={"User-Agent": _USER_AGENT},
        ) as client:
            tasks: list[Any] = []

            # 1. JustWatch deep cursor pagination (BR pt-BR localized + IMDb/RT scores)
            tasks.append(
                self._browse_justwatch(
                    client,
                    wave=wave,
                    collection=collection,
                    genre_slug=genre_slug,
                    media_type=media_type,
                    min_imdb=min_imdb,
                    current_year=current_year,
                )
            )

            # 2. Cinemeta deep skip pagination (IMDb Top / IMDb Rating by genre)
            cm_catalog = "imdbRating" if collection == "must_watch" else "top"
            cm_skip = max(0, (wave - 1) * 50)
            cm_genres = _SLUG_TO_CINEMETA_GENRES.get(genre_slug, [])
            cm_genre = cm_genres[(wave - 1) % len(cm_genres)] if cm_genres else None

            if media_type in ("all", "movie"):
                tasks.append(self._browse_cinemeta(client, "movie", cm_catalog, cm_genre, cm_skip))
            if media_type in ("all", "show"):
                tasks.append(self._browse_cinemeta(client, "series", cm_catalog, cm_genre, cm_skip))

            results = await asyncio.gather(*tasks, return_exceptions=True)

        groups = [r for r in results if isinstance(r, list)]
        return merge_catalog_items(groups)

    async def get_fallback_details(
        self,
        *,
        title: str,
        media_type: str = "movie",
        year: Optional[int] = None,
        imdb_id: Optional[str] = None,
        original_title: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """
        Fetch full rich item details from Cinemeta (and TVMaze for series fallback)
        using IMDb ID — resolves IMDb ID via multi-repo search first if omitted.
        """
        cache_key = f"{media_type}:{imdb_id or ''}:{_norm(original_title or title)}:{year or ''}"
        cached = self._meta_cache.get(cache_key)
        if cached and (time.time() - cached[0]) < self._meta_ttl:
            return cached[1]

        resolved_imdb = (imdb_id or "").strip() or None
        if not resolved_imdb or not resolved_imdb.startswith("tt"):
            hits = await self.search_all(original_title or title, limit=10)
            target_norms = {_norm(title), _norm(original_title or "")}
            target_norms.discard("")
            for h in hits:
                if h.get("media_type") != media_type or not h.get("imdb_id"):
                    continue
                h_norms = {_norm(str(h.get("title") or "")), _norm(str(h.get("original_title") or ""))}
                if h_norms & target_norms:
                    if not year or not h.get("year") or abs(int(h["year"]) - int(year)) <= 1:
                        resolved_imdb = h["imdb_id"]
                        break
            if not resolved_imdb:
                for h in hits:
                    if h.get("media_type") == media_type and h.get("imdb_id"):
                        resolved_imdb = h["imdb_id"]
                        break

        if not resolved_imdb:
            return None

        cm_type = "series" if media_type == "show" else "movie"
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=4.0),
            follow_redirects=True,
            headers={"User-Agent": _USER_AGENT},
        ) as client:
            try:
                resp = await client.get(f"{_CINEMETA_BASE}/meta/{cm_type}/{resolved_imdb}.json")
                if resp.status_code != 200:
                    return None
                meta = resp.json().get("meta") or {}
            except Exception:
                return None

        if not meta or not meta.get("name"):
            return None

        imdb_score = _parse_imdb_float(meta.get("imdbRating"))
        ratings: dict[str, Any] = {}
        if imdb_score is not None:
            ratings["imdb"] = imdb_score

        runtime_min: Optional[int] = None
        rt_raw = str(meta.get("runtime") or "")
        m_rt = re.search(r"(\d+)", rt_raw)
        if m_rt:
            runtime_min = int(m_rt.group(1))

        def _people_list(raw_list: Any) -> list[dict[str, Any]]:
            if isinstance(raw_list, str):
                raw_list = [x.strip() for x in raw_list.split(",") if x.strip()]
            out: list[dict[str, Any]] = []
            for p in (raw_list or [])[:14]:
                if isinstance(p, dict):
                    name = str(p.get("name") or "").strip()
                    role = str(p.get("character") or p.get("role") or "").strip()
                else:
                    name = str(p or "").strip()
                    role = ""
                if name:
                    out.append({"name": name, "role": role, "thumb": None})
            return out

        cast = _people_list(meta.get("cast"))
        directors = _people_list(meta.get("director"))
        writers = _people_list(meta.get("writer"))
        genres = list(dict.fromkeys(_translate_genre(str(g)) for g in (meta.get("genres") or meta.get("genre") or []) if g))[:6]

        seasons_map: dict[int, list[dict[str, Any]]] = {}
        if media_type == "show":
            for vid in meta.get("videos") or []:
                s_num = int(vid.get("season") or 0)
                e_num = int(vid.get("episode") or vid.get("number") or 0)
                if s_num <= 0 or e_num <= 0:
                    continue
                air_iso = str(vid.get("released") or "")[:10] or None
                seasons_map.setdefault(s_num, []).append(
                    {
                        "rating_key": f"cm:{resolved_imdb}:s{s_num}e{e_num}",
                        "season": s_num,
                        "episode": e_num,
                        "title": str(vid.get("name") or vid.get("title") or f"Episódio {e_num}").strip(),
                        "summary": str(vid.get("overview") or vid.get("description") or "").strip(),
                        "thumb": vid.get("thumbnail") or None,
                        "duration_minutes": runtime_min,
                        "air_date": air_iso,
                    }
                )

        seasons: list[dict[str, Any]] = []
        initial_episodes: list[dict[str, Any]] = []
        for s_num in sorted(seasons_map.keys()):
            eps = sorted(seasons_map[s_num], key=lambda e: e["episode"])
            seasons_map[s_num] = eps
            seasons.append(
                {
                    "rating_key": f"cm:{resolved_imdb}:s{s_num}",
                    "season_number": s_num,
                    "title": f"Temporada {s_num}",
                    "episode_count": len(eps),
                    "year": _parse_year(eps[0].get("air_date")) if eps else None,
                }
            )
        if seasons:
            initial_episodes = seasons_map[seasons[0]["season_number"]]

        total_eps = sum(s["episode_count"] for s in seasons)
        canonical_q = urllib.parse.quote(str(meta.get("name") or title))
        payload = {
            "rating_key": f"cm:{resolved_imdb}",
            "title": str(meta.get("name") or title),
            "original_title": str(meta.get("name") or original_title or title),
            "year": _parse_year(meta.get("year") or meta.get("releaseInfo")) or year,
            "media_type": media_type,
            "imdb_id": resolved_imdb,
            "tmdb_id": None,
            "aggregator_urls": {
                "imdb": f"https://www.imdb.com/title/{resolved_imdb}/",
                "rotten_tomatoes": f"https://www.rottentomatoes.com/search?search={canonical_q}",
                "tmdb": f"https://www.themoviedb.org/search?query={canonical_q}",
            },
            "poster_url": meta.get("poster") or f"https://images.metahub.space/poster/medium/{resolved_imdb}/img",
            "art_url": meta.get("background") or f"https://images.metahub.space/background/medium/{resolved_imdb}/img",
            "tagline": str(meta.get("awards") or "").strip(),
            "summary": str(meta.get("description") or "").strip(),
            "duration_minutes": runtime_min,
            "content_rating": None,
            "release_date": str(meta.get("released") or "")[:10] or None,
            "release_date_br": None,
            "genres": genres,
            "ratings": ratings,
            "cast": cast,
            "crew": {
                "directors": directors,
                "writers": writers,
                "producers": [],
            },
            "reviews": [],
            "seasons": seasons,
            "season_count": len(seasons),
            "episode_count": total_eps,
            "initial_episodes": initial_episodes,
            "similar": [],
            "facts": {
                "studio": None,
                "countries": [str(meta["country"])] if meta.get("country") else [],
                "release_date_br": None,
                "content_rating": None,
                "duration_minutes": runtime_min,
                "imdb_id": resolved_imdb,
            },
            "_seasons_map": seasons_map,
        }
        self._meta_cache[cache_key] = (time.time(), payload)
        return payload

    async def get_cinemeta_season_episodes(self, imdb_id: str, season_number: int) -> list[dict[str, Any]]:
        details = await self.get_fallback_details(title=imdb_id, media_type="show", imdb_id=imdb_id)
        if not details:
            return []
        smap = details.get("_seasons_map") or {}
        return list(smap.get(season_number) or [])

    async def _search_justwatch(
        self, client: httpx.AsyncClient, query: str, first: int = 16
    ) -> list[dict[str, Any]]:
        gql = """
        query SearchTitles($q: String!, $first: Int!) {
          popularTitles(country: BR, first: $first, filter: {searchQuery: $q, objectTypes: [MOVIE, SHOW]}) {
            edges {
              node {
                id
                objectType
                content(country: BR, language: "pt-BR") {
                  title
                  originalTitle
                  originalReleaseYear
                  shortDescription
                  posterUrl
                  backdrops { backdropUrl }
                  genres { shortName translation(language: "pt") }
                  externalIds { imdbId }
                  scoring { imdbScore tomatoMeter }
                }
              }
            }
          }
        }
        """
        try:
            r = await client.post(
                _JUSTWATCH_GQL,
                json={"query": gql, "variables": {"q": query, "first": first}},
                headers={"Content-Type": "application/json"},
            )
            if r.status_code != 200:
                return []
            edges = (r.json().get("data") or {}).get("popularTitles", {}).get("edges") or []
            out: list[dict[str, Any]] = []
            for e in edges:
                card = _justwatch_node_to_card(e.get("node") or {})
                if card:
                    out.append(card)
            return out
        except Exception:
            return []

    async def _browse_justwatch(
        self,
        client: httpx.AsyncClient,
        *,
        wave: int,
        collection: str,
        genre_slug: str,
        media_type: str,
        min_imdb: float,
        current_year: int,
    ) -> list[dict[str, Any]]:
        cursor_key = f"{collection}:{genre_slug}:{media_type}:{min_imdb:.1f}"
        if wave <= 1:
            self._jw_cursors.pop(cursor_key, None)
        after = self._jw_cursors.get(cursor_key)
        if wave > 1 and after == "__END__":
            return []

        obj_types = (
            ["MOVIE"]
            if media_type == "movie"
            else ["SHOW"]
            if media_type == "show"
            else ["MOVIE", "SHOW"]
        )
        jw_genres = _SLUG_TO_JW_GENRES.get(genre_slug) or None
        sort_by = "TRENDING" if collection == "trending" else "POPULAR"
        eff_min_imdb = max(min_imdb, 7.8 if collection == "must_watch" else 0.0)

        filter_obj: dict[str, Any] = {"objectTypes": obj_types}
        if jw_genres:
            filter_obj["genres"] = jw_genres
        if eff_min_imdb > 0:
            filter_obj["imdbScore"] = {"min": eff_min_imdb}

        gql = f"""
        query BrowseTitles($first: Int!, $after: String, $filter: TitleFilter) {{
          popularTitles(country: BR, first: $first, after: $after, sortBy: {sort_by}, filter: $filter) {{
            pageInfo {{ hasNextPage endCursor }}
            edges {{
              node {{
                id
                objectType
                content(country: BR, language: "pt-BR") {{
                  title
                  originalTitle
                  originalReleaseYear
                  shortDescription
                  posterUrl
                  backdrops {{ backdropUrl }}
                  genres {{ shortName translation(language: "pt") }}
                  externalIds {{ imdbId }}
                  scoring {{ imdbScore tomatoMeter }}
                }}
              }}
            }}
          }}
        }}
        """
        try:
            r = await client.post(
                _JUSTWATCH_GQL,
                json={
                    "query": gql,
                    "variables": {"first": 40, "after": after, "filter": filter_obj},
                },
                headers={"Content-Type": "application/json"},
            )
            if r.status_code != 200:
                return []
            pt = (r.json().get("data") or {}).get("popularTitles") or {}
            page_info = pt.get("pageInfo") or {}
            if page_info.get("hasNextPage") and page_info.get("endCursor"):
                self._jw_cursors[cursor_key] = str(page_info["endCursor"])
            else:
                self._jw_cursors[cursor_key] = "__END__"

            out: list[dict[str, Any]] = []
            for e in pt.get("edges") or []:
                card = _justwatch_node_to_card(e.get("node") or {})
                if not card or not card.get("poster_url"):
                    continue
                if card.get("year") and card["year"] > current_year:
                    continue
                if collection == "trending":
                    card["hype"] = True
                out.append(card)
            return out
        except Exception:
            return []

    async def _search_cinemeta(
        self, client: httpx.AsyncClient, cm_type: str, query: str
    ) -> list[dict[str, Any]]:
        encoded = urllib.parse.quote(query)
        url = f"{_CINEMETA_BASE}/catalog/{cm_type}/top/search={encoded}.json"
        media_type = "show" if cm_type == "series" else "movie"
        try:
            r = await client.get(url)
            if r.status_code != 200:
                return []
            metas = r.json().get("metas") or []
            out: list[dict[str, Any]] = []
            for m in metas[:20]:
                card = _cinemeta_meta_to_card(m, media_type)
                if card:
                    out.append(card)
            return out
        except Exception:
            return []

    async def _browse_cinemeta(
        self,
        client: httpx.AsyncClient,
        cm_type: str,
        catalog_id: str,
        genre: Optional[str],
        skip: int,
    ) -> list[dict[str, Any]]:
        parts = []
        if genre:
            parts.append(f"genre={urllib.parse.quote(genre)}")
        if skip > 0:
            parts.append(f"skip={skip}")
        suffix = f"/{'&'.join(parts)}" if parts else ""
        url = f"{_CINEMETA_BASE}/catalog/{cm_type}/{catalog_id}{suffix}.json"
        media_type = "show" if cm_type == "series" else "movie"
        try:
            r = await client.get(url)
            if r.status_code != 200:
                return []
            metas = r.json().get("metas") or []
            out: list[dict[str, Any]] = []
            for m in metas:
                card = _cinemeta_meta_to_card(m, media_type)
                if card and card.get("poster_url"):
                    out.append(card)
            return out
        except Exception:
            return []

    async def _search_imdb_suggest(
        self, client: httpx.AsyncClient, query: str
    ) -> list[dict[str, Any]]:
        cleaned = re.sub(r"\s+", " ", query.strip().lower())
        first_char = next((ch for ch in cleaned if ch.isalnum()), None)
        if not first_char:
            return []
        encoded = urllib.parse.quote(cleaned)
        url = f"{_IMDB_SUGGEST_BASE}/{first_char}/{encoded}.json"
        try:
            r = await client.get(url)
            if r.status_code != 200:
                return []
            rows = r.json().get("d") or []
            out: list[dict[str, Any]] = []
            for row in rows[:16]:
                card = _imdb_suggest_item_to_card(row)
                if card:
                    out.append(card)
            return out
        except Exception:
            return []

    async def _search_tvmaze(
        self, client: httpx.AsyncClient, query: str
    ) -> list[dict[str, Any]]:
        try:
            r = await client.get(f"{_TVMAZE_BASE}/search/shows", params={"q": query})
            if r.status_code != 200:
                return []
            out: list[dict[str, Any]] = []
            for row in (r.json() or [])[:12]:
                card = _tvmaze_show_to_card(row.get("show") or {})
                if card:
                    out.append(card)
            return out
        except Exception:
            return []
