from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
from typing import Any, AsyncIterator, Optional
import httpx

from backend.config import IndexerSettings, QBittorrentSettings
from backend.models import ConnectionTestResult
from backend.trackers import build_magnet_from_hash

VIDEO_EXTS = {".mkv", ".mp4", ".m4v", ".avi", ".ts", ".mov"}
DANGEROUS_EXTS = {
    ".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse",
    ".scr", ".pif", ".com", ".lnk", ".hta", ".dll", ".sys", ".reg", ".inf",
    ".iso", ".img", ".vhd", ".vhdx", ".zip", ".rar", ".7z", ".tar", ".gz",
    ".jar", ".apk", ".sh", ".url", ".scf", ".wsf", ".wsh", ".cpl", ".msc",
}
_WIN_RESERVED_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
_JUNK_VIDEO_RE = re.compile(
    r"(?:^|[/\\\s._\-\(\[])(?:sample|trailer|featurette|extras?|bonus|behind[\s._-]?the[\s._-]?scenes|deleted[\s._-]?scenes?)(?:$|[/\\\s._\-\)\]])",
    re.IGNORECASE,
)


def is_safe_torrent_relative_path(rel_path: str) -> bool:
    """Reject path traversal ('..'), absolute paths, drive letters, NUL bytes, and Windows device names."""
    if not rel_path or "\x00" in rel_path:
        return False
    norm = rel_path.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return False
    parts = [p for p in norm.split("/") if p]
    if not parts:
        return False
    for part in parts:
        if part in (".", ".."):
            return False
        stem = part.split(".", 1)[0].strip().lower()
        if stem in _WIN_RESERVED_NAMES:
            return False
    return True


def is_valid_qbittorrent_executable(path_str: str) -> bool:
    """
    Validate that a configured executable path points strictly to a local qBittorrent binary/app
    (`qbittorrent.exe` on Windows, `qbittorrent.app` or `qbittorrent` on macOS/Linux).
    Blocks arbitrary executables (cmd.exe, powershell.exe, /bin/sh), UNC network shares, and symlinks.
    """
    raw = (path_str or "").strip()
    if not raw or "\x00" in raw:
        return False
    # Block UNC / remote SMB paths (\\server\share\...)
    if raw.startswith("\\\\") or raw.startswith("//"):
        return False
    try:
        p = Path(raw)
        if not p.is_absolute() or p.is_symlink():
            return False
        name_lower = p.name.lower()
        if name_lower == "qbittorrent.exe":
            return p.is_file()
        if name_lower == "qbittorrent.app" and p.is_dir():
            inner = p / "Contents" / "MacOS" / "qbittorrent"
            return inner.is_file() and not inner.is_symlink()
        if name_lower == "qbittorrent":
            return p.is_file()
        return False
    except Exception:
        return False


def _resolve_qbittorrent_launch_target(path_str: str) -> str:
    p = Path(path_str)
    if p.name.lower() == "qbittorrent.app" and p.is_dir():
        inner = p / "Contents" / "MacOS" / "qbittorrent"
        if inner.is_file():
            return str(inner.resolve())
    return str(p.resolve())


def find_qbittorrent_executable(configured_path: str = "") -> Optional[str]:
    """Locate qBittorrent on Windows, macOS, or Linux."""
    if configured_path and is_valid_qbittorrent_executable(configured_path):
        return _resolve_qbittorrent_launch_target(configured_path)

    if sys.platform == "darwin":
        mac_candidates = [
            Path("/Applications/qbittorrent.app/Contents/MacOS/qbittorrent"),
            Path("/Applications/qBittorrent.app/Contents/MacOS/qbittorrent"),
            Path.home() / "Applications" / "qbittorrent.app" / "Contents" / "MacOS" / "qbittorrent",
            Path.home() / "Applications" / "qBittorrent.app" / "Contents" / "MacOS" / "qbittorrent",
            Path("/opt/homebrew/bin/qbittorrent"),
            Path("/usr/local/bin/qbittorrent"),
        ]
        for p in mac_candidates:
            if p.is_file():
                return str(p)
        in_path = shutil.which("qbittorrent")
        return in_path if in_path else None

    if os.name != "nt":
        return shutil.which("qbittorrent")

    candidates = [
        r"C:\Program Files\qBittorrent\qbittorrent.exe",
        r"C:\Program Files (x86)\qBittorrent\qbittorrent.exe",
        str(Path(os.environ.get("LOCALAPPDATA", "")) / "qBittorrent" / "qbittorrent.exe"),
    ]
    for p in candidates:
        if p and Path(p).exists():
            return p

    try:
        import winreg

        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(
                    root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\qbittorrent.exe"
                ) as key:
                    val, _ = winreg.QueryValueEx(key, None)
                    if val and Path(val).exists():
                        return str(val)
            except OSError:
                continue
    except Exception:
        pass
    return None


