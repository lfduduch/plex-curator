from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import os
import time
import urllib.parse
from pathlib import Path
from typing import Literal, Optional

import httpx
from PIL import Image, ImageOps

from backend.config import get_app_data_dir

# Guard against decompression bombs while allowing legitimate 4K/8K source posters
Image.MAX_IMAGE_PIXELS = 45_000_000

ImageFit = Literal["contain", "cover"]
ImageFormat = Literal["webp", "jpeg"]

ALLOWED_IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
MAX_SOURCE_IMAGE_BYTES = 16 * 1024 * 1024
DEFAULT_CACHE_MAX_BYTES = 250 * 1024 * 1024  # 250 MB local SSD LRU cache

# Strict HTTPS host allowlist for remote media artwork CDNs (SSRF protection)
ALLOWED_REMOTE_IMAGE_HOST_SUFFIXES: tuple[str, ...] = (
    "plex.tv",
    "justwatch.com",
    "tmdb.org",
    "thetvdb.com",
    "tvmaze.com",
    "media-amazon.com",
    "metahub.space",
    "fanart.tv",
    "gracenote.com",
)


def is_allowed_remote_image_url(url: str) -> bool:
    """Validate that a remote image URL is HTTPS and on an allowlisted media CDN host."""
    raw = (url or "").strip()
    if not raw or len(raw) > 2048:
        return False
    try:
        parsed = urllib.parse.urlparse(raw)
    except Exception:
        return False
    if parsed.scheme.lower() != "https":
        return False
    if parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False
    # Reject raw IP literals (prevents loopback / LAN / link-local SSRF)
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    return any(
        host == suffix or host.endswith(f".{suffix}")
        for suffix in ALLOWED_REMOTE_IMAGE_HOST_SUFFIXES
    )


def choose_output_format(accept_header: Optional[str]) -> ImageFormat:
    """Return 'webp' when supported by the client Accept header, else 'jpeg'."""
    accept = (accept_header or "").lower()
    if not accept or "image/webp" in accept or "*/*" in accept:
        return "webp"
    return "jpeg"


def optimize_image_bytes(
    raw_bytes: bytes,
    *,
    width: int,
    height: int,
    fit: ImageFit = "contain",
    fmt: ImageFormat = "webp",
    quality: int = 82,
) -> tuple[bytes, str]:
    """
    Resize and re-encode image bytes using Pillow Lanczos downscaling.
    Never upscales smaller source images to avoid wasting bytes or adding blur.
    """
    with Image.open(io.BytesIO(raw_bytes)) as opened:
        img = ImageOps.exif_transpose(opened)
        src_w, src_h = img.size
        if src_w <= 0 or src_h <= 0:
            raise ValueError("Dimensões de imagem inválidas.")

        if fit == "cover":
            # Compute target dimensions without upscaling beyond source
            scale = min(1.0, src_w / max(1, width), src_h / max(1, height))
            target_w = max(1, int(round(width * scale)))
            target_h = max(1, int(round(height * scale)))
            # Bias vertical crop slightly upward (0.25) so portraits/avatars keep faces centered
            img = ImageOps.fit(
                img,
                (target_w, target_h),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.25),
            )
        else:
            if src_w > width or src_h > height:
                img = img.copy()
                img.thumbnail((width, height), Image.Resampling.LANCZOS)

        out = io.BytesIO()
        if fmt == "webp":
            has_alpha = img.mode in ("RGBA", "LA") or (
                img.mode == "P" and "transparency" in img.info
            )
            converted = img.convert("RGBA" if has_alpha else "RGB")
            converted.save(out, format="WEBP", quality=quality, method=4)
            return out.getvalue(), "image/webp"

        # JPEG fallback: composite alpha onto app obsidian background (#09090F)
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (9, 9, 15))
            bg.paste(rgba, mask=rgba.split()[-1])
            converted = bg
        else:
            converted = img.convert("RGB")
        converted.save(out, format="JPEG", quality=quality, optimize=True, progressive=True)
        return out.getvalue(), "image/jpeg"


