from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import hmac
import os
from pathlib import Path
import secrets
import subprocess
import sys
from typing import Literal, Optional
import urllib.parse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel

from backend.autodetect import autodetect_and_apply
from backend.config import AppConfig, ConfigStore, apply_quality_preset, infer_quality_preset
from backend.database import Database
from backend.discover_client import HomeDiscoverService
from backend.image_optimizer import ImageOptimizerCache, choose_output_format, is_allowed_remote_image_url
from backend.models import EpisodeNeed, TorrentCandidate
from backend.orchestrator import CuratorOrchestrator, VpnRequiredError
from backend.plex_client import PlexClient
from backend.plex_oauth import PlexOAuthClient, is_local_https_url
from backend.qbittorrent_client import QBittorrentClient, is_valid_qbittorrent_executable
from backend.release_parser import parse_release_title
from backend.scorer import rank_candidates
from backend.torznab_client import TorznabClient
from backend.updater import AutoUpdater, is_safe_remote_sources_url
from backend.version import APP_VERSION, DEFAULT_GITHUB_REPO, get_platform_name, get_resource_path, is_frozen
from backend.vpn_check import check_vpn_status
from backend.windows_startup import is_system_startup_enabled, set_system_startup


def _raise_vpn_conflict(exc: VpnRequiredError) -> None:
    raise HTTPException(
        status_code=409,
        detail={
            "code": "VPN_REQUIRED",
            "message": str(exc),
            "vpn_connected": False,
        },
    )

_react_dist = get_resource_path("frontend") / "dist"
_legacy_frontend = get_resource_path("frontend-legacy")
FRONTEND_DIR = (
    _react_dist
    if (_react_dist / "index.html").exists()
    else (
        _legacy_frontend
        if (_legacy_frontend / "app.js").exists()
        else get_resource_path("frontend")
    )
)

config_store = ConfigStore()
db = Database()
orchestrator = CuratorOrchestrator(config_store, db)
home_service = HomeDiscoverService()
plex_oauth = PlexOAuthClient()
image_optimizer = ImageOptimizerCache()
updater = AutoUpdater()
_cached_library_roots: list[Path] = []


async def _background_loop() -> None:
    """Periodic monitor for qBittorrent completion & optional auto-scan mode."""
    last_auto_scan = 0.0
    while True:
        cfg = config_store.get()
        try:
            await orchestrator.sync_downloads_once()
        except Exception:
            pass

        indexer_ready = cfg.indexer.provider in ("direct", "qbittorrent") or bool(cfg.indexer.api_key.strip())
        if cfg.automation.mode == "auto" and cfg.plex.token and indexer_ready:
            now = asyncio.get_running_loop().time()
            interval = max(5, cfg.automation.scan_interval_minutes) * 60
            if (now - last_auto_scan) >= interval:
                last_auto_scan = now
                try:
                    await orchestrator.scan_plex_shows()
                    await orchestrator.analyze_all_needs(auto_download=True)
                except Exception as exc:
                    db.log("error", "automation", f"Erro no ciclo automático: {exc}")

        has_active = bool(db.list_active_jobs())
        sleep_seconds = 2.5 if has_active else max(10, cfg.automation.monitor_downloads_interval_seconds)
        await asyncio.sleep(sleep_seconds)


async def _maintenance_scheduler() -> None:
    """
    Runs Smart Episode Buffer (+2 episodes per watched) and 2-Day Watched Cleanup:
    1) Once after server startup (with configurable delay + Plex readiness check)
    2) Periodically 2x/day (every 12 hours by default)
    """
    cfg = config_store.get()
    delay = max(5, cfg.automation.startup_delay_seconds)
    orchestrator.next_maintenance_at = (
        datetime.now() + timedelta(seconds=delay)
    ).isoformat(timespec="seconds")
    await asyncio.sleep(delay)

    while True:
        cfg = config_store.get()
        if cfg.plex.token.strip():
            # Wait up to ~3 min for Plex Media Server to finish booting if needed
            plex_ready = False
            for _ in range(10):
                res = await PlexClient(cfg.plex).test_connection()
                if res.ok:
                    plex_ready = True
                    break
                await asyncio.sleep(20)

            if plex_ready:
                try:
                    await orchestrator.run_maintenance_cycle()
                except Exception as exc:
                    db.log("error", "maintenance", f"Erro no ciclo periódico: {exc}")
            else:
                db.log(
                    "warning",
                    "maintenance",
                    "Servidor Plex não respondeu após a espera inicial; nova tentativa no próximo ciclo.",
                )

        interval_hours = max(1, cfg.automation.buffer_check_interval_hours)
        orchestrator.next_maintenance_at = (
            datetime.now() + timedelta(hours=interval_hours)
        ).isoformat(timespec="seconds")
        await asyncio.sleep(interval_hours * 3600)


async def _maybe_auto_install_update(cfg: AppConfig) -> Optional[dict]:
    """
    When `auto_install_updates` is enabled (default), automatically download,
    verify SHA-256, and install the latest GitHub Release in packaged builds
    once no active downloads are running.
    """
    if not cfg.updates.auto_install_updates or not cfg.updates.github_repo:
        return None
    if not is_frozen():
        return None
    info = updater.last_check
    if not info or not info.get("update_available"):
        return None
    target_ver = str(info.get("latest_version") or "").strip()
    if not target_ver or updater.last_auto_install_version == target_ver:
        return None
    if db.list_active_jobs():
        db.log(
            "info",
            "update",
            f"Atualização v{target_ver} disponível — aguardando conclusão dos downloads ativos para instalar automaticamente.",
        )
        return {"deferred": True, "version": target_ver}

    updater.last_auto_install_version = target_ver
    db.log("info", "update", f"Baixando e instalando atualização automática v{target_ver}...")
    try:
        res = await updater.download_and_apply_update(cfg.updates.github_repo)
        db.log("info", "update", res.get("message", f"Atualização v{target_ver} iniciada."))
        if res.get("restarting"):
            asyncio.get_running_loop().call_later(1.2, lambda: os._exit(0))
        return res
    except Exception as exc:
        db.log("warning", "update", f"Falha na atualização automática v{target_ver}: {exc}")
        return {"applied": False, "error": str(exc)}