def select_primary_video_indices(
    files: list[dict],
    media_type: str = "show",
    season: Optional[int] = None,
    episode: Optional[int] = None,
) -> tuple[list[int], list[int], list[str], list[str]]:
    """
    Inspect the file list inside a torrent and select ONLY the primary video file
    for the target movie or episode. Rejects .txt, .nfo, .jpg, .exe, samples, trailers,
    and other unnecessary files.
    Returns (keep_indices, skip_indices, kept_names, skipped_names).
    """
    if not files:
        return [], [], [], []

    all_entries: list[tuple[int, str, int]] = []
    for pos, f in enumerate(files):
        idx = int(f.get("index") if f.get("index") is not None else pos)
        name = str(f.get("name") or "")
        size = int(f.get("size") or 0)
        all_entries.append((idx, name, size))

    # Strict security allowlist: ONLY real video extensions inside safe relative paths!
    # NEVER fall back to downloading .exe, .lnk, .scr, .iso, .zip, or path-traversal entries.
    video_entries = [
        e
        for e in all_entries
        if is_safe_torrent_relative_path(e[1])
        and Path(e[1]).suffix.lower() in VIDEO_EXTS
        and Path(e[1]).suffix.lower() not in DANGEROUS_EXTS
    ]
    if not video_entries:
        skip_idx = [e[0] for e in all_entries]
        return [], skip_idx, [], [e[1] for e in all_entries]

    # Exclude sample / trailer / bonus / extras videos (unless they're the only video)
    non_junk = [e for e in video_entries if not _JUNK_VIDEO_RE.search(e[1])]
    pool = non_junk if non_junk else video_entries

    chosen: Optional[tuple[int, str, int]] = None
    if media_type == "show" and season is not None and episode is not None:
        ep_pat = re.compile(
            rf"(?:^|[\s._\-\[\(/\\])(?:S0*{season}E0*{episode}(?![0-9])|0*{season}x0*{episode}(?![0-9]))",
            re.IGNORECASE,
        )
        matching = [e for e in pool if ep_pat.search(e[1])]
        if matching:
            chosen = max(matching, key=lambda e: e[2])

    if chosen is None:
        chosen = max(pool, key=lambda e: e[2])

    keep_idx = [chosen[0]]
    kept_names = [chosen[1]]
    skip_idx = [e[0] for e in all_entries if e[0] != chosen[0]]
    skipped_names = [e[1] for e in all_entries if e[0] != chosen[0]]
    return keep_idx, skip_idx, kept_names, skipped_names


