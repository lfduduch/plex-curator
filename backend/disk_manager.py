from __future__ import annotations

import ctypes
import json
import math
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Optional

from backend.config import DiskSettings
from backend.database import Database
from backend.models import DiskInfo, DiskSelectionResult

# Windows GetDriveTypeW constants
DRIVE_UNKNOWN = 0
DRIVE_NO_ROOT_DIR = 1
DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3
DRIVE_REMOTE = 4
DRIVE_CDROM = 5
DRIVE_RAMDISK = 6

_DRIVE_TYPE_NAMES = {
    DRIVE_UNKNOWN: "unknown",
    DRIVE_NO_ROOT_DIR: "invalid",
    DRIVE_REMOVABLE: "removable",
    DRIVE_FIXED: "fixed",
    DRIVE_REMOTE: "remote",
    DRIVE_CDROM: "cdrom",
    DRIVE_RAMDISK: "ramdisk",
}

_ALLOWED_LOCAL_FS = {"NTFS", "REFS", "EXFAT"}

_ESTIMATED_SPEEDS = {
    "NVMe": (2200.0, 1600.0),
    "SSD": (500.0, 420.0),
    "HDD": (160.0, 140.0),
    "Unknown": (200.0, 160.0),
}


def extract_drive_root(path_str: str) -> str:
    """Return Windows drive root like 'D:\\' or UNC prefix for network paths."""
    cleaned = path_str.strip()
    if cleaned.startswith("\\\\") or cleaned.startswith("//"):
        return cleaned
    p = Path(cleaned)
    if p.drive:
        return f"{p.drive.upper()}\\"
    return cleaned


def _get_win32_drive_info(drive_root: str) -> tuple[str, str, str]:
    """Return (drive_type_name, volume_label, filesystem) via Win32 API."""
    if os.name != "nt":
        return "fixed", "", "EXT4"

    kernel32 = ctypes.windll.kernel32
    dtype_code = kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive_root))
    drive_type = _DRIVE_TYPE_NAMES.get(dtype_code, "unknown")

    vol_buf = ctypes.create_unicode_buffer(261)
    fs_buf = ctypes.create_unicode_buffer(261)
    ok = kernel32.GetVolumeInformationW(
        ctypes.c_wchar_p(drive_root),
        vol_buf,
        261,
        None,
        None,
        None,
        fs_buf,
        261,
    )
    if not ok:
        return drive_type, "", ""
    return drive_type, vol_buf.value.strip(), fs_buf.value.strip().upper()


def query_physical_disks_windows() -> dict[str, dict]:
    """
    Map Windows drive letters ('C', 'D', ...) to physical disk metadata
    (media_type: NVMe/SSD/HDD, bus_type, friendly_name, is_virtual).
    Virtual cloud drives like Google Drive / LucidLink do NOT map to a real physical partition.
    """
    if os.name != "nt":
        return {}

    ps_script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$phys = @{};"
        "Get-PhysicalDisk | ForEach-Object { $phys[[string]$_.DeviceId] = $_ };"
        "$out = @();"
        "Get-Partition | Where-Object { $_.DriveLetter } | ForEach-Object {"
        "  $d = Get-Disk -Number $_.DiskNumber;"
        "  $p = $phys[[string]$_.DiskNumber];"
        "  $bus = if ($p) { [string]$p.BusType } elseif ($d) { [string]$d.BusType } else { '' };"
        "  $media = if ($p) { [string]$p.MediaType } else { 'Unspecified' };"
        "  $name = if ($p) { [string]$p.FriendlyName } elseif ($d) { [string]$d.FriendlyName } else { '' };"
        "  $out += [PSCustomObject]@{"
        "    DriveLetter = [string]$_.DriveLetter;"
        "    BusType = $bus;"
        "    MediaType = $media;"
        "    FriendlyName = $name;"
        "    IsVirtual = [bool]($bus -match 'File Backed Virtual|Spaces|Storage Spaces|iSCSI' -or $name -match 'Virtual|Cloud|Google|Lucid');"
        "  };"
        "};"
        "$out | ConvertTo-Json -Compress"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {}
        parsed = json.loads(proc.stdout.strip())
        if isinstance(parsed, dict):
            parsed = [parsed]
        result: dict[str, dict] = {}
        for item in parsed:
            letter = str(item.get("DriveLetter", "")).upper().strip()
            if not letter:
                continue
            bus = str(item.get("BusType", "")).strip()
            media = str(item.get("MediaType", "")).strip()
            friendly = str(item.get("FriendlyName", "")).strip()

            if "NVME" in bus.upper() or "NVME" in friendly.upper():
                norm_media = "NVMe"
            elif "SSD" in media.upper() or "SSD" in friendly.upper():
                norm_media = "SSD"
            elif "HDD" in media.upper():
                norm_media = "HDD"
            else:
                norm_media = "Unknown"

            result[letter] = {
                "media_type": norm_media,
                "bus_type": bus,
                "friendly_name": friendly,
                "is_virtual": bool(item.get("IsVirtual", False)),
            }
        return result
    except Exception:
        return {}