async def _updater_loop() -> None:
    """Silently check GitHub Releases + remote sources.json and auto-install when enabled."""
    await asyncio.sleep(15)
    while True:
        cfg = config_store.get()
        deferred = False
        try:
            await updater.refresh_remote_sources(
                github_repo=cfg.updates.github_repo,
                custom_url=cfg.updates.remote_sources_url,
            )
            if cfg.updates.auto_check_updates and cfg.updates.github_repo:
                await updater.check_for_updates(cfg.updates.github_repo)
                auto_res = await _maybe_auto_install_update(cfg)
                if auto_res and auto_res.get("deferred"):
                    deferred = True
        except Exception:
            pass
        # If deferred due to active downloads, re-check in 5 minutes; otherwise every 24h
        await asyncio.sleep(300 if deferred else 24 * 3600)


async def _prewarm_disks() -> None:
    """Pre-warm Plex library paths, disk inspection & embedded aria2c (VPN-safe resume on boot)."""
    global _cached_library_roots
    cfg = config_store.get()
    # Pre-warm embedded BitTorrent engine (libtorrent TCP+uTP or aria2 fallback) with VPN-safe socket binding
    try:
        if await orchestrator.resolve_download_engine() == "embedded":
            vpn = check_vpn_status(force_refresh=True)
            start_paused = bool(cfg.qbittorrent.require_vpn and not vpn.get("connected"))
            if getattr(orchestrator.embedded_engine, "engine_backend", "") == "libtorrent":
                await orchestrator.embedded_engine.ensure_running(
                    start_paused=start_paused,
                    vpn_ipv4=vpn.get("active_ipv4"),
                    require_vpn=bool(cfg.qbittorrent.require_vpn),
                )
            else:
                await orchestrator.embedded_engine.ensure_running(start_paused=start_paused)
            if db.list_active_jobs():
                await orchestrator.sync_downloads_once(force=True)
    except Exception:
        pass
    if not cfg.plex.token.strip():
        return
    try:
        libs = await PlexClient(cfg.plex).get_libraries(("show", "movie"))
        _cached_library_roots = [Path(l["path"]).resolve() for l in libs if l.get("path")]
        await orchestrator.refresh_disks()
        _cached_library_roots = [
            Path(d.library_path).resolve() for d in orchestrator.disks if d.is_local_allowed
        ] or _cached_library_roots
        # Silent background Plex show scan so Library is ready immediately without manual clicks
        try:
            await orchestrator.scan_plex_shows()
        except Exception:
            pass
    except Exception:
        pass


@asynccontextmanager
async def lifespan(_: FastAPI):
    task_dl = asyncio.create_task(_background_loop())
    task_maint = asyncio.create_task(_maintenance_scheduler())
    task_upd = asyncio.create_task(_updater_loop())
    task_warm = asyncio.create_task(_prewarm_disks())
    try:
        yield
    finally:
        for t in (task_dl, task_maint, task_upd, task_warm):
            t.cancel()
            try:
                await t
            except asyncio.CancelledError:
                pass
        orchestrator.embedded_engine.shutdown()
        await image_optimizer.close()


_SESSION_CSRF_TOKEN = secrets.token_urlsafe(32)
_SECRET_MASK = "••••••••"
_ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_MUTATING_METHODS = {"POST", "PUT", "DELETE", "PATCH"}
_ALLOWED_IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
_MAX_IMAGE_BYTES = 12 * 1024 * 1024

_CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' https: data:; "
    "frame-src https://www.youtube.com https://www.youtube-nocookie.com; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'self'"
)


def _extract_hostname(host_header: str) -> str:
    raw = (host_header or "").strip().lower()
    if not raw:
        return ""
    if raw.startswith("["):
        end = raw.find("]")
        return raw[1:end] if end != -1 else ""
    return raw.split(":", 1)[0]


def _is_allowed_origin(origin_header: str) -> bool:
    raw = (origin_header or "").strip()
    if not raw:
        return True
    try:
        parsed = urllib.parse.urlparse(raw)
    except Exception:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower()
    return host in _ALLOWED_LOCAL_HOSTS


def _mask_config(cfg: AppConfig) -> dict:
    data = cfg.model_dump()
    if data.get("plex", {}).get("token"):
        data["plex"]["token"] = _SECRET_MASK
    if data.get("indexer", {}).get("api_key"):
        data["indexer"]["api_key"] = _SECRET_MASK
    if data.get("qbittorrent", {}).get("password"):
        data["qbittorrent"]["password"] = _SECRET_MASK
    return data


def _is_masked_secret(value: str) -> bool:
    s = (value or "").strip()
    return bool(s) and (s == _SECRET_MASK or set(s) == {"•"})


app = FastAPI(title="Plex Curator", version=APP_VERSION, lifespan=lifespan)


@app.middleware("http")
async def _security_headers_middleware(request, call_next):
    # 1. Anti-DNS Rebinding: strictly validate Host header
    host_name = _extract_hostname(request.headers.get("host", ""))
    client_host = getattr(request.client, "host", "") if request.client else ""
    allowed_host = host_name in _ALLOWED_LOCAL_HOSTS or (
        host_name == "testserver" and client_host == "testclient"
    )
    if not allowed_host:
        return JSONResponse(
            status_code=403,
            content={"detail": "Acesso bloqueado: cabeçalho Host não autorizado."},
        )

    # 2. Anti-CSRF: validate Origin, Sec-Fetch-Site & per-session X-PC-Token on /api/*
    path = request.url.path or ""
    if path.startswith("/api/"):
        origin = request.headers.get("origin", "")
        if origin and not _is_allowed_origin(origin):
            return JSONResponse(
                status_code=403,
                content={"detail": "Acesso bloqueado: origem cross-site não autorizada."},
            )
        sec_fetch = (request.headers.get("sec-fetch-site") or "").strip().lower()
        if sec_fetch and sec_fetch not in ("same-origin", "none"):
            return JSONResponse(
                status_code=403,
                content={"detail": "Acesso bloqueado: requisição externa não autorizada."},
            )
        if request.method.upper() in _MUTATING_METHODS:
            req_token = request.headers.get("x-pc-token", "")
            if not req_token or not hmac.compare_digest(req_token, _SESSION_CSRF_TOKEN):
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Token de segurança inválido ou ausente. Recarregue a página (F5)."},
                )

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    # YouTube embedded players require a valid origin Referer (strict-origin-when-cross-origin);
    # 'no-referrer' triggers YouTube Error 153 ("Video player configuration error").
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Content-Security-Policy", _CSP_HEADER)
    return response


