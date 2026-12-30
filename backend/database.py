from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from backend.config import get_app_data_dir
from backend.models import CleanupItem, DownloadJob


class Database:
    def __init__(self, db_path: Path | None = None):
        self.path = db_path or (get_app_data_dir() / "plex_curator.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            try:
                conn.execute("PRAGMA journal_mode=WAL")
            except Exception:
                pass
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS disk_benchmarks (
                    drive_root TEXT PRIMARY KEY,
                    read_mb_s REAL NOT NULL,
                    write_mb_s REAL NOT NULL,
                    media_type TEXT,
                    benchmarked_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS download_jobs (
                    id TEXT PRIMARY KEY,
                    engine TEXT DEFAULT 'qbittorrent',
                    media_type TEXT DEFAULT 'show',
                    show_title TEXT NOT NULL,
                    show_year INTEGER,
                    library_section_id TEXT NOT NULL,
                    library_path TEXT NOT NULL,
                    season INTEGER NOT NULL,
                    episode INTEGER NOT NULL,
                    episode_title TEXT,
                    need_type TEXT NOT NULL,
                    previous_file_path TEXT,
                    torrent_title TEXT NOT NULL,
                    torrent_hash TEXT,
                    download_url TEXT,
                    magnet_url TEXT,
                    staging_path TEXT,
                    final_path TEXT,
                    size_gb REAL DEFAULT 0,
                    score REAL DEFAULT 0,
                    hdr_type TEXT DEFAULT 'SDR',
                    resolution INTEGER DEFAULT 0,
                    files_filtered INTEGER DEFAULT 0,
                    selected_video_name TEXT,
                    skipped_files_count INTEGER DEFAULT 0,
                    status TEXT NOT NULL,
                    download_priority INTEGER DEFAULT 0,
                    vpn_bypass_allowed INTEGER DEFAULT 0,
                    progress REAL DEFAULT 0,
                    download_speed_mb_s REAL DEFAULT 0,
                    eta_seconds INTEGER,
                    peers INTEGER DEFAULT 0,
                    seeders INTEGER DEFAULT 0,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tracked_series (
                    series_key TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    year INTEGER,
                    imdb_id TEXT,
                    tvdb_id TEXT,
                    library_section_id TEXT,
                    last_watched_count INTEGER DEFAULT 0,
                    last_watched_season INTEGER DEFAULT 0,
                    last_watched_episode INTEGER DEFAULT 0,
                    active INTEGER DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS cleanup_preferences (
                    series_key TEXT PRIMARY KEY,
                    series_title TEXT NOT NULL,
                    auto_delete INTEGER DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS cleanup_queue (
                    id TEXT PRIMARY KEY,
                    media_type TEXT NOT NULL,
                    series_key TEXT,
                    series_title TEXT,
                    title TEXT NOT NULL,
                    season INTEGER,
                    episode INTEGER,
                    thumb_path TEXT,
                    file_path TEXT NOT NULL UNIQUE,
                    file_size_gb REAL DEFAULT 0,
                    library_section_id TEXT DEFAULT '',
                    viewed_at INTEGER DEFAULT 0,
                    days_since_viewed REAL DEFAULT 0,
                    status TEXT NOT NULL,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS activity_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    level TEXT NOT NULL,
                    category TEXT NOT NULL,
                    message TEXT NOT NULL,
                    details_json TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )
            # Safe schema migration for existing download_jobs tables
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(download_jobs)").fetchall()
            }
            if "media_type" not in cols:
                conn.execute("ALTER TABLE download_jobs ADD COLUMN media_type TEXT DEFAULT 'show'")
            if "engine" not in cols:
                conn.execute("ALTER TABLE download_jobs ADD COLUMN engine TEXT DEFAULT 'qbittorrent'")
            if "files_filtered" not in cols:
                conn.execute("ALTER TABLE download_jobs ADD COLUMN files_filtered INTEGER DEFAULT 0")
            if "selected_video_name" not in cols:
                conn.execute("ALTER TABLE download_jobs ADD COLUMN selected_video_name TEXT")
            if "skipped_files_count" not in cols:
                conn.execute("ALTER TABLE download_jobs ADD COLUMN skipped_files_count INTEGER DEFAULT 0")
            if "peers" not in cols:
                conn.execute("ALTER TABLE download_jobs ADD COLUMN peers INTEGER DEFAULT 0")
            if "seeders" not in cols:
                conn.execute("ALTER TABLE download_jobs ADD COLUMN seeders INTEGER DEFAULT 0")
            if "vpn_bypass_allowed" not in cols:
                conn.execute("ALTER TABLE download_jobs ADD COLUMN vpn_bypass_allowed INTEGER DEFAULT 0")
            if "download_priority" not in cols:
                conn.execute("ALTER TABLE download_jobs ADD COLUMN download_priority INTEGER DEFAULT 0")
            c_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(cleanup_queue)").fetchall()
            }
            if "thumb_path" not in c_cols:
                conn.execute("ALTER TABLE cleanup_queue ADD COLUMN thumb_path TEXT")

    # --- Disk benchmarks ---
    def save_benchmark(
        self, drive_root: str, read_mb_s: float, write_mb_s: float, media_type: str
    ) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO disk_benchmarks (drive_root, read_mb_s, write_mb_s, media_type, benchmarked_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(drive_root) DO UPDATE SET
                    read_mb_s = excluded.read_mb_s,
                    write_mb_s = excluded.write_mb_s,
                    media_type = excluded.media_type,
                    benchmarked_at = excluded.benchmarked_at
                """,
                (drive_root.upper(), read_mb_s, write_mb_s, media_type, now),
            )

    def get_benchmarks(self) -> dict[str, dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM disk_benchmarks").fetchall()
            return {row["drive_root"].upper(): dict(row) for row in rows}

    # --- Download jobs ---
    def upsert_job(self, job: DownloadJob) -> DownloadJob:
        job.updated_at = datetime.now().isoformat(timespec="seconds")
        data = job.model_dump()
        cols = list(data.keys())
        placeholders = ", ".join(["?"] * len(cols))
        updates = ", ".join(f"{c} = excluded.{c}" for c in cols if c != "id")
        with self._connect() as conn:
            conn.execute(
                f"""
                INSERT INTO download_jobs ({", ".join(cols)})
                VALUES ({placeholders})
                ON CONFLICT(id) DO UPDATE SET {updates}
                """,
                [data[c] for c in cols],
            )
        return job

    def get_job(self, job_id: str) -> Optional[DownloadJob]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM download_jobs WHERE id = ?", (job_id,)
            ).fetchone()
            return DownloadJob(**dict(row)) if row else None

    def list_jobs(self, limit: int = 100) -> list[DownloadJob]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM download_jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [DownloadJob(**dict(r)) for r in rows]

    def list_active_jobs(self) -> list[DownloadJob]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM download_jobs
                WHERE status IN ('queued', 'inspecting', 'downloading', 'paused', 'paused_vpn', 'organizing')
                ORDER BY CASE WHEN download_priority > 0 THEN download_priority ELSE 999 END ASC, created_at ASC
                """
            ).fetchall()
            return [DownloadJob(**dict(r)) for r in rows]

    def has_active_job_for_episode(self, show_title: str, season: int, episode: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM download_jobs
                WHERE LOWER(show_title) = LOWER(?)
                  AND season = ?
                  AND episode = ?
                  AND status IN ('queued', 'inspecting', 'downloading', 'paused', 'paused_vpn', 'organizing')
                LIMIT 1
                """,
                (show_title, season, episode),
            ).fetchone()
            return row is not None

    def has_active_or_completed_job(
        self, show_title: str, season: int, episode: int, media_type: str = "show"
    ) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM download_jobs
                WHERE LOWER(show_title) = LOWER(?)
                  AND media_type = ?
                  AND season = ?
                  AND episode = ?
                  AND status IN ('queued', 'inspecting', 'downloading', 'paused', 'paused_vpn', 'organizing', 'completed')
                LIMIT 1
                """,
                (show_title, media_type, season, episode),
            ).fetchone()
            return row is not None

    # --- Tracked series for smart episode buffer ---
    def upsert_tracked_series(
        self,
        series_key: str,
        title: str,
        year: Optional[int] = None,
        imdb_id: Optional[str] = None,
        tvdb_id: Optional[str] = None,
        library_section_id: Optional[str] = None,
        last_watched_count: Optional[int] = None,
        last_watched_season: Optional[int] = None,
        last_watched_episode: Optional[int] = None,
    ) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM tracked_series WHERE series_key = ?", (series_key,)
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE tracked_series SET
                        title = ?,
                        year = COALESCE(?, year),
                        imdb_id = COALESCE(?, imdb_id),
                        tvdb_id = COALESCE(?, tvdb_id),
                        library_section_id = COALESCE(?, library_section_id),
                        last_watched_count = COALESCE(?, last_watched_count),
                        last_watched_season = COALESCE(?, last_watched_season),
                        last_watched_episode = COALESCE(?, last_watched_episode),
                        active = 1,
                        updated_at = ?
                    WHERE series_key = ?
                    """,
                    (
                        title,
                        year,
                        imdb_id,
                        tvdb_id,
                        library_section_id,
                        last_watched_count,
                        last_watched_season,
                        last_watched_episode,
                        now,
                        series_key,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO tracked_series
                    (series_key, title, year, imdb_id, tvdb_id, library_section_id,
                     last_watched_count, last_watched_season, last_watched_episode, active, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        series_key,
                        title,
                        year,
                        imdb_id,
                        tvdb_id,
                        library_section_id,
                        last_watched_count or 0,
                        last_watched_season or 0,
                        last_watched_episode or 0,
                        now,
                        now,
                    ),
                )

    def get_tracked_series(self, series_key: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tracked_series WHERE series_key = ?", (series_key,)
            ).fetchone()
            return dict(row) if row else None

    def list_tracked_series(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tracked_series WHERE active = 1 ORDER BY updated_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Watched media cleanup preferences & queue ---
    def get_series_auto_delete(self, series_key: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT auto_delete FROM cleanup_preferences WHERE series_key = ?",
                (series_key,),
            ).fetchone()
            return bool(row and row["auto_delete"])

    def set_series_auto_delete(self, series_key: str, series_title: str, auto_delete: bool) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cleanup_preferences (series_key, series_title, auto_delete, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(series_key) DO UPDATE SET
                    series_title = excluded.series_title,
                    auto_delete = excluded.auto_delete,
                    updated_at = excluded.updated_at
                """,
                (series_key, series_title, 1 if auto_delete else 0, now),
            )

    def list_cleanup_preferences(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM cleanup_preferences ORDER BY series_title ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_cleanup_by_path(self, file_path: str) -> Optional[CleanupItem]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM cleanup_queue WHERE LOWER(file_path) = LOWER(?)",
                (file_path,),
            ).fetchone()
            return CleanupItem(**dict(row)) if row else None

    def get_cleanup_item(self, item_id: str) -> Optional[CleanupItem]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM cleanup_queue WHERE id = ?", (item_id,)
            ).fetchone()
            return CleanupItem(**dict(row)) if row else None

    def upsert_cleanup_item(self, item: CleanupItem) -> CleanupItem:
        data = item.model_dump()
        cols = list(data.keys())
        placeholders = ", ".join(["?"] * len(cols))
        updates = ", ".join(f"{c} = excluded.{c}" for c in cols if c not in ("id", "file_path"))
        with self._connect() as conn:
            conn.execute(
                f"""
                INSERT INTO cleanup_queue ({", ".join(cols)})
                VALUES ({placeholders})
                ON CONFLICT(file_path) DO UPDATE SET {updates}
                """,
                [data[c] for c in cols],
            )
        return item

    def list_cleanup_items(self, status: Optional[str] = None, limit: int = 100) -> list[CleanupItem]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM cleanup_queue WHERE status = ? ORDER BY days_since_viewed DESC, created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM cleanup_queue ORDER BY CASE WHEN status='pending' THEN 0 ELSE 1 END, created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [CleanupItem(**dict(r)) for r in rows]

    # --- Activity log ---
    def log(self, level: str, category: str, message: str, details: dict | None = None) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO activity_log (level, category, message, details_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    level,
                    category,
                    message,
                    json.dumps(details, ensure_ascii=False) if details else None,
                    now,
                ),
            )
            conn.execute(
                """
                DELETE FROM activity_log
                WHERE id NOT IN (SELECT id FROM activity_log ORDER BY id DESC LIMIT 300)
                """
            )
            # Safe schema migration for existing download_jobs tables
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(download_jobs)").fetchall()
            }
            if "media_type" not in cols:
                conn.execute("ALTER TABLE download_jobs ADD COLUMN media_type TEXT DEFAULT 'show'")
            if "engine" not in cols:
                conn.execute("ALTER TABLE download_jobs ADD COLUMN engine TEXT DEFAULT 'qbittorrent'")
            c_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(cleanup_queue)").fetchall()
            }
            if "thumb_path" not in c_cols:
                conn.execute("ALTER TABLE cleanup_queue ADD COLUMN thumb_path TEXT")

    def list_logs(self, limit: int = 80) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM activity_log ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            result = []
            for r in rows:
                item = dict(r)
                if item.get("details_json"):
                    try:
                        item["details"] = json.loads(item["details_json"])
                    except Exception:
                        item["details"] = None
                result.append(item)
            return result
