from __future__ import annotations

import sys
from pathlib import Path

APP_NAME = "Plex Curator"
APP_VERSION = "1.2.1"
DEFAULT_GITHUB_REPO = "lfduduch/plex-curator"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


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
