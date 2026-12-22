from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any, Optional
import httpx

from backend.config import get_app_data_dir
from backend.version import APP_VERSION, DEFAULT_GITHUB_REPO, get_install_dir, is_frozen

_GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SAFE_ASSET_NAME_RE = re.compile(r"^PlexCurator[-A-Za-z0-9._]+\.(exe|zip)$", re.IGNORECASE)
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_ALLOWED_GITHUB_HOSTS = {
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
    "raw.githubusercontent.com",
}
_ALLOWED_SOURCES_HOSTS = {
    "raw.githubusercontent.com",
    "github.com",
    "gist.githubusercontent.com",
}


def is_safe_github_download_url(url: str) -> bool:
    """Only allow HTTPS downloads from official GitHub release hosts."""
    raw = (url or "").strip()
    if not raw or len(raw) > 1024 or any(c in raw for c in ("\r", "\n", "\x00")):
        return False
    try:
        parsed = urllib.parse.urlparse(raw)
    except Exception:
        return False
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    return host in _ALLOWED_GITHUB_HOSTS


def is_safe_remote_sources_url(url: str) -> bool:
    """Validate remote sources.json URL against SSRF: HTTPS only on official GitHub hosts."""
    raw = (url or "").strip()
    if not raw or len(raw) > 512 or any(c in raw for c in ("\r", "\n", "\x00", " ")):
        return False
    try:
        parsed = urllib.parse.urlparse(raw)
    except Exception:
        return False
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            return False
        return False  # Disallow raw IP endpoints for sources.json
    except ValueError:
        pass
    return host in _ALLOWED_SOURCES_HOSTS


def is_safe_update_asset_name(name: str) -> bool:
    """Prevent path traversal or arbitrary filenames in downloaded GitHub release assets."""
    raw = (name or "").strip()
    if not raw or "/" in raw or "\\" in raw or ".." in raw:
        return False
    return bool(_SAFE_ASSET_NAME_RE.match(raw))


def validate_zip_members_safe(zip_path: Path, dest_root: Path) -> None:
    """Reject any Zip Slip entries ('..', absolute paths, drive letters, or symlinks)."""
    dest_resolved = dest_root.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            member = info.filename.replace("\\", "/")
            if not member or member.startswith("/") or re.match(r"^[A-Za-z]:", member):
                raise ValueError(f"Arquivo ZIP rejeitado por caminho inseguro: {info.filename}")
            # Reject Unix symlink mode bits if crafted in ZIP metadata
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError(f"Arquivo ZIP rejeitado: link simbólico não permitido ({info.filename}).")
            target = (dest_resolved / member).resolve()
            try:
                target.relative_to(dest_resolved)
            except ValueError:
                raise ValueError(f"Zip Slip bloqueado por segurança: {info.filename}")


def parse_semver(version_str: str) -> tuple[int, int, int]:
    """Parse 'v1.2.3' or '1.2.3' into a comparable (major, minor, patch) tuple."""
    cleaned = re.sub(r"^[^0-9]*", "", (version_str or "").strip())
    parts = re.findall(r"\d+", cleaned)
    nums = [int(p) for p in parts[:3]]
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def is_newer_version(remote_version: str, current_version: str = APP_VERSION) -> bool:
    return parse_semver(remote_version) > parse_semver(current_version)


def verify_sha256(file_path: Path, expected_hex: str) -> bool:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest().lower() == expected_hex.strip().lower()