if (FRONTEND_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR / "assets")), name="assets")
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
async def serve_index():
    index_path = FRONTEND_DIR / "index.html"
    html = index_path.read_text(encoding="utf-8")
    meta_tag = f'<meta name="pc-csrf" content="{_SESSION_CSRF_TOKEN}" />'
    if "</head>" in html:
        html = html.replace("</head>", f"  {meta_tag}\n</head>", 1)
    else:
        html = meta_tag + html
    resp = HTMLResponse(content=html, headers={"Cache-Control": "no-store"})
    resp.set_cookie(
        key="pc_csrf",
        value=_SESSION_CSRF_TOKEN,
        httponly=False,
        samesite="strict",
        path="/",
    )
    return resp


# --- Status & Config ---
@app.get("/api/status")
async def get_status():
    cfg = config_store.get()
    active_engine = await orchestrator.resolve_download_engine()
    vpn = check_vpn_status()
    startup_enabled = is_system_startup_enabled()
    return {
        "version": APP_VERSION,
        "platform": get_platform_name(),
        "onboarding_completed": cfg.onboarding_completed or bool(cfg.plex.token.strip()),
        "quality_preset": cfg.quality.quality_preset,
        "preferred_resolution": cfg.quality.preferred_resolution,
        "active_engine": active_engine,
        "embedded_backend": getattr(orchestrator.embedded_engine, "engine_backend", "aria2"),
        "vpn": {
            "connected": bool(vpn.get("connected")),
            "active_name": vpn.get("active_name"),
            "active_ipv4": vpn.get("active_ipv4"),
            "message": vpn.get("message", ""),
            "require_vpn": bool(cfg.qbittorrent.require_vpn),
        },
        "windows_startup": startup_enabled,
        "system_startup": startup_enabled,
        "update_info": updater.last_check,
        "last_scan_at": orchestrator.last_scan_at,
        "last_maintenance_at": orchestrator.last_maintenance_at,
        "next_maintenance_at": orchestrator.next_maintenance_at,
        "watched_shows_count": len(orchestrator.watched_shows),
        "needs_count": sum(len(s.needs) for s in orchestrator.watched_shows),
        "analyses_count": len(orchestrator.analyses),
        "disks_allowed": len([d for d in orchestrator.disks if d.is_local_allowed]),
        "disks_blocked": len([d for d in orchestrator.disks if not d.is_local_allowed]),
        "active_jobs": len(db.list_active_jobs()),
        "pending_cleanup_count": len(db.list_cleanup_items(status="pending")),
        "tracked_series_count": len(db.list_tracked_series()),
        "mode": cfg.automation.mode,
        "configured": {
            "plex": bool(cfg.plex.token.strip()),
            "indexer": cfg.indexer.provider in ("direct", "qbittorrent") or bool(cfg.indexer.api_key.strip()),
            "qbittorrent": active_engine == "embedded" or bool(cfg.qbittorrent.url.strip()),
        },
    }


@app.get("/api/config")
async def get_config():
    return _mask_config(config_store.get())


@app.put("/api/config")
async def update_config(new_cfg: AppConfig):
    existing = config_store.get()
    # Preserve stored secrets when the UI sends back the masked placeholder
    if _is_masked_secret(new_cfg.plex.token):
        new_cfg.plex.token = existing.plex.token
    if _is_masked_secret(new_cfg.indexer.api_key):
        new_cfg.indexer.api_key = existing.indexer.api_key
    if _is_masked_secret(new_cfg.qbittorrent.password):
        new_cfg.qbittorrent.password = existing.qbittorrent.password

    # Security: validate qBittorrent executable_path (must be local qBittorrent binary/app, never arbitrary binaries/UNC)
    if new_cfg.qbittorrent.executable_path.strip():
        if not is_valid_qbittorrent_executable(new_cfg.qbittorrent.executable_path):
            expected_app = "qBittorrent.app ou qbittorrent" if sys.platform == "darwin" else "qbittorrent.exe"
            raise HTTPException(
                status_code=400,
                detail=f"Caminho do executável do qBittorrent inválido: informe um arquivo local '{expected_app}' válido.",
            )

    # Security: validate remote_sources_url against SSRF
    if new_cfg.updates.remote_sources_url.strip():
        if not is_safe_remote_sources_url(new_cfg.updates.remote_sources_url):
            raise HTTPException(
                status_code=400,
                detail="URL de fontes remotas bloqueada por segurança (use apenas HTTPS público do GitHub).",
            )

    # Security: in packaged .exe releases with a pinned official repo, lock github_repo against tampering
    if is_frozen() and DEFAULT_GITHUB_REPO:
        new_cfg.updates.github_repo = DEFAULT_GITHUB_REPO

    # Keep quality_preset & preferred_resolution synchronized if edited in advanced settings
    if not new_cfg.quality.prefer_2160p and new_cfg.quality.preferred_resolution == 2160:
        new_cfg.quality.preferred_resolution = 1080
    elif new_cfg.quality.prefer_2160p and new_cfg.quality.preferred_resolution != 2160:
        new_cfg.quality.preferred_resolution = 2160
    new_cfg.quality.quality_preset = infer_quality_preset(new_cfg.quality)

    saved = config_store.save(new_cfg)
    db.log("info", "config", "Configurações atualizadas.")
    return _mask_config(saved)


@app.post("/api/config/autodetect")
async def autodetect_config():
    updated, report = autodetect_and_apply(config_store.get())
    saved = config_store.save(updated)
    db.log("info", "config", "Auto-detecção executada na máquina local.", report)
    return {"config": _mask_config(saved), "report": report}


async def _try_heal_plex_connection(cfg: AppConfig) -> AppConfig:
    """
    If the saved Plex URL fails to connect (e.g. *.plex.direct blocked by router DNS rebinding
    or Plex switched to HTTPS/new LAN IP), re-discover the working server URL via plex.tv/resources
    and persist it automatically so the user's library loads cleanly!
    """
    if not cfg.plex.token.strip():
        return cfg
    try:
        info = await plex_oauth.discover_best_server(cfg.plex.token.strip(), "plex-curator-heal")
        if info.get("reachable") and info.get("url"):
            new_url = str(info["url"]).rstrip("/")
            new_tok = str(info.get("token") or cfg.plex.token).strip()
            if new_url != cfg.plex.url.rstrip("/") or new_tok != cfg.plex.token.strip():
                cfg.plex.url = new_url
                cfg.plex.token = new_tok
                config_store.save(cfg)
                home_service.invalidate_cache()
                db.log("info", "plex", f"Conexão Plex reparada automaticamente para {new_url} ({info.get('name')}).")
    except Exception:
        pass
    return config_store.get()


