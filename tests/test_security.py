from __future__ import annotations

import asyncio
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import _SECRET_MASK, app, config_store
from backend.orchestrator import safe_delete_media_file
from backend.qbittorrent_client import is_valid_qbittorrent_executable
from backend.updater import (
    AutoUpdater,
    is_safe_github_download_url,
    is_safe_remote_sources_url,
    is_safe_update_asset_name,
    validate_zip_members_safe,
)


def test_api_blocks_dns_rebinding_and_csrf():
    with TestClient(app) as client:
        r_root = client.get("/")
        assert r_root.status_code == 200
        csp = r_root.headers.get("Content-Security-Policy", "")
        assert "script-src 'self'" in csp
        assert "https://www.youtube.com" in csp
        # YouTube embeds fail with Error 153 if Referrer-Policy is 'no-referrer'
        assert r_root.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        token = r_root.cookies.get("pc_csrf")
        assert token

        # 1. DNS Rebinding: unauthorized Host header must be rejected with 403
        r_rebind = client.get("/api/status", headers={"Host": "evil.attacker.com:8765"})
        assert r_rebind.status_code == 403

        # 2. Cross-site Origin must be rejected with 403
        r_origin = client.post(
            "/api/config/preset",
            headers={"Origin": "https://evil.example.com", "X-PC-Token": token},
            json={"auto_pick_best_torrent": False},
        )
        assert r_origin.status_code == 403

        # 3. Cross-site Sec-Fetch-Site must be rejected with 403
        r_sfs = client.get("/api/config", headers={"Sec-Fetch-Site": "cross-site"})
        assert r_sfs.status_code == 403

        # 4. Mutating request WITHOUT X-PC-Token must be rejected with 403
        r_no_tok = client.post("/api/update/apply")
        assert r_no_tok.status_code == 403

        # 5. Mutating request with WRONG X-PC-Token must be rejected with 403
        r_bad_tok = client.post("/api/update/apply", headers={"X-PC-Token": "wrong-token"})
        assert r_bad_tok.status_code == 403


def test_api_masks_secrets_and_preserves_on_put():
    with TestClient(app) as client:
        token = client.get("/").cookies.get("pc_csrf")
        hdr = {"X-PC-Token": token}

        real_before = config_store.get()
        r_cfg = client.get("/api/config")
        assert r_cfg.status_code == 200
        cfg_json = r_cfg.json()

        if real_before.plex.token:
            assert cfg_json["plex"]["token"] == _SECRET_MASK
            assert real_before.plex.token not in r_cfg.text

        # Sending masked placeholder back via PUT /api/config must preserve the stored secret
        r_put = client.put("/api/config", headers=hdr, json=cfg_json)
        assert r_put.status_code == 200
        assert config_store.get().plex.token == real_before.plex.token

        # Malicious executable_path (cmd.exe / UNC) must be rejected by PUT /api/config
        bad_cfg = dict(cfg_json)
        bad_cfg["qbittorrent"] = {**cfg_json["qbittorrent"], "executable_path": r"C:\Windows\System32\cmd.exe"}
        assert client.put("/api/config", headers=hdr, json=bad_cfg).status_code == 400

        # SSRF remote_sources_url (localhost) must be rejected by PUT /api/config
        ssrf_cfg = dict(cfg_json)
        ssrf_cfg["updates"] = {**cfg_json["updates"], "remote_sources_url": "http://127.0.0.1:32400/prefs"}
        assert client.put("/api/config", headers=hdr, json=ssrf_cfg).status_code == 400


def test_qbittorrent_executable_validation(tmp_path: Path):
    fake_cmd = tmp_path / "cmd.exe"
    fake_cmd.write_bytes(b"MZ")
    assert not is_valid_qbittorrent_executable(str(fake_cmd))
    assert not is_valid_qbittorrent_executable(r"\\attacker\share\qbittorrent.exe")
    assert not is_valid_qbittorrent_executable("qbittorrent.exe")  # relative path rejected

    valid_qb = tmp_path / "qbittorrent.exe"
    valid_qb.write_bytes(b"MZ")
    assert is_valid_qbittorrent_executable(str(valid_qb))


