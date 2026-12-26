from collections import Counter
from pathlib import Path

from backend.db.schema import list_media_items
from backend.plex.mock_loader import (
    is_read_only_enabled,
    load_mock_fixture,
    sync_mock_to_db,
)


def test_read_only_defaults_to_true(monkeypatch) -> None:
    monkeypatch.delenv("PLEX_READ_ONLY", raising=False)
    assert is_read_only_enabled() is True

    monkeypatch.setenv("PLEX_READ_ONLY", "false")
    assert is_read_only_enabled() is False


def test_mock_fixture_has_40_realistic_movies_and_audit_cases() -> None:
    movies = load_mock_fixture()
    assert len(movies) == 40

    # Unique rating_keys across all 40 entries
    rating_keys = [m["rating_key"] for m in movies]
    assert len(set(rating_keys)) == 40

    # Required audit scenarios from plex-sync-audit
    unwatched = [m for m in movies if m["view_count"] == 0]
    assert len(unwatched) >= 12

    # Duplicate type A: multiple file_paths on the same rating_key
    multi_path = [m for m in movies if len(m["file_paths"]) > 1]
    assert len(multi_path) >= 2

    # Duplicate type B: identical (normalized title, year) across distinct rating_keys
    title_year_counts = Counter(
        (m["title"].strip().lower(), m["year"]) for m in movies if m["year"] is not None
    )
    cross_entry_dupes = [pair for pair, count in title_year_counts.items() if count > 1]
    assert len(cross_entry_dupes) >= 2

    # Quality audit: SD/720p or low-bitrate (<2500 kbps) HD upgrade candidates
    upgrade_candidates = [
        m
        for m in movies
        if (m["video_resolution"] or "").lower() in {"sd", "480", "576", "720"}
        or (
            (m["video_resolution"] or "").lower() == "1080"
            and (m["bitrate_kbps"] or 0) < 2500
        )
    ]
    assert len(upgrade_candidates) >= 5

    # Quality audit: space hog (> 25 GB for < 120 min non-4K)
    space_hogs = [
        m
        for m in movies
        if m["file_size_bytes"] > 25_000_000_000
        and m["duration_ms"] < 120 * 60 * 1000
        and (m["video_resolution"] or "").lower() != "4k"
    ]
    assert len(space_hogs) >= 1

    # Metadata gaps: missing thumb_url, empty summary, missing year, or local unmatched guid
    metadata_gaps = [
        m
        for m in movies
        if not m["thumb_url"]
        or not (m["summary"] or "").strip()
        or m["year"] is None
        or str(m.get("guid") or "").startswith("local://")
    ]
    assert len(metadata_gaps) >= 3

    # Creative domain coverage: animation / stop-motion references present
    all_genres = {g.lower() for m in movies for g in m["genres"]}
    assert "animation" in all_genres
    assert "stop-motion" in all_genres


def test_sync_mock_to_db_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "mock.db"
    first = sync_mock_to_db(db_path)
    assert first == {"inserted": 40, "updated": 0, "skipped": 0, "total": 40}

    second = sync_mock_to_db(db_path)
    assert second == {"inserted": 0, "updated": 0, "skipped": 40, "total": 40}

    stored = list_media_items(db_path)
    assert len(stored) == 40