@app.post("/api/test/plex")
async def test_plex():
    cfg = config_store.get()
    res = await PlexClient(cfg.plex).test_connection()
    if not res.ok and cfg.plex.token.strip():
        healed = await _try_heal_plex_connection(cfg)
        res = await PlexClient(healed.plex).test_connection()
    return res.model_dump()


@app.post("/api/plex/rediscover")
async def rediscover_plex_server():
    """Actively re-probe localhost (HTTP/HTTPS), LAN IPs and plex.tv/resources to fix Plex connectivity."""
    cfg = config_store.get()
    if not cfg.plex.token.strip():
        raise HTTPException(status_code=400, detail="Faça login na sua conta Plex primeiro.")
    info = await plex_oauth.discover_best_server(cfg.plex.token.strip(), "plex-curator-rediscover")
    if info.get("reachable") and info.get("url"):
        cfg.plex.url = str(info["url"]).rstrip("/")
        if info.get("token"):
            cfg.plex.token = str(info["token"]).strip()
        config_store.save(cfg)
        home_service.invalidate_cache()
        try:
            await orchestrator.refresh_disks()
            await orchestrator.scan_plex_shows()
        except Exception:
            pass
        db.log("info", "plex", f"Servidor Plex reconectado em {cfg.plex.url} ({info.get('name')}).")
        return {
            "ok": True,
            "reachable": True,
            "server_name": info.get("name"),
            "server_url": cfg.plex.url,
            "message": f"Conectado ao servidor Plex '{info.get('name')}' em {cfg.plex.url}!",
        }
    return {
        "ok": False,
        "reachable": False,
        "server_name": info.get("name"),
        "server_url": info.get("url") or cfg.plex.url,
        "message": (
            "Não encontramos um Plex Media Server respondendo neste computador ou rede. "
            "Verifique se o Plex Media Server está instalado e aberto (ícone ao lado do relógio)."
        ),
    }


@app.post("/api/test/indexer")
async def test_indexer():
    cfg = config_store.get()
    return (await TorznabClient(cfg.indexer, qb_settings=cfg.qbittorrent).test_connection()).model_dump()


@app.post("/api/test/qbittorrent")
async def test_qbittorrent():
    cfg = config_store.get()
    return (await QBittorrentClient(cfg.qbittorrent).test_connection()).model_dump()


@app.post("/api/test/embedded")
async def test_embedded_engine():
    return (await orchestrator.embedded_engine.test_connection()).model_dump()


# --- Plex OAuth PIN Login, Onboarding Wizard, Updates & Windows Startup ---
@app.post("/api/plex/oauth/start")
async def start_plex_oauth():
    try:
        return await plex_oauth.start_pin_login()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Erro ao iniciar login Plex: {exc}")


@app.get("/api/plex/oauth/poll/{pin_id}")
async def poll_plex_oauth(pin_id: int):
    try:
        res = await plex_oauth.poll_pin(pin_id)
        if res.get("authorized"):
            cfg = config_store.get()
            cfg.plex.token = res["token"]
            cfg.plex.url = res["server_url"]
            config_store.save(cfg)
            home_service.invalidate_cache()
            reachable = bool(res.get("reachable", False))
            if reachable:
                async def _post_oauth_warm() -> None:
                    try:
                        await orchestrator.refresh_disks()
                        await orchestrator.scan_plex_shows()
                    except Exception:
                        pass
                asyncio.create_task(_post_oauth_warm())
            db.log(
                "info",
                "plex",
                f"Conectado via login Plex OAuth ao servidor '{res.get('server_name')}' ({res.get('server_url')}, online={reachable}).",
            )
            return {
                "authorized": True,
                "reachable": reachable,
                "server_name": res.get("server_name"),
                "server_url": res.get("server_url"),
            }
        return {"authorized": False}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class OnboardingCompleteRequest(BaseModel):
    tv_brand: str = "samsung"  # "samsung" | "other"
    quality_preset: str = "4k_hdr"  # "4k_hdr" | "4k_remux" | "1080p" | "720p" (plus legacy aliases)
    enable_cleanup: bool = True
    download_engine: str = "auto"  # "auto" | "embedded" | "qbittorrent"
    enable_windows_startup: bool = True
    require_vpn: Optional[bool] = None


@app.post("/api/onboarding/complete")
async def complete_onboarding(req: OnboardingCompleteRequest):
    cfg = config_store.get()
    cfg.tv_brand = "samsung" if req.tv_brand == "samsung" else "other"
    cfg.quality.block_dovi_only = cfg.tv_brand == "samsung"
    applied_preset = apply_quality_preset(cfg, req.quality_preset)
    cfg.automation.enable_watched_cleanup = req.enable_cleanup
    if req.download_engine in ("auto", "embedded", "qbittorrent"):
        cfg.qbittorrent.engine = req.download_engine
    if req.require_vpn is not None:
        cfg.qbittorrent.require_vpn = req.require_vpn
    cfg.onboarding_completed = True
    config_store.save(cfg)

    try:
        set_system_startup(req.enable_windows_startup)
    except Exception:
        pass

    db.log("info", "config", f"Configuração inicial concluída (TV: {cfg.tv_brand}, Qualidade: {applied_preset}, Motor: {cfg.qbittorrent.engine}).")
    return {"ok": True, "config": _mask_config(cfg)}


@app.get("/api/update/check")
async def check_updates():
    cfg = config_store.get()
    try:
        return await updater.check_for_updates(cfg.updates.github_repo)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Erro ao verificar atualizações: {exc}")


@app.post("/api/update/apply")
async def apply_update():
    cfg = config_store.get()
    try:
        res = await updater.download_and_apply_update(cfg.updates.github_repo)
        if res.get("restarting"):
            # Schedule clean process exit after returning HTTP response so updater can replace files
            asyncio.get_running_loop().call_later(1.2, lambda: os._exit(0))
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Erro ao atualizar: {exc}")


class StartupToggleRequest(BaseModel):
    enabled: bool


@app.get("/api/system/startup")
async def get_startup_status():
    return {"enabled": is_system_startup_enabled(), "platform": get_platform_name()}


