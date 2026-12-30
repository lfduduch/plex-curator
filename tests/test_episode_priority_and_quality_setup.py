from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import app
from backend.config import ConfigStore, QualitySettings, apply_quality_preset
from backend.database import Database
from backend.models import (
    AnalysisResult,
    DiskInfo,
    DiskSelectionResult,
    DownloadJob,
    EpisodeNeed,
    TorrentCandidate,
)
from backend.orchestrator import CuratorOrchestrator, compute_priority_allocations
from backend.release_parser import parse_release_title
from backend.scorer import rank_candidates


def test_fresh_config_defaults_to_4k_and_honors_installer_preferences(tmp_path: Path):
    # 1. Default brand-new install must be 4K HDR (never 1080p!)
    cfg_default = ConfigStore(tmp_path / "fresh" / "config.json").get()
    assert cfg_default.quality.quality_preset == "4k_hdr"
    assert cfg_default.quality.preferred_resolution == 2160
    assert cfg_default.quality.prefer_2160p is True
    assert cfg_default.quality.prefer_hdr is True

    # 2. Fresh install with install_preferences.json written by Windows installer
    for preset_name, expected_res, expected_2160, expected_remux_pen in [
        ("4k_hdr", 2160, True, True),
        ("4k_remux", 2160, True, False),
        ("1080p", 1080, False, True),
        ("720p", 720, False, True),
    ]:
        sub = tmp_path / f"inst_{preset_name}"
        sub.mkdir(parents=True, exist_ok=True)
        (sub / "install_preferences.json").write_text(
            json.dumps({"quality_preset": preset_name}),
            encoding="utf-8",
        )
        loaded = ConfigStore(sub / "config.json").get()
        assert loaded.quality.quality_preset == preset_name
        assert loaded.quality.preferred_resolution == expected_res
        assert loaded.quality.prefer_2160p is expected_2160
        assert loaded.quality.penalize_remux is expected_remux_pen


def test_onboarding_and_preset_endpoints_never_downgrade_4k_to_1080p():
    with TestClient(app) as client:
        r_root = client.get("/")
        csrf = r_root.cookies.get("pc_csrf")
        assert csrf
        hdr = {"X-PC-Token": csrf}

        orig_cfg = client.get("/api/config").json()
        try:
            # Regression test for the exact bug where "samsung_4k_hdr" became 1080p!
            r1 = client.post(
                "/api/onboarding/complete",
                headers=hdr,
                json={"tv_brand": "samsung", "quality_preset": "samsung_4k_hdr"},
            )
            assert r1.status_code == 200
            q1 = r1.json()["config"]["quality"]
            assert q1["quality_preset"] == "4k_hdr"
            assert q1["prefer_2160p"] is True
            assert q1["prefer_hdr"] is True
            assert q1["preferred_resolution"] == 2160

            # Choosing 4k_remux preserves 4K without remux penalty
            r2 = client.post(
                "/api/onboarding/complete",
                headers=hdr,
                json={"tv_brand": "other", "quality_preset": "max_quality"},
            )
            assert r2.status_code == 200
            q2 = r2.json()["config"]["quality"]
            assert q2["quality_preset"] == "4k_remux"
            assert q2["prefer_2160p"] is True
            assert q2["penalize_remux"] is False

            # Choosing 1080p or 720p explicitly applies those standards
            r3 = client.post(
                "/api/onboarding/complete",
                headers=hdr,
                json={"tv_brand": "samsung", "quality_preset": "720p"},
            )
            assert r3.status_code == 200
            q3 = r3.json()["config"]["quality"]
            assert q3["quality_preset"] == "720p"
            assert q3["preferred_resolution"] == 720
            assert q3["prefer_2160p"] is False

            # Legacy `{ preset: ... }` alias on /api/config/preset also works
            r4 = client.post(
                "/api/config/preset",
                headers=hdr,
                json={"preset": "1080p"},
            )
            assert r4.status_code == 200
            q4 = r4.json()["quality"]
            assert q4["quality_preset"] == "1080p"
            assert q4["preferred_resolution"] == 1080
        finally:
            # Restore original config cleanly
            client.put("/api/config", headers=hdr, json=orig_cfg)


