from pathlib import Path
from backend.config import QBittorrentSettings
from backend.models import DownloadJob
from backend.organizer import build_plex_episode_path, organize_completed_download


def test_plex_naming_sanitizes_invalid_windows_chars(tmp_path: Path):
    dest = build_plex_episode_path(
        library_path=str(tmp_path),
        show_title="Star Wars: Andor?",
        show_year=2022,
        season=2,
        episode=5,
        episode_title='Who/What: Is "Axis"?',
        extension=".mkv",
    )
    assert dest.parent.name == "Season 02"
    assert dest.parent.parent.name == "Star Wars Andor (2022)"
    assert dest.name == "Star Wars Andor (2022) - S02E05 - WhoWhat Is Axis.mkv"


def test_organize_completed_download_hardlinks_video_and_subtitle(tmp_path: Path):
    lib = tmp_path / "PlexTV"
    staging = lib / ".plex-curator-downloads" / "ReleaseFolder"
    staging.mkdir(parents=True)

    # Create sample (small) and real episode (larger) + subtitle
    (staging / "sample.mkv").write_bytes(b"0" * 1024)
    ep_file = staging / "Severance.S02E04.2160p.HDR10Plus.mkv"
    ep_file.write_bytes(b"X" * 8192)
    sub_file = staging / "Severance.S02E04.2160p.HDR10Plus.pt.srt"
    sub_file.write_text("1\n00:00:01,000 --> 00:00:03,000\nOlá\n", encoding="utf-8")

    job = DownloadJob(
        id="job123",
        show_title="Severance",
        show_year=2022,
        library_section_id="1",
        library_path=str(lib),
        season=2,
        episode=4,
        episode_title="Woe's Hollow",
        torrent_title="Severance.S02E04.2160p.HDR10Plus",
        status="organizing",
    )

    final_path = organize_completed_download(job, str(staging), QBittorrentSettings(link_mode="hardlink"))
    assert final_path.exists()
    assert final_path.stat().st_size == 8192
    assert final_path.name == "Severance (2022) - S02E04 - Woe's Hollow.mkv"

    expected_sub = final_path.with_name("Severance (2022) - S02E04 - Woe's Hollow.pt.srt")
    assert expected_sub.exists()


def test_organize_embedded_engine_moves_video_and_deletes_staging_txt_nfo(tmp_path: Path):
    lib = tmp_path / "PlexTV"
    staging_root = lib / ".plex-curator-downloads"
    torrent_dir = staging_root / "www.UIndex.org - House S01E01"
    torrent_dir.mkdir(parents=True)

    ep_file = torrent_dir / "House S01E01 Pilot 1080p.mkv"
    ep_file.write_bytes(b"V" * 16384)
    # Boundary-piece junk files left by BitTorrent + stray .torrent metadata
    (torrent_dir / "House S01E01 Pilot 1080p.mkv.nfo").write_text("nfo", encoding="utf-8")
    (torrent_dir / "Torrent Downloaded From UIndex.org.txt").write_text("txt", encoding="utf-8")
    stray_torrent = staging_root / "758f0a143ad6751279a21150f7d0b61af4a2501c.torrent"
    stray_torrent.write_bytes(b"d4:infode")

    job = DownloadJob(
        id="emb123",
        engine="embedded",
        show_title="House",
        show_year=2004,
        library_section_id="2",
        library_path=str(lib),
        season=1,
        episode=1,
        episode_title="Pilot",
        torrent_title="House S01E01 Pilot 1080p",
        staging_path=str(staging_root),
        status="organizing",
    )

    final_path = organize_completed_download(job, str(ep_file), QBittorrentSettings(link_mode="hardlink"))
    assert final_path.exists()
    assert final_path.name == "House (2004) - S01E01 - Pilot.mkv"
    # Entire staging torrent folder + .txt + .nfo + stray .torrent MUST be deleted!
    assert not torrent_dir.exists()
    assert not stray_torrent.exists()
    assert staging_root.exists()
