from __future__ import annotations

import asyncio
import hashlib
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Optional
import httpx

from backend.config import IndexerSettings, QBittorrentSettings, get_app_data_dir
from backend.models import ConnectionTestResult, TorrentCandidate
from backend.qbittorrent_client import QBittorrentClient
from backend.release_parser import parse_release_title
from backend.trackers import build_magnet_from_hash as _build_magnet
from backend.version import get_resource_path

_DEFAULT_ENDPOINTS = {
    "knaben": "https://api.knaben.org/v1",
    "apibay": "https://apibay.org/q.php",
    "eztv": "https://eztvx.to/api/get-torrents",
    "torrents_csv": "https://torrents-csv.com/service/search",
}


def _load_direct_endpoints() -> dict[str, str]:
    """Load remote-updated sources_cache.json if present, else bundled sources.json, else defaults."""
    for p in (get_app_data_dir() / "sources_cache.json", get_resource_path("sources.json")):
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8-sig"))
                eps = data.get("endpoints")
                if isinstance(eps, dict):
                    return {**_DEFAULT_ENDPOINTS, **{k: str(v) for k, v in eps.items() if v}}
            except Exception:
                pass
    return dict(_DEFAULT_ENDPOINTS)


_BTIH_RE = re.compile(r"btih:([a-fA-F0-9]{40}|[a-zA-Z2-7]{32})", re.IGNORECASE)


def _extract_hash_from_magnet(magnet: Optional[str]) -> Optional[str]:
    if not magnet:
        return None
    m = _BTIH_RE.search(magnet)
    return m.group(1).upper() if m else None


def _friendly_site_label(site_url: str) -> str:
    if not site_url:
        return "qBittorrent"
    parsed = urllib.parse.urlparse(site_url)
    host = (parsed.netloc or site_url).replace("www.", "").strip("/")
    return f"qB · {host}" if host else "qBittorrent"


