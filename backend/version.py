from __future__ import annotations

import platform
import sys
from pathlib import Path
from typing import Optional

APP_NAME = "Plex Curator"
APP_VERSION = "1.2.5"
DEFAULT_GITHUB_REPO = "lfduduch/plex-curator"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_platform_name() -> str:
    """Return normalized platform identifier: 'macos', 'windows', or 'linux'."""
    if sys.platform == "darwin":
        return "macos"
    if sys.platform == "win32":
        return "windows"
    return "linux"


def get_machine_arch() -> str:
    """Return normalized CPU architecture: 'arm64' or 'x86_64'."""
    arch = (platform.machine() or "").strip().lower()
    if arch in ("arm64", "aarch64"):
        return "arm64"
    if arch in ("x86_64", "amd64", "x64"):
        return "x86_64"
    return arch or "x86_64"


def get_macos_app_bundle_path(executable: Optional[Path] = None) -> Optional[Path]:
    """
    If running from a macOS `.app` bundle (e.g. `/Applications/Plex Curator.app/Contents/MacOS/PlexCurator`),
    return the `.app` bundle directory. Otherwise return None.
    """
    exe = (executable or Path(sys.executable)).resolve()
    parts = exe.parts
    for idx in range(len(parts) - 1, -1, -1):
        if parts[idx].endswith(".app"):
            return Path(*parts[: idx + 1])
    return None


def get_base_dir() -> Path:
    """Return the root directory containing bundled assets (works in dev and PyInstaller frozen builds)."""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def get_install_dir() -> Path:
    """Return the executable directory when frozen, or project directory in dev."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_resource_path(*parts: str) -> Path:
    return get_base_dir().joinpath(*parts)
