from __future__ import annotations

import asyncio
from collections import Counter
from datetime import date, datetime, timedelta
import re
import time
import urllib.parse
from typing import Any, Optional
import httpx

from backend.catalog_providers import MultiRepoCatalogClient, merge_catalog_items
from backend.config import PlexSettings
from backend.plex_oauth import extract_plex_fallback_urls, is_local_https_url

# Map PT-BR and English Plex library genre names -> Plex Discover category slugs
_GENRE_TO_SLUG: dict[str, tuple[str, str]] = {
    "action": ("action", "Ação"),
    "ação": ("action", "Ação"),
    "ação & aventura": ("action", "Ação & Aventura"),
    "action & adventure": ("action", "Ação & Aventura"),
    "adventure": ("action", "Aventura"),
    "aventura": ("action", "Aventura"),
    "animation": ("animation", "Animação"),
    "animação": ("animation", "Animação"),
    "anime": ("anime", "Anime"),
    "comedy": ("comedy", "Comédia"),
    "comédia": ("comedy", "Comédia"),
    "crime": ("crime", "Crime"),
    "policial": ("crime", "Crime"),
    "documentary": ("documentary", "Documentário"),
    "documentário": ("documentary", "Documentário"),
    "drama": ("drama", "Drama"),
    "family": ("family", "Família"),
    "família": ("family", "Família"),
    "fantasy": ("sci-fi-and-fantasy", "Fantasia"),
    "fantasia": ("sci-fi-and-fantasy", "Fantasia"),
    "history": ("drama", "História"),
    "história": ("drama", "História"),
    "horror": ("horror", "Terror"),
    "terror": ("horror", "Terror"),
    "music": ("music", "Música"),
    "música": ("music", "Música"),
    "musical": ("music", "Musical"),
    "mystery": ("thriller", "Mistério"),
    "mistério": ("thriller", "Mistério"),
    "mistério & thriller": ("thriller", "Suspense"),
    "romance": ("romance", "Romance"),
    "sci-fi": ("sci-fi-and-fantasy", "Ficção Científica"),
    "science fiction": ("sci-fi-and-fantasy", "Ficção Científica"),
    "ficção científica": ("sci-fi-and-fantasy", "Ficção Científica"),
    "sci-fi & fantasy": ("sci-fi-and-fantasy", "Ficção Científica & Fantasia"),
    "ficção científica & fantasia": ("sci-fi-and-fantasy", "Ficção Científica & Fantasia"),
    "thriller": ("thriller", "Suspense"),
    "suspense": ("thriller", "Suspense"),
    "war": ("war", "Guerra"),
    "guerra": ("war", "Guerra"),
    "guerra & política": ("war", "Guerra"),
    "western": ("western", "Faroeste"),
    "faroeste": ("western", "Faroeste"),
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

_EXPLORE_GENRES: list[dict[str, str]] = [
    {"slug": "action", "label": "Ação"},
    {"slug": "adventure", "label": "Aventura"},
    {"slug": "animation", "label": "Animação"},
    {"slug": "comedy", "label": "Comédia"},
    {"slug": "crime", "label": "Crime"},
    {"slug": "documentary", "label": "Documentário"},
    {"slug": "drama", "label": "Drama"},
    {"slug": "family", "label": "Família"},
    {"slug": "sci-fi-and-fantasy", "label": "Ficção & Fantasia"},
    {"slug": "horror", "label": "Terror"},
    {"slug": "mystery", "label": "Mistério"},
    {"slug": "romance", "label": "Romance"},
    {"slug": "thriller", "label": "Suspense"},
    {"slug": "war", "label": "Guerra"},
    {"slug": "western", "label": "Faroeste"},
]
_GENRE_LABEL_BY_SLUG: dict[str, str] = {g["slug"]: g["label"] for g in _EXPLORE_GENRES}

_DISCOVER_BASE = "https://discover.provider.plex.tv"
_JUSTWATCH_GQL = "https://apis.justwatch.com/graphql"
_YT_VIDEO_ID_RE = re.compile(r'"videoId":"([a-zA-Z0-9_-]{11})"')

_JW_VOD_MONETIZATION = {"FLATRATE", "RENT", "BUY", "FREE", "ADS"}
_JW_IGNORED_PACKAGES = {
    "imdb",
    "plex",
    "tmdb",
    "letterboxd",
    "barnes & noble",
    "barnes and noble",
    "target",
    "walmart",
    "best buy",
    "gruv",
}
_VOD_STUDIO_HINTS = (
    "netflix",
    "apple tv",
    "hulu",
    "shudder",
    "peacock",
    "disney+",
    "prime video",
    "max original",
    "tubi",
)
_CINEMA_STUDIO_HINTS = (
    "sony pictures",
    "paramount pictures",
    "universal pictures",
    "warner bros",
    "20th century",
    "focus features",
    "a24",
    "lionsgate",
    "miramax",
    "blumhouse",
    "walt disney pictures",
    "pixar",
    "dreamworks",
    "searchlight",
    "neon",
)


def classify_movie_release_channel(
    jw_offers: list[dict[str, Any]],
    jw_upcoming: list[dict[str, Any]],
    studios: list[str] | None = None,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Determine whether an upcoming movie is releasing in Theaters ('cinema') or
    directly on VOD/Streaming ('vod').
    Returns (channel, label_pt, provider_name).
    """
    has_cinema = any(
        str(off.get("monetizationType") or "").upper() == "CINEMA"
        for off in (jw_offers or [])
    )

    # 1. Explicit streaming/subscription or digital rental offer (excluding physical retailers)
    for off in jw_offers or []:
        mtype = str(off.get("monetizationType") or "").upper()
        pkg = str((off.get("package") or {}).get("clearName") or "").strip()
        if pkg.lower() in _JW_IGNORED_PACKAGES:
            continue
        if mtype in ("FLATRATE", "RENT", "FREE", "ADS"):
            label = f"📺 VOD · {pkg}" if pkg else "📺 VOD"
            return "vod", label, pkg or None
        if mtype == "BUY" and not has_cinema:
            label = f"📺 VOD · {pkg}" if pkg else "📺 VOD"
            return "vod", label, pkg or None

    # 2. Explicit upcoming streaming/VOD release package on JustWatch (e.g. Netflix, Prime Video, Apple TV+)
    for up in jw_upcoming or []:
        pkg = str((up.get("package") or {}).get("clearName") or "").strip()
        if pkg and pkg.lower() not in _JW_IGNORED_PACKAGES:
            return "vod", f"📺 VOD · {pkg}", pkg

    # 3. Explicit Cinema ticketing offers (Fandango, Cinemark, Regal, Atom Tickets, etc.)
    if has_cinema:
        return "cinema", "🎟️ Cinemas", None

    # 4. Studio/distributor fallback from Plex metadata when JustWatch has no offer yet
    studio_text = " | ".join(str(s or "") for s in (studios or [])).lower()
    if studio_text:
        for kw in _VOD_STUDIO_HINTS:
            if kw in studio_text:
                pretty = next((s for s in (studios or []) if kw in str(s).lower()), None)
                return "vod", f"📺 VOD · {pretty}" if pretty else "📺 VOD", pretty
        for kw in _CINEMA_STUDIO_HINTS:
            if kw in studio_text:
                return "cinema", "🎟️ Cinemas", None

    return None, None, None


_PT_MONTHS = (
    "",
    "jan",
    "fev",
    "mar",
    "abr",
    "mai",
    "jun",
    "jul",
    "ago",
    "set",
    "out",
    "nov",
    "dez",
)


def format_upcoming_date_pt(iso_date: str, today: Optional[date] = None) -> tuple[str, str, int]:
    """
    Format 'YYYY-MM-DD' into (short_br_label, countdown_label, days_until).
    Example: ('25 dez', 'Em 4 dias', 4) or ('13 jan 2027', 'Em 23 dias', 23).
    """
    ref = today or date.today()
    dt = date.fromisoformat(iso_date[:10])
    delta = (dt - ref).days
    short = f"{dt.day:02d} {_PT_MONTHS[dt.month]}"
    if dt.year != ref.year:
        short = f"{short} {dt.year}"
    if delta <= 0:
        countdown = "Hoje"
    elif delta == 1:
        countdown = "Amanhã"
    else:
        countdown = f"Em {delta} dias"
    return short, countdown, delta
def _norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (title or "").lower())


def _extract_plex_guid_id(guid: Optional[str]) -> Optional[str]:
    if not guid or not str(guid).startswith("plex://"):
        return None
    parts = str(guid).rstrip("/").split("/")
    return parts[-1] if parts else None


def parse_plex_ratings(item: dict) -> dict[str, Any]:
    """
    Extract IMDb (0-10), Rotten Tomatoes Critic (0-100%), and Rotten Tomatoes Audience (0-100%)
    from a Plex Discover or local Plex metadata object.
    """
    imdb: Optional[float] = None
    rt_critic: Optional[int] = None
    rt_audience: Optional[int] = None
    tmdb: Optional[float] = None

    for r in item.get("Rating", []) or []:
        img = str(r.get("image") or "").lower()
        rtype = str(r.get("type") or "").lower()
        val = r.get("value")
        if val is None:
            continue
        try:
            fval = float(val)
        except (TypeError, ValueError):
            continue

        if "imdb://" in img:
            imdb = round(fval, 1)
        elif "rottentomatoes://" in img:
            pct = int(round(fval * 10)) if fval <= 10.0 else int(round(fval))
            pct = max(0, min(100, pct))
            if rtype == "critic" or img.endswith(".ripe") or img.endswith(".rotten"):
                rt_critic = pct
            else:
                rt_audience = pct
        elif "themoviedb://" in img:
            tmdb = round(fval, 1)

    # Fallback to top-level rating / audienceRating fields
    if rt_critic is None and item.get("rating") is not None:
        r_img = str(item.get("ratingImage") or "").lower()
        try:
            fval = float(item["rating"])
            if "rottentomatoes://" in r_img:
                rt_critic = max(0, min(100, int(round(fval * 10)) if fval <= 10.0 else int(round(fval))))
            elif "imdb://" in r_img and imdb is None:
                imdb = round(fval, 1)
        except (TypeError, ValueError):
            pass

    if item.get("audienceRating") is not None:
        a_img = str(item.get("audienceRatingImage") or "").lower()
        try:
            fval = float(item["audienceRating"])
            if "rottentomatoes://" in a_img and rt_audience is None:
                rt_audience = max(0, min(100, int(round(fval * 10)) if fval <= 10.0 else int(round(fval))))
            elif "imdb://" in a_img and imdb is None:
                imdb = round(fval, 1)
        except (TypeError, ValueError):
            pass

    return {
        "imdb": imdb,
        "rt_critic": rt_critic,
        "rt_audience": rt_audience,
        "tmdb": tmdb,
    }


def compute_recommendation_score(
    ratings: dict[str, Any],
    genre_overlap: int,
    from_seed_match: bool,
    year: Optional[int],
    is_recent_lane: bool = False,
) -> Optional[float]:
    """
    Score a candidate recommendation based on critic consensus (IMDb + Rotten Tomatoes)
    and personalized affinity to the user's Plex library & watch history.
    Returns None if ratings fall below quality thresholds.
    """
    imdb = ratings.get("imdb")
    rt_c = ratings.get("rt_critic")
    rt_a = ratings.get("rt_audience")

    # Require at least one recognized critic/IMDb rating
    if imdb is None and rt_c is None:
        return None

    # Quality floor so low-rated content never pollutes recommendations
    if not is_recent_lane:
        if imdb is not None and imdb < 7.0 and (rt_c is None or rt_c < 80):
            return None
        if rt_c is not None and rt_c < 68 and (imdb is None or imdb < 7.5):
            return None
    else:
        # Recent releases (last 2 years) can have slightly lower thresholds but still well-reviewed
        if imdb is not None and imdb < 6.7 and (rt_c is None or rt_c < 75):
            return None
        if rt_c is not None and rt_c < 65 and (imdb is None or imdb < 7.2):
            return None

    # Critic/IMDb composite (0..70 pts)
    components: list[tuple[float, float]] = []
    if imdb is not None:
        components.append((min(10.0, max(0.0, imdb)) / 10.0, 0.45))
    if rt_c is not None:
        components.append((rt_c / 100.0, 0.40))
    if rt_a is not None:
        components.append((rt_a / 100.0, 0.15))

    w_total = sum(w for _, w in components) or 1.0
    quality_norm = sum(v * w for v, w in components) / w_total
    score = quality_norm * 68.0

    # Bonus for having BOTH IMDb and Rotten Tomatoes confirmed
    if imdb is not None and rt_c is not None:
        score += 5.0

    # Personalization affinity (0..27 pts)
    score += min(15.0, genre_overlap * 5.0)
    if from_seed_match:
        score += 12.0

    # Slight recency boost for recent acclaim
    cur_year = datetime.now().year
    if year and year >= cur_year - 1:
        score += 4.0 if is_recent_lane else 2.0

    return round(min(100.0, score), 1)


class HomeDiscoverService:
    """
    Builds the personalized Home dashboard:
    - Continue Watching & Recently Watched (Movies + TV from local Plex)
    - Top-Rated Series for You (IMDb + Rotten Tomatoes + Taste Profile)
    - Top-Rated Movies for You (IMDb + Rotten Tomatoes + Taste Profile)
    - Recent Well-Reviewed Releases for You
    - Official YouTube Trailer Lookup
    """

    def __init__(self) -> None:
        self._cache: Optional[tuple[float, dict[str, Any]]] = None
        self._cache_ttl = 30 * 60
        self._trailer_cache: dict[str, dict[str, Any]] = {}
        self._release_channel_cache: dict[str, tuple[Optional[str], Optional[str], Optional[str]]] = {}
        self._details_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._season_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._last_profile: Optional[dict[str, Any]] = None
        self._explore_pool: list[dict[str, Any]] = []
        self._explore_seen_keys: set[str] = set()
        self._explore_wave: int = 0
        self._explore_exhausted: bool = False
        self._scoped_pools: dict[str, dict[str, Any]] = {}
        self._wave_lock = asyncio.Lock()
        self._catalog = MultiRepoCatalogClient()

    def invalidate_cache(self) -> None:
        self._cache = None
        self._last_profile = None
        self._explore_pool = []
        self._explore_seen_keys = set()
        self._explore_wave = 0
        self._explore_exhausted = False
        self._scoped_pools = {}

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Accept-Language": "pt-BR,pt;q=0.9",
            "X-Plex-Language": "pt-BR",
            "X-Plex-Token": token.strip(),
            "X-Plex-Product": "PlexCurator",
            "X-Plex-Client-Identifier": "plex-curator-local-app",
        }

    async def get_home_feed(self, plex_cfg: PlexSettings, force_refresh: bool = False) -> dict[str, Any]:
        if not plex_cfg.token.strip():
            raise ValueError("Token do Plex não configurado.")

        if not force_refresh and self._cache and (time.time() - self._cache[0]) < self._cache_ttl:
            return self._cache[1]

        base_url = plex_cfg.url.rstrip("/")
        headers = self._headers(plex_cfg.token)
        current_year = datetime.now().year

        async with httpx.AsyncClient(timeout=20.0, headers=headers, follow_redirects=True) as client:
            # 1. Inspect local Plex libraries & history
            profile = await self._build_local_profile(client, base_url)

            # 2. Fetch personalized candidates from Plex Discover in parallel
            top_slugs = [g["slug"] for g in profile["top_genres"][:4]]
            if not top_slugs:
                top_slugs = ["drama", "thriller", "sci-fi-and-fantasy", "crime"]

            seed_items = profile["seed_items"][:7]

            raw_candidates, coming_soon, trending_pack = await asyncio.gather(
                self._fetch_discover_candidates(
                    client=client,
                    top_slugs=top_slugs,
                    seed_items=seed_items,
                    owned_guids=profile["owned_guids"],
                    owned_titles=profile["owned_titles"],
                    current_year=current_year,
                ),
                self._fetch_coming_soon(client=client, max_days_ahead=45),
                self._fetch_home_trending_and_top10(client=client, current_year=current_year),
            )

            # 3. Enrich personalized candidates + trending/top10 in one unified batch
            merged_raw = dict(raw_candidates)
            for rk, item in trending_pack["raw"].items():
                if rk not in merged_raw:
                    merged_raw[rk] = item
                else:
                    merged_raw[rk]["lanes"].update(item.get("lanes") or set())

            enriched = await self._enrich_candidates_batch(client, merged_raw)
            enriched_by_rk = {e["rating_key"]: e for e in enriched if e.get("rating_key")}

        # 4. Score and partition into curated lanes + deep Explore infinite-scroll pool
        top_slug_set = set(top_slugs)
        top_shows: list[dict[str, Any]] = []
        top_movies: list[dict[str, Any]] = []
        recent_picks: list[dict[str, Any]] = []
        explore_pool: list[dict[str, Any]] = []
        seen_explore: set[str] = set()

        for item in enriched:
            entry_all = self._score_and_annotate(
                item=item,
                top_slug_set=top_slug_set,
                current_year=current_year,
                is_recent_lane=False,
            )
            rk = item.get("rating_key") or _norm_title(item.get("title", ""))
            if entry_all is not None:
                if item["media_type"] == "show":
                    top_shows.append(entry_all)
                elif item["media_type"] == "movie":
                    top_movies.append(entry_all)
                if rk and rk not in seen_explore:
                    seen_explore.add(rk)
                    explore_pool.append(entry_all)

            year = item.get("year")
            is_recent = bool(year and (current_year - 2) <= year <= current_year)
            is_trending = bool(item.get("is_trending"))
            if is_recent or (is_trending and year and year >= current_year - 3):
                entry_recent = self._score_and_annotate(
                    item=item,
                    top_slug_set=top_slug_set,
                    current_year=current_year,
                    is_recent_lane=True,
                )
                if entry_recent is not None:
                    if is_trending:
                        entry_recent["match_score"] = round(min(100.0, entry_recent["match_score"] + 5.0), 1)
                        entry_recent["hype"] = True
                    recent_picks.append(entry_recent)

        top_shows.sort(key=lambda x: (-x["match_score"], -(x["ratings"].get("imdb") or 0)))
        top_movies.sort(key=lambda x: (-x["match_score"], -(x["ratings"].get("imdb") or 0)))
        explore_pool.sort(key=lambda x: (-x["match_score"], -(x["ratings"].get("imdb") or 0)))
        recent_picks.sort(
            key=lambda x: (
                -(x.get("year") or 0),
                -(1 if x.get("hype") else 0),
                -x["match_score"],
                -(x["ratings"].get("imdb") or 0),
            )
        )

        # Build Home Trending Now, Top 10 Movies, Top 10 Shows, Hero Slides & Genre Lanes
        # Powered by real live JustWatch Brazil (BR) + Global (US) popularity & trending charts!
        jw_top_movies: list[dict[str, Any]] = trending_pack.get("top_10_movies") or []
        jw_top_shows: list[dict[str, Any]] = trending_pack.get("top_10_shows") or []
        jw_trending: list[dict[str, Any]] = trending_pack.get("trending_now") or []

        def _is_owned_item(it: dict[str, Any]) -> bool:
            rk = str(it.get("rating_key") or "")
            if rk and rk in profile["owned_guids"]:
                return True
            t1 = _norm_title(str(it.get("title") or ""))
            t2 = _norm_title(str(it.get("original_title") or ""))
            return (bool(t1) and t1 in profile["owned_titles"]) or (bool(t2) and t2 in profile["owned_titles"])

        def _annotate_ownership(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for it in items:
                owned = _is_owned_item(it)
                out.append({**it, "in_library": owned, "in_plex": owned})
            return out

        top_10_movies = _annotate_ownership(jw_top_movies[:10])
        top_10_shows = _annotate_ownership(jw_top_shows[:10])

        # Fallback to Plex Discover scored pools only if JustWatch returned fewer than 10
        for bucket, fallback_src in ((top_10_movies, top_movies), (top_10_shows, top_shows)):
            existing_titles = {_norm_title(str(x.get("original_title") or x.get("title") or "")) for x in bucket}
            for cand in fallback_src:
                if len(bucket) >= 10:
                    break
                nt = _norm_title(str(cand.get("original_title") or cand.get("title") or ""))
                if nt and nt not in existing_titles:
                    existing_titles.add(nt)
                    bucket.append(cand)

        for idx, it in enumerate(top_10_movies, start=1):
            it["rank"] = idx
        for idx, it in enumerate(top_10_shows, start=1):
            it["rank"] = idx

        # Trending Now: distinct fastest-rising BR + Global titles (avoid mirroring Top 10 #1-#6 verbatim!)
        top_head_keys = {
            _norm_title(str(x.get("original_title") or x.get("title") or ""))
            for x in (top_10_movies[:5] + top_10_shows[:5])
        }
        trending_distinct: list[dict[str, Any]] = []
        seen_trend: set[str] = set()
        for it in _annotate_ownership(jw_trending):
            nt = _norm_title(str(it.get("original_title") or it.get("title") or ""))
            if not nt or nt in seen_trend or nt in top_head_keys:
                continue
            seen_trend.add(nt)
            trending_distinct.append(it)
            if len(trending_distinct) >= 16:
                break
        # If distinct filter left fewer than 10, top up with remaining jw_trending
        if len(trending_distinct) < 10:
            for it in _annotate_ownership(jw_trending):
                nt = _norm_title(str(it.get("original_title") or it.get("title") or ""))
                if nt and nt not in seen_trend:
                    seen_trend.add(nt)
                    trending_distinct.append(it)
                if len(trending_distinct) >= 14:
                    break
        trending_now = trending_distinct if trending_distinct else recent_picks[:14]

        # Hero Carousel: strictly RECENT (current_year-2..current_year) high-hype BR/Global titles
        # with crisp widescreen backdrop art that are NOT already in the user's Plex!
        hero_candidates: list[dict[str, Any]] = []
        seen_hero: set[str] = set()
        hero_pool = list(top_10_movies) + list(top_10_shows) + list(trending_now) + list(recent_picks)
        for min_yr, min_imdb in ((current_year - 1, 6.8), (current_year - 2, 6.5), (current_year - 4, 6.0)):
            for it in hero_pool:
                nt = _norm_title(str(it.get("original_title") or it.get("title") or ""))
                if not nt or nt in seen_hero or _is_owned_item(it):
                    continue
                if not it.get("art_url"):
                    continue
                yr = it.get("year") or 0
                r = it.get("ratings") or {}
                imdb = float(r.get("imdb") or 0)
                rt = int(r.get("rt_critic") or 0)
                if yr < min_yr:
                    continue
                if imdb < min_imdb and rt < 75:
                    continue
                seen_hero.add(nt)
                hero_candidates.append(it)
                if len(hero_candidates) >= 6:
                    break
            if len(hero_candidates) >= 6:
                break

        # Build 4-5 Major Genre Lanes for Home (combining user's top genres + universal favorites)
        desired_genre_slugs = list(
            dict.fromkeys([*top_slugs[:3], "action", "sci-fi-and-fantasy", "thriller", "drama", "comedy"])
        )[:5]
        genre_lanes: list[dict[str, Any]] = []
        for g_slug in desired_genre_slugs:
            g_label = _GENRE_LABEL_BY_SLUG.get(g_slug, g_slug.title())
            matched_items = []
            for it in explore_pool:
                item_slugs = {_GENRE_TO_SLUG[g.lower()][0] for g in (it.get("genres") or []) if g.lower() in _GENRE_TO_SLUG}
                if g_slug in item_slugs:
                    matched_items.append(it)
                if len(matched_items) >= 14:
                    break
            if len(matched_items) >= 4:
                genre_lanes.append(
                    {
                        "slug": g_slug,
                        "title": g_label,
                        "items": matched_items,
                    }
                )

        # Save deep pagination state for /api/explore infinite scroll
        self._last_profile = profile
        self._explore_pool = explore_pool
        self._explore_seen_keys = set(seen_explore)
        self._explore_wave = 1
        self._explore_exhausted = False

        payload = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "plex_server_offline": bool(profile.get("plex_server_offline")),
            "plex_server_error": profile.get("plex_server_error"),
            "taste_profile": {
                "total_movies": profile["total_movies"],
                "total_shows": profile["total_shows"],
                "watched_movies": profile["watched_movies"],
                "watched_shows": profile["watched_shows"],
                "top_genres": profile["top_genres"][:6],
                "seed_titles": [s["title"] for s in seed_items],
            },
            "hero_slides": hero_candidates[:6],
            "continue_and_recent": profile["continue_and_recent"][:14],
            "in_my_plex": profile["owned_library_recent"][:24],
            "owned_titles": sorted(profile["owned_titles"]),
            "trending_now": trending_now[:16],
            "top_10_movies": top_10_movies[:10],
            "top_10_shows": top_10_shows[:10],
            "genre_lanes": genre_lanes,
            "available_genres": _EXPLORE_GENRES,
            "top_shows": top_shows[:12],
            "top_movies": top_movies[:12],
            "recent_acclaimed": recent_picks[:18],
            "coming_soon": coming_soon[:20],
            "explore_initial": explore_pool[:24],
            "explore_has_more": True,
        }
        self._cache = (time.time(), payload)
        return payload

    def _score_and_annotate(
        self,
        item: dict[str, Any],
        top_slug_set: set[str],
        current_year: int,
        is_recent_lane: bool = False,
    ) -> Optional[dict[str, Any]]:
        item_slugs = set()
        for g in item.get("genres") or []:
            mapped = _GENRE_TO_SLUG.get(g.lower())
            if mapped:
                item_slugs.add(mapped[0])
        overlap = len(item_slugs & top_slug_set)
        from_seed = bool(item.get("seed_source"))
        year = item.get("year")

        reasons: list[str] = []
        if from_seed:
            reasons.append(f"Relacionado a {item['seed_source']}")
        matched_labels = [
            _GENRE_TO_SLUG[g.lower()][1]
            for g in (item.get("genres") or [])
            if g.lower() in _GENRE_TO_SLUG and _GENRE_TO_SLUG[g.lower()][0] in top_slug_set
        ]
        if matched_labels:
            dedup_labels = list(dict.fromkeys(matched_labels))[:2]
            reasons.append(" · ".join(dedup_labels))
        reason = " | ".join(reasons) if reasons else "Altamente avaliado pela crítica"

        score = compute_recommendation_score(
            ratings=item["ratings"],
            genre_overlap=overlap,
            from_seed_match=from_seed,
            year=year,
            is_recent_lane=is_recent_lane,
        )
        if score is None:
            return None
        return {**item, "reason": reason, "match_score": score}

    async def _fetch_home_trending_and_top10(
        self, client: httpx.AsyncClient, current_year: int
    ) -> dict[str, Any]:
        """
        Fetch REAL live Brazil (BR) + Global (US) Trending & Top 10 Movies/Series charts
        via JustWatch GraphQL (never Plex's ad-supported old-movie Free VOD catalog!).
        """
        async def _query_jw(country: str, object_types: list[str], sort_by: str, first: int = 16) -> list[dict[str, Any]]:
            gql = f"""query GetPopular($country: Country!, $types: [ObjectType!], $first: Int!) {{
              popularTitles(country: $country, first: $first, sortBy: {sort_by}, filter: {{ objectTypes: $types }}) {{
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
            }}"""
            try:
                async with httpx.AsyncClient(
                    timeout=10.0,
                    headers={"Content-Type": "application/json", "User-Agent": "PlexCurator/1.1"},
                ) as jw_client:
                    r = await jw_client.post(
                        _JUSTWATCH_GQL,
                        json={
                            "query": gql,
                            "variables": {"country": country, "types": object_types, "first": first},
                        },
                    )
                    if r.status_code != 200:
                        return []
                    edges = (r.json().get("data") or {}).get("popularTitles", {}).get("edges") or []
                    out: list[dict[str, Any]] = []
                    for edge in edges:
                        parsed = parse_justwatch_popular_node(edge.get("node") or {}, current_year=current_year)
                        if parsed:
                            parsed["_region"] = country
                            out.append(parsed)
                    return out
            except Exception:
                return []

        br_trend, us_trend, br_movies, us_movies, br_shows, us_shows = await asyncio.gather(
            _query_jw("BR", ["MOVIE", "SHOW"], "TRENDING", 18),
            _query_jw("US", ["MOVIE", "SHOW"], "TRENDING", 18),
            _query_jw("BR", ["MOVIE"], "POPULAR", 16),
            _query_jw("US", ["MOVIE"], "POPULAR", 16),
            _query_jw("BR", ["SHOW"], "POPULAR", 16),
            _query_jw("US", ["SHOW"], "POPULAR", 16),
            return_exceptions=True,
        )

        def _safe_list(val: Any) -> list[dict[str, Any]]:
            return val if isinstance(val, list) else []

        def _blend_br_global(br_list: list[dict[str, Any]], us_list: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
            """Interleave Brazil + Global rankings smoothly, deduplicating by IMDb ID or normalized title."""
            merged: list[dict[str, Any]] = []
            seen: set[str] = set()
            br_keys = {
                (it.get("imdb_id") or _norm_title(str(it.get("original_title") or it.get("title") or "")))
                for it in br_list
            }
            us_keys = {
                (it.get("imdb_id") or _norm_title(str(it.get("original_title") or it.get("title") or "")))
                for it in us_list
            }

            max_len = max(len(br_list), len(us_list))
            # Weight BR slightly first (2 BR, 1 Global pattern) so Brazilian hits lead while global hits stay fresh
            br_idx = 0
            us_idx = 0
            while len(merged) < limit and (br_idx < len(br_list) or us_idx < len(us_list)):
                for _ in range(2):
                    if br_idx < len(br_list) and len(merged) < limit:
                        it = br_list[br_idx]
                        br_idx += 1
                        k = it.get("imdb_id") or _norm_title(str(it.get("original_title") or it.get("title") or ""))
                        if k and k not in seen:
                            seen.add(k)
                            region_lbl = "🇧🇷 Brasil & Mundo" if k in us_keys else "🇧🇷 Em Alta no Brasil"
                            merged.append({**it, "reason": region_lbl, "hype": True})
                if us_idx < len(us_list) and len(merged) < limit:
                    it = us_list[us_idx]
                    us_idx += 1
                    k = it.get("imdb_id") or _norm_title(str(it.get("original_title") or it.get("title") or ""))
                    if k and k not in seen:
                        seen.add(k)
                        region_lbl = "🇧🇷 Brasil & Mundo" if k in br_keys else "🌍 Em Alta no Mundo"
                        merged.append({**it, "reason": region_lbl, "hype": True})
                if br_idx >= max_len and us_idx >= max_len:
                    break
            return merged

        trending_now = _blend_br_global(_safe_list(br_trend), _safe_list(us_trend), 22)
        top_10_movies = _blend_br_global(_safe_list(br_movies), _safe_list(us_movies), 14)
        top_10_shows = _blend_br_global(_safe_list(br_shows), _safe_list(us_shows), 14)

        return {
            "raw": {},
            "trending_now": trending_now,
            "top_10_movies": top_10_movies,
            "top_10_shows": top_10_shows,
        }

    async def get_explore_page(
        self,
        plex_cfg: PlexSettings,
        page: int = 1,
        media_type: str = "all",
        collection: str = "recommended",
        genre: str = "",
        sort: str = "recommended",
        min_rating: float = 0.0,
        page_size: int = 24,
    ) -> dict[str, Any]:
        """
        Paginated Explorar catalog with infinite vertical scroll + rich filters:
        - collection: 'recommended' | 'trending' | 'must_watch' (All-Time Must-Watch Classics!)
        - genre: any slug from _EXPLORE_GENRES (or '' for all)
        - sort: 'recommended' | 'latest' | 'year' | 'alpha' | 'rating' | 'trending'
        - min_rating: minimum IMDb score (0.0..9.5)
        """
        if not self._explore_pool or not self._last_profile:
            if plex_cfg.token.strip():
                try:
                    await self.get_home_feed(plex_cfg, force_refresh=False)
                except Exception:
                    pass
            if not self._last_profile:
                self._last_profile = {
                    "owned_guids": set(),
                    "owned_titles": set(),
                    "top_genres": [],
                    "seed_items": [],
                    "all_seed_items": [],
                }

        page = max(1, page)
        page_size = max(12, min(48, page_size))
        needed_total = page * page_size
        clean_genre = (genre or "").strip().lower()
        clean_coll = collection if collection in ("recommended", "trending", "must_watch") else "recommended"
        clean_sort = sort if sort in ("recommended", "latest", "year", "alpha", "rating", "trending") else "recommended"
        min_imdb = max(0.0, min(9.5, float(min_rating or 0.0)))

        # Use a dedicated cached pool when browsing a specific genre or collection ('trending' / 'must_watch')
        use_scoped = bool(clean_genre or clean_coll != "recommended")
        scope_key = f"{clean_coll}:{clean_genre}"

        async with self._wave_lock:
            if use_scoped:
                bucket = self._scoped_pools.setdefault(
                    scope_key, {"items": [], "seen": set(), "wave": 0, "exhausted": False}
                )
                # Seed scoped bucket from main pool first for instant results
                if bucket["wave"] == 0:
                    for it in self._explore_pool:
                        rk = it.get("rating_key")
                        if not rk or rk in bucket["seen"]:
                            continue
                        if self._item_matches_scope(it, clean_coll, clean_genre):
                            bucket["seen"].add(rk)
                            bucket["items"].append(it)
                attempts = 0
                while (
                    len(self._filter_explore_list(bucket["items"], media_type, min_imdb, clean_coll, clean_genre)) < needed_total
                    and not bucket["exhausted"]
                    and attempts < 2
                ):
                    attempts += 1
                    added = await self._fetch_scoped_explore_wave(
                        plex_cfg,
                        bucket,
                        clean_coll,
                        clean_genre,
                        media_type=media_type,
                        min_imdb=min_imdb,
                    )
                    if added == 0 and bucket["wave"] >= 30:
                        bucket["exhausted"] = True
                        break
                source_items = bucket["items"]
                exhausted = bucket["exhausted"] or bucket["wave"] >= 30
            else:
                attempts = 0
                while (
                    len(self._filter_explore_list(self._explore_pool, media_type, min_imdb, clean_coll, clean_genre)) < needed_total
                    and not self._explore_exhausted
                    and attempts < 2
                ):
                    attempts += 1
                    added = await self._fetch_next_explore_wave(
                        plex_cfg,
                        media_type=media_type,
                        min_imdb=min_imdb,
                    )
                    if added == 0 and self._explore_wave >= 35:
                        self._explore_exhausted = True
                        break
                source_items = self._explore_pool
                exhausted = self._explore_exhausted or self._explore_wave >= 35

        filtered = self._filter_explore_list(source_items, media_type, min_imdb, clean_coll, clean_genre)
        ordered = sort_explore_items(filtered, clean_sort)

        start = (page - 1) * page_size
        end = start + page_size
        slice_items = ordered[start:end]
        has_more = (end < len(ordered)) or (not exhausted)
        return {
            "page": page,
            "page_size": page_size,
            "media_type": media_type,
            "collection": clean_coll,
            "genre": clean_genre,
            "sort": clean_sort,
            "min_rating": min_imdb,
            "available_genres": _EXPLORE_GENRES,
            "items": slice_items,
            "has_more": has_more,
            "total_loaded": len(ordered),
        }

    def _item_matches_scope(self, item: dict[str, Any], collection: str, genre_slug: str) -> bool:
        if genre_slug:
            item_slugs = {
                _GENRE_TO_SLUG[g.lower()][0]
                for g in (item.get("genres") or [])
                if g.lower() in _GENRE_TO_SLUG
            }
            # Direct genre name match as well (e.g. 'adventure', 'mystery')
            raw_lowers = {g.lower() for g in (item.get("genres") or [])}
            if genre_slug not in item_slugs and genre_slug not in raw_lowers:
                return False
        if collection == "must_watch":
            r = item.get("ratings") or {}
            imdb = r.get("imdb") or 0
            rt = r.get("rt_critic") or 0
            if imdb < 7.8 and rt < 88:
                return False
        return True

    def _filter_explore_list(
        self,
        items: list[dict[str, Any]],
        media_type: str,
        min_imdb: float,
        collection: str,
        genre_slug: str,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for it in items:
            if media_type in ("movie", "show") and it.get("media_type") != media_type:
                continue
            if not self._item_matches_scope(it, collection, genre_slug):
                continue
            if min_imdb > 0:
                imdb = (it.get("ratings") or {}).get("imdb")
                if imdb is None or float(imdb) < min_imdb:
                    continue
            out.append(it)
        return out

    async def _fetch_scoped_explore_wave(
        self,
        plex_cfg: PlexSettings,
        bucket: dict[str, Any],
        collection: str,
        genre_slug: str,
        media_type: str = "all",
        min_imdb: float = 0.0,
    ) -> int:
        """Fetch deeper multi-repository waves (JustWatch + Cinemeta/IMDb + Plex Discover)."""
        profile = self._last_profile or {"owned_guids": set(), "owned_titles": set(), "top_genres": []}
        bucket["wave"] += 1
        wave = bucket["wave"]
        current_year = datetime.now().year
        has_token = bool(plex_cfg.token.strip())
        headers = self._headers(plex_cfg.token) if has_token else {}
        start_offset = (wave - 1) * 25

        # Always fetch deep multi-repo catalog wave (JustWatch + Cinemeta) in parallel
        multi_repo_task = self._catalog.browse_wave(
            wave=wave,
            collection=collection,
            genre_slug=genre_slug,
            media_type=media_type,
            min_imdb=min_imdb,
        )

        # Map sub-genres onto valid Plex Discover category slugs
        slug_map = {
            "adventure": "action",
            "mystery": "thriller",
            "fantasy": "sci-fi-and-fantasy",
        }
        discover_slug = slug_map.get(genre_slug, genre_slug)

        endpoints: list[tuple[str, str, dict[str, Any]]] = []
        if has_token and wave <= 6:
            if discover_slug:
                endpoints.extend(
                    [
                        ("popular", f"/library/categories/{discover_slug}/genre-popular", {"count": 30, "X-Plex-Container-Start": start_offset, "X-Plex-Container-Size": 30}),
                        ("trending", f"/library/categories/{discover_slug}/trending-{discover_slug}", {"count": 30, "X-Plex-Container-Start": start_offset, "X-Plex-Container-Size": 30}),
                        ("recent", f"/library/categories/{discover_slug}/recently-released", {"count": 30, "X-Plex-Container-Start": start_offset, "X-Plex-Container-Size": 30}),
                    ]
                )
            elif collection == "trending":
                if wave == 1:
                    endpoints.append(("trending", f"/hubs/sections/home/best-movies-of-{current_year}", {"count": 40}))
                slugs = ["drama", "action", "thriller", "sci-fi-and-fantasy", "comedy", "crime", "horror", "animation"]
                batch = slugs[((wave - 1) * 3) % len(slugs) : ((wave - 1) * 3) % len(slugs) + 3]
                for sl in batch:
                    endpoints.append(("trending", f"/library/categories/{sl}/recently-released", {"count": 30, "X-Plex-Container-Start": start_offset, "X-Plex-Container-Size": 30}))
            else:
                all_slugs = ["drama", "crime", "sci-fi-and-fantasy", "thriller", "action", "comedy", "animation", "war", "documentary", "horror", "romance", "western"]
                batch = all_slugs[((wave - 1) * 4) % len(all_slugs) : ((wave - 1) * 4) % len(all_slugs) + 4]
                for sl in batch:
                    endpoints.append(("popular", f"/library/categories/{sl}/genre-popular", {"count": 35, "X-Plex-Container-Start": start_offset, "X-Plex-Container-Size": 35}))

        async def _fetch_plex_discover_scoped() -> list[dict[str, Any]]:
            if not endpoints:
                return []
            raw_new: dict[str, dict[str, Any]] = {}
            async with httpx.AsyncClient(timeout=18.0, headers=headers, follow_redirects=True) as client:
                resps = await asyncio.gather(
                    *(client.get(f"{_DISCOVER_BASE}{path}", params=params) for _, path, params in endpoints),
                    return_exceptions=True,
                )
                for (lane, _, _), resp in zip(endpoints, resps):
                    if not isinstance(resp, httpx.Response) or resp.status_code != 200:
                        continue
                    try:
                        items = resp.json().get("MediaContainer", {}).get("Metadata", []) or []
                    except Exception:
                        continue
                    for m in items:
                        mtype = m.get("type")
                        if mtype not in ("movie", "show"):
                            continue
                        rk = str(m.get("ratingKey") or "").strip()
                        title = str(m.get("title") or "").strip()
                        thumb = m.get("thumb")
                        if not rk or not title or not thumb or rk in bucket["seen"]:
                            continue
                        year = int(m["year"]) if m.get("year") else None
                        if year and year > current_year:
                            continue
                        if rk not in raw_new:
                            raw_new[rk] = {
                                "rating_key": rk,
                                "title": title,
                                "year": year,
                                "media_type": mtype,
                                "poster_url": thumb,
                                "art_url": m.get("art"),
                                "summary": m.get("summary") or "",
                                "seed_source": None,
                                "lanes": {lane},
                                "prelim_ratings": parse_plex_ratings(m),
                            }
                if not raw_new:
                    return []
                return await self._enrich_candidates_batch(client, dict(list(raw_new.items())[:85]))

        plex_enriched, multi_items = await asyncio.gather(
            _fetch_plex_discover_scoped(),
            multi_repo_task,
            return_exceptions=True,
        )
        combined = merge_catalog_items(
            [
                plex_enriched if isinstance(plex_enriched, list) else [],
                multi_items if isinstance(multi_items, list) else [],
            ]
        )

        added = 0
        for item in combined:
            dedup_key = str(item.get("imdb_id") or item.get("rating_key") or _norm_title(item.get("title", "")))
            rk = str(item.get("rating_key") or dedup_key)
            if not dedup_key or dedup_key in bucket["seen"] or rk in bucket["seen"]:
                continue
            r = item.get("ratings") or {}
            imdb = r.get("imdb") or 0
            rt = r.get("rt_critic") or 0
            if collection == "must_watch":
                if imdb < 7.8 and rt < 88:
                    continue
                item["reason"] = "🏆 Imperdível — Aclamado pela Crítica"
                item["match_score"] = round(min(100.0, (imdb * 7.5) + (rt * 0.25)), 1)
            else:
                item["reason"] = "🔥 Em Alta Agora" if collection == "trending" else (_GENRE_LABEL_BY_SLUG.get(genre_slug, "Catálogo Global"))
                item["match_score"] = round(min(100.0, (imdb * 7.0) + (rt * 0.25)), 1)
                if collection == "trending":
                    item["hype"] = True
            bucket["seen"].add(dedup_key)
            bucket["seen"].add(rk)
            bucket["items"].append(item)
            added += 1
        return added

    async def _fetch_next_explore_wave(
        self,
        plex_cfg: PlexSettings,
        media_type: str = "all",
        min_imdb: float = 0.0,
    ) -> int:
        """Fetch a deeper multi-repository wave (JustWatch + Cinemeta/IMDb + Plex Discover)."""
        profile = self._last_profile or {"owned_guids": set(), "owned_titles": set(), "top_genres": []}

        self._explore_wave += 1
        wave = self._explore_wave
        current_year = datetime.now().year
        has_token = bool(plex_cfg.token.strip())
        headers = self._headers(plex_cfg.token) if has_token else {}

        all_fallback_slugs = [
            "drama",
            "thriller",
            "sci-fi-and-fantasy",
            "action",
            "crime",
            "comedy",
            "horror",
            "animation",
            "documentary",
            "romance",
            "war",
            "western",
        ]
        user_slugs = [g["slug"] for g in (profile.get("top_genres") or [])]
        ordered_slugs = list(dict.fromkeys([*user_slugs, *all_fallback_slugs]))
        top_slug_set = set(user_slugs[:6] or ordered_slugs[:4])
        all_seeds = profile.get("all_seed_items") or profile.get("seed_items") or []

        owned_guids = profile.get("owned_guids") or set()
        owned_titles = profile.get("owned_titles") or set()

        multi_repo_task = self._catalog.browse_wave(
            wave=wave,
            collection="recommended",
            genre_slug="",
            media_type=media_type,
            min_imdb=min_imdb,
        )

        async def _fetch_plex_wave() -> list[dict[str, Any]]:
            if not has_token or wave > 7:
                return []
            start_offset = ((wave - 1) // 2) * 20
            slug_batch_start = ((wave - 1) * 3) % len(ordered_slugs)
            wave_slugs = [ordered_slugs[(slug_batch_start + i) % len(ordered_slugs)] for i in range(4)]

            tasks: list[tuple[str, Optional[str], Any]] = []
            async with httpx.AsyncClient(timeout=18.0, headers=headers, follow_redirects=True) as client:
                for slug in wave_slugs:
                    for lane, path in (
                        ("popular", f"/library/categories/{slug}/genre-popular"),
                        ("trending", f"/library/categories/{slug}/trending-{slug}"),
                        ("recent", f"/library/categories/{slug}/recently-released"),
                    ):
                        tasks.append(
                            (
                                lane,
                                None,
                                client.get(
                                    f"{_DISCOVER_BASE}{path}",
                                    params={
                                        "count": 25,
                                        "X-Plex-Container-Start": start_offset,
                                        "X-Plex-Container-Size": 25,
                                    },
                                ),
                            )
                        )

                seed_start = ((wave - 2) * 5) % max(1, len(all_seeds))
                wave_seeds = all_seeds[seed_start : seed_start + 5]
                endpoint_suffix = "similar" if wave % 2 == 1 else "more-from-credits"
                for seed in wave_seeds:
                    tasks.append(
                        (
                            "seed",
                            seed["title"],
                            client.get(
                                f"{_DISCOVER_BASE}/library/metadata/{seed['guid_id']}/{endpoint_suffix}",
                                params={"count": 20},
                            ),
                        )
                    )

                responses = await asyncio.gather(*(t[2] for t in tasks), return_exceptions=True)
                raw_new: dict[str, dict[str, Any]] = {}

                for (lane, seed_title, _), resp in zip(tasks, responses):
                    if not isinstance(resp, httpx.Response) or resp.status_code != 200:
                        continue
                    try:
                        items = resp.json().get("MediaContainer", {}).get("Metadata", []) or []
                    except Exception:
                        continue
                    for m in items:
                        mtype = m.get("type")
                        if mtype not in ("movie", "show"):
                            continue
                        rk = str(m.get("ratingKey") or "").strip()
                        title = str(m.get("title") or "").strip()
                        if not rk or not title:
                            continue
                        if rk in self._explore_seen_keys or rk in owned_guids or _norm_title(title) in owned_titles:
                            continue
                        year = m.get("year")
                        if year and int(year) > current_year:
                            continue
                        thumb = m.get("thumb")
                        if not thumb:
                            continue
                        if rk not in raw_new:
                            raw_new[rk] = {
                                "rating_key": rk,
                                "title": title,
                                "year": int(year) if year else None,
                                "media_type": mtype,
                                "poster_url": thumb,
                                "art_url": m.get("art"),
                                "summary": m.get("summary") or "",
                                "seed_source": seed_title,
                                "lanes": {lane},
                                "prelim_ratings": parse_plex_ratings(m),
                            }

                if not raw_new:
                    return []
                top_new = dict(list(raw_new.items())[:75])
                return await self._enrich_candidates_batch(client, top_new)

        plex_enriched, multi_items = await asyncio.gather(
            _fetch_plex_wave(),
            multi_repo_task,
            return_exceptions=True,
        )
        combined = merge_catalog_items(
            [
                plex_enriched if isinstance(plex_enriched, list) else [],
                multi_items if isinstance(multi_items, list) else [],
            ]
        )

        new_scored: list[dict[str, Any]] = []
        for item in combined:
            dedup_key = str(item.get("imdb_id") or item.get("rating_key") or _norm_title(item.get("title", "")))
            rk = str(item.get("rating_key") or dedup_key)
            if not dedup_key or dedup_key in self._explore_seen_keys or rk in self._explore_seen_keys:
                continue
            if rk in owned_guids or _norm_title(str(item.get("title") or "")) in owned_titles:
                continue
            entry = self._score_and_annotate(
                item=item,
                top_slug_set=top_slug_set,
                current_year=current_year,
                is_recent_lane=False,
            )
            if entry is None:
                # Keep broader multi-repo catalog titles (e.g. IMDb >= 6.0) so deep browsing never dries up
                imdb_val = float((item.get("ratings") or {}).get("imdb") or 0)
                if imdb_val >= 6.0 or (item.get("ratings") or {}).get("rt_critic", 0) >= 65:
                    entry = {
                        **item,
                        "reason": "Catálogo Global",
                        "match_score": round(min(100.0, imdb_val * 8.5), 1) if imdb_val else 60.0,
                    }
            if entry is not None:
                self._explore_seen_keys.add(dedup_key)
                self._explore_seen_keys.add(rk)
                new_scored.append(entry)

        new_scored.sort(key=lambda x: (-x["match_score"], -(x["ratings"].get("imdb") or 0)))
        self._explore_pool.extend(new_scored)
        return len(new_scored)

    async def _build_local_profile(
        self, client: httpx.AsyncClient, base_url: str
    ) -> dict[str, Any]:
        # Probe configured base_url + local HTTP/HTTPS & raw LAN fallbacks so a broken *.plex.direct
        # DNS entry or local HTTPS cert never crashes Home / Explorar!
        candidate_urls = [base_url, *extract_plex_fallback_urls(base_url)]
        sections_resp: Optional[httpx.Response] = None
        working_url = base_url
        last_err: Optional[str] = None
        headers = dict(client.headers)

        local_client: Optional[httpx.AsyncClient] = None
        for cand_url in candidate_urls:
            try:
                tmp_c = httpx.AsyncClient(
                    timeout=httpx.Timeout(8.0, connect=3.5),
                    headers=headers,
                    verify=not is_local_https_url(cand_url),
                    follow_redirects=True,
                )
                try:
                    resp = await tmp_c.get(f"{cand_url}/library/sections")
                    if resp.status_code == 200:
                        sections_resp = resp
                        working_url = cand_url
                        local_client = tmp_c
                        break
                    last_err = f"HTTP {resp.status_code} em {cand_url}"
                except Exception as exc:
                    last_err = str(exc)
                await tmp_c.aclose()
            except Exception as exc:
                last_err = str(exc)

        if sections_resp is None or local_client is None:
            # Graceful fallback: keep Home, Explorar, Trending, Top 10 & Upcoming 100% functional
            # even when the user's local Plex Media Server is offline or unreachable!
            return {
                "owned_guids": set(),
                "owned_titles": set(),
                "top_genres": [],
                "seed_items": [],
                "all_seed_items": [],
                "continue_and_recent": [],
                "owned_library_recent": [],
                "total_movies": 0,
                "total_shows": 0,
                "watched_movies": 0,
                "watched_shows": 0,
                "plex_server_offline": True,
                "plex_server_error": last_err or f"Plex Media Server não respondeu em {base_url}.",
            }

        try:
            return await self._read_local_profile_sections(local_client, working_url, sections_resp)
        finally:
            await local_client.aclose()

    async def _read_local_profile_sections(
        self, client: httpx.AsyncClient, base_url: str, sections_resp: httpx.Response
    ) -> dict[str, Any]:
        sections = sections_resp.json().get("MediaContainer", {}).get("Directory", []) or []

        owned_guids: set[str] = set()
        owned_titles: set[str] = set()
        genre_weights: Counter[str] = Counter()
        slug_display: dict[str, str] = {}
        seed_candidates: list[dict[str, Any]] = []
        recent_watched: list[dict[str, Any]] = []
        continue_items: list[dict[str, Any]] = []
        owned_library_items: list[dict[str, Any]] = []

        total_movies = 0
        total_shows = 0
        watched_movies = 0
        watched_shows = 0

        # 1. Continue Watching (both movies and episodes)
        for endpoint in ("/hubs/continueWatching", "/library/onDeck"):
            try:
                r = await client.get(f"{base_url}{endpoint}")
                if r.status_code != 200:
                    continue
                for m in r.json().get("MediaContainer", {}).get("Metadata", []) or []:
                    mtype = m.get("type")
                    if mtype == "episode":
                        title = m.get("grandparentTitle") or m.get("title") or ""
                        thumb = m.get("grandparentThumb") or m.get("thumb")
                        key_id = str(m.get("grandparentRatingKey") or m.get("ratingKey") or "")
                        ep_label = f"S{int(m.get('parentIndex') or 1):02d}E{int(m.get('index') or 1):02d}"
                        subtitle = f"Continuar {ep_label}" + (f" · {m.get('title')}" if m.get("title") else "")
                        media_type = "show"
                    elif mtype == "movie":
                        title = m.get("title") or ""
                        thumb = m.get("thumb")
                        key_id = str(m.get("ratingKey") or "")
                        subtitle = "Continuar filme"
                        media_type = "movie"
                    else:
                        continue

                    if not title or any(c["key"] == key_id for c in continue_items):
                        continue

                    dur = float(m.get("duration") or 0)
                    offset = float(m.get("viewOffset") or 0)
                    pct = round((offset / dur) * 100.0, 0) if dur > 0 and offset > 0 else 0
                    cw_file_path = None
                    for med in m.get("Media", []) or []:
                        for pt in med.get("Part", []) or []:
                            if pt.get("file"):
                                cw_file_path = pt["file"]
                                break
                        if cw_file_path:
                            break
                    cw_guid_raw = m.get("grandparentGuid") if mtype == "episode" else m.get("guid")
                    cw_guid_id = _extract_plex_guid_id(cw_guid_raw)
                    art_cw = m.get("grandparentArt") or m.get("art")
                    continue_items.append(
                        {
                            "key": key_id,
                            "rating_key": key_id,
                            "guid_id": cw_guid_id,
                            "title": title,
                            "original_title": m.get("originalTitle"),
                            "year": m.get("year"),
                            "media_type": media_type,
                            "in_library": True,
                            "in_plex": True,
                            "file_path": cw_file_path,
                            "status_label": subtitle,
                            "badge": "Assistindo",
                            "progress_pct": pct,
                            "poster_url": f"/api/plex/image?path={urllib.parse.quote(thumb)}" if thumb else None,
                            "art_url": f"/api/plex/image?path={urllib.parse.quote(art_cw)}&w=640&h=360" if art_cw else None,
                            "ratings": parse_plex_ratings(m),
                            "summary": m.get("summary") or "",
                            "last_viewed_at": int(m.get("lastViewedAt") or 0),
                        }
                    )
            except Exception:
                continue

        # 2. All movies & shows across libraries
        for sec in sections:
            sec_type = sec.get("type")
            sec_id = str(sec.get("key") or "")
            if sec_type not in ("movie", "show") or not sec_id:
                continue
            try:
                r = await client.get(f"{base_url}/library/sections/{sec_id}/all")
                if r.status_code != 200:
                    continue
                items = r.json().get("MediaContainer", {}).get("Metadata", []) or []
            except Exception:
                continue

            for m in items:
                title = str(m.get("title") or "").strip()
                if not title:
                    continue
                guid_id = _extract_plex_guid_id(m.get("guid"))
                if guid_id:
                    owned_guids.add(guid_id)
                owned_titles.add(_norm_title(title))
                if m.get("originalTitle"):
                    owned_titles.add(_norm_title(str(m.get("originalTitle"))))

                is_watched = int(m.get("viewCount") or 0) > 0 or int(m.get("viewedLeafCount") or 0) > 0
                last_viewed = int(m.get("lastViewedAt") or 0)
                user_rating = float(m.get("userRating") or 0)

                if sec_type == "movie":
                    total_movies += 1
                    if is_watched:
                        watched_movies += 1
                else:
                    total_shows += 1
                    if is_watched:
                        watched_shows += 1

                # Weight genres based on watched history + library curation
                weight = 1.0
                if is_watched:
                    weight += 2.5
                if last_viewed > 0:
                    weight += 1.0
                if user_rating >= 7.0:
                    weight += 2.0

                for g in m.get("Genre", []) or []:
                    tag = str(g.get("tag") or "").strip().lower()
                    mapped = _GENRE_TO_SLUG.get(tag)
                    if mapped:
                        slug, label_pt = mapped
                        genre_weights[slug] += weight
                        slug_display.setdefault(slug, label_pt)

                # Collect owned library items for the Início "No Meu Plex" shelf
                added_at = int(m.get("addedAt") or 0)
                thumb_lib = m.get("thumb")
                first_file_path = None
                for med in m.get("Media", []) or []:
                    for pt in med.get("Part", []) or []:
                        if pt.get("file"):
                            first_file_path = pt["file"]
                            break
                    if first_file_path:
                        break
                owned_library_items.append(
                    {
                        "key": str(m.get("ratingKey") or ""),
                        "rating_key": str(m.get("ratingKey") or ""),
                        "guid_id": guid_id,
                        "title": title,
                        "original_title": m.get("originalTitle"),
                        "year": m.get("year"),
                        "media_type": sec_type,
                        "in_library": True,
                        "in_plex": True,
                        "watched": is_watched,
                        "file_path": first_file_path,
                        "status_label": "Assistido" if is_watched else "No seu Plex",
                        "poster_url": f"/api/plex/image?path={urllib.parse.quote(thumb_lib)}" if thumb_lib else None,
                        "ratings": parse_plex_ratings(m),
                        "summary": m.get("summary") or "",
                        "added_at": added_at,
                    }
                )

                # Track recently watched items for the Home top row
                if last_viewed > 0:
                    key_id = str(m.get("ratingKey") or "")
                    thumb = m.get("thumb")
                    art_rw = m.get("art")
                    recent_watched.append(
                        {
                            "key": key_id,
                            "rating_key": key_id,
                            "guid_id": guid_id,
                            "title": title,
                            "original_title": m.get("originalTitle"),
                            "year": m.get("year"),
                            "media_type": sec_type,
                            "in_library": True,
                            "in_plex": True,
                            "watched": is_watched,
                            "file_path": first_file_path,
                            "status_label": "Visto recentemente",
                            "badge": "Recente",
                            "progress_pct": 100 if is_watched else 0,
                            "poster_url": f"/api/plex/image?path={urllib.parse.quote(thumb)}" if thumb else None,
                            "art_url": f"/api/plex/image?path={urllib.parse.quote(art_rw)}&w=640&h=360" if art_rw else None,
                            "ratings": parse_plex_ratings(m),
                            "summary": m.get("summary") or "",
                            "last_viewed_at": last_viewed,
                        }
                    )

                # Seed candidates for Discover /more-from-credits
                if guid_id:
                    ratings = parse_plex_ratings(m)
                    acclaim = (ratings.get("imdb") or 7.0) + ((ratings.get("rt_critic") or 70) / 10.0)
                    seed_priority = (
                        (20.0 if is_watched else 0.0)
                        + (12.0 if last_viewed > 0 else 0.0)
                        + (10.0 if sec_type == "show" else 0.0)
                        + user_rating
                        + acclaim * 0.5
                    )
                    seed_candidates.append(
                        {
                            "guid_id": guid_id,
                            "title": title,
                            "media_type": sec_type,
                            "priority": seed_priority,
                            "last_viewed_at": last_viewed,
                        }
                    )

        # Merge Continue Watching + Recently Watched cleanly without duplicates
        seen_keys = {c["key"] for c in continue_items}
        recent_watched.sort(key=lambda x: -x["last_viewed_at"])
        continue_and_recent = list(continue_items)
        for rw in recent_watched:
            if rw["key"] not in seen_keys:
                seen_keys.add(rw["key"])
                continue_and_recent.append(rw)

        # Pick diverse seeds (both shows and movies) + keep deeper seed pool for Explore infinite scroll
        seed_candidates.sort(key=lambda x: (-x["priority"], -x["last_viewed_at"]))
        seed_shows = [s for s in seed_candidates if s["media_type"] == "show"][:3]
        seed_movies = [s for s in seed_candidates if s["media_type"] == "movie"][:5]
        seed_items = seed_shows + seed_movies

        owned_library_items.sort(key=lambda x: (-x["added_at"], x["title"].lower()))

        top_genres = [
            {"slug": slug, "label": slug_display.get(slug, slug.title()), "score": round(score, 1)}
            for slug, score in genre_weights.most_common(8)
        ]

        return {
            "owned_guids": owned_guids,
            "owned_titles": owned_titles,
            "top_genres": top_genres,
            "seed_items": seed_items,
            "all_seed_items": seed_candidates[:25],
            "continue_and_recent": continue_and_recent,
            "owned_library_recent": owned_library_items[:28],
            "total_movies": total_movies,
            "total_shows": total_shows,
            "watched_movies": watched_movies,
            "watched_shows": watched_shows,
        }

    async def _fetch_discover_candidates(
        self,
        client: httpx.AsyncClient,
        top_slugs: list[str],
        seed_items: list[dict[str, Any]],
        owned_guids: set[str],
        owned_titles: set[str],
        current_year: int,
    ) -> dict[str, dict[str, Any]]:
        tasks: list[tuple[str, Optional[str], Any]] = []

        # Genre hubs: Fan Favorites, Recently Released, Trending
        for slug in top_slugs:
            for lane, path in (
                ("popular", f"/library/categories/{slug}/genre-popular"),
                ("recent", f"/library/categories/{slug}/recently-released"),
                ("trending", f"/library/categories/{slug}/trending-{slug}"),
            ):
                tasks.append(
                    (
                        lane,
                        None,
                        client.get(f"{_DISCOVER_BASE}{path}", params={"count": 20}),
                    )
                )

        # Personalized related credits from user's watched/favorite shows & movies
        for seed in seed_items:
            tasks.append(
                (
                    "seed",
                    seed["title"],
                    client.get(
                        f"{_DISCOVER_BASE}/library/metadata/{seed['guid_id']}/more-from-credits",
                        params={"count": 15},
                    ),
                )
            )

        responses = await asyncio.gather(*(t[2] for t in tasks), return_exceptions=True)

        candidates: dict[str, dict[str, Any]] = {}
        for (lane, seed_title, _), resp in zip(tasks, responses):
            if not isinstance(resp, httpx.Response) or resp.status_code != 200:
                continue
            try:
                items = resp.json().get("MediaContainer", {}).get("Metadata", []) or []
            except Exception:
                continue

            for m in items:
                mtype = m.get("type")
                if mtype not in ("movie", "show"):
                    continue
                rk = str(m.get("ratingKey") or "").strip()
                title = str(m.get("title") or "").strip()
                if not rk or not title:
                    continue
                # Skip owned or already watched items
                if rk in owned_guids or _norm_title(title) in owned_titles:
                    continue
                year = m.get("year")
                if year and int(year) > current_year:
                    continue
                thumb = m.get("thumb")
                if not thumb:
                    continue

                existing = candidates.get(rk)
                if existing is None:
                    candidates[rk] = {
                        "rating_key": rk,
                        "title": title,
                        "year": int(year) if year else None,
                        "media_type": mtype,
                        "poster_url": thumb,
                        "art_url": m.get("art"),
                        "summary": m.get("summary") or "",
                        "seed_source": seed_title,
                        "lanes": {lane},
                        "prelim_ratings": parse_plex_ratings(m),
                    }
                else:
                    existing["lanes"].add(lane)
                    if seed_title and not existing.get("seed_source"):
                        existing["seed_source"] = seed_title

        # Keep top ~85 promising candidates before batch enrichment for speed
        def _prelim_rank(c: dict[str, Any]) -> float:
            pr = c["prelim_ratings"]
            val = (pr.get("imdb") or 6.5) * 10 + (pr.get("rt_critic") or 65)
            if c.get("seed_source"):
                val += 25
            if c.get("year") and c["year"] >= current_year - 2:
                val += 15
            return val

        ordered = sorted(candidates.values(), key=_prelim_rank, reverse=True)[:85]
        return {c["rating_key"]: c for c in ordered}

    async def _fetch_coming_soon(
        self, client: httpx.AsyncClient, max_days_ahead: int = 45
    ) -> list[dict[str, Any]]:
        """
        Fetch major upcoming movies, new TV series, and returning seasons releasing in the
        next `max_days_ahead` days with exact release dates, posters, backdrops, and synopses.
        """
        today = date.today()
        cutoff = today + timedelta(days=max_days_ahead)
        results: list[dict[str, Any]] = []
        seen: set[str] = set()

        try:
            resp = await client.get(
                f"{_DISCOVER_BASE}/hubs/sections/home/coming-soon",
                params={"count": 40},
            )
            if resp.status_code != 200:
                return []
            items = resp.json().get("MediaContainer", {}).get("Metadata", []) or []
        except Exception:
            return []

        for m in items:
            raw_type = str(m.get("type") or "").lower()
            if raw_type not in ("movie", "show", "season"):
                continue

            iso_date = str(m.get("originallyAvailableAt") or "").strip()
            if not iso_date or len(iso_date) < 10:
                continue
            try:
                rel_dt = date.fromisoformat(iso_date[:10])
            except ValueError:
                continue
            if rel_dt <= today or rel_dt > cutoff:
                continue

            if raw_type == "season":
                title = str(m.get("parentTitle") or "").strip()
                season_label = str(m.get("title") or "").strip()
                poster = m.get("thumb") or m.get("parentThumb")
                art = m.get("art") or m.get("parentArt")
                media_type = "show"
            else:
                title = str(m.get("title") or "").strip()
                season_label = None
                poster = m.get("thumb")
                art = m.get("art")
                media_type = raw_type

            if not title or not poster:
                continue

            dedup = f"{media_type}:{_norm_title(title)}:{season_label or ''}"
            if dedup in seen:
                continue
            seen.add(dedup)

            short_br, countdown_br, days_until = format_upcoming_date_pt(iso_date, today=today)
            genres = [str(g.get("tag")) for g in (m.get("Genre", []) or []) if g.get("tag")][:3]
            results.append(
                {
                    "rating_key": str(m.get("ratingKey") or dedup),
                    "title": title,
                    "year": rel_dt.year,
                    "media_type": media_type,
                    "season_label": season_label,
                    "poster_url": poster,
                    "art_url": art,
                    "summary": str(m.get("summary") or ""),
                    "genres": genres,
                    "ratings": parse_plex_ratings(m),
                    "is_upcoming": True,
                    "release_date": rel_dt.isoformat(),
                    "release_date_br": short_br,
                    "release_date_full_br": rel_dt.strftime("%d/%m/%Y"),
                    "countdown_label": countdown_br,
                    "days_until": days_until,
                    "release_channel": None,
                    "release_channel_label": None,
                    "release_provider": None,
                    "status_label": (
                        f"{season_label} · Estreia {short_br}"
                        if season_label
                        else f"Estreia {short_br} ({countdown_br})"
                    ),
                }
            )

        results.sort(key=lambda x: (x["days_until"], x["title"].lower()))
        # Enrich upcoming movies with Theatrical (Cinemas) vs VOD/Streaming classification
        await self._enrich_upcoming_movie_channels(client, results[:20])
        return results

    async def _enrich_upcoming_movie_channels(
        self, plex_client: httpx.AsyncClient, items: list[dict[str, Any]]
    ) -> None:
        movies = [it for it in items if it.get("media_type") == "movie"]
        if not movies:
            return

        # 1. Batch-fetch Plex metadata for studios + IMDb IDs
        rk_list = [m["rating_key"] for m in movies if m.get("rating_key")]
        meta_by_rk: dict[str, dict[str, Any]] = {}
        if rk_list:
            try:
                r = await plex_client.get(f"{_DISCOVER_BASE}/library/metadata/{','.join(rk_list)}")
                if r.status_code == 200:
                    for md in r.json().get("MediaContainer", {}).get("Metadata", []) or []:
                        meta_by_rk[str(md.get("ratingKey") or "")] = md
            except Exception:
                pass

        # 2. Query JustWatch GraphQL in parallel for movies not yet cached
        async with httpx.AsyncClient(
            timeout=8.0,
            follow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "application/json",
            },
        ) as jw_client:
            async def _classify_one(movie: dict[str, Any]) -> None:
                rk = movie["rating_key"]
                md = meta_by_rk.get(rk, {})
                studios = [str(s.get("tag")) for s in (md.get("Studio") or []) if s.get("tag")]
                if md.get("studio") and md["studio"] not in studios:
                    studios.append(str(md["studio"]))
                imdb_id = None
                for g in md.get("Guid") or []:
                    gid = str(g.get("id") or "")
                    if gid.startswith("imdb://"):
                        imdb_id = gid.replace("imdb://", "").strip()
                        movie["imdb_id"] = imdb_id
                        break

                cache_key = imdb_id or f"{_norm_title(movie['title'])}:{movie.get('year') or ''}"
                if cache_key in self._release_channel_cache:
                    ch, lbl, prov = self._release_channel_cache[cache_key]
                    movie["release_channel"] = ch
                    movie["release_channel_label"] = lbl
                    movie["release_provider"] = prov
                    return

                jw_offers: list[dict[str, Any]] = []
                jw_upcoming: list[dict[str, Any]] = []
                try:
                    resp = await jw_client.post(
                        _JUSTWATCH_GQL,
                        json={
                            "query": """query($q: String!) {
                              popularTitles(country: "US", first: 4, filter: {searchQuery: $q, objectTypes: [MOVIE]}) {
                                edges {
                                  node {
                                    content(country: "US", language: "en") {
                                      title
                                      originalReleaseYear
                                      externalIds { imdbId }
                                      upcomingReleases { releaseDate package { clearName } }
                                    }
                                    offers(country: "US", platform: WEB) {
                                      monetizationType
                                      package { clearName }
                                    }
                                  }
                                }
                              }
                            }""",
                            "variables": {"q": movie["title"]},
                        },
                    )
                    if resp.status_code == 200:
                        edges = (
                            resp.json()
                            .get("data", {})
                            .get("popularTitles", {})
                            .get("edges", [])
                        )
                        target_norm = _norm_title(movie["title"])
                        chosen = None
                        for edge in edges:
                            node = edge.get("node") or {}
                            ct = node.get("content") or {}
                            jw_imdb = (ct.get("externalIds") or {}).get("imdbId")
                            if imdb_id and jw_imdb == imdb_id:
                                chosen = node
                                break
                            if _norm_title(ct.get("title") or "") == target_norm:
                                jw_yr = ct.get("originalReleaseYear")
                                if not jw_yr or not movie.get("year") or abs(int(jw_yr) - int(movie["year"])) <= 1:
                                    chosen = node
                                    break
                        if chosen:
                            jw_offers = chosen.get("offers") or []
                            jw_upcoming = (chosen.get("content") or {}).get("upcomingReleases") or []
                except Exception:
                    pass

                ch, lbl, prov = classify_movie_release_channel(jw_offers, jw_upcoming, studios)
                self._release_channel_cache[cache_key] = (ch, lbl, prov)
                movie["release_channel"] = ch
                movie["release_channel_label"] = lbl
                movie["release_provider"] = prov

            await asyncio.gather(*(_classify_one(m) for m in movies), return_exceptions=True)

    async def _enrich_candidates_batch(
        self, client: httpx.AsyncClient, candidates: dict[str, dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if not candidates:
            return []

        keys = list(candidates.keys())
        chunks = [keys[i : i + 25] for i in range(0, len(keys), 25)]
        tasks = [
            client.get(f"{_DISCOVER_BASE}/library/metadata/{','.join(ch)}")
            for ch in chunks
        ]
        responses = await asyncio.gather(*tasks, return_exceptions=True)

        enriched: list[dict[str, Any]] = []
        for resp in responses:
            if not isinstance(resp, httpx.Response) or resp.status_code != 200:
                continue
            try:
                metas = resp.json().get("MediaContainer", {}).get("Metadata", []) or []
            except Exception:
                continue

            for meta in metas:
                rk = str(meta.get("ratingKey") or "")
                base = candidates.get(rk)
                if not base:
                    continue
                ratings = parse_plex_ratings(meta)
                genres = [str(g.get("tag")) for g in (meta.get("Genre", []) or []) if g.get("tag")]
                directors = [str(d.get("tag")) for d in (meta.get("Director", []) or []) if d.get("tag")][:2]
                imdb_id = None
                for g in meta.get("Guid", []) or []:
                    gid = str(g.get("id") or "")
                    if gid.startswith("imdb://"):
                        imdb_id = gid.replace("imdb://", "").strip()
                        break
                enriched.append(
                    {
                        "rating_key": rk,
                        "title": meta.get("title") or base["title"],
                        "original_title": meta.get("originalTitle") or None,
                        "imdb_id": imdb_id,
                        "year": int(meta["year"]) if meta.get("year") else base["year"],
                        "media_type": base["media_type"],
                        "poster_url": meta.get("thumb") or base["poster_url"],
                        "art_url": meta.get("art") or base.get("art_url"),
                        "summary": meta.get("summary") or base.get("summary") or "",
                        "genres": genres[:4],
                        "directors": directors,
                        "ratings": ratings,
                        "seed_source": base.get("seed_source"),
                        "is_trending": "trending" in (base.get("lanes") or set()),
                        "tagline": meta.get("tagline") or "",
                    }
                )
        return enriched

    async def find_youtube_trailer(
        self, title: str, year: Optional[int] = None, media_type: str = "movie"
    ) -> dict[str, Any]:
        cache_key = f"{title.lower().strip()}:{year or ''}:{media_type}"
        if cache_key in self._trailer_cache:
            return self._trailer_cache[cache_key]

        kind_hint = "series" if media_type == "show" else ""
        query = f"{title} {year or ''} {kind_hint} official trailer".strip()
        query = re.sub(r"\s+", " ", query)
        search_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote(query)}"

        video_id: Optional[str] = None
        try:
            async with httpx.AsyncClient(
                timeout=10.0,
                follow_redirects=True,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
                    "Accept-Language": "en-US,en;q=0.9",
                },
            ) as client:
                resp = await client.get(
                    "https://www.youtube.com/results",
                    params={"search_query": query},
                )
                if resp.status_code == 200:
                    m = _YT_VIDEO_ID_RE.search(resp.text)
                    if m:
                        video_id = m.group(1)
        except Exception:
            video_id = None

        result = {
            "title": title,
            "year": year,
            "query": query,
            "video_id": video_id,
            "embed_url": f"https://www.youtube.com/embed/{video_id}?autoplay=1&rel=0" if video_id else None,
            "watch_url": f"https://www.youtube.com/watch?v={video_id}" if video_id else search_url,
            "search_url": search_url,
        }
        self._trailer_cache[cache_key] = result
        return result

    async def search_unified(
        self,
        plex_cfg: PlexSettings,
        query: str,
        cleaned_titles: Optional[set[str]] = None,
    ) -> dict[str, Any]:
        """
        Unified multi-repository search combining:
        1) User's local Plex library (downloaded & watched movies/shows with exact watch status & folder path)
        2) Global Plex Discover catalog (when Plex token is configured)
        3) Multi-repository global catalog: JustWatch (PT-BR + IMDb/RT), Cinemeta (IMDb/TMDB/TVDB),
           IMDb Public Suggestion API (millions of titles), and TVMaze (exhaustive series)
        """
        q = (query or "").strip()
        if not q:
            return {
                "query": "",
                "local_items": [],
                "discover_items": [],
                "in_plex": [],
                "results": [],
            }

        has_token = bool(plex_cfg.token.strip())
        base_url = plex_cfg.url.rstrip("/")
        headers = self._headers(plex_cfg.token) if has_token else {}
        cleaned_norm = cleaned_titles or set()

        local_items: list[dict[str, Any]] = []
        owned_guids: set[str] = set()
        owned_titles: set[str] = set()
        enriched_disc: list[dict[str, Any]] = []

        async def _search_plex_sources() -> None:
            nonlocal enriched_disc
            if not has_token:
                return
            async with httpx.AsyncClient(
                timeout=14.0,
                headers=headers,
                verify=not is_local_https_url(base_url),
                follow_redirects=True,
            ) as client:
                local_task = client.get(
                    f"{base_url}/hubs/search",
                    params={"query": q, "limit": 25},
                )
                discover_task = client.get(
                    f"{_DISCOVER_BASE}/library/search",
                    params={
                        "query": q,
                        "searchTypes": "movies,tv",
                        "searchProviders": "discover",
                        "limit": 24,
                    },
                )
                local_resp, disc_resp = await asyncio.gather(
                    local_task, discover_task, return_exceptions=True
                )

                # 1. Parse local Plex results (movies & shows already downloaded)
                if isinstance(local_resp, httpx.Response) and local_resp.status_code == 200:
                    hubs = local_resp.json().get("MediaContainer", {}).get("Hub", []) or []
                    for hb in hubs:
                        if hb.get("type") not in ("movie", "show"):
                            continue
                        for m in hb.get("Metadata", []) or []:
                            mtype = m.get("type")
                            if mtype not in ("movie", "show"):
                                continue
                            title = str(m.get("title") or "").strip()
                            if not title:
                                continue
                            q_norm = _norm_title(q)
                            orig_t = str(m.get("originalTitle") or "")
                            if q_norm and (q_norm not in _norm_title(title) and q_norm not in _norm_title(orig_t)):
                                q_words = [w for w in re.sub(r"[^a-z0-9\s]", " ", q.lower()).split() if len(w) >= 2]
                                combined_t = f"{title} {orig_t}".lower()
                                if not q_words or not all(w in combined_t for w in q_words):
                                    continue
                            gid = _extract_plex_guid_id(m.get("guid"))
                            if gid:
                                owned_guids.add(gid)
                            owned_titles.add(_norm_title(title))
                            if m.get("originalTitle"):
                                owned_titles.add(_norm_title(str(m.get("originalTitle"))))

                            thumb = m.get("thumb")
                            view_count = int(m.get("viewCount") or 0)
                            view_offset = int(m.get("viewOffset") or 0)
                            leaf_count = int(m.get("leafCount") or 0)
                            viewed_leaf = int(m.get("viewedLeafCount") or 0)

                            file_path: Optional[str] = None
                            if mtype == "movie":
                                for media in m.get("Media", []) or []:
                                    for part in media.get("Part", []) or []:
                                        if part.get("file"):
                                            file_path = part["file"]
                                            break
                                    if file_path:
                                        break
                                if view_offset > 0:
                                    badge = "Assistindo"
                                    status_label = "No seu Plex · Assistindo"
                                    dur = float(m.get("duration") or 0)
                                    progress_pct = round((view_offset / dur) * 100.0, 0) if dur > 0 else 0
                                elif view_count > 0:
                                    badge = "Assistido"
                                    status_label = "No seu Plex · Já assistido"
                                    progress_pct = 100
                                else:
                                    badge = "No Plex"
                                    status_label = "Baixado no seu Plex"
                                    progress_pct = 0
                            else:
                                if viewed_leaf >= leaf_count and leaf_count > 0:
                                    badge = "Assistido"
                                    status_label = f"No seu Plex · {viewed_leaf}/{leaf_count} eps assistidos"
                                    progress_pct = 100
                                elif viewed_leaf > 0:
                                    badge = "Assistindo"
                                    status_label = f"No seu Plex · {viewed_leaf}/{leaf_count} eps assistidos"
                                    progress_pct = round((viewed_leaf / max(1, leaf_count)) * 100.0, 0)
                                else:
                                    badge = "No Plex"
                                    status_label = f"Baixado no seu Plex · {leaf_count} ep(s)"
                                    progress_pct = 0

                            genres = [str(g.get("tag")) for g in (m.get("Genre", []) or []) if g.get("tag")][:4]
                            local_items.append(
                                {
                                    "rating_key": str(m.get("ratingKey") or ""),
                                    "guid_id": gid,
                                    "title": title,
                                    "original_title": m.get("originalTitle"),
                                    "year": m.get("year"),
                                    "media_type": mtype,
                                    "badge": badge,
                                    "status_label": status_label,
                                    "watched": badge == "Assistido",
                                    "watching": badge == "Assistindo",
                                    "in_library": True,
                                    "in_plex": True,
                                    "progress_pct": progress_pct,
                                    "file_path": file_path,
                                    "poster_url": f"/api/plex/image?path={urllib.parse.quote(thumb)}" if thumb else None,
                                    "ratings": parse_plex_ratings(m),
                                    "genres": genres,
                                    "summary": m.get("summary") or "",
                                }
                            )

                # 2. Parse global Plex Discover results & enrich with exact IMDb + Rotten Tomatoes ratings
                raw_disc: dict[str, dict[str, Any]] = {}
                if isinstance(disc_resp, httpx.Response) and disc_resp.status_code == 200:
                    groups = disc_resp.json().get("MediaContainer", {}).get("SearchResults", []) or []
                    for grp in groups:
                        for sr in grp.get("SearchResult", []) or []:
                            m = sr.get("Metadata")
                            if not isinstance(m, dict):
                                continue
                            mtype = m.get("type")
                            if mtype not in ("movie", "show"):
                                continue
                            rk = str(m.get("ratingKey") or "").strip()
                            title = str(m.get("title") or "").strip()
                            if not rk or not title or rk in raw_disc:
                                continue
                            raw_disc[rk] = {
                                "rating_key": rk,
                                "title": title,
                                "year": int(m["year"]) if m.get("year") else None,
                                "media_type": mtype,
                                "poster_url": m.get("thumb"),
                                "art_url": m.get("art"),
                                "summary": m.get("summary") or "",
                                "seed_source": None,
                            }

                if raw_disc:
                    enriched_disc = await self._enrich_candidates_batch(client, raw_disc)
                    order_idx = {rk: idx for idx, rk in enumerate(raw_disc.keys())}
                    enriched_disc.sort(key=lambda x: order_idx.get(x["rating_key"], 999))

        _, multi_repo_items = await asyncio.gather(
            _search_plex_sources(),
            self._catalog.search_all(q, limit=40),
            return_exceptions=True,
        )
        multi_list = multi_repo_items if isinstance(multi_repo_items, list) else []

        # Merge Plex Discover + JustWatch + Cinemeta + IMDb + TVMaze into one deduplicated ranked list
        merged_global = merge_catalog_items([enriched_disc, multi_list], query=q, limit=40)

        discover_items: list[dict[str, Any]] = []
        for item in merged_global:
            rk = str(item.get("rating_key") or "")
            t1 = _norm_title(str(item.get("title") or ""))
            t2 = _norm_title(str(item.get("original_title") or ""))
            if (rk and rk in owned_guids) or (t1 and t1 in owned_titles) or (t2 and t2 in owned_titles):
                continue
            prev_watched = (t1 in cleaned_norm) or (bool(t2) and t2 in cleaned_norm)
            item["in_library"] = False
            item["in_plex"] = False
            item["previously_watched"] = prev_watched
            if prev_watched:
                item["reason"] = "Você já assistiu e removeu do disco anteriormente"
            discover_items.append(item)

        return {
            "query": q,
            "local_items": local_items,
            "discover_items": discover_items,
            "in_plex": local_items,
            "results": discover_items,
        }

    async def _resolve_discover_rating_key(
        self,
        client: httpx.AsyncClient,
        plex_cfg: PlexSettings,
        title: str,
        media_type: str,
        year: Optional[int],
        rating_key: Optional[str],
        guid_id: Optional[str] = None,
        original_title: Optional[str] = None,
        imdb_id: Optional[str] = None,
    ) -> Optional[str]:
        """
        Strictly resolve a Plex Discover hexadecimal ratingKey without EVER returning an unrelated movie/show:
        1) Use explicit Discover hex `guid_id` or `rating_key` immediately (100% exact).
        2) If `rating_key` is a local Plex numeric ID, query local Plex `/library/metadata/{rk}` (~2ms)
           to extract the exact `plex://movie/<hex>` GUID and `originalTitle`.
        3) Search Plex Discover using `originalTitle` first (English-indexed), then `title`, and ONLY
           accept a candidate that strictly matches title/originalTitle + year (zero blind fallback!).
        """
        for direct in (guid_id, rating_key):
            cand = str(direct or "").strip().lower()
            if cand and re.fullmatch(r"[0-9a-f]{24}", cand):
                return cand

        local_orig = (original_title or "").strip() or None
        local_year = year
        local_imdb = (imdb_id or "").strip() or None

        # Step 2: If local numeric rating_key is provided, ask local Plex server for its exact Discover GUID
        rk_str = str(rating_key or "").strip()
        if rk_str.isdigit() and plex_cfg.url.strip():
            try:
                base_url = plex_cfg.url.rstrip("/")
                lresp = await client.get(f"{base_url}/library/metadata/{rk_str}")
                if lresp.status_code == 200:
                    metas = lresp.json().get("MediaContainer", {}).get("Metadata", []) or []
                    if metas:
                        lm = metas[0]
                        raw_guid = lm.get("grandparentGuid") if lm.get("type") == "episode" else lm.get("guid")
                        extracted = _extract_plex_guid_id(raw_guid)
                        if extracted and len(extracted) >= 16:
                            return extracted
                        if lm.get("originalTitle") and not local_orig:
                            local_orig = str(lm["originalTitle"]).strip()
                        if lm.get("year") and not local_year:
                            local_year = int(lm["year"])
                        for g in lm.get("Guid") or []:
                            gid = str(g.get("id") or "")
                            if gid.startswith("imdb://") and not local_imdb:
                                local_imdb = gid.replace("imdb://", "").strip()
            except Exception:
                pass

        # Step 3: Search Plex Discover (original_title first, then title) with STRICT matching only!
        search_types = "movies" if media_type == "movie" else "tv"
        queries = list(dict.fromkeys([q for q in (local_orig, title) if q and q.strip()]))
        target_norms = {_norm_title(q) for q in queries if _norm_title(q)}

        for query in queries:
            try:
                resp = await client.get(
                    f"{_DISCOVER_BASE}/library/search",
                    params={
                        "query": query,
                        "searchTypes": search_types,
                        "searchProviders": "discover",
                        "limit": 12,
                    },
                )
                if resp.status_code != 200:
                    continue
                groups = resp.json().get("MediaContainer", {}).get("SearchResults", []) or []
                candidates: list[dict[str, Any]] = []
                for grp in groups:
                    for sr in grp.get("SearchResult", []) or []:
                        m = sr.get("Metadata")
                        if isinstance(m, dict) and m.get("type") == media_type:
                            candidates.append(m)
                matched = pick_matching_discover_candidate(
                    candidates=candidates,
                    target_titles=queries,
                    target_year=local_year,
                )
                if matched:
                    return matched
            except Exception:
                continue
        return None

    async def get_rich_item_details(
        self,
        plex_cfg: PlexSettings,
        title: str,
        media_type: str = "movie",
        year: Optional[int] = None,
        rating_key: Optional[str] = None,
        guid_id: Optional[str] = None,
        original_title: Optional[str] = None,
        imdb_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """
        Fetch full rich detail page payload (blending HBO Max + Letterboxd/Rewind depth):
        - Full backdrop art, poster, tagline, synopsis, duration, content rating, studio, countries
        - Aggregated critic ratings (IMDb, Rotten Tomatoes Critic & Audience, TMDB)
        - Cast & Crew with circular portraits
        - Recent critic reviews (Rotten Tomatoes fresh/rotten + excerpts)
        - Seasons & Season 1 episodes with 16:9 stills (for series)
        - Similar / related movies & series
        """
        cache_key = f"{media_type}:{guid_id or ''}:{rating_key or ''}:{_norm_title(original_title or title)}:{year or ''}"
        cached = self._details_cache.get(cache_key)
        if cached and (time.time() - cached[0]) < 1800:
            return cached[1]

        has_token = bool(plex_cfg.token.strip())
        headers = self._headers(plex_cfg.token) if has_token else {}
        async with httpx.AsyncClient(timeout=18.0, headers=headers, follow_redirects=True) as client:
            disc_rk = (
                await self._resolve_discover_rating_key(
                    client=client,
                    plex_cfg=plex_cfg,
                    title=title,
                    media_type=media_type,
                    year=year,
                    rating_key=rating_key,
                    guid_id=guid_id,
                    original_title=original_title,
                    imdb_id=imdb_id,
                )
                if has_token
                else None
            )
            if not disc_rk:
                fallback = await self._catalog.get_fallback_details(
                    title=title,
                    media_type=media_type,
                    year=year,
                    imdb_id=imdb_id,
                    original_title=original_title,
                )
                if fallback:
                    clean_fb = {k: v for k, v in fallback.items() if not k.startswith("_")}
                    self._details_cache[cache_key] = (time.time(), clean_fb)
                    return clean_fb
                return {
                    "rating_key": rating_key,
                    "title": title,
                    "year": year,
                    "media_type": media_type,
                    "summary": "",
                    "ratings": {},
                    "genres": [],
                    "cast": [],
                    "crew": {"directors": [], "writers": [], "producers": []},
                    "reviews": [],
                    "seasons": [],
                    "initial_episodes": [],
                    "similar": [],
                    "facts": {},
                }

            tasks: list[Any] = [
                client.get(f"{_DISCOVER_BASE}/library/metadata/{disc_rk}", params={"includeReviews": 1}),
                client.get(f"{_DISCOVER_BASE}/library/metadata/{disc_rk}/similarTitles", params={"count": 14}),
                client.get(f"{_DISCOVER_BASE}/library/metadata/{disc_rk}/more-from-credits", params={"count": 14}),
            ]
            if media_type == "show":
                tasks.append(client.get(f"{_DISCOVER_BASE}/library/metadata/{disc_rk}/children"))

            resps = await asyncio.gather(*tasks, return_exceptions=True)
            md_resp = resps[0]
            sim_resp = resps[1]
            mfc_resp = resps[2]
            ch_resp = resps[3] if len(resps) > 3 else None

            meta: dict[str, Any] = {}
            if isinstance(md_resp, httpx.Response) and md_resp.status_code == 200:
                metas = md_resp.json().get("MediaContainer", {}).get("Metadata", []) or []
                if metas:
                    meta = metas[0]

            ratings = parse_plex_ratings(meta)
            # Extract TMDB / extra rating if available
            for r_entry in meta.get("Rating", []) or []:
                img_id = str(r_entry.get("image") or "").lower()
                try:
                    val = float(r_entry.get("value"))
                except (TypeError, ValueError):
                    continue
                if "themoviedb" in img_id and "tmdb" not in ratings:
                    ratings["tmdb"] = round(val * 10) if val <= 10.0 else int(round(val))

            resolved_imdb = imdb_id
            resolved_tmdb = None
            for g in meta.get("Guid", []) or []:
                gid = str(g.get("id") or "")
                if gid.startswith("imdb://"):
                    resolved_imdb = gid.replace("imdb://", "").strip()
                elif gid.startswith("tmdb://"):
                    resolved_tmdb = gid.replace("tmdb://", "").strip()

            duration_ms = int(meta.get("duration") or 0)
            duration_min = round(duration_ms / 60000) if duration_ms > 0 else None

            def _extract_people(key_name: str, limit: int = 12) -> list[dict[str, Any]]:
                out: list[dict[str, Any]] = []
                for p in (meta.get(key_name) or [])[:limit]:
                    name = str(p.get("tag") or "").strip()
                    if not name:
                        continue
                    thumb = str(p.get("thumb") or "").strip()
                    if thumb and not thumb.startswith(("http://", "https://")):
                        thumb = ""
                    out.append(
                        {
                            "name": name,
                            "role": str(p.get("role") or "").strip(),
                            "thumb": thumb or None,
                        }
                    )
                return out

            cast = _extract_people("Role", limit=14)
            directors = _extract_people("Director", limit=4)
            writers = _extract_people("Writer", limit=4)
            producers = _extract_people("Producer", limit=4)

            _score_in_text_re = re.compile(
                r"(?:^|[\s(\[])(\d(?:\.\d)?\s*/\s*(?:4|5|10)|[A-DF][+-]|(?:grade|score|rating)\s*[:\-]\s*[A-F][+-]?)(?:$|[\s)\],.])",
                re.IGNORECASE,
            )
            reviews: list[dict[str, Any]] = []
            for rv in (meta.get("Review") or [])[:8]:
                txt = str(rv.get("text") or "").strip()
                if not txt:
                    continue
                link = str(rv.get("link") or "").strip()
                if link and not link.startswith(("http://", "https://")):
                    link = ""
                img = str(rv.get("image") or "").lower()
                # Note: Plex uses 'rottentomatoes://image.review.fresh' vs '...review.rotten'
                # (scheme itself contains 'rotten', so check the review status suffix!).
                fresh = not (img.endswith(".rotten") or "review.rotten" in img)
                raw_score = rv.get("score") or rv.get("rating") or rv.get("originalScore")
                critic_score = str(raw_score).strip() if raw_score is not None and str(raw_score).strip() else None
                if not critic_score:
                    sm = _score_in_text_re.search(txt)
                    if sm:
                        critic_score = sm.group(1).strip()
                reviews.append(
                    {
                        "author": str(rv.get("tag") or "Crítico").strip(),
                        "source": str(rv.get("source") or "Rotten Tomatoes").strip(),
                        "fresh": fresh,
                        "critic_score": critic_score,
                        "verdict": "Fresh · Positiva" if fresh else "Rotten · Negativa",
                        "text": txt,
                        "link": link or None,
                    }
                )

            # Parse Similar & Related titles (/similarTitles + /more-from-credits)
            similar: list[dict[str, Any]] = []
            seen_sim: set[str] = {disc_rk}
            for s_resp in (sim_resp, mfc_resp):
                if not isinstance(s_resp, httpx.Response) or s_resp.status_code != 200:
                    continue
                for m in s_resp.json().get("MediaContainer", {}).get("Metadata", []) or []:
                    mtype = m.get("type")
                    rk = str(m.get("ratingKey") or "").strip()
                    thumb = m.get("thumb")
                    if mtype not in ("movie", "show") or not rk or rk in seen_sim or not thumb:
                        continue
                    seen_sim.add(rk)
                    similar.append(
                        {
                            "rating_key": rk,
                            "title": str(m.get("title") or "").strip(),
                            "year": int(m["year"]) if m.get("year") else None,
                            "media_type": mtype,
                            "poster_url": thumb,
                            "art_url": m.get("art"),
                            "summary": m.get("summary") or "",
                            "ratings": parse_plex_ratings(m),
                        }
                    )
                    if len(similar) >= 14:
                        break
                if len(similar) >= 14:
                    break

            # Parse Seasons + Season 1 episodes for series
            seasons: list[dict[str, Any]] = []
            initial_episodes: list[dict[str, Any]] = []
            if media_type == "show" and isinstance(ch_resp, httpx.Response) and ch_resp.status_code == 200:
                raw_seas = ch_resp.json().get("MediaContainer", {}).get("Metadata", []) or []
                for s in raw_seas:
                    idx = int(s.get("index") if s.get("index") is not None else 0)
                    if idx <= 0:
                        continue  # Skip Specials (Season 0) in main tabs unless needed
                    seasons.append(
                        {
                            "rating_key": str(s.get("ratingKey") or ""),
                            "season_number": idx,
                            "title": str(s.get("title") or f"Temporada {idx}"),
                            "episode_count": int(s.get("leafCount") or 0),
                            "year": int(s["year"]) if s.get("year") else None,
                        }
                    )
                seasons.sort(key=lambda x: x["season_number"])
                if seasons and seasons[0].get("rating_key"):
                    initial_episodes = await self._fetch_season_episodes_with_client(
                        client=client,
                        season_key=seasons[0]["rating_key"],
                        season_number=seasons[0]["season_number"],
                    )

            countries = [str(c.get("tag")) for c in (meta.get("Country") or []) if c.get("tag")][:3]
            genres = [str(g.get("tag")) for g in (meta.get("Genre") or []) if g.get("tag")][:6]
            release_iso = str(meta.get("originallyAvailableAt") or "").strip() or None
            release_br = None
            if release_iso:
                try:
                    dt = date.fromisoformat(release_iso[:10])
                    _, release_br = format_upcoming_date_pt(dt)
                except Exception:
                    release_br = release_iso

            total_episodes = int(meta.get("leafCount") or 0) or sum(s.get("episode_count", 0) for s in seasons)

            canonical_q = urllib.parse.quote(str(meta.get("originalTitle") or meta.get("title") or title))
            aggregator_urls = {
                "imdb": (
                    f"https://www.imdb.com/title/{resolved_imdb}/"
                    if resolved_imdb
                    else f"https://www.imdb.com/find/?q={canonical_q}"
                ),
                "rotten_tomatoes": f"https://www.rottentomatoes.com/search?search={canonical_q}",
                "tmdb": (
                    f"https://www.themoviedb.org/{'movie' if media_type == 'movie' else 'tv'}/{resolved_tmdb}"
                    if resolved_tmdb
                    else f"https://www.themoviedb.org/search?query={canonical_q}"
                ),
            }

            payload = {
                "rating_key": disc_rk,
                "title": meta.get("title") or title,
                "original_title": meta.get("originalTitle") or None,
                "year": int(meta["year"]) if meta.get("year") else year,
                "media_type": media_type,
                "imdb_id": resolved_imdb,
                "tmdb_id": resolved_tmdb,
                "aggregator_urls": aggregator_urls,
                "poster_url": meta.get("thumb") or None,
                "art_url": meta.get("art") or None,
                "tagline": str(meta.get("tagline") or "").strip(),
                "summary": str(meta.get("summary") or "").strip(),
                "duration_minutes": duration_min,
                "content_rating": str(meta.get("contentRating") or "").strip() or None,
                "release_date": release_iso,
                "release_date_br": release_br,
                "genres": genres,
                "ratings": ratings,
                "cast": cast,
                "crew": {
                    "directors": directors,
                    "writers": writers,
                    "producers": producers,
                },
                "reviews": reviews,
                "seasons": seasons,
                "season_count": len(seasons),
                "episode_count": total_episodes,
                "initial_episodes": initial_episodes,
                "similar": similar,
                "facts": {
                    "studio": str(meta.get("studio") or "").strip() or None,
                    "countries": countries,
                    "release_date_br": release_br,
                    "content_rating": str(meta.get("contentRating") or "").strip() or None,
                    "duration_minutes": duration_min,
                    "imdb_id": resolved_imdb,
                },
            }
            self._details_cache[cache_key] = (time.time(), payload)
            return payload

    async def _fetch_season_episodes_with_client(
        self,
        client: httpx.AsyncClient,
        season_key: str,
        season_number: int,
    ) -> list[dict[str, Any]]:
        cached = self._season_cache.get(season_key)
        if cached and (time.time() - cached[0]) < 1800:
            return cached[1]

        episodes: list[dict[str, Any]] = []
        try:
            resp = await client.get(f"{_DISCOVER_BASE}/library/metadata/{season_key}/children")
            if resp.status_code == 200:
                raw_eps = resp.json().get("MediaContainer", {}).get("Metadata", []) or []
                for ep in raw_eps:
                    idx = int(ep.get("index") or 0)
                    if idx <= 0:
                        continue
                    dur_ms = int(ep.get("duration") or 0)
                    dur_min = round(dur_ms / 60000) if dur_ms > 0 else None
                    air_iso = str(ep.get("originallyAvailableAt") or "").strip() or None
                    thumb = str(ep.get("thumb") or "").strip()
                    if thumb and not thumb.startswith(("http://", "https://")):
                        thumb = ""
                    episodes.append(
                        {
                            "rating_key": str(ep.get("ratingKey") or ""),
                            "season": season_number,
                            "episode": idx,
                            "title": str(ep.get("title") or f"Episódio {idx}").strip(),
                            "summary": str(ep.get("summary") or "").strip(),
                            "thumb": thumb or None,
                            "duration_minutes": dur_min,
                            "air_date": air_iso,
                        }
                    )
                episodes.sort(key=lambda e: e["episode"])
        except Exception:
            pass
        self._season_cache[season_key] = (time.time(), episodes)
        return episodes

    async def get_season_episodes(
        self,
        plex_cfg: PlexSettings,
        season_key: str,
        show_title: str = "",
        season_number: int = 1,
    ) -> list[dict[str, Any]]:
        if season_key.startswith("cm:"):
            parts = season_key.split(":")
            imdb_id = parts[1] if len(parts) >= 2 else ""
            if imdb_id:
                return await self._catalog.get_cinemeta_season_episodes(imdb_id, season_number)
            return []
        if not plex_cfg.token.strip():
            return []
        headers = self._headers(plex_cfg.token)
        async with httpx.AsyncClient(timeout=15.0, headers=headers, follow_redirects=True) as client:
            return await self._fetch_season_episodes_with_client(
                client=client,
                season_key=season_key,
                season_number=season_number,
            )


def parse_justwatch_popular_node(
    node: dict[str, Any], current_year: Optional[int] = None
) -> Optional[dict[str, Any]]:
    """Normalize a JustWatch GraphQL popularTitles node into Plex Curator's standard media card schema."""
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
    year_raw = ct.get("originalReleaseYear")
    year = int(year_raw) if year_raw else None
    if current_year and year and year > current_year:
        return None

    raw_poster = str(ct.get("posterUrl") or "").strip()
    if not raw_poster:
        return None
    poster_url = "https://images.justwatch.com" + raw_poster.replace("{profile}", "s592").replace("{format}", "jpg")

    art_url = None
    backdrops = ct.get("backdrops") or []
    if backdrops and isinstance(backdrops[0], dict) and backdrops[0].get("backdropUrl"):
        raw_bg = str(backdrops[0]["backdropUrl"]).strip()
        art_url = "https://images.justwatch.com" + raw_bg.replace("{profile}", "s1440").replace("{format}", "jpg")

    scoring = ct.get("scoring") or {}
    ratings: dict[str, Any] = {}
    if scoring.get("imdbScore") is not None:
        try:
            ratings["imdb"] = round(float(scoring["imdbScore"]), 1)
        except (TypeError, ValueError):
            pass
    if scoring.get("tomatoMeter") is not None:
        try:
            ratings["rt_critic"] = int(round(float(scoring["tomatoMeter"])))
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
    imdb_val = float(ratings.get("imdb") or 6.5)
    rt_val = float(ratings.get("rt_critic") or 70)
    match_score = round(min(100.0, imdb_val * 7.2 + rt_val * 0.28), 1)

    return {
        "rating_key": f"jw:{node.get('id') or imdb_id or _norm_title(orig_title or title)}",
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
        "hype": True,
        "match_score": match_score,
    }