def classify_disk_safety(
    library_path: str,
    drive_root: str,
    drive_type: str,
    volume_label: str,
    filesystem: str,
    physical_info: Optional[dict],
    cfg: DiskSettings,
) -> tuple[bool, Optional[str]]:
    """
    Strictly determine whether a Plex library path resides on an allowed local physical disk.
    Blocks UNC network shares, remote drives, Google Drive, LucidLink, WinFsp/Dokan/FUSE mounts, etc.
    """
    # 1. UNC / Network paths
    if library_path.strip().startswith("\\\\") or library_path.strip().startswith("//"):
        return False, "Caminho de rede (UNC/SMB) bloqueado"

    # 2. Win32 drive type check
    if drive_type == "remote":
        return False, "Unidade de rede/remota bloqueada"
    if drive_type in ("cdrom", "ramdisk", "invalid", "unknown"):
        return False, f"Tipo de unidade não suportado ({drive_type})"
    if drive_type == "removable":
        return False, "Unidade removível bloqueada (somente discos fixos locais)"

    # 3. Cloud / virtual keyword check across path, label, filesystem, and disk name
    combined_text = " ".join(
        [
            library_path,
            volume_label,
            filesystem,
            (physical_info or {}).get("friendly_name", ""),
            (physical_info or {}).get("bus_type", ""),
        ]
    ).lower()

    for kw in cfg.extra_blocked_keywords:
        kw_clean = kw.strip().lower()
        if kw_clean and kw_clean in combined_text:
            return False, f"Disco remoto/nuvem/virtual bloqueado (detectado: '{kw}')"

    # 4. Filesystem check (Google Drive / LucidLink often report FAT32, FUSE, WinFsp, Dokan, CBFS, LucidFS)
    fs_upper = filesystem.upper()
    if fs_upper and fs_upper not in _ALLOWED_LOCAL_FS:
        return False, f"Sistema de arquivos '{filesystem}' não permitido para biblioteca local (esperado NTFS/ReFS/exFAT)"

    # 5. Physical disk verification (catches virtual mounted drives pretending to be DRIVE_FIXED)
    if os.name == "nt" and physical_info is None:
        return False, "Sem partição física local detectada (provável disco virtual/nuvem como Google Drive ou LucidLink)"

    if physical_info and physical_info.get("is_virtual"):
        return False, f"Disco virtual bloqueado ({physical_info.get('friendly_name', 'Virtual')})"

    return True, None


