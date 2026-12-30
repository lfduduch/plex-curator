from __future__ import annotations

import argparse
import ctypes
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

# Protect pythonw.exe / PyInstaller --windowed from None stdio streams
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import httpx
import pystray
import uvicorn

from backend.app import app as fastapi_app
from backend.app import orchestrator
from backend.tray_status import (
    DownloadNotificationTracker,
    TraySnapshot,
    create_tray_icon_image,
    summarize_tray_state,
)
from backend.version import APP_NAME, APP_VERSION, get_install_dir, get_macos_app_bundle_path, is_frozen
from backend.windows_startup import is_system_startup_enabled, set_system_startup


def _is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def _aria2_rpc_sync(method: str) -> None:
    """Best-effort synchronous JSON-RPC call when fallback aria2c backend is active."""
    eng = orchestrator.embedded_engine
    if getattr(eng, "engine_backend", "aria2") != "aria2":
        return
    try:
        httpx.post(
            eng.rpc_url,
            json={
                "jsonrpc": "2.0",
                "id": "tray",
                "method": method,
                "params": [f"token:{eng.rpc_secret}"],
            },
            timeout=2.5,
        )
    except Exception:
        pass


def _send_macos_notification(message: str, title: str) -> bool:
    """Send a native macOS Notification Center alert via osascript argv (zero string interpolation)."""
    try:
        script = "on run argv\ndisplay notification (item 1 of argv) with title (item 2 of argv)\nend run"
        subprocess.Popen(
            ["osascript", "-e", script, str(message), str(title)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception:
        return False


def _safe_notify(icon: pystray.Icon, message: str, title: str) -> None:
    """Send a native tray/menu-bar notification safely (never crashes the tray loop)."""
    if sys.platform == "darwin":
        if _send_macos_notification(message, title):
            return
    try:
        icon.notify(message, title)
    except Exception:
        pass


def _startup_menu_label() -> str:
    if sys.platform == "darwin":
        return "Iniciar com o macOS"
    if os.name == "nt":
        return "Iniciar com o Windows"
    return "Iniciar com o sistema"


_WIN_CREATE_BREAKAWAY_FROM_JOB = 0x01000000
_WIN_SYNCHRONIZE = 0x00100000


def _wait_for_pid_exit(pid: int, timeout_seconds: float = 10.0) -> None:
    """Wait until a previous Plex Curator instance PID has fully exited."""
    if pid <= 0 or pid == os.getpid():
        return
    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(_WIN_SYNCHRONIZE, False, int(pid))
            if not handle:
                return
            try:
                k32.WaitForSingleObject(handle, int(timeout_seconds * 1000))
            finally:
                k32.CloseHandle(handle)
            return
        except Exception:
            pass
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.15)


def _build_relaunch_command(host: str, port: int, wait_pid: int | None = None) -> list[str]:
    """Build the command to relaunch Plex Curator cleanly in tray / menu-bar mode."""
    extra = ["--host", host, "--port", str(port), "--minimized", "--wait-restart"]
    if wait_pid:
        extra.extend(["--wait-pid", str(wait_pid)])
    if is_frozen():
        if sys.platform == "darwin":
            bundle = get_macos_app_bundle_path()
            if bundle and bundle.exists():
                return ["open", "-n", "-a", str(bundle), "--args", *extra]
        return [str(Path(sys.executable).resolve()), *extra]
    exe = Path(sys.executable).resolve()
    pythonw = exe.with_name("pythonw.exe")
    runner = pythonw if (os.name == "nt" and pythonw.exists()) else exe
    script = Path(__file__).resolve()
    return [str(runner), str(script), *extra]


def _spawn_relaunch_process(cmd: list[str], cwd: str) -> subprocess.Popen:
    """
    Spawn the replacement Plex Curator process fully detached from the exiting parent
    (closed handles, DEVNULL stdio, clean env, and Windows DETACHED_PROCESS + job breakaway).
    """
    env = os.environ.copy()
    env.pop("_MEIPASS2", None)

    base_kwargs: dict = {
        "cwd": cwd,
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        # Note: DETACHED_PROCESS and CREATE_NO_WINDOW are mutually exclusive in Win32 CreateProcessW.
        base_flags = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
        # Try breaking away from any parent Job Object first; fall back cleanly if disallowed
        try:
            return subprocess.Popen(
                cmd,
                creationflags=base_flags | _WIN_CREATE_BREAKAWAY_FROM_JOB,
                **base_kwargs,
            )
        except OSError:
            return subprocess.Popen(
                cmd,
                creationflags=base_flags,
                **base_kwargs,
            )

    return subprocess.Popen(cmd, start_new_session=True, **base_kwargs)


def _shutdown_uvicorn_cleanly(server: uvicorn.Server, server_thread: threading.Thread) -> None:
    """Stop Uvicorn promptly so port 8765 is released even if browser keep-alive sockets are open."""
    server.should_exit = True
    server_thread.join(timeout=1.5)
    if server_thread.is_alive():
        server.force_exit = True
        server_thread.join(timeout=2.5)


def main() -> None:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} Desktop (System Tray)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="Start silently in system tray without opening browser",
    )
    parser.add_argument(
        "--wait-restart",
        action="store_true",
        help="Wait briefly for a previous instance to release the port before binding",
    )
    parser.add_argument(
        "--wait-pid",
        type=int,
        default=0,
        help="Wait for this previous process ID to exit before binding",
    )
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}"

    if args.wait_pid:
        _wait_for_pid_exit(args.wait_pid, timeout_seconds=10.0)

    if args.wait_restart:
        for _ in range(60):
            if not _is_port_open(args.host, args.port):
                break
            time.sleep(0.25)

    # Single-instance friendly: if already running on this port, just open the browser!
    if _is_port_open(args.host, args.port):
        if not args.minimized:
            webbrowser.open(url)
        return

    server_config = uvicorn.Config(
        fastapi_app,
        host=args.host,
        port=args.port,
        reload=False,
        log_config=None,  # Safe when running under pythonw / PyInstaller --noconsole
        timeout_graceful_shutdown=2,
    )
    server = uvicorn.Server(server_config)
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    if not args.minimized:
        def _open_when_ready() -> None:
            for _ in range(30):
                if _is_port_open(args.host, args.port):
                    webbrowser.open(url)
                    return
                time.sleep(0.25)

        threading.Thread(target=_open_when_ready, daemon=True).start()

    exit_action = {"mode": "stop"}
    stop_monitor = threading.Event()
    tracker = DownloadNotificationTracker()
    state_lock = threading.Lock()
    initial_jobs = []
    try:
        initial_jobs = orchestrator.db.list_jobs(limit=50)
    except Exception:
        initial_jobs = []
    tracker.seed(initial_jobs)
    current_snap: dict[str, TraySnapshot] = {
        "value": summarize_tray_state(initial_jobs, APP_NAME, APP_VERSION)
    }

    def on_open(icon, item) -> None:
        with state_lock:
            tracker.clear_recent_error()
        webbrowser.open(url)

    def on_restart(icon, item) -> None:
        exit_action["mode"] = "restart"
        stop_monitor.set()
        icon.stop()

    def on_toggle_startup(icon, item) -> None:
        current = is_system_startup_enabled()
        try:
            set_system_startup(not current)
        except Exception:
            pass

    def on_stop_server(icon, item) -> None:
        exit_action["mode"] = "stop"
        stop_monitor.set()
        icon.stop()

    def _build_menu_items() -> list[pystray.MenuItem]:
        with state_lock:
            snap = current_snap["value"]
        items: list[pystray.MenuItem] = [
            pystray.MenuItem(f"Abrir {APP_NAME} (v{APP_VERSION})", on_open, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(snap.menu_status_line, None, enabled=False),
        ]
        for line in snap.active_lines:
            items.append(pystray.MenuItem(line, on_open))
        items.extend(
            [
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Reiniciar Servidor", on_restart),
                pystray.MenuItem(
                    _startup_menu_label(),
                    on_toggle_startup,
                    checked=lambda _: is_system_startup_enabled(),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Encerrar Servidor", on_stop_server),
            ]
        )
        return items

    initial_snap = current_snap["value"]
    tray = pystray.Icon(
        "PlexCurator",
        create_tray_icon_image(initial_snap.state, initial_snap.progress, size=64),
        initial_snap.tooltip,
        pystray.Menu(_build_menu_items),
    )

    def _tray_monitor(icon: pystray.Icon) -> None:
        """Runs in pystray's setup thread: updates icon/tooltip/menu live & sends Windows notifications."""
        icon.visible = True
        last_icon_key = (initial_snap.state, initial_snap.progress_bucket)
        last_tooltip = initial_snap.tooltip
        last_menu_key = (initial_snap.menu_status_line, tuple(initial_snap.active_lines))

        while not stop_monitor.is_set():
            try:
                jobs = orchestrator.db.list_jobs(limit=50)
                with state_lock:
                    events = tracker.update(jobs)
                    snap = summarize_tray_state(
                        jobs,
                        app_name=APP_NAME,
                        app_version=APP_VERSION,
                        recent_error_title=tracker.recent_error_title,
                    )
                    current_snap["value"] = snap

                icon_key = (snap.state, snap.progress_bucket)
                if icon_key != last_icon_key:
                    icon.icon = create_tray_icon_image(snap.state, snap.progress, size=64)
                    last_icon_key = icon_key

                if snap.tooltip != last_tooltip:
                    icon.title = snap.tooltip
                    last_tooltip = snap.tooltip

                menu_key = (snap.menu_status_line, tuple(snap.active_lines))
                if menu_key != last_menu_key:
                    icon.update_menu()
                    last_menu_key = menu_key

                for idx, ev in enumerate(events):
                    if stop_monitor.is_set():
                        break
                    if idx > 0:
                        stop_monitor.wait(1.2)
                    _safe_notify(icon, ev.message, ev.title)
            except Exception:
                pass

            stop_monitor.wait(2.0)

    tray.run(setup=_tray_monitor)

    # tray.run() has finished and removed the Win32 tray icon cleanly (no ghost icon).
    stop_monitor.set()
    if exit_action["mode"] == "restart":
        _aria2_rpc_sync("aria2.saveSession")
        orchestrator.embedded_engine.shutdown()
        _shutdown_uvicorn_cleanly(server, server_thread)
        cmd = _build_relaunch_command(args.host, args.port, wait_pid=os.getpid())
        cwd = str(get_install_dir() if is_frozen() else Path(__file__).resolve().parent)
        try:
            _spawn_relaunch_process(cmd, cwd=cwd)
        except Exception as exc:
            try:
                from backend.config import get_app_data_dir

                log_file = get_app_data_dir() / "desktop_restart.log"
                log_file.write_text(f"Restart failed: {exc!r}\ncmd={cmd!r}\n", encoding="utf-8")
            except Exception:
                pass
    else:
        _aria2_rpc_sync("aria2.saveSession")
        _aria2_rpc_sync("aria2.shutdown")
        orchestrator.embedded_engine.shutdown()
        _shutdown_uvicorn_cleanly(server, server_thread)

    os._exit(0)


if __name__ == "__main__":
    main()