@app.get("/api/system/vpn")
async def get_vpn_status():
    cfg = config_store.get()
    vpn = check_vpn_status(force_refresh=True)
    return {**vpn, "require_vpn": bool(cfg.qbittorrent.require_vpn)}


@app.post("/api/system/startup")
async def toggle_startup(req: StartupToggleRequest):
    try:
        enabled = set_system_startup(req.enabled)
        return {"enabled": enabled, "platform": get_platform_name()}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class OpenFolderRequest(BaseModel):
    path: str


@app.post("/api/system/open-folder")
async def open_folder_in_explorer(req: OpenFolderRequest):
    raw_path = (req.path or "").strip()
    if not raw_path:
        raise HTTPException(status_code=400, detail="Caminho não informado.")

    target = Path(raw_path)
    # If the file was moved/deleted, fall back to its existing parent directory
    if not target.exists() and target.parent.exists():
        target = target.parent
    if not target.exists():
        raise HTTPException(status_code=404, detail=f"Pasta ou arquivo não encontrado: {raw_path}")

    # Security check: only allow opening paths inside configured local Plex library folders
    # Uses pre-warmed cache (no slow PowerShell WMI call on click!)
    global _cached_library_roots
    if orchestrator.disks:
        allowed_roots = [Path(d.library_path).resolve() for d in orchestrator.disks if d.is_local_allowed]
    elif _cached_library_roots:
        allowed_roots = list(_cached_library_roots)
    else:
        allowed_roots = []
        cfg = config_store.get()
        if cfg.plex.token.strip():
            try:
                libs = await PlexClient(cfg.plex).get_libraries(("show", "movie"))
                allowed_roots = [Path(l["path"]).resolve() for l in libs if l.get("path")]
                _cached_library_roots = list(allowed_roots)
            except Exception:
                pass
    resolved = target.resolve()
    if not allowed_roots:
        raise HTTPException(
            status_code=403,
            detail="Abertura bloqueada: nenhuma biblioteca local do Plex validada no momento.",
        )
    inside = False
    for root in allowed_roots:
        try:
            resolved.relative_to(root)
            inside = True
            break
        except ValueError:
            continue
    if not inside:
        raise HTTPException(
            status_code=403,
            detail="Abertura bloqueada: caminho fora das bibliotecas locais do Plex.",
        )

    if target.is_symlink() or resolved.is_symlink():
        raise HTTPException(status_code=403, detail="Abertura bloqueada: links simbólicos não são permitidos.")
    if os.name == "nt":
        if resolved.is_file():
            # Pass argument list directly (never shell string interpolation!)
            subprocess.Popen(["explorer.exe", f"/select,{resolved}"])
        elif resolved.is_dir():
            os.startfile(str(resolved))
    elif sys.platform == "darwin":
        if resolved.is_file():
            subprocess.Popen(["open", "-R", str(resolved)])
        elif resolved.is_dir():
            subprocess.Popen(["open", str(resolved)])
    else:
        open_target = resolved if resolved.is_dir() else resolved.parent
        subprocess.Popen(["xdg-open", str(open_target)])
    return {"ok": True, "opened": str(resolved)}


# --- Plex Shows & Analysis ---
@app.get("/api/shows")
async def list_shows():
    return {
        "last_scan_at": orchestrator.last_scan_at,
        "shows": [s.model_dump() for s in orchestrator.watched_shows],
    }


