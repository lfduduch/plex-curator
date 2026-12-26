from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import create_app


def test_health_sync_mock_and_movies_endpoints(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("PLEX_READ_ONLY", raising=False)
    app = create_app(db_path=tmp_path / "api_test.db")
    client = TestClient(app)

    # Initially empty DB, strictly read-only by default
    health_before = client.get("/api/health")
    assert health_before.status_code == 200
    assert health_before.json() == {
        "status": "ok",
        "read_only": True,
        "movie_count": 0,
    }

    # Sync mock populates 40 movies
    sync_first = client.post("/api/sync", params={"mock": "true"})
    assert sync_first.status_code == 200
    assert sync_first.json() == {
        "mode": "mock",
        "read_only": True,
        "inserted": 40,
        "updated": 0,
        "skipped": 0,
        "total": 40,
    }

    # Second sync skips all 40 unchanged items
    sync_second = client.post("/api/sync", params={"mock": "true"})
    assert sync_second.status_code == 200
    assert sync_second.json()["skipped"] == 40

    # Health now reflects 40 movies
    health_after = client.get("/api/health")
    assert health_after.status_code == 200
    assert health_after.json()["movie_count"] == 40

    # Movies list and filters work
    all_movies = client.get("/api/movies")
    assert all_movies.status_code == 200
    payload = all_movies.json()
    assert payload["total"] == 40
    assert len(payload["items"]) == 40

    unwatched = client.get("/api/movies", params={"unwatched_only": "true"})
    assert unwatched.status_code == 200
    assert unwatched.json()["total"] >= 12
    assert all(m["view_count"] == 0 for m in unwatched.json()["items"])

    sd_movies = client.get("/api/movies", params={"resolution": "480"})
    assert sd_movies.status_code == 200
    assert sd_movies.json()["total"] >= 1
    assert all(m["video_resolution"] == "480" for m in sd_movies.json()["items"])


def test_live_sync_without_mock_returns_not_implemented_in_t1(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "api_live.db")
    client = TestClient(app)

    response = client.post("/api/sync", params={"mock": "false"})
    assert response.status_code == 501