def test_scorer_respects_4k_1080p_and_720p_presets():
    need = EpisodeNeed(
        media_type="movie",
        show_title="Blade Runner",
        show_year=1982,
        show_rating_key="m-br",
        library_section_id="1",
        library_title="Filmes",
        season=0,
        episode=0,
        runtime_minutes=117.0,
        need_type="movie",
    )

    def make_cands():
        return [
            TorrentCandidate(
                id="c4k",
                title="Blade.Runner.1982.2160p.WEB-DL.HDR10.H.265-GRP",
                size_bytes=int(12 * 1024**3),
                size_gb=12.0,
                seeders=35,
                parsed=parse_release_title("Blade.Runner.1982.2160p.WEB-DL.HDR10.H.265-GRP"),
            ),
            TorrentCandidate(
                id="c1080",
                title="Blade.Runner.1982.1080p.WEB-DL.H.264-GRP",
                size_bytes=int(4.5 * 1024**3),
                size_gb=4.5,
                seeders=35,
                parsed=parse_release_title("Blade.Runner.1982.1080p.WEB-DL.H.264-GRP"),
            ),
            TorrentCandidate(
                id="c720",
                title="Blade.Runner.1982.720p.WEB-DL.H.264-GRP",
                size_bytes=int(2.2 * 1024**3),
                size_gb=2.2,
                seeders=35,
                parsed=parse_release_title("Blade.Runner.1982.720p.WEB-DL.H.264-GRP"),
            ),
        ]

    from backend.config import AppConfig

    cfg_4k = AppConfig()
    apply_quality_preset(cfg_4k, "4k_hdr")
    _, rec_4k = rank_candidates(make_cands(), need, cfg_4k.quality)
    assert rec_4k is not None and rec_4k.id == "c4k"

    cfg_1080 = AppConfig()
    apply_quality_preset(cfg_1080, "1080p")
    _, rec_1080 = rank_candidates(make_cands(), need, cfg_1080.quality)
    assert rec_1080 is not None and rec_1080.id == "c1080"

    cfg_720 = AppConfig()
    apply_quality_preset(cfg_720, "720p")
    _, rec_720 = rank_candidates(make_cands(), need, cfg_720.quality)
    assert rec_720 is not None and rec_720.id == "c720"


def test_compute_priority_allocations_orders_ep1_ep2_ep3_and_promotes():
    def mk_job(ep: int, prio: int, status: str = "downloading", speed: float = 0.0) -> DownloadJob:
        return DownloadJob(
            id=f"job-ep{ep}",
            engine="embedded",
            media_type="show",
            show_title="Severance",
            library_section_id="2",
            library_path="D:\\TV",
            season=1,
            episode=ep,
            torrent_title=f"Severance.S01E0{ep}.2160p.HDR",
            torrent_hash=f"hash_ep{ep}",
            status=status,
            download_priority=prio,
            download_speed_mb_s=speed,
        )

    # All 3 downloading simultaneously: Ep 1 must get unlimited max priority, Ep 2 second, Ep 3 third
    allocs = compute_priority_allocations(
        [
            mk_job(3, 3, speed=1.0),
            mk_job(1, 1, speed=20.0),
            mk_job(2, 2, speed=5.0),
        ]
    )
    by_ep = {a["episode"]: a for a in allocs}
    assert by_ep[1]["queue_rank"] == 1
    assert by_ep[1]["download_limit_bps"] == 0  # Unlimited
    assert by_ep[1]["file_priority"] == 7
    assert by_ep[1]["max_connections"] > by_ep[2]["max_connections"] > by_ep[3]["max_connections"]

    assert by_ep[2]["queue_rank"] == 2
    assert by_ep[2]["download_limit_bps"] > by_ep[3]["download_limit_bps"] > 0
    assert by_ep[2]["file_priority"] > by_ep[3]["file_priority"]

    assert by_ep[3]["queue_rank"] == 3

    # Once Ep 1 completes (or is paused), Ep 2 auto-promotes to rank 1 (unlimited) & Ep 3 to rank 2!
    allocs_after_ep1 = compute_priority_allocations(
        [
            mk_job(1, 1, status="paused", speed=0.0),
            mk_job(2, 2, status="downloading", speed=15.0),
            mk_job(3, 3, status="downloading", speed=2.0),
        ]
    )
    by_ep2 = {a["episode"]: a for a in allocs_after_ep1}
    assert 1 not in by_ep2
    assert by_ep2[2]["queue_rank"] == 1
    assert by_ep2[2]["download_limit_bps"] == 0
    assert by_ep2[2]["file_priority"] == 7
    assert by_ep2[3]["queue_rank"] == 2
    assert by_ep2[3]["download_limit_bps"] > 0


