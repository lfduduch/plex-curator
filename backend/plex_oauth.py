from __future__ import annotations

import ipaddress
import re
import platform
import sys
import urllib.parse
import uuid
from typing import Any, Optional
import httpx

from backend.version import APP_NAME, APP_VERSION


def _plex_platform_and_device() -> tuple[str, str]:
    if sys.platform == "darwin":
        return "macOS", "Mac"
    if sys.platform == "win32":
        return "Windows", "PC"
    return platform.system() or "Linux", "PC"

_PLEX_DIRECT_IP_RE = re.compile(r"^(\d{1,3})-(\d{1,3})-(\d{1,3})-(\d{1,3})\.[a-z0-9]+\.plex\.direct$", re.IGNORECASE)


def is_local_https_url(url: str) -> bool:
    """Return True if url is https:// targeting localhost or a private/LAN IP (where Plex uses *.plex.direct certs)."""
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
    except Exception:
        return False
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return not ip.is_global
    except ValueError:
        return False


def extract_plex_fallback_urls(url: str) -> list[str]:
    """
    Generate ordered local/LAN fallback URLs when a configured Plex URL fails to connect
    (e.g. *.plex.direct blocked by router DNS-rebinding protection, or HTTP vs HTTPS local mismatch).
    """
    raw = (url or "").strip().rstrip("/")
    out: list[str] = []

    def _add(u: str) -> None:
        clean = u.strip().rstrip("/")
        if clean and clean != raw and clean not in out:
            out.append(clean)

    try:
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.hostname or "").strip().lower()
        port = parsed.port or 32400
        scheme = (parsed.scheme or "http").lower()

        # If host is 192-168-1-50.<hash>.plex.direct, extract the raw LAN IP directly!
        m = _PLEX_DIRECT_IP_RE.match(host)
        if m:
            raw_ip = ".".join(m.groups())
            _add(f"http://{raw_ip}:{port}")
            _add(f"https://{raw_ip}:{port}")
        elif host:
            other_scheme = "https" if scheme == "http" else "http"
            _add(f"{other_scheme}://{host}:{port}")

        _add(f"http://127.0.0.1:{port}")
        _add(f"https://127.0.0.1:{port}")
    except Exception:
        pass

    _add("http://127.0.0.1:32400")
    _add("https://127.0.0.1:32400")
    return out


_is_local_https_url = is_local_https_url


def _plex_tv_headers(client_id: str, token: Optional[str] = None) -> dict[str, str]:
    plat, dev = _plex_platform_and_device()
    headers = {
        "Accept": "application/json",
        "X-Plex-Product": APP_NAME,
        "X-Plex-Version": APP_VERSION,
        "X-Plex-Client-Identifier": client_id,
        "X-Plex-Platform": plat,
        "X-Plex-Device": dev,
        "X-Plex-Device-Name": "Plex Curator",
    }
    if token:
        headers["X-Plex-Token"] = token
    return headers


