from __future__ import annotations

import time
from typing import Any, Optional
import httpx

from backend.config import PlexSettings
from backend.models import ConnectionTestResult, HDRType, PlexMediaQuality
from backend.plex_oauth import extract_plex_fallback_urls, is_local_https_url
from backend.release_parser import parse_release_title


def _parse_resolution(val: Any) -> int:
    s = str(val or "").lower().strip()
    if s in ("4k", "2160", "2160p", "uhd"):
        return 2160
    if s in ("1080", "1080p"):
        return 1080
    if s in ("720", "720p"):
        return 720
    if s in ("480", "480p", "576", "sd"):
        return 480
    try:
        n = int("".join(ch for ch in s if ch.isdigit()))
        if n >= 2000:
            return 2160
        if n >= 1000:
            return 1080
        if n >= 700:
            return 720
        return n
    except Exception:
        return 0


def _detect_plex_media_hdr(video_stream: dict, file_path: str) -> tuple[HDRType, bool]:
    """Detect HDR / DoVi from Plex video stream metadata + filename."""
    dovi_present = bool(video_stream.get("DOVIPresent"))
    color_trc = str(video_stream.get("colorTrc") or "").lower()
    display_title = str(video_stream.get("displayTitle") or "").lower()
    ext_title = str(video_stream.get("extendedDisplayTitle") or "").lower()
    combined = f"{display_title} {ext_title}"

    has_hdr_stream = (
        color_trc in ("smpte2084", "arib-std-b67")
        or "hdr" in combined
        or bool(video_stream.get("DOVIBLCompatID") in (1, 2, 4, 6))
    )
    has_dovi_stream = dovi_present or "dovi" in combined or "dolby vision" in combined

    # Cross-check with filename parser
    parsed = parse_release_title(file_path.split("\\")[-1].split("/")[-1]) if file_path else None

    has_dovi = has_dovi_stream or (parsed.has_dovi if parsed else False)
    has_hdr10_plus = "hdr10+" in combined or (parsed.has_hdr10_plus if parsed else False)
    has_hdr = has_hdr_stream or has_hdr10_plus or (parsed.has_hdr if parsed else False)

    # Note: DoVi Profile 5 has NO HDR10 fallback layer -> DOVIBLCompatID == 0 and colorTrc != smpte2084
    dovi_profile = video_stream.get("DOVIProfile")
    if dovi_present and dovi_profile == 5 and not (parsed and parsed.has_hdr):
        return HDRType.DOVI_ONLY, False

    if has_dovi and not has_hdr:
        return HDRType.DOVI_ONLY, False
    if has_dovi and has_hdr:
        return HDRType.HYBRID_HDR_DOVI, True
    if has_hdr10_plus:
        return HDRType.HDR10_PLUS, True
    if has_hdr:
        return HDRType.HDR10, True
    return HDRType.SDR, True


_SHARED_PLEX_CLIENT: Optional[httpx.AsyncClient] = None
_SHARED_PLEX_LOCAL_HTTPS_CLIENT: Optional[httpx.AsyncClient] = None


def _get_plex_http_client(url: str = "") -> httpx.AsyncClient:
    global _SHARED_PLEX_CLIENT, _SHARED_PLEX_LOCAL_HTTPS_CLIENT
    if is_local_https_url(url):
        if _SHARED_PLEX_LOCAL_HTTPS_CLIENT is None or _SHARED_PLEX_LOCAL_HTTPS_CLIENT.is_closed:
            _SHARED_PLEX_LOCAL_HTTPS_CLIENT = httpx.AsyncClient(
                timeout=httpx.Timeout(20.0, connect=4.0),
                follow_redirects=True,
                verify=False,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return _SHARED_PLEX_LOCAL_HTTPS_CLIENT
    if _SHARED_PLEX_CLIENT is None or _SHARED_PLEX_CLIENT.is_closed:
        _SHARED_PLEX_CLIENT = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=4.0),
            follow_redirects=True,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
    return _SHARED_PLEX_CLIENT