def test_start_from_home_downloads_ep1_first_then_optional_ep2_ep3_with_priorities(
    tmp_path: Path, monkeypatch
):
    cfg_store = ConfigStore(tmp_path / "config.json")
    cfg = cfg_store.get()
    cfg.qbittorrent.require_vpn = False
    cfg_store.save(cfg)

    db = Database(tmp_path / "test.db")
    orch = CuratorOrchestrator(cfg_store, db)

    lib_dir = tmp_path / "TV"
    lib_dir.mkdir(parents=True)
    fake_disk = DiskInfo(
        library_section_id="2",
        library_title="Programas de TV",
        library_path=str(lib_dir),
        drive_root="D:\\",
        is_local_allowed=True,
        total_gb=1000.0,
        free_gb=500.0,
    )
    orch.disks = [fake_disk]
    orch.section_types = {"2": "show"}

    async def fake_bundle(title, year=None, imdb_id=None, tvdb_id=None):
        return {
            "imdb_id": "tt11280740",
            "aliases": [],
            "episodes": [
                {"season": 1, "episode": 1, "title": "Good News About Hell", "runtime_minutes": 57},
                {"season": 1, "episode": 2, "title": "Half Loop", "runtime_minutes": 55},
                {"season": 1, "episode": 3, "title": "In Perpetuity", "runtime_minutes": 56},
                {"season": 1, "episode": 4, "title": "The You You Are", "runtime_minutes": 50},
            ],
        }

    async def fake_analyze(need: EpisodeNeed) -> AnalysisResult:
        t = f"Severance.S{need.season:02d}E{need.episode:02d}.2160p.ATVP.WEB-DL.HDR10Plus.H.265-NTb"
        cand = TorrentCandidate(
            id=f"cand-s{need.season}e{need.episode}",
            title=t,
            size_bytes=int(5.5 * 1024**3),
            size_gb=5.5,
            seeders=40,
            magnet_url=f"magnet:?xt=urn:btih:{'a' * 39}{need.episode}",
            info_hash=f"{'a' * 39}{need.episode}",
            parsed=parse_release_title(t),
            score=92.0,
        )
        return AnalysisResult(
            need=need,
            candidates=[cand],
            recommended=cand,
            disk_selection=DiskSelectionResult(selected=fake_disk),
        )

    recorded_allocations: list[list[dict]] = []

    class FakeEmbeddedEngine:
        engine_backend = "libtorrent"

        def apply_vpn_binding(self, vpn_ipv4=None, require_vpn=True):
            return None

        async def add_magnet_video_only(self, **kwargs):
            ep = kwargs.get("episode") or 1
            return {
                "gid": f"gid_ep{ep}",
                "magnet_url": kwargs.get("magnet_url"),
                "files_filtered": True,
                "selected_video_name": f"Severance.S01E0{ep}.mkv",
                "skipped_files_count": 0,
            }

        async def apply_priority_allocations(self, allocs):
            recorded_allocations.append(allocs)

        async def get_download_status(self, gid):
            return {
                "status": "active",
                "progress": 10.0,
                "dlspeed_mb_s": 12.0,
                "eta_seconds": 300,
                "connections": 20,
                "seeders": 10,
                "content_path": str(lib_dir),
            }

    orch.embedded_engine = FakeEmbeddedEngine()
    monkeypatch.setattr(orch.tvmaze, "get_show_bundle", fake_bundle)
    monkeypatch.setattr(orch, "analyze_need", fake_analyze)

    async def _run():
        # Step 1: Clicking download on a series starts ONLY Episode 1!
        res1 = await orch.start_from_home(
            title="Severance",
            year=2022,
            media_type="show",
            allow_without_vpn=True,
        )
        assert len(res1["started"]) == 1
        assert res1["started"][0]["season"] == 1
        assert res1["started"][0]["episode"] == 1
        assert res1["started"][0]["download_priority"] == 1
        assert res1["can_offer_next_episodes"] is True
        assert [e["label"] for e in res1["next_episodes_available"]] == ["S01E02", "S01E03"]

        # Step 2: User clicks "Yes, queue the other 2 episodes"
        res2 = await orch.start_from_home(
            title="Severance",
            year=2022,
            media_type="show",
            allow_without_vpn=True,
            episode_offset=1,
            episode_count=2,
            preferred_resolution=res1["chosen_resolution"],
        )
        assert len(res2["started"]) == 2
        assert [(j["episode"], j["download_priority"]) for j in res2["started"]] == [
            (2, 2),
            (3, 3),
        ]
        assert res2["can_offer_next_episodes"] is False

        # Priority allocations applied to the engine must rank Ep 1 > Ep 2 > Ep 3
        assert len(recorded_allocations) >= 2
        latest = {a["episode"]: a for a in recorded_allocations[-1]}
        assert latest[1]["queue_rank"] == 1 and latest[1]["download_limit_bps"] == 0
        assert latest[2]["queue_rank"] == 2 and latest[2]["download_limit_bps"] > 0
        assert latest[3]["queue_rank"] == 3 and latest[3]["download_limit_bps"] < latest[2]["download_limit_bps"]

    asyncio.run(_run())


