from __future__ import annotations

import io
import os
import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from backend.app import app, image_optimizer
from backend.image_optimizer import (
    ImageOptimizerCache,
    choose_output_format,
    is_allowed_remote_image_url,
    optimize_image_bytes,
)


def _make_sample_image(width: int, height: int, mode: str = "RGB", fmt: str = "JPEG") -> bytes:
    img = Image.new(mode, (width, height), (116, 84, 255, 220) if mode == "RGBA" else (116, 84, 255))
    # Draw gradient stripes so encoder has real detail to compress
    px = img.load()
    for y in range(0, height, 4):
        for x in range(0, width, 4):
            val = (x + y) % 255
            px[x, y] = (val, (val * 2) % 255, 180, 255) if mode == "RGBA" else (val, (val * 2) % 255, 180)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def test_remote_image_url_allowlist_and_ssrf_guard():
    assert is_allowed_remote_image_url("https://metadata-static.plex.tv/gracenote/abc123.jpg")
    assert is_allowed_remote_image_url("https://images.justwatch.com/poster/123/s592/movie.jpg")
    assert is_allowed_remote_image_url("https://image.tmdb.org/t/p/w500/abc.jpg")
    assert is_allowed_remote_image_url("https://artworks.thetvdb.com/banners/v4/series/1/posters/a.jpg")
    assert is_allowed_remote_image_url("https://static.tvmaze.com/uploads/images/original_untouched/1.jpg")

    # Blocked: HTTP, IP literals, loopback, LAN, spoofed suffixes, credentials
    assert not is_allowed_remote_image_url("http://metadata-static.plex.tv/a.jpg")
    assert not is_allowed_remote_image_url("https://127.0.0.1/a.jpg")
    assert not is_allowed_remote_image_url("https://192.168.1.10/a.jpg")
    assert not is_allowed_remote_image_url("https://169.254.169.254/latest/meta-data/")
    assert not is_allowed_remote_image_url("https://plex.tv.evil.com/a.jpg")
    assert not is_allowed_remote_image_url("https://evil.example/poster.jpg")
    assert not is_allowed_remote_image_url("https://user:pass@metadata-static.plex.tv/a.jpg")


def test_optimize_image_downscales_to_webp_without_upscaling():
    # 1. Oversized 2000x3000 poster -> resized to 360x540 WebP
    huge_jpeg = _make_sample_image(2000, 3000, mode="RGB", fmt="JPEG")
    out_bytes, mime = optimize_image_bytes(huge_jpeg, width=360, height=540, fit="contain", fmt="webp")
    assert mime == "image/webp"
    assert len(out_bytes) < len(huge_jpeg)
    with Image.open(io.BytesIO(out_bytes)) as result:
        assert result.size == (360, 540)

    # 2. Small 200x300 poster requested at 480x720 -> never upscaled
    small_jpeg = _make_sample_image(200, 300, mode="RGB", fmt="JPEG")
    out_small, _ = optimize_image_bytes(small_jpeg, width=480, height=720, fit="contain", fmt="webp")
    with Image.open(io.BytesIO(out_small)) as result:
        assert result.size == (200, 300)

    # 3. Portrait 400x600 requested as 180x180 avatar cover crop -> exact 180x180
    portrait = _make_sample_image(400, 600, mode="RGB", fmt="JPEG")
    out_avatar, _ = optimize_image_bytes(portrait, width=180, height=180, fit="cover", fmt="webp")
    with Image.open(io.BytesIO(out_avatar)) as result:
        assert result.size == (180, 180)

    # 4. RGBA PNG -> JPEG fallback composites alpha cleanly
    rgba_png = _make_sample_image(300, 300, mode="RGBA", fmt="PNG")
    out_jpg, mime_jpg = optimize_image_bytes(rgba_png, width=180, height=180, fit="contain", fmt="jpeg")
    assert mime_jpg == "image/jpeg"
    with Image.open(io.BytesIO(out_jpg)) as result:
        assert result.mode == "RGB"
        assert result.size == (180, 180)


def test_choose_output_format():
    assert choose_output_format("image/avif,image/webp,image/apng,*/*") == "webp"
    assert choose_output_format(None) == "webp"
    assert choose_output_format("image/jpeg,image/png") == "jpeg"


def test_disk_cache_lru_pruning(tmp_path: Path):
    cache = ImageOptimizerCache(cache_dir=tmp_path / "thumbs", max_bytes=2000)
    f1 = cache.cache_dir / "aa" / "old.webp"
    f2 = cache.cache_dir / "bb" / "mid.webp"
    f3 = cache.cache_dir / "cc" / "new.webp"
    for idx, f in enumerate((f1, f2, f3)):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * 1000)
        ts = time.time() - (300 - idx * 100)
        os.utime(f, (ts, ts))

    removed = cache.prune_if_needed()
    assert removed >= 2
    assert not f1.exists()
    assert f3.exists()


def test_api_image_proxy_endpoint_and_etag(monkeypatch):
    sample_bytes = _make_sample_image(800, 1200, mode="RGB", fmt="JPEG")
    sample_webp, sample_mime = optimize_image_bytes(sample_bytes, width=360, height=540, fmt="webp")

    async def _fake_remote(url: str, *, width: int, height: int, fit: str = "contain", fmt: str = "webp"):
        assert url == "https://metadata-static.plex.tv/test-poster.jpg"
        assert (width, height) == (360, 540)
        return sample_webp, sample_mime, '"deadbeef12345678"'

    monkeypatch.setattr(image_optimizer, "get_or_fetch_remote", _fake_remote)

    with TestClient(app) as client:
        # SSRF / disallowed host rejected
        bad = client.get("/api/image/proxy", params={"url": "http://127.0.0.1:8765/secret"})
        assert bad.status_code == 400

        bad_host = client.get("/api/image/proxy", params={"url": "https://evil.example/a.jpg"})
        assert bad_host.status_code == 400

        # Valid allowlisted CDN returns optimized WebP + immutable cache headers + ETag
        ok = client.get(
            "/api/image/proxy",
            params={"url": "https://metadata-static.plex.tv/test-poster.jpg", "w": 360, "h": 540},
            headers={"Accept": "image/webp,*/*"},
        )
        assert ok.status_code == 200
        assert ok.headers["content-type"] == "image/webp"
        assert ok.headers["etag"] == '"deadbeef12345678"'
        assert "immutable" in ok.headers["cache-control"]
        assert ok.headers["vary"] == "Accept"

        # Matching If-None-Match returns 304 Not Modified
        not_mod = client.get(
            "/api/image/proxy",
            params={"url": "https://metadata-static.plex.tv/test-poster.jpg", "w": 360, "h": 540},
            headers={"Accept": "image/webp,*/*", "If-None-Match": '"deadbeef12345678"'},
        )
        assert not_mod.status_code == 304
