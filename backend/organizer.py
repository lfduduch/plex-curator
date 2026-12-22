from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Optional

from backend.config import QBittorrentSettings
from backend.models import DownloadJob

VIDEO_EXTENSIONS = {".mkv", ".mp4", ".m4v", ".avi", ".ts", ".mov"}
SUBTITLE_EXTENSIONS = {".srt", ".ass", ".ssa", ".vtt", ".sub"}


def sanitize_filename(name: str) -> str:
    """Remove characters forbidden by Windows filesystems while keeping Plex-friendly titles."""
    cleaned = re.sub(r'[<>:"/\\|?*]', "", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().rstrip(".")
    return cleaned or "Unknown"


def build_plex_movie_path(
    library_path: str,
    movie_title: str,
    movie_year: Optional[int],
    extension: str,
) -> Path:
    """
    Build official Plex Movie naming path:
    <LibraryPath>/<Movie Title (Year)>/<Movie Title (Year)>.<ext>
    """
    safe_title = sanitize_filename(movie_title)
    folder_name = f"{safe_title} ({movie_year})" if movie_year else safe_title
    ext = extension if extension.startswith(".") else f".{extension}"
    return Path(library_path) / folder_name / f"{folder_name}{ext}"


def build_plex_episode_path(
    library_path: str,
    show_title: str,
    show_year: Optional[int],
    season: int,
    episode: int,
    episode_title: str,
    extension: str,
) -> Path:
    """
    Build official Plex TV naming path:
    <LibraryPath>/<Show Name (Year)>/Season <SS>/<Show Name (Year)> - S<SS>E<EE> - <Episode Title>.<ext>
    """
    safe_show = sanitize_filename(show_title)
    show_folder_name = f"{safe_show} ({show_year})" if show_year else safe_show

    # Reuse existing show folder if it already exists without year
    base = Path(library_path)
    if show_year and not (base / show_folder_name).exists() and (base / safe_show).exists():
        show_folder_name = safe_show

    season_folder = f"Season {season:02d}"
    ext = extension if extension.startswith(".") else f".{extension}"

    safe_ep = sanitize_filename(episode_title) if episode_title else ""
    if safe_ep:
        filename = f"{show_folder_name} - S{season:02d}E{episode:02d} - {safe_ep}{ext}"
    else:
        filename = f"{show_folder_name} - S{season:02d}E{episode:02d}{ext}"

    return base / show_folder_name / season_folder / filename


def find_primary_video_file(content_path: Path) -> Optional[Path]:
    """Locate the main episode video file from a torrent's content_path (file or directory)."""
    if content_path.is_symlink():
        return None
    if content_path.is_file():
        return content_path if content_path.suffix.lower() in VIDEO_EXTENSIONS else None

    if not content_path.is_dir():
        return None

    candidates: list[Path] = []
    for p in content_path.rglob("*"):
        if p.is_symlink() or not p.is_file():
            continue
        if p.suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        if "sample" in p.stem.lower() and p.stat().st_size < 150 * 1024 * 1024:
            continue
        candidates.append(p)

    if not candidates:
        return None
    # Largest non-sample video file is the episode
    candidates.sort(key=lambda p: p.stat().st_size, reverse=True)
    return candidates[0]


def _transfer_file(src: Path, dst: Path, mode: str) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()

    if mode == "hardlink":
        try:
            os.link(src, dst)
            return
        except OSError:
            # Fallback to copy if cross-device or filesystem disallows hardlink
            shutil.copy2(src, dst)
            return
    elif mode == "move":
        shutil.move(str(src), str(dst))
    else:
        shutil.copy2(src, dst)


def organize_completed_download(
    job: DownloadJob,
    content_path_str: str,
    qb_cfg: QBittorrentSettings,
) -> Path:
    """
    Organize a completed torrent into the Plex TV library folder structure,
    import companion subtitles, and safely back up replaced upgrade files.
    """
    content_path = Path(content_path_str)
    video_file = find_primary_video_file(content_path)
    if video_file is None:
        raise FileNotFoundError(
            f"Nenhum arquivo de vídeo encontrado em '{content_path_str}'"
        )

    if job.media_type == "movie":
        final_path = build_plex_movie_path(
            library_path=job.library_path,
            movie_title=job.show_title,
            movie_year=job.show_year,
            extension=video_file.suffix.lower(),
        )
    else:
        final_path = build_plex_episode_path(
            library_path=job.library_path,
            show_title=job.show_title,
            show_year=job.show_year,
            season=job.season,
            episode=job.episode,
            episode_title=job.episode_title,
            extension=video_file.suffix.lower(),
        )

    # Security: strictly confine final destination inside job.library_path
    lib_root = Path(job.library_path).resolve()
    final_resolved = final_path.resolve()
    try:
        final_resolved.relative_to(lib_root)
    except ValueError:
        raise PermissionError(f"Destino bloqueado por segurança: fora da biblioteca '{job.library_path}'.")

    # Embedded engine (libtorrent / aria2c, seed-time=0) does not seed after completion, so move cleanly
    # and wipe the temporary torrent subfolder along with any BitTorrent boundary-piece .txt/.nfo files!
    effective_mode = "move" if job.engine == "embedded" else qb_cfg.link_mode
    _transfer_file(video_file, final_path, effective_mode)

    # Import matching subtitles if present alongside the video file
    if video_file.parent.exists():
        final_dir_resolved = final_path.parent.resolve()
        for sub in video_file.parent.iterdir():
            if sub.is_symlink() or not sub.is_file() or sub.suffix.lower() not in SUBTITLE_EXTENSIONS:
                continue
            # Preserve sanitized language suffix if present (e.g. .en.srt or .pt.srt)
            raw_tail = sub.stem[len(video_file.stem):] if sub.stem.startswith(video_file.stem) else ""
            sub_stem_tail = re.sub(r"[^A-Za-z0-9._\- ]", "", raw_tail)[:24]
            sub_dest = final_path.with_name(f"{final_path.stem}{sub_stem_tail}{sub.suffix.lower()}")
            try:
                sub_dest.resolve().relative_to(final_dir_resolved)
                _transfer_file(sub, sub_dest, effective_mode)
            except Exception:
                pass

    # Clean up leftover staging subfolder (.txt, .nfo, .jpg, sample, etc.) and stray .torrent files
    if effective_mode == "move" and job.staging_path:
        try:
            staging_root = Path(job.staging_path).resolve()
            # Walk up from video_file.parent to find the immediate child folder under staging_root
            candidate_dir = video_file.parent.resolve()
            if candidate_dir != staging_root:
                rel = candidate_dir.relative_to(staging_root)
                top_torrent_dir = staging_root / rel.parts[0]
                if top_torrent_dir.exists() and top_torrent_dir.is_dir():
                    shutil.rmtree(top_torrent_dir, ignore_errors=True)
            # Remove any stray .torrent metadata files left in staging_root
            if staging_root.exists():
                for tf in staging_root.glob("*.torrent"):
                    try:
                        tf.unlink(missing_ok=True)
                    except Exception:
                        pass
        except Exception:
            pass

    # Handle previous lower-quality file if this was an upgrade or DoVi fix (strictly inside library_path)
    if job.previous_file_path and job.need_type in ("upgrade", "dovi_fix"):
        prev = Path(job.previous_file_path)
        if prev.exists() and not prev.is_symlink() and prev.is_file():
            prev_res = prev.resolve()
            try:
                prev_res.relative_to(lib_root)
                prev_in_lib = prev_res != lib_root
            except ValueError:
                prev_in_lib = False
            if prev_in_lib and prev_res != final_resolved:
                if qb_cfg.backup_replaced_upgrades:
                    backup_dir = lib_root / sanitize_filename(qb_cfg.backup_folder_name)
                    backup_dir.mkdir(parents=True, exist_ok=True)
                    backup_dest = backup_dir / prev.name
                    try:
                        shutil.move(str(prev_res), str(backup_dest))
                    except Exception:
                        pass
                else:
                    try:
                        prev_res.unlink()
                    except Exception:
                        pass

    return final_path
