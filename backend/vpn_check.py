from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
import time
from typing import Any, Optional

if os.name == "nt":
    from ctypes import wintypes
else:
    wintypes = None  # type: ignore[assignment]

# Windows IPHLPAPI constants
_AF_UNSPEC = 0
_GAA_FLAG_SKIP_ANYCAST = 0x0002
_GAA_FLAG_SKIP_MULTICAST = 0x0004
_GAA_FLAG_SKIP_DNS_SERVER = 0x0008
_ERROR_BUFFER_OVERFLOW = 111
_IF_OPER_STATUS_UP = 1

# Interface types commonly used by VPN clients on Windows:
# 23 = PPP (IKEv2 / L2TP / PPTP / SSTP), 53 = PROP_VIRTUAL (WireGuard/NordLynx/OpenVPN DCO/Wintun/Kaspersky), 131 = TUNNEL
_VPN_IF_TYPES = {23, 53, 131}

_VPN_KEYWORDS = (
    "vpn",
    "wireguard",
    "nordlynx",
    "nordvpn",
    "openvpn",
    "wintun",
    "tap-windows",
    "tap-nordvpn",
    "proton",
    "mullvad",
    "surfshark",
    "expressvpn",
    "cyberghost",
    "windscribe",
    "private internet",
    "pia ",
    "kaspersky",
    "cloudflare warp",
    "warp",
    "tailscale",
    "zerotier",
    "anyconnect",
    "fortinet",
    "fortissl",
    "globalprotect",
    "pangp",
    "pulse secure",
    "juniper",
    "softether",
    "tunnel",
    "ikev2",
    "l2tp",
    "pptp",
    "sstp",
    "adguard",
    "bitdefender",
    "avast secureline",
    "mozilla vpn",
    "vypr",
    "hidemyass",
    "ivpn",
    "astrill",
)

_NON_VPN_EXCLUDE_KEYWORDS = (
    "hyper-v",
    "vethernet",
    "vmware",
    "virtualbox",
    "vbox",
    "wsl",
    "docker",
    "bluetooth",
    "loopback",
    "teredo",
    "isatap",
    "6to4",
    "ip-https",
    "kernel debug",
    "npcap",
    "wi-fi direct",
    "wifi direct",
    "microsoft hosted network",
    "wan miniport",
)