def pick_matching_discover_candidate(
    candidates: list[dict[str, Any]],
    target_titles: list[str],
    target_year: Optional[int] = None,
) -> Optional[str]:
    """
    Strictly match a Plex Discover search candidate against target title(s) and year.
    NEVER falls back blindly to an unrelated first result (prevents e.g. Portuguese
    'O Senhor dos Anéis' returning an unrelated movie like 'Paulo Autran - O Senhor dos Palcos').
    """
    target_norms = {_norm_title(t) for t in target_titles if _norm_title(t)}
    if not target_norms:
        return None

    def _tokens(t: str) -> set[str]:
        return {w for w in re.sub(r"[^a-z0-9\s]", " ", t.lower()).split() if len(w) >= 3}

    target_token_sets = [_tokens(t) for t in target_titles if _tokens(t)]

    # Pass 1: Exact normalized title match + year match (within +-1 year)
    # When multiple works share title+year (e.g., an obscure short 'Dűne' vs the blockbuster 'Duna'/'Dune'),
    # pick the highest-prominence match (exact year, ratings/critic score, feature duration, backdrop).
    exact_matches: list[tuple[tuple[int, float, int, int], str]] = []
    exact_no_year: Optional[str] = None
    for m in candidates:
        rk = str(m.get("ratingKey") or "").strip()
        if not rk:
            continue
        c_norms = {_norm_title(str(m.get("title") or "")), _norm_title(str(m.get("originalTitle") or ""))}
        c_norms.discard("")
        if c_norms & target_norms:
            cand_yr = int(m["year"]) if m.get("year") else None
            if not target_year or not cand_yr or abs(cand_yr - target_year) <= 1:
                yr_exact = 1 if (target_year and cand_yr == target_year) else 0
                rating_sig = float(m.get("audienceRating") or 0) + float(m.get("rating") or 0)
                has_art = 1 if m.get("art") else 0
                dur_ms = int(m.get("duration") or 0)
                is_feature = 1 if (dur_ms == 0 or dur_ms >= 35 * 60 * 1000) else 0
                exact_matches.append(((yr_exact, rating_sig, is_feature, has_art), rk))
            elif not exact_no_year and not target_year:
                exact_no_year = rk
    if exact_matches:
        exact_matches.sort(key=lambda pair: pair[0], reverse=True)
        return exact_matches[0][1]

    # Pass 2: High word-overlap (>= 75% of meaningful words) AND strict year match (+-1)
    if target_year and target_token_sets:
        best_rk: Optional[str] = None
        best_ratio = 0.0
        for m in candidates:
            rk = str(m.get("ratingKey") or "").strip()
            cand_yr = int(m["year"]) if m.get("year") else None
            if not rk or not cand_yr or abs(cand_yr - target_year) > 1:
                continue
            cand_words = _tokens(f"{m.get('title') or ''} {m.get('originalTitle') or ''}")
            if not cand_words:
                continue
            for t_words in target_token_sets:
                overlap = len(t_words & cand_words)
                ratio = overlap / max(len(t_words), len(cand_words))
                if ratio >= 0.75 and ratio > best_ratio:
                    best_ratio = ratio
                    best_rk = rk
        if best_rk:
            return best_rk

    return exact_no_year


