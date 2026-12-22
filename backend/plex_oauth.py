from __future__ import annotations

import urllib.parse
import uuid
from typing import Any, Optional
import httpx

from backend.version import APP_NAME, APP_VERSION


def _plex_tv_headers(client_id: str, token: Optional[str] = None) -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "X-Plex-Product": APP_NAME,
        "X-Plex-Version": APP_VERSION,
        "X-Plex-Client-Identifier": client_id,
        "X-Plex-Platform": "Windows",
        "X-Plex-Device": "PC",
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
        params = urllib.parse.urlencode(
            {
                "clientID": cid,
                "code": code,
                "context[device][product]": APP_NAME,
                "context[device][platform]": "Windows",
                "context[device][device]": "PC",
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

        # Discover user's best local Plex Media Server automatically!
        server_info = await self.discover_best_server(auth_token, cid)
        self._pending_pins.pop(pin_id, None)
        return {
            "authorized": True,
            "token": auth_token,
            "server_url": server_info["url"],
            "server_name": server_info["name"],
            "servers": server_info["servers"],
        }

    async def discover_best_server(self, token: str, client_id: str) -> dict[str, Any]:
        """
        Query plex.tv/api/v2/resources to find the user's owned Plex Media Server,
        preferring direct localhost (127.0.0.1:32400) or LAN local connection.
        """
        # First check if Plex is running right on localhost with this token
        try:
            async with httpx.AsyncClient(timeout=3.0) as local_c:
                r = await local_c.get(
                    "http://127.0.0.1:32400/",
                    headers={"Accept": "application/json", "X-Plex-Token": token},
                )
                if r.status_code == 200:
                    mc = r.json().get("MediaContainer", {})
                    return {
                        "url": "http://127.0.0.1:32400",
                        "name": mc.get("friendlyName", "Plex Local"),
                        "servers": [{"name": mc.get("friendlyName", "Plex Local"), "url": "http://127.0.0.1:32400", "local": True}],
                    }
        except Exception:
            pass

        servers: list[dict[str, Any]] = []
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://plex.tv/api/v2/resources",
                    params={"includeHttps": "1", "includeRelay": "0"},
                    headers=_plex_tv_headers(client_id, token=token),
                )
                if resp.status_code == 200:
                    for res in resp.json() or []:
                        if "server" not in str(res.get("provides") or ""):
                            continue
                        name = str(res.get("name") or "Plex Server")
                        owned = bool(res.get("owned", True))
                        conns = res.get("connections") or []
                        # Prefer local HTTP/HTTPS connections over remote
                        conns.sort(key=lambda c: (0 if c.get("local") else 1, 0 if "127.0.0.1" in str(c.get("uri")) else 1))
                        if conns:
                            servers.append(
                                {
                                    "name": name,
                                    "url": conns[0].get("uri"),
                                    "local": bool(conns[0].get("local")),
                                    "owned": owned,
                                }
                            )
        except Exception:
            pass

        servers.sort(key=lambda s: (0 if s.get("owned") else 1, 0 if s.get("local") else 1))
        if servers:
            return {"url": servers[0]["url"], "name": servers[0]["name"], "servers": servers}
        return {"url": "http://127.0.0.1:32400", "name": "Plex Local", "servers": []}
