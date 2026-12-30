from __future__ import annotations

import asyncio
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from backend.config import ConfigStore
from backend.database import Database
from backend.disk_manager import DiskManager
from backend.embedded_downloader import EmbeddedAria2Engine
from backend.libtorrent_engine import LibtorrentEmbeddedEngine, is_libtorrent_available
from backend.models import (
    AnalysisResult,
    CleanupItem,
    DiskInfo,
    DownloadJob,
    EpisodeNeed,
    HDRType,
    TorrentCandidate,
    WatchedShowSummary,
)
from backend.organizer import SUBTITLE_EXTENSIONS, organize_completed_download
from backend.plex_client import PlexClient
from backend.qbittorrent_client import QBittorrentClient, find_qbittorrent_executable
from backend.scorer import rank_candidates
from backend.torznab_client import TorznabClient
from backend.tvmaze_client import TVMazeClient
from backend.vpn_check import check_vpn_status


class VpnRequiredError(RuntimeError):
    """Raised when VPN protection is enabled and no active VPN connection is detected."""

    def __init__(self, message: str = "Nenhuma VPN ativa detectada neste computador."):
        super().__init__(message)
        self.code = "VPN_REQUIRED"

_QB_COMPLETE_STATES = {
    "uploading",
    "stalledup",
    "pausedup",
    "stoppedup",
    "forcedup",
    "queuedup",
    "checkingup",
}

_ACTIVE_PRIORITY_STATUSES = {"queued", "inspecting", "downloading"}


def compute_priority_allocations(active_jobs: list[DownloadJob]) -> list[dict[str, Any]]:
    """
    Pure priority scheduler for concurrent episode downloads:
    - Groups active (non-paused) series jobs by show_title.
    - Orders episodes by explicit `download_priority` (1 = highest, 2 = second, 3 = third),
      then by `(season, episode, created_at)`.
    - Highest active rank (effective rank 1, e.g. Ep 1 while downloading, or Ep 2 once Ep 1 finishes/pauses)
      gets MAXIMUM priority: unlimited bandwidth (`download_limit_bps = 0`), max connections (160),
      queue top (`queue_rank = 1`), and highest file priority (7).
    - Effective rank 2 gets 2nd priority (conservative share so it never starves rank 1).
    - Effective rank 3+ gets 3rd priority (lowest background trickle until earlier episodes finish).
    """
    by_show: dict[str, list[DownloadJob]] = {}
    for job in active_jobs:
        if job.status not in _ACTIVE_PRIORITY_STATUSES or not job.torrent_hash:
            continue
        if job.media_type != "show" and job.download_priority <= 0:
            continue
        show_key = (job.show_title or "").strip().lower()
        by_show.setdefault(show_key, []).append(job)

    allocations: list[dict[str, Any]] = []
    for _, show_jobs in by_show.items():
        # Only throttle/prioritize when there are prioritized jobs or multiple concurrent episodes
        if len(show_jobs) == 1 and show_jobs[0].download_priority <= 0:
            continue
        ordered = sorted(
            show_jobs,
            key=lambda j: (
                j.download_priority if j.download_priority > 0 else 999,
                j.season,
                j.episode,
                j.created_at,
            ),
        )
        lead_speed_mb_s = float(ordered[0].download_speed_mb_s or 0.0)
        for idx, job in enumerate(ordered):
            effective_rank = idx + 1
            if effective_rank == 1:
                limit_bps = 0  # Unlimited — maximum priority
                max_conns = 160
                file_prio = 7
            elif effective_rank == 2:
                # 2nd priority: modest share that never starves Episode 1
                if lead_speed_mb_s >= 0.5:
                    limit_bps = max(512 * 1024, int(lead_speed_mb_s * 0.30 * 1024 * 1024))
                else:
                    limit_bps = 512 * 1024  # 512 KB/s while Ep 1 is connecting/ramping up
                max_conns = 48
                file_prio = 4
            else:
                # 3rd priority (and beyond): lowest background trickle until earlier episodes complete
                if lead_speed_mb_s >= 0.5:
                    limit_bps = max(128 * 1024, int(lead_speed_mb_s * 0.10 * 1024 * 1024))
                else:
                    limit_bps = 128 * 1024  # 128 KB/s
                max_conns = 20
                file_prio = 2

            allocations.append(
                {
                    "job_id": job.id,
                    "engine": job.engine,
                    "gid": job.torrent_hash,
                    "show_title": job.show_title,
                    "season": job.season,
                    "episode": job.episode,
                    "declared_priority": job.download_priority,
                    "queue_rank": effective_rank,
                    "download_limit_bps": limit_bps,
                    "max_connections": max_conns,
                    "file_priority": file_prio,
                }
            )
    return allocations


def compute_buffer_episodes_to_download(
    aired_episodes: list[dict],
    existing_keys: set[tuple[int, int]],
    watched_keys: set[tuple[int, int]],
    active_or_done_keys: set[tuple[int, int]],
    previous_watched_count: int,
    episodes_per_watched: int = 2,
) -> list[dict]:
    """
    Pure planning logic for the smart episode buffer:
    - Each newly watched episode triggers `episodes_per_watched` (default 2) subsequent episodes.
    - Also guarantees at least `episodes_per_watched` unwatched episodes buffered ahead once user starts watching.
    - Automatically rolls over from the end of Season N to Season N+1 Episode 1.
    - Stops cleanly when the final aired season ends.
    """
    if not watched_keys or not aired_episodes:
        return []

    ordered = sorted(aired_episodes, key=lambda e: (int(e["season"]), int(e["episode"])))
    max_watched = max(watched_keys)

    # All aired episodes strictly after the furthest watched episode
    upcoming_aired = [
        e for e in ordered if (int(e["season"]), int(e["episode"])) > max_watched
    ]
    if not upcoming_aired:
        return []  # Final season finished!

    # Count how many unwatched episodes are already available or downloading ahead
    already_ahead = [
        e
        for e in upcoming_aired
        if (int(e["season"]), int(e["episode"])) in existing_keys
        or (int(e["season"]), int(e["episode"])) in active_or_done_keys
    ]
    missing_ahead = [
        e
        for e in upcoming_aired
        if (int(e["season"]), int(e["episode"])) not in existing_keys
        and (int(e["season"]), int(e["episode"])) not in active_or_done_keys
    ]
    if not missing_ahead:
        return []

    newly_watched = max(0, len(watched_keys) - max(0, previous_watched_count))
    desired_from_newly_watched = newly_watched * episodes_per_watched
    desired_to_maintain_min_buffer = max(0, episodes_per_watched - len(already_ahead))

    to_fetch_count = max(desired_from_newly_watched, desired_to_maintain_min_buffer)
    if to_fetch_count <= 0:
        return []

    return missing_ahead[:to_fetch_count]


def safe_delete_media_file(file_path_str: str, allowed_library_paths: list[str]) -> bool:
    """
    Safely delete a watched media file and companion subtitles only if it resides
    strictly inside one of the user's allowed local Plex library folders, is not a symlink,
    and has an allowed media/subtitle extension.
    """
    from backend.organizer import VIDEO_EXTENSIONS

    target = Path(file_path_str)
    if target.is_symlink():
        raise PermissionError(
            f"Exclusão bloqueada por segurança: links simbólicos não são permitidos ('{file_path_str}')."
        )
    if not target.exists():
        return True  # Already gone
    if not target.is_file():
        raise PermissionError(
            f"Exclusão bloqueada por segurança: apenas arquivos individuais podem ser removidos ('{file_path_str}')."
        )
    if target.suffix.lower() not in (VIDEO_EXTENSIONS | SUBTITLE_EXTENSIONS):
        raise PermissionError(
            f"Exclusão bloqueada por segurança: extensão '{target.suffix}' não é mídia de vídeo/legenda."
        )

    resolved_target = target.resolve()
    inside_allowed = False
    for lib in allowed_library_paths:
        try:
            lib_res = Path(lib).resolve()
            if resolved_target == lib_res:
                continue
            resolved_target.relative_to(lib_res)
            inside_allowed = True
            break
        except Exception:
            continue

    if not inside_allowed:
        raise PermissionError(
            f"Exclusão bloqueada por segurança: '{file_path_str}' não está dentro de uma biblioteca local do Plex."
        )

    parent = resolved_target.parent
    stem = resolved_target.stem
    resolved_target.unlink()

    # Clean up companion subtitle files with the same episode/movie stem
    if parent.exists():
        for sub in parent.iterdir():
            if sub.is_file() and sub.suffix.lower() in SUBTITLE_EXTENSIONS and sub.stem.startswith(stem):
                try:
                    sub.unlink()
                except Exception:
                    pass

    # Prune now-empty Season / Show / Movie folders (never deleting the library root!)
    lib_roots = {Path(lib).resolve() for lib in allowed_library_paths}
    cur = parent
    for _ in range(3):
        if cur in lib_roots or not cur.exists():
            break
        try:
            if not any(cur.iterdir()):
                cur.rmdir()
                cur = cur.parent
            else:
                break
        except Exception:
            break
    return True