@app.post("/api/shows/scan")
async def scan_shows():
    try:
        shows = await orchestrator.scan_plex_shows()
        return {
            "last_scan_at": orchestrator.last_scan_at,
            "shows": [s.model_dump() for s in shows],
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/analyses")
async def list_analyses():
    return {
        "analyses": [a.model_dump() for a in orchestrator.analyses.values()],
    }


@app.post("/api/analyze/episode")
async def analyze_episode(need: EpisodeNeed):
    res = await orchestrator.analyze_need(need)
    return res.model_dump()


@app.post("/api/shows/download-episode")
async def download_episode_direct(need: EpisodeNeed, allow_without_vpn: bool = False):
    try:
        return await orchestrator.download_episode_directly(need, allow_without_vpn=allow_without_vpn)
    except VpnRequiredError as exc:
        _raise_vpn_conflict(exc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class DownloadNextShowRequest(BaseModel):
    show_rating_key: str
    max_episodes: int = 3
    allow_without_vpn: bool = False


@app.post("/api/shows/download-next")
async def download_next_for_show(req: DownloadNextShowRequest):
    try:
        return await orchestrator.download_next_for_show(
            show_rating_key=req.show_rating_key,
            max_episodes=req.max_episodes,
            allow_without_vpn=req.allow_without_vpn,
        )
    except VpnRequiredError as exc:
        _raise_vpn_conflict(exc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/analyze/all")
async def analyze_all(auto_download: bool = False):
    try:
        results = await orchestrator.analyze_all_needs(auto_download=auto_download)
        return {"count": len(results), "analyses": [r.model_dump() for r in results]}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class DownloadApprovalRequest(BaseModel):
    need_key: str
    candidate_id: Optional[str] = None
    disk_path: Optional[str] = None
    allow_without_vpn: bool = False


@app.post("/api/downloads/start")
async def start_download(req: DownloadApprovalRequest):
    analysis = orchestrator.analyses.get(req.need_key)
    if not analysis:
        raise HTTPException(status_code=404, detail="Análise não encontrada. Execute a análise primeiro.")

    candidate: Optional[TorrentCandidate] = None
    if req.candidate_id:
        candidate = next((c for c in analysis.candidates if c.id == req.candidate_id), None)
    else:
        candidate = analysis.recommended

    if not candidate:
        raise HTTPException(status_code=400, detail="Nenhum candidato válido selecionado.")

    disk = None
    if req.disk_path:
        disk = next((d for d in orchestrator.disks if d.library_path == req.disk_path), None)
    elif analysis.disk_selection and analysis.disk_selection.selected:
        disk = analysis.disk_selection.selected

    if not disk:
        raise HTTPException(status_code=400, detail="Nenhum disco local válido selecionado.")

    try:
        job = await orchestrator.start_download(
            analysis.need,
            candidate,
            disk,
            allow_without_vpn=req.allow_without_vpn,
        )
        return job.model_dump()
    except VpnRequiredError as exc:
        _raise_vpn_conflict(exc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/downloads")
async def list_downloads(live: bool = False):
    if live and db.list_active_jobs():
        try:
            await orchestrator.sync_downloads_once()
        except Exception:
            pass
    return {"jobs": [j.model_dump() for j in db.list_jobs(100)]}


@app.post("/api/downloads/sync")
async def sync_downloads():
    jobs = await orchestrator.sync_downloads_once(force=True)
    return {"synced": len(jobs), "jobs": [j.model_dump() for j in db.list_jobs(100)]}


@app.post("/api/downloads/{job_id}/cancel")
async def cancel_download(job_id: str):
    try:
        job = await orchestrator.cancel_job(job_id)
        return job.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/downloads/{job_id}/alternatives")
async def get_download_alternatives(job_id: str):
    try:
        return await orchestrator.get_job_alternatives(job_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class ResumeJobRequest(BaseModel):
    allow_without_vpn: bool = False


@app.post("/api/downloads/{job_id}/pause")
async def pause_download(job_id: str):
    try:
        job = await orchestrator.pause_job(job_id)
        return job.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/downloads/{job_id}/resume")
async def resume_download(job_id: str, req: ResumeJobRequest):
    try:
        job = await orchestrator.resume_job(job_id, allow_without_vpn=req.allow_without_vpn)
        return job.model_dump()
    except VpnRequiredError as exc:
        _raise_vpn_conflict(exc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/downloads/{job_id}/restart")
async def restart_download(job_id: str, req: ResumeJobRequest):
    try:
        job = await orchestrator.restart_job(job_id, allow_without_vpn=req.allow_without_vpn)
        return job.model_dump()
    except VpnRequiredError as exc:
        _raise_vpn_conflict(exc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class SwitchVersionRequest(BaseModel):
    candidate_id: str
    allow_without_vpn: bool = False


@app.post("/api/downloads/{job_id}/switch-version")
async def switch_download_version(job_id: str, req: SwitchVersionRequest):
    try:
        job = await orchestrator.switch_job_version(
            job_id, req.candidate_id, allow_without_vpn=req.allow_without_vpn
        )
        return job.model_dump()
    except VpnRequiredError as exc:
        _raise_vpn_conflict(exc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/inbox")
async def get_smart_inbox():
    data = orchestrator.build_inbox_summary()
    data["update_info"] = updater.last_check
    return data


class QuickPresetRequest(BaseModel):
    quality_preset: Optional[str] = None  # "4k_hdr" | "4k_remux" | "1080p" | "720p" (plus legacy aliases)
    preset: Optional[str] = None          # Backward-compatible alias for quality_preset
    tv_brand: Optional[str] = None        # "samsung" | "other"
    download_engine: Optional[str] = None  # "auto" | "embedded" | "qbittorrent"
    mode: Optional[str] = None            # "auto" | "manual"
    require_vpn: Optional[bool] = None
    enable_watched_cleanup: Optional[bool] = None
    enable_smart_buffer: Optional[bool] = None
    auto_pick_best_torrent: Optional[bool] = None
    auto_install_updates: Optional[bool] = None
    auto_check_updates: Optional[bool] = None


@app.post("/api/config/preset")
async def apply_quick_preset(req: QuickPresetRequest):
    cfg = config_store.get().model_copy(deep=True)
    if req.tv_brand in ("samsung", "other"):
        cfg.tv_brand = req.tv_brand
        cfg.quality.block_dovi_only = req.tv_brand == "samsung"
    requested_preset = req.quality_preset or req.preset
    applied_preset: Optional[str] = None
    if requested_preset:
        applied_preset = apply_quality_preset(cfg, requested_preset)
    if req.download_engine in ("auto", "embedded", "qbittorrent"):
        cfg.qbittorrent.engine = req.download_engine
    if req.require_vpn is not None:
        cfg.qbittorrent.require_vpn = req.require_vpn
    if req.mode in ("auto", "manual"):
        cfg.automation.mode = req.mode
    if req.enable_watched_cleanup is not None:
        cfg.automation.enable_watched_cleanup = req.enable_watched_cleanup
    if req.enable_smart_buffer is not None:
        cfg.automation.enable_smart_buffer = req.enable_smart_buffer
    if req.auto_pick_best_torrent is not None:
        cfg.automation.auto_pick_best_torrent = req.auto_pick_best_torrent
    if req.auto_install_updates is not None:
        cfg.updates.auto_install_updates = req.auto_install_updates
    if req.auto_check_updates is not None:
        cfg.updates.auto_check_updates = req.auto_check_updates
    saved = config_store.save(cfg)
    db.log("info", "config", f"Perfil rápido atualizado ({applied_preset or 'ajustes'}).")
    return _mask_config(saved)


# --- Disks & Benchmarks ---
@app.get("/api/disks")
async def list_disks():
    return {"disks": [d.model_dump() for d in orchestrator.disks]}


@app.post("/api/disks/refresh")
async def refresh_disks():
    try:
        disks = await orchestrator.refresh_disks()
        return {"disks": [d.model_dump() for d in disks]}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class BenchmarkRequest(BaseModel):
    library_path: str


@app.post("/api/disks/benchmark")
async def benchmark_disk(req: BenchmarkRequest):
    cfg = config_store.get()
    disk = next((d for d in orchestrator.disks if d.library_path == req.library_path), None)
    if not disk:
        raise HTTPException(status_code=404, detail="Disco da biblioteca não encontrado.")
    try:
        updated = await asyncio.to_thread(
            orchestrator.disk_manager.benchmark_disk,
            disk,
            cfg.disks.benchmark_size_mb,
        )
        orchestrator.disk_manager._score_disks(orchestrator.disks, cfg.disks)
        db.log(
            "info",
            "disks",
            f"Benchmark concluído em {updated.drive_root}: Leitura {updated.read_mb_s} MB/s · Escrita {updated.write_mb_s} MB/s",
        )
        return {"disk": updated.model_dump(), "disks": [d.model_dump() for d in orchestrator.disks]}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- Scorer Simulator (lets user test Samsung HDR + size/seeders scoring live!) ---
class SimulatorCandidateInput(BaseModel):
    title: str
    size_gb: float
    seeders: int


class SimulatorRequest(BaseModel):
    show_title: str = "The Last of Us"
    season: int = 2
    episode: int = 3
    runtime_minutes: float = 55.0
    candidates: list[SimulatorCandidateInput]


@app.post("/api/simulator/score")
async def simulate_scoring(req: SimulatorRequest):
    cfg = config_store.get()
    need = EpisodeNeed(
        show_title=req.show_title,
        show_rating_key="sim",
        library_section_id="1",
        library_title="Simulação",
        season=req.season,
        episode=req.episode,
        runtime_minutes=req.runtime_minutes,
        need_type="missing",
    )
    cands = [
        TorrentCandidate(
            id=f"sim-{i}",
            title=item.title,
            indexer="Simulador",
            size_bytes=int(item.size_gb * (1024 ** 3)),
            size_gb=item.size_gb,
            seeders=item.seeders,
            parsed=parse_release_title(item.title),
        )
        for i, item in enumerate(req.candidates, start=1)
    ]
    ranked, recommended = rank_candidates(cands, need, cfg.quality)
    return {
        "recommended": recommended.model_dump() if recommended else None,
        "candidates": [c.model_dump() for c in ranked],
    }


@app.get("/api/logs")
async def get_logs():
    return {"logs": db.list_logs(100)}


# --- Home Recommendations, Local Plex Poster Proxy & YouTube Trailers ---
@app.get("/api/home")
async def get_home_feed(refresh: bool = False):
    cfg = config_store.get()
    if not cfg.plex.token.strip():
        raise HTTPException(
            status_code=400,
            detail="Configure o Plex na aba Ajustes para carregar a página inicial.",
        )
    try:
        return await home_service.get_home_feed(cfg.plex, force_refresh=refresh)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao montar o Início: {exc}")


@app.get("/api/explore")
async def get_explore_recommendations(
    page: int = Query(1, ge=1),
    media_type: str = Query("all"),
    collection: str = Query("recommended"),
    genre: str = Query(""),
    sort: str = Query("recommended"),
    min_rating: float = Query(0.0, ge=0.0, le=9.5),
    page_size: int = Query(24, ge=12, le=48),
):
    cfg = config_store.get()
    try:
        return await home_service.get_explore_page(
            cfg.plex,
            page=page,
            media_type=media_type if media_type in ("all", "show", "movie") else "all",
            collection=collection,
            genre=genre,
            sort=sort,
            min_rating=min_rating,
            page_size=page_size,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao carregar mais recomendações: {exc}")


@app.get("/api/details")
async def get_rich_details(
    title: str = Query(..., min_length=1),
    media_type: str = Query("movie"),
    year: Optional[int] = None,
    rating_key: Optional[str] = None,
    guid_id: Optional[str] = None,
    original_title: Optional[str] = None,
    imdb_id: Optional[str] = None,
):
    cfg = config_store.get()
    try:
        return await home_service.get_rich_item_details(
            plex_cfg=cfg.plex,
            title=title,
            media_type=media_type if media_type in ("movie", "show") else "movie",
            year=year,
            rating_key=rating_key,
            guid_id=guid_id,
            original_title=original_title,
            imdb_id=imdb_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Erro ao carregar detalhes: {exc}")


@app.get("/api/details/season")
async def get_details_season_episodes(
    season_key: str = Query(..., min_length=1),
    show_title: str = Query(""),
    season_number: int = Query(1, ge=0),
):
    cfg = config_store.get()
    try:
        episodes = await home_service.get_season_episodes(
            plex_cfg=cfg.plex,
            season_key=season_key,
            show_title=show_title,
            season_number=season_number,
        )
        return {"season_key": season_key, "season_number": season_number, "episodes": episodes}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Erro ao carregar episódios da temporada: {exc}")


@app.get("/api/search")
async def unified_search(q: str = Query(..., min_length=1)):
    cfg = config_store.get()
    try:
        # Collect titles the user previously watched & deleted via cleanup queue
        import re as _re
        cleaned_titles = set()
        for item in db.list_cleanup_items(limit=300):
            if item.status == "deleted":
                base = item.series_title or item.title
                cleaned_titles.add(_re.sub(r"[^a-z0-9]", "", base.lower()))
        return await home_service.search_unified(cfg.plex, q, cleaned_titles=cleaned_titles)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Erro na busca: {exc}")


@app.get("/api/trailer")
async def get_trailer(
    title: str = Query(..., min_length=1),
    year: Optional[int] = None,
    media_type: str = "movie",
):
    return await home_service.find_youtube_trailer(
        title=title, year=year, media_type=media_type
    )


_ALLOWED_PLEX_IMAGE_PREFIXES = ("/library/metadata/", "/library/sections/", "/photo/")


@app.get("/api/plex/image")
async def proxy_plex_image(
    request: Request,
    path: str = Query(..., min_length=1),
    w: int = Query(360, ge=64, le=1920),
    h: int = Query(540, ge=64, le=1920),
    fit: Literal["contain", "cover"] = Query("contain"),
):
    if (
        not path.startswith(_ALLOWED_PLEX_IMAGE_PREFIXES)
        or ".." in path
        or "?" in path
        or "#" in path
        or "\\" in path
    ):
        raise HTTPException(status_code=400, detail="Caminho de imagem inválido.")
    cfg = config_store.get()
    if not cfg.plex.token.strip():
        raise HTTPException(status_code=400, detail="Plex não configurado.")

    fmt = choose_output_format(request.headers.get("accept"))
    try:
        content, media_type, etag = await image_optimizer.get_or_fetch_plex(
            plex_url=cfg.plex.url,
            token=cfg.plex.token.strip(),
            path=path,
            width=w,
            height=h,
            fit=fit,
            fmt=fmt,
            verify_ssl=not is_local_https_url(cfg.plex.url),
        )
        if request.headers.get("if-none-match") == etag:
            return Response(
                status_code=304,
                headers={
                    "ETag": etag,
                    "Cache-Control": "public, max-age=604800, immutable",
                    "Vary": "Accept",
                },
            )
        return Response(
            content=content,
            media_type=media_type,
            headers={
                "ETag": etag,
                "Cache-Control": "public, max-age=604800, immutable",
                "Vary": "Accept",
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=415, detail=str(exc))
    except OverflowError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=404, detail="Pôster indisponível.")


@app.get("/api/image/proxy")
async def proxy_optimized_image(
    request: Request,
    url: str = Query(..., min_length=8, max_length=2048),
    w: int = Query(360, ge=64, le=1920),
    h: int = Query(540, ge=64, le=1920),
    fit: Literal["contain", "cover"] = Query("contain"),
):
    if not is_allowed_remote_image_url(url):
        raise HTTPException(status_code=400, detail="Origem de imagem não permitida.")

    fmt = choose_output_format(request.headers.get("accept"))
    try:
        content, media_type, etag = await image_optimizer.get_or_fetch_remote(
            url,
            width=w,
            height=h,
            fit=fit,
            fmt=fmt,
        )
        if request.headers.get("if-none-match") == etag:
            return Response(
                status_code=304,
                headers={
                    "ETag": etag,
                    "Cache-Control": "public, max-age=604800, immutable",
                    "Vary": "Accept",
                },
            )
        return Response(
            content=content,
            media_type=media_type,
            headers={
                "ETag": etag,
                "Cache-Control": "public, max-age=604800, immutable",
                "Vary": "Accept",
            },
        )
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=415, detail=str(exc))
    except OverflowError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=404, detail="Imagem indisponível.")


# --- Home Download Launcher, Top-3 Picker, Smart Buffer & 2-Day Cleanup ---
class HomeDownloadRequest(BaseModel):
    title: str
    year: Optional[int] = None
    media_type: str = "movie"  # "movie" | "show"
    imdb_id: Optional[str] = None
    allow_without_vpn: bool = False
    chosen_candidate_id: Optional[str] = None
    chosen_need_key: Optional[str] = None
    remember_auto_pick: bool = False
    episode_count: Optional[int] = None
    episode_offset: int = 0
    preferred_resolution: Optional[int] = None


@app.post("/api/home/download-options")
async def get_home_download_options(req: HomeDownloadRequest):
    try:
        return await orchestrator.get_home_download_options(
            title=req.title,
            year=req.year,
            media_type=req.media_type,
            imdb_id=req.imdb_id,
        )
    except Exception as exc:
        detail = str(exc).strip() or f"{type(exc).__name__} ao buscar opções de download"
        raise HTTPException(status_code=400, detail=detail)


@app.post("/api/home/start-download")
async def start_home_download(req: HomeDownloadRequest):
    try:
        if req.remember_auto_pick:
            cfg = config_store.get()
            cfg.automation.auto_pick_best_torrent = True
            config_store.save(cfg)
        return await orchestrator.start_from_home(
            title=req.title,
            year=req.year,
            media_type=req.media_type,
            imdb_id=req.imdb_id,
            allow_without_vpn=req.allow_without_vpn,
            chosen_candidate_id=req.chosen_candidate_id,
            chosen_need_key=req.chosen_need_key,
            episode_count=req.episode_count,
            episode_offset=req.episode_offset,
            preferred_resolution=req.preferred_resolution,
        )
    except VpnRequiredError as exc:
        _raise_vpn_conflict(exc)
    except Exception as exc:
        detail = str(exc).strip() or f"{type(exc).__name__} ao iniciar download"
        db.log("error", "download", f"Falha em start-download ({req.title}): {detail}")
        raise HTTPException(status_code=400, detail=detail)


@app.post("/api/maintenance/run")
async def run_maintenance_now():
    try:
        return await orchestrator.run_maintenance_cycle()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/cleanup")
async def get_cleanup_state():
    return {
        "pending": [i.model_dump() for i in db.list_cleanup_items(status="pending")],
        "history": [
            i.model_dump()
            for i in db.list_cleanup_items(limit=60)
            if i.status != "pending"
        ],
        "preferences": db.list_cleanup_preferences(),
        "tracked_series": db.list_tracked_series(),
        "last_maintenance_at": orchestrator.last_maintenance_at,
        "next_maintenance_at": orchestrator.next_maintenance_at,
    }


class CleanupResolveRequest(BaseModel):
    item_id: str
    action: str  # "delete" | "keep"
    dont_ask_again_for_series: bool = False


@app.post("/api/cleanup/resolve")
async def resolve_cleanup(req: CleanupResolveRequest):
    try:
        return await orchestrator.resolve_cleanup_item(
            item_id=req.item_id,
            action=req.action,
            dont_ask_again_for_series=req.dont_ask_again_for_series,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class CleanupPreferenceRequest(BaseModel):
    series_key: str
    series_title: str
    auto_delete: bool


@app.post("/api/cleanup/preference")
async def set_cleanup_preference(req: CleanupPreferenceRequest):
    db.set_series_auto_delete(req.series_key, req.series_title, req.auto_delete)
    return {"ok": True}


class CleanupSeriesResolveRequest(BaseModel):
    series_key: str
    action: str  # "delete" | "keep"
    season: Optional[int] = None
    dont_ask_again_for_series: bool = False


@app.post("/api/cleanup/resolve-series")
async def resolve_cleanup_series(req: CleanupSeriesResolveRequest):
    try:
        return await orchestrator.resolve_cleanup_series(
            series_key=req.series_key,
            action=req.action,
            season=req.season,
            dont_ask_again_for_series=req.dont_ask_again_for_series,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/library/storage")
async def get_library_storage():
    cfg = config_store.get()
    if not cfg.plex.token.strip():
        raise HTTPException(status_code=400, detail="Plex não configurado.")
    try:
        client = PlexClient(cfg.plex)
        inv = await client.get_library_storage_inventory()
        if client.base_url != cfg.plex.url.rstrip("/"):
            cfg.plex.url = client.base_url
            config_store.save(cfg)
        return inv
    except Exception as first_exc:
        healed = await _try_heal_plex_connection(cfg)
        if healed.plex.url.rstrip("/") != cfg.plex.url.rstrip("/") or healed.plex.token != cfg.plex.token:
            try:
                return await PlexClient(healed.plex).get_library_storage_inventory()
            except Exception as exc2:
                raise HTTPException(status_code=400, detail=str(exc2))
        raise HTTPException(status_code=400, detail=str(first_exc))


class LibraryDeleteRequest(BaseModel):
    media_type: str  # "movie" | "show" | "season" | "episode"
    rating_key: str
    season: Optional[int] = None
    file_paths: list[str] = []
    title: Optional[str] = None
    library_section_id: Optional[str] = None


@app.post("/api/library/delete")
async def delete_library_media(req: LibraryDeleteRequest):
    try:
        return await orchestrator.delete_library_media(
            media_type=req.media_type,
            rating_key=req.rating_key,
            season=req.season,
            fallback_paths=req.file_paths,
            fallback_title=req.title,
            fallback_section_id=req.library_section_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
