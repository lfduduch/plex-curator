from pathlib import Path
from backend.embedded_downloader import (
    EmbeddedAria2Engine,
    enrich_magnet_with_trackers,
    parse_torrent_files_from_bencode,
)
from backend.qbittorrent_client import select_primary_video_indices
from backend.updater import is_newer_version, parse_semver, verify_sha256


def _bencode(obj) -> bytes:
    if isinstance(obj, int):
        return f"i{obj}e".encode()
    if isinstance(obj, bytes):
        return f"{len(obj)}:".encode() + obj
    if isinstance(obj, str):
        b = obj.encode("utf-8")
        return f"{len(b)}:".encode() + b
    if isinstance(obj, list):
        return b"l" + b"".join(_bencode(i) for i in obj) + b"e"
    if isinstance(obj, dict):
        items = sorted(obj.items(), key=lambda kv: kv[0] if isinstance(kv[0], bytes) else kv[0].encode())
        return b"d" + b"".join(_bencode(k) + _bencode(v) for k, v in items) + b"e"
    raise TypeError(type(obj))


def test_bencode_parser_and_video_only_selection():
    torrent_bytes = _bencode(
        {
            b"info": {
                b"name": b"Severance.S02E01.2160p.HDR",
                b"files": [
                    {b"length": 1200, b"path": [b"Downloaded_From_Site.txt"]},
                    {b"length": 45_000_000, b"path": [b"Sample", b"sample.mkv"]},
                    {b"length": 6_100_000_000, b"path": [b"Severance.S02E01.2160p.HDR.mkv"]},
                    {b"length": 2500, b"path": [b"info.nfo"]},
                ],
            }
        }
    )
    files = parse_torrent_files_from_bencode(torrent_bytes)
    assert len(files) == 4
    assert files[2]["aria2_index"] == 3  # 1-based for aria2 select-file

    keep, skip, kept_names, skipped_names = select_primary_video_indices(
        files=files, media_type="show", season=2, episode=1
    )
    assert keep == [2]
    assert sorted(skip) == [0, 1, 3]
    assert kept_names == ["Severance.S02E01.2160p.HDR/Severance.S02E01.2160p.HDR.mkv"]
    assert len(skipped_names) == 3


def test_semver_comparison_and_sha256_verification(tmp_path: Path):
    assert parse_semver("v1.2.10") == (1, 2, 10)
    assert is_newer_version("v1.2.0", "1.1.0") is True
    assert is_newer_version("v1.1.0", "1.1.0") is False
    assert is_newer_version("v1.0.9", "1.1.0") is False

    sample = tmp_path / "update.bin"
    sample.write_bytes(b"plex-curator-release")
    import hashlib
    expected = hashlib.sha256(b"plex-curator-release").hexdigest()
    assert verify_sha256(sample, expected) is True
    assert verify_sha256(sample, "0" * 64) is False


def test_aria2_magnet_enrichment_and_fast_launch_args(tmp_path: Path):
    base_magnet = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=Test"
    enriched = enrich_magnet_with_trackers(
        base_magnet,
        ["udp://tracker.opentrackr.org:1337/announce", "http://tracker.opentrackr.org:1337/announce"],
    )
    assert "tracker.opentrackr.org" in enriched
    assert enriched.count("tracker.opentrackr.org") == 2
    # Idempotent: does not duplicate trackers already present
    assert enrich_magnet_with_trackers(enriched, ["udp://tracker.opentrackr.org:1337/announce"]) == enriched

    engine = EmbeddedAria2Engine()
    args = engine.build_launch_args(tmp_path / "aria2c.exe")
    assert "--disable-ipv6=true" in args
    assert "--enable-dht6=false" in args
    assert "--bt-tracker-connect-timeout=5" in args
    assert "--bt-tracker-timeout=8" in args
    assert "--bt-request-peer-speed-limit=50M" in args
    assert "--bt-max-peers=150" in args
    assert "--disk-cache=128M" in args
    assert "--bt-remove-unselected-file=true" in args
    assert "--rpc-save-upload-metadata=false" in args
    assert any(a.startswith("--bt-tracker=") and "opentrackr" in a for a in args)