class PlexClient:
    def __init__(self, settings: PlexSettings):
        self.settings = settings
        self.base_url = settings.url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "X-Plex-Token": self.settings.token.strip(),
            "X-Plex-Product": "PlexCurator",
            "X-Plex-Client-Identifier": "plex-curator-local-app",
        }

    async def _get_json(self, path: str, params: dict | None = None) -> dict:
        if not self.settings.token.strip():
            raise ValueError("Token do Plex não configurado")
        try:
            client = _get_plex_http_client(self.base_url)
            resp = await client.get(
                f"{self.base_url}{path}",
                headers=self._headers(),
                params=params,
            )
            resp.raise_for_status()
            return resp.json()
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError) as first_exc:
            # Auto-fallback for local HTTPS or *.plex.direct DNS-rebinding failures
            for alt_url in extract_plex_fallback_urls(self.base_url):
                try:
                    alt_client = _get_plex_http_client(alt_url)
                    resp = await alt_client.get(
                        f"{alt_url}{path}",
                        headers=self._headers(),
                        params=params,
                    )
                    if resp.status_code == 200:
                        self.base_url = alt_url
                        return resp.json()
                except Exception:
                    continue
            raise ConnectionError(
                f"Não foi possível conectar ao Plex Media Server em {self.base_url}. "
                "Verifique se o Plex Media Server está aberto neste computador."
            ) from first_exc

    async def test_connection(self) -> ConnectionTestResult:
        try:
            data = await self._get_json("/")
            mc = data.get("MediaContainer", {})
            libs = await self.get_tv_libraries()
            return ConnectionTestResult(
                service="plex",
                ok=True,
                message=f"Conectado ao Plex '{mc.get('friendlyName', 'Plex')}' (v{mc.get('version', '?')}) — {len(libs)} pasta(s) de séries encontrada(s).",
                details={
                    "friendly_name": mc.get("friendlyName"),
                    "version": mc.get("version"),
                    "tv_library_locations": len(libs),
                },
            )
        except Exception as exc:
            return ConnectionTestResult(
                service="plex",
                ok=False,
                message=f"Falha ao conectar ao Plex: {exc}",
            )

    async def get_libraries(self, section_types: tuple[str, ...] = ("show", "movie")) -> list[dict]:
        """Return configured folder paths for requested Plex library types ('show', 'movie')."""
        data = await self._get_json("/library/sections")
        directories = data.get("MediaContainer", {}).get("Directory", []) or []
        locations: list[dict] = []
        for sec in directories:
            stype = sec.get("type")
            if stype not in section_types:
                continue
            sec_id = str(sec.get("key"))
            sec_title = sec.get("title", "Library")
            for loc in sec.get("Location", []) or []:
                path = loc.get("path")
                if path:
                    locations.append(
                        {
                            "section_id": sec_id,
                            "section_title": sec_title,
                            "section_type": stype,
                            "path": path,
                        }
                    )
        return locations

    async def get_tv_libraries(self) -> list[dict]:
        """Return every configured folder path across all TV ('show') libraries in Plex."""
        return await self.get_libraries(section_types=("show",))

    async def get_movie_libraries(self) -> list[dict]:
        """Return every configured folder path across all Movie ('movie') libraries in Plex."""
        return await self.get_libraries(section_types=("movie",))

    async def get_watched_media_older_than(self, min_days: float = 2.0) -> list[dict]:
        """
        Return all watched movies and watched TV episodes in Plex whose lastViewedAt
        is at least `min_days` ago, along with their exact local file path and size.
        """
        now_ts = time.time()
        cutoff_ts = now_ts - (min_days * 86400.0)
        results: list[dict] = []

        sections_data = await self._get_json("/library/sections")
        sections = sections_data.get("MediaContainer", {}).get("Directory", []) or []

        for sec in sections:
            stype = sec.get("type")
            sec_id = str(sec.get("key") or "")
            if stype not in ("movie", "show") or not sec_id:
                continue

            if stype == "movie":
                data = await self._get_json(f"/library/sections/{sec_id}/all")
                for m in data.get("MediaContainer", {}).get("Metadata", []) or []:
                    view_count = int(m.get("viewCount") or 0)
                    last_viewed = int(m.get("lastViewedAt") or 0)
                    if view_count <= 0 or last_viewed <= 0 or last_viewed > cutoff_ts:
                        continue
                    for media in m.get("Media", []) or []:
                        for part in media.get("Part", []) or []:
                            fpath = part.get("file") or ""
                            if not fpath:
                                continue
                            results.append(
                                {
                                    "media_type": "movie",
                                    "series_key": None,
                                    "series_title": None,
                                    "title": m.get("title", "Filme"),
                                    "season": None,
                                    "episode": None,
                                    "thumb_path": m.get("thumb"),
                                    "file_path": fpath,
                                    "file_size_gb": round(int(part.get("size") or 0) / (1024 ** 3), 2),
                                    "library_section_id": sec_id,
                                    "viewed_at": last_viewed,
                                    "days_since_viewed": round((now_ts - last_viewed) / 86400.0, 1),
                                }
                            )
            else:
                # Query watched episodes directly (type=4 in TV library)
                data = await self._get_json(
                    f"/library/sections/{sec_id}/all",
                    params={"type": "4"},
                )
                for ep in data.get("MediaContainer", {}).get("Metadata", []) or []:
                    view_count = int(ep.get("viewCount") or 0)
                    last_viewed = int(ep.get("lastViewedAt") or 0)
                    if view_count <= 0 or last_viewed <= 0 or last_viewed > cutoff_ts:
                        continue
                    show_key = str(ep.get("grandparentRatingKey") or "")
                    show_title = str(ep.get("grandparentTitle") or "Série")
                    season = int(ep.get("parentIndex") or 0)
                    episode = int(ep.get("index") or 0)
                    ep_title = str(ep.get("title") or f"S{season:02d}E{episode:02d}")
                    for media in ep.get("Media", []) or []:
                        for part in media.get("Part", []) or []:
                            fpath = part.get("file") or ""
                            if not fpath:
                                continue
                            results.append(
                                {
                                    "media_type": "episode",
                                    "series_key": show_key or show_title.lower(),
                                    "series_title": show_title,
                                    "title": f"{show_title} - S{season:02d}E{episode:02d} - {ep_title}",
                                    "season": season,
                                    "episode": episode,
                                    "thumb_path": ep.get("grandparentThumb") or ep.get("parentThumb") or ep.get("thumb"),
                                    "file_path": fpath,
                                    "file_size_gb": round(int(part.get("size") or 0) / (1024 ** 3), 2),
                                    "library_section_id": sec_id,
                                    "viewed_at": last_viewed,
                                    "days_since_viewed": round((now_ts - last_viewed) / 86400.0, 1),
                                }
                            )
        return results

    async def get_library_storage_inventory(self) -> dict[str, list[dict]]:
        """
        Return all TV series (grouped with poster thumb + seasons + episodes + file sizes)
        and all Movies (with poster thumb + file sizes) currently stored in Plex libraries.
        """
        sections_data = await self._get_json("/library/sections")
        sections = sections_data.get("MediaContainer", {}).get("Directory", []) or []

        shows_out: list[dict] = []
        movies_out: list[dict] = []

        for sec in sections:
            stype = sec.get("type")
            sec_id = str(sec.get("key") or "")
            sec_title = sec.get("title", "Biblioteca")
            if stype not in ("movie", "show") or not sec_id:
                continue

            if stype == "movie":
                data = await self._get_json(f"/library/sections/{sec_id}/all")
                for m in data.get("MediaContainer", {}).get("Metadata", []) or []:
                    files: list[dict] = []
                    total_bytes = 0
                    for media in m.get("Media", []) or []:
                        for part in media.get("Part", []) or []:
                            fp = part.get("file") or ""
                            sz = int(part.get("size") or 0)
                            if fp:
                                files.append({"path": fp, "size_gb": round(sz / (1024 ** 3), 2)})
                                total_bytes += sz
                    if not files:
                        continue
                    raw_guid = str(m.get("guid") or "")
                    guid_id = raw_guid.rsplit("/", 1)[-1].split("?")[0] if raw_guid.startswith("plex://") else None
                    movies_out.append(
                        {
                            "rating_key": str(m.get("ratingKey") or ""),
                            "guid_id": guid_id,
                            "title": m.get("title", "Filme"),
                            "original_title": m.get("originalTitle"),
                            "year": m.get("year"),
                            "library_section_id": sec_id,
                            "library_title": sec_title,
                            "thumb_path": m.get("thumb"),
                            "watched": int(m.get("viewCount") or 0) > 0,
                            "total_gb": round(total_bytes / (1024 ** 3), 2),
                            "file_count": len(files),
                            "files": files,
                        }
                    )
            else:
                # Query all episodes (type=4) and group by show -> season
                ep_data = await self._get_json(
                    f"/library/sections/{sec_id}/all", params={"type": "4"}
                )
                shows_map: dict[str, dict] = {}
                for ep in ep_data.get("MediaContainer", {}).get("Metadata", []) or []:
                    show_key = str(ep.get("grandparentRatingKey") or "")
                    if not show_key:
                        continue
                    show_title = str(ep.get("grandparentTitle") or "Série")
                    season_num = int(ep.get("parentIndex") or 0)
                    ep_num = int(ep.get("index") or 0)
                    ep_title = str(ep.get("title") or f"Episode {ep_num}")
                    watched = int(ep.get("viewCount") or 0) > 0

                    ep_files: list[dict] = []
                    ep_bytes = 0
                    for media in ep.get("Media", []) or []:
                        for part in media.get("Part", []) or []:
                            fp = part.get("file") or ""
                            sz = int(part.get("size") or 0)
                            if fp:
                                ep_files.append({"path": fp, "size_gb": round(sz / (1024 ** 3), 2)})
                                ep_bytes += sz
                    if not ep_files:
                        continue

                    if show_key not in shows_map:
                        raw_gp_guid = str(ep.get("grandparentGuid") or "")
                        gp_guid_id = raw_gp_guid.rsplit("/", 1)[-1].split("?")[0] if raw_gp_guid.startswith("plex://") else None
                        shows_map[show_key] = {
                            "rating_key": show_key,
                            "guid_id": gp_guid_id,
                            "title": show_title,
                            "year": ep.get("year"),
                            "library_section_id": sec_id,
                            "library_title": sec_title,
                            "thumb_path": ep.get("grandparentThumb") or ep.get("parentThumb"),
                            "total_bytes": 0,
                            "episode_count": 0,
                            "watched_count": 0,
                            "seasons": {},
                        }
                    sh = shows_map[show_key]
                    sh["total_bytes"] += ep_bytes
                    sh["episode_count"] += 1
                    if watched:
                        sh["watched_count"] += 1

                    if season_num not in sh["seasons"]:
                        sh["seasons"][season_num] = {
                            "season": season_num,
                            "total_bytes": 0,
                            "episode_count": 0,
                            "watched_count": 0,
                            "episodes": [],
                        }
                    se = sh["seasons"][season_num]
                    se["total_bytes"] += ep_bytes
                    se["episode_count"] += 1
                    if watched:
                        se["watched_count"] += 1
                    se["episodes"].append(
                        {
                            "rating_key": str(ep.get("ratingKey") or ""),
                            "season": season_num,
                            "episode": ep_num,
                            "title": ep_title,
                            "watched": watched,
                            "size_gb": round(ep_bytes / (1024 ** 3), 2),
                            "files": ep_files,
                        }
                    )

                for sh in shows_map.values():
                    seasons_list = []
                    for snum in sorted(sh["seasons"].keys()):
                        se = sh["seasons"][snum]
                        se["episodes"].sort(key=lambda x: x["episode"])
                        seasons_list.append(
                            {
                                "season": snum,
                                "total_gb": round(se["total_bytes"] / (1024 ** 3), 2),
                                "episode_count": se["episode_count"],
                                "watched_count": se["watched_count"],
                                "episodes": se["episodes"],
                            }
                        )
                    shows_out.append(
                        {
                            "rating_key": sh["rating_key"],
                            "guid_id": sh.get("guid_id"),
                            "title": sh["title"],
                            "year": sh["year"],
                            "library_section_id": sh["library_section_id"],
                            "library_title": sh["library_title"],
                            "thumb_path": sh["thumb_path"],
                            "total_gb": round(sh["total_bytes"] / (1024 ** 3), 2),
                            "episode_count": sh["episode_count"],
                            "watched_count": sh["watched_count"],
                            "seasons": seasons_list,
                        }
                    )

        shows_out.sort(key=lambda x: (-x["total_gb"], x["title"].lower()))
        movies_out.sort(key=lambda x: (-x["total_gb"], x["title"].lower()))
        return {"shows": shows_out, "movies": movies_out}

    async def get_media_files_for_deletion(
        self, media_type: str, rating_key: str, season: Optional[int] = None
    ) -> tuple[str, str, list[dict]]:
        """
        Return (library_section_id, display_title, [{path, size_gb}]) for a movie,
        an entire TV series, a single TV season, or a single TV episode.
        """
        meta_resp = await self._get_json(f"/library/metadata/{rating_key}")
        meta_list = meta_resp.get("MediaContainer", {}).get("Metadata", []) or []
        if not meta_list:
            raise ValueError("Item não encontrado no Plex.")
        meta = meta_list[0]
        sec_id = str(meta.get("librarySectionID") or "")
        title = str(meta.get("title") or "Item")

        files: list[dict] = []
        if media_type in ("movie", "episode"):
            for m in meta.get("Media", []) or []:
                for p in m.get("Part", []) or []:
                    fp = p.get("file") or ""
                    if fp:
                        files.append({"path": fp, "size_gb": round(int(p.get("size") or 0) / (1024 ** 3), 2)})
            if media_type == "episode":
                show_t = meta.get("grandparentTitle") or ""
                s_num = int(meta.get("parentIndex") or 0)
                e_num = int(meta.get("index") or 0)
                title = f"{show_t} - S{s_num:02d}E{e_num:02d} - {title}"
            return sec_id, title, files

        # Series or Season
        leaves_resp = await self._get_json(f"/library/metadata/{rating_key}/allLeaves")
        for ep in leaves_resp.get("MediaContainer", {}).get("Metadata", []) or []:
            ep_season = int(ep.get("parentIndex") or 0)
            if media_type == "season" and season is not None and ep_season != season:
                continue
            for m in ep.get("Media", []) or []:
                for p in m.get("Part", []) or []:
                    fp = p.get("file") or ""
                    if fp:
                        files.append({"path": fp, "size_gb": round(int(p.get("size") or 0) / (1024 ** 3), 2)})

        if media_type == "season" and season is not None:
            title = f"{title} — Temporada {season:02d}"
        return sec_id, title, files

    async def get_active_shows(self) -> list[dict]:
        """
        Discover shows the user is actively watching from:
        1) Continue Watching (/hubs/continueWatching + /library/onDeck)
        2) Recently Viewed Shows in each TV library (catches shows where user just finished the latest local episode!)
        """
        shows: dict[str, dict] = {}
        cutoff_ts = int(time.time()) - (self.settings.include_recently_viewed_days * 86400)

        # 1. Continue Watching / On Deck
        for endpoint in ("/hubs/continueWatching", "/library/onDeck"):
            try:
                data = await self._get_json(endpoint)
                items = data.get("MediaContainer", {}).get("Metadata", []) or []
                for item in items:
                    if item.get("type") != "episode":
                        continue
                    show_key = str(item.get("grandparentRatingKey") or "")
                    if not show_key:
                        continue
                    shows[show_key] = {
                        "rating_key": show_key,
                        "title": item.get("grandparentTitle", "Unknown"),
                        "year": item.get("year"),
                        "library_section_id": str(item.get("librarySectionID") or ""),
                        "library_title": item.get("librarySectionTitle") or "TV Shows",
                        "thumb": item.get("grandparentThumb"),
                        "source": "continue_watching",
                        "last_viewed_at": item.get("lastViewedAt"),
                        "current_season": item.get("parentIndex"),
                        "current_episode": item.get("index"),
                    }
            except Exception:
                continue

        # 2. Recently Viewed Shows per TV section
        try:
            sections_data = await self._get_json("/library/sections")
            sections = [
                d
                for d in (sections_data.get("MediaContainer", {}).get("Directory", []) or [])
                if d.get("type") == "show"
            ]
            for sec in sections:
                sec_id = str(sec.get("key"))
                sec_title = sec.get("title", "TV Shows")
                try:
                    rv = await self._get_json(
                        f"/library/sections/{sec_id}/all",
                        params={
                            "type": "2",
                            "sort": "lastViewedAt:desc",
                            "X-Plex-Container-Start": "0",
                            "X-Plex-Container-Size": "25",
                        },
                    )
                    for item in rv.get("MediaContainer", {}).get("Metadata", []) or []:
                        last_viewed = item.get("lastViewedAt") or 0
                        if last_viewed < cutoff_ts:
                            continue
                        show_key = str(item.get("ratingKey") or "")
                        if not show_key:
                            continue
                        if show_key not in shows:
                            shows[show_key] = {
                                "rating_key": show_key,
                                "title": item.get("title", "Unknown"),
                                "year": item.get("year"),
                                "library_section_id": sec_id,
                                "library_title": sec_title,
                                "thumb": item.get("thumb"),
                                "source": "recently_viewed",
                                "last_viewed_at": last_viewed,
                                "current_season": None,
                                "current_episode": None,
                            }
                        else:
                            if not shows[show_key].get("year") and item.get("year"):
                                shows[show_key]["year"] = item.get("year")
                except Exception:
                    continue
        except Exception:
            pass

        result = list(shows.values())
        result.sort(
            key=lambda s: (
                0 if s["source"] == "continue_watching" else 1,
                -(s.get("last_viewed_at") or 0),
            )
        )
        return result

    async def get_show_metadata_and_episodes(self, rating_key: str) -> tuple[dict, dict[tuple[int, int], dict]]:
        """
        Return (show_meta, episodes_map) where episodes_map is keyed by (season, episode).
        """
        meta_resp = await self._get_json(
            f"/library/metadata/{rating_key}", params={"includeGuids": "1"}
        )
        meta_list = meta_resp.get("MediaContainer", {}).get("Metadata", []) or []
        show_raw = meta_list[0] if meta_list else {}

        imdb_id: Optional[str] = None
        tvdb_id: Optional[str] = None
        for g in show_raw.get("Guid", []) or []:
            gid = str(g.get("id") or "")
            if gid.startswith("imdb://"):
                imdb_id = gid.replace("imdb://", "").strip()
            elif gid.startswith("tvdb://"):
                tvdb_id = gid.replace("tvdb://", "").strip()

        show_meta = {
            "rating_key": str(rating_key),
            "title": show_raw.get("title", ""),
            "year": show_raw.get("year"),
            "library_section_id": str(show_raw.get("librarySectionID") or ""),
            "library_title": show_raw.get("librarySectionTitle") or "TV Shows",
            "duration_minutes": round((show_raw.get("duration") or 2700000) / 60000.0, 1),
            "imdb_id": imdb_id,
            "tvdb_id": tvdb_id,
            "thumb": show_raw.get("thumb"),
        }

        leaves_resp = await self._get_json(f"/library/metadata/{rating_key}/allLeaves")
        ep_items = leaves_resp.get("MediaContainer", {}).get("Metadata", []) or []
        episodes: dict[tuple[int, int], dict] = {}

        for ep in ep_items:
            season = ep.get("parentIndex")
            episode = ep.get("index")
            if season is None or episode is None or season == 0:
                continue

            media_list = ep.get("Media", []) or []
            best_quality: Optional[PlexMediaQuality] = None

            for m in media_list:
                res = _parse_resolution(m.get("videoResolution"))
                parts = m.get("Part", []) or []
                part = parts[0] if parts else {}
                file_path = part.get("file", "")
                file_size = int(part.get("size") or 0)
                streams = part.get("Stream", []) or []
                video_stream = next((s for s in streams if s.get("streamType") == 1), {})
                hdr_type, samsung_ok = _detect_plex_media_hdr(video_stream, file_path)
                dur_ms = m.get("duration") or ep.get("duration") or 2700000

                qual = PlexMediaQuality(
                    file_path=file_path,
                    file_size_bytes=file_size,
                    resolution=res,
                    hdr_type=hdr_type,
                    samsung_compatible=samsung_ok,
                    video_codec=str(m.get("videoCodec") or "").upper(),
                    audio_codec=str(m.get("audioCodec") or "").upper(),
                    bitrate_kbps=int(m.get("bitrate") or 0),
                    duration_minutes=round(dur_ms / 60000.0, 1),
                )
                if best_quality is None or qual.resolution > best_quality.resolution:
                    best_quality = qual

            episodes[(int(season), int(episode))] = {
                "season": int(season),
                "episode": int(episode),
                "title": ep.get("title", ""),
                "viewed": int(ep.get("viewCount") or 0) > 0,
                "view_offset": int(ep.get("viewOffset") or 0),
                "last_viewed_at": ep.get("lastViewedAt") or 0,
                "quality": best_quality,
            }

        return show_meta, episodes

    async def trigger_library_refresh(self, section_id: str, folder_path: Optional[str] = None) -> bool:
        try:
            params = {"path": folder_path} if folder_path else None
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{self.base_url}/library/sections/{section_id}/refresh",
                    headers=self._headers(),
                    params=params,
                )
                return resp.status_code < 400
        except Exception:
            return False
