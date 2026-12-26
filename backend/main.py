from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query

from backend.db.schema import DEFAULT_DB_PATH, count_media_items, list_media_items
from backend.plex.mock_loader import is_read_only_enabled, sync_mock_to_db


def create_app(db_path: Path | str | None = None) -> FastAPI:
    """Create the Plex Curator v1 FastAPI application."""
    resolved_db = Path(db_path) if db_path is not None else Path(
        os.getenv("SQLITE_DB_PATH", str(DEFAULT_DB_PATH))
    )

    app = FastAPI(
        title="Plex Curator API",
        version="1.0.0",
        description="Local read-only Plex curation and library audit backend.",
    )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "read_only": is_read_only_enabled(),
            "movie_count": count_media_items(resolved_db),
        }

    @app.get("/api/movies")
    def get_movies(
        unwatched_only: bool = Query(default=False),
        resolution: str | None = Query(default=None),
    ) -> dict[str, Any]:
        items = list_media_items(
            resolved_db,
            unwatched_only=unwatched_only,
            resolution=resolution,
        )
        return {
            "total": len(items),
            "items": items,
        }

    @app.post("/api/sync")
    def sync_library(mock: bool = Query(default=False)) -> dict[str, Any]:
        if not mock:
            raise HTTPException(
                status_code=501,
                detail="Live read-only Plex sync is scheduled for T2. Pass mock=true for the mock dataset.",
            )
        summary = sync_mock_to_db(resolved_db)
        return {
            "mode": "mock",
            "read_only": is_read_only_enabled(),
            **summary,
        }

    return app


app = create_app()
