from __future__ import annotations

import asyncio
import base64
import ctypes
import io
import os
import secrets
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any, Optional
import httpx

from backend.config import get_app_data_dir
from backend.models import ConnectionTestResult
from backend.qbittorrent_client import is_safe_torrent_relative_path, select_primary_video_indices
from backend.trackers import build_magnet_from_hash, enrich_magnet_with_trackers, load_fast_trackers
from backend.version import get_install_dir, get_resource_path

_ARIA2_FALLBACK_URL = (
    "https://github.com/aria2/aria2/releases/download/release-1.37.0/"
    "aria2-1.37.0-win-64bit-build1.zip"
)
# Official SHA-256 of aria2-1.37.0-win-64bit-build1.zip (verified on GitHub aria2/aria2 release-1.37.0)
_ARIA2_PINNED_SHA256 = "67d015301eef0b612191212d564c5bb0a14b5b9c4796b76454276a4d28d9b288"

_FILE_ATTRIBUTE_SPARSE_FILE = 0x00000200
_FSCTL_SET_SPARSE = 0x000900C4
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


def mark_file_sparse_windows(file_path: Path) -> bool:
    """
    Set the NTFS SPARSE attribute on a Windows file (even while aria2c already has it open!).
    Prevents Windows NTFS from synchronously zero-filling 10-25 GB on spinning HDDs when
    BitTorrent writes random-offset pieces (which otherwise freezes single-threaded aria2c
    and its JSON-RPC server for 2-6 minutes!). Requires NO administrator privileges.
    """
    if os.name != "nt":
        return False
    try:
        path_str = str(file_path)
        if not file_path.is_file():
            return False
        k32 = ctypes.windll.kernel32
        attrs = k32.GetFileAttributesW(path_str)
        if attrs != 0xFFFFFFFF and (attrs & _FILE_ATTRIBUTE_SPARSE_FILE):
            return True
        # GENERIC_WRITE (0x40000000), FILE_SHARE_READ|WRITE|DELETE (0x7), OPEN_EXISTING (3)
        handle = k32.CreateFileW(path_str, 0x40000000, 0x7, None, 3, 0x80, None)
        if not handle or handle == _INVALID_HANDLE_VALUE:
            return False
        try:
            bytes_ret = ctypes.c_ulong(0)
            ok = bool(k32.DeviceIoControl(handle, _FSCTL_SET_SPARSE, None, 0, None, 0, ctypes.byref(bytes_ret), None))
            return ok
        finally:
            k32.CloseHandle(handle)
    except Exception:
        return False


# --- Minimal Pure-Python Bencode Decoder (for inspecting magnet metadata files) ---
def _bdecode_next(data: bytes, idx: int) -> tuple[Any, int]:
    ch = data[idx : idx + 1]
    if ch == b"i":
        end = data.index(b"e", idx + 1)
        return int(data[idx + 1 : end]), end + 1
    if ch == b"l":
        idx += 1
        out = []
        while data[idx : idx + 1] != b"e":
            val, idx = _bdecode_next(data, idx)
            out.append(val)
        return out, idx + 1
    if ch == b"d":
        idx += 1
        out = {}
        while data[idx : idx + 1] != b"e":
            key, idx = _bdecode_next(data, idx)
            val, idx = _bdecode_next(data, idx)
            out[key] = val
        return out, idx + 1
    colon = data.index(b":", idx)
    length = int(data[idx:colon])
    start = colon + 1
    return data[start : start + length], start + length