class ImageOptimizerCache:
    """
    Async image optimizer with local SSD disk cache, in-flight deduplication,
    connection pooling, and bounded LRU eviction.
    """

    def __init__(
        self,
        cache_dir: Optional[Path] = None,
        max_bytes: int = DEFAULT_CACHE_MAX_BYTES,
    ) -> None:
        self.cache_dir = cache_dir or (get_app_data_dir() / "thumb_cache")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes
        self._inflight: dict[str, asyncio.Lock] = {}
        self._client: Optional[httpx.AsyncClient] = None
        self._writes_since_prune = 0

    def _get_http_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(12.0, connect=5.0),
                follow_redirects=True,
                limits=httpx.Limits(max_connections=24, max_keepalive_connections=12),
                headers={"User-Agent": "PlexCurator/1.0"},
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    def _cache_key(
        self,
        source_id: str,
        width: int,
        height: int,
        fit: ImageFit,
        fmt: ImageFormat,
    ) -> str:
        payload = f"v1|{source_id}|{width}x{height}|{fit}|{fmt}".encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def _cache_path(self, key: str, fmt: ImageFormat) -> Path:
        ext = "webp" if fmt == "webp" else "jpg"
        return self.cache_dir / key[:2] / f"{key}.{ext}"

    def _read_cached(self, path: Path) -> Optional[bytes]:
        try:
            if not path.is_file():
                return None
            data = path.read_bytes()
            if not data:
                return None
            # Touch mtime lazily (at most once per hour) for LRU ordering
            now = time.time()
            try:
                if now - path.stat().st_mtime > 3600:
                    os.utime(path, (now, now))
            except OSError:
                pass
            return data
        except OSError:
            return None

    def _write_cached(self, path: Path, data: bytes) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")
            tmp_path.write_bytes(data)
            os.replace(tmp_path, path)
            self._writes_since_prune += 1
            if self._writes_since_prune >= 60:
                self._writes_since_prune = 0
                self.prune_if_needed()
        except OSError:
            pass

    def prune_if_needed(self) -> int:
        """Evict oldest cached thumbnails when cache exceeds max_bytes. Returns files removed."""
        if not self.cache_dir.exists():
            return 0
        entries: list[tuple[float, int, Path]] = []
        total = 0
        for p in self.cache_dir.rglob("*"):
            if not p.is_file():
                continue
            try:
                st = p.stat()
                entries.append((st.st_mtime, st.st_size, p))
                total += st.st_size
            except OSError:
                continue
        if total <= self.max_bytes:
            return 0
        target = int(self.max_bytes * 0.8)
        entries.sort(key=lambda item: item[0])  # oldest first
        removed = 0
        for _, size, p in entries:
            if total <= target:
                break
            try:
                p.unlink()
                total -= size
                removed += 1
            except OSError:
                continue
        return removed

    def _get_lock(self, key: str) -> asyncio.Lock:
        lock = self._inflight.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._inflight[key] = lock
        return lock

    async def get_or_fetch_remote(
        self,
        url: str,
        *,
        width: int,
        height: int,
        fit: ImageFit = "contain",
        fmt: ImageFormat = "webp",
    ) -> tuple[bytes, str, str]:
        """Fetch an allowlisted remote CDN image, resize/convert to WebP/JPEG, and cache on disk."""
        if not is_allowed_remote_image_url(url):
            raise PermissionError("Origem de imagem não permitida.")

        key = self._cache_key(f"remote:{url}", width, height, fit, fmt)
        media_type = "image/webp" if fmt == "webp" else "image/jpeg"
        etag = f'"{key[:16]}"'
        cache_path = self._cache_path(key, fmt)

        cached = self._read_cached(cache_path)
        if cached is not None:
            return cached, media_type, etag

        lock = self._get_lock(key)
        try:
            async with lock:
                cached = self._read_cached(cache_path)
                if cached is not None:
                    return cached, media_type, etag

                client = self._get_http_client()
                resp = await client.get(url)
                # Re-validate final URL after any redirects
                if not is_allowed_remote_image_url(str(resp.url)):
                    raise PermissionError("Redirecionamento para origem de imagem não permitida.")
                resp.raise_for_status()

                raw_ct = (resp.headers.get("content-type") or "image/jpeg").split(";", 1)[0].strip().lower()
                if raw_ct not in ALLOWED_IMAGE_MIMES:
                    raise ValueError(f"Tipo de imagem não suportado: {raw_ct}")
                if len(resp.content) > MAX_SOURCE_IMAGE_BYTES:
                    raise OverflowError("Imagem excede o limite permitido.")

                optimized, out_ct = await asyncio.to_thread(
                    optimize_image_bytes,
                    resp.content,
                    width=width,
                    height=height,
                    fit=fit,
                    fmt=fmt,
                )
                await asyncio.to_thread(self._write_cached, cache_path, optimized)
                return optimized, out_ct, etag
        finally:
            if not lock.locked():
                self._inflight.pop(key, None)

    async def get_or_fetch_plex(
        self,
        *,
        plex_url: str,
        token: str,
        path: str,
        width: int,
        height: int,
        fit: ImageFit = "contain",
        fmt: ImageFormat = "webp",
        verify_ssl: bool = True,
    ) -> tuple[bytes, str, str]:
        """Fetch a local Plex server artwork, enforce target dimensions + WebP, and cache on disk."""
        base = plex_url.rstrip("/")
        key = self._cache_key(f"plex:{base}{path}", width, height, fit, fmt)
        media_type = "image/webp" if fmt == "webp" else "image/jpeg"
        etag = f'"{key[:16]}"'
        cache_path = self._cache_path(key, fmt)

        cached = self._read_cached(cache_path)
        if cached is not None:
            return cached, media_type, etag

        lock = self._get_lock(key)
        try:
            async with lock:
                cached = self._read_cached(cache_path)
                if cached is not None:
                    return cached, media_type, etag

                transcode_url = f"{base}/photo/:/transcode"
                params = {
                    "width": str(width),
                    "height": str(height),
                    "minSize": "1",
                    "upscale": "0",
                    "url": path,
                    "X-Plex-Token": token,
                }
                async with httpx.AsyncClient(timeout=12.0, verify=verify_ssl) as client:
                    resp = await client.get(transcode_url, params=params)
                    if resp.status_code != 200:
                        resp = await client.get(
                            f"{base}{path}",
                            headers={"X-Plex-Token": token},
                        )
                    resp.raise_for_status()
                    raw_ct = (resp.headers.get("content-type") or "image/jpeg").split(";", 1)[0].strip().lower()
                    if raw_ct not in ALLOWED_IMAGE_MIMES:
                        raise ValueError(f"Tipo de imagem não suportado: {raw_ct}")
                    if len(resp.content) > MAX_SOURCE_IMAGE_BYTES:
                        raise OverflowError("Imagem excede o limite permitido.")

                optimized, out_ct = await asyncio.to_thread(
                    optimize_image_bytes,
                    resp.content,
                    width=width,
                    height=height,
                    fit=fit,
                    fmt=fmt,
                )
                await asyncio.to_thread(self._write_cached, cache_path, optimized)
                return optimized, out_ct, etag
        finally:
            if not lock.locked():
                self._inflight.pop(key, None)