class TorznabClient:
    """
    Unified torrent search client supporting:
    - direct: built-in multi-source APIs (Knaben + Apibay/TPB + EZTV + Torrents-CSV)
              + optionally all enabled qBittorrent search plugins!
    - qbittorrent: qBittorrent installed search plugins only
    - prowlarr: Prowlarr API v1
    - jackett: Jackett Torznab XML
    """

    def __init__(
        self,
        settings: IndexerSettings,
        qb_settings: Optional[QBittorrentSettings] = None,
    ):
        self.settings = settings
        self.qb_settings = qb_settings
        self.base_url = settings.url.rstrip("/")
        self.endpoints = _load_direct_endpoints()

    async def test_connection(self) -> ConnectionTestResult:
        if self.settings.provider == "direct":
            return await self._test_direct()
        if self.settings.provider == "qbittorrent":
            return await self._test_qb_plugins_only()

        if not self.settings.api_key.strip():
            return ConnectionTestResult(
                service="indexer",
                ok=False,
                message=f"API Key do {self.settings.provider.title()} não configurada.",
            )
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                if self.settings.provider == "prowlarr":
                    resp = await client.get(
                        f"{self.base_url}/api/v1/system/status",
                        headers={"X-Api-Key": self.settings.api_key.strip()},
                    )
                    resp.raise_for_status()
                    status = resp.json()
                    idx_resp = await client.get(
                        f"{self.base_url}/api/v1/indexer",
                        headers={"X-Api-Key": self.settings.api_key.strip()},
                    )
                    idx_count = (
                        len([i for i in idx_resp.json() if i.get("enable")])
                        if idx_resp.status_code == 200
                        else 0
                    )
                    return ConnectionTestResult(
                        service="indexer",
                        ok=True,
                        message=f"Conectado ao Prowlarr v{status.get('version', '?')} ({idx_count} indexadores ativos).",
                        details={"version": status.get("version"), "active_indexers": idx_count},
                    )
                else:
                    idx = self.settings.jackett_indexer.strip() or "all"
                    resp = await client.get(
                        f"{self.base_url}/api/v2.0/indexers/{idx}/results/torznab/api",
                        params={"apikey": self.settings.api_key.strip(), "t": "caps"},
                    )
                    resp.raise_for_status()
                    return ConnectionTestResult(
                        service="indexer",
                        ok=True,
                        message=f"Conectado ao Jackett Torznab (indexador: {idx}).",
                    )
        except Exception as exc:
            return ConnectionTestResult(
                service="indexer",
                ok=False,
                message=f"Falha ao conectar ao {self.settings.provider.title()}: {exc}",
            )

    async def _get_enabled_qb_plugin_names(self) -> list[str]:
        if (
            not self.qb_settings
            or not self.qb_settings.url.strip()
            or self.qb_settings.engine == "embedded"
        ):
            return []
        try:
            qb = QBittorrentClient(self.qb_settings)
            allow_launch = self.settings.provider == "qbittorrent"
            plugins = await qb.get_search_plugins(allow_auto_launch=allow_launch)
            return [
                str(p.get("fullName") or p.get("name"))
                for p in plugins
                if p.get("enabled")
            ]
        except Exception:
            return []

    async def _test_qb_plugins_only(self) -> ConnectionTestResult:
        names = await self._get_enabled_qb_plugin_names()
        if names:
            preview = ", ".join(names[:8]) + (f" (+{len(names) - 8})" if len(names) > 8 else "")
            return ConnectionTestResult(
                service="indexer",
                ok=True,
                message=f"Plugins de busca do qBittorrent prontos ({len(names)} ativos: {preview}).",
                details={"qb_plugins": names},
            )
        return ConnectionTestResult(
            service="indexer",
            ok=False,
            message="Não foi possível ler os plugins de busca do qBittorrent. Verifique a conexão da WebUI.",
        )

    async def _test_direct(self) -> ConnectionTestResult:
        online: list[str] = []
        offline: list[str] = []
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            checks = [
                (
                    "Knaben",
                    client.post(
                        "https://api.knaben.org/v1",
                        json={
                            "search_field": "title",
                            "query": "Severance S02E01",
                            "size": 1,
                            "hide_unsafe": True,
                            "hide_xxx": True,
                        },
                    ),
                ),
                (
                    "Apibay (TPB)",
                    client.get(
                        "https://apibay.org/q.php",
                        params={"q": "Severance S02E01", "cat": "205,208"},
                    ),
                ),
                (
                    "EZTV",
                    client.get(
                        "https://eztvx.to/api/get-torrents",
                        params={"imdb_id": "11280740", "limit": 1},
                    ),
                ),
                (
                    "Torrents-CSV",
                    client.get(
                        "https://torrents-csv.com/service/search",
                        params={"q": "Severance S02E01", "size": 1},
                    ),
                ),
            ]
            results = await asyncio.gather(*(c[1] for c in checks), return_exceptions=True)
            for (name, _), res in zip(checks, results):
                if isinstance(res, httpx.Response) and res.status_code == 200:
                    online.append(name)
                else:
                    offline.append(name)

        qb_plugins: list[str] = []
        if self.settings.use_qbittorrent_plugins:
            qb_plugins = await self._get_enabled_qb_plugin_names()
            if qb_plugins:
                online.append(f"qBittorrent ({len(qb_plugins)} plugins)")

        if online:
            msg = f"Busca Direta ativa! Fontes online: {', '.join(online)}."
            if offline:
                msg += f" (Indisponíveis: {', '.join(offline)})"
            return ConnectionTestResult(
                service="indexer",
                ok=True,
                message=msg,
                details={"online": online, "offline": offline, "qb_plugins": qb_plugins},
            )
        return ConnectionTestResult(
            service="indexer",
            ok=False,
            message="Nenhuma fonte de busca respondeu no momento.",
        )

    async def search_episode(
        self,
        show_title: str,
        season: int,
        episode: int,
        imdb_id: Optional[str] = None,
        tvdb_id: Optional[str] = None,
        show_year: Optional[int] = None,
        aliases: Optional[list[str]] = None,
    ) -> list[TorrentCandidate]:
        ep_code = f"S{season:02d}E{episode:02d}"
        query = f"{show_title} {ep_code}"

        if self.settings.provider == "direct":
            raw_candidates = await self._search_direct(
                show_title=show_title,
                season=season,
                episode=episode,
                imdb_id=imdb_id,
                show_year=show_year,
                aliases=aliases,
            )
        elif self.settings.provider == "qbittorrent":
            raw_candidates = await self._search_qbittorrent_only(
                show_title=show_title,
                season=season,
                episode=episode,
                aliases=aliases,
            )
        elif self.settings.provider == "prowlarr":
            raw_candidates = await self._search_prowlarr(query)
        else:
            raw_candidates = await self._search_jackett(
                query=query,
                season=season,
                episode=episode,
                imdb_id=imdb_id,
                tvdb_id=tvdb_id,
            )

        return self._deduplicate(raw_candidates)

    @staticmethod
    def _deduplicate(raw_candidates: list[TorrentCandidate]) -> list[TorrentCandidate]:
        by_key: dict[str, TorrentCandidate] = {}
        for cand in raw_candidates:
            key = (cand.info_hash or "").lower().strip() or cand.title.lower().strip()
            existing = by_key.get(key)
            if existing is None:
                by_key[key] = cand
            else:
                if cand.seeders > existing.seeders or (cand.magnet_url and not existing.magnet_url):
                    if not cand.magnet_url and existing.magnet_url:
                        cand.magnet_url = existing.magnet_url
                    if not cand.download_url and existing.download_url:
                        cand.download_url = existing.download_url
                    by_key[key] = cand
        return list(by_key.values())

    async def search_movie(
        self,
        title: str,
        year: Optional[int] = None,
        imdb_id: Optional[str] = None,
    ) -> list[TorrentCandidate]:
        base_query = f"{title} {year}".strip() if year else title.strip()
        uhd_query = f"{base_query} 2160p"

        if self.settings.provider == "direct":
            timeout = max(12, min(self.settings.timeout_seconds, 25))
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                tasks = [
                    self._query_knaben(client, base_query, size=35),
                    self._query_knaben(client, uhd_query, size=25),
                    self._query_apibay(client, base_query, cat="201,207,211"),
                    self._query_apibay(client, uhd_query, cat="201,207,211"),
                    self._query_torrents_csv(client, base_query, size=30),
                    self._query_torrents_csv(client, uhd_query, size=20),
                ]
                if (
                    self.settings.use_qbittorrent_plugins
                    and self.qb_settings
                    and self.qb_settings.engine != "embedded"
                ):
                    tasks.append(self._query_qbittorrent_plugins(base_query))
                    tasks.append(self._query_qbittorrent_plugins(uhd_query))
                batches = await asyncio.gather(*tasks, return_exceptions=True)
            merged: list[TorrentCandidate] = []
            for b in batches:
                if isinstance(b, list):
                    merged.extend(b)
            return self._deduplicate(merged)

        if self.settings.provider == "qbittorrent":
            batches = await asyncio.gather(
                self._query_qbittorrent_plugins(base_query),
                self._query_qbittorrent_plugins(uhd_query),
                return_exceptions=True,
            )
            merged = []
            for b in batches:
                if isinstance(b, list):
                    merged.extend(b)
            return self._deduplicate(merged)

        if self.settings.provider == "prowlarr":
            if not self.settings.api_key.strip():
                raise ValueError("API Key do Prowlarr não configurada")
            async with httpx.AsyncClient(timeout=self.settings.timeout_seconds, follow_redirects=True) as client:
                resp = await client.get(
                    f"{self.base_url}/api/v1/search",
                    headers={"X-Api-Key": self.settings.api_key.strip()},
                    params={
                        "query": base_query,
                        "type": "movie",
                        "categories": [2000, 2040, 2045],
                    },
                )
                resp.raise_for_status()
                items = resp.json() or []
            cands = []
            for item in items:
                t = str(item.get("title") or "").strip()
                if not t:
                    continue
                size_bytes = int(item.get("size") or 0)
                ih = item.get("infoHash")
                cid = hashlib.sha1(f"{ih or t}:{size_bytes}".encode()).hexdigest()[:12]
                cands.append(
                    TorrentCandidate(
                        id=cid,
                        title=t,
                        indexer=str(item.get("indexer") or "Prowlarr"),
                        size_bytes=size_bytes,
                        size_gb=round(size_bytes / (1024 ** 3), 2) if size_bytes else 0.0,
                        seeders=int(item.get("seeders") or 0),
                        leechers=int(item.get("leechers") or 0),
                        download_url=item.get("downloadUrl"),
                        magnet_url=item.get("magnetUrl"),
                        info_hash=ih,
                        publish_date=item.get("publishDate"),
                        parsed=parse_release_title(t),
                    )
                )
            return self._deduplicate(cands)

        # Jackett movie search
        if not self.settings.api_key.strip():
            raise ValueError("API Key do Jackett não configurada")
        idx = self.settings.jackett_indexer.strip() or "all"
        params = {
            "apikey": self.settings.api_key.strip(),
            "t": "movie",
            "q": base_query,
            "cat": "2000,2040,2045",
        }
        if imdb_id:
            params["imdbid"] = imdb_id
        async with httpx.AsyncClient(timeout=self.settings.timeout_seconds, follow_redirects=True) as client:
            resp = await client.get(
                f"{self.base_url}/api/v2.0/indexers/{idx}/results/torznab/api",
                params=params,
            )
            resp.raise_for_status()
            return self._deduplicate(self._parse_torznab_xml(resp.text))

    async def _search_qbittorrent_only(
        self,
        show_title: str,
        season: int,
        episode: int,
        aliases: Optional[list[str]] = None,
    ) -> list[TorrentCandidate]:
        ep_code = f"S{season:02d}E{episode:02d}"
        base_query = f"{show_title} {ep_code}"
        uhd_query = f"{show_title} {ep_code} 2160p"
        tasks = [
            self._query_qbittorrent_plugins(base_query),
            self._query_qbittorrent_plugins(uhd_query),
        ]
        if aliases:
            tasks.append(self._query_qbittorrent_plugins(f"{aliases[0]} {ep_code}"))
        batches = await asyncio.gather(*tasks, return_exceptions=True)
        merged: list[TorrentCandidate] = []
        for b in batches:
            if isinstance(b, list):
                merged.extend(b)
        return merged

    async def _search_direct(
        self,
        show_title: str,
        season: int,
        episode: int,
        imdb_id: Optional[str] = None,
        show_year: Optional[int] = None,
        aliases: Optional[list[str]] = None,
    ) -> list[TorrentCandidate]:
        ep_code = f"S{season:02d}E{episode:02d}"
        base_query = f"{show_title} {ep_code}"
        uhd_query = f"{show_title} {ep_code} 2160p"

        # If show has a very short/ambiguous 1-word title (e.g. 'House'), also search official alias (e.g. 'House MD') or year!
        alt_queries: list[str] = []
        if aliases:
            clean_alias = re.sub(r"[,.:;!?]+", "", aliases[0]).strip()
            clean_alias = re.sub(r"\s+", " ", clean_alias)
            if clean_alias:
                alt_queries.append(f"{clean_alias} {ep_code}")
        elif show_year and len(show_title.split()) == 1:
            alt_queries.append(f"{show_title} {show_year} {ep_code}")

        timeout = max(12, min(self.settings.timeout_seconds, 25))
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            tasks = [
                self._query_knaben(client, base_query, size=35),
                self._query_knaben(client, uhd_query, size=25),
                self._query_apibay(client, base_query),
                self._query_apibay(client, uhd_query),
                self._query_torrents_csv(client, base_query, size=30),
                self._query_torrents_csv(client, uhd_query, size=20),
            ]
            for aq in alt_queries:
                tasks.append(self._query_knaben(client, aq, size=25))
                tasks.append(self._query_apibay(client, aq))
                tasks.append(self._query_torrents_csv(client, aq, size=20))
            if imdb_id:
                tasks.append(self._query_eztv(client, imdb_id, season, episode))
            if (
                self.settings.use_qbittorrent_plugins
                and self.qb_settings
                and self.qb_settings.engine != "embedded"
            ):
                tasks.append(self._query_qbittorrent_plugins(base_query))
                tasks.append(self._query_qbittorrent_plugins(uhd_query))
                for aq in alt_queries:
                    tasks.append(self._query_qbittorrent_plugins(aq))

            batches = await asyncio.gather(*tasks, return_exceptions=True)

        merged: list[TorrentCandidate] = []
        for b in batches:
            if isinstance(b, list):
                merged.extend(b)
        return merged

    async def _query_qbittorrent_plugins(self, query: str) -> list[TorrentCandidate]:
        if (
            not self.qb_settings
            or not self.qb_settings.url.strip()
            or self.qb_settings.engine == "embedded"
        ):
            return []
        qb = QBittorrentClient(self.qb_settings)
        allow_launch = self.settings.provider == "qbittorrent"
        rows = await qb.search_via_plugins(
            pattern=query,
            category="all",
            max_wait_seconds=min(14.0, float(self.settings.timeout_seconds)),
            allow_auto_launch=allow_launch,
        )
        out: list[TorrentCandidate] = []
        for r in rows:
            title = str(r.get("fileName") or "").strip()
            file_url = str(r.get("fileUrl") or "").strip()
            if not title or not file_url:
                continue
            size_bytes = max(0, int(r.get("fileSize") or 0))
            seeders = max(0, int(r.get("nbSeeders") or 0))
            leechers = max(0, int(r.get("nbLeechers") or 0))
            magnet_url = file_url if file_url.startswith("magnet:") else None
            download_url = None if magnet_url else file_url
            info_hash = _extract_hash_from_magnet(magnet_url)
            indexer_label = _friendly_site_label(str(r.get("siteUrl") or ""))
            cid = hashlib.sha1(f"{info_hash or title}:{size_bytes}".encode()).hexdigest()[:12]
            out.append(
                TorrentCandidate(
                    id=cid,
                    title=title,
                    indexer=indexer_label,
                    size_bytes=size_bytes,
                    size_gb=round(size_bytes / (1024 ** 3), 2) if size_bytes else 0.0,
                    seeders=seeders,
                    leechers=leechers,
                    magnet_url=magnet_url,
                    download_url=download_url,
                    info_hash=info_hash,
                    parsed=parse_release_title(title),
                )
            )
        return out

    async def _query_torrents_csv(
        self, client: httpx.AsyncClient, query: str, size: int = 25
    ) -> list[TorrentCandidate]:
        resp = await client.get(
            self.endpoints["torrents_csv"],
            params={"q": query, "size": size},
        )
        if resp.status_code != 200:
            return []
        items = (resp.json() or {}).get("torrents", []) or []
        out: list[TorrentCandidate] = []
        for item in items:
            title = str(item.get("name") or "").strip()
            info_hash = str(item.get("infohash") or "").strip()
            if not title or not info_hash:
                continue
            size_bytes = max(0, int(item.get("size_bytes") or 0))
            seeders = max(0, int(item.get("seeders") or 0))
            leechers = max(0, int(item.get("leechers") or 0))
            cid = hashlib.sha1(f"{info_hash}:{size_bytes}".encode()).hexdigest()[:12]
            out.append(
                TorrentCandidate(
                    id=cid,
                    title=title,
                    indexer="Torrents-CSV",
                    size_bytes=size_bytes,
                    size_gb=round(size_bytes / (1024 ** 3), 2) if size_bytes else 0.0,
                    seeders=seeders,
                    leechers=leechers,
                    magnet_url=_build_magnet(info_hash, title),
                    info_hash=info_hash.upper(),
                    parsed=parse_release_title(title),
                )
            )
        return out

    async def _query_knaben(
        self, client: httpx.AsyncClient, query: str, size: int = 30
    ) -> list[TorrentCandidate]:
        resp = await client.post(
            self.endpoints["knaben"],
            json={
                "search_field": "title",
                "query": query,
                "order_by": "seeders",
                "order_direction": "desc",
                "size": size,
                "hide_unsafe": True,
                "hide_xxx": True,
            },
        )
        if resp.status_code != 200:
            return []
        hits = (resp.json() or {}).get("hits", []) or []
        out: list[TorrentCandidate] = []
        for h in hits:
            title = str(h.get("title") or "").strip()
            if not title:
                continue
            size_bytes = int(h.get("bytes") or 0)
            info_hash = (h.get("hash") or "").strip() or None
            magnet = h.get("magnetUrl") or (_build_magnet(info_hash, title) if info_hash else None)
            if not magnet and not h.get("link"):
                continue
            seeders = int(h.get("seeders") or 0)
            peers = int(h.get("peers") or 0)
            origin = str(h.get("cachedOrigin") or h.get("tracker") or "Knaben")
            cid = hashlib.sha1(f"{info_hash or title}:{size_bytes}".encode()).hexdigest()[:12]
            out.append(
                TorrentCandidate(
                    id=cid,
                    title=title,
                    indexer=f"Knaben ({origin})",
                    size_bytes=size_bytes,
                    size_gb=round(size_bytes / (1024 ** 3), 2) if size_bytes else 0.0,
                    seeders=seeders,
                    leechers=max(0, peers),
                    magnet_url=magnet,
                    download_url=h.get("link") if not magnet else None,
                    info_hash=info_hash,
                    publish_date=h.get("date"),
                    parsed=parse_release_title(title),
                )
            )
        return out

    async def _query_apibay(
        self, client: httpx.AsyncClient, query: str, cat: str = "205,208"
    ) -> list[TorrentCandidate]:
        resp = await client.get(
            self.endpoints["apibay"],
            params={"q": query, "cat": cat},
        )
        if resp.status_code != 200:
            return []
        items = resp.json() or []
        out: list[TorrentCandidate] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            info_hash = str(item.get("info_hash") or "").strip()
            title = str(item.get("name") or "").strip()
            if not title or not info_hash or set(info_hash) == {"0"}:
                continue
            size_bytes = int(item.get("size") or 0)
            seeders = int(item.get("seeders") or 0)
            leechers = int(item.get("leechers") or 0)
            cid = hashlib.sha1(f"{info_hash}:{size_bytes}".encode()).hexdigest()[:12]
            out.append(
                TorrentCandidate(
                    id=cid,
                    title=title,
                    indexer="Apibay (TPB)",
                    size_bytes=size_bytes,
                    size_gb=round(size_bytes / (1024 ** 3), 2) if size_bytes else 0.0,
                    seeders=seeders,
                    leechers=leechers,
                    magnet_url=_build_magnet(info_hash, title),
                    info_hash=info_hash,
                    parsed=parse_release_title(title),
                )
            )
        return out

    async def _query_eztv(
        self, client: httpx.AsyncClient, imdb_id: str, season: int, episode: int
    ) -> list[TorrentCandidate]:
        numeric_imdb = imdb_id.lower().replace("tt", "").strip()
        if not numeric_imdb.isdigit():
            return []

        out: list[TorrentCandidate] = []
        for page in (1, 2):
            resp = await client.get(
                self.endpoints["eztv"],
                params={"imdb_id": numeric_imdb, "limit": 100, "page": page},
            )
            if resp.status_code != 200:
                break
            data = resp.json() or {}
            torrents = data.get("torrents") or []
            if not torrents:
                break
            for t in torrents:
                try:
                    t_season = int(t.get("season") or 0)
                    t_ep = int(t.get("episode") or 0)
                except ValueError:
                    continue
                if t_season != season or t_ep != episode:
                    continue
                title = str(t.get("title") or t.get("filename") or "").strip()
                if not title:
                    continue
                size_bytes = int(t.get("size_bytes") or 0)
                info_hash = (t.get("hash") or "").strip() or None
                magnet = t.get("magnet_url") or (_build_magnet(info_hash, title) if info_hash else None)
                if not magnet:
                    continue
                seeders = int(t.get("seeds") or 0)
                leechers = int(t.get("peers") or 0)
                cid = hashlib.sha1(f"{info_hash or title}:{size_bytes}".encode()).hexdigest()[:12]
                out.append(
                    TorrentCandidate(
                        id=cid,
                        title=title,
                        indexer="EZTV",
                        size_bytes=size_bytes,
                        size_gb=round(size_bytes / (1024 ** 3), 2) if size_bytes else 0.0,
                        seeders=seeders,
                        leechers=leechers,
                        magnet_url=magnet,
                        info_hash=info_hash,
                        parsed=parse_release_title(title),
                    )
                )
            if len(torrents) < 100:
                break
        return out

    async def _search_prowlarr(self, query: str) -> list[TorrentCandidate]:
        if not self.settings.api_key.strip():
            raise ValueError("API Key do Prowlarr não configurada")

        async with httpx.AsyncClient(timeout=self.settings.timeout_seconds, follow_redirects=True) as client:
            resp = await client.get(
                f"{self.base_url}/api/v1/search",
                headers={"X-Api-Key": self.settings.api_key.strip()},
                params={
                    "query": query,
                    "type": "tvsearch",
                    "categories": [5000, 5040, 5045],
                },
            )
            resp.raise_for_status()
            items = resp.json() or []

        candidates: list[TorrentCandidate] = []
        for item in items:
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            size_bytes = int(item.get("size") or 0)
            info_hash = item.get("infoHash")
            magnet = item.get("magnetUrl") or (_build_magnet(info_hash, title) if info_hash else None)
            cid = hashlib.sha1(f"{info_hash or title}:{size_bytes}".encode()).hexdigest()[:12]
            candidates.append(
                TorrentCandidate(
                    id=cid,
                    title=title,
                    indexer=str(item.get("indexer") or "Prowlarr"),
                    size_bytes=size_bytes,
                    size_gb=round(size_bytes / (1024 ** 3), 2) if size_bytes else 0.0,
                    seeders=int(item.get("seeders") or 0),
                    leechers=int(item.get("leechers") or 0),
                    download_url=item.get("downloadUrl"),
                    magnet_url=magnet,
                    info_hash=info_hash,
                    publish_date=item.get("publishDate"),
                    parsed=parse_release_title(title),
                )
            )
        return candidates

    async def _search_jackett(
        self,
        query: str,
        season: int,
        episode: int,
        imdb_id: Optional[str] = None,
        tvdb_id: Optional[str] = None,
    ) -> list[TorrentCandidate]:
        if not self.settings.api_key.strip():
            raise ValueError("API Key do Jackett não configurada")

        idx = self.settings.jackett_indexer.strip() or "all"
        params: dict[str, str] = {
            "apikey": self.settings.api_key.strip(),
            "t": "tvsearch",
            "q": query,
            "cat": "5000,5040,5045",
        }
        if tvdb_id:
            params["tvdbid"] = tvdb_id
        elif imdb_id:
            params["imdbid"] = imdb_id

        async with httpx.AsyncClient(timeout=self.settings.timeout_seconds, follow_redirects=True) as client:
            resp = await client.get(
                f"{self.base_url}/api/v2.0/indexers/{idx}/results/torznab/api",
                params=params,
            )
            resp.raise_for_status()
            xml_text = resp.text

        return self._parse_torznab_xml(xml_text)

    @staticmethod
    def _parse_torznab_xml(xml_text: str) -> list[TorrentCandidate]:
        candidates: list[TorrentCandidate] = []
        root = ET.fromstring(xml_text)
        for item in root.findall(".//item"):
            title = (item.findtext("title") or "").strip()
            if not title:
                continue
            indexer_el = item.find("jackettindexer")
            indexer = indexer_el.text.strip() if indexer_el is not None and indexer_el.text else "Jackett"
            link = (item.findtext("link") or "").strip() or None
            pub_date = (item.findtext("pubDate") or "").strip() or None
            size_text = item.findtext("size")
            size_bytes = int(size_text) if size_text and size_text.isdigit() else 0

            enclosure = item.find("enclosure")
            download_url = link
            if enclosure is not None:
                enc_url = enclosure.attrib.get("url")
                if enc_url:
                    download_url = enc_url
                if not size_bytes and enclosure.attrib.get("length", "").isdigit():
                    size_bytes = int(enclosure.attrib["length"])

            attrs: dict[str, str] = {}
            for child in item:
                if child.tag.endswith("attr"):
                    name = child.attrib.get("name")
                    val = child.attrib.get("value")
                    if name and val is not None:
                        attrs[name.lower()] = val

            seeders = int(attrs.get("seeders", 0) or 0)
            peers = int(attrs.get("peers", 0) or 0)
            leechers = max(0, peers - seeders)
            magnet_url = attrs.get("magneturl")
            if download_url and download_url.startswith("magnet:"):
                magnet_url = download_url
                download_url = None
            info_hash = attrs.get("infohash")
            if not magnet_url and info_hash:
                magnet_url = _build_magnet(info_hash, title)
            if not size_bytes and attrs.get("size", "").isdigit():
                size_bytes = int(attrs["size"])

            cid = hashlib.sha1(f"{info_hash or title}:{size_bytes}".encode()).hexdigest()[:12]
            candidates.append(
                TorrentCandidate(
                    id=cid,
                    title=title,
                    indexer=indexer,
                    size_bytes=size_bytes,
                    size_gb=round(size_bytes / (1024 ** 3), 2) if size_bytes else 0.0,
                    seeders=seeders,
                    leechers=leechers,
                    download_url=download_url,
                    magnet_url=magnet_url,
                    info_hash=info_hash,
                    publish_date=pub_date,
                    parsed=parse_release_title(title),
                )
            )
        return candidates
