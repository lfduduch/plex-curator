from __future__ import annotations

import asyncio
import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Optional

from backend.config import get_app_data_dir
from backend.models import ConnectionTestResult
from backend.qbittorrent_client import is_safe_torrent_relative_path, select_primary_video_indices
from backend.trackers import build_magnet_from_hash, enrich_magnet_with_trackers, load_fast_trackers

try:
    import libtorrent as lt
except ImportError:  # pragma: no cover - fallback only on environments without libtorrent wheel
    lt = None  # type: ignore[assignment]


_DHT_BOOTSTRAP_NODES = (
    "router.bittorrent.com:6881,"
    "router.utorrent.com:6881,"
    "dht.transmissionbt.com:6881,"
    "dht.aelitis.com:6881"
)


def is_libtorrent_available() -> bool:
    return lt is not None


def build_libtorrent_settings(
    vpn_ipv4: Optional[str] = None,
    require_vpn: bool = True,
) -> dict[str, Any]:
    """
    Build qBittorrent-grade high-speed + security-hardened libtorrent-rasterbar session settings:
    - Socket-level VPN binding (listen_interfaces bound strictly to VPN IPv4 when require_vpn=True;
      locked to 127.0.0.1 if VPN is required but disconnected -> zero IP leak!)
    - Full TCP + uTP (UDP hole-punching behind VPNs without port forwarding)
    - Multi-threaded AIO disk & SHA-1 hashing threads (zero HDD stalls)
    - SSRF mitigation, HTTPS tracker validation, UPnP/NAT-PMP disabled, single connection per IP
    """
    if require_vpn:
        listen_iface = f"{vpn_ipv4}:0" if vpn_ipv4 else "127.0.0.1:0"
        enable_lsd = False  # Never broadcast on local LAN when VPN protection is enabled
    else:
        listen_iface = "0.0.0.0:0"
        enable_lsd = True

    settings: dict[str, Any] = {
        "listen_interfaces": listen_iface,
        "enable_dht": True,
        "dht_bootstrap_nodes": _DHT_BOOTSTRAP_NODES,
        "enable_lsd": enable_lsd,
        # Security: disable UPnP/NAT-PMP router control & enable built-in SSRF + HTTPS tracker validation
        "enable_upnp": False,
        "enable_natpmp": False,
        "ssrf_mitigation": True,
        "validate_https_trackers": True,
        "allow_multiple_connections_per_ip": False,
        # Full BitTorrent transport: TCP + uTP (massive speedup over aria2c behind VPN NAT!)
        "enable_incoming_tcp": True,
        "enable_outgoing_tcp": True,
        "enable_incoming_utp": True,
        "enable_outgoing_utp": True,
        "mixed_mode_algorithm": 0,  # prefer_tcp for peak throughput while keeping all uTP peers active
        # Multi-threaded disk I/O + SHA-1 verification + deep request pipelining (qBittorrent parity)
        "aio_threads": 4,
        "hashing_threads": 2,
        "checking_mem_usage": 64,
        "connections_limit": 300,
        "active_downloads": 6,
        "active_seeds": 0,
        "active_limit": 12,
        "max_out_request_queue": 500,
        "max_allowed_in_request_queue": 250,
        "unchoke_slots_limit": 12,
        "stop_tracker_timeout": 2,
    }
    if lt is not None:
        settings["alert_mask"] = (
            lt.alert_category.storage | lt.alert_category.status | lt.alert_category.error
        )
    return settings


def _handle_info_hash_hex(handle: Any) -> str:
    try:
        ih = handle.info_hash()
        return str(ih).lower().strip()
    except Exception:
        return ""


