from pathlib import Path

from backend.db.schema import init_db, list_media_items, upsert_media_items


def _sample_movie(
    *,
    rating_key: str = "1001",
    title: str = "Blade Runner 2049",
    year: int | None = 2017,
    view_count: int = 0,
    video_resolution: str | None = "4k",
    updated_at: str = "2026-12-01T10:00:00Z",
) -> dict:
    return {
        "rating_key": rating_key,
        "guid": f"plex://movie/{rating_key}",
        "title": title,
        "original_title": title,
        "year": year,
        "library_section": "Movies",
        "summary": "A young blade runner uncovers a buried secret.",
        "tagline": "More human than human.",
        "genres": ["Sci-Fi", "Neo-Noir"],
        "directors": ["Denis Villeneuve"],
        "actors": ["Ryan Gosling", "Harrison Ford"],
        "studio": "Alcon Entertainment",
        "duration_ms": 9_840_000,
        "content_rating": "R",
        "audience_rating": 8.1,
        "thumb_url": "/library/metadata/1001/thumb",
        "art_url": "/library/metadata/1001/art",
        "view_count": view_count,
        "last_viewed_at": None,
        "added_at": "2025-05-12T20:00:00Z",
        "updated_at": updated_at,
        "video_resolution": video_resolution,
        "video_codec": "hevc",
        "bitrate_kbps": 24_500,
        "audio_codec": "truehd",
        "audio_channels": 8,
        "file_size_bytes": 28_900_000_000,
        "file_paths": ["/media/Movies/Blade Runner 2049 (2017)/Blade.Runner.2049.2160p.mkv"],
    }


def test_init_db_and_incremental_upsert_preserves_plex_fields(tmp_path: Path) -> None:
    db_path = tmp_path / "plex_curator.db"
    init_db(db_path)

    movie = _sample_movie()
    first = upsert_media_items(db_path, [movie])
    assert first == {"inserted": 1, "updated": 0, "skipped": 0, "total": 1}

    # Repeating with identical updated_at skips without rewriting
    second = upsert_media_items(db_path, [movie])
    assert second == {"inserted": 0, "updated": 0, "skipped": 1, "total": 1}

    # Newer updated_at updates the existing record
    updated_movie = _sample_movie(view_count=2, updated_at="2026-12-10T18:30:00Z")
    third = upsert_media_items(db_path, [updated_movie])
    assert third == {"inserted": 0, "updated": 1, "skipped": 0, "total": 1}

    items = list_media_items(db_path)
    assert len(items) == 1
    stored = items[0]
    assert stored["rating_key"] == "1001"
    assert stored["genres"] == ["Sci-Fi", "Neo-Noir"]
    assert stored["directors"] == ["Denis Villeneuve"]
    assert stored["file_paths"] == [
        "/media/Movies/Blade Runner 2049 (2017)/Blade.Runner.2049.2160p.mkv"
    ]
    assert stored["view_count"] == 2
    assert stored["bitrate_kbps"] == 24_500


def test_list_media_items_filters_unwatched_and_resolution(tmp_path: Path) -> None:
    db_path = tmp_path / "plex_curator.db"
    init_db(db_path)

    upsert_media_items(
        db_path,
        [
            _sample_movie(rating_key="1001", title="Watched 4K", view_count=1, video_resolution="4k"),
            _sample_movie(rating_key="1002", title="Unwatched SD", view_count=0, video_resolution="480"),
            _sample_movie(rating_key="1003", title="Unwatched 4K", view_count=0, video_resolution="4k"),
        ],
    )

    unwatched = list_media_items(db_path, unwatched_only=True)
    assert [m["rating_key"] for m in unwatched] == ["1002", "1003"]

    sd_only = list_media_items(db_path, resolution="480")
    assert [m["rating_key"] for m in sd_only] == ["1002"]
