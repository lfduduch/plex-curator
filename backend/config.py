from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field

from backend.version import DEFAULT_GITHUB_REPO


def get_app_data_dir() -> Path:
    """Store runtime state locally (outside cloud sync folders) to avoid sync/SQLite locks."""
    override = os.environ.get("PLEX_CURATOR_DATA_DIR")
    if override:
        path = Path(override)
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / "PlexCurator"
    else:
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            path = Path(local_app_data) / "PlexCurator"
        else:
            path = Path.home() / ".plex-curator"
    path.mkdir(parents=True, exist_ok=True)
    return path


class PlexSettings(BaseModel):
    url: str = "http://127.0.0.1:32400"
    token: str = ""
    include_recently_viewed_days: int = 30
    max_missing_ahead_per_show: int = 5
    include_upgrades: bool = True
    upgrade_below_2160p: bool = True
    upgrade_sdr_to_hdr: bool = True
    fix_dovi_only_files: bool = True


class IndexerSettings(BaseModel):
    provider: Literal["direct", "qbittorrent", "prowlarr", "jackett"] = "direct"
    use_qbittorrent_plugins: bool = True
    url: str = "http://127.0.0.1:9696"
    api_key: str = ""
    jackett_indexer: str = "all"
    timeout_seconds: int = 30


class QBittorrentSettings(BaseModel):
    engine: Literal["auto", "embedded", "qbittorrent"] = "auto"
    url: str = "http://127.0.0.1:8080"
    username: str = "admin"
    password: str = ""
    executable_path: str = ""  # Auto-detected if blank
    auto_launch: bool = True
    require_vpn: bool = True  # Check VPN before starting or resuming any download
    magnet_only: bool = True
    video_only_filter: bool = True
    category: str = "plex-curator"
    staging_folder_name: str = ".plex-curator-downloads"
    link_mode: Literal["hardlink", "move", "copy"] = "hardlink"
    backup_replaced_upgrades: bool = True
    backup_folder_name: str = ".plex-curator-replaced"


QualityPreset = Literal["4k_hdr", "4k_remux", "1080p", "720p"]

_QUALITY_PRESET_ALIASES: dict[str, QualityPreset] = {
    "4k": "4k_hdr",
    "4k_hdr": "4k_hdr",
    "samsung_4k_hdr": "4k_hdr",
    "2160p": "4k_hdr",
    "4k_remux": "4k_remux",
    "max_quality": "4k_remux",
    "remux": "4k_remux",
    "1080p": "1080p",
    "full_hd": "1080p",
    "fhd": "1080p",
    "720p": "720p",
    "hd_720p": "720p",
    "hd": "720p",
}


def normalize_quality_preset(raw: str | None) -> QualityPreset:
    key = (raw or "").strip().lower()
    return _QUALITY_PRESET_ALIASES.get(key, "4k_hdr")


class QualitySettings(BaseModel):
    quality_preset: QualityPreset = "4k_hdr"
    preferred_resolution: Literal[2160, 1080, 720] = 2160
    prefer_2160p: bool = True
    prefer_hdr: bool = True
    block_dovi_only: bool = True  # TV Samsung rule
    allow_hybrid_hdr_dovi: bool = True
    min_seeders: int = 2
    min_score_for_auto: float = 60.0
    # Target GB per hour of video (sweet spots)
    ideal_2160p_min_gb_per_hour: float = 3.2
    ideal_2160p_max_gb_per_hour: float = 9.5
    hard_max_2160p_gb_per_hour: float = 18.0
    ideal_1080p_min_gb_per_hour: float = 1.2
    ideal_1080p_max_gb_per_hour: float = 4.2
    hard_max_1080p_gb_per_hour: float = 9.0
    penalize_multi_audio: bool = True
    penalize_remux: bool = True
    prefer_original_audio: bool = True


def infer_quality_preset(quality: QualitySettings) -> QualityPreset:
    if quality.preferred_resolution == 720:
        return "720p"
    if not quality.prefer_2160p or quality.preferred_resolution == 1080:
        return "1080p"
    if not quality.penalize_remux:
        return "4k_remux"
    return "4k_hdr"


