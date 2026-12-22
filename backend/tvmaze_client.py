from __future__ import annotations

from datetime import date, datetime
import time
from typing import Any, Optional
import httpx


class TVMazeClient:
    """
    Free episode calendar, IMDb ID & official AKA/alias lookup via TVMaze API (no API key needed).
    Used to discover aired episodes missing from Plex and resolve exact show aliases
    (e.g. 'House' (2004) -> imdb='tt0412142', aliases=['House, M.D.', 'House M.D.']).
    """

    BASE_URL = "https://api.tvmaze.com"

    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._ttl_seconds = 6 * 3600

    async def get_show_bundle(
        self,
        title: str,
        year: Optional[int] = None,
        imdb_id: Optional[str] = None,
        tvdb_id: Optional[str] = None,
    ) -> dict[str, Any]:
        cache_key = imdb_id or tvdb_id or f"{title.lower().strip()}:{year or ''}"
        cached = self._cache.get(cache_key)
        if cached and (time.time() - cached[0]) < self._ttl_seconds:
            return cached[1]

        show = await self._resolve_show(title=title, year=year, imdb_id=imdb_id, tvdb_id=tvdb_id)
        if not show or not show.get("id"):
            return {"imdb_id": imdb_id, "tvdb_id": tvdb_id, "aliases": [], "episodes": []}

        show_id = int(show["id"])
        externals = show.get("externals") or {}
        resolved_imdb = imdb_id or externals.get("imdb")
        resolved_tvdb = tvdb_id or (str(externals["thetvdb"]) if externals.get("thetvdb") else None)

        aliases: list[str] = []
        canonical_name = str(show.get("name") or "").strip()
        if canonical_name and canonical_name.lower() != title.lower().strip():
            aliases.append(canonical_name)

        today = date.today()
        episodes: list[dict] = []

        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                # 1. Official episodes
                resp = await client.get(f"{self.BASE_URL}/shows/{show_id}/episodes")
                if resp.status_code == 200:
                    for ep in resp.json():
                        season = ep.get("season")
                        number = ep.get("number")
                        airdate_str = ep.get("airdate")
                        if not season or not number or not airdate_str:
                            continue
                        try:
                            air_dt = datetime.strptime(airdate_str, "%Y-%m-%d").date()
                            if air_dt > today:
                                continue
                        except ValueError:
                            pass
                        episodes.append(
                            {
                                "season": int(season),
                                "episode": int(number),
                                "title": ep.get("name") or f"Episode {number}",
                                "air_date": airdate_str,
                                "runtime_minutes": float(ep.get("runtime") or ep.get("averageRuntime") or 45.0),
                            }
                        )

                # 2. Official AKAs (keep English / US / UK / original aliases like 'House, M.D.')
                aka_resp = await client.get(f"{self.BASE_URL}/shows/{show_id}/akas")
                if aka_resp.status_code == 200:
                    for aka in aka_resp.json() or []:
                        aka_name = str(aka.get("name") or "").strip()
                        country = (aka.get("country") or {}).get("code")
                        if not aka_name:
                            continue
                        # Accept US/GB/CA/AU/global AKAs (ASCII-friendly English aliases)
                        if country in (None, "US", "GB", "CA", "AU") and aka_name.isascii():
                            if aka_name not in aliases:
                                aliases.append(aka_name)
        except Exception:
            pass

        bundle = {
            "imdb_id": resolved_imdb,
            "tvdb_id": resolved_tvdb,
            "aliases": aliases[:8],
            "episodes": episodes,
        }
        self._cache[cache_key] = (time.time(), bundle)
        return bundle

    async def get_aired_episodes(
        self,
        title: str,
        imdb_id: Optional[str] = None,
        tvdb_id: Optional[str] = None,
        year: Optional[int] = None,
    ) -> list[dict]:
        bundle = await self.get_show_bundle(
            title=title, year=year, imdb_id=imdb_id, tvdb_id=tvdb_id
        )
        return bundle["episodes"]

    async def _resolve_show(
        self,
        title: str,
        year: Optional[int] = None,
        imdb_id: Optional[str] = None,
        tvdb_id: Optional[str] = None,
    ) -> Optional[dict]:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            if imdb_id:
                try:
                    r = await client.get(f"{self.BASE_URL}/lookup/shows", params={"imdb": imdb_id})
                    if r.status_code == 200:
                        return r.json()
                except Exception:
                    pass

            if tvdb_id:
                try:
                    r = await client.get(f"{self.BASE_URL}/lookup/shows", params={"thetvdb": tvdb_id})
                    if r.status_code == 200:
                        return r.json()
                except Exception:
                    pass

            # Use /search/shows so we can disambiguate by exact year (crucial for 'House' 2004!)
            try:
                r = await client.get(f"{self.BASE_URL}/search/shows", params={"q": title})
                if r.status_code == 200:
                    hits = r.json() or []
                    if year:
                        for h in hits:
                            sh = h.get("show") or {}
                            prem = str(sh.get("premiered") or "")
                            if prem[:4].isdigit() and abs(int(prem[:4]) - year) <= 1:
                                if str(sh.get("name") or "").lower().strip() == title.lower().strip():
                                    return sh
                        for h in hits:
                            sh = h.get("show") or {}
                            prem = str(sh.get("premiered") or "")
                            if prem[:4].isdigit() and abs(int(prem[:4]) - year) <= 1:
                                return sh
                    if hits:
                        return hits[0].get("show")
            except Exception:
                pass
        return None