def test_restart_cancelled_and_failed_job_resets_state_and_requeues(tmp_path: Path):
    cfg_store = ConfigStore(tmp_path / "config.json")
    cfg = cfg_store.get()
    cfg.qbittorrent.require_vpn = False
    cfg_store.save(cfg)

    db = Database(tmp_path / "test.db")
    orch = CuratorOrchestrator(cfg_store, db)

    lib_dir = tmp_path / "Filmes"
    lib_dir.mkdir(parents=True)
    fake_disk = DiskInfo(
        library_section_id="1",
        library_title="Filmes",
        library_path=str(lib_dir),
        drive_root="H:\\",
        is_local_allowed=True,
        total_gb=1000.0,
        free_gb=500.0,
    )
    orch.disks = [fake_disk]

    job = DownloadJob(
        id="cancelled-1",
        engine="embedded",
        media_type="movie",
        show_title="The Odyssey",
        show_year=2026,
        library_section_id="1",
        library_path=str(lib_dir),
        torrent_title="The.Odyssey.2026.2160p.HDR",
        magnet_url="magnet:?xt=urn:btih:" + ("b" * 40),
        staging_path=str(lib_dir / ".plex-curator-downloads"),
        final_path=str(lib_dir / "The Odyssey (2026)" / "The Odyssey (2026).mkv"),
        status="cancelled",
        progress=35.0,
        error_message="Cancelado pelo usuário",
    )
    db.upsert_job(job)

    class FakeEmbedded:
        engine_backend = "libtorrent"

        def apply_vpn_binding(self, vpn_ipv4=None, require_vpn=True):
            return None

        async def add_magnet_video_only(self, **kwargs):
            return {
                "gid": "meta:newgid123",
                "magnet_url": kwargs.get("magnet_url"),
                "files_filtered": False,
                "selected_video_name": None,
                "skipped_files_count": 0,
            }

        async def apply_priority_allocations(self, allocs):
            return None

    orch.embedded_engine = FakeEmbedded()

    restarted = asyncio.run(orch.restart_job("cancelled-1", allow_without_vpn=True))
    assert restarted.id == "cancelled-1"
    assert restarted.status == "inspecting"
    assert restarted.progress == 0.0
    assert restarted.error_message is None
    assert restarted.final_path is None
    assert restarted.torrent_hash == "meta:newgid123"
    assert Path(restarted.staging_path).exists()


