from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, Field


class HDRType(str, Enum):
    HDR10_PLUS = "HDR10+"
    HYBRID_HDR_DOVI = "HDR + DoVi"
    HDR10 = "HDR10"
    HLG = "HLG"
    SDR = "SDR"
    DOVI_ONLY = "DoVi Only"


class CandidateStatus(str, Enum):
    RECOMMENDED = "recommended"
    ELIGIBLE = "eligible"
    REJECTED = "rejected"


class ParsedRelease(BaseModel):
    raw_title: str
    resolution: int = 0  # 2160, 1080, 720, 480
    hdr_type: HDRType = HDRType.SDR
    has_hdr: bool = False
    has_dovi: bool = False
    has_hdr10_plus: bool = False
    samsung_compatible: bool = True
    source: str = "Unknown"  # WEB-DL, WEBRip, BluRay, Remux, HDTV, CAM
    streaming_service: Optional[str] = None  # ATVP, AMZN, NF, DSNP, HMAX, etc.
    video_codec: str = "Unknown"  # HEVC, H.264, AV1
    audio_codec: str = "Unknown"  # Atmos, DDP5.1, TrueHD, DTS-HD MA, AAC, AC3
    is_remux: bool = False
    is_multi_audio: bool = False
    is_bad_release: bool = False
    is_season_pack: bool = False
    season: Optional[int] = None
    episode: Optional[int] = None
    episode_end: Optional[int] = None
    release_group: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)


class ScoreBreakdown(BaseModel):
    resolution_score: float = 0.0
    hdr_score: float = 0.0
    size_balance_score: float = 0.0
    seeder_score: float = 0.0
    source_audio_score: float = 0.0
    penalties: float = 0.0
    gb_per_hour: float = 0.0
    notes: list[str] = Field(default_factory=list)


class TorrentCandidate(BaseModel):
    id: str
    title: str
    indexer: str = "Unknown"
    size_bytes: int = 0
    size_gb: float = 0.0
    seeders: int = 0
    leechers: int = 0
    download_url: Optional[str] = None
    magnet_url: Optional[str] = None
    info_hash: Optional[str] = None
    publish_date: Optional[str] = None
    parsed: ParsedRelease
    score: float = 0.0
    status: CandidateStatus = CandidateStatus.ELIGIBLE
    rejection_reason: Optional[str] = None
    breakdown: ScoreBreakdown = Field(default_factory=ScoreBreakdown)


class PlexMediaQuality(BaseModel):
    file_path: str = ""
    file_size_bytes: int = 0
    resolution: int = 0
    hdr_type: HDRType = HDRType.SDR
    samsung_compatible: bool = True
    video_codec: str = ""
    audio_codec: str = ""
    bitrate_kbps: int = 0
    duration_minutes: float = 45.0


class EpisodeNeed(BaseModel):
    media_type: str = "show"  # "show" | "movie"
    show_title: str
    show_year: Optional[int] = None
    show_aliases: list[str] = Field(default_factory=list)
    show_rating_key: str
    library_section_id: str
    library_title: str
    season: int = 1
    episode: int = 1
    episode_title: str = ""
    air_date: Optional[str] = None
    runtime_minutes: float = 45.0
    need_type: str = "missing"  # "missing" | "upgrade" | "dovi_fix" | "movie" | "buffer"
    reason: str = ""
    current_media: Optional[PlexMediaQuality] = None
    imdb_id: Optional[str] = None
    tvdb_id: Optional[str] = None


class WatchedShowSummary(BaseModel):
    rating_key: str
    title: str
    year: Optional[int] = None
    library_section_id: str
    library_title: str
    thumb_url: Optional[str] = None
    source: str = "continue_watching"  # continue_watching | recently_viewed | library
    last_viewed_at: Optional[int] = None
    watched_episodes: int = 0
    available_episodes: int = 0
    current_season: Optional[int] = None
    current_episode: Optional[int] = None
    imdb_id: Optional[str] = None
    tvdb_id: Optional[str] = None
    needs: list[EpisodeNeed] = Field(default_factory=list)


class DiskInfo(BaseModel):
    library_section_id: str
    library_title: str
    library_path: str
    drive_root: str
    volume_label: str = ""
    filesystem: str = ""
    drive_type: str = "unknown"  # fixed, remote, removable, unknown
    media_type: str = "Unknown"  # NVMe, SSD, HDD, Virtual, Unknown
    bus_type: str = ""
    is_local_allowed: bool = False
    block_reason: Optional[str] = None
    total_gb: float = 0.0
    free_gb: float = 0.0
    used_percent: float = 0.0
    read_mb_s: Optional[float] = None
    write_mb_s: Optional[float] = None
    last_benchmarked_at: Optional[str] = None
    composite_score: float = 0.0
    score_details: str = ""


class DiskSelectionResult(BaseModel):
    selected: Optional[DiskInfo] = None
    reason: str = ""
    candidates: list[DiskInfo] = Field(default_factory=list)
    existing_season_path: Optional[str] = None


class AnalysisResult(BaseModel):
    need: EpisodeNeed
    candidates: list[TorrentCandidate] = Field(default_factory=list)
    recommended: Optional[TorrentCandidate] = None
    disk_selection: Optional[DiskSelectionResult] = None
    analyzed_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    error: Optional[str] = None


class DownloadJob(BaseModel):
    id: str
    engine: str = "qbittorrent"  # "qbittorrent" | "embedded"
    media_type: str = "show"  # "show" | "movie"
    show_title: str
    show_year: Optional[int] = None
    library_section_id: str
    library_path: str
    season: int = 0
    episode: int = 0
    episode_title: str = ""
    need_type: str = "missing"
    previous_file_path: Optional[str] = None
    torrent_title: str
    torrent_hash: Optional[str] = None
    download_url: Optional[str] = None
    magnet_url: Optional[str] = None
    staging_path: str = ""
    final_path: Optional[str] = None
    size_gb: float = 0.0
    score: float = 0.0
    hdr_type: str = "SDR"
    resolution: int = 0
    files_filtered: bool = False
    selected_video_name: Optional[str] = None
    skipped_files_count: int = 0
    status: str = "queued"  # queued | inspecting | downloading | paused | paused_vpn | organizing | completed | failed | cancelled
    download_priority: int = 0  # 1 = máxima (1º ep), 2 = segunda (2º ep), 3 = terceira (3º ep), 0 = normal
    vpn_bypass_allowed: bool = False
    progress: float = 0.0
    download_speed_mb_s: float = 0.0
    eta_seconds: Optional[int] = None
    peers: int = 0
    seeders: int = 0
    error_message: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


class CleanupItem(BaseModel):
    id: str
    media_type: str  # "episode" | "movie"
    series_key: Optional[str] = None  # rating_key or normalized show title
    series_title: Optional[str] = None
    title: str
    season: Optional[int] = None
    episode: Optional[int] = None
    thumb_path: Optional[str] = None
    file_path: str
    file_size_gb: float = 0.0
    library_section_id: str = ""
    viewed_at: int = 0
    days_since_viewed: float = 0.0
    status: str = "pending"  # pending | deleted | kept | error
    error_message: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    resolved_at: Optional[str] = None


class ConnectionTestResult(BaseModel):
    service: str
    ok: bool
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