class DiskManager:
    def __init__(self, db: Database):
        self.db = db

    def inspect_library_locations(
        self,
        locations: list[dict],
        cfg: DiskSettings,
        physical_map: Optional[dict[str, dict]] = None,
    ) -> list[DiskInfo]:
        """
        Inspect all Plex TV library folder paths, filter out remote/cloud drives,
        attach space usage and cached benchmark speeds, and compute priority scores.
        """
        phys_map = physical_map if physical_map is not None else query_physical_disks_windows()
        benchmarks = self.db.get_benchmarks()
        disks: list[DiskInfo] = []

        for loc in locations:
            lib_path = loc["path"]
            drive_root = extract_drive_root(lib_path)
            drive_letter = drive_root[0].upper() if len(drive_root) >= 2 and drive_root[1] == ":" else ""

            drive_type, volume_label, filesystem = _get_win32_drive_info(drive_root)
            phys = phys_map.get(drive_letter) if drive_letter else None

            is_allowed, block_reason = classify_disk_safety(
                library_path=lib_path,
                drive_root=drive_root,
                drive_type=drive_type,
                volume_label=volume_label,
                filesystem=filesystem,
                physical_info=phys,
                cfg=cfg,
            )

            path_exists = Path(lib_path).exists()
            if is_allowed and not path_exists:
                is_allowed = False
                block_reason = "Pasta configurada no Plex não foi encontrada localmente"

            total_gb = 0.0
            free_gb = 0.0
            used_pct = 0.0
            try:
                usage_target = lib_path if path_exists else drive_root
                usage = shutil.disk_usage(usage_target)
                total_gb = round(usage.total / (1024 ** 3), 2)
                free_gb = round(usage.free / (1024 ** 3), 2)
                used_pct = round((usage.used / usage.total) * 100.0, 1) if usage.total > 0 else 0.0
            except Exception:
                if is_allowed:
                    is_allowed = False
                    block_reason = "Não foi possível ler o espaço disponível no disco"

            media_type = (phys or {}).get("media_type", "Virtual" if not is_allowed else "Unknown")
            bus_type = (phys or {}).get("bus_type", "")

            bench = benchmarks.get(drive_root.upper())
            if bench:
                read_mb_s = round(float(bench["read_mb_s"]), 1)
                write_mb_s = round(float(bench["write_mb_s"]), 1)
                last_bench = bench["benchmarked_at"]
            else:
                est_r, est_w = _ESTIMATED_SPEEDS.get(media_type, (200.0, 160.0))
                read_mb_s = est_r if is_allowed else None
                write_mb_s = est_w if is_allowed else None
                last_bench = None

            disks.append(
                DiskInfo(
                    library_section_id=str(loc["section_id"]),
                    library_title=loc.get("section_title", "TV Shows"),
                    library_path=lib_path,
                    drive_root=drive_root,
                    volume_label=volume_label,
                    filesystem=filesystem,
                    drive_type=drive_type,
                    media_type=media_type,
                    bus_type=bus_type,
                    is_local_allowed=is_allowed,
                    block_reason=block_reason,
                    total_gb=total_gb,
                    free_gb=free_gb,
                    used_percent=used_pct,
                    read_mb_s=read_mb_s,
                    write_mb_s=write_mb_s,
                    last_benchmarked_at=last_bench,
                )
            )

        self._score_disks(disks, cfg)
        return disks

    def _score_disks(self, disks: list[DiskInfo], cfg: DiskSettings) -> None:
        allowed = [d for d in disks if d.is_local_allowed]
        if not allowed:
            return

        max_free = max((d.free_gb for d in allowed), default=1.0) or 1.0
        speed_metrics = []
        for d in allowed:
            r = d.read_mb_s or 150.0
            w = d.write_mb_s or 120.0
            # Effective throughput score with mild log compression so NVMe > SSD > HDD clearly
            speed_metrics.append(math.log1p(0.6 * r + 0.4 * w))
        max_speed_metric = max(speed_metrics, default=1.0) or 1.0

        w_sum = max(cfg.free_space_weight + cfg.speed_weight, 0.01)
        w_free = cfg.free_space_weight / w_sum
        w_speed = cfg.speed_weight / w_sum

        for d, sm in zip(allowed, speed_metrics):
            free_norm = d.free_gb / max_free
            speed_norm = sm / max_speed_metric
            score = 100.0 * (w_free * free_norm + w_speed * speed_norm)
            d.composite_score = round(score, 1)
            bench_tag = "medido" if d.last_benchmarked_at else "estimado"
            d.score_details = (
                f"Livre: {d.free_gb:.1f} GB ({int(w_free * 100)}%) · "
                f"Vel. {d.media_type} {d.read_mb_s:.0f}/{d.write_mb_s:.0f} MB/s [{bench_tag}] ({int(w_speed * 100)}%)"
            )

        disks.sort(key=lambda d: (0 if d.is_local_allowed else 1, -d.composite_score, -d.free_gb))

    def benchmark_disk(self, disk: DiskInfo, size_mb: int = 64) -> DiskInfo:
        """
        Run a safe sequential write + read benchmark directly in the local library path
        and persist the measured MB/s to SQLite.
        """
        if not disk.is_local_allowed:
            raise ValueError(f"Benchmark recusado: disco bloqueado ({disk.block_reason})")

        target_dir = Path(disk.library_path)
        if not target_dir.exists():
            raise FileNotFoundError(f"Diretório não encontrado: {disk.library_path}")

        bench_file = target_dir / f".plex-curator-bench-{os.getpid()}.tmp"
        chunk = os.urandom(1024 * 1024)  # 1 MB incompressible block
        total_bytes = size_mb * 1024 * 1024

        try:
            # Write test
            t0 = time.perf_counter()
            with open(bench_file, "wb") as f:
                for _ in range(size_mb):
                    f.write(chunk)
                f.flush()
                os.fsync(f.fileno())
            write_elapsed = max(time.perf_counter() - t0, 0.001)
            write_mb_s = round((total_bytes / (1024 * 1024)) / write_elapsed, 1)

            # Read test
            t1 = time.perf_counter()
            with open(bench_file, "rb") as f:
                while f.read(1024 * 1024):
                    pass
            read_elapsed = max(time.perf_counter() - t1, 0.001)
            read_mb_s = round((total_bytes / (1024 * 1024)) / read_elapsed, 1)
        finally:
            try:
                if bench_file.exists():
                    bench_file.unlink()
            except Exception:
                pass

        self.db.save_benchmark(disk.drive_root, read_mb_s, write_mb_s, disk.media_type)
        disk.read_mb_s = read_mb_s
        disk.write_mb_s = write_mb_s
        disk.last_benchmarked_at = time.strftime("%Y-%m-%dT%H:%M:%S")
        return disk

    def select_best_disk(
        self,
        disks: list[DiskInfo],
        library_section_id: str,
        show_title: str,
        show_year: Optional[int],
        season: int,
        required_gb: float,
        cfg: DiskSettings,
    ) -> DiskSelectionResult:
        """
        Choose the optimal allowed local Plex library disk for a show's season,
        balancing free space and R/W speed while respecting minimum headroom.
        """
        # Filter disks belonging to this Plex library section (fallback to all TV disks if none matched)
        section_disks = [d for d in disks if d.library_section_id == str(library_section_id)]
        pool = section_disks if section_disks else list(disks)

        eligible = [
            d
            for d in pool
            if d.is_local_allowed and (d.free_gb - required_gb) >= cfg.min_free_gb_after_download
        ]
        if not eligible:
            blocked_summary = "; ".join(
                f"{d.drive_root} ({d.block_reason or f'livre {d.free_gb:.1f} GB'})"
                for d in pool
            )
            return DiskSelectionResult(
                selected=None,
                reason=(
                    f"Nenhum disco local da biblioteca tem espaço suficiente "
                    f"(necessário {required_gb:.1f} GB + margem {cfg.min_free_gb_after_download:.0f} GB). "
                    f"Verificados: {blocked_summary or 'nenhum'}"
                ),
                candidates=pool,
            )

        # Re-score eligible subset so scores are relative to valid candidates
        self._score_disks(eligible, cfg)

        # Check if this season already exists on an eligible local disk
        existing_season_disk: Optional[DiskInfo] = None
        existing_season_path: Optional[str] = None
        if cfg.keep_season_together:
            season_folder_names = [f"Season {season:02d}", f"Season {season}"]
            candidate_show_names = [show_title]
            if show_year:
                candidate_show_names.insert(0, f"{show_title} ({show_year})")
            for d in eligible:
                base = Path(d.library_path)
                for sname in candidate_show_names:
                    for sfolder in season_folder_names:
                        cand_path = base / sname / sfolder
                        if cand_path.exists():
                            existing_season_disk = d
                            existing_season_path = str(cand_path)
                            break
                    if existing_season_disk:
                        break
                if existing_season_disk:
                    break

        best = eligible[0]
        if existing_season_disk is not None:
            # Prefer keeping the season together if that disk still has comfortable headroom
            if existing_season_disk.drive_root == best.drive_root:
                return DiskSelectionResult(
                    selected=best,
                    reason=(
                        f"Disco {best.drive_root} ({best.media_type}) escolhido: melhor balanço "
                        f"de espaço ({best.free_gb:.1f} GB livres) e velocidade "
                        f"({best.read_mb_s:.0f}/{best.write_mb_s:.0f} MB/s), e já contém a Season {season:02d}."
                    ),
                    candidates=pool,
                    existing_season_path=existing_season_path,
                )
            # If existing season disk has at least 2x headroom, keep season together unless best disk is drastically superior
            if (
                existing_season_disk.free_gb >= (required_gb + cfg.min_free_gb_after_download * 2)
                and (best.composite_score - existing_season_disk.composite_score) < 25.0
            ):
                return DiskSelectionResult(
                    selected=existing_season_disk,
                    reason=(
                        f"Disco {existing_season_disk.drive_root} ({existing_season_disk.media_type}) escolhido "
                        f"para manter a Season {season:02d} organizada na mesma pasta "
                        f"({existing_season_disk.free_gb:.1f} GB livres, {existing_season_disk.read_mb_s:.0f} MB/s)."
                    ),
                    candidates=pool,
                    existing_season_path=existing_season_path,
                )

        return DiskSelectionResult(
            selected=best,
            reason=(
                f"Disco {best.drive_root} ({best.media_type}) escolhido pelo maior score "
                f"({best.composite_score}/100): {best.free_gb:.1f} GB livres e velocidade "
                f"R/W {best.read_mb_s:.0f}/{best.write_mb_s:.0f} MB/s."
            ),
            candidates=pool,
            existing_season_path=existing_season_path,
        )