def test_auto_install_updates_defaults_defer_and_toggle(monkeypatch):
    import backend.app as app_mod
    from backend.config import AppConfig

    # 1. Default config enables automatic download + install
    cfg = AppConfig()
    assert cfg.updates.auto_install_updates is True
    assert cfg.updates.auto_check_updates is True

    # 2. Helper respects manual mode, active-download deferral, and single-attempt guard
    called: list[str] = []

    async def fake_apply(repo: str):
        called.append(repo)
        return {"applied": True, "restarting": False, "message": "OK"}

    monkeypatch.setattr(app_mod, "is_frozen", lambda: True)
    monkeypatch.setattr(app_mod.updater, "download_and_apply_update", fake_apply)
    orig_last_check = app_mod.updater.last_check
    orig_last_auto = app_mod.updater.last_auto_install_version
    try:
        app_mod.updater.last_check = {"update_available": True, "latest_version": "9.9.9"}
        app_mod.updater.last_auto_install_version = None

        # Manual mode -> does NOT auto-install
        cfg_manual = AppConfig()
        cfg_manual.updates.auto_install_updates = False
        res_manual = asyncio.run(app_mod._maybe_auto_install_update(cfg_manual))
        assert res_manual is None
        assert called == []

        # Active download running -> defers instead of interrupting user's download
        monkeypatch.setattr(app_mod.db, "list_active_jobs", lambda: [object()])
        res_deferred = asyncio.run(app_mod._maybe_auto_install_update(cfg))
        assert res_deferred == {"deferred": True, "version": "9.9.9"}
        assert called == []

        # Idle + auto-install enabled -> downloads & installs once (no duplicate loop)
        monkeypatch.setattr(app_mod.db, "list_active_jobs", lambda: [])
        res_auto = asyncio.run(app_mod._maybe_auto_install_update(cfg))
        assert res_auto is not None and res_auto["applied"] is True
        assert len(called) == 1

        # Second call for same version is a no-op
        res_repeat = asyncio.run(app_mod._maybe_auto_install_update(cfg))
        assert res_repeat is None
        assert len(called) == 1
    finally:
        app_mod.updater.last_check = orig_last_check
        app_mod.updater.last_auto_install_version = orig_last_auto

    # 3. API preset endpoint toggles auto_install_updates cleanly
    with TestClient(app) as client:
        r_root = client.get("/")
        hdr = {"X-PC-Token": r_root.cookies.get("pc_csrf")}
        orig = client.get("/api/config").json()["updates"].get("auto_install_updates", True)
        try:
            r_off = client.post("/api/config/preset", headers=hdr, json={"auto_install_updates": False})
            assert r_off.status_code == 200
            assert r_off.json()["updates"]["auto_install_updates"] is False

            r_on = client.post("/api/config/preset", headers=hdr, json={"auto_install_updates": True})
            assert r_on.status_code == 200
            assert r_on.json()["updates"]["auto_install_updates"] is True
        finally:
            client.post("/api/config/preset", headers=hdr, json={"auto_install_updates": orig})
