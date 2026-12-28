from __future__ import annotations

import plistlib
import zipfile
from pathlib import Path

import pytest

from backend.autodetect import (
    _detect_plex_macos,
    _detect_prowlarr_or_jackett,
    _detect_qbittorrent,
)
from backend.config import DiskSettings, get_app_data_dir
from backend.disk_manager import (
    classify_disk_safety,
    extract_drive_root,
    parse_macos_diskutil_plist,
)
from backend.plex_oauth import _plex_tv_headers
from backend.qbittorrent_client import is_valid_qbittorrent_executable
from backend.updater import (
    is_safe_update_asset_name,
    select_release_asset,
    validate_zip_members_safe,
)
from backend.version import get_macos_app_bundle_path
from backend.vpn_check import (
    classify_vpn_adapters,
    parse_macos_ifconfig,
    parse_macos_route_interfaces,
    parse_macos_scutil_nc,
)
from backend.windows_startup import (
    build_macos_launch_agent_plist,
    is_macos_startup_enabled,
    set_macos_startup,
)


def test_macos_app_data_dir_uses_application_support(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("PLEX_CURATOR_DATA_DIR", raising=False)
    monkeypatch.setattr("backend.config.sys.platform", "darwin")
    monkeypatch.setattr("backend.config.Path.home", lambda: tmp_path)

    data_dir = get_app_data_dir()
    assert data_dir == tmp_path / "Library" / "Application Support" / "PlexCurator"
    assert data_dir.is_dir()


def test_macos_launch_agent_enable_and_disable(tmp_path: Path):
    agents_dir = tmp_path / "LaunchAgents"
    assert is_macos_startup_enabled(agents_dir) is False

    enabled = set_macos_startup(
        True,
        launch_agents_dir=agents_dir,
        program_args=["/Applications/Plex Curator.app/Contents/MacOS/Plex Curator", "--minimized"],
    )
    assert enabled is True
    assert is_macos_startup_enabled(agents_dir) is True

    plist_path = agents_dir / "com.plexcurator.app.plist"
    assert plist_path.is_file()
    with open(plist_path, "rb") as f:
        data = plistlib.load(f)
    assert data["Label"] == "com.plexcurator.app"
    assert data["RunAtLoad"] is True
    assert data["ProgramArguments"][-1] == "--minimized"

    disabled = set_macos_startup(False, launch_agents_dir=agents_dir)
    assert disabled is False
    assert not plist_path.exists()


def test_macos_disk_root_and_diskutil_parsing():
    cfg = DiskSettings()

    assert extract_drive_root("/Volumes/MediaNVMe/Plex/Series") == "/Volumes/MediaNVMe"
    assert extract_drive_root("/Users/luiz/Movies") == "/"

    # 1. Internal Apple Silicon APFS SSD (Virtual APFS container backed by physical Apple Fabric SSD)
    dtype, label, fs, phys = parse_macos_diskutil_plist(
        {
            "VolumeName": "Macintosh HD",
            "FilesystemType": "apfs",
            "BusProtocol": "Apple Fabric",
            "MediaName": "APPLE SSD AP1024Z",
            "VirtualOrPhysical": "Virtual",
            "APFSPhysicalStores": [{"APFSPhysicalStore": "disk0s2"}],
            "Internal": True,
            "SolidState": True,
            "RemovableMedia": False,
        }
    )
    assert dtype == "fixed"
    assert label == "Macintosh HD"
    assert fs == "APFS"
    assert phys["media_type"] == "NVMe"
    assert phys["is_virtual"] is False
    ok, reason = classify_disk_safety("/Users/luiz/Movies", "/", dtype, label, fs, phys, cfg)
    assert ok is True
    assert reason is None

    # 2. External Thunderbolt APFS SSD
    dtype2, label2, fs2, phys2 = parse_macos_diskutil_plist(
        {
            "VolumeName": "CinemaSSD",
            "FilesystemName": "APFS",
            "BusProtocol": "Thunderbolt",
            "MediaName": "Samsung T9 SSD",
            "Internal": False,
            "SolidState": True,
            "RemovableMedia": False,
        }
    )
    ok2, reason2 = classify_disk_safety("/Volumes/CinemaSSD/Series", "/Volumes/CinemaSSD", dtype2, label2, fs2, phys2, cfg)
    assert ok2 is True
    assert reason2 is None

    # 3. SMB network share must be blocked
    dtype3, label3, fs3, phys3 = parse_macos_diskutil_plist(
        {
            "VolumeName": "NAS_Media",
            "FilesystemType": "smbfs",
            "BusProtocol": "",
        }
    )
    ok3, reason3 = classify_disk_safety("/Volumes/NAS_Media/Series", "/Volumes/NAS_Media", dtype3, label3, fs3, phys3, cfg)
    assert ok3 is False
    assert reason3 is not None

    # 4. macOS Google Drive CloudStorage path must be blocked
    ok4, reason4 = classify_disk_safety(
        "/Users/luiz/Library/CloudStorage/GoogleDrive-user@gmail.com/My Drive/Series",
        "/",
        "fixed",
        "Macintosh HD",
        "APFS",
        phys,
        cfg,
    )
    assert ok4 is False
    assert reason4 is not None

    # 5. Mounted macOS Disk Image (.dmg) must be blocked
    dtype5, label5, fs5, phys5 = parse_macos_diskutil_plist(
        {
            "VolumeName": "TempImage",
            "FilesystemType": "hfs",
            "BusProtocol": "Disk Image",
            "MediaName": "Apple UDIF read-only compressed (zlib) Media",
        }
    )
    ok5, _ = classify_disk_safety("/Volumes/TempImage", "/Volumes/TempImage", dtype5, label5, fs5, phys5, cfg)
    assert ok5 is False


def test_macos_vpn_detection_ignores_idle_system_utun_and_detects_active_vpn():
    # Typical macOS output with NO VPN: en0 active + idle system utun0/utun1 (IPv6 link-local only)
    ifconfig_no_vpn = """
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet 192.168.1.42 netmask 0xffffff00 broadcast 192.168.1.255
utun0: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1380
\tinet6 fe80::1234:5678%utun0 prefixlen 64 scopeid 0x10
utun1: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 2000
\tinet6 fe80::abcd:ef01%utun1 prefixlen 64 scopeid 0x11
"""
    netstat_no_vpn = """
Routing tables
Internet:
Destination        Gateway            Flags               Netif Expire
default            192.168.1.1        UGScg                 en0
"""
    routed0 = parse_macos_route_interfaces(netstat_no_vpn)
    adapters0 = parse_macos_ifconfig(ifconfig_no_vpn, routed_ifaces=routed0, connected_scutil_names=[])
    res0 = classify_vpn_adapters(adapters0)
    assert res0["connected"] is False
    assert res0["active_ipv4"] is None

    # Active NordVPN / WireGuard on utun4 with routable IPv4 + default route + scutil service
    ifconfig_with_vpn = ifconfig_no_vpn + """
utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1420
\tinet 10.5.0.2 --> 10.5.0.1 netmask 0xffff0000
"""
    scutil_out = """
* (Connected)      12345678-AAAA-BBBB-CCCC-1234567890AB IPSec              "NordVPN NordLynx" [VPN:com.nordvpn.macos]
* (Disconnected)   99999999-AAAA-BBBB-CCCC-1234567890AB IPSec              "Work VPN"
"""
    netstat_with_vpn = """
Internet:
Destination        Gateway            Flags               Netif Expire
0/1                10.5.0.1           UGSc                utun4
128.0/1            10.5.0.1           UGSc                utun4
default            192.168.1.1        UGScg                 en0
"""
    scutil_names = parse_macos_scutil_nc(scutil_out)
    assert scutil_names == ["NordVPN NordLynx"]
    routed1 = parse_macos_route_interfaces(netstat_with_vpn)
    assert "utun4" in routed1

    adapters1 = parse_macos_ifconfig(ifconfig_with_vpn, routed_ifaces=routed1, connected_scutil_names=scutil_names)
    res1 = classify_vpn_adapters(adapters1)
    assert res1["connected"] is True
    assert res1["active_name"] == "NordVPN NordLynx"
    assert res1["active_ipv4"] == "10.5.0.2"


def test_macos_autodetect_plex_prowlarr_jackett_qbittorrent(tmp_path: Path):
    # Plex plist
    plex_plist = tmp_path / "com.plexapp.plexmediaserver.plist"
    with open(plex_plist, "wb") as f:
        plistlib.dump({"PlexOnlineToken": "mac-secret-token-123"}, f)
    plex_res = _detect_plex_macos(plex_plist)
    assert plex_res["found"] is True
    assert plex_res["token"] == "mac-secret-token-123"

    # Prowlarr config.xml
    prowlarr_xml = tmp_path / "config.xml"
    prowlarr_xml.write_text("<Config><Port>9696</Port><ApiKey>prow-key-xyz</ApiKey></Config>", encoding="utf-8")
    idx_res = _detect_prowlarr_or_jackett(prowlarr_paths=[prowlarr_xml], jackett_paths=[])
    assert idx_res["found"] is True
    assert idx_res["provider"] == "prowlarr"
    assert idx_res["api_key"] == "prow-key-xyz"

    # qBittorrent.ini
    qb_ini = tmp_path / "qBittorrent.ini"
    qb_ini.write_text(
        "[Preferences]\nWebUI\\Enabled=true\nWebUI\\Port=8085\nWebUI\\Username=luiz\nWebUI\\LocalHostAuth=false\n",
        encoding="utf-8",
    )
    qb_res = _detect_qbittorrent(ini_candidates=[qb_ini])
    assert qb_res["found"] is True
    assert qb_res["webui_enabled"] is True
    assert qb_res["url"] == "http://127.0.0.1:8085"
    assert qb_res["username"] == "luiz"


def test_macos_qbittorrent_app_bundle_validation(tmp_path: Path):
    app_dir = tmp_path / "qBittorrent.app"
    inner_bin = app_dir / "Contents" / "MacOS" / "qbittorrent"
    inner_bin.parent.mkdir(parents=True)
    inner_bin.write_bytes(b"#!/bin/sh\n")

    assert is_valid_qbittorrent_executable(str(app_dir)) is True
    assert is_valid_qbittorrent_executable(str(inner_bin)) is True

    # Arbitrary executable still rejected
    evil_sh = tmp_path / "sh"
    evil_sh.write_bytes(b"#!/bin/sh\n")
    assert is_valid_qbittorrent_executable(str(evil_sh)) is False


def test_macos_updater_asset_selection_and_dmg_validation(tmp_path: Path):
    assert is_safe_update_asset_name("PlexCurator-v1.2.2-macos-arm64.dmg") is True
    assert is_safe_update_asset_name("PlexCurator-v1.2.2-macos-x86_64.zip") is True
    assert is_safe_update_asset_name("../PlexCurator-v1.2.2-macos-arm64.dmg") is False

    assets = [
        {"name": "PlexCurator-Setup-v1.3.0.exe", "browser_download_url": "https://github.com/u/r/releases/download/v1.3.0/PlexCurator-Setup-v1.3.0.exe"},
        {"name": "PlexCurator-v1.3.0-win64.zip", "browser_download_url": "https://github.com/u/r/releases/download/v1.3.0/PlexCurator-v1.3.0-win64.zip"},
        {"name": "PlexCurator-v1.3.0-macos-arm64.zip", "browser_download_url": "https://github.com/u/r/releases/download/v1.3.0/PlexCurator-v1.3.0-macos-arm64.zip"},
        {"name": "PlexCurator-v1.3.0-macos-arm64.dmg", "browser_download_url": "https://github.com/u/r/releases/download/v1.3.0/PlexCurator-v1.3.0-macos-arm64.dmg"},
        {"name": "PlexCurator-v1.3.0-macos-x86_64.dmg", "browser_download_url": "https://github.com/u/r/releases/download/v1.3.0/PlexCurator-v1.3.0-macos-x86_64.dmg"},
    ]

    # Frozen arm64 macOS prefers arm64 .zip for seamless in-place .app swap
    arm_frozen = select_release_asset(assets, platform_name="macos", machine_arch="arm64", frozen=True)
    assert arm_frozen is not None and arm_frozen["name"] == "PlexCurator-v1.3.0-macos-arm64.zip"

    # Dev/unfrozen arm64 macOS prefers .dmg installer
    arm_dev = select_release_asset(assets, platform_name="macos", machine_arch="arm64", frozen=False)
    assert arm_dev is not None and arm_dev["name"] == "PlexCurator-v1.3.0-macos-arm64.dmg"

    # Intel macOS selects x86_64 .dmg
    intel_mac = select_release_asset(assets, platform_name="macos", machine_arch="x86_64", frozen=True)
    assert intel_mac is not None and intel_mac["name"] == "PlexCurator-v1.3.0-macos-x86_64.dmg"

    # Windows still selects Setup .exe
    win_asset = select_release_asset(assets, platform_name="windows", machine_arch="x86_64", frozen=True)
    assert win_asset is not None and win_asset["name"] == "PlexCurator-Setup-v1.3.0.exe"

    # Internal macOS .app symlinks allowed ONLY when target stays inside bundle root
    good_zip = tmp_path / "good_macos.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zi = zipfile.ZipInfo("Plex Curator.app/Contents/Frameworks/Current")
        zi.external_attr = (0o120777 << 16)
        zf.writestr(zi, "3.12")
    validate_zip_members_safe(good_zip, tmp_path / "stage", allow_internal_symlinks=True)
    with pytest.raises(ValueError, match="link simbólico"):
        validate_zip_members_safe(good_zip, tmp_path / "stage", allow_internal_symlinks=False)

    # Escaping symlink ALWAYS rejected even with allow_internal_symlinks=True
    bad_zip = tmp_path / "escape_macos.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zi = zipfile.ZipInfo("Plex Curator.app/Contents/evil")
        zi.external_attr = (0o120777 << 16)
        zf.writestr(zi, "../../../../etc/passwd")
    with pytest.raises(ValueError, match="Zip Slip via symlink"):
        validate_zip_members_safe(bad_zip, tmp_path / "stage", allow_internal_symlinks=True)


def test_macos_bundle_path_plex_headers_and_icns_builder(tmp_path: Path, monkeypatch):
    from build_macos import ensure_icns_icon, patch_app_info_plist

    fake_exe = tmp_path / "Plex Curator.app" / "Contents" / "MacOS" / "Plex Curator"
    fake_exe.parent.mkdir(parents=True)
    fake_exe.write_bytes(b"")
    assert get_macos_app_bundle_path(fake_exe) == (tmp_path / "Plex Curator.app").resolve()

    plist_path = patch_app_info_plist(tmp_path / "Plex Curator.app", version="1.2.2")
    with open(plist_path, "rb") as f:
        plist = plistlib.load(f)
    assert plist["CFBundleIdentifier"] == "com.plexcurator.app"
    assert plist["LSUIElement"] is True
    assert plist["NSHighResolutionCapable"] is True

    icns_file = ensure_icns_icon(tmp_path / "test_icon.icns")
    assert icns_file.is_file()
    assert icns_file.read_bytes()[:4] == b"icns"

    monkeypatch.setattr("backend.plex_oauth.sys.platform", "darwin")
    headers = _plex_tv_headers("cid-mac")
    assert headers["X-Plex-Platform"] == "macOS"
    assert headers["X-Plex-Device"] == "Mac"
