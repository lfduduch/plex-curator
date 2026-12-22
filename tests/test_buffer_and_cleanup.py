from pathlib import Path
import pytest

from backend.config import QualitySettings
from backend.models import CandidateStatus, EpisodeNeed, TorrentCandidate
from backend.orchestrator import compute_buffer_episodes_to_download, safe_delete_media_file
from backend.organizer import build_plex_movie_path
from backend.release_parser import matches_target_movie, parse_release_title
from backend.scorer import rank_candidates


def test_buffer_downloads_two_per_watched_and_rolls_over_to_next_season():
    aired = [
        {"season": 1, "episode": 1},
        {"season": 1, "episode": 2},
        {"season": 1, "episode": 3},
        {"season": 1, "episode": 4},
        {"season": 2, "episode": 1},
        {"season": 2, "episode": 2},
        {"season": 2, "episode": 3},
    ]

    # User started with 3 initial episodes (S01E01..E03), hasn't watched any yet -> download 0
    assert compute_buffer_episodes_to_download(
        aired_episodes=aired,
        existing_keys={(1, 1), (1, 2), (1, 3)},
        watched_keys=set(),
        active_or_done_keys=set(),
        previous_watched_count=0,
        episodes_per_watched=2,
    ) == []

    # User finishes S01E01 (1 newly watched) -> downloads 2 subsequent missing: S01E04 + S02E01 (season rollover!)
    next_batch = compute_buffer_episodes_to_download(
        aired_episodes=aired,
        existing_keys={(1, 1), (1, 2), (1, 3)},
        watched_keys={(1, 1)},
        active_or_done_keys=set(),
        previous_watched_count=0,
        episodes_per_watched=2,
    )
    assert [(e["season"], e["episode"]) for e in next_batch] == [(1, 4), (2, 1)]

    # User finishes final episode of the final season (S02E03) -> nothing left to download!
    final_batch = compute_buffer_episodes_to_download(
        aired_episodes=aired,
        existing_keys={(2, 2), (2, 3)},
        watched_keys={(1, 1), (1, 2), (1, 3), (1, 4), (2, 1), (2, 2), (2, 3)},
        active_or_done_keys=set(),
        previous_watched_count=6,
        episodes_per_watched=2,
    )
    assert final_batch == []


def test_movie_matching_scoring_and_plex_path(tmp_path: Path):
    p_movie = parse_release_title("Poor.Things.2023.2160p.WEB-DL.DDP5.1.Atmos.HDR10Plus.H.265-FLUX")
    ok, _ = matches_target_movie(p_movie, "Poor Things", 2023)
    assert ok is True

    p_tv = parse_release_title("Poor.Things.S01E01.2160p.WEB-DL.HDR.H.265-GRP")
    ok_tv, _ = matches_target_movie(p_tv, "Poor Things", 2023)
    assert ok_tv is False

    need = EpisodeNeed(
        media_type="movie",
        show_title="Poor Things",
        show_year=2023,
        show_rating_key="m1",
        library_section_id="1",
        library_title="Filmes",
        season=0,
        episode=0,
        runtime_minutes=141.0,
        need_type="movie",
    )
    cands = [
        TorrentCandidate(
            id="dv",
            title="Poor.Things.2023.2160p.WEB-DL.DDP5.1.DV.H.265-FLUX",
            size_bytes=int(14 * 1024**3),
            size_gb=14.0,
            seeders=100,
            parsed=parse_release_title("Poor.Things.2023.2160p.WEB-DL.DDP5.1.DV.H.265-FLUX"),
        ),
        TorrentCandidate(
            id="hdr",
            title="Poor.Things.2023.2160p.WEB-DL.DDP5.1.Atmos.HDR10Plus.H.265-FLUX",
            size_bytes=int(15 * 1024**3),
            size_gb=15.0,
            seeders=40,
            parsed=p_movie,
        ),
    ]
    ranked, rec = rank_candidates(cands, need, QualitySettings())
    assert rec is not None and rec.id == "hdr"
    assert next(c for c in ranked if c.id == "dv").status == CandidateStatus.REJECTED

    dest = build_plex_movie_path(str(tmp_path), "Poor Things", 2023, ".mkv")
    assert dest.parent.name == "Poor Things (2023)"
    assert dest.name == "Poor Things (2023).mkv"


def test_safe_delete_only_allows_files_inside_plex_libraries(tmp_path: Path):
    lib = tmp_path / "PlexTV"
    show_dir = lib / "Ozark (2017)" / "Season 01"
    show_dir.mkdir(parents=True)
    ep = show_dir / "Ozark (2017) - S01E01.mkv"
    sub = show_dir / "Ozark (2017) - S01E01.pt.srt"
    ep.write_bytes(b"video")
    sub.write_text("sub", encoding="utf-8")

    outside = tmp_path / "important_doc.mkv"
    outside.write_bytes(b"keep")

    # Deleting outside library must raise PermissionError
    with pytest.raises(PermissionError):
        safe_delete_media_file(str(outside), [str(lib)])
    assert outside.exists()

    # Deleting inside library removes video + companion subtitle and prunes empty Season/Show folders (never root!)
    assert safe_delete_media_file(str(ep), [str(lib)]) is True
    assert not ep.exists()
    assert not sub.exists()
    assert not show_dir.exists()
    assert lib.exists()
