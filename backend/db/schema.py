from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable

DEFAULT_DB_PATH = Path("data/plex_curator.db")

_CREATE_MEDIA_ITEMS_SQL = """
CREATE TABLE IF NOT EXISTS media_items (
    rating_key TEXT PRIMARY KEY,
    guid TEXT,
    title TEXT NOT NULL,
    original_title TEXT,
    year INTEGER,
    library_section TEXT NOT NULL DEFAULT 'Movies',
    summary TEXT NOT NULL DEFAULT '',
    tagline TEXT,
    genres TEXT NOT NULL DEFAULT '[]',
    directors TEXT NOT NULL DEFAULT '[]',
    actors TEXT NOT NULL DEFAULT '[]',
    studio TEXT,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    content_rating TEXT,
    audience_rating REAL,
    thumb_url TEXT,
    art_url TEXT,
    view_count INTEGER NOT NULL DEFAULT 0,
    last_viewed_at TEXT,
    added_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    video_resolution TEXT,
    video_codec TEXT,
    bitrate_kbps INTEGER,
    audio_codec TEXT,
    audio_channels INTEGER,
    file_size_bytes INTEGER NOT NULL DEFAULT 0,
    file_paths TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS idx_media_items_view_count ON media_items(view_count);
CREATE INDEX IF NOT EXISTS idx_media_items_resolution ON media_items(video_resolution);
CREATE INDEX IF NOT EXISTS idx_media_items_title_year ON media_items(title, year);
"""

_JSON_LIST_FIELDS = ("genres", "directors", "actors", "file_paths")

_COLUMNS = (
    "rating_key",
    "guid",
    "title",
    "original_title",
    "year",
    "library_section",
    "summary",
    "tagline",
    "genres",
    "directors",
    "actors",
    "studio",
    "duration_ms",
    "content_rating",
    "audience_rating",
    "thumb_url",
    "art_url",
    "view_count",
    "last_viewed_at",
    "added_at",
    "updated_at",
    "video_resolution",
    "video_codec",
    "bitrate_kbps",
    "audio_codec",
    "audio_channels",
    "file_size_bytes",
    "file_paths",
)


def _connect(db_path: Path | str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path | str = DEFAULT_DB_PATH) -> Path:
    """Create the local SQLite database and media_items schema if absent."""
    path = Path(db_path)
    with _connect(path) as conn:
        conn.executescript(_CREATE_MEDIA_ITEMS_SQL)
    return path


def _serialize_item(item: dict[str, Any]) -> dict[str, Any]:
    serialized: dict[str, Any] = {}
    for col in _COLUMNS:
        raw = item.get(col)
        if col in _JSON_LIST_FIELDS:
            serialized[col] = json.dumps(list(raw) if raw is not None else [], ensure_ascii=False)
        elif col == "library_section":
            serialized[col] = raw or "Movies"
        elif col == "summary":
            serialized[col] = raw if raw is not None else ""
        elif col in ("duration_ms", "view_count", "file_size_bytes"):
            serialized[col] = int(raw or 0)
        else:
            serialized[col] = raw
    return serialized


def _deserialize_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    for field in _JSON_LIST_FIELDS:
        data[field] = json.loads(data[field]) if data[field] else []
    return data


def upsert_media_items(
    db_path: Path | str,
    items: Iterable[dict[str, Any]],
) -> dict[str, int]:
    """Incrementally upsert media items keyed by rating_key and updated_at."""
    init_db(db_path)
    inserted = 0
    updated = 0
    skipped = 0

    placeholders = ", ".join(f":{col}" for col in _COLUMNS)
    columns_csv = ", ".join(_COLUMNS)
    update_assignments = ", ".join(f"{col} = :{col}" for col in _COLUMNS if col != "rating_key")

    insert_sql = f"INSERT INTO media_items ({columns_csv}) VALUES ({placeholders})"
    update_sql = f"UPDATE media_items SET {update_assignments} WHERE rating_key = :rating_key"

    with _connect(db_path) as conn:
        existing_rows = conn.execute(
            "SELECT rating_key, updated_at FROM media_items"
        ).fetchall()
        existing_updated = {row["rating_key"]: row["updated_at"] for row in existing_rows}

        for item in items:
            rating_key = str(item["rating_key"])
            incoming_updated = str(item["updated_at"])
            serialized = _serialize_item(item)

            if rating_key not in existing_updated:
                conn.execute(insert_sql, serialized)
                existing_updated[rating_key] = incoming_updated
                inserted += 1
            elif existing_updated[rating_key] == incoming_updated:
                skipped += 1
            else:
                conn.execute(update_sql, serialized)
                existing_updated[rating_key] = incoming_updated
                updated += 1

        total = int(conn.execute("SELECT COUNT(*) FROM media_items").fetchone()[0])

    return {
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "total": total,
    }


def list_media_items(
    db_path: Path | str,
    *,
    unwatched_only: bool = False,
    resolution: str | None = None,
) -> list[dict[str, Any]]:
    """Query cached media items with optional filters."""
    init_db(db_path)
    clauses: list[str] = []
    params: list[Any] = []

    if unwatched_only:
        clauses.append("view_count = 0")
    if resolution:
        clauses.append("LOWER(video_resolution) = LOWER(?)")
        params.append(resolution)

    where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT {', '.join(_COLUMNS)} FROM media_items{where_sql} ORDER BY rating_key ASC"

    with _connect(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_deserialize_row(row) for row in rows]


def count_media_items(db_path: Path | str) -> int:
    """Return total number of cached media items without loading full rows."""
    init_db(db_path)
    with _connect(db_path) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM media_items").fetchone()[0])