def classify_vpn_adapters(adapters: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Pure classification logic over normalized network adapter dicts:
    [{"name": str, "description": str, "status_up": bool, "if_type": int, "has_ip": bool}]
    Returns {"connected": bool, "adapters": [...], "active_name": str|None, "message": str}.
    """
    matched: list[dict[str, Any]] = []
    for a in adapters:
        if not a.get("status_up"):
            continue
        name = str(a.get("name") or "").strip()
        desc = str(a.get("description") or "").strip()
        combined = f"{name} {desc}".lower()
        if_type = int(a.get("if_type") or 0)
        has_ip = bool(a.get("has_ip", True))

        if any(ex in combined for ex in _NON_VPN_EXCLUDE_KEYWORDS):
            continue

        is_keyword_match = any(kw in combined for kw in _VPN_KEYWORDS)
        is_vpn_type = if_type in _VPN_IF_TYPES and has_ip

        if (is_keyword_match and has_ip) or (is_vpn_type and is_keyword_match) or (if_type == 23 and has_ip):
            matched.append(
                {
                    "name": name or desc or "VPN",
                    "description": desc,
                    "if_type": if_type,
                    "ipv4": a.get("ipv4") or None,
                }
            )

    if matched:
        primary = matched[0]["name"]
        desc = matched[0]["description"]
        active_ipv4 = next((m["ipv4"] for m in matched if m.get("ipv4")), None)
        label = f"{primary} ({desc})" if desc and desc.lower() != primary.lower() else primary
        return {
            "connected": True,
            "adapters": matched,
            "active_name": primary,
            "active_ipv4": active_ipv4,
            "message": f"VPN conectada: {label}",
        }
    return {
        "connected": False,
        "adapters": [],
        "active_name": None,
        "active_ipv4": None,
        "message": "Nenhuma VPN ativa detectada neste computador.",
    }


def _query_adapters_win32() -> list[dict[str, Any]]:
    """Fast (<3ms) native Win32 GetAdaptersAddresses enumeration via iphlpapi.dll."""
    if os.name != "nt":
        return []

    class SOCKET_ADDRESS(ctypes.Structure):
        _fields_ = [("lpSockaddr", ctypes.c_void_p), ("iSockaddrLength", ctypes.c_int)]

    class IP_ADAPTER_UNICAST_ADDRESS(ctypes.Structure):
        pass

    IP_ADAPTER_UNICAST_ADDRESS._fields_ = [
        ("Length", wintypes.ULONG),
        ("Flags", wintypes.DWORD),
        ("Next", ctypes.POINTER(IP_ADAPTER_UNICAST_ADDRESS)),
        ("Address", SOCKET_ADDRESS),
    ]

    class IP_ADAPTER_ADDRESSES(ctypes.Structure):
        pass

    IP_ADAPTER_ADDRESSES._fields_ = [
        ("Length", wintypes.ULONG),
        ("IfIndex", wintypes.DWORD),
        ("Next", ctypes.POINTER(IP_ADAPTER_ADDRESSES)),
        ("AdapterName", ctypes.c_char_p),
        ("FirstUnicastAddress", ctypes.POINTER(IP_ADAPTER_UNICAST_ADDRESS)),
        ("FirstAnycastAddress", ctypes.c_void_p),
        ("FirstMulticastAddress", ctypes.c_void_p),
        ("FirstDnsServerAddress", ctypes.c_void_p),
        ("DnsSuffix", wintypes.LPWSTR),
        ("Description", wintypes.LPWSTR),
        ("FriendlyName", wintypes.LPWSTR),
        ("PhysicalAddress", ctypes.c_ubyte * 8),
        ("PhysicalAddressLength", wintypes.DWORD),
        ("Flags", wintypes.DWORD),
        ("Mtu", wintypes.DWORD),
        ("IfType", wintypes.DWORD),
        ("OperStatus", ctypes.c_int),
    ]

    iphlpapi = ctypes.windll.iphlpapi
    flags = _GAA_FLAG_SKIP_ANYCAST | _GAA_FLAG_SKIP_MULTICAST | _GAA_FLAG_SKIP_DNS_SERVER
    buf_len = wintypes.ULONG(32768)
    buf = ctypes.create_string_buffer(buf_len.value)
    ret = iphlpapi.GetAdaptersAddresses(_AF_UNSPEC, flags, None, buf, ctypes.byref(buf_len))
    if ret == _ERROR_BUFFER_OVERFLOW:
        buf = ctypes.create_string_buffer(buf_len.value)
        ret = iphlpapi.GetAdaptersAddresses(_AF_UNSPEC, flags, None, buf, ctypes.byref(buf_len))
    if ret != 0:
        return []

    import socket as _socket

    out: list[dict[str, Any]] = []
    ptr = ctypes.cast(buf, ctypes.POINTER(IP_ADAPTER_ADDRESSES))
    while ptr:
        node = ptr.contents
        has_ip = bool(node.FirstUnicastAddress)
        ipv4_str: Optional[str] = None
        ua = node.FirstUnicastAddress
        while ua:
            sa_ptr = ua.contents.Address.lpSockaddr
            sa_len = int(ua.contents.Address.iSockaddrLength or 0)
            if sa_ptr and sa_len >= 8:
                raw = ctypes.string_at(sa_ptr, 8)
                family = int.from_bytes(raw[0:2], "little")
                if family == _socket.AF_INET:
                    cand = _socket.inet_ntoa(raw[4:8])
                    if not cand.startswith("169.254.") and not cand.startswith("127."):
                        ipv4_str = cand
                        break
            ua = ua.contents.Next
        out.append(
            {
                "name": node.FriendlyName or "",
                "description": node.Description or "",
                "status_up": int(node.OperStatus) == _IF_OPER_STATUS_UP,
                "if_type": int(node.IfType),
                "has_ip": has_ip,
                "ipv4": ipv4_str,
            }
        )
        ptr = node.Next
    return out


def _query_adapters_powershell() -> list[dict[str, Any]]:
    """Fallback adapter query using PowerShell if Win32 API fails."""
    if os.name != "nt":
        return []
    ps = (
        "Get-NetAdapter | Select-Object Name, InterfaceDescription, Status, InterfaceType "
        "| ConvertTo-Json -Compress"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        parsed = json.loads(proc.stdout.strip())
        if isinstance(parsed, dict):
            parsed = [parsed]
        return [
            {
                "name": str(item.get("Name") or ""),
                "description": str(item.get("InterfaceDescription") or ""),
                "status_up": str(item.get("Status") or "").lower() == "up",
                "if_type": int(item.get("InterfaceType") or 0),
                "has_ip": True,
            }
            for item in parsed
        ]
    except Exception:
        return []


_MACOS_TUNNEL_IFACE_RE = re.compile(r"^(?:utun|ppp|ipsec|tun|tap|wg)\d*$", re.IGNORECASE)
_MACOS_SCUTIL_CONNECTED_RE = re.compile(r'^\*\s+\(Connected\).*?"([^"]+)"')
_MACOS_IFACE_HEADER_RE = re.compile(r"^([A-Za-z0-9_.:-]+):\s+flags=\d+<([^>]*)>")
_MACOS_INET4_RE = re.compile(r"\binet\s+(\d+\.\d+\.\d+\.\d+)\b")


def parse_macos_scutil_nc(output: str) -> list[str]:
    """Extract human-readable names of connected macOS Network Extension / System VPN services."""
    names: list[str] = []
    for line in (output or "").splitlines():
        m = _MACOS_SCUTIL_CONNECTED_RE.match(line.strip())
        if m:
            name = m.group(1).strip()
            if name and name not in names:
                names.append(name)
    return names


def parse_macos_route_interfaces(netstat_output: str) -> set[str]:
    """
    Extract tunnel interfaces from `netstat -rn -f inet` that actively carry default or split-tunnel
    internet routes (`default`, `0/1`, `128.0/1`). This cleanly filters out macOS's idle system
    `utun0..utun3` interfaces (Continuity / iCloud Private Relay) that do not route general IPv4 traffic.
    """
    routed: set[str] = set()
    for line in (netstat_output or "").splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        dest = parts[0].strip().lower()
        if dest in ("default", "0/1", "128.0/1", "0.0.0.0/1", "128.0.0.0/1"):
            for tok in parts[2:]:
                if _MACOS_TUNNEL_IFACE_RE.match(tok):
                    routed.add(tok)
    return routed


def parse_macos_ifconfig(
    ifconfig_output: str,
    routed_ifaces: Optional[set[str]] = None,
    connected_scutil_names: Optional[list[str]] = None,
) -> list[dict[str, Any]]:
    """
    Parse macOS `ifconfig` output into normalized adapter dicts compatible with `classify_vpn_adapters`.
    Only treats tunnel interfaces (`utun*`, `ppp*`, `ipsec*`, `tun*`, `tap*`, `wg*`) as active VPNs
    when they are UP+RUNNING with a routable (non-link-local, non-loopback) IPv4 address AND either:
    - appear in the IPv4 routing table (`default`, `0/1`, `128.0/1`), OR
    - `scutil --nc list` reports a connected VPN service, OR
    - are an explicit VPN interface (`ppp*`, `ipsec*`, `tun*`, `tap*`, `wg*`).
    """
    adapters: list[dict[str, Any]] = []
    routed = routed_ifaces or set()
    scutil_names = list(connected_scutil_names or [])
    scutil_label = scutil_names[0] if scutil_names else ""

    current_name: Optional[str] = None
    current_flags: set[str] = set()
    current_ipv4: Optional[str] = None
    current_is_p2p = False

    def _flush() -> None:
        if not current_name:
            return
        is_up = "UP" in current_flags and "RUNNING" in current_flags
        is_tunnel = bool(_MACOS_TUNNEL_IFACE_RE.match(current_name))
        has_valid_ipv4 = bool(
            current_ipv4
            and not current_ipv4.startswith("127.")
            and not current_ipv4.startswith("169.254.")
        )

        if is_tunnel and is_up and has_valid_ipv4:
            is_explicit_vpn_iface = not current_name.lower().startswith("utun")
            is_routed_tunnel = current_name in routed
            is_scutil_connected = bool(scutil_names)
            # Only classify `utun*` as VPN if it routes traffic, is backed by scutil VPN, or is a P2P IPv4 tunnel with routable address
            if is_explicit_vpn_iface or is_routed_tunnel or is_scutil_connected or current_is_p2p:
                desc = scutil_label or f"macOS VPN Tunnel ({current_name})"
                if "vpn" not in desc.lower() and "tunnel" not in desc.lower():
                    desc = f"{desc} (VPN Tunnel)"
                adapters.append(
                    {
                        "name": scutil_label or current_name,
                        "description": desc,
                        "status_up": True,
                        "if_type": 23 if current_name.lower().startswith("ppp") else 53,
                        "has_ip": True,
                        "ipv4": current_ipv4,
                    }
                )
        elif not is_tunnel:
            adapters.append(
                {
                    "name": current_name,
                    "description": f"macOS Interface ({current_name})",
                    "status_up": is_up,
                    "if_type": 6,
                    "has_ip": has_valid_ipv4,
                    "ipv4": current_ipv4,
                }
            )

    for line in (ifconfig_output or "").splitlines():
        m_hdr = _MACOS_IFACE_HEADER_RE.match(line)
        if m_hdr:
            _flush()
            current_name = m_hdr.group(1)
            current_flags = {f.strip().upper() for f in m_hdr.group(2).split(",") if f.strip()}
            current_ipv4 = None
            current_is_p2p = "POINTOPOINT" in current_flags
            continue
        if current_name and current_ipv4 is None:
            m_ip = _MACOS_INET4_RE.search(line)
            if m_ip:
                cand = m_ip.group(1)
                if not cand.startswith("127.") and not cand.startswith("169.254."):
                    current_ipv4 = cand
    _flush()

    # If scutil reports a connected VPN (e.g. IPv6-only or custom Network Extension) with no matched IPv4 utun yet
    if scutil_names and not any(a["if_type"] in _VPN_IF_TYPES for a in adapters):
        adapters.append(
            {
                "name": scutil_names[0],
                "description": f"{scutil_names[0]} (macOS VPN)",
                "status_up": True,
                "if_type": 53,
                "has_ip": True,
                "ipv4": None,
            }
        )
    return adapters


def _query_adapters_macos() -> list[dict[str, Any]]:
    """Query active macOS VPN interfaces via `ifconfig`, `scutil --nc list`, and `netstat -rn -f inet`."""
    if sys.platform != "darwin":
        return []
    ifconfig_out = ""
    scutil_out = ""
    netstat_out = ""
    try:
        p = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=4)
        if p.returncode == 0:
            ifconfig_out = p.stdout
    except Exception:
        pass
    try:
        p = subprocess.run(["scutil", "--nc", "list"], capture_output=True, text=True, timeout=4)
        if p.returncode == 0:
            scutil_out = p.stdout
    except Exception:
        pass
    try:
        p = subprocess.run(["netstat", "-rn", "-f", "inet"], capture_output=True, text=True, timeout=4)
        if p.returncode == 0:
            netstat_out = p.stdout
    except Exception:
        pass

    routed = parse_macos_route_interfaces(netstat_out)
    scutil_names = parse_macos_scutil_nc(scutil_out)
    return parse_macos_ifconfig(ifconfig_out, routed_ifaces=routed, connected_scutil_names=scutil_names)


_VPN_CACHE: Optional[tuple[float, dict[str, Any]]] = None
_VPN_CACHE_TTL_SECONDS = 2.0


def check_vpn_status(force_refresh: bool = False) -> dict[str, Any]:
    """Check whether the host machine currently has an active VPN connection (cached 2s)."""
    global _VPN_CACHE
    now = time.monotonic()
    if not force_refresh and _VPN_CACHE and (now - _VPN_CACHE[0]) < _VPN_CACHE_TTL_SECONDS:
        return dict(_VPN_CACHE[1])

    if sys.platform == "darwin":
        adapters = _query_adapters_macos()
    else:
        adapters = _query_adapters_win32()
        if not adapters and os.name == "nt":
            adapters = _query_adapters_powershell()

    result = classify_vpn_adapters(adapters)
    _VPN_CACHE = (now, result)
    return dict(result)
