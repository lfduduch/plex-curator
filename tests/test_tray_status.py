from __future__ import annotations

from backend.models import DownloadJob
from backend.tray_status import (
    MAX_NOTIFY_MSG_LEN,
    MAX_NOTIFY_TITLE_LEN,
    MAX_TOOLTIP_LEN,
    DownloadNotificationTracker,
    create_tray_icon_image,
    format_speed_pt,
    summarize_tray_state,
)


def _make_job(
    job_id: str = "j1",
    status: str = "downloading",
    progress: float = 42.5,
    speed: float = 12.4,
    media_type: str = "movie",
    title: str = "Spider-Man: Brand New Day",
    year: int | None = 2026,
    season: int = 1,
    episode: int = 1,
    eta_seconds: int | None = 300,
    error_message: str | None = None,
) -> DownloadJob:
    return DownloadJob(
        id=job_id,
        media_type=media_type,
        show_title=title,
        show_year=year,
        season=season,
        episode=episode,
        library_section_id="1",
        target_disk_root="H:\\",
        library_path="H:\\Filmes",
        staging_path="H:\\Filmes\\.plex-curator-downloads",
        torrent_title=f"{title} 2160p HDR",
        magnet_url="magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
        size_gb=18.5,
        need_type="missing",
        status=status,
        progress=progress,
        download_speed_mb_s=speed,
        eta_seconds=eta_seconds,
        error_message=error_message,
    )


def test_tray_summary_downloading_shows_percent_speed_and_respects_win32_limit():
    job = _make_job(progress=64.2, speed=12.4, eta_seconds=420)
    snap = summarize_tray_state([job], app_name="Plex Curator", app_version="1.1.0")
    assert snap.state == "downloading"
    assert snap.progress_bucket == 60
    assert "64%" in snap.tooltip
    assert "12,4 MB/s" in snap.tooltip
    assert "Spider-Man: Brand New Day" in snap.tooltip
    assert len(snap.tooltip) <= MAX_TOOLTIP_LEN
    assert "64%" in snap.menu_status_line
    assert "12,4 MB/s" in snap.menu_status_line
    assert len(snap.active_lines) == 1
    assert "7min" in snap.active_lines[0]

    # Multi-download aggregation
    j2 = _make_job(job_id="j2", media_type="show", title="House", season=1, episode=2, progress=36.0, speed=5.6)
    snap2 = summarize_tray_state([job, j2])
    assert snap2.state == "downloading"
    assert "2 downloads" in snap2.tooltip
    assert "50%" in snap2.tooltip
    assert "18,0 MB/s" in snap2.tooltip
    assert len(snap2.tooltip) <= MAX_TOOLTIP_LEN
    assert len(snap2.active_lines) == 2


def test_tray_summary_paused_vpn_and_idle_states():
    paused = _make_job(status="paused_vpn", progress=25.0, speed=0.0)
    snap = summarize_tray_state([paused])
    assert snap.state == "paused_vpn"
    assert "VPN" in snap.tooltip
    assert "VPN" in snap.menu_status_line

    idle = summarize_tray_state([])
    assert idle.state == "idle"
    assert "Pronto" in idle.tooltip
    assert "Nenhum download" in idle.menu_status_line

    assert format_speed_pt(0.5) == "512 KB/s"
    assert format_speed_pt(14.3) == "14,3 MB/s"


