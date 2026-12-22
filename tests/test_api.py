from fastapi.testclient import TestClient
from backend.app import app


def test_api_root_status_and_simulator():
    with TestClient(app) as client:
        r_root = client.get("/")
        assert r_root.status_code == 200
        assert "Plex Curator" in r_root.text
        assert "Content-Security-Policy" in r_root.headers
        csrf_token = r_root.cookies.get("pc_csrf")
        assert csrf_token
        hdr = {"X-PC-Token": csrf_token}

        r_status = client.get("/api/status")
        assert r_status.status_code == 200
        assert "mode" in r_status.json()

        r_sim = client.post(
            "/api/simulator/score",
            headers=hdr,
            json={
                "show_title": "Severance",
                "season": 2,
                "episode": 4,
                "runtime_minutes": 55,
                "candidates": [
                    {
                        "title": "Severance.S02E04.2160p.ATVP.WEB-DL.DV.H.265-FLUX",
                        "size_gb": 5.8,
                        "seeders": 90,
                    },
                    {
                        "title": "Severance.S02E04.2160p.ATVP.WEB-DL.DV.HDR.H.265-FLUX",
                        "size_gb": 6.0,
                        "seeders": 30,
                    },
                ],
            },
        )
        assert r_sim.status_code == 200
        payload = r_sim.json()
        assert payload["recommended"] is not None
        assert "DV.HDR" in payload["recommended"]["title"]
        rejected = [c for c in payload["candidates"] if c["status"] == "rejected"]
        assert len(rejected) == 1

        # Smart Inbox endpoint returns structured summary
        r_inbox = client.get("/api/inbox")
        assert r_inbox.status_code == 200
        inbox = r_inbox.json()
        assert "pending_cleanup" in inbox
        assert "disk_alerts" in inbox
        assert "recent_events" in inbox

        # Security: /api/plex/image rejects non-image Plex API paths and query injection
        assert client.get("/api/plex/image?path=/status/sessions").status_code == 400
        assert client.get("/api/plex/image?path=/library/metadata/1?X-Plex-Token=x").status_code == 400
        assert client.get("/api/plex/image?path=/library/metadata/../prefs").status_code == 400

        # Auto-pick best torrent preference is exposed in config & togglable via /api/config/preset
        r_cfg = client.get("/api/config")
        assert r_cfg.status_code == 200
        orig_auto = bool(r_cfg.json()["automation"].get("auto_pick_best_torrent", False))
        try:
            r_set = client.post(
                "/api/config/preset",
                headers=hdr,
                json={"auto_pick_best_torrent": not orig_auto},
            )
            assert r_set.status_code == 200
            assert client.get("/api/config").json()["automation"]["auto_pick_best_torrent"] is (not orig_auto)
        finally:
            client.post("/api/config/preset", headers=hdr, json={"auto_pick_best_torrent": orig_auto})

        # Pause endpoint validates unknown job gracefully (400)
        r_pause_missing = client.post("/api/downloads/nonexistent-job-id/pause", headers=hdr)
        assert r_pause_missing.status_code == 400


def test_manual_pause_and_tray_state():
    from backend.models import DownloadJob
    from backend.tray_status import summarize_tray_state

    job = DownloadJob(
        id="pause-test-1",
        engine="embedded",
        media_type="movie",
        show_title="Duna",
        show_year=2021,
        library_section_id="1",
        library_path="H:\\Filmes",
        torrent_title="Dune.2021.2160p.HDR",
        status="paused",
        progress=42.5,
    )
    snap = summarize_tray_state([job])
    assert snap.state == "idle"
    assert "Pausado" in snap.menu_status_line
    assert "42%" in snap.active_lines[0] or "43%" in snap.active_lines[0]