def sort_explore_items(items: list[dict[str, Any]], sort_mode: str) -> list[dict[str, Any]]:
    """Pure deterministic sorting for Explorar catalog ('recommended'|'latest'|'year'|'alpha'|'rating'|'trending')."""
    if sort_mode == "alpha":
        return sorted(items, key=lambda x: (str(x.get("title") or "").lower(), -(x.get("year") or 0)))
    if sort_mode == "year":
        return sorted(items, key=lambda x: (-(x.get("year") or 0), str(x.get("title") or "").lower()))
    if sort_mode == "latest":
        return sorted(
            items,
            key=lambda x: (
                -(x.get("year") or 0),
                -(1 if x.get("hype") else 0),
                -((x.get("ratings") or {}).get("imdb") or 0),
            ),
        )
    if sort_mode == "rating":
        return sorted(
            items,
            key=lambda x: (
                -((x.get("ratings") or {}).get("imdb") or 0),
                -((x.get("ratings") or {}).get("rt_critic") or 0),
                -(x.get("match_score") or 0),
            ),
        )
    if sort_mode == "trending":
        return sorted(
            items,
            key=lambda x: (
                -(1 if x.get("hype") else 0),
                -(x.get("year") or 0),
                -(x.get("match_score") or 0),
            ),
        )
    return sorted(
        items,
        key=lambda x: (
            -(x.get("match_score") or 0),
            -((x.get("ratings") or {}).get("imdb") or 0),
        ),
    )