class AutoUpdater:
    """
    Checks GitHub Releases for newer versions of Plex Curator, verifies SHA-256 checksums,
    downloads the installer/package in background, and applies the update cleanly while
    preserving %LOCALAPPDATA%\\PlexCurator user data & config.
    Also supports refreshing remote `sources.json` indexer endpoints without rebuilding the .exe.
    """

    def __init__(self) -> None:
        self.last_check: Optional[dict[str, Any]] = None
        self.remote_sources: Optional[dict[str, Any]] = None

    def _resolve_repo(self, github_repo: str) -> str:
        # In packaged .exe releases with a pinned official repo, never allow untrusted repo override
        if is_frozen() and DEFAULT_GITHUB_REPO:
            repo = DEFAULT_GITHUB_REPO.strip().strip("/")
        else:
            repo = (github_repo or DEFAULT_GITHUB_REPO or "").strip().strip("/")
            repo = repo.replace("https://github.com/", "").replace("http://github.com/", "")
        if not repo or not _GITHUB_REPO_RE.match(repo):
            return ""
        return repo

    async def check_for_updates(self, github_repo: str) -> dict[str, Any]:
        repo = self._resolve_repo(github_repo)
        if not repo or "/" not in repo:
            return {
                "configured": False,
                "current_version": APP_VERSION,
                "update_available": False,
                "message": "Repositório GitHub para atualizações ainda não configurado (ex.: seu-usuario/plex-curator).",
            }

        url = f"https://api.github.com/repos/{repo}/releases/latest"
        async with httpx.AsyncClient(
            timeout=15.0,
            follow_redirects=True,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"PlexCurator/{APP_VERSION}",
            },
        ) as client:
            resp = await client.get(url)
            if resp.status_code == 404:
                return {
                    "configured": True,
                    "repo": repo,
                    "current_version": APP_VERSION,
                    "update_available": False,
                    "message": f"Nenhuma release publicada ainda em github.com/{repo}.",
                }
            resp.raise_for_status()
            rel = resp.json()

        latest_tag = str(rel.get("tag_name") or rel.get("name") or "").strip()
        assets = rel.get("assets") or []

        # Prefer Setup .exe -> portable .zip -> standalone .exe
        setup_asset = next((a for a in assets if "setup" in a["name"].lower() and a["name"].lower().endswith(".exe")), None)
        zip_asset = next((a for a in assets if a["name"].lower().endswith(".zip") and "win" in a["name"].lower()), None)
        exe_asset = next((a for a in assets if a["name"].lower().endswith(".exe")), None)
        chosen_asset = setup_asset or zip_asset or exe_asset
        checksum_asset = next((a for a in assets if "sha256" in a["name"].lower()), None)

        has_update = is_newer_version(latest_tag, APP_VERSION)
        result = {
            "configured": True,
            "repo": repo,
            "current_version": APP_VERSION,
            "latest_version": latest_tag.lstrip("vV"),
            "update_available": has_update,
            "release_name": rel.get("name") or latest_tag,
            "release_notes": rel.get("body") or "",
            "release_url": rel.get("html_url") or f"https://github.com/{repo}/releases",
            "published_at": rel.get("published_at"),
            "asset_name": chosen_asset["name"] if chosen_asset else None,
            "asset_url": chosen_asset["browser_download_url"] if chosen_asset else None,
            "asset_size_mb": round((chosen_asset.get("size") or 0) / (1024 * 1024), 1) if chosen_asset else None,
            "checksum_url": checksum_asset["browser_download_url"] if checksum_asset else None,
            "is_frozen": is_frozen(),
            "message": (
                f"Nova versão v{latest_tag.lstrip('vV')} disponível!"
                if has_update
                else f"Você já está na versão mais recente (v{APP_VERSION})."
            ),
        }
        self.last_check = result
        return result

    async def download_and_apply_update(self, github_repo: str) -> dict[str, Any]:
        info = await self.check_for_updates(github_repo)
        if not info.get("update_available"):
            return {"applied": False, "message": info.get("message", "Já está atualizado.")}
        if not info.get("asset_url") or not info.get("asset_name"):
            raise ValueError("Release no GitHub não contém arquivo instalador (.exe) ou pacote (.zip).")

        asset_name = str(info.get("asset_name") or "").strip()
        asset_url = str(info.get("asset_url") or "").strip()
        checksum_url = str(info.get("checksum_url") or "").strip()

        if not is_safe_update_asset_name(asset_name):
            raise ValueError(f"Nome de arquivo de atualização bloqueado por segurança: '{asset_name}'.")
        if not is_safe_github_download_url(asset_url):
            raise ValueError("URL do instalador de atualização bloqueada: domínio fora do GitHub oficial.")
        if not checksum_url or not is_safe_github_download_url(checksum_url):
            raise ValueError(
                "Atualização recusada por segurança: a release não contém SHA256SUMS.txt válido no GitHub."
            )

        updates_dir = (get_app_data_dir() / "updates").resolve()
        updates_dir.mkdir(parents=True, exist_ok=True)
        dest_file = (updates_dir / Path(asset_name).name).resolve()
        try:
            dest_file.relative_to(updates_dir)
        except ValueError:
            raise ValueError("Caminho de destino da atualização inválido.")

        async with httpx.AsyncClient(
            timeout=180.0,
            follow_redirects=True,
            headers={"User-Agent": f"PlexCurator/{APP_VERSION}"},
        ) as client:
            # MANDATORY SHA-256 checksum verification before ever executing a downloaded update!
            expected_sha: Optional[str] = None
            c_resp = await client.get(checksum_url)
            if not is_safe_github_download_url(str(c_resp.url)):
                raise ValueError("Redirecionamento inseguro ao baixar SHA256SUMS.txt.")
            c_resp.raise_for_status()
            for line in c_resp.text.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and Path(parts[-1].lstrip("*")).name == asset_name:
                    cand_hash = parts[0].strip()
                    if _SHA256_HEX_RE.match(cand_hash):
                        expected_sha = cand_hash.lower()
                        break

            if not expected_sha:
                raise ValueError(
                    f"Atualização recusada por segurança: hash SHA-256 de '{asset_name}' não encontrado em SHA256SUMS.txt."
                )

            async with client.stream("GET", asset_url) as resp:
                if not is_safe_github_download_url(str(resp.url)):
                    raise ValueError("Redirecionamento inseguro ao baixar o instalador.")
                resp.raise_for_status()
                with open(dest_file, "wb") as f:
                    async for chunk in resp.aiter_bytes(chunk_size=1024 * 256):
                        f.write(chunk)

        if not verify_sha256(dest_file, expected_sha):
            dest_file.unlink(missing_ok=True)
            raise ValueError("Falha na verificação SHA-256 do arquivo de atualização. Download descartado por segurança.")

        # Apply update on Windows
        if os.name == "nt":
            if dest_file.suffix.lower() == ".exe" and "setup" in dest_file.name.lower():
                # Silent Inno Setup upgrade & auto-restart
                subprocess.Popen(
                    [str(dest_file), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
                    creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
                )
                return {
                    "applied": True,
                    "restarting": True,
                    "downloaded_to": str(dest_file),
                    "message": f"Instalador v{info['latest_version']} verificado (SHA-256 OK) e iniciado! O Plex Curator será reiniciado automaticamente.",
                }

            if dest_file.suffix.lower() == ".zip" and is_frozen():
                install_dir = get_install_dir().resolve()
                validate_zip_members_safe(dest_file, install_dir)
                exe_path = Path(sys.executable).resolve()
                # Pass paths strictly via environment variables (zero shell/batch string interpolation!)
                ps_cmd = (
                    "$pidToWait = [int]$env:PC_UPD_PID; "
                    "while (Get-Process -Id $pidToWait -ErrorAction SilentlyContinue) { Start-Sleep -Seconds 1 }; "
                    "Expand-Archive -LiteralPath $env:PC_UPD_ZIP -DestinationPath $env:PC_UPD_DIR -Force; "
                    "Start-Process -FilePath $env:PC_UPD_EXE"
                )
                env = os.environ.copy()
                env["PC_UPD_PID"] = str(os.getpid())
                env["PC_UPD_ZIP"] = str(dest_file)
                env["PC_UPD_DIR"] = str(install_dir)
                env["PC_UPD_EXE"] = str(exe_path)
                subprocess.Popen(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
                    env=env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    | getattr(subprocess, "DETACHED_PROCESS", 0),
                )
                return {
                    "applied": True,
                    "restarting": True,
                    "downloaded_to": str(dest_file),
                    "message": f"Atualização v{info['latest_version']} verificada (SHA-256 OK)! Reiniciando aplicativo...",
                }

        return {
            "applied": True,
            "restarting": False,
            "downloaded_to": str(dest_file),
            "message": f"Atualização v{info['latest_version']} baixada em {dest_file}.",
        }

    async def refresh_remote_sources(
        self, github_repo: str = "", custom_url: str = ""
    ) -> Optional[dict[str, Any]]:
        """
        Fetch remote `sources.json` so public indexer endpoints can be updated dynamically
        without requiring a full .exe rebuild.
        """
        url = (custom_url or "").strip()
        if not url:
            repo = self._resolve_repo(github_repo)
            if repo and "/" in repo:
                url = f"https://raw.githubusercontent.com/{repo}/main/sources.json"
        if not url or not is_safe_remote_sources_url(url):
            return None

        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                r = await client.get(url)
                if not is_safe_remote_sources_url(str(r.url)):
                    return None
                if r.status_code == 200 and len(r.content) <= 512 * 1024:
                    data = r.json()
                    if isinstance(data, dict):
                        self.remote_sources = data
                        cache_file = get_app_data_dir() / "sources_cache.json"
                        cache_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
                        return data
        except Exception:
            pass
        return None
