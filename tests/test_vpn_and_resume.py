from pathlib import Path
import pytest

from backend.config import AppConfig, ConfigStore, QBittorrentSettings
from backend.database import Database
from backend.embedded_downloader import EmbeddedAria2Engine
from backend.orchestrator import CuratorOrchestrator, VpnRequiredError
from backend.vpn_check import classify_vpn_adapters


def test_require_vpn_defaults_to_true():
    assert QBittorrentSettings().require_vpn is True
    assert AppConfig().qbittorrent.require_vpn is True


def test_classify_vpn_adapters_detects_active_vpn_and_ignores_false_positives():
    # Real NordLynx active + disconnected Kaspersky + Ethernet + Hyper-V
    adapters_connected = [
        {"name": "Ethernet", "description": "Realtek Gaming 2.5GbE", "status_up": True, "if_type": 6, "has_ip": True},
        {"name": "vEthernet (WSL)", "description": "Hyper-V Virtual Ethernet Adapter", "status_up": True, "if_type": 6, "has_ip": True},
        {"name": "Conexão Local", "description": "Kaspersky VPN", "status_up": False, "if_type": 53, "has_ip": False},
        {"name": "NordLynx", "description": "NordLynx Tunnel", "status_up": True, "if_type": 53, "has_ip": True},
    ]
    res = classify_vpn_adapters(adapters_connected)
    assert res["connected"] is True
    assert res["active_name"] == "NordLynx"

    # When NordLynx disconnects, no VPN should be reported
    adapters_disconnected = [
        {"name": "Ethernet", "description": "Realtek Gaming 2.5GbE", "status_up": True, "if_type": 6, "has_ip": True},
        {"name": "vEthernet (Default Switch)", "description": "Hyper-V Virtual Ethernet Adapter", "status_up": True, "if_type": 6, "has_ip": True},
        {"name": "Bluetooth", "description": "Bluetooth Device (Personal Area Network)", "status_up": True, "if_type": 6, "has_ip": True},
        {"name": "NordLynx", "description": "NordLynx Tunnel", "status_up": False, "if_type": 53, "has_ip": False},
    ]
    res2 = classify_vpn_adapters(adapters_disconnected)
    assert res2["connected"] is False
    assert res2["active_name"] is None


def test_aria2_reboot_resume_and_start_paused_flags(tmp_path: Path):
    eng = EmbeddedAria2Engine()
    args_normal = eng.build_launch_args(tmp_path / "aria2c.exe", start_paused=False)
    assert "--continue=true" in args_normal
    assert "--auto-file-renaming=false" in args_normal
    assert "--bt-prioritize-piece=head=1M" in args_normal
    assert "--disk-cache=128M" in args_normal
    assert "--save-session-interval=15" in args_normal
    assert "--pause=true" not in args_normal

    args_paused = eng.build_launch_args(tmp_path / "aria2c.exe", start_paused=True)
    assert "--pause=true" in args_paused


def test_windows_sparse_file_flag_on_open_file(tmp_path: Path):
    import os
    from backend.embedded_downloader import mark_file_sparse_windows

    if os.name != "nt":
        return
    sample = tmp_path / "movie.mkv"
    with open(sample, "wb") as f:
        assert mark_file_sparse_windows(sample) is True
        # Idempotent second call while still open
        assert mark_file_sparse_windows(sample) is True


def test_orchestrator_vpn_guard_and_bypass(tmp_path: Path, monkeypatch):
    cfg_store = ConfigStore(tmp_path / "config.json")
    db = Database(tmp_path / "test.db")
    orch = CuratorOrchestrator(cfg_store, db)

    # Simulate VPN disconnected
    monkeypatch.setattr(
        "backend.orchestrator.check_vpn_status",
        lambda force_refresh=False: {"connected": False, "active_name": None, "message": "Sem VPN"},
    )
    with pytest.raises(VpnRequiredError):
        orch._assert_vpn_ready(allow_without_vpn=False)

    # Explicit user confirmation bypasses cleanly
    orch._assert_vpn_ready(allow_without_vpn=True)

    # Turning require_vpn off allows without confirmation
    cfg = cfg_store.get()
    cfg.qbittorrent.require_vpn = False
    cfg_store.save(cfg)
    orch._assert_vpn_ready(allow_without_vpn=False)
