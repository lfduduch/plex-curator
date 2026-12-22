from __future__ import annotations

import asyncio

from backend.embedded_downloader import EmbeddedAria2Engine
from backend.libtorrent_engine import (
    LibtorrentEmbeddedEngine,
    build_libtorrent_settings,
    is_libtorrent_available,
)
from backend.qbittorrent_client import is_safe_torrent_relative_path, select_primary_video_indices
from backend.trackers import is_safe_public_tracker_url, load_fast_trackers


def test_strict_video_allowlist_blocks_malware_and_fake_torrents():
    fake_files = [
        {"index": 0, "name": "Spider.Man.2026.2160p.HDR.mkv.exe", "size": 5_000_000_000},
        {"index": 1, "name": "Codec_Installer.msi", "size": 12_000_000},
        {"index": 2, "name": "Watch_Now.lnk", "size": 2048},
        {"index": 3, "name": "Movie.iso", "size": 8_000_000_000},
        {"index": 4, "name": "README.txt", "size": 512},
    ]
    keep_idx, skip_idx, kept_names, skipped_names = select_primary_video_indices(
        fake_files, media_type="movie"
    )
    assert keep_idx == []
    assert kept_names == []
    assert len(skip_idx) == len(fake_files)


def test_path_traversal_and_reserved_names_rejected():
    assert is_safe_torrent_relative_path("Movie (2026)/Movie.2026.2160p.HDR.mkv") is True
    assert is_safe_torrent_relative_path("../../AppData/Roaming/Microsoft/Startup/evil.mkv") is False
    assert is_safe_torrent_relative_path("..\\Startup\\evil.mkv") is False
    assert is_safe_torrent_relative_path("C:\\Windows\\System32\\evil.mkv") is False
    assert is_safe_torrent_relative_path("/etc/passwd.mkv") is False
    assert is_safe_torrent_relative_path("Movie/CON.mkv") is False
    assert is_safe_torrent_relative_path("Movie/bad\x00name.mkv") is False

    malicious_files = [
        {"index": 0, "name": "../../Startup/payload.mkv", "size": 4_000_000_000},
        {"index": 1, "name": "C:/Users/victim/Desktop/fake.mkv", "size": 4_000_000_000},
    ]
    keep_idx, _, kept_names, _ = select_primary_video_indices(malicious_files, media_type="movie")
    assert keep_idx == []
    assert kept_names == []


def test_tracker_ssrf_validation_blocks_private_and_local_targets():
    assert is_safe_public_tracker_url("udp://tracker.opentrackr.org:1337/announce") is True
    assert is_safe_public_tracker_url("https://tracker.gbitt.info:443/announce") is True
    # SSRF / local targets must be rejected
    assert is_safe_public_tracker_url("http://127.0.0.1:8765/api/status") is False
    assert is_safe_public_tracker_url("http://localhost:32400/library") is False
    assert is_safe_public_tracker_url("http://192.168.1.1/admin") is False
    assert is_safe_public_tracker_url("http://10.0.0.5:8080/announce") is False
    assert is_safe_public_tracker_url("http://169.254.169.254/latest/meta-data") is False
    assert is_safe_public_tracker_url("file:///C:/Windows/win.ini") is False
    assert is_safe_public_tracker_url("udp://evil.com/announce\r\nInjected: 1") is False

    trackers = load_fast_trackers()
    assert len(trackers) >= 15
    assert all(is_safe_public_tracker_url(t) for t in trackers)


def test_libtorrent_settings_socket_vpn_binding_and_hardening():
    # VPN required + connected -> bound strictly to VPN tunnel IPv4, LSD off, UPnP off, uTP on
    s_vpn = build_libtorrent_settings(vpn_ipv4="10.5.0.2", require_vpn=True)
    assert s_vpn["listen_interfaces"] == "10.5.0.2:0"
    assert s_vpn["enable_lsd"] is False
    assert s_vpn["enable_upnp"] is False
    assert s_vpn["enable_natpmp"] is False
    assert s_vpn["ssrf_mitigation"] is True
    assert s_vpn["validate_https_trackers"] is True
    assert s_vpn["enable_incoming_utp"] is True
    assert s_vpn["enable_outgoing_utp"] is True
    assert s_vpn["aio_threads"] >= 4
    assert s_vpn["hashing_threads"] >= 2

    # VPN required + disconnected -> locked to loopback 127.0.0.1 (zero IP leak!)
    s_down = build_libtorrent_settings(vpn_ipv4=None, require_vpn=True)
    assert s_down["listen_interfaces"] == "127.0.0.1:0"
    assert s_down["enable_lsd"] is False

    # VPN not required -> bind all IPv4 interfaces
    s_open = build_libtorrent_settings(vpn_ipv4=None, require_vpn=False)
    assert s_open["listen_interfaces"] == "0.0.0.0:0"


def test_aria2_fallback_uses_random_secret_never_hardcoded():
    eng = EmbeddedAria2Engine()
    assert eng.rpc_secret != "plex-curator-local"
    assert len(eng.rpc_secret) >= 24


def test_libtorrent_engine_live_session_and_vpn_rebind():
    assert is_libtorrent_available() is True
    eng = LibtorrentEmbeddedEngine()
    try:
        ver = asyncio.run(eng.ensure_running(start_paused=True, vpn_ipv4="127.0.0.1", require_vpn=True))
        assert ver.startswith("2.")
        eng.apply_vpn_binding(vpn_ipv4=None, require_vpn=True)
        res = asyncio.run(eng.test_connection())
        assert res.ok is True
        assert "libtorrent" in res.message.lower()
    finally:
        eng.shutdown()