def test_updater_security_guards(tmp_path: Path):
    # Asset name path traversal & arbitrary filenames blocked
    assert is_safe_update_asset_name("PlexCurator-Setup-v1.2.0.exe")
    assert is_safe_update_asset_name("PlexCurator-v1.2.0-win64.zip")
    assert not is_safe_update_asset_name("../../Startup/evil.exe")
    assert not is_safe_update_asset_name("evil.exe")
    assert not is_safe_update_asset_name("PlexCurator-Setup.bat")

    # Download URLs restricted strictly to official GitHub HTTPS hosts
    assert is_safe_github_download_url("https://github.com/user/repo/releases/download/v1.2.0/PlexCurator-Setup-v1.2.0.exe")
    assert is_safe_github_download_url("https://objects.githubusercontent.com/github-production-release-asset/123")
    assert not is_safe_github_download_url("http://github.com/user/repo/releases/download/v1.2.0/a.exe")
    assert not is_safe_github_download_url("https://evil.com/PlexCurator-Setup-v1.2.0.exe")

    # Remote sources URL blocks SSRF & non-GitHub hosts
    assert is_safe_remote_sources_url("https://raw.githubusercontent.com/user/plex-curator/main/sources.json")
    assert not is_safe_remote_sources_url("http://127.0.0.1:8080/sources.json")
    assert not is_safe_remote_sources_url("https://192.168.1.1/sources.json")
    assert not is_safe_remote_sources_url("https://evil.example/sources.json")

    # Zip Slip protection
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escaped.exe", b"boom")
    with pytest.raises(ValueError, match="Zip Slip|inseguro"):
        validate_zip_members_safe(evil_zip, tmp_path / "install")

    # Mandatory SHA-256: refusing update when checksum_url is missing
    upd = AutoUpdater()

    async def _fake_check(_repo: str):
        return {
            "configured": True,
            "update_available": True,
            "latest_version": "9.9.9",
            "asset_name": "PlexCurator-Setup-v9.9.9.exe",
            "asset_url": "https://github.com/user/plex-curator/releases/download/v9.9.9/PlexCurator-Setup-v9.9.9.exe",
            "checksum_url": None,
        }

    upd.check_for_updates = _fake_check  # type: ignore[method-assign]
    with pytest.raises(ValueError, match="SHA256SUMS"):
        asyncio.run(upd.download_and_apply_update("user/plex-curator"))


def test_safe_delete_rejects_non_media_and_outside_library(tmp_path: Path):
    lib = tmp_path / "Filmes"
    lib.mkdir()
    outside = tmp_path / "secret.mkv"
    outside.write_bytes(b"data")
    inside_exe = lib / "not_a_video.exe"
    inside_exe.write_bytes(b"MZ")
    inside_mkv = lib / "Movie.mkv"
    inside_mkv.write_bytes(b"video")

    with pytest.raises(PermissionError):
        safe_delete_media_file(str(outside), [str(lib)])
    assert outside.exists()

    with pytest.raises(PermissionError):
        safe_delete_media_file(str(inside_exe), [str(lib)])
    assert inside_exe.exists()

    assert safe_delete_media_file(str(inside_mkv), [str(lib)]) is True
    assert not inside_mkv.exists()


def test_plex_local_https_and_plex_direct_fallback_extraction():
    from backend.plex_oauth import extract_plex_fallback_urls, is_local_https_url

    assert is_local_https_url("https://127.0.0.1:32400")
    assert is_local_https_url("https://192.168.1.50:32400")
    assert not is_local_https_url("http://127.0.0.1:32400")
    assert not is_local_https_url("https://discover.provider.plex.tv")

    # *.plex.direct URL blocked by router DNS rebinding should yield raw LAN IP + localhost fallbacks
    fallbacks = extract_plex_fallback_urls("https://192-168-1-50.abcdef123456.plex.direct:32400")
    assert "http://192.168.1.50:32400" in fallbacks
    assert "https://192.168.1.50:32400" in fallbacks
    assert "http://127.0.0.1:32400" in fallbacks
    assert "https://127.0.0.1:32400" in fallbacks


def test_auto_engine_prefers_embedded_libtorrent_over_installed_qbittorrent(tmp_path: Path):
    """In 'auto' mode, always prefer zero-config libtorrent over launching an unconfigured qBittorrent.exe."""
    from backend.config import ConfigStore
    from backend.database import Database
    from backend.orchestrator import CuratorOrchestrator

    cfg_store = ConfigStore(config_path=tmp_path / "cfg.json")
    cfg = cfg_store.get()
    cfg.qbittorrent.engine = "auto"
    cfg_store.save(cfg)
    db = Database(db_path=tmp_path / "test.db")
    orch = CuratorOrchestrator(cfg_store, db)
    if getattr(orch.embedded_engine, "engine_backend", "") == "libtorrent":
        assert asyncio.run(orch.resolve_download_engine()) == "embedded"