class QBittorrentClient:
    """Async qBittorrent WebUI API v2 client with auto-launch, magnet-only & file filtering."""

    def __init__(self, settings: QBittorrentSettings):
        self.settings = settings
        self.base_url = settings.url.rstrip("/")

    async def is_reachable(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                r = await client.get(f"{self.base_url}/api/v2/app/version")
                return r.status_code in (200, 401, 403)
        except Exception:
            return False

    async def ensure_running(self, wait_seconds: float = 22.0) -> bool:
        """
        Check if qBittorrent WebUI is running; if closed and auto_launch is enabled,
        start qbittorrent.exe automatically and wait until WebUI becomes reachable.
        """
        if await self.is_reachable():
            return True

        if not self.settings.auto_launch:
            raise ConnectionError(
                "qBittorrent não está aberto (e a abertura automática está desativada)."
            )

        exe = find_qbittorrent_executable(self.settings.executable_path)
        if not exe:
            app_hint = "qBittorrent.app" if sys.platform == "darwin" else "qbittorrent.exe"
            raise FileNotFoundError(
                f"qBittorrent não está rodando e '{app_hint}' não foi encontrado automaticamente. "
                "Informe o caminho do executável em Configurações."
            )

        popen_kwargs: dict[str, Any] = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = (
                getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            )
        else:
            popen_kwargs["start_new_session"] = True
        subprocess.Popen([exe], **popen_kwargs)

        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            await asyncio.sleep(1.0)
            if await self.is_reachable():
                # Give WebUI a brief moment to finish initializing plugins/auth
                await asyncio.sleep(0.8)
                return True

        raise TimeoutError(
            f"qBittorrent foi iniciado ({exe}), mas a WebUI em {self.base_url} não respondeu em {int(wait_seconds)}s."
        )

    @asynccontextmanager
    async def _session(self, auto_launch: bool = True) -> AsyncIterator[httpx.AsyncClient]:
        if auto_launch and self.settings.engine != "embedded":
            await self.ensure_running()
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            if self.settings.username or self.settings.password:
                resp = await client.post(
                    f"{self.base_url}/api/v2/auth/login",
                    data={
                        "username": self.settings.username,
                        "password": self.settings.password,
                    },
                )
                if resp.status_code == 403:
                    raise PermissionError("IP temporariamente bloqueado no qBittorrent (403)")
                if resp.text.strip().lower() == "fails.":
                    raise PermissionError("Usuário ou senha inválidos no qBittorrent WebUI")
            yield client

    async def test_connection(self) -> ConnectionTestResult:
        try:
            async with self._session(auto_launch=self.settings.auto_launch) as client:
                ver_resp = await client.get(f"{self.base_url}/api/v2/app/version")
                ver_resp.raise_for_status()
                version = ver_resp.text.strip()
                exe = find_qbittorrent_executable(self.settings.executable_path)
                return ConnectionTestResult(
                    service="qbittorrent",
                    ok=True,
                    message=f"Conectado ao qBittorrent {version}.",
                    details={"version": version, "executable": exe},
                )
        except Exception as exc:
            return ConnectionTestResult(
                service="qbittorrent",
                ok=False,
                message=f"Falha ao conectar ao qBittorrent: {exc}. Verifique se a WebUI está ativada em Ferramentas > Opções > Interface Web.",
            )

    async def resolve_magnet_url(
        self,
        magnet_url: Optional[str],
        download_url: Optional[str],
        info_hash: Optional[str],
        title: str,
        indexer_cfg: Optional[IndexerSettings] = None,
    ) -> Optional[str]:
        """Resolve a pure magnet:? link without ever saving a .torrent file to disk."""
        if magnet_url and magnet_url.strip().startswith("magnet:"):
            return magnet_url.strip()
        if download_url and download_url.strip().startswith("magnet:"):
            return download_url.strip()
        if info_hash and len(info_hash.strip()) >= 32:
            return build_magnet_from_hash(info_hash.strip(), title)

        # Follow single HTTP redirect in memory (e.g. Prowlarr/Jackett redirect -> magnet:)
        if download_url and download_url.startswith(("http://", "https://")):
            headers = {}
            if indexer_cfg and indexer_cfg.provider == "prowlarr" and indexer_cfg.api_key:
                headers["X-Api-Key"] = indexer_cfg.api_key.strip()
            try:
                async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as dl_client:
                    r = await dl_client.get(download_url, headers=headers)
                    loc = r.headers.get("location", "")
                    if loc.startswith("magnet:"):
                        return loc
            except Exception:
                pass
        return None

    async def _start_torrent(self, client: httpx.AsyncClient, torrent_hash: str) -> None:
        """Start/resume a stopped torrent (supports both qBittorrent v5 'start' and v4 'resume')."""
        resp = await client.post(
            f"{self.base_url}/api/v2/torrents/start",
            data={"hashes": torrent_hash},
        )
        if resp.status_code == 404:
            resp = await client.post(
                f"{self.base_url}/api/v2/torrents/resume",
                data={"hashes": torrent_hash},
            )
        resp.raise_for_status()

    async def pause_torrent(self, torrent_hash: str) -> None:
        """Pause/stop a torrent in qBittorrent (supports v5 'stop' and v4 'pause')."""
        if not await self.is_reachable():
            return
        async with self._session(auto_launch=False) as client:
            resp = await client.post(
                f"{self.base_url}/api/v2/torrents/stop",
                data={"hashes": torrent_hash},
            )
            if resp.status_code == 404:
                await client.post(
                    f"{self.base_url}/api/v2/torrents/pause",
                    data={"hashes": torrent_hash},
                )

    async def resume_torrent(self, torrent_hash: str) -> None:
        """Resume a paused torrent in qBittorrent."""
        async with self._session(auto_launch=self.settings.auto_launch) as client:
            await self._start_torrent(client, torrent_hash)

    async def apply_priority_allocations(self, allocations: list[dict[str, Any]]) -> None:
        """Apply queue priority (topPrio) and download speed caps in qBittorrent WebUI."""
        if not allocations or not await self.is_reachable():
            return
        ordered = sorted(allocations, key=lambda a: int(a.get("queue_rank", 999)))
        try:
            async with self._session(auto_launch=False) as client:
                # Put in topPrio in reverse rank order so rank 1 ends up at the very top
                for alloc in reversed(ordered):
                    h = str(alloc.get("gid") or "").strip()
                    if h:
                        await client.post(
                            f"{self.base_url}/api/v2/torrents/topPrio",
                            data={"hashes": h},
                        )
                for alloc in ordered:
                    h = str(alloc.get("gid") or "").strip()
                    if not h:
                        continue
                    limit_bps = int(alloc.get("download_limit_bps", 0))
                    await client.post(
                        f"{self.base_url}/api/v2/torrents/setDownloadLimit",
                        data={"hashes": h, "limit": str(limit_bps if limit_bps > 0 else 0)},
                    )
        except Exception:
            pass

    async def filter_and_start_torrent(
        self,
        torrent_hash: str,
        media_type: str = "show",
        season: Optional[int] = None,
        episode: Optional[int] = None,
    ) -> dict[str, Any]:
        """
        Inspect files inside an added torrent, disable all non-video / unnecessary files
        (priority=0), keep ONLY the primary movie/episode video file (priority=1), and start download.
        """
        async with self._session() as client:
            f_resp = await client.get(
                f"{self.base_url}/api/v2/torrents/files",
                params={"hash": torrent_hash},
            )
            f_resp.raise_for_status()
            files = f_resp.json() or []
            if not files:
                return {"ready": False, "kept_names": [], "skipped_names": []}

            keep_idx, skip_idx, kept_names, skipped_names = select_primary_video_indices(
                files=files,
                media_type=media_type,
                season=season,
                episode=episode,
            )
            if not keep_idx:
                await client.post(
                    f"{self.base_url}/api/v2/torrents/delete",
                    data={"hashes": torrent_hash, "deleteFiles": "true"},
                )
                raise ValueError(
                    "Torrent bloqueado por segurança: nenhum arquivo de vídeo legítimo encontrado (possível arquivo malicioso)."
                )

            if skip_idx:
                await client.post(
                    f"{self.base_url}/api/v2/torrents/filePrio",
                    data={
                        "hash": torrent_hash,
                        "id": "|".join(str(i) for i in skip_idx),
                        "priority": "0",  # Do not download
                    },
                )
            if keep_idx:
                await client.post(
                    f"{self.base_url}/api/v2/torrents/filePrio",
                    data={
                        "hash": torrent_hash,
                        "id": "|".join(str(i) for i in keep_idx),
                        "priority": "1",  # Normal priority
                    },
                )

            await self._start_torrent(client, torrent_hash)
            return {
                "ready": True,
                "kept_names": kept_names,
                "skipped_names": skipped_names,
            }

    async def add_torrent(
        self,
        save_path: str,
        tag: str,
        title: str = "",
        magnet_url: Optional[str] = None,
        download_url: Optional[str] = None,
        info_hash: Optional[str] = None,
        media_type: str = "show",
        season: Optional[int] = None,
        episode: Optional[int] = None,
        indexer_cfg: Optional[IndexerSettings] = None,
        metadata_wait_seconds: float = 18.0,
    ) -> dict[str, Any]:
        """
        1) Auto-launches qBittorrent if closed.
        2) Uses pure magnet link (no .torrent files saved on disk).
        3) Uses stopCondition=MetadataReceived so qBittorrent fetches ONLY file metadata first.
        4) Filters out .txt / .nfo / sample / junk files (priority=0), selects ONLY the target video file, and starts download!
        """
        resolved_magnet = await self.resolve_magnet_url(
            magnet_url=magnet_url,
            download_url=download_url,
            info_hash=info_hash,
            title=title,
            indexer_cfg=indexer_cfg,
        )

        if self.settings.magnet_only and not resolved_magnet:
            raise ValueError(
                "Candidato sem link magnético (ou infoHash). Somente links magnéticos são permitidos."
            )

        target_url = resolved_magnet or download_url
        if not target_url:
            raise ValueError("Candidato sem link magnético disponível.")

        async with self._session() as client:
            form_data: dict[str, str] = {
                "urls": target_url,
                "savepath": save_path,
                "category": self.settings.category,
                "tags": tag,
                "autoTMM": "false",
            }
            if self.settings.video_only_filter:
                # Pause automatically right after magnet metadata arrives so zero junk files are downloaded
                form_data["stopCondition"] = "MetadataReceived"

            resp = await client.post(
                f"{self.base_url}/api/v2/torrents/add",
                data=form_data,
            )
            resp.raise_for_status()
            if "fails" in resp.text.lower():
                raise RuntimeError(f"qBittorrent recusou o link magnético: {resp.text}")

            # Wait briefly to discover torrent hash & file metadata, then filter video-only and start!
            found_hash = info_hash.lower() if info_hash else None
            if not self.settings.video_only_filter:
                return {
                    "magnet_url": resolved_magnet,
                    "torrent_hash": found_hash,
                    "files_filtered": True,
                    "selected_video_name": None,
                    "skipped_files_count": 0,
                }

            deadline = time.monotonic() + metadata_wait_seconds
            while time.monotonic() < deadline:
                await asyncio.sleep(1.0)
                info_resp = await client.get(
                    f"{self.base_url}/api/v2/torrents/info",
                    params={"tag": tag},
                )
                torrents = info_resp.json() if info_resp.status_code == 200 else []
                if not torrents and found_hash:
                    h_resp = await client.get(
                        f"{self.base_url}/api/v2/torrents/info",
                        params={"hashes": found_hash},
                    )
                    torrents = h_resp.json() if h_resp.status_code == 200 else []

                if not torrents:
                    continue
                t = torrents[0]
                found_hash = str(t.get("hash") or found_hash or "")
                if not found_hash:
                    continue

                f_resp = await client.get(
                    f"{self.base_url}/api/v2/torrents/files",
                    params={"hash": found_hash},
                )
                files = f_resp.json() if f_resp.status_code == 200 else []
                if files:
                    keep_idx, skip_idx, kept_names, skipped_names = select_primary_video_indices(
                        files=files,
                        media_type=media_type,
                        season=season,
                        episode=episode,
                    )
                    if not keep_idx:
                        await client.post(
                            f"{self.base_url}/api/v2/torrents/delete",
                            data={"hashes": found_hash, "deleteFiles": "true"},
                        )
                        raise ValueError(
                            "Torrent bloqueado por segurança: nenhum arquivo de vídeo legítimo encontrado (possível arquivo malicioso)."
                        )
                    if skip_idx:
                        await client.post(
                            f"{self.base_url}/api/v2/torrents/filePrio",
                            data={
                                "hash": found_hash,
                                "id": "|".join(str(i) for i in skip_idx),
                                "priority": "0",
                            },
                        )
                    if keep_idx:
                        await client.post(
                            f"{self.base_url}/api/v2/torrents/filePrio",
                            data={
                                "hash": found_hash,
                                "id": "|".join(str(i) for i in keep_idx),
                                "priority": "1",
                            },
                        )
                    await self._start_torrent(client, found_hash)
                    return {
                        "magnet_url": resolved_magnet,
                        "torrent_hash": found_hash,
                        "files_filtered": True,
                        "selected_video_name": kept_names[0] if kept_names else None,
                        "skipped_files_count": len(skipped_names),
                        "skipped_names": skipped_names,
                    }

            # Metadata still downloading via DHT; background monitor will filter & start as soon as it arrives
            return {
                "magnet_url": resolved_magnet,
                "torrent_hash": found_hash,
                "files_filtered": False,
                "selected_video_name": None,
                "skipped_files_count": 0,
            }

    async def get_torrents_by_tag(self, tag: str) -> list[dict]:
        async with self._session() as client:
            resp = await client.get(
                f"{self.base_url}/api/v2/torrents/info",
                params={"tag": tag},
            )
            resp.raise_for_status()
            return resp.json() or []

    async def get_torrent_by_hash(self, torrent_hash: str) -> Optional[dict]:
        async with self._session() as client:
            resp = await client.get(
                f"{self.base_url}/api/v2/torrents/info",
                params={"hashes": torrent_hash},
            )
            resp.raise_for_status()
            items = resp.json() or []
            return items[0] if items else None

    async def get_torrent_files(self, torrent_hash: str) -> list[dict]:
        async with self._session() as client:
            resp = await client.get(
                f"{self.base_url}/api/v2/torrents/files",
                params={"hash": torrent_hash},
            )
            resp.raise_for_status()
            return resp.json() or []

    async def get_search_plugins(self, allow_auto_launch: bool = False) -> list[dict]:
        can_launch = allow_auto_launch and self.settings.engine != "embedded"
        if not can_launch and not await self.is_reachable():
            return []
        async with self._session(auto_launch=can_launch) as client:
            resp = await client.get(f"{self.base_url}/api/v2/search/plugins")
            resp.raise_for_status()
            return resp.json() or []

    async def search_via_plugins(
        self,
        pattern: str,
        category: str = "all",
        max_wait_seconds: float = 14.0,
        allow_auto_launch: bool = False,
    ) -> list[dict]:
        """Run a live search using enabled qBittorrent search plugins (never auto-launches when embedded engine is active)."""
        can_launch = allow_auto_launch and self.settings.engine != "embedded"
        if not can_launch and not await self.is_reachable():
            return []
        async with self._session(auto_launch=can_launch) as client:
            start_resp = await client.post(
                f"{self.base_url}/api/v2/search/start",
                data={
                    "pattern": pattern,
                    "plugins": "enabled",
                    "category": category,
                },
            )
            start_resp.raise_for_status()
            search_id = (start_resp.json() or {}).get("id")
            if search_id is None:
                return []

            try:
                deadline = time.monotonic() + max_wait_seconds
                while time.monotonic() < deadline:
                    await asyncio.sleep(0.8)
                    st_resp = await client.get(
                        f"{self.base_url}/api/v2/search/status",
                        params={"id": search_id},
                    )
                    if st_resp.status_code != 200:
                        break
                    statuses = st_resp.json() or []
                    if statuses and str(statuses[0].get("status", "")).lower() == "stopped":
                        break

                res_resp = await client.get(
                    f"{self.base_url}/api/v2/search/results",
                    params={"id": search_id, "limit": 200},
                )
                res_resp.raise_for_status()
                return (res_resp.json() or {}).get("results", []) or []
            finally:
                try:
                    await client.post(
                        f"{self.base_url}/api/v2/search/stop",
                        data={"id": search_id},
                    )
                except Exception:
                    pass
                try:
                    await client.post(
                        f"{self.base_url}/api/v2/search/delete",
                        data={"id": search_id},
                    )
                except Exception:
                    pass
