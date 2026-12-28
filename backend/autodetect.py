from __future__ import annotations

import configparser
import json
import os
import plistlib
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional

from backend.config import AppConfig


def _detect_plex_macos(plist_path: Optional[Path] = None) -> dict[str, Any]:
    target = plist_path or (
        Path.home() / "Library" / "Preferences" / "com.plexapp.plexmediaserver.plist"
    )
    if not target.exists():
        return {
            "found": False,
            "message": "Preferências do Plex Media Server não encontradas em ~/Library/Preferences.",
        }
    try:
        with open(target, "rb") as f:
            data = plistlib.load(f)
        token = str((data or {}).get("PlexOnlineToken") or "").strip()
        if token:
            return {
                "found": True,
                "url": "http://127.0.0.1:32400",
                "token": token,
                "message": "Token do Plex detectado automaticamente nas Preferências do macOS.",
            }
    except Exception:
        pass
    return {
        "found": False,
        "message": "Token do Plex não encontrado em com.plexapp.plexmediaserver.plist.",
    }


def _detect_plex_windows() -> dict[str, Any]:
    if sys.platform == "darwin":
        return _detect_plex_macos()
    if os.name != "nt":
        return {"found": False, "message": "Use 'Entrar com Plex (1 clique)' para conectar sua conta."}
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Plex, Inc.\Plex Media Server") as key:
            token, _ = winreg.QueryValueEx(key, "PlexOnlineToken")
            token = str(token).strip()
            if token:
                return {
                    "found": True,
                    "url": "http://127.0.0.1:32400",
                    "token": token,
                    "message": "Token do Plex detectado automaticamente no Registro do Windows.",
                }
    except Exception:
        pass
    return {"found": False, "message": "Token do Plex não encontrado no Registro do Windows."}


def _prowlarr_config_candidates() -> list[Path]:
    if sys.platform == "darwin":
        return [
            Path.home() / "Library" / "Application Support" / "Prowlarr" / "config.xml",
            Path.home() / ".config" / "Prowlarr" / "config.xml",
        ]
    if os.name == "nt":
        return [Path(r"C:\ProgramData\Prowlarr\config.xml")]
    return [Path.home() / ".config" / "Prowlarr" / "config.xml"]


def _jackett_config_candidates() -> list[Path]:
    if sys.platform == "darwin":
        return [
            Path.home() / ".config" / "Jackett" / "ServerConfig.json",
            Path.home() / "Library" / "Application Support" / "Jackett" / "ServerConfig.json",
        ]
    if os.name == "nt":
        return [Path(r"C:\ProgramData\Jackett\ServerConfig.json")]
    return [Path.home() / ".config" / "Jackett" / "ServerConfig.json"]


def _detect_prowlarr_or_jackett(
    prowlarr_paths: Optional[list[Path]] = None,
    jackett_paths: Optional[list[Path]] = None,
) -> dict[str, Any]:
    # 1. Prowlarr
    for prowlarr_cfg in (prowlarr_paths if prowlarr_paths is not None else _prowlarr_config_candidates()):
        if prowlarr_cfg.exists():
            try:
                root = ET.parse(prowlarr_cfg).getroot()
                api_key = (root.findtext("ApiKey") or "").strip()
                port = (root.findtext("Port") or "9696").strip()
                if api_key:
                    return {
                        "found": True,
                        "provider": "prowlarr",
                        "url": f"http://127.0.0.1:{port}",
                        "api_key": api_key,
                        "message": f"Prowlarr detectado em http://127.0.0.1:{port}.",
                    }
            except Exception:
                pass

    # 2. Jackett
    for jackett_cfg in (jackett_paths if jackett_paths is not None else _jackett_config_candidates()):
        if jackett_cfg.exists():
            try:
                data = json.loads(jackett_cfg.read_text(encoding="utf-8"))
                api_key = str(data.get("APIKey") or "").strip()
                port = data.get("Port") or 9117
                if api_key:
                    return {
                        "found": True,
                        "provider": "jackett",
                        "url": f"http://127.0.0.1:{port}",
                        "api_key": api_key,
                        "message": f"Jackett detectado em http://127.0.0.1:{port}.",
                    }
            except Exception:
                pass

    return {
        "found": False,
        "message": "Prowlarr/Jackett não encontrados na máquina.",
    }