def test_notification_tracker_fires_on_completed_failed_and_vpn_pause_without_startup_spam():
    tracker = DownloadNotificationTracker()
    old_done = _make_job(job_id="old", status="completed", progress=100.0, speed=0.0)
    active = _make_job(job_id="active1", status="downloading", progress=80.0, speed=10.0)

    # First call seeds without firing notifications for historical items
    assert tracker.update([old_done, active]) == []

    # Completion fires Windows notification once
    active_done = _make_job(job_id="active1", status="completed", progress=100.0, speed=0.0)
    events = tracker.update([old_done, active_done])
    assert len(events) == 1
    assert events[0].kind == "completed"
    assert "concluído" in events[0].title.lower()
    assert "Spider-Man" in events[0].message
    assert len(events[0].title) <= MAX_NOTIFY_TITLE_LEN
    assert len(events[0].message) <= MAX_NOTIFY_MSG_LEN

    # Repeating same state never duplicates notifications
    assert tracker.update([old_done, active_done]) == []

    # Failure fires error notification and sets recent_error_title
    ep = _make_job(job_id="ep1", media_type="show", title="House", season=1, episode=1, status="downloading")
    assert tracker.update([ep]) == []
    ep_failed = _make_job(
        job_id="ep1",
        media_type="show",
        title="House",
        season=1,
        episode=1,
        status="failed",
        error_message="Erro ao organizar arquivo: disco cheio",
    )
    err_events = tracker.update([ep_failed])
    assert len(err_events) == 1
    assert err_events[0].kind == "error"
    assert "House S01E01" in err_events[0].message
    assert tracker.recent_error_title == "House S01E01"

    # VPN pause fires warning notification
    ep2 = _make_job(job_id="ep2", media_type="show", title="House", season=1, episode=2, status="downloading")
    tracker.update([ep2])
    ep2_vpn = _make_job(job_id="ep2", media_type="show", title="House", season=1, episode=2, status="paused_vpn")
    vpn_events = tracker.update([ep2_vpn])
    assert len(vpn_events) == 1
    assert vpn_events[0].kind == "warning"
    assert "VPN" in vpn_events[0].title

    # User manual cancellation should NOT spam an error notification
    ep3 = _make_job(job_id="ep3", status="downloading")
    tracker.update([ep3])
    ep3_cancelled = _make_job(job_id="ep3", status="cancelled", error_message="Cancelado pelo usuário")
    assert tracker.update([ep3_cancelled]) == []


def test_tray_icon_renders_distinct_images_per_state():
    idle_img = create_tray_icon_image("idle", 0.0, size=64)
    dl_low = create_tray_icon_image("downloading", 15.0, size=64)
    dl_high = create_tray_icon_image("downloading", 85.0, size=64)
    vpn_img = create_tray_icon_image("paused_vpn", 40.0, size=64)
    err_img = create_tray_icon_image("error", 0.0, size=64)

    for img in (idle_img, dl_low, dl_high, vpn_img, err_img):
        assert img.size == (64, 64)
        assert img.mode == "RGBA"

    assert idle_img.tobytes() != dl_low.tobytes()
    assert dl_low.tobytes() != dl_high.tobytes()
    assert idle_img.tobytes() != vpn_img.tobytes()
    assert idle_img.tobytes() != err_img.tobytes()


def test_desktop_relaunch_command_and_detached_spawn(monkeypatch):
    import os
    import subprocess
    import desktop

    cmd = desktop._build_relaunch_command("127.0.0.1", 8765, wait_pid=12345)
    assert "--host" in cmd and "127.0.0.1" in cmd
    assert "--port" in cmd and "8765" in cmd
    assert "--minimized" in cmd
    assert "--wait-restart" in cmd
    assert "--wait-pid" in cmd and "12345" in cmd

    calls: list[dict] = []

    def fake_popen(c, **kwargs):
        calls.append({"cmd": c, "kwargs": kwargs})
        # Simulate Windows Job Object disallowing CREATE_BREAKAWAY_FROM_JOB on first attempt
        if os.name == "nt" and len(calls) == 1 and (kwargs.get("creationflags", 0) & desktop._WIN_CREATE_BREAKAWAY_FROM_JOB):
            raise PermissionError("Breakaway disallowed by job object")
        return object()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    res = desktop._spawn_relaunch_process(cmd, cwd=".")
    assert res is not None
    assert len(calls) == (2 if os.name == "nt" else 1)
    last_kw = calls[-1]["kwargs"]
    assert last_kw["stdin"] is subprocess.DEVNULL
    assert last_kw["stdout"] is subprocess.DEVNULL
    assert last_kw["stderr"] is subprocess.DEVNULL
    assert last_kw["close_fds"] is True
    if os.name == "nt":
        flags = last_kw["creationflags"]
        assert flags & subprocess.DETACHED_PROCESS
        assert flags & subprocess.CREATE_NEW_PROCESS_GROUP
        # DETACHED_PROCESS and CREATE_NO_WINDOW must never be combined on Win32
        assert not (flags & subprocess.CREATE_NO_WINDOW)
