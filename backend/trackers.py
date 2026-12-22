from __future__ import annotations

import ipaddress
import json
import urllib.parse
from backend.config import get_app_data_dir
from backend.version import get_resource_path

# Curated high-availability public UDP + HTTP/HTTPS trackers for rapid peer discovery
DEFAULT_FAST_TRACKERS: list[str] = [
    "udp://tracker.opentrackr.org:1337/announce",
    "http://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://tracker.dler.org:6969/announce",
    "udp://open.demonii.com:1337/announce",
    "udp://exodus.desync.com:6969/announce",
    "udp://explodie.org:6969/announce",
    "udp://tracker.tiny-vps.com:6969/announce",
    "udp://tracker.bittor.pw:1337/announce",
    "udp://tracker.tryhackx.org:6969/announce",
    "udp://tracker-udp.gbitt.info:80/announce",
    "udp://retracker01-msk-virt.corbina.net:80/announce",
    "udp://opentracker.io:6969/announce",
    "udp://open.free-tracker.ga:6969/announce",
    "udp://leet-tracker.moe:1337/announce",
    "udp://isk.richardsw.club:6969/announce",
    "https://tracker.gbitt.info:443/announce",
    "http://tracker.gbitt.info:80/announce",
    "https://tracker.tamersunion.org:443/announce",
]

_ALLOWED_TRACKER_SCHEMES = {"udp", "http", "https"}


def is_safe_public_tracker_url(url: str) -> bool:
    """
    Validate tracker URL against SSRF:
    - Only allow udp://, http://, https://
    - Reject localhost, .local, .internal, link-local, loopback, RFC1918 private IPs, and control chars.
    """
    raw = str(url or "").strip()
    if not raw or len(raw) > 512 or any(ch in raw for ch in ("\r", "\n", "\x00", " ")):
        return False
    try:
        parsed = urllib.parse.urlparse(raw)
    except Exception:
        return False
    if parsed.scheme.lower() not in _ALLOWED_TRACKER_SCHEMES:
        return False
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or host in ("localhost", "ip6-localhost") or host.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            return False
    except ValueError:
        # Domain name: must contain at least one dot and valid hostname chars
        if "." not in host:
            return False
    return True


def load_fast_trackers() -> list[str]:
    """Combine curated fast UDP/HTTP trackers with validated remote trackers from sources.json."""
    seen: set[str] = set()
    trackers: list[str] = []

    def _add(url: str) -> None:
        u = str(url or "").strip()
        if u and u not in seen and is_safe_public_tracker_url(u):
            seen.add(u)
            trackers.append(u)

    for t in DEFAULT_FAST_TRACKERS:
        _add(t)

    for candidate_path in (
        get_app_data_dir() / "sources_cache.json",
        get_resource_path("sources.json"),
    ):
        if candidate_path.exists():
            try:
                data = json.loads(candidate_path.read_text(encoding="utf-8-sig"))
                for t in data.get("public_trackers") or []:
                    _add(t)
                break
            except Exception:
                pass
    return trackers


def build_magnet_from_hash(info_hash: str, title: str = "media") -> str:
    """Build a pure magnet URI from an info_hash enriched with fast public trackers."""
    dn = urllib.parse.quote(title or "media")
    tr = "".join(f"&tr={urllib.parse.quote(t, safe='')}" for t in load_fast_trackers())
    return f"magnet:?xt=urn:btih:{info_hash.strip().upper()}&dn={dn}{tr}"


def enrich_magnet_with_trackers(magnet_url: str, extra_trackers: list[str] | None = None) -> str:
    """Append missing high-speed trackers to a magnet link for rapid peer discovery."""
    raw = (magnet_url or "").strip()
    if not raw.startswith("magnet:?"):
        return raw
    trackers = extra_trackers if extra_trackers is not None else load_fast_trackers()
    lower_raw = raw.lower()
    additions: list[str] = []
    for tr in trackers:
        if not is_safe_public_tracker_url(tr):
            continue
        encoded = urllib.parse.quote(tr, safe="")
        if encoded.lower() not in lower_raw and tr.lower() not in lower_raw:
            additions.append(f"&tr={encoded}")
    return raw + "".join(additions)