def _qbittorrent_ini_candidates() -> list[Path]:
    if sys.platform == "darwin":
        return [
            Path.home() / ".config" / "qBittorrent" / "qBittorrent.ini",
            Path.home() / "Library" / "Preferences" / "qBittorrent" / "qBittorrent.ini",
        ]
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        return [Path(appdata) / "qBittorrent" / "qBittorrent.ini"] if appdata else []
    return [Path.home() / ".config" / "qBittorrent" / "qBittorrent.ini"]


def _detect_qbittorrent(ini_candidates: Optional[list[Path]] = None) -> dict[str, Any]:
    candidates = ini_candidates if ini_candidates is not None else _qbittorrent_ini_candidates()
    ini_path = next((p for p in candidates if p.exists()), None)
    if not ini_path:
        return {"found": False, "message": "Configuração do qBittorrent não encontrada."}

    try:
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(ini_path, encoding="utf-8")
        prefs = parser["Preferences"] if "Preferences" in parser else {}
        enabled = str(prefs.get("WebUI\\Enabled", "false")).lower() == "true"
        port = str(prefs.get("WebUI\\Port", "8080")).strip() or "8080"
        username = str(prefs.get("WebUI\\Username", "admin")).strip() or "admin"
        localhost_auth = str(prefs.get("WebUI\\LocalHostAuth", "true")).lower() == "true"

        if not enabled:
            return {
                "found": True,
                "webui_enabled": False,
                "url": f"http://127.0.0.1:{port}",
                "username": username,
                "localhost_auth": localhost_auth,
                "message": "qBittorrent encontrado, mas a WebUI ainda está desativada nas opções do qBittorrent.",
            }

        return {
            "found": True,
            "webui_enabled": True,
            "url": f"http://127.0.0.1:{port}",
            "username": username,
            "localhost_auth": localhost_auth,
            "message": f"qBittorrent WebUI detectado em http://127.0.0.1:{port} (usuário: {username}).",
        }
    except Exception as exc:
        return {"found": False, "message": f"Erro ao ler qBittorrent.ini: {exc}"}


def autodetect_and_apply(cfg: AppConfig) -> tuple[AppConfig, dict[str, Any]]:
    updated = cfg.model_copy(deep=True)
    report: dict[str, Any] = {}

    plex_info = _detect_plex_windows()
    if plex_info.get("found"):
        updated.plex.url = plex_info["url"]
        updated.plex.token = plex_info["token"]
    report["plex"] = {
        "found": bool(plex_info.get("found")),
        "message": plex_info.get("message", ""),
    }

    idx_info = _detect_prowlarr_or_jackett()
    if idx_info.get("found"):
        updated.indexer.provider = idx_info["provider"]
        updated.indexer.url = idx_info["url"]
        updated.indexer.api_key = idx_info["api_key"]
    report["indexer"] = {
        "found": bool(idx_info.get("found")),
        "provider": idx_info.get("provider"),
        "message": idx_info.get("message", ""),
    }

    qb_info = _detect_qbittorrent()
    if qb_info.get("found"):
        updated.qbittorrent.url = qb_info["url"]
        updated.qbittorrent.username = qb_info["username"]
        if qb_info.get("webui_enabled") and not qb_info.get("localhost_auth", True):
            updated.qbittorrent.password = ""
    report["qbittorrent"] = {
        "found": bool(qb_info.get("found")),
        "webui_enabled": bool(qb_info.get("webui_enabled", False)),
        "localhost_auth": bool(qb_info.get("localhost_auth", True)),
        "message": qb_info.get("message", ""),
    }

    return updated, report
