from __future__ import annotations

import os
import plistlib
import sys
from pathlib import Path
from typing import Optional

from backend.version import APP_NAME, get_base_dir, is_frozen

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE_NAME = "PlexCurator"
_MACOS_LAUNCH_AGENT_LABEL = "com.plexcurator.app"


def _startup_command() -> str:
    if is_frozen():
        return f'"{Path(sys.executable).resolve()}" --minimized'
    desktop_py = get_base_dir() / "desktop.py"
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{exe}" "{desktop_py}" --minimized'


def _macos_launch_agent_path(launch_agents_dir: Optional[Path] = None) -> Path:
    base = launch_agents_dir or (Path.home() / "Library" / "LaunchAgents")
    return base / f"{_MACOS_LAUNCH_AGENT_LABEL}.plist"


def _macos_program_arguments() -> list[str]:
    if is_frozen():
        return [str(Path(sys.executable).resolve()), "--minimized"]
    desktop_py = get_base_dir() / "desktop.py"
    return [str(Path(sys.executable).resolve()), str(desktop_py), "--minimized"]


def build_macos_launch_agent_plist(program_args: Optional[list[str]] = None) -> dict:
    log_path = str(Path.home() / "Library" / "Logs" / "PlexCurator.log")
    return {
        "Label": _MACOS_LAUNCH_AGENT_LABEL,
        "ProgramArguments": list(program_args or _macos_program_arguments()),
        "RunAtLoad": True,
        "KeepAlive": False,
        "ProcessType": "Interactive",
        "StandardOutPath": log_path,
        "StandardErrorPath": log_path,
    }


def is_macos_startup_enabled(launch_agents_dir: Optional[Path] = None) -> bool:
    plist_path = _macos_launch_agent_path(launch_agents_dir)
    if not plist_path.is_file():
        return False
    try:
        with open(plist_path, "rb") as f:
            data = plistlib.load(f)
        return bool(data.get("RunAtLoad", False)) and bool(data.get("ProgramArguments"))
    except Exception:
        return False


def set_macos_startup(
    enabled: bool,
    launch_agents_dir: Optional[Path] = None,
    program_args: Optional[list[str]] = None,
) -> bool:
    plist_path = _macos_launch_agent_path(launch_agents_dir)
    if enabled:
        plist_path.parent.mkdir(parents=True, exist_ok=True)
        payload = build_macos_launch_agent_plist(program_args=program_args)
        with open(plist_path, "wb") as f:
            plistlib.dump(payload, f)
    else:
        try:
            plist_path.unlink(missing_ok=True)
        except OSError:
            pass
    return is_macos_startup_enabled(launch_agents_dir)


def is_system_startup_enabled() -> bool:
    if sys.platform == "darwin":
        return is_macos_startup_enabled()
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, _VALUE_NAME)
            return bool(str(val).strip())
    except OSError:
        return False


def set_system_startup(enabled: bool) -> bool:
    if sys.platform == "darwin":
        return set_macos_startup(enabled)
    if os.name != "nt":
        return False
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, _VALUE_NAME, 0, winreg.REG_SZ, _startup_command())
        else:
            try:
                winreg.DeleteValue(key, _VALUE_NAME)
            except FileNotFoundError:
                pass
    return is_system_startup_enabled()


# Backward-compatible aliases used across API & existing callers
def is_windows_startup_enabled() -> bool:
    return is_system_startup_enabled()


def set_windows_startup(enabled: bool) -> bool:
    return set_system_startup(enabled)