class CuratorOrchestrator:
    def __init__(self, config_store: ConfigStore, db: Database):
        self.config_store = config_store
        self.db = db
        self.disk_manager = DiskManager(db)
        self.tvmaze = TVMazeClient()
        self.embedded_engine: Any = (
            LibtorrentEmbeddedEngine() if is_libtorrent_available() else EmbeddedAria2Engine()
        )

        # In-memory snapshot of latest Plex scan, analyses & maintenance schedule
        self.last_scan_at: Optional[str] = None
        self.last_maintenance_at: Optional[str] = None
        self.next_maintenance_at: Optional[str] = None
        self.watched_shows: list[WatchedShowSummary] = []
        self.disks: list[DiskInfo] = []
        self.section_types: dict[str, str] = {}  # section_id -> "show" | "movie"
        self.analyses: dict[str, AnalysisResult] = {}
        self._sync_lock = asyncio.Lock()
        self._last_sync_monotonic: float = 0.0

    @staticmethod
    def need_key(show_rating_key: str, season: int, episode: int) -> str:
        return f"{show_rating_key}:{season}:{episode}"

    async def refresh_disks(self) -> list[DiskInfo]:
        import asyncio

        cfg = self.config_store.get()
        plex = PlexClient(cfg.plex)
        locations = await plex.get_libraries(section_types=("show", "movie"))
        self.section_types = {str(l["section_id"]): l.get("section_type", "show") for l in locations}
        self.disks = await asyncio.to_thread(
            self.disk_manager.inspect_library_locations, locations, cfg.disks
        )
        return self.disks

    def _find_section_id_for_type(self, media_type: str) -> tuple[str, str]:
        target_type = "movie" if media_type == "movie" else "show"
        for d in self.disks:
            if self.section_types.get(d.library_section_id) == target_type and d.is_local_allowed:
                return d.library_section_id, d.library_title
        for d in self.disks:
            if d.is_local_allowed:
                return d.library_section_id, d.library_title
        return "1" if target_type == "movie" else "2", "Filmes" if target_type == "movie" else "Programas de TV"

    async def scan_plex_shows(self) -> list[WatchedShowSummary]:
        cfg = self.config_store.get()
        plex = PlexClient(cfg.plex)

        try:
            await self.refresh_disks()
        except Exception as exc:
            self.db.log("warning", "disks", f"Falha ao inspecionar bibliotecas do Plex: {exc}")

        raw_shows = await plex.get_active_shows()
        summaries: list[WatchedShowSummary] = []

        for s in raw_shows:
            rating_key = s["rating_key"]
            try:
                meta, plex_eps = await plex.get_show_metadata_and_episodes(rating_key)
            except Exception as exc:
                self.db.log("warning", "plex", f"Erro ao ler episódios de {s['title']}: {exc}")
                continue

            watched_keys = [k for k, v in plex_eps.items() if v["viewed"] or v["view_offset"] > 0]
            all_keys = sorted(plex_eps.keys())

            if s.get("current_season") and s.get("current_episode"):
                anchor = (int(s["current_season"]), int(s["current_episode"]))
            elif watched_keys:
                anchor = max(watched_keys)
            elif all_keys:
                anchor = all_keys[0]
            else:
                anchor = (1, 1)

            aired_eps = await self.tvmaze.get_aired_episodes(
                title=meta["title"] or s["title"],
                imdb_id=meta.get("imdb_id"),
                tvdb_id=meta.get("tvdb_id"),
            )

            needs: list[EpisodeNeed] = []
            max_ahead = cfg.plex.max_missing_ahead_per_show

            missing_added = 0
            for aep in aired_eps:
                key = (aep["season"], aep["episode"])
                if key < anchor:
                    continue
                if key in plex_eps:
                    continue
                if self.db.has_active_job_for_episode(meta["title"] or s["title"], key[0], key[1]):
                    continue
                needs.append(
                    EpisodeNeed(
                        media_type="show",
                        show_title=meta["title"] or s["title"],
                        show_year=meta.get("year") or s.get("year"),
                        show_rating_key=rating_key,
                        library_section_id=meta.get("library_section_id") or s.get("library_section_id") or "",
                        library_title=meta.get("library_title") or s.get("library_title") or "TV Shows",
                        season=key[0],
                        episode=key[1],
                        episode_title=aep.get("title", ""),
                        air_date=aep.get("air_date"),
                        runtime_minutes=aep.get("runtime_minutes") or meta.get("duration_minutes", 45.0),
                        need_type="missing",
                        reason=f"Episódio já lançado ({aep.get('air_date') or 'exibido'}) e ausente no Plex",
                        imdb_id=meta.get("imdb_id"),
                        tvdb_id=meta.get("tvdb_id"),
                    )
                )
                missing_added += 1
                if missing_added >= max_ahead:
                    break

            upgrades_added = 0
            for key in all_keys:
                if key < anchor:
                    continue
                ep_info = plex_eps[key]
                if ep_info["viewed"] and ep_info["view_offset"] == 0:
                    continue
                qual = ep_info.get("quality")
                if not qual:
                    continue
                if self.db.has_active_job_for_episode(meta["title"] or s["title"], key[0], key[1]):
                    continue

                need_type: Optional[str] = None
                reason = ""

                if cfg.plex.fix_dovi_only_files and qual.hdr_type == HDRType.DOVI_ONLY:
                    need_type = "dovi_fix"
                    reason = "Arquivo atual no Plex é DoVi Only (incompatível com TV Samsung)"
                elif cfg.plex.include_upgrades:
                    if cfg.plex.upgrade_below_2160p and qual.resolution < 2160:
                        need_type = "upgrade"
                        reason = f"Atual: {qual.resolution}p {qual.hdr_type.value} — buscando upgrade para 2160p HDR"
                    elif cfg.plex.upgrade_sdr_to_hdr and qual.hdr_type == HDRType.SDR:
                        need_type = "upgrade"
                        reason = f"Atual: {qual.resolution}p SDR — buscando versão HDR compatível com Samsung"

                if need_type:
                    needs.append(
                        EpisodeNeed(
                            media_type="show",
                            show_title=meta["title"] or s["title"],
                            show_year=meta.get("year") or s.get("year"),
                            show_rating_key=rating_key,
                            library_section_id=meta.get("library_section_id") or s.get("library_section_id") or "",
                            library_title=meta.get("library_title") or s.get("library_title") or "TV Shows",
                            season=key[0],
                            episode=key[1],
                            episode_title=ep_info.get("title", ""),
                            runtime_minutes=qual.duration_minutes or meta.get("duration_minutes", 45.0),
                            need_type=need_type,
                            reason=reason,
                            current_media=qual,
                            imdb_id=meta.get("imdb_id"),
                            tvdb_id=meta.get("tvdb_id"),
                        )
                    )
                    upgrades_added += 1
                    if upgrades_added >= max_ahead:
                        break

            needs.sort(
                key=lambda n: (
                    0 if n.need_type == "missing" else (1 if n.need_type == "dovi_fix" else 2),
                    n.season,
                    n.episode,
                )
            )

            summaries.append(
                WatchedShowSummary(
                    rating_key=rating_key,
                    title=meta["title"] or s["title"],
                    year=meta.get("year") or s.get("year"),
                    library_section_id=meta.get("library_section_id") or s.get("library_section_id") or "",
                    library_title=meta.get("library_title") or s.get("library_title") or "TV Shows",
                    source=s["source"],
                    last_viewed_at=s.get("last_viewed_at"),
                    watched_episodes=len(watched_keys),
                    available_episodes=len(plex_eps),
                    current_season=anchor[0],
                    current_episode=anchor[1],
                    imdb_id=meta.get("imdb_id"),
                    tvdb_id=meta.get("tvdb_id"),
                    needs=needs,
                )
            )

        self.watched_shows = summaries
        self.last_scan_at = datetime.now().isoformat(timespec="seconds")
        total_needs = sum(len(s.needs) for s in summaries)
        self.db.log(
            "info",
            "plex",
            f"Scan concluído: {len(summaries)} série(s) em andamento, {total_needs} episódio(s) faltante(s)/upgrade(s).",
        )
        return summaries

    async def analyze_need(self, need: EpisodeNeed) -> AnalysisResult:
        cfg = self.config_store.get()
        if not self.disks:
            try:
                await self.refresh_disks()
            except Exception:
                pass

        indexer = TorznabClient(cfg.indexer, qb_settings=cfg.qbittorrent)
        key = self.need_key(need.show_rating_key, need.season, need.episode)

        try:
            if need.media_type == "movie":
                raw_candidates = await indexer.search_movie(
                    title=need.show_title,
                    year=need.show_year,
                    imdb_id=need.imdb_id,
                )
            else:
                # Auto-enrich missing IMDb ID / official aliases (e.g. 'House' -> 'House, M.D.') before searching & scoring
                if not need.show_aliases or not need.imdb_id:
                    try:
                        bundle = await self.tvmaze.get_show_bundle(
                            title=need.show_title,
                            year=need.show_year,
                            imdb_id=need.imdb_id,
                            tvdb_id=need.tvdb_id,
                        )
                        if bundle.get("imdb_id") and not need.imdb_id:
                            need.imdb_id = bundle["imdb_id"]
                        if bundle.get("aliases"):
                            for a in bundle["aliases"]:
                                if a not in need.show_aliases:
                                    need.show_aliases.append(a)
                    except Exception:
                        pass

                raw_candidates = await indexer.search_episode(
                    show_title=need.show_title,
                    season=need.season,
                    episode=need.episode,
                    imdb_id=need.imdb_id,
                    tvdb_id=need.tvdb_id,
                    show_year=need.show_year,
                    aliases=need.show_aliases,
                )
        except Exception as exc:
            res = AnalysisResult(need=need, error=f"Erro na busca ({cfg.indexer.provider}): {exc}")
            self.analyses[key] = res
            self.db.log("error", "search", f"{need.show_title}: {exc}")
            return res

        # Prefer candidates that have a direct magnet link or infoHash (no .torrent file download)
        for c in raw_candidates:
            if not c.magnet_url and c.info_hash:
                from backend.qbittorrent_client import build_magnet_from_hash
                c.magnet_url = build_magnet_from_hash(c.info_hash, c.title)
        if cfg.qbittorrent.magnet_only:
            magnet_ready = [c for c in raw_candidates if c.magnet_url or c.info_hash]
            if magnet_ready:
                raw_candidates = magnet_ready

        ranked, recommended = rank_candidates(raw_candidates, need, cfg.quality)
        default_gb = 14.0 if need.media_type == "movie" else 6.0
        required_gb = recommended.size_gb if recommended and recommended.size_gb > 0 else default_gb

        disk_sel = self.disk_manager.select_best_disk(
            disks=self.disks,
            library_section_id=need.library_section_id,
            show_title=need.show_title,
            show_year=need.show_year,
            season=need.season,
            required_gb=required_gb,
            cfg=cfg.disks,
        )

        res = AnalysisResult(
            need=need,
            candidates=ranked,
            recommended=recommended,
            disk_selection=disk_sel,
        )
        self.analyses[key] = res
        return res

    async def get_home_download_options(
        self,
        title: str,
        year: Optional[int],
        media_type: str,
        imdb_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """
        Analyze a movie (or Episode 1 for a series) and return the top 3 compatible ranked
        download options based on the user's Samsung 4K HDR / size / seeders rules.
        """
        cfg = self.config_store.get()
        if not self.disks:
            try:
                await self.refresh_disks()
            except Exception:
                pass
        sec_id, sec_title = self._find_section_id_for_type(media_type)

        if media_type == "movie":
            need = EpisodeNeed(
                media_type="movie",
                show_title=title,
                show_year=year,
                show_rating_key=f"pick-movie-{uuid.uuid4().hex[:6]}",
                library_section_id=sec_id,
                library_title=sec_title,
                season=0,
                episode=0,
                episode_title="",
                runtime_minutes=120.0,
                need_type="movie",
                reason="Escolha de opções de download",
                imdb_id=imdb_id,
            )
            ep_label = None
            initial_eps = 1
        else:
            initial_eps = max(1, cfg.automation.initial_series_episodes)
            bundle = await self.tvmaze.get_show_bundle(title=title, year=year, imdb_id=imdb_id)
            resolved_imdb = bundle.get("imdb_id") or imdb_id
            resolved_aliases = bundle.get("aliases") or []
            aired_eps = bundle.get("episodes") or []
            first_ep = (
                sorted(aired_eps, key=lambda e: (e["season"], e["episode"]))[0]
                if aired_eps
                else {"season": 1, "episode": 1, "title": "Episode 1", "runtime_minutes": 48.0}
            )
            s_num = int(first_ep["season"])
            e_num = int(first_ep["episode"])
            ep_label = f"S{s_num:02d}E{e_num:02d}"
            need = EpisodeNeed(
                media_type="show",
                show_title=title,
                show_year=year,
                show_aliases=list(resolved_aliases),
                show_rating_key=f"pick-show-{uuid.uuid4().hex[:6]}",
                library_section_id=sec_id,
                library_title=sec_title,
                season=s_num,
                episode=e_num,
                episode_title=first_ep.get("title", ""),
                runtime_minutes=float(first_ep.get("runtime_minutes") or 48.0),
                need_type="buffer",
                reason="Escolha de opções de download (Episódio 1)",
                imdb_id=resolved_imdb,
            )

        analysis = await self.analyze_need(need)
        need_key = self.need_key(need.show_rating_key, need.season, need.episode)
        eligible = [c for c in analysis.candidates if c.status != "rejected"]
        top3 = eligible[:3]
        disk = analysis.disk_selection.selected if analysis.disk_selection else None
        return {
            "title": title,
            "year": year,
            "media_type": media_type,
            "need_key": need_key,
            "episode_label": ep_label,
            "initial_episodes": initial_eps,
            "disk": {
                "drive_root": disk.drive_root,
                "volume_label": disk.volume_label,
                "free_gb": disk.free_gb,
            }
            if disk
            else None,
            "options": [c.model_dump() for c in top3],
            "total_eligible": len(eligible),
            "error": analysis.error
            or (
                analysis.disk_selection.reason
                if analysis.disk_selection and not analysis.disk_selection.selected
                else None
            ),
        }

    async def start_from_home(
        self,
        title: str,
        year: Optional[int],
        media_type: str,
        imdb_id: Optional[str] = None,
        allow_without_vpn: bool = False,
        chosen_candidate_id: Optional[str] = None,
        chosen_need_key: Optional[str] = None,
        episode_count: Optional[int] = None,
        episode_offset: int = 0,
        preferred_resolution: Optional[int] = None,
    ) -> dict[str, Any]:
        """
        Launch download directly from a Home/Detail view:
        - Movie: searches best compatible full movie and downloads to best Movie library disk.
        - Series: by default downloads ONLY the 1st episode (priority 1) and returns metadata so
          the UI can ask if the user wants to queue the next 2 episodes (priority 2 & 3).
          When downloading multiple episodes (e.g. Ep 1..3 at once or Ep 2..3 follow-up),
          strict download priority is enforced: Ep 1 (max) > Ep 2 > Ep 3.
        """
        self._assert_vpn_ready(allow_without_vpn=allow_without_vpn)
        cfg = self.config_store.get()
        if not self.disks:
            await self.refresh_disks()

        sec_id, sec_title = self._find_section_id_for_type(media_type)
        started_jobs: list[dict] = []
        failed_items: list[str] = []

        if media_type == "movie":
            chosen_analysis = self.analyses.get(chosen_need_key) if chosen_need_key else None
            if chosen_analysis and chosen_candidate_id:
                need = chosen_analysis.need
                analysis = chosen_analysis
                picked = next(
                    (c for c in analysis.candidates if c.id == chosen_candidate_id and c.status != "rejected"),
                    analysis.recommended,
                )
            else:
                need = EpisodeNeed(
                    media_type="movie",
                    show_title=title,
                    show_year=year,
                    show_rating_key=f"home-movie-{uuid.uuid4().hex[:6]}",
                    library_section_id=sec_id,
                    library_title=sec_title,
                    season=0,
                    episode=0,
                    episode_title="",
                    runtime_minutes=120.0,
                    need_type="movie",
                    reason="Download iniciado pela Home",
                    imdb_id=imdb_id,
                )
                analysis = await self.analyze_need(need)
                picked = analysis.recommended

            if picked and analysis.disk_selection and analysis.disk_selection.selected:
                try:
                    job = await self.start_download(
                        need=need,
                        candidate=picked,
                        disk=analysis.disk_selection.selected,
                        allow_without_vpn=allow_without_vpn,
                    )
                    started_jobs.append(job.model_dump())
                except Exception as exc:
                    failed_items.append(f"{title}: {str(exc) or type(exc).__name__}")
            else:
                reason = (
                    analysis.error
                    or (analysis.disk_selection.reason if analysis.disk_selection and not analysis.disk_selection.selected else None)
                    or "Nenhum torrent compatível (TV Samsung / seeders) encontrado para este filme."
                )
                failed_items.append(f"{title}: {reason}")
            return {
                "media_type": "movie",
                "title": title,
                "started": started_jobs,
                "failed": failed_items,
            }

        # Series: first episode only by default; next 2 episodes optional (with strict priority 1 > 2 > 3)
        initial_window = max(3, cfg.automation.initial_series_episodes)
        safe_offset = max(0, int(episode_offset))
        target_count = max(1, int(episode_count)) if episode_count is not None else 1

        bundle = await self.tvmaze.get_show_bundle(title=title, year=year, imdb_id=imdb_id)
        resolved_imdb = bundle.get("imdb_id") or imdb_id
        resolved_aliases = bundle.get("aliases") or []
        aired_eps = bundle.get("episodes") or []
        pool_size = max(initial_window, safe_offset + target_count)
        if aired_eps:
            initial_pool = sorted(aired_eps, key=lambda e: (e["season"], e["episode"]))[:pool_size]
        else:
            initial_pool = [
                {"season": 1, "episode": i, "title": f"Episode {i}", "runtime_minutes": 48.0}
                for i in range(1, pool_size + 1)
            ]

        selected_eps = initial_pool[safe_offset : safe_offset + target_count]

        series_key = f"title:{title.lower().strip()}"
        self.db.upsert_tracked_series(
            series_key=series_key,
            title=title,
            year=year,
            imdb_id=resolved_imdb,
            library_section_id=sec_id,
            last_watched_count=0,
        )

        # Refresh active download states first so torrents deleted in qBittorrent don't block re-downloading
        try:
            await self.sync_downloads_once()
        except Exception:
            pass

        # Build EpisodeNeed objects along with their explicit priority rank (1 = Ep 1, 2 = Ep 2, 3 = Ep 3)
        needs_with_priority: list[tuple[EpisodeNeed, int]] = []
        for rel_idx, ep in enumerate(selected_eps):
            s_num = int(ep["season"])
            e_num = int(ep["episode"])
            prio_rank = safe_offset + rel_idx + 1
            if self.db.has_active_job_for_episode(title, s_num, e_num):
                failed_items.append(f"S{s_num:02d}E{e_num:02d}: já está em download")
                continue
            needs_with_priority.append(
                (
                    EpisodeNeed(
                        media_type="show",
                        show_title=title,
                        show_year=year,
                        show_aliases=list(resolved_aliases),
                        show_rating_key=series_key,
                        library_section_id=sec_id,
                        library_title=sec_title,
                        season=s_num,
                        episode=e_num,
                        episode_title=ep.get("title", ""),
                        air_date=ep.get("air_date"),
                        runtime_minutes=float(ep.get("runtime_minutes") or 48.0),
                        need_type="buffer",
                        reason=f"Download inicial pela Home (prioridade {prio_rank})",
                        imdb_id=resolved_imdb,
                    ),
                    prio_rank,
                )
            )

        chosen_analysis = self.analyses.get(chosen_need_key) if chosen_need_key else None
        chosen_ep1_cand = (
            next(
                (c for c in chosen_analysis.candidates if c.id == chosen_candidate_id and c.status != "rejected"),
                None,
            )
            if (chosen_analysis and chosen_candidate_id and safe_offset == 0)
            else None
        )
        effective_pref_res = (
            preferred_resolution
            or (chosen_ep1_cand.parsed.resolution if chosen_ep1_cand else None)
        )

        # Avoid re-analyzing Ep 1 if we already have the exact cached analysis from the picker
        async def _analyze_or_reuse(idx_ep: int, need: EpisodeNeed) -> AnalysisResult:
            if idx_ep == 0 and safe_offset == 0 and chosen_analysis is not None:
                if (
                    chosen_ep1_cand is not None
                    or (
                        chosen_analysis.need.season == need.season
                        and chosen_analysis.need.episode == need.episode
                    )
                ):
                    # Ensure disk selection is populated if disks were refreshed since picker opened
                    if (
                        (not chosen_analysis.disk_selection or not chosen_analysis.disk_selection.selected)
                        and self.disks
                    ):
                        req_gb = (
                            chosen_ep1_cand.size_gb
                            if chosen_ep1_cand and chosen_ep1_cand.size_gb > 0
                            else 6.0
                        )
                        chosen_analysis.disk_selection = self.disk_manager.select_best_disk(
                            disks=self.disks,
                            library_section_id=need.library_section_id,
                            show_title=need.show_title,
                            show_year=need.show_year,
                            season=need.season,
                            required_gb=req_gb,
                            cfg=cfg.disks,
                        )
                    return chosen_analysis
            return await self.analyze_need(need)

        analyses = (
            await asyncio.gather(
                *(_analyze_or_reuse(i, pair[0]) for i, pair in enumerate(needs_with_priority))
            )
            if needs_with_priority
            else []
        )

        chosen_resolution_out: Optional[int] = effective_pref_res
        for idx_ep, ((need, prio_rank), analysis) in enumerate(zip(needs_with_priority, analyses)):
            cand_to_use = analysis.recommended
            if idx_ep == 0 and safe_offset == 0 and chosen_ep1_cand is not None:
                cand_to_use = chosen_ep1_cand
            elif effective_pref_res and analysis.candidates:
                same_res = [
                    c
                    for c in analysis.candidates
                    if c.status != "rejected" and c.parsed.resolution == effective_pref_res
                ]
                if same_res:
                    cand_to_use = same_res[0]

            if cand_to_use and analysis.disk_selection and analysis.disk_selection.selected:
                if chosen_resolution_out is None and cand_to_use.parsed.resolution:
                    chosen_resolution_out = cand_to_use.parsed.resolution
                try:
                    job = await self.start_download(
                        need=need,
                        candidate=cand_to_use,
                        disk=analysis.disk_selection.selected,
                        allow_without_vpn=allow_without_vpn,
                        download_priority=prio_rank,
                    )
                    started_jobs.append(job.model_dump())
                except Exception as exc:
                    failed_items.append(
                        f"S{need.season:02d}E{need.episode:02d}: {str(exc) or type(exc).__name__}"
                    )
            else:
                reason = (
                    analysis.error
                    or (
                        analysis.disk_selection.reason
                        if analysis.disk_selection and not analysis.disk_selection.selected
                        else None
                    )
                    or "nenhum torrent compatível encontrado"
                )
                failed_items.append(f"S{need.season:02d}E{need.episode:02d}: {reason}")

        # Enforce queue/bandwidth priority across all active episodes (Ep 1 > Ep 2 > Ep 3)
        if started_jobs:
            await self.apply_active_download_priorities()

        # Determine if there are up to 2 follow-up episodes available to offer when only Ep 1 was started
        next_eps_available: list[dict[str, Any]] = []
        if safe_offset == 0 and target_count == 1 and started_jobs:
            for follow_ep in initial_pool[1:3]:
                fs = int(follow_ep["season"])
                fe = int(follow_ep["episode"])
                if not self.db.has_active_or_completed_job(title, fs, fe, media_type="show"):
                    next_eps_available.append(
                        {
                            "season": fs,
                            "episode": fe,
                            "label": f"S{fs:02d}E{fe:02d}",
                            "title": follow_ep.get("title", ""),
                        }
                    )

        eng_label = "Motor Embutido" if (await self.resolve_download_engine()) == "embedded" else "qBittorrent"
        self.db.log(
            "info",
            "buffer",
            f"Série '{title}': {len(started_jobs)}/{len(selected_eps)} episódio(s) enviado(s) ao {eng_label}.",
        )
        return {
            "media_type": "show",
            "title": title,
            "initial_target": len(selected_eps),
            "episode_offset": safe_offset,
            "episode_count": target_count,
            "started": started_jobs,
            "failed": failed_items,
            "next_episodes_available": next_eps_available,
            "can_offer_next_episodes": bool(next_eps_available),
            "chosen_resolution": chosen_resolution_out,
        }

    async def run_smart_buffer_check(self) -> dict[str, Any]:
        """
        Check all active & tracked shows in Plex:
        - Whenever user finishes an episode, automatically download +2 subsequent aired episodes.
        - Automatically transitions to Season N+1 Episode 1 when current season ends.
        - Stops cleanly when the final aired season ends.
        """
        cfg = self.config_store.get()
        if not cfg.automation.enable_smart_buffer or not cfg.plex.token.strip():
            return {"enabled": False, "downloads_started": 0, "details": []}

        if not self.disks:
            await self.refresh_disks()

        plex = PlexClient(cfg.plex)
        active_shows = await plex.get_active_shows()
        tracked_rows = self.db.list_tracked_series()
        tracked_by_title = {r["title"].lower().strip(): r for r in tracked_rows}

        # Combine active shows with any tracked show that exists in Plex
        shows_to_check: dict[str, dict] = {s["rating_key"]: s for s in active_shows}

        # Also resolve tracked shows added via Home that are now indexed in Plex
        try:
            tv_locs = await plex.get_tv_libraries()
            tv_sec_ids = {str(l["section_id"]) for l in tv_locs}
            for sec_id in tv_sec_ids:
                all_resp = await plex._get_json(f"/library/sections/{sec_id}/all")
                for item in all_resp.get("MediaContainer", {}).get("Metadata", []) or []:
                    t_lower = str(item.get("title") or "").lower().strip()
                    rk = str(item.get("ratingKey") or "")
                    if t_lower in tracked_by_title and rk and rk not in shows_to_check:
                        shows_to_check[rk] = {
                            "rating_key": rk,
                            "title": item.get("title"),
                            "year": item.get("year"),
                            "library_section_id": sec_id,
                            "library_title": "Programas de TV",
                        }
        except Exception:
            pass

        started_total = 0
        details: list[str] = []

        for rk, show_ref in shows_to_check.items():
            try:
                meta, plex_eps = await plex.get_show_metadata_and_episodes(rk)
            except Exception:
                continue

            title = meta["title"] or show_ref.get("title") or ""
            if not title:
                continue

            watched_keys = {k for k, v in plex_eps.items() if v["viewed"]}
            existing_keys = set(plex_eps.keys())

            # Look up prior tracked state (either by Plex rating_key or title key)
            tracked = self.db.get_tracked_series(rk) or tracked_by_title.get(title.lower().strip())
            prev_watched = int(tracked["last_watched_count"]) if tracked else 0

            if not watched_keys:
                # Ensure tracked record exists without downloading beyond initial 3
                self.db.upsert_tracked_series(
                    series_key=rk,
                    title=title,
                    year=meta.get("year"),
                    imdb_id=meta.get("imdb_id"),
                    tvdb_id=meta.get("tvdb_id"),
                    library_section_id=meta.get("library_section_id"),
                    last_watched_count=0,
                )
                continue

            aired_eps = await self.tvmaze.get_aired_episodes(
                title=title,
                imdb_id=meta.get("imdb_id"),
                tvdb_id=meta.get("tvdb_id"),
            )

            # Determine active/completed jobs in DB to avoid re-downloading
            active_or_done: set[tuple[int, int]] = set()
            for ep in aired_eps:
                s_num, e_num = int(ep["season"]), int(ep["episode"])
                if self.db.has_active_or_completed_job(title, s_num, e_num, media_type="show"):
                    active_or_done.add((s_num, e_num))

            to_download = compute_buffer_episodes_to_download(
                aired_episodes=aired_eps,
                existing_keys=existing_keys,
                watched_keys=watched_keys,
                active_or_done_keys=active_or_done,
                previous_watched_count=prev_watched,
                episodes_per_watched=cfg.automation.buffer_episodes_per_watched,
            )

            max_w = max(watched_keys)
            self.db.upsert_tracked_series(
                series_key=rk,
                title=title,
                year=meta.get("year"),
                imdb_id=meta.get("imdb_id"),
                tvdb_id=meta.get("tvdb_id"),
                library_section_id=meta.get("library_section_id"),
                last_watched_count=len(watched_keys),
                last_watched_season=max_w[0],
                last_watched_episode=max_w[1],
            )

            if not to_download:
                continue

            for ep in to_download:
                s_num, e_num = int(ep["season"]), int(ep["episode"])
                need = EpisodeNeed(
                    media_type="show",
                    show_title=title,
                    show_year=meta.get("year"),
                    show_rating_key=rk,
                    library_section_id=meta.get("library_section_id") or show_ref.get("library_section_id") or "",
                    library_title=meta.get("library_title") or "Programas de TV",
                    season=s_num,
                    episode=e_num,
                    episode_title=ep.get("title", ""),
                    air_date=ep.get("air_date"),
                    runtime_minutes=float(ep.get("runtime_minutes") or meta.get("duration_minutes") or 48.0),
                    need_type="buffer",
                    reason=f"Buffer automático (+{cfg.automation.buffer_episodes_per_watched} por episódio assistido)",
                    imdb_id=meta.get("imdb_id"),
                    tvdb_id=meta.get("tvdb_id"),
                )
                analysis = await self.analyze_need(need)
                if (
                    analysis.recommended
                    and analysis.recommended.score >= cfg.quality.min_score_for_auto
                    and analysis.disk_selection
                    and analysis.disk_selection.selected
                ):
                    try:
                        await self.start_download(need, analysis.recommended, analysis.disk_selection.selected)
                        started_total += 1
                        details.append(f"{title} S{s_num:02d}E{e_num:02d} ({analysis.recommended.parsed.resolution}p {analysis.recommended.parsed.hdr_type.value})")
                    except Exception as exc:
                        self.db.log("error", "buffer", f"Erro ao baixar {title} S{s_num:02d}E{e_num:02d}: {exc}")

        if started_total > 0:
            self.db.log(
                "info",
                "buffer",
                f"Buffer automático iniciou {started_total} download(s): {', '.join(details)}",
            )
        return {"enabled": True, "downloads_started": started_total, "details": details}

    async def run_watched_cleanup_check(self) -> dict[str, Any]:
        """
        Inspect movies and TV episodes watched >= `cleanup_after_days` (default 2 days) ago:
        - If a TV series has `auto_delete=True` ("Não perguntar novamente"), deletes automatically.
        - Otherwise (first time for that series or any movie), queues for explicit user confirmation!
        """
        cfg = self.config_store.get()
        if not cfg.automation.enable_watched_cleanup or not cfg.plex.token.strip():
            return {"enabled": False, "auto_deleted": 0, "pending_confirmation": 0}

        if not self.disks:
            await self.refresh_disks()

        allowed_paths = [d.library_path for d in self.disks if d.is_local_allowed]
        plex = PlexClient(cfg.plex)
        candidates = await plex.get_watched_media_older_than(min_days=float(cfg.automation.cleanup_after_days))

        auto_deleted = 0
        newly_pending = 0
        sections_to_refresh: set[tuple[str, str]] = set()

        for c in candidates:
            fpath = c["file_path"]
            if not Path(fpath).exists():
                continue

            existing = self.db.get_cleanup_by_path(fpath)
            if existing and existing.status in ("deleted", "kept"):
                continue

            series_key = c.get("series_key")
            can_auto_delete = (
                c["media_type"] == "episode"
                and series_key is not None
                and self.db.get_series_auto_delete(series_key)
            )

            item_id = existing.id if existing else uuid.uuid4().hex[:10]
            if can_auto_delete:
                try:
                    safe_delete_media_file(fpath, allowed_paths)
                    item = CleanupItem(
                        id=item_id,
                        **c,
                        status="deleted",
                        resolved_at=datetime.now().isoformat(timespec="seconds"),
                    )
                    self.db.upsert_cleanup_item(item)
                    auto_deleted += 1
                    sections_to_refresh.add((c["library_section_id"], str(Path(fpath).parent)))
                    self.db.log(
                        "info",
                        "cleanup",
                        f"Limpeza automática (>{cfg.automation.cleanup_after_days}d): '{c['title']}' deletado ({c['file_size_gb']:.2f} GB liberados).",
                    )
                except Exception as exc:
                    item = CleanupItem(
                        id=item_id,
                        **c,
                        status="error",
                        error_message=str(exc),
                    )
                    self.db.upsert_cleanup_item(item)
            else:
                item = CleanupItem(
                    id=item_id,
                    **c,
                    status="pending",
                )
                self.db.upsert_cleanup_item(item)
                if not existing:
                    newly_pending += 1

        if sections_to_refresh and cfg.automation.auto_trigger_plex_scan:
            for sec_id, folder in sections_to_refresh:
                await plex.trigger_library_refresh(sec_id, folder)

        pending_total = len(self.db.list_cleanup_items(status="pending"))
        return {
            "enabled": True,
            "auto_deleted": auto_deleted,
            "newly_pending": newly_pending,
            "pending_confirmation": pending_total,
        }

    async def resolve_cleanup_item(
        self,
        item_id: str,
        action: str,
        dont_ask_again_for_series: bool = False,
    ) -> dict[str, Any]:
        item = self.db.get_cleanup_item(item_id)
        if not item:
            raise ValueError("Item de limpeza não encontrado.")

        cfg = self.config_store.get()
        if not self.disks:
            try:
                await self.refresh_disks()
            except Exception:
                pass
        allowed_paths = [d.library_path for d in self.disks if d.is_local_allowed]
        plex = PlexClient(cfg.plex)

        deleted_count = 0
        freed_gb = 0.0

        if action == "keep":
            item.status = "kept"
            item.resolved_at = datetime.now().isoformat(timespec="seconds")
            self.db.upsert_cleanup_item(item)
            self.db.log("info", "cleanup", f"Mantido no disco pelo usuário: '{item.title}'.")
            return {"status": "kept", "deleted_count": 0, "freed_gb": 0.0}

        if action != "delete":
            raise ValueError("Ação inválida. Use 'delete' ou 'keep'.")

        # Delete the requested item
        safe_delete_media_file(item.file_path, allowed_paths)
        item.status = "deleted"
        item.error_message = None
        item.resolved_at = datetime.now().isoformat(timespec="seconds")
        self.db.upsert_cleanup_item(item)
        deleted_count += 1
        freed_gb += item.file_size_gb
        if cfg.automation.auto_trigger_plex_scan and item.library_section_id:
            await plex.trigger_library_refresh(item.library_section_id, str(Path(item.file_path).parent))

        # Remember "Don't ask again for this series" and also clean other pending episodes of that series
        if dont_ask_again_for_series and item.media_type == "episode" and item.series_key:
            self.db.set_series_auto_delete(
                item.series_key, item.series_title or item.title, True
            )
            self.db.log(
                "info",
                "cleanup",
                f"Auto-limpeza ativada para a série '{item.series_title}' (não perguntar novamente após {cfg.automation.cleanup_after_days} dias).",
            )
            for other in self.db.list_cleanup_items(status="pending"):
                if other.id != item.id and other.series_key == item.series_key:
                    try:
                        safe_delete_media_file(other.file_path, allowed_paths)
                        other.status = "deleted"
                        other.resolved_at = datetime.now().isoformat(timespec="seconds")
                        self.db.upsert_cleanup_item(other)
                        deleted_count += 1
                        freed_gb += other.file_size_gb
                    except Exception:
                        pass

        self.db.log(
            "info",
            "cleanup",
            f"Deletado(s) {deleted_count} arquivo(s) ({freed_gb:.2f} GB liberados): '{item.title}'.",
        )
        return {
            "status": "deleted",
            "deleted_count": deleted_count,
            "freed_gb": round(freed_gb, 2),
        }

    async def resolve_cleanup_series(
        self,
        series_key: str,
        action: str,
        season: Optional[int] = None,
        dont_ask_again_for_series: bool = False,
    ) -> dict[str, Any]:
        """Resolve all pending cleanup items for a series (or a specific season of that series)."""
        cfg = self.config_store.get()
        if not self.disks:
            try:
                await self.refresh_disks()
            except Exception:
                pass
        allowed_paths = [d.library_path for d in self.disks if d.is_local_allowed]
        plex = PlexClient(cfg.plex)

        pending = [
            i
            for i in self.db.list_cleanup_items(status="pending")
            if i.series_key == series_key and (season is None or i.season == season)
        ]
        if not pending:
            return {"status": action, "deleted_count": 0, "kept_count": 0, "freed_gb": 0.0}

        series_title = pending[0].series_title or series_key
        if action == "keep":
            now = datetime.now().isoformat(timespec="seconds")
            for item in pending:
                item.status = "kept"
                item.resolved_at = now
                self.db.upsert_cleanup_item(item)
            self.db.log("info", "cleanup", f"Mantidos {len(pending)} episódio(s) de '{series_title}'.")
            return {"status": "kept", "deleted_count": 0, "kept_count": len(pending), "freed_gb": 0.0}

        if action != "delete":
            raise ValueError("Ação inválida. Use 'delete' ou 'keep'.")

        deleted_count = 0
        freed_gb = 0.0
        sections: set[str] = set()
        now = datetime.now().isoformat(timespec="seconds")

        for item in pending:
            safe_delete_media_file(item.file_path, allowed_paths)
            item.status = "deleted"
            item.error_message = None
            item.resolved_at = now
            self.db.upsert_cleanup_item(item)
            deleted_count += 1
            freed_gb += item.file_size_gb
            if item.library_section_id:
                sections.add(item.library_section_id)

        if dont_ask_again_for_series:
            self.db.set_series_auto_delete(series_key, series_title, True)

        if cfg.automation.auto_trigger_plex_scan:
            for sec_id in sections:
                await plex.trigger_library_refresh(sec_id)

        self.db.log(
            "info",
            "cleanup",
            f"Exclusão em lote em '{series_title}': {deleted_count} episódio(s) deletado(s) ({freed_gb:.2f} GB liberados).",
        )
        return {
            "status": "deleted",
            "deleted_count": deleted_count,
            "kept_count": 0,
            "freed_gb": round(freed_gb, 2),
        }

    async def delete_library_media(
        self,
        media_type: str,
        rating_key: str,
        season: Optional[int] = None,
        fallback_paths: Optional[list[str]] = None,
        fallback_title: Optional[str] = None,
        fallback_section_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """
        Safely delete an entire Movie, an entire TV Series, a full TV Season,
        or a single Episode from local Plex library disks, then refresh Plex.
        Gracefully handles stale Plex rating_keys (HTTP 404) using verified local paths.
        """
        if media_type not in ("movie", "show", "season", "episode"):
            raise ValueError("Tipo inválido. Use 'movie', 'show', 'season' ou 'episode'.")

        cfg = self.config_store.get()
        if not self.disks:
            await self.refresh_disks()
        allowed_paths = [d.library_path for d in self.disks if d.is_local_allowed]

        plex = PlexClient(cfg.plex)
        sec_id = fallback_section_id or ""
        title = fallback_title or "Item"
        files: list[dict] = []

        try:
            sec_id, title, files = await plex.get_media_files_for_deletion(
                media_type=media_type, rating_key=rating_key, season=season
            )
        except Exception as exc:
            # Handle stale Plex metadata 404 gracefully using fallback paths from inventory
            if "404" in str(exc) or "não encontrado" in str(exc).lower():
                for fp in fallback_paths or []:
                    p = Path(fp)
                    sz = round(p.stat().st_size / (1024 ** 3), 2) if p.exists() else 0.0
                    files.append({"path": fp, "size_gb": sz})
            else:
                raise

        if not files:
            # Already gone from Plex and no local files left -> refresh Plex cleanly
            if cfg.automation.auto_trigger_plex_scan and sec_id:
                await plex.trigger_library_refresh(sec_id)
            return {
                "title": title,
                "deleted_count": 0,
                "freed_gb": 0.0,
                "already_removed": True,
                "errors": [],
            }

        deleted_count = 0
        freed_gb = 0.0
        errors: list[str] = []
        now = datetime.now().isoformat(timespec="seconds")

        for f in files:
            fpath = f["path"]
            existed = Path(fpath).exists()
            try:
                safe_delete_media_file(fpath, allowed_paths)
                if existed:
                    deleted_count += 1
                    freed_gb += float(f.get("size_gb") or 0.0)
                existing_q = self.db.get_cleanup_by_path(fpath)
                if existing_q and existing_q.status == "pending":
                    existing_q.status = "deleted"
                    existing_q.resolved_at = now
                    self.db.upsert_cleanup_item(existing_q)
            except Exception as exc:
                errors.append(f"{Path(fpath).name}: {exc}")

        if cfg.automation.auto_trigger_plex_scan and sec_id:
            await plex.trigger_library_refresh(sec_id)

        self.db.log(
            "info",
            "cleanup",
            f"Exclusão manual de '{title}': {deleted_count} arquivo(s) removido(s) ({freed_gb:.2f} GB liberados).",
        )
        return {
            "title": title,
            "deleted_count": deleted_count,
            "freed_gb": round(freed_gb, 2),
            "already_removed": deleted_count == 0 and not errors,
            "errors": errors,
        }

    async def run_maintenance_cycle(self) -> dict[str, Any]:
        """Full 2x/day + post-startup maintenance cycle: Smart Buffer + 2-Day Watched Cleanup."""
        self.last_maintenance_at = datetime.now().isoformat(timespec="seconds")
        buffer_res = await self.run_smart_buffer_check()
        cleanup_res = await self.run_watched_cleanup_check()
        self.db.log(
            "info",
            "maintenance",
            f"Ciclo periódico concluído: {buffer_res.get('downloads_started', 0)} ep(s) no buffer · "
            f"{cleanup_res.get('auto_deleted', 0)} auto-deletado(s) · "
            f"{cleanup_res.get('pending_confirmation', 0)} aguardando confirmação de limpeza.",
        )
        return {
            "ran_at": self.last_maintenance_at,
            "buffer": buffer_res,
            "cleanup": cleanup_res,
        }

    async def analyze_all_needs(self, auto_download: bool = False) -> list[AnalysisResult]:
        cfg = self.config_store.get()
        if not self.watched_shows:
            await self.scan_plex_shows()

        results: list[AnalysisResult] = []
        for show in self.watched_shows:
            for need in show.needs:
                if self.db.has_active_job_for_episode(need.show_title, need.season, need.episode):
                    continue
                res = await self.analyze_need(need)
                results.append(res)
                if (
                    auto_download
                    and res.recommended
                    and res.recommended.score >= cfg.quality.min_score_for_auto
                    and res.disk_selection
                    and res.disk_selection.selected
                ):
                    try:
                        await self.start_download(
                            need=need,
                            candidate=res.recommended,
                            disk=res.disk_selection.selected,
                        )
                    except Exception as exc:
                        self.db.log("error", "download", f"Falha no download automático: {exc}")
        return results

    async def resolve_download_engine(self) -> str:
        """Choose 'embedded' (invisible aria2c) or 'qbittorrent' based on config & host availability."""
        cfg = self.config_store.get()
        mode = cfg.qbittorrent.engine
        if mode == "embedded":
            return "embedded"
        if mode == "qbittorrent":
            return "qbittorrent"
        # 'auto': ALWAYS prefer our zero-config in-process libtorrent engine (no qBittorrent WebUI setup needed,
        # no unexpected qBittorrent window popup, and socket-level VPN binding!).
        # Only fall back to qBittorrent in 'auto' mode if libtorrent is unavailable AND qB WebUI is already reachable.
        if getattr(self.embedded_engine, "engine_backend", "") == "libtorrent":
            return "embedded"
        qb = QBittorrentClient(cfg.qbittorrent)
        if await qb.is_reachable():
            return "qbittorrent"
        return "embedded"

    def _assert_vpn_ready(self, allow_without_vpn: bool = False) -> dict[str, Any]:
        """Check VPN requirement before launching or resuming a download."""
        cfg = self.config_store.get()
        vpn = check_vpn_status(force_refresh=True)
        if cfg.qbittorrent.require_vpn and not allow_without_vpn and not vpn.get("connected"):
            raise VpnRequiredError(
                "Nenhuma VPN ativa detectada neste computador. Conecte sua VPN ou confirme para baixar mesmo assim."
            )
        return vpn

    async def apply_active_download_priorities(self) -> list[dict[str, Any]]:
        """Recompute and apply episode download priorities (Ep 1 > Ep 2 > Ep 3) to active engines."""
        active = self.db.list_active_jobs()
        allocations = compute_priority_allocations(active)
        if not allocations:
            return []

        embedded_allocs = [a for a in allocations if a["engine"] == "embedded"]
        qb_allocs = [a for a in allocations if a["engine"] == "qbittorrent"]

        if embedded_allocs and hasattr(self.embedded_engine, "apply_priority_allocations"):
            try:
                await self.embedded_engine.apply_priority_allocations(embedded_allocs)
            except Exception:
                pass
        if qb_allocs:
            try:
                qb = QBittorrentClient(self.config_store.get().qbittorrent)
                await qb.apply_priority_allocations(qb_allocs)
            except Exception:
                pass
        return allocations

    async def start_download(
        self,
        need: EpisodeNeed,
        candidate: TorrentCandidate,
        disk: DiskInfo,
        allow_without_vpn: bool = False,
        download_priority: int = 0,
    ) -> DownloadJob:
        cfg = self.config_store.get()
        vpn = self._assert_vpn_ready(allow_without_vpn=allow_without_vpn)

        if not disk.is_local_allowed:
            raise ValueError(
                f"Operação bloqueada por segurança: disco '{disk.drive_root}' não é um disco local permitido ({disk.block_reason})."
            )
        if not candidate.parsed.samsung_compatible and cfg.quality.block_dovi_only:
            raise ValueError(
                "Download bloqueado: arquivo exclusivamente Dolby Vision (incompatível com TV Samsung)."
            )

        job_id = uuid.uuid4().hex[:10]
        staging_dir = Path(disk.library_path) / cfg.qbittorrent.staging_folder_name
        staging_dir.mkdir(parents=True, exist_ok=True)

        engine = await self.resolve_download_engine()
        tag = f"plex-curator-{job_id}"

        if engine == "embedded":
            effective_require_vpn = bool(cfg.qbittorrent.require_vpn and not allow_without_vpn)
            self.embedded_engine.apply_vpn_binding(
                vpn_ipv4=vpn.get("active_ipv4"),
                require_vpn=effective_require_vpn,
            )
            add_kwargs: dict[str, Any] = {
                "magnet_url": candidate.magnet_url,
                "info_hash": candidate.info_hash,
                "title": candidate.title,
                "save_path": str(staging_dir),
                "media_type": need.media_type,
                "season": need.season if need.media_type == "show" else None,
                "episode": need.episode if need.media_type == "show" else None,
                "video_only_filter": cfg.qbittorrent.video_only_filter,
                "metadata_wait_seconds": 1.5,
            }
            if getattr(self.embedded_engine, "engine_backend", "") == "libtorrent":
                add_kwargs["vpn_ipv4"] = vpn.get("active_ipv4")
                add_kwargs["require_vpn"] = effective_require_vpn
            add_res = await self.embedded_engine.add_magnet_video_only(**add_kwargs)
            torrent_ref = add_res.get("gid")
        else:
            qb = QBittorrentClient(cfg.qbittorrent)
            add_res = await qb.add_torrent(
                save_path=str(staging_dir),
                tag=tag,
                title=candidate.title,
                magnet_url=candidate.magnet_url,
                download_url=candidate.download_url,
                info_hash=candidate.info_hash,
                media_type=need.media_type,
                season=need.season if need.media_type == "show" else None,
                episode=need.episode if need.media_type == "show" else None,
                indexer_cfg=cfg.indexer,
            )
            torrent_ref = add_res.get("torrent_hash") or candidate.info_hash

        files_filtered = bool(add_res.get("files_filtered", False))
        selected_video = add_res.get("selected_video_name")
        skipped_count = int(add_res.get("skipped_files_count") or 0)

        job = DownloadJob(
            id=job_id,
            engine=engine,
            media_type=need.media_type,
            show_title=need.show_title,
            show_year=need.show_year,
            library_section_id=need.library_section_id,
            library_path=disk.library_path,
            season=need.season,
            episode=need.episode,
            episode_title=need.episode_title,
            need_type=need.need_type,
            previous_file_path=need.current_media.file_path if need.current_media else None,
            torrent_title=candidate.title,
            torrent_hash=torrent_ref,
            download_url=None if cfg.qbittorrent.magnet_only else candidate.download_url,
            magnet_url=add_res.get("magnet_url") or candidate.magnet_url,
            staging_path=str(staging_dir),
            size_gb=candidate.size_gb,
            score=candidate.score,
            hdr_type=candidate.parsed.hdr_type.value,
            resolution=candidate.parsed.resolution,
            files_filtered=files_filtered,
            selected_video_name=selected_video,
            skipped_files_count=skipped_count,
            status="downloading" if files_filtered else "inspecting",
            download_priority=max(0, int(download_priority)),
            vpn_bypass_allowed=allow_without_vpn,
        )
        self.db.upsert_job(job)
        label = (
            f"{need.show_title} ({need.show_year or ''})"
            if need.media_type == "movie"
            else f"{need.show_title} S{need.season:02d}E{need.episode:02d}"
        )
        eng_label = "Motor Embutido" if engine == "embedded" else "qBittorrent"
        filter_msg = (
            f" · Somente vídeo selecionado ({skipped_count} arquivo(s) extra(s) ignorado(s))"
            if files_filtered
            else " · Aguardando metadados do magnet para filtrar somente o vídeo"
        )
        self.db.log(
            "info",
            "download",
            f"Magnet enviado ao {eng_label}: {label} "
            f"[{candidate.parsed.resolution}p {candidate.parsed.hdr_type.value}, score {candidate.score}] "
            f"→ Disco {disk.drive_root} ({disk.media_type}, {disk.free_gb:.1f} GB livres){filter_msg}",
        )
        return job

    async def download_episode_directly(
        self,
        need: EpisodeNeed,
        allow_without_vpn: bool = False,
        download_priority: int = 0,
    ) -> dict[str, Any]:
        """Analyze an episode (or movie) and immediately start downloading the best magnet (video-only)."""
        self._assert_vpn_ready(allow_without_vpn=allow_without_vpn)
        analysis = await self.analyze_need(need)
        if not analysis.recommended:
            raise ValueError(
                analysis.error
                or "Nenhum link magnético compatível (regras Samsung HDR / tamanho / seeders) encontrado."
            )
        if not analysis.disk_selection or not analysis.disk_selection.selected:
            raise ValueError(
                (analysis.disk_selection.reason if analysis.disk_selection else None)
                or "Nenhum disco local disponível."
            )
        job = await self.start_download(
            need=need,
            candidate=analysis.recommended,
            disk=analysis.disk_selection.selected,
            allow_without_vpn=allow_without_vpn,
            download_priority=download_priority,
        )
        return {"job": job.model_dump(), "analysis": analysis.model_dump()}

    async def download_next_for_show(
        self,
        show_rating_key: str,
        max_episodes: int = 3,
        allow_without_vpn: bool = False,
    ) -> dict[str, Any]:
        """For a partially downloaded show in Plex, download its next missing episodes automatically."""
        self._assert_vpn_ready(allow_without_vpn=allow_without_vpn)
        if not self.watched_shows:
            await self.scan_plex_shows()
        show = next((s for s in self.watched_shows if s.rating_key == show_rating_key), None)
        if not show:
            raise ValueError("Série não encontrada no scan atual. Clique em 'Escanear Plex' primeiro.")

        missing_needs = [n for n in show.needs if n.need_type == "missing"][:max_episodes]
        target_needs = missing_needs if missing_needs else show.needs[:max_episodes]
        if not target_needs:
            return {"title": show.title, "started": [], "failed": ["Nenhum episódio faltante encontrado."]}

        started: list[dict] = []
        failed: list[str] = []
        for idx, need in enumerate(target_needs):
            if self.db.has_active_job_for_episode(need.show_title, need.season, need.episode):
                continue
            try:
                res = await self.download_episode_directly(
                    need,
                    allow_without_vpn=allow_without_vpn,
                    download_priority=idx + 1,
                )
                started.append(res["job"])
            except Exception as exc:
                failed.append(f"S{need.season:02d}E{need.episode:02d}: {exc}")

        if started:
            await self.apply_active_download_priorities()

        return {"title": show.title, "started": started, "failed": failed}

    async def _requeue_interrupted_embedded_job(self, job: DownloadJob) -> bool:
        """
        Resume an interrupted embedded aria2c download after a PC shutdown/crash when
        aria2.session no longer has its GID. Re-submits the magnet into the exact same
        staging folder with --continue=true & --check-integrity=true so aria2c hash-checks
        the partial file on disk and resumes from the saved progress.
        """
        if not job.magnet_url or not job.staging_path:
            return False
        cfg = self.config_store.get()
        Path(job.staging_path).mkdir(parents=True, exist_ok=True)
        add_res = await self.embedded_engine.add_magnet_video_only(
            magnet_url=job.magnet_url,
            info_hash=None,
            title=job.torrent_title,
            save_path=job.staging_path,
            media_type=job.media_type,
            season=job.season if job.media_type == "show" else None,
            episode=job.episode if job.media_type == "show" else None,
            video_only_filter=cfg.qbittorrent.video_only_filter,
            metadata_wait_seconds=4.0,
        )
        job.torrent_hash = add_res.get("gid")
        job.files_filtered = bool(add_res.get("files_filtered", False))
        if add_res.get("selected_video_name"):
            job.selected_video_name = add_res.get("selected_video_name")
        job.status = "downloading" if job.files_filtered else "inspecting"
        job.error_message = None
        self.db.upsert_job(job)
        self.db.log(
            "info",
            "download",
            f"Download retomado automaticamente após reinício: {job.show_title} ({job.progress:.1f}%).",
        )
        return True

    async def pause_job(self, job_id: str) -> DownloadJob:
        """Manually pause an active download (kept paused until the user clicks Continue)."""
        job = self.db.get_job(job_id)
        if not job:
            raise ValueError("Download não encontrado.")
        if job.status in ("completed", "cancelled", "failed", "organizing"):
            raise ValueError("Este download não pode mais ser pausado.")
        cfg = self.config_store.get()
        if job.engine == "embedded" and job.torrent_hash:
            try:
                await self.embedded_engine.pause_download(job.torrent_hash)
            except Exception:
                pass
        elif job.engine == "qbittorrent" and job.torrent_hash:
            try:
                qb = QBittorrentClient(cfg.qbittorrent)
                await qb.pause_torrent(job.torrent_hash)
            except Exception:
                pass
        job.status = "paused"
        job.download_speed_mb_s = 0.0
        job.eta_seconds = None
        job.error_message = None
        self.db.upsert_job(job)
        self.db.log("info", "download", f"Download pausado pelo usuário: {job.show_title}")
        await self.apply_active_download_priorities()
        return job

    async def resume_job(self, job_id: str, allow_without_vpn: bool = False) -> DownloadJob:
        """Resume a manually paused or VPN-paused download (checking VPN protection first)."""
        job = self.db.get_job(job_id)
        if not job:
            raise ValueError("Download não encontrado.")
        vpn = self._assert_vpn_ready(allow_without_vpn=allow_without_vpn)
        if allow_without_vpn:
            job.vpn_bypass_allowed = True
        cfg = self.config_store.get()
        if job.engine == "embedded":
            effective_require_vpn = bool(cfg.qbittorrent.require_vpn and not job.vpn_bypass_allowed)
            if getattr(self.embedded_engine, "engine_backend", "") == "libtorrent":
                await self.embedded_engine.ensure_running(
                    start_paused=False,
                    vpn_ipv4=vpn.get("active_ipv4"),
                    require_vpn=effective_require_vpn,
                )
            else:
                await self.embedded_engine.ensure_running(start_paused=False)
            self.embedded_engine.apply_vpn_binding(
                vpn_ipv4=vpn.get("active_ipv4"),
                require_vpn=effective_require_vpn,
            )
            gid = str(job.torrent_hash or "")
            st = await self.embedded_engine.get_download_status(gid.replace("meta:", "", 1)) if gid else {"status": "not_found"}
            if st["status"] == "not_found":
                ok = await self._requeue_interrupted_embedded_job(job)
                if not ok:
                    raise ValueError("Não foi possível retomar: link magnético ausente.")
            else:
                await self.embedded_engine.unpause_download(gid)
                job.status = "inspecting" if gid.startswith("meta:") else "downloading"
                job.error_message = None
                self.db.upsert_job(job)
        else:
            if job.torrent_hash:
                qb = QBittorrentClient(cfg.qbittorrent)
                await qb.resume_torrent(job.torrent_hash)
            job.status = "downloading"
            job.error_message = None
            self.db.upsert_job(job)
        self.db.log("info", "download", f"Download retomado: {job.show_title}")
        await self.apply_active_download_priorities()
        return job

    async def sync_downloads_once(self, force: bool = False) -> list[DownloadJob]:
        """Poll embedded aria2c / qBittorrent for active jobs and auto-organize completed items into Plex."""
        active = self.db.list_active_jobs()
        if not active:
            return []

        async with self._sync_lock:
            now_mono = time.monotonic()
            if not force and (now_mono - self._last_sync_monotonic) < 0.9:
                return self.db.list_active_jobs()
            self._last_sync_monotonic = now_mono
            return await self._sync_downloads_unlocked()

    async def _sync_downloads_unlocked(self) -> list[DownloadJob]:
        active = self.db.list_active_jobs()
        if not active:
            return []

        cfg = self.config_store.get()
        qb = QBittorrentClient(cfg.qbittorrent)
        plex = PlexClient(cfg.plex)
        vpn = check_vpn_status()
        vpn_connected = bool(vpn.get("connected"))
        require_vpn = bool(cfg.qbittorrent.require_vpn)
        has_bypassed_embedded = any(j.engine == "embedded" and j.vpn_bypass_allowed for j in active)
        self.embedded_engine.apply_vpn_binding(
            vpn_ipv4=vpn.get("active_ipv4"),
            require_vpn=bool(require_vpn and not has_bypassed_embedded),
        )
        updated: list[DownloadJob] = []

        for job in active:
            try:
                # Respect manual user pause: keep paused in the engine and never auto-resume!
                if job.status == "paused":
                    if job.engine == "embedded" and job.torrent_hash:
                        try:
                            st_p = await self.embedded_engine.get_download_status(
                                str(job.torrent_hash).replace("meta:", "", 1)
                            )
                            if st_p.get("status") == "active":
                                await self.embedded_engine.pause_download(job.torrent_hash)
                        except Exception:
                            pass
                    if job.download_speed_mb_s != 0.0 or job.eta_seconds is not None:
                        job.download_speed_mb_s = 0.0
                        job.eta_seconds = None
                        self.db.upsert_job(job)
                    updated.append(job)
                    continue

                # VPN protection guard: pause active downloads if VPN drops; auto-resume when VPN returns!
                needs_vpn_pause = (
                    require_vpn
                    and not vpn_connected
                    and not job.vpn_bypass_allowed
                    and job.status in ("queued", "inspecting", "downloading", "paused_vpn")
                )
                if needs_vpn_pause:
                    if job.status != "paused_vpn":
                        if job.engine == "embedded" and job.torrent_hash:
                            await self.embedded_engine.pause_download(job.torrent_hash)
                        elif job.engine == "qbittorrent" and job.torrent_hash:
                            try:
                                await qb.pause_torrent(job.torrent_hash)
                            except Exception:
                                pass
                        job.status = "paused_vpn"
                        job.download_speed_mb_s = 0.0
                        job.eta_seconds = None
                        job.error_message = "Pausado: VPN desconectada — retomará automaticamente quando a VPN conectar."
                        self.db.upsert_job(job)
                        self.db.log("warning", "vpn", f"Download pausado por falta de VPN: {job.show_title}")
                    updated.append(job)
                    continue

                # If job was paused waiting for VPN and VPN is now connected (or requirement disabled), resume it!
                if job.status == "paused_vpn":
                    if job.engine == "embedded" and job.torrent_hash:
                        await self.embedded_engine.ensure_running(start_paused=False)
                        await self.embedded_engine.unpause_download(job.torrent_hash)
                        job.status = "inspecting" if str(job.torrent_hash).startswith("meta:") else "downloading"
                    elif job.engine == "qbittorrent" and job.torrent_hash:
                        try:
                            await qb.resume_torrent(job.torrent_hash)
                        except Exception:
                            pass
                        job.status = "downloading"
                    job.error_message = None
                    self.db.upsert_job(job)
                    self.db.log("info", "vpn", f"VPN detectada — retomando download: {job.show_title}")

                if job.engine == "embedded":
                    gid = str(job.torrent_hash or "")
                    if not gid:
                        if await self._requeue_interrupted_embedded_job(job):
                            updated.append(job)
                        continue
                    if gid.startswith("meta:"):
                        try:
                            handoff = await self.embedded_engine.try_finish_metadata_handoff(
                                meta_gid=gid.replace("meta:", "", 1),
                                save_path=job.staging_path,
                                media_type=job.media_type,
                                season=job.season if job.media_type == "show" else None,
                                episode=job.episode if job.media_type == "show" else None,
                            )
                        except ValueError as sec_exc:
                            # Security block (e.g. fake/malicious torrent with zero valid video files)
                            job.status = "failed"
                            job.download_speed_mb_s = 0.0
                            job.eta_seconds = None
                            job.error_message = str(sec_exc)
                            self.db.upsert_job(job)
                            self.db.log("error", "security", f"{job.show_title}: {sec_exc}")
                            updated.append(job)
                            continue
                        if handoff.get("busy"):
                            updated.append(job)
                            continue
                        if handoff.get("not_found"):
                            # Auto-recover interrupted metadata fetch after PC reboot!
                            if await self._requeue_interrupted_embedded_job(job):
                                updated.append(job)
                                continue
                            job.status = "cancelled"
                            job.error_message = "Metadados do magnet expiraram no motor embutido"
                            self.db.upsert_job(job)
                            updated.append(job)
                            continue
                        if handoff.get("ready"):
                            job.torrent_hash = handoff["gid"]
                            job.files_filtered = True
                            job.selected_video_name = handoff.get("selected_video_name")
                            job.skipped_files_count = int(handoff.get("skipped_files_count") or 0)
                            job.status = "downloading"
                            self.db.upsert_job(job)
                        else:
                            job.status = "inspecting"
                            job.peers = int(handoff.get("connections") or 0)
                            job.seeders = int(handoff.get("seeders") or 0)
                            self.db.upsert_job(job)
                        updated.append(job)
                        continue

                    st = await self.embedded_engine.get_download_status(gid)
                    if st["status"] == "busy":
                        updated.append(job)
                        continue
                    if st["status"] == "not_found":
                        # Auto-recover interrupted download after PC shutdown/crash using --continue=true!
                        if await self._requeue_interrupted_embedded_job(job):
                            updated.append(job)
                            continue
                        job.status = "cancelled"
                        job.error_message = "Download não encontrado no motor embutido"
                        self.db.upsert_job(job)
                        updated.append(job)
                        continue
                    if st["status"] == "paused":
                        # Unpause downloads restored paused on boot now that VPN is confirmed OK
                        await self.embedded_engine.unpause_download(gid)
                    job.progress = st["progress"]
                    job.download_speed_mb_s = st["dlspeed_mb_s"]
                    job.eta_seconds = st["eta_seconds"]
                    job.peers = int(st.get("connections") or 0)
                    job.seeders = int(st.get("seeders") or 0)
                    if st["status"] == "error":
                        job.status = "failed"
                        job.error_message = st.get("error_message") or "Erro no download embutido."
                        self.db.upsert_job(job)
                    elif st["status"] == "complete" or job.progress >= 99.9:
                        job.status = "organizing"
                        job.progress = 100.0
                        self.db.upsert_job(job)
                        try:
                            # Release libtorrent file handle BEFORE moving on Windows (prevents WinError 32!)
                            if getattr(self.embedded_engine, "engine_backend", "") == "libtorrent":
                                await self.embedded_engine.remove_download_result(gid)
                            final_path = organize_completed_download(
                                job, st["content_path"] or job.staging_path, cfg.qbittorrent
                            )
                            job.final_path = str(final_path)
                            job.status = "completed"
                            job.error_message = None
                            self.db.upsert_job(job)
                            # Remove finished GID from aria2c so it never recreates a 0-byte ghost file in staging
                            if getattr(self.embedded_engine, "engine_backend", "") != "libtorrent":
                                await self.embedded_engine.remove_download_result(gid)
                            self.db.log("info", "organizer", f"Organizado no Plex: {final_path}")
                            if cfg.automation.auto_trigger_plex_scan and cfg.plex.token:
                                await plex.trigger_library_refresh(job.library_section_id, str(final_path.parent))
                        except Exception as org_exc:
                            job.status = "failed"
                            job.error_message = f"Erro ao organizar arquivo: {org_exc}"
                            self.db.upsert_job(job)
                    else:
                        job.status = "downloading"
                        self.db.upsert_job(job)
                    updated.append(job)
                    continue

                tag = f"plex-curator-{job.id}"
                torrents = await qb.get_torrents_by_tag(tag)
                t = torrents[0] if torrents else None
                if not t and job.torrent_hash:
                    t = await qb.get_torrent_by_hash(job.torrent_hash)
                if not t:
                    # If the torrent was removed manually from qBittorrent (>45s after creation), mark cancelled so it never blocks retries!
                    try:
                        age_sec = (datetime.now() - datetime.fromisoformat(job.created_at)).total_seconds()
                    except Exception:
                        age_sec = 999
                    if age_sec > 45:
                        job.status = "cancelled"
                        job.error_message = "Removido manualmente do qBittorrent"
                        self.db.upsert_job(job)
                        self.db.log(
                            "info",
                            "monitor",
                            f"Download cancelado automaticamente (não encontrado no qBittorrent): {job.show_title} S{job.season:02d}E{job.episode:02d}",
                        )
                    continue

                job.torrent_hash = t.get("hash") or job.torrent_hash
                state = str(t.get("state") or "").lower()

                # If magnet metadata arrived asynchronously, filter out junk files and start download now!
                if cfg.qbittorrent.video_only_filter and not job.files_filtered and job.torrent_hash:
                    flt = await qb.filter_and_start_torrent(
                        torrent_hash=job.torrent_hash,
                        media_type=job.media_type,
                        season=job.season if job.media_type == "show" else None,
                        episode=job.episode if job.media_type == "show" else None,
                    )
                    if flt.get("ready"):
                        job.files_filtered = True
                        kept = flt.get("kept_names") or []
                        skipped = flt.get("skipped_names") or []
                        job.selected_video_name = kept[0] if kept else None
                        job.skipped_files_count = len(skipped)
                        job.status = "downloading"
                        self.db.upsert_job(job)
                        self.db.log(
                            "info",
                            "filter",
                            f"Arquivos do magnet filtrados ({job.show_title}): mantendo apenas '{job.selected_video_name}' "
                            f"e ignorando {len(skipped)} arquivo(s) desnecessário(s).",
                        )
                    else:
                        job.status = "inspecting"
                        self.db.upsert_job(job)
                        updated.append(job)
                        continue

                progress = float(t.get("progress") or 0.0)
                job.progress = round(progress * 100.0, 1)
                job.download_speed_mb_s = round(float(t.get("dlspeed") or 0) / (1024 * 1024), 2)
                eta = int(t.get("eta") or 0)
                job.eta_seconds = eta if 0 <= eta < 8640000 else None
                qb_seeds = int(t.get("num_seeds") or 0)
                qb_leechs = int(t.get("num_leechs") or 0)
                job.seeders = qb_seeds
                job.peers = qb_seeds + qb_leechs

                if progress >= 0.999 or state in _QB_COMPLETE_STATES:
                    job.status = "organizing"
                    job.progress = 100.0
                    self.db.upsert_job(job)

                    content_path = t.get("content_path") or t.get("save_path") or job.staging_path
                    try:
                        final_path = organize_completed_download(job, content_path, cfg.qbittorrent)
                        job.final_path = str(final_path)
                        job.status = "completed"
                        job.error_message = None
                        self.db.upsert_job(job)

                        self.db.log(
                            "info",
                            "organizer",
                            f"Organizado no Plex: {final_path}",
                        )
                        if cfg.automation.auto_trigger_plex_scan and cfg.plex.token:
                            await plex.trigger_library_refresh(
                                job.library_section_id, str(final_path.parent)
                            )
                    except Exception as org_exc:
                        job.status = "failed"
                        job.error_message = f"Erro ao organizar arquivo: {org_exc}"
                        self.db.upsert_job(job)
                        self.db.log("error", "organizer", job.error_message)
                else:
                    job.status = "downloading"
                    self.db.upsert_job(job)

                updated.append(job)
            except Exception as exc:
                self.db.log("warning", "monitor", f"Falha ao sincronizar job {job.id}: {exc}")

        # Keep priority ordering & bandwidth shares in sync (auto-promotes Ep 2 when Ep 1 completes or pauses)
        try:
            await self.apply_active_download_priorities()
        except Exception:
            pass
        return updated

    async def cancel_job(self, job_id: str) -> DownloadJob:
        job = self.db.get_job(job_id)
        if not job:
            raise ValueError("Download não encontrado.")
        cfg = self.config_store.get()
        if job.engine == "embedded" and job.torrent_hash:
            try:
                await self.embedded_engine.force_remove(
                    job.torrent_hash, staging_dir=job.staging_path
                )
            except Exception:
                pass
        elif job.engine == "qbittorrent" and job.torrent_hash:
            try:
                qb = QBittorrentClient(cfg.qbittorrent)
                async with qb._session(auto_launch=False) as client:
                    await client.post(
                        f"{qb.base_url}/api/v2/torrents/delete",
                        data={"hashes": job.torrent_hash, "deleteFiles": "false"},
                    )
            except Exception:
                pass
        job.status = "cancelled"
        job.error_message = "Cancelado pelo usuário"
        self.db.upsert_job(job)
        self.db.log("info", "download", f"Download cancelado: {job.show_title}")
        await self.apply_active_download_priorities()
        return job

    async def restart_job(self, job_id: str, allow_without_vpn: bool = False) -> DownloadJob:
        """Restart a cancelled or failed download job (reusing its magnet or re-searching if needed)."""
        job = self.db.get_job(job_id)
        if not job:
            raise ValueError("Download não encontrado.")
        if job.status not in ("cancelled", "failed"):
            raise ValueError("Apenas downloads cancelados ou com erro podem ser reiniciados.")

        vpn = self._assert_vpn_ready(allow_without_vpn=allow_without_vpn)
        cfg = self.config_store.get()

        if not self.disks:
            try:
                await self.refresh_disks()
            except Exception:
                pass

        # Resolve a valid allowed local disk (prefer the original library_path if still allowed)
        target_disk = next(
            (
                d
                for d in self.disks
                if d.is_local_allowed and Path(d.library_path).resolve() == Path(job.library_path).resolve()
            ),
            None,
        )
        if target_disk is None:
            sec_disks = [
                d
                for d in self.disks
                if d.is_local_allowed and d.library_section_id == str(job.library_section_id)
            ]
            pool = sec_disks if sec_disks else [d for d in self.disks if d.is_local_allowed]
            target_disk = pool[0] if pool else None

        if target_disk is None:
            raise ValueError("Nenhum disco local permitido disponível para reiniciar este download.")

        staging_dir = Path(target_disk.library_path) / cfg.qbittorrent.staging_folder_name
        staging_dir.mkdir(parents=True, exist_ok=True)
        engine = await self.resolve_download_engine()
        tag = f"plex-curator-{job.id}"

        if job.magnet_url or job.download_url:
            if engine == "embedded":
                effective_require_vpn = bool(cfg.qbittorrent.require_vpn and not allow_without_vpn)
                self.embedded_engine.apply_vpn_binding(
                    vpn_ipv4=vpn.get("active_ipv4"),
                    require_vpn=effective_require_vpn,
                )
                add_kwargs: dict[str, Any] = {
                    "magnet_url": job.magnet_url,
                    "info_hash": None,
                    "title": job.torrent_title,
                    "save_path": str(staging_dir),
                    "media_type": job.media_type,
                    "season": job.season if job.media_type == "show" else None,
                    "episode": job.episode if job.media_type == "show" else None,
                    "video_only_filter": cfg.qbittorrent.video_only_filter,
                    "metadata_wait_seconds": 1.5,
                }
                if getattr(self.embedded_engine, "engine_backend", "") == "libtorrent":
                    add_kwargs["vpn_ipv4"] = vpn.get("active_ipv4")
                    add_kwargs["require_vpn"] = effective_require_vpn
                add_res = await self.embedded_engine.add_magnet_video_only(**add_kwargs)
                torrent_ref = add_res.get("gid")
            else:
                qb = QBittorrentClient(cfg.qbittorrent)
                add_res = await qb.add_torrent(
                    save_path=str(staging_dir),
                    tag=tag,
                    title=job.torrent_title,
                    magnet_url=job.magnet_url,
                    download_url=job.download_url,
                    info_hash=None,
                    media_type=job.media_type,
                    season=job.season if job.media_type == "show" else None,
                    episode=job.episode if job.media_type == "show" else None,
                    indexer_cfg=cfg.indexer,
                )
                torrent_ref = add_res.get("torrent_hash")

            files_filtered = bool(add_res.get("files_filtered", False))
            job.engine = engine
            job.library_path = target_disk.library_path
            job.staging_path = str(staging_dir)
            job.final_path = None
            job.torrent_hash = torrent_ref
            if add_res.get("magnet_url"):
                job.magnet_url = add_res["magnet_url"]
            job.files_filtered = files_filtered
            job.selected_video_name = add_res.get("selected_video_name")
            job.skipped_files_count = int(add_res.get("skipped_files_count") or 0)
            job.status = "downloading" if files_filtered else "inspecting"
            job.progress = 0.0
            job.download_speed_mb_s = 0.0
            job.eta_seconds = None
            job.peers = 0
            job.seeders = 0
            job.error_message = None
            job.vpn_bypass_allowed = allow_without_vpn
            self.db.upsert_job(job)
            await self.apply_active_download_priorities()
            self.db.log("info", "download", f"Download reiniciado pelo usuário: {job.show_title}")
            return job

        # Fallback: re-search if original magnet/download_url was missing
        need = EpisodeNeed(
            media_type=job.media_type,
            show_title=job.show_title,
            show_year=job.show_year,
            show_rating_key=f"restart-{job.id}",
            library_section_id=job.library_section_id,
            library_title="Biblioteca",
            season=job.season,
            episode=job.episode,
            episode_title=job.episode_title,
            runtime_minutes=120.0 if job.media_type == "movie" else 48.0,
            need_type=job.need_type,
        )
        analysis = await self.analyze_need(need)
        if not analysis.recommended:
            raise ValueError(
                analysis.error or "Nenhum torrent compatível encontrado para reiniciar este download."
            )
        new_job = await self.start_download(
            need=need,
            candidate=analysis.recommended,
            disk=target_disk,
            allow_without_vpn=allow_without_vpn,
            download_priority=job.download_priority,
        )
        await self.apply_active_download_priorities()
        return new_job

    async def get_job_alternatives(self, job_id: str) -> dict[str, Any]:
        """Return scored torrent alternatives for a download job so user can switch version in 1 click."""
        job = self.db.get_job(job_id)
        if not job:
            raise ValueError("Download não encontrado.")

        # Reuse cached analysis if available for the same media item
        cached: Optional[AnalysisResult] = None
        for res in self.analyses.values():
            if (
                res.need.media_type == job.media_type
                and res.need.show_title.lower().strip() == job.show_title.lower().strip()
                and res.need.season == job.season
                and res.need.episode == job.episode
                and res.candidates
            ):
                cached = res
                break

        if not cached:
            need = EpisodeNeed(
                media_type=job.media_type,
                show_title=job.show_title,
                show_year=job.show_year,
                show_rating_key=f"alt-{job.id}",
                library_section_id=job.library_section_id,
                library_title="Biblioteca",
                season=job.season,
                episode=job.episode,
                episode_title=job.episode_title,
                runtime_minutes=120.0 if job.media_type == "movie" else 48.0,
                need_type=job.need_type,
            )
            cached = await self.analyze_need(need)

        return {
            "job": job.model_dump(),
            "need_key": self.need_key(cached.need.show_rating_key, cached.need.season, cached.need.episode),
            "candidates": [c.model_dump() for c in cached.candidates[:20]],
            "error": cached.error,
        }

    async def switch_job_version(
        self, job_id: str, candidate_id: str, allow_without_vpn: bool = False
    ) -> DownloadJob:
        """Cancel the current download and immediately start downloading the user-chosen alternative version."""
        self._assert_vpn_ready(allow_without_vpn=allow_without_vpn)
        alt_data = await self.get_job_alternatives(job_id)
        need_key = alt_data["need_key"]
        analysis = self.analyses.get(need_key)
        if not analysis:
            raise ValueError("Análise de versões alternativas expirou. Tente abrir novamente.")

        chosen = next((c for c in analysis.candidates if c.id == candidate_id), None)
        if not chosen:
            raise ValueError("Versão escolhida não encontrada na lista de candidatos.")

        if not self.disks:
            await self.refresh_disks()
        disk = (
            analysis.disk_selection.selected
            if analysis.disk_selection and analysis.disk_selection.selected
            else next((d for d in self.disks if d.is_local_allowed), None)
        )
        if not disk:
            raise ValueError("Nenhum disco local disponível para iniciar a nova versão.")

        # Cancel current job first (stops libtorrent/aria2c/qB and removes partials)
        old_job = self.db.get_job(job_id)
        if old_job and old_job.status in ("queued", "inspecting", "downloading", "paused", "paused_vpn"):
            await self.cancel_job(job_id)

        return await self.start_download(
            need=analysis.need,
            candidate=chosen,
            disk=disk,
            allow_without_vpn=allow_without_vpn,
        )

    def build_inbox_summary(self) -> dict[str, Any]:
        """Build unified Smart Inbox payload: pending cleanup, disk space alerts, buffer events."""
        pending_cleanup = [i.model_dump() for i in self.db.list_cleanup_items(status="pending")]
        disk_alerts = [
            {
                "drive_root": d.drive_root,
                "volume_label": d.volume_label,
                "library_title": d.library_title,
                "used_percent": d.used_percent,
                "free_gb": d.free_gb,
                "total_gb": d.total_gb,
                "media_type": d.media_type,
            }
            for d in self.disks
            if d.is_local_allowed and (d.used_percent >= 85.0 or d.free_gb < 60.0)
        ]
        recent_logs = [
            log
            for log in self.db.list_logs(50)
            if log.get("category") in ("buffer", "organizer", "cleanup", "download")
        ][:15]
        return {
            "pending_cleanup": pending_cleanup,
            "disk_alerts": disk_alerts,
            "recent_events": recent_logs,
            "preferences": self.db.list_cleanup_preferences(),
            "tracked_series": self.db.list_tracked_series(),
            "last_maintenance_at": self.last_maintenance_at,
            "next_maintenance_at": self.next_maintenance_at,
        }