class PlexOAuthClient:
    """
    Official Plex PIN / OAuth login flow (just like signing into Plex on a Smart TV).
    Zero manual X-Plex-Token copy-paste required!
    """

    def __init__(self) -> None:
        self._pending_pins: dict[int, dict[str, Any]] = {}

    async def start_pin_login(self, client_id: Optional[str] = None) -> dict[str, Any]:
        cid = client_id or f"plex-curator-{uuid.uuid4().hex[:12]}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                "https://plex.tv/api/v2/pins",
                params={"strong": "true"},
                headers=_plex_tv_headers(cid),
            )
            resp.raise_for_status()
            data = resp.json()

        pin_id = int(data["id"])
        code = str(data["code"])
        plat, dev = _plex_platform_and_device()
        params = urllib.parse.urlencode(
            {
                "clientID": cid,
                "code": code,
                "context[device][product]": APP_NAME,
                "context[device][platform]": plat,
                "context[device][device]": dev,
            }
        )
        auth_url = f"https://app.plex.tv/auth#?{params}"
        self._pending_pins[pin_id] = {"client_id": cid, "code": code}
        return {
            "pin_id": pin_id,
            "code": code,
            "client_id": cid,
            "auth_url": auth_url,
            "expires_in": data.get("expiresIn", 1800),
        }

    async def poll_pin(self, pin_id: int) -> dict[str, Any]:
        info = self._pending_pins.get(pin_id)
        if not info:
            raise ValueError("Sessão de login Plex expirada. Clique novamente para iniciar.")

        cid = info["client_id"]
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"https://plex.tv/api/v2/pins/{pin_id}",
                headers=_plex_tv_headers(cid),
            )
            resp.raise_for_status()
            data = resp.json()

        auth_token = (data.get("authToken") or "").strip()
        if not auth_token:
            return {"authorized": False, "pin_id": pin_id}

        # Discover user's best reachable Plex Media Server automatically!
        server_info = await self.discover_best_server(auth_token, cid)
        self._pending_pins.pop(pin_id, None)
        return {
            "authorized": True,
            "token": server_info.get("token") or auth_token,
            "server_url": server_info["url"],
            "server_name": server_info["name"],
            "reachable": bool(server_info.get("reachable", False)),
            "servers": server_info["servers"],
        }

    async def _probe_server_url(
        self, url: str, token: str, timeout: float = 3.5
    ) -> Optional[dict[str, Any]]:
        """Actively test whether a candidate Plex server URL is reachable and accepts the token."""
        clean_url = (url or "").strip().rstrip("/")
        if not clean_url:
            return None
        # Local/LAN Plex servers often serve self-signed or *.plex.direct certs on raw IPs
        verify_ssl = not _is_local_https_url(clean_url)
        try:
            async with httpx.AsyncClient(
                timeout=timeout, verify=verify_ssl, follow_redirects=True
            ) as client:
                r = await client.get(
                    f"{clean_url}/",
                    headers={"Accept": "application/json", "X-Plex-Token": token},
                )
                if r.status_code == 200:
                    mc = r.json().get("MediaContainer", {})
                    if isinstance(mc, dict) and (mc.get("friendlyName") or mc.get("machineIdentifier")):
                        return {
                            "url": clean_url,
                            "name": str(mc.get("friendlyName") or "Plex Server"),
                            "token": token,
                        }
        except Exception:
            pass
        return None

    async def discover_best_server(self, token: str, client_id: str) -> dict[str, Any]:
        """
        Actively probe localhost (HTTP & HTTPS) and all connections from plex.tv/api/v2/resources
        (including raw local IPs to bypass router *.plex.direct DNS-rebinding blocks!) and return
        the first reachable Plex Media Server URL + working server token.
        """
        import asyncio

        # 1. Fast direct localhost probe (HTTP + HTTPS for 'Secure connections: Required')
        for local_url in ("http://127.0.0.1:32400", "https://127.0.0.1:32400"):
            hit = await self._probe_server_url(local_url, token, timeout=2.5)
            if hit:
                return {
                    "url": hit["url"],
                    "name": hit["name"],
                    "token": hit["token"],
                    "reachable": True,
                    "servers": [{"name": hit["name"], "url": hit["url"], "local": True}],
                }

        # 2. Query plex.tv/api/v2/resources (including HTTPS & relay as last resort)
        candidates: list[tuple[tuple[int, int, int], str, str, str, bool]] = []
        seen_urls: set[str] = set()
        servers_summary: list[dict[str, Any]] = []

        def _add_cand(
            prio: tuple[int, int, int], srv_name: str, cand_url: str, cand_token: str, is_local: bool
        ) -> None:
            u = (cand_url or "").strip().rstrip("/")
            if not u or u in seen_urls:
                return
            seen_urls.add(u)
            candidates.append((prio, srv_name, u, cand_token, is_local))

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://plex.tv/api/v2/resources",
                    params={"includeHttps": "1", "includeRelay": "1"},
                    headers=_plex_tv_headers(client_id, token=token),
                )
                if resp.status_code == 200:
                    for res in resp.json() or []:
                        if "server" not in str(res.get("provides") or ""):
                            continue
                        name = str(res.get("name") or "Plex Server")
                        owned = bool(res.get("owned", True))
                        srv_token = str(res.get("accessToken") or "").strip() or token
                        own_rank = 0 if owned else 1
                        conns = res.get("connections") or []
                        for c in conns:
                            is_local = bool(c.get("local"))
                            is_relay = bool(c.get("relay"))
                            addr = str(c.get("address") or "").strip()
                            port = int(c.get("port") or 32400)
                            uri = str(c.get("uri") or "").strip().rstrip("/")
                            proto = str(c.get("protocol") or "http").lower()

                            # Also try direct localhost on custom port if server is local
                            if is_local and port != 32400:
                                _add_cand((own_rank, 0, 0), name, f"http://127.0.0.1:{port}", srv_token, True)
                                _add_cand((own_rank, 0, 1), name, f"https://127.0.0.1:{port}", srv_token, True)

                            # Prefer raw local IP before *.plex.direct (avoids router DNS-rebinding blocks!)
                            if is_local and addr and not is_relay:
                                _add_cand((own_rank, 1, 0), name, f"http://{addr}:{port}", srv_token, True)
                                _add_cand((own_rank, 1, 1), name, f"https://{addr}:{port}", srv_token, True)
                            if uri:
                                rank_net = 2 if (is_local and not is_relay) else (4 if is_relay else 3)
                                rank_proto = 0 if proto == "https" else 1
                                _add_cand((own_rank, rank_net, rank_proto), name, uri, srv_token, is_local)

                        if conns:
                            servers_summary.append(
                                {
                                    "name": name,
                                    "url": conns[0].get("uri"),
                                    "local": bool(conns[0].get("local")),
                                    "owned": owned,
                                }
                            )
        except Exception:
            pass

        candidates.sort(key=lambda item: item[0])

        # 3. Probe top candidates concurrently and pick the highest-priority one that actually responds!
        probe_batch = candidates[:12]
        if probe_batch:
            results = await asyncio.gather(
                *(self._probe_server_url(u, t, timeout=4.0) for _, _, u, t, _ in probe_batch),
                return_exceptions=True,
            )
            for (_, srv_name, _, _, _), res in zip(probe_batch, results):
                if isinstance(res, dict) and res.get("url"):
                    return {
                        "url": res["url"],
                        "name": res.get("name") or srv_name,
                        "token": res.get("token") or token,
                        "reachable": True,
                        "servers": servers_summary,
                    }

        # Fallback if all probes failed (e.g. Plex Media Server is currently closed)
        if candidates:
            _, srv_name, best_url, best_tok, _ = candidates[0]
            return {
                "url": best_url,
                "name": srv_name,
                "token": best_tok,
                "reachable": False,
                "servers": servers_summary,
            }
        return {
            "url": "http://127.0.0.1:32400",
            "name": "Plex Local",
            "token": token,
            "reachable": False,
            "servers": [],
        }