class LibtorrentEmbeddedEngine:
    """
    Flagship invisible embedded BitTorrent engine powered by `libtorrent-rasterbar` (C++),
    the exact same core engine that powers qBittorrent:
    - In-process (ZERO local RPC port -> eliminates DNS rebinding / local RPC takeover)
    - Full TCP + uTP, multi-threaded disk/hash I/O, native NTFS sparse storage
    - Socket-level VPN interface binding (zero IP leak if VPN drops)
    - Strict video-only allowlist via `default_dont_download` (0 bytes of .exe/.lnk/.txt ever written!)
    - `.parts` boundary isolation (unselected files are never even created on disk)
    - Atomic `.fastresume` persistence for instant <1s recovery across PC reboots
    """

    def __init__(self) -> None:
        self.engine_backend: str = "libtorrent"
        self._lock = threading.RLock()
        self._session: Any = None
        self._handles: dict[str, Any] = {}
        self._meta: dict[str, dict[str, Any]] = {}
        self._bound_state: Optional[tuple[Optional[str], bool]] = None
        self._last_resume_save: float = 0.0

    @property
    def _resume_dir(self) -> Path:
        d = get_app_data_dir() / "lt_resume"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _resume_file(self, info_hash: str) -> Path:
        return self._resume_dir / f"{info_hash.lower()}.fastresume"

    def _meta_file(self, info_hash: str) -> Path:
        return self._resume_dir / f"{info_hash.lower()}.meta.json"

    def _persist_meta(self, info_hash: str) -> None:
        info = self._meta.get(info_hash.lower())
        if not info:
            return
        try:
            tmp = self._meta_file(info_hash).with_suffix(".meta.tmp")
            tmp.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._meta_file(info_hash))
        except Exception:
            pass

    def _cleanup_resume_files(self, info_hash: str) -> None:
        for p in (self._resume_file(info_hash), self._meta_file(info_hash)):
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass

    def _cleanup_parts_files(self, staging_dir: Optional[str], info_hash: str) -> None:
        if not staging_dir:
            return
        try:
            root = Path(staging_dir)
            if not root.exists():
                return
            for p in root.glob(f".{info_hash.lower()}*.parts"):
                p.unlink(missing_ok=True)
        except Exception:
            pass

    def _drain_resume_alerts(self, wait_seconds: float = 0.0) -> int:
        if self._session is None or lt is None:
            return 0
        saved = 0
        deadline = time.monotonic() + max(0.0, wait_seconds)
        while True:
            alerts = self._session.pop_alerts()
            for a in alerts:
                if isinstance(a, lt.save_resume_data_alert):
                    try:
                        ih = _handle_info_hash_hex(a.handle)
                        if ih:
                            buf = lt.write_resume_data_buf(a.params)
                            target = self._resume_file(ih)
                            tmp = target.with_suffix(".tmp")
                            tmp.write_bytes(buf)
                            os.replace(tmp, target)
                            saved += 1
                    except Exception:
                        pass
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        return saved

    def _load_saved_resume_handles(self, start_paused: bool) -> None:
        if self._session is None or lt is None:
            return
        for rf in self._resume_dir.glob("*.fastresume"):
            ih = rf.stem.lower()
            if ih in self._handles:
                continue
            try:
                atp = lt.read_resume_data(rf.read_bytes())
                atp.storage_mode = lt.storage_mode_t.storage_mode_sparse
                atp.flags &= ~lt.torrent_flags.auto_managed
                if start_paused:
                    atp.flags |= lt.torrent_flags.paused
                else:
                    atp.flags &= ~lt.torrent_flags.paused
                handle = self._session.add_torrent(atp)
                real_ih = _handle_info_hash_hex(handle) or ih
                self._handles[real_ih] = handle
                mf = self._meta_file(real_ih)
                if mf.exists():
                    try:
                        self._meta[real_ih] = json.loads(mf.read_text(encoding="utf-8"))
                    except Exception:
                        self._meta[real_ih] = {"save_path": str(atp.save_path), "filtered": True}
                else:
                    self._meta[real_ih] = {"save_path": str(atp.save_path), "filtered": True}
            except Exception:
                # Corrupt fastresume file -> remove so orchestrator can cleanly requeue from magnet
                try:
                    rf.unlink(missing_ok=True)
                except Exception:
                    pass

    def _ensure_session_sync(
        self,
        start_paused: bool = False,
        vpn_ipv4: Optional[str] = None,
        require_vpn: bool = True,
    ) -> str:
        if lt is None:
            raise RuntimeError("Biblioteca libtorrent não está instalada neste ambiente Python.")
        with self._lock:
            if self._session is None:
                settings = build_libtorrent_settings(vpn_ipv4=vpn_ipv4, require_vpn=require_vpn)
                self._session = lt.session(settings)
                self._bound_state = (vpn_ipv4, require_vpn)
                self._load_saved_resume_handles(start_paused=start_paused)
            else:
                self.apply_vpn_binding(vpn_ipv4=vpn_ipv4, require_vpn=require_vpn)
            return str(lt.__version__)

    def apply_vpn_binding(self, vpn_ipv4: Optional[str], require_vpn: bool) -> None:
        """Dynamically bind libtorrent's sockets to the VPN IPv4 (or loopback when VPN is down)."""
        with self._lock:
            if self._session is None:
                return
            desired = (vpn_ipv4 if require_vpn else None, bool(require_vpn))
            if self._bound_state == desired:
                return
            if require_vpn:
                listen_iface = f"{vpn_ipv4}:0" if vpn_ipv4 else "127.0.0.1:0"
                enable_lsd = False
            else:
                listen_iface = "0.0.0.0:0"
                enable_lsd = True
            try:
                self._session.apply_settings(
                    {
                        "listen_interfaces": listen_iface,
                        "enable_lsd": enable_lsd,
                    }
                )
                self._bound_state = desired
            except Exception:
                pass

    async def ensure_running(
        self,
        start_paused: bool = False,
        vpn_ipv4: Optional[str] = None,
        require_vpn: bool = True,
    ) -> str:
        return await asyncio.to_thread(
            self._ensure_session_sync,
            start_paused,
            vpn_ipv4,
            require_vpn,
        )

    async def is_running(self) -> bool:
        with self._lock:
            return self._session is not None

    async def test_connection(self) -> ConnectionTestResult:
        try:
            with self._lock:
                already_up = self._session is not None
            if already_up and lt is not None:
                ver = str(lt.__version__)
            else:
                from backend.vpn_check import check_vpn_status

                vpn = check_vpn_status()
                ver = await self.ensure_running(
                    vpn_ipv4=vpn.get("active_ipv4"),
                    require_vpn=bool(vpn.get("connected")),
                )
            return ConnectionTestResult(
                service="embedded",
                ok=True,
                message=f"Motor Embutido nativo pronto (libtorrent v{ver} · TCP+uTP · mesmo motor do qBittorrent).",
                details={"version": ver, "engine": "libtorrent", "utp": True},
            )
        except Exception as exc:
            return ConnectionTestResult(
                service="embedded",
                ok=False,
                message=f"Falha ao iniciar Motor Embutido (libtorrent): {exc}",
            )

    def _save_session_sync(self, wait_seconds: float = 0.6) -> None:
        with self._lock:
            if self._session is None or lt is None:
                return
            pending = 0
            for ih, handle in list(self._handles.items()):
                try:
                    if handle.is_valid() and handle.status().has_metadata:
                        handle.save_resume_data()
                        self._persist_meta(ih)
                        pending += 1
                except Exception:
                    pass
            if pending > 0:
                self._drain_resume_alerts(wait_seconds=wait_seconds)
            self._last_resume_save = time.monotonic()

    async def save_session(self) -> None:
        await asyncio.to_thread(self._save_session_sync, 0.5)

    def _apply_video_filter_sync(
        self,
        ih: str,
        media_type: str,
        season: Optional[int],
        episode: Optional[int],
    ) -> dict[str, Any]:
        """Inspect arrived metadata, enforce strict video-only allowlist, and enable ONLY the target video."""
        with self._lock:
            handle = self._handles.get(ih)
            if handle is None or not handle.is_valid():
                return {"ready": False, "not_found": True}

            st = handle.status()
            if not st.has_metadata:
                return {
                    "ready": False,
                    "connections": int(st.num_peers),
                    "seeders": int(st.num_seeds),
                }

            ti = handle.torrent_file()
            fs = ti.files()
            num_files = fs.num_files()
            files: list[dict[str, Any]] = [
                {
                    "index": i,
                    "name": fs.file_path(i).replace("\\", "/"),
                    "size": int(fs.file_size(i)),
                }
                for i in range(num_files)
            ]

            keep_idx, skip_idx, kept_names, skipped_names = select_primary_video_indices(
                files=files,
                media_type=media_type,
                season=season,
                episode=episode,
            )

            if not keep_idx or not all(is_safe_torrent_relative_path(n) for n in kept_names):
                # SECURITY BLOCK: fake/malicious torrent with zero legitimate video files!
                save_path = self._meta.get(ih, {}).get("save_path")
                try:
                    self._session.remove_torrent(handle, lt.session.delete_files)
                except Exception:
                    try:
                        self._session.remove_torrent(handle)
                    except Exception:
                        pass
                self._handles.pop(ih, None)
                self._meta.pop(ih, None)
                self._cleanup_resume_files(ih)
                self._cleanup_parts_files(save_path, ih)
                raise ValueError(
                    "Torrent bloqueado por segurança: nenhum arquivo de vídeo legítimo encontrado (possível arquivo malicioso)."
                )

            keep_set = set(keep_idx)
            # Use per-job file priority (7 = max for Ep 1, 4 = normal for Ep 2, 2 = lower for Ep 3)
            meta = self._meta.setdefault(ih, {})
            active_file_prio = int(meta.get("file_priority") or 4)
            active_file_prio = max(1, min(7, active_file_prio))
            # Priority 0 = do not download (isolated in .parts, never created on disk!)
            priorities = [active_file_prio if i in keep_set else 0 for i in range(num_files)]
            handle.prioritize_files(priorities)

            # Prioritize the first 2 pieces of the selected video file for fast Plex inspection
            try:
                first_idx = keep_idx[0]
                pr = ti.map_file(first_idx, 0, 1)
                first_piece = int(pr.piece)
                for p_off in range(2):
                    if first_piece + p_off < ti.num_pieces():
                        handle.piece_priority(first_piece + p_off, 7)
            except Exception:
                pass

            handle.unset_flags(lt.torrent_flags.paused)
            handle.resume()

            meta["filtered"] = True
            meta["selected_video_name"] = kept_names[0]
            meta["selected_file_index"] = keep_idx[0]
            meta["skipped_files_count"] = len(skipped_names)
            self._persist_meta(ih)

            try:
                handle.save_resume_data()
                self._drain_resume_alerts(wait_seconds=0.25)
            except Exception:
                pass

            return {
                "ready": True,
                "gid": ih,
                "files_filtered": True,
                "selected_video_name": kept_names[0],
                "skipped_files_count": len(skipped_names),
                "skipped_names": skipped_names,
            }

    async def add_magnet_video_only(
        self,
        magnet_url: Optional[str],
        info_hash: Optional[str],
        title: str,
        save_path: str,
        media_type: str = "show",
        season: Optional[int] = None,
        episode: Optional[int] = None,
        video_only_filter: bool = True,
        metadata_wait_seconds: float = 5.0,
        vpn_ipv4: Optional[str] = None,
        require_vpn: bool = True,
    ) -> dict[str, Any]:
        """
        1) Starts in-process libtorrent session (TCP+uTP, multi-threaded, VPN-bound).
        2) Enriches magnet with validated public trackers.
        3) Adds magnet with `default_dont_download` so 0 bytes of any file touch disk until inspected.
        4) Enforces strict video-only allowlist (rejects .exe/.lnk/.iso/traversal immediately).
        5) Enables ONLY the primary video file and streams at full qBittorrent speed!
        """
        await self.ensure_running(vpn_ipv4=vpn_ipv4, require_vpn=require_vpn)

        raw_magnet = (
            magnet_url
            if (magnet_url and magnet_url.strip().startswith("magnet:"))
            else (build_magnet_from_hash(info_hash, title) if info_hash else None)
        )
        if not raw_magnet:
            raise ValueError("Candidato sem link magnético disponível.")

        fast_trackers = load_fast_trackers()
        resolved_magnet = enrich_magnet_with_trackers(raw_magnet, fast_trackers)

        def _add_sync() -> str:
            with self._lock:
                atp = lt.parse_magnet_uri(resolved_magnet)
                atp.save_path = str(save_path)
                atp.storage_mode = lt.storage_mode_t.storage_mode_sparse
                atp.flags &= ~lt.torrent_flags.auto_managed
                atp.flags &= ~lt.torrent_flags.paused
                if video_only_filter:
                    # SECURITY: download ZERO file payload bytes until metadata passes strict allowlist!
                    atp.flags |= lt.torrent_flags.default_dont_download

                # Ensure every validated fast tracker is attached cleanly
                existing_tr = set(atp.trackers or [])
                atp.trackers = list(dict.fromkeys([*(atp.trackers or []), *[t for t in fast_trackers if t not in existing_tr]]))

                handle = self._session.add_torrent(atp)
                ih = _handle_info_hash_hex(handle)
                self._handles[ih] = handle
                self._meta[ih] = {
                    "save_path": str(save_path),
                    "filtered": not video_only_filter,
                    "media_type": media_type,
                    "season": season,
                    "episode": episode,
                    "selected_video_name": None,
                    "selected_file_index": None,
                    "skipped_files_count": 0,
                }
                self._persist_meta(ih)
                return ih

        ih = await asyncio.to_thread(_add_sync)

        if not video_only_filter:
            return {
                "gid": ih,
                "magnet_url": resolved_magnet,
                "files_filtered": True,
                "selected_video_name": None,
                "skipped_files_count": 0,
            }

        deadline = time.monotonic() + metadata_wait_seconds
        while time.monotonic() < deadline:
            await asyncio.sleep(0.25)
            handoff = await asyncio.to_thread(
                self._apply_video_filter_sync, ih, media_type, season, episode
            )
            if handoff.get("ready"):
                handoff["magnet_url"] = resolved_magnet
                return handoff

        return {
            "gid": f"meta:{ih}",
            "magnet_url": resolved_magnet,
            "files_filtered": False,
            "selected_video_name": None,
            "skipped_files_count": 0,
        }

    async def try_finish_metadata_handoff(
        self,
        meta_gid: str,
        save_path: str,
        media_type: str = "show",
        season: Optional[int] = None,
        episode: Optional[int] = None,
    ) -> dict[str, Any]:
        ih = meta_gid.replace("meta:", "", 1).lower().strip()
        if not ih:
            return {"ready": False, "not_found": True}
        return await asyncio.to_thread(
            self._apply_video_filter_sync, ih, media_type, season, episode
        )

    async def get_download_status(self, gid: str) -> dict[str, Any]:
        ih = gid.replace("meta:", "", 1).lower().strip()

        def _status_sync() -> dict[str, Any]:
            with self._lock:
                self._drain_resume_alerts(wait_seconds=0.0)
                handle = self._handles.get(ih)
                if handle is None or not handle.is_valid():
                    return {
                        "status": "not_found",
                        "progress": 0.0,
                        "dlspeed_mb_s": 0.0,
                        "eta_seconds": None,
                        "connections": 0,
                        "seeders": 0,
                        "content_path": None,
                    }

                st = handle.status()
                meta = self._meta.get(ih, {})

                # Periodic background fastresume checkpoint every 20s during active downloads
                now_mono = time.monotonic()
                if st.has_metadata and (now_mono - self._last_resume_save) >= 20.0:
                    try:
                        handle.save_resume_data()
                        self._last_resume_save = now_mono
                    except Exception:
                        pass

                err_msg = ""
                try:
                    if st.errc and st.errc.value() != 0:
                        err_msg = st.errc.message()
                except Exception:
                    err_msg = ""

                total = int(st.total_wanted or 0)
                done = int(st.total_wanted_done or 0)
                speed_bps = int(st.download_payload_rate or 0)
                progress = (done / total) if total > 0 else 0.0
                eta = int((total - done) / speed_bps) if (speed_bps > 0 and total > done) else None

                is_paused = bool(st.flags & lt.torrent_flags.paused)
                is_complete = bool(
                    st.has_metadata
                    and total > 0
                    and (done >= total or st.is_seeding or st.is_finished)
                )

                selected_path: Optional[str] = None
                save_path = str(st.save_path or meta.get("save_path") or "")
                if st.has_metadata:
                    sel_name = meta.get("selected_video_name")
                    if sel_name and is_safe_torrent_relative_path(sel_name):
                        selected_path = str(Path(save_path) / Path(*sel_name.split("/")))
                    else:
                        try:
                            ti = handle.torrent_file()
                            fs = ti.files()
                            prios = handle.get_file_priorities()
                            for idx, pr in enumerate(prios):
                                if int(pr) > 0:
                                    rel = fs.file_path(idx).replace("\\", "/")
                                    if is_safe_torrent_relative_path(rel):
                                        selected_path = str(Path(save_path) / Path(*rel.split("/")))
                                        break
                        except Exception:
                            pass

                if err_msg:
                    status_str = "error"
                elif is_complete:
                    status_str = "complete"
                elif is_paused:
                    status_str = "paused"
                else:
                    status_str = "active"

                return {
                    "status": status_str,
                    "progress": round(min(100.0, progress * 100.0), 1),
                    "dlspeed_mb_s": round(speed_bps / (1024 * 1024), 2),
                    "eta_seconds": eta,
                    "connections": int(st.num_peers),
                    "seeders": int(st.num_seeds),
                    "content_path": selected_path or save_path,
                    "error_message": err_msg or None,
                }

        return await asyncio.to_thread(_status_sync)

    async def pause_download(self, gid: str) -> None:
        ih = gid.replace("meta:", "", 1).lower().strip()

        def _pause() -> None:
            with self._lock:
                handle = self._handles.get(ih)
                if handle is not None and handle.is_valid():
                    handle.unset_flags(lt.torrent_flags.auto_managed)
                    handle.pause()

        await asyncio.to_thread(_pause)

    async def unpause_download(self, gid: str) -> None:
        ih = gid.replace("meta:", "", 1).lower().strip()

        def _unpause() -> None:
            with self._lock:
                handle = self._handles.get(ih)
                if handle is not None and handle.is_valid():
                    handle.unset_flags(lt.torrent_flags.paused)
                    handle.resume()

        await asyncio.to_thread(_unpause)

    async def pause_all(self) -> None:
        def _pause_all() -> None:
            with self._lock:
                for handle in self._handles.values():
                    if handle.is_valid():
                        handle.pause()

        await asyncio.to_thread(_pause_all)

    async def unpause_all(self) -> None:
        def _unpause_all() -> None:
            with self._lock:
                for handle in self._handles.values():
                    if handle.is_valid():
                        handle.unset_flags(lt.torrent_flags.paused)
                        handle.resume()

        await asyncio.to_thread(_unpause_all)

    async def apply_priority_allocations(self, allocations: list[dict[str, Any]]) -> None:
        """
        Enforce strict download priority ordering across concurrent episode torrents:
        - Rank 1 (e.g. Episode 1): top of queue, unlimited speed (0), max connections, file priority 7
        - Rank 2 (e.g. Episode 2): 2nd in queue, throttled share while Rank 1 is active, fewer connections
        - Rank 3 (e.g. Episode 3): 3rd in queue, lowest background share while earlier episodes run
        """
        if not allocations:
            return

        def _apply_sync() -> None:
            with self._lock:
                if self._session is None:
                    return
                # Apply queue_position_top in reverse order so rank 1 ends up at queue index 0,
                # rank 2 at index 1, rank 3 at index 2.
                ordered = sorted(allocations, key=lambda a: int(a.get("queue_rank", 999)))
                for alloc in reversed(ordered):
                    gid = str(alloc.get("gid") or "").replace("meta:", "", 1).lower().strip()
                    handle = self._handles.get(gid)
                    if handle is not None and handle.is_valid():
                        try:
                            handle.queue_position_top()
                        except Exception:
                            pass

                for alloc in ordered:
                    gid = str(alloc.get("gid") or "").replace("meta:", "", 1).lower().strip()
                    handle = self._handles.get(gid)
                    if handle is None or not handle.is_valid():
                        continue
                    limit_bps = int(alloc.get("download_limit_bps", 0))
                    max_conns = int(alloc.get("max_connections", 160))
                    file_prio = max(1, min(7, int(alloc.get("file_priority", 4))))
                    meta = self._meta.setdefault(gid, {})
                    meta["file_priority"] = file_prio
                    try:
                        # In libtorrent, 0 or -1 means unlimited download rate
                        handle.set_download_limit(limit_bps if limit_bps > 0 else 0)
                    except Exception:
                        pass
                    try:
                        handle.set_max_connections(max_conns)
                    except Exception:
                        pass
                    try:
                        sel_idx = meta.get("selected_file_index")
                        if sel_idx is not None and handle.status().has_metadata:
                            handle.file_priority(int(sel_idx), file_prio)
                    except Exception:
                        pass

        await asyncio.to_thread(_apply_sync)

    async def remove_download_result(self, gid: str) -> None:
        """
        Release a completed torrent from libtorrent WITHOUT deleting the downloaded video file,
        so Windows closes all file handles cleanly before moving the .mkv into Plex!
        """
        ih = gid.replace("meta:", "", 1).lower().strip()

        def _release() -> None:
            with self._lock:
                meta = self._meta.pop(ih, {})
                handle = self._handles.pop(ih, None)
                if handle is not None and self._session is not None:
                    try:
                        handle.pause()
                    except Exception:
                        pass
                    try:
                        self._session.remove_torrent(handle)
                    except Exception:
                        pass
                self._cleanup_resume_files(ih)
                self._cleanup_parts_files(meta.get("save_path"), ih)

        await asyncio.to_thread(_release)
        # Brief yield so libtorrent's AIO disk threads release Windows file handles before shutil.move
        await asyncio.sleep(0.2)

    async def force_remove(self, gid: str, staging_dir: Optional[str] = None) -> None:
        """Immediately stop/remove a torrent from libtorrent and delete its partial files."""
        ih = gid.replace("meta:", "", 1).lower().strip()

        def _remove() -> None:
            with self._lock:
                meta = self._meta.pop(ih, {})
                handle = self._handles.pop(ih, None)
                save_root = staging_dir or meta.get("save_path")
                if handle is not None and self._session is not None:
                    try:
                        self._session.remove_torrent(handle, lt.session.delete_files)
                    except Exception:
                        try:
                            self._session.remove_torrent(handle)
                        except Exception:
                            pass
                self._cleanup_resume_files(ih)
                self._cleanup_parts_files(save_root, ih)

        await asyncio.to_thread(_remove)

    def shutdown(self) -> None:
        """Gracefully flush all .fastresume checkpoints and stop the libtorrent session."""
        with self._lock:
            if self._session is None:
                return
            try:
                self._save_session_sync(wait_seconds=1.5)
            except Exception:
                pass
            try:
                self._session.pause()
            except Exception:
                pass
            self._handles.clear()
            self._session = None
            self._bound_state = None