def apply_quality_preset(cfg: "AppConfig", preset: str | None) -> QualityPreset:
    normalized = normalize_quality_preset(preset)
    cfg.quality.quality_preset = normalized
    if normalized == "4k_hdr":
        cfg.quality.preferred_resolution = 2160
        cfg.quality.prefer_2160p = True
        cfg.quality.prefer_hdr = True
        cfg.quality.penalize_remux = True
        cfg.quality.ideal_2160p_min_gb_per_hour = 3.2
        cfg.quality.ideal_2160p_max_gb_per_hour = 9.5
    elif normalized == "4k_remux":
        cfg.quality.preferred_resolution = 2160
        cfg.quality.prefer_2160p = True
        cfg.quality.prefer_hdr = True
        cfg.quality.penalize_remux = False
        cfg.quality.ideal_2160p_min_gb_per_hour = 5.0
        cfg.quality.ideal_2160p_max_gb_per_hour = 16.0
    elif normalized == "1080p":
        cfg.quality.preferred_resolution = 1080
        cfg.quality.prefer_2160p = False
        cfg.quality.prefer_hdr = False
        cfg.quality.penalize_remux = True
    elif normalized == "720p":
        cfg.quality.preferred_resolution = 720
        cfg.quality.prefer_2160p = False
        cfg.quality.prefer_hdr = False
        cfg.quality.penalize_remux = True
    return normalized


class DiskSettings(BaseModel):
    min_free_gb_after_download: float = 25.0
    free_space_weight: float = 0.55  # 55% free space, 45% speed
    speed_weight: float = 0.45
    keep_season_together: bool = True
    benchmark_size_mb: int = 64
    extra_blocked_keywords: list[str] = Field(
        default_factory=lambda: [
            "google drive",
            "gdrive",
            "drivefs",
            "lucid",
            "lucidlink",
            "onedrive",
            "dropbox",
            "rclone",
            "raidrive",
            "cloudmounter",
            "webdav",
            "dokan",
            "winfsp",
            "cbfs",
            "cloudstorage",
            "fileprovider",
            "macfuse",
            "osxfuse",
            "fuse-t",
            "smbfs",
            "afpfs",
            "webdavfs",
            "mobile documents",
        ]
    )


class AutomationSettings(BaseModel):
    mode: Literal["manual", "auto"] = "manual"
    scan_interval_minutes: int = 60
    monitor_downloads_interval_seconds: int = 20
    auto_trigger_plex_scan: bool = True
    # Smart Episode Buffer & 2x/day Maintenance
    enable_smart_buffer: bool = True
    initial_series_episodes: int = 3
    buffer_episodes_per_watched: int = 2
    buffer_check_interval_hours: int = 12  # 2x per day
    startup_delay_seconds: int = 75        # Wait for Plex server to boot up
    # Watched Media Cleanup
    enable_watched_cleanup: bool = True
    cleanup_after_days: int = 2            # Delete watched episodes/movies after 2 days
    # Download selection UX
    auto_pick_best_torrent: bool = False   # False = show top 3 options picker; True = auto-pick #1 best


class UpdateSettings(BaseModel):
    github_repo: str = DEFAULT_GITHUB_REPO
    auto_check_updates: bool = True
    auto_install_updates: bool = True  # True = baixa e instala automaticamente; False = manual
    remote_sources_url: str = ""


class AppConfig(BaseModel):
    onboarding_completed: bool = False
    tv_brand: Literal["samsung", "other"] = "samsung"
    plex: PlexSettings = Field(default_factory=PlexSettings)
    indexer: IndexerSettings = Field(default_factory=IndexerSettings)
    qbittorrent: QBittorrentSettings = Field(default_factory=QBittorrentSettings)
    quality: QualitySettings = Field(default_factory=QualitySettings)
    disks: DiskSettings = Field(default_factory=DiskSettings)
    automation: AutomationSettings = Field(default_factory=AutomationSettings)
    updates: UpdateSettings = Field(default_factory=UpdateSettings)


class ConfigStore:
    def __init__(self, config_path: Path | None = None):
        self.path = config_path or (get_app_data_dir() / "config.json")
        self._config = self.load()

    def load(self) -> AppConfig:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
                cfg = AppConfig.model_validate(raw)
                raw_quality = raw.get("quality") if isinstance(raw, dict) else None
                if not isinstance(raw_quality, dict) or "quality_preset" not in raw_quality:
                    cfg.quality.quality_preset = infer_quality_preset(cfg.quality)
                if not isinstance(raw_quality, dict) or "preferred_resolution" not in raw_quality:
                    cfg.quality.preferred_resolution = (
                        2160 if cfg.quality.prefer_2160p else 1080
                    )
                return cfg
            except Exception:
                return AppConfig()

        cfg = AppConfig()
        # Apply initial quality choice written by the Windows installer (if present on fresh install)
        install_prefs = self.path.parent / "install_preferences.json"
        if install_prefs.exists():
            try:
                prefs = json.loads(install_prefs.read_text(encoding="utf-8-sig"))
                if isinstance(prefs, dict) and prefs.get("quality_preset"):
                    apply_quality_preset(cfg, str(prefs["quality_preset"]))
            except Exception:
                pass
        return cfg

    def get(self) -> AppConfig:
        return self._config

    def save(self, config: AppConfig) -> AppConfig:
        self._config = config
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(config.model_dump(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return self._config
