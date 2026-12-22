import asyncio
from backend.config import IndexerSettings, QBittorrentSettings
from backend.qbittorrent_client import (
    QBittorrentClient,
    build_magnet_from_hash,
    select_primary_video_indices,
)
from backend.torznab_client import TorznabClient


def test_select_primary_video_movie_skips_txt_nfo_sample_jpg():
    files = [
        {"index": 0, "name": "Poor.Things.2023/Downloaded from TGx.txt", "size": 1200},
        {"index": 1, "name": "Poor.Things.2023/Poor.Things.2023.nfo", "size": 3400},
        {"index": 2, "name": "Poor.Things.2023/Sample/sample.mkv", "size": 52_000_000},
        {"index": 3, "name": "Poor.Things.2023/Poor.Things.2023.2160p.HDR.mkv", "size": 14_800_000_000},
        {"index": 4, "name": "Poor.Things.2023/poster.jpg", "size": 180_000},
        {"index": 5, "name": "Poor.Things.2023/README.exe", "size": 40_000},
    ]
    keep, skip, kept_names, skipped_names = select_primary_video_indices(
        files=files, media_type="movie"
    )
    assert keep == [3]
    assert sorted(skip) == [0, 1, 2, 4, 5]
    assert kept_names == ["Poor.Things.2023/Poor.Things.2023.2160p.HDR.mkv"]
    assert len(skipped_names) == 5


def test_select_primary_video_episode_picks_exact_episode_only():
    files = [
        {"index": 0, "name": "Release/RARBG.txt", "size": 30},
        {"index": 1, "name": "Release/Severance.S02E01.2160p.HDR.mkv", "size": 6_200_000_000},
        {"index": 2, "name": "Release/Severance.S02E02.2160p.HDR.mkv", "size": 6_400_000_000},
        {"index": 3, "name": "Release/Severance.S02E02.sample.mkv", "size": 45_000_000},
        {"index": 4, "name": "Release/Screens/screen1.png", "size": 350_000},
    ]
    keep, skip, kept_names, skipped_names = select_primary_video_indices(
        files=files, media_type="show", season=2, episode=1
    )
    assert keep == [1]
    assert sorted(skip) == [0, 2, 3, 4]
    assert kept_names == ["Release/Severance.S02E01.2160p.HDR.mkv"]


def test_build_magnet_from_hash():
    mag = build_magnet_from_hash("abcdef1234567890abcdef1234567890abcdef12", "Severance S02E01")
    assert mag.startswith("magnet:?xt=urn:btih:ABCDEF1234567890ABCDEF1234567890ABCDEF12")
    assert "&tr=" in mag


def test_embedded_engine_never_auto_launches_qbittorrent(monkeypatch):
    launched = {"called": False}

    async def _fake_ensure_running(self, *args, **kwargs):
        launched["called"] = True
        raise AssertionError("qBittorrent must NEVER be auto-launched when engine == 'embedded'")

    async def _fake_is_reachable(self):
        return False

    monkeypatch.setattr(QBittorrentClient, "ensure_running", _fake_ensure_running)
    monkeypatch.setattr(QBittorrentClient, "is_reachable", _fake_is_reachable)

    qb_cfg = QBittorrentSettings(engine="embedded", auto_launch=True)
    idx_cfg = IndexerSettings(provider="direct", use_qbittorrent_plugins=True)
    torznab = TorznabClient(idx_cfg, qb_settings=qb_cfg)

    res = asyncio.run(torznab._query_qbittorrent_plugins("The Odyssey 2026"))
    assert res == []
    assert launched["called"] is False

    qb = QBittorrentClient(qb_cfg)
    assert asyncio.run(qb.search_via_plugins("The Odyssey 2026", allow_auto_launch=True)) == []
    assert asyncio.run(qb.get_search_plugins(allow_auto_launch=True)) == []
    assert launched["called"] is False