def parse_torrent_files_from_bencode(torrent_bytes: bytes) -> list[dict[str, Any]]:
    """
    Parse torrent metadata bytes and return a 0-based list of files:
    [{"index": 0, "aria2_index": 1, "name": "Folder/Video.mkv", "size": 123456}, ...]
    """
    root, _ = _bdecode_next(torrent_bytes, 0)
    info = root.get(b"info", {}) if isinstance(root, dict) else {}
    root_name = info.get(b"name", b"").decode("utf-8", errors="replace")

    if b"files" in info:
        files_out: list[dict[str, Any]] = []
        for idx, entry in enumerate(info[b"files"]):
            parts = [p.decode("utf-8", errors="replace") for p in entry.get(b"path", [])]
            rel_path = "/".join([root_name, *parts]) if root_name else "/".join(parts)
            files_out.append(
                {
                    "index": idx,
                    "aria2_index": idx + 1,  # aria2 select-file is 1-based!
                    "name": rel_path,
                    "size": int(entry.get(b"length", 0)),
                }
            )
        return files_out

    # Single-file torrent
    return [
        {
            "index": 0,
            "aria2_index": 1,
            "name": root_name or "video.mkv",
            "size": int(info.get(b"length", 0)),
        }
    ]


def _load_or_create_rpc_secret() -> str:
    """Use a per-install random 256-bit RPC secret instead of a static hardcoded token."""
    secret_file = get_app_data_dir() / ".aria2_rpc_secret"
    try:
        if secret_file.exists():
            val = secret_file.read_text(encoding="utf-8").strip()
            if len(val) >= 24:
                return val
    except Exception:
        pass
    token = secrets.token_urlsafe(32)
    try:
        secret_file.parent.mkdir(parents=True, exist_ok=True)
        secret_file.write_text(token, encoding="utf-8")
    except Exception:
        pass
    return token


