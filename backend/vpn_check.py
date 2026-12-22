from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
import subprocess
import time
from typing import Any, Optional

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


_VPN_CACHE: Optional[tuple[float, dict[str, Any]]] = None
_VPN_CACHE_TTL_SECONDS = 2.0


def check_vpn_status(force_refresh: bool = False) -> dict[str, Any]:
    """Check whether the host machine currently has an active VPN connection (cached 2s)."""
    global _VPN_CACHE
    now = time.monotonic()
    if not force_refresh and _VPN_CACHE and (now - _VPN_CACHE[0]) < _VPN_CACHE_TTL_SECONDS:
        return dict(_VPN_CACHE[1])

    adapters = _query_adapters_win32()
    if not adapters and os.name == "nt":
        adapters = _query_adapters_powershell()

    result = classify_vpn_adapters(adapters)
    _VPN_CACHE = (now, result)
    return dict(result)