class EmbeddedAria2Engine:
    """
    Fallback embedded BitTorrent engine powered by `aria2c.exe` (used only when libtorrent is unavailable).
    Hardened with a per-install random 256-bit RPC secret and strict video-only filtering.
    """

    def __init__(self, rpc_port: int = 16800, rpc_secret: Optional[str] = None) -> None:
        self.rpc_port = rpc_port
        self.rpc_secret = rpc_secret or _load_or_create_rpc_secret()
        self.rpc_url = f"http://127.0.0.1:{rpc_port}/jsonrpc"
        self._proc: Optional[subprocess.Popen] = None
        self._rpc_client: Optional[httpx.AsyncClient] = None
        self.engine_backend: str = "aria2"

    def apply_vpn_binding(self, vpn_ipv4: Optional[str], require_vpn: bool) -> None:
        # aria2c does not support live dynamic adapter rebinding without restart;
        # VPN kill-switch in orchestrator pauses/resumes jobs automatically.
        return None

    def _get_rpc_client(self) -> httpx.AsyncClient:
        # Disable HTTP keep-alive: aria2c's embedded HTTP server frequently drops
        # keep-alive sockets under heavy disk I/O, causing 12s+ client stalls.
        if self._rpc_client is None or self._rpc_client.is_closed:
            self._rpc_client = httpx.AsyncClient(
                timeout=httpx.Timeout(6.0, connect=2.0),
                headers={"Connection": "close"},
                limits=httpx.Limits(max_connections=16, max_keepalive_connections=0),
            )
        return self._rpc_client

    def build_launch_args(self, exe: Path, start_paused: bool = False) -> list[str]:
        """Build high-speed, reboot-resilient BitTorrent CLI flags for embedded aria2c."""
        dht_file = get_app_data_dir() / "aria2_dht.dat"
        session_file = get_app_data_dir() / "aria2.session"
        trackers_csv = ",".join(load_fast_trackers())
        args = [
            str(exe),
            "--enable-rpc=true",
            "--rpc-listen-all=false",
            f"--rpc-listen-port={self.rpc_port}",
            f"--rpc-secret={self.rpc_secret}",
            # Fast IPv4-only networking (avoids Windows IPv6 tracker/DHT stalls)
            "--disable-ipv6=true",
            "--enable-dht=true",
            "--enable-dht6=false",
            "--dht-entry-point=router.bittorrent.com:6881",
            f"--dht-file-path={dht_file}",
            # Fast peer discovery & responsive single-thread event loop on HDDs (30+ MB/s)
            "--enable-peer-exchange=true",
            "--bt-enable-lpd=true",
            "--listen-port=49152-65535",
            "--dht-listen-port=49152-65535",
            f"--bt-tracker={trackers_csv}",
            "--bt-tracker-connect-timeout=5",
            "--bt-tracker-timeout=8",
            "--bt-tracker-interval=30",
            "--bt-max-peers=150",
            "--bt-request-peer-speed-limit=50M",
            "--bt-min-crypto-level=plain",
            "--bt-require-crypto=false",
            "--bt-max-open-files=100",
            "--max-connection-per-server=16",
            "--split=16",
            "--disk-cache=128M",
            "--bt-prioritize-piece=head=1M",
            # Bulletproof resume after PC shutdown / power outage + zero leftover junk files
            "--continue=true",
            "--auto-file-renaming=false",
            f"--save-session={session_file}",
            "--save-session-interval=15",
            "--seed-time=0",
            "--bt-remove-unselected-file=true",
            "--rpc-save-upload-metadata=false",
            "--file-allocation=none",
            "--allow-overwrite=true",
            "--max-concurrent-downloads=6",
            "--quiet=true",
        ]
        if start_paused:
            args.append("--pause=true")
        if session_file.exists():
            args.append(f"--input-file={session_file}")
        return args

    def find_binary(self) -> Optional[Path]:
        binary_name = "aria2c.exe" if os.name == "nt" else "aria2c"
        candidates = [
            get_resource_path("bin", binary_name),
            get_install_dir() / "bin" / binary_name,
            get_app_data_dir() / "bin" / binary_name,
        ]
        if sys.platform == "darwin":
            candidates.extend(
                [
                    Path("/opt/homebrew/bin/aria2c"),
                    Path("/usr/local/bin/aria2c"),
                ]
            )
        for p in candidates:
            if p.exists():
                return p
        in_path = shutil.which("aria2c")
        return Path(in_path) if in_path else None

    async def ensure_binary(self) -> Path:
        existing = self.find_binary()
        if existing:
            return existing

        if os.name != "nt":
            hint = (
                "No macOS, instale `libtorrent` (recomendado) ou execute `brew install aria2`."
                if sys.platform == "darwin"
                else "Instale `libtorrent` ou o pacote `aria2` do sistema."
            )
            raise FileNotFoundError(f"Binário fallback `aria2c` não encontrado. {hint}")

        # Auto-download pinned official aria2 1.37.0 Windows 64-bit binary (with SHA-256 verification)
        import hashlib
        from backend.updater import is_safe_github_download_url

        dest_dir = get_app_data_dir() / "bin"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_exe = dest_dir / "aria2c.exe"

        zip_url = _ARIA2_FALLBACK_URL
        async with httpx.AsyncClient(timeout=90.0, follow_redirects=True) as client:
            dl = await client.get(zip_url)
            if not is_safe_github_download_url(str(dl.url)):
                raise RuntimeError("Redirecionamento inseguro ao baixar aria2c.exe.")
            dl.raise_for_status()
            actual_sha = hashlib.sha256(dl.content).hexdigest().lower()
            if actual_sha != _ARIA2_PINNED_SHA256:
                raise RuntimeError(
                    "Falha na verificação SHA-256 do pacote aria2c. Download descartado por segurança."
                )
            with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
                exe_member = next(
                    (
                        n
                        for n in zf.namelist()
                        if n.lower().endswith("/aria2c.exe") or n.lower() == "aria2c.exe"
                    ),
                    None,
                )
                if not exe_member or ".." in exe_member:
                    raise RuntimeError("aria2c.exe não encontrado no pacote oficial do aria2.")
                with zf.open(exe_member) as src, open(dest_exe, "wb") as dst:
                    shutil.copyfileobj(src, dst)

        return dest_exe

    async def _rpc(self, method: str, params: list[Any] | None = None) -> Any:
        payload = {
            "jsonrpc": "2.0",
            "id": "pc",
            "method": method,
            "params": [f"token:{self.rpc_secret}", *(params or [])],
        }
        client = self._get_rpc_client()
        resp = await client.post(self.rpc_url, json=payload)
        try:
            data = resp.json()
        except Exception:
            resp.raise_for_status()
            return None
        if isinstance(data, dict) and "error" in data:
            raise RuntimeError(data["error"].get("message", str(data["error"])))
        resp.raise_for_status()
        return data.get("result")

    async def _get_version(self) -> Optional[str]:
        try:
            res = await self._rpc("aria2.getVersion")
            return str(res.get("version")) if (res and res.get("version")) else None
        except Exception:
            return None

    async def is_running(self) -> bool:
        return bool(await self._get_version())

    def _is_rpc_port_listening(self) -> bool:
        """Fast (<1ms) TCP check so we NEVER spawn a duplicate aria2c when it's just busy flushing to HDD."""
        import socket

        try:
            with socket.create_connection(("127.0.0.1", self.rpc_port), timeout=0.4):
                return True
        except OSError:
            return False

    async def ensure_running(self, start_paused: bool = False) -> str:
        ver = await self._get_version()
        if ver:
            return ver
        # If port is already open, aria2c IS running (just momentarily busy flushing disk cache) — DO NOT spawn a duplicate!
        if self._is_rpc_port_listening():
            return "running"

        exe = await self.ensure_binary()
        args = self.build_launch_args(exe, start_paused=start_paused)
        popen_kwargs: dict[str, Any] = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0)
            )
        else:
            popen_kwargs["start_new_session"] = True
        self._proc = subprocess.Popen(args, **popen_kwargs)

        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            await asyncio.sleep(0.25)
            ver = await self._get_version()
            if ver:
                return ver
        raise TimeoutError("Motor embutido (aria2c) não respondeu na porta RPC local.")

    async def save_session(self) -> None:
        try:
            await self._rpc("aria2.saveSession")
        except Exception:
            pass

    async def pause_download(self, gid: str) -> None:
        clean_gid = gid.replace("meta:", "", 1).strip()
        if not clean_gid:
            return
        try:
            await self._rpc("aria2.forcePause", [clean_gid])
        except Exception:
            pass

    async def unpause_download(self, gid: str) -> None:
        clean_gid = gid.replace("meta:", "", 1).strip()
        if not clean_gid:
            return
        try:
            await self._rpc("aria2.unpause", [clean_gid])
        except Exception:
            pass

    async def remove_download_result(self, gid: str) -> None:
        """Remove a completed/stopped download record from aria2c memory and flush session."""
        clean_gid = gid.replace("meta:", "", 1).strip()
        if not clean_gid:
            return
        try:
            await self._rpc("aria2.removeDownloadResult", [clean_gid])
        except Exception:
            pass
        await self.save_session()

    async def _ensure_sparse_soon(self, candidate_paths: list[Path], max_wait_seconds: float = 1.8) -> None:
        """Poll briefly right after addTorrent so NTFS SPARSE is set before the first far-offset write."""
        if os.name != "nt" or not candidate_paths:
            return
        pending = list(candidate_paths)
        deadline = time.monotonic() + max_wait_seconds
        while pending and time.monotonic() < deadline:
            still_pending: list[Path] = []
            for p in pending:
                if not mark_file_sparse_windows(p):
                    still_pending.append(p)
            pending = still_pending
            if pending:
                await asyncio.sleep(0.03)

    async def pause_all(self) -> None:
        try:
            if await self.is_running():
                await self._rpc("aria2.forcePauseAll")
        except Exception:
            pass

    async def unpause_all(self) -> None:
        try:
            if await self.is_running():
                await self._rpc("aria2.unpauseAll")
        except Exception:
            pass

    async def apply_priority_allocations(self, allocations: list[dict[str, Any]]) -> None:
        """Apply queue position & download speed limits in aria2c to enforce Ep 1 > Ep 2 > Ep 3 priority."""
        if not allocations:
            return
        ordered = sorted(allocations, key=lambda a: int(a.get("queue_rank", 999)))
        for idx, alloc in enumerate(ordered):
            clean_gid = str(alloc.get("gid") or "").replace("meta:", "", 1).strip()
            if not clean_gid:
                continue
            limit_bps = int(alloc.get("download_limit_bps", 0))
            try:
                await self._rpc(
                    "aria2.changeOption",
                    [clean_gid, {"max-download-limit": str(limit_bps if limit_bps > 0 else 0)}],
                )
            except Exception:
                pass
            try:
                await self._rpc("aria2.changePosition", [clean_gid, idx, "POS_SET"])
            except Exception:
                pass

    async def force_remove(self, gid: str, staging_dir: Optional[str] = None) -> None:
        """Immediately stop/remove a download from aria2c and clean up orphaned partial files in staging."""
        clean_gid = gid.replace("meta:", "", 1).strip()
        if not clean_gid:
            return
        file_paths: list[Path] = []
        try:
            st = await self._rpc("aria2.tellStatus", [clean_gid, ["files", "dir"]])
            for f in (st or {}).get("files") or []:
                p = f.get("path")
                if p:
                    file_paths.append(Path(p))
        except Exception:
            pass
        try:
            await self._rpc("aria2.forceRemove", [clean_gid])
        except Exception:
            pass
        try:
            await self._rpc("aria2.removeDownloadResult", [clean_gid])
        except Exception:
            pass
        await self.save_session()

        # Safely clean partial files & .aria2 control files inside the staging folder only
        if staging_dir and file_paths:
            try:
                staging_root = Path(staging_dir).resolve()
                for fp in file_paths:
                    resolved = fp.resolve()
                    try:
                        resolved.relative_to(staging_root)
                    except ValueError:
                        continue
                    for target in (resolved, Path(f"{resolved}.aria2")):
                        try:
                            if target.is_file():
                                target.unlink(missing_ok=True)
                        except Exception:
                            pass
                    # Prune empty torrent subfolder under staging
                    parent = resolved.parent
                    if parent != staging_root and parent.exists():
                        try:
                            if not any(parent.iterdir()):
                                parent.rmdir()
                        except Exception:
                            pass
            except Exception:
                pass

    def shutdown(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None

    async def test_connection(self) -> ConnectionTestResult:
        try:
            ver = await self.ensure_running()
            exe = self.find_binary()
            return ConnectionTestResult(
                service="embedded",
                ok=True,
                message=f"Motor Embutido pronto (aria2 v{ver}) — download invisível sem qBittorrent.",
                details={"version": ver, "binary": str(exe) if exe else ""},
            )
        except Exception as exc:
            return ConnectionTestResult(
                service="embedded",
                ok=False,
                message=f"Falha ao iniciar Motor Embutido: {exc}",
            )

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
    ) -> dict[str, Any]:
        """
        1) Starts embedded aria2c invisibly if needed.
        2) Enriches the magnet with high-speed UDP/HTTP trackers for rapid peer discovery.
        3) Downloads ONLY magnet metadata first (`bt-metadata-only=true`).
        4) Inspects files with pure-Python bencode parser and selects ONLY the primary video file.
        5) Launches real download with `select-file=<1based_index>` so zero .txt/sample junk is downloaded!
        """
        await self.ensure_running()

        raw_magnet = (
            magnet_url
            if (magnet_url and magnet_url.strip().startswith("magnet:"))
            else (build_magnet_from_hash(info_hash, title) if info_hash else None)
        )
        if not raw_magnet:
            raise ValueError("Candidato sem link magnético disponível.")

        fast_trackers = load_fast_trackers()
        resolved_magnet = enrich_magnet_with_trackers(raw_magnet, fast_trackers)
        trackers_csv = ",".join(fast_trackers)

        if not video_only_filter:
            gid = await self._rpc(
                "aria2.addUri",
                [
                    [resolved_magnet],
                    {
                        "dir": save_path,
                        "continue": "true",
                        "auto-file-renaming": "false",
                        "bt-prioritize-piece": "head=1M",
                        "seed-time": "0",
                        "bt-tracker": trackers_csv,
                        "bt-max-peers": "80",
                    },
                ],
            )
            await self.save_session()
            return {
                "gid": gid,
                "magnet_url": resolved_magnet,
                "files_filtered": True,
                "selected_video_name": None,
                "skipped_files_count": 0,
            }

        meta_dir = get_app_data_dir() / "meta"
        meta_dir.mkdir(parents=True, exist_ok=True)
        meta_gid = await self._rpc(
            "aria2.addUri",
            [
                [resolved_magnet],
                {
                    "dir": str(meta_dir),
                    "bt-metadata-only": "true",
                    "bt-save-metadata": "true",
                    "bt-tracker": trackers_csv,
                    "bt-stop-timeout": "120",
                },
            ],
        )
        await self.save_session()

        # Poll rapidly (every 0.35s) for up to `metadata_wait_seconds` so fast magnets start immediately,
        # while multi-episode batches don't block sequentially for 20s each.
        deadline = time.monotonic() + metadata_wait_seconds
        while time.monotonic() < deadline:
            await asyncio.sleep(0.35)
            handoff = await self.try_finish_metadata_handoff(
                meta_gid=meta_gid,
                save_path=save_path,
                media_type=media_type,
                season=season,
                episode=episode,
            )
            if handoff.get("ready"):
                handoff["magnet_url"] = resolved_magnet
                return handoff

        # Metadata still arriving via DHT/trackers; fast 2s background monitor completes handoff automatically
        return {
            "gid": f"meta:{meta_gid}",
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
        """If metadata download finished, inspect bencode files, filter video-only, and launch real download."""
        try:
            st = await self._rpc(
                "aria2.tellStatus",
                [meta_gid, ["status", "infoHash", "connections", "numSeeders", "errorMessage"]],
            )
        except (httpx.ReadTimeout, httpx.RemoteProtocolError):
            return {"ready": False, "busy": True}
        except httpx.ConnectError:
            await self.ensure_running()
            try:
                st = await self._rpc(
                    "aria2.tellStatus",
                    [meta_gid, ["status", "infoHash", "connections", "numSeeders", "errorMessage"]],
                )
            except RuntimeError as exc:
                if "not found" in str(exc).lower():
                    return {"ready": False, "not_found": True}
                raise
        except RuntimeError as exc:
            if "not found" in str(exc).lower():
                return {"ready": False, "not_found": True}
            raise
        status = str(st.get("status") or "").lower()
        if status == "error":
            raise RuntimeError(st.get("errorMessage") or "Falha ao obter metadados do magnet.")
        if status != "complete":
            return {
                "ready": False,
                "connections": int(st.get("connections") or 0),
                "seeders": int(st.get("numSeeders") or 0),
            }

        info_hash = str(st.get("infoHash") or "").lower()
        meta_dir = get_app_data_dir() / "meta"
        torrent_file = meta_dir / f"{info_hash}.torrent"
        if not torrent_file.exists():
            # Fallback: find any .torrent matching case-insensitively
            matches = [p for p in meta_dir.glob("*.torrent") if p.stem.lower() == info_hash]
            if not matches:
                raise FileNotFoundError("Metadados do magnet concluídos, mas .torrent temporário não foi encontrado.")
            torrent_file = matches[0]

        torrent_bytes = torrent_file.read_bytes()
        try:
            torrent_file.unlink(missing_ok=True)
        except Exception:
            pass

        files = parse_torrent_files_from_bencode(torrent_bytes)
        keep_idx, skip_idx, kept_names, skipped_names = select_primary_video_indices(
            files=files,
            media_type=media_type,
            season=season,
            episode=episode,
        )
        if not keep_idx or not all(is_safe_torrent_relative_path(n) for n in kept_names):
            try:
                await self._rpc("aria2.removeDownloadResult", [meta_gid])
            except Exception:
                pass
            raise ValueError(
                "Torrent bloqueado por segurança: nenhum arquivo de vídeo legítimo encontrado (possível arquivo malicioso)."
            )
        # aria2 select-file expects 1-based comma-separated indices
        aria2_select = ",".join(str(i + 1) for i in keep_idx)
        b64 = base64.b64encode(torrent_bytes).decode("ascii")
        trackers_csv = ",".join(load_fast_trackers())

        real_gid = await self._rpc(
            "aria2.addTorrent",
            [
                b64,
                [],
                {
                    "dir": save_path,
                    "select-file": aria2_select,
                    "continue": "true",
                    "auto-file-renaming": "false",
                    "bt-prioritize-piece": "head=1M",
                    "bt-tracker": trackers_csv,
                    "bt-max-peers": "80",
                    "bt-request-peer-speed-limit": "10M",
                    "bt-remove-unselected-file": "true",
                    "rpc-save-upload-metadata": "false",
                    "seed-time": "0",
                    "allow-overwrite": "true",
                },
            ],
        )
        # Immediately mark the selected .mkv file as NTFS SPARSE while 0 bytes so Windows never zero-fills 15-25 GB!
        target_paths = [Path(save_path) / Path(*name.split("/")) for name in kept_names if name]
        await self._ensure_sparse_soon(target_paths, max_wait_seconds=1.5)
        try:
            await self._rpc("aria2.removeDownloadResult", [meta_gid])
        except Exception:
            pass
        await self.save_session()

        return {
            "ready": True,
            "gid": real_gid,
            "files_filtered": True,
            "selected_video_name": kept_names[0] if kept_names else None,
            "skipped_files_count": len(skipped_names),
            "skipped_names": skipped_names,
        }

    async def get_download_status(self, gid: str) -> dict[str, Any]:
        fields = [
            "status",
            "totalLength",
            "completedLength",
            "downloadSpeed",
            "connections",
            "numSeeders",
            "files",
            "dir",
            "errorMessage",
        ]
        try:
            st = await self._rpc("aria2.tellStatus", [gid, fields])
        except (httpx.ReadTimeout, httpx.RemoteProtocolError):
            # aria2c is alive and busy flushing high-speed writes to disk; keep UI smooth on next 2s tick
            return {"status": "busy"}
        except httpx.ConnectError:
            # aria2c genuinely not listening -> start it and retry once
            await self.ensure_running()
            try:
                st = await self._rpc("aria2.tellStatus", [gid, fields])
            except RuntimeError as exc:
                if "not found" in str(exc).lower():
                    return {
                        "status": "not_found",
                        "progress": 0.0,
                        "dlspeed_mb_s": 0.0,
                        "eta_seconds": None,
                        "connections": 0,
                        "seeders": 0,
                        "content_path": None,
                    }
                raise
        except RuntimeError as exc:
            if "not found" in str(exc).lower():
                return {
                    "status": "not_found",
                    "progress": 0.0,
                    "dlspeed_mb_s": 0.0,
                    "eta_seconds": None,
                    "connections": 0,
                    "seeders": 0,
                    "content_path": None,
                }
            raise
        total = int(st.get("totalLength") or 0)
        done = int(st.get("completedLength") or 0)
        speed = int(st.get("downloadSpeed") or 0)
        connections = int(st.get("connections") or 0)
        seeders = int(st.get("numSeeders") or 0)
        progress = (done / total) if total > 0 else 0.0
        eta = int((total - done) / speed) if (speed > 0 and total > done) else None

        # Find the selected downloaded file path & guarantee NTFS sparse flag is set while active
        selected_path = None
        for f in st.get("files") or []:
            if str(f.get("selected")).lower() == "true" and f.get("path"):
                selected_path = f["path"]
                if str(st.get("status") or "").lower() == "active":
                    mark_file_sparse_windows(Path(selected_path))
                break

        return {
            "status": str(st.get("status") or "").lower(),  # active | waiting | paused | complete | error | removed
            "progress": round(progress * 100.0, 1),
            "dlspeed_mb_s": round(speed / (1024 * 1024), 2),
            "eta_seconds": eta,
            "connections": connections,
            "seeders": seeders,
            "content_path": selected_path or st.get("dir"),
            "error_message": st.get("errorMessage"),
        }
