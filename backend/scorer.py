from __future__ import annotations

import math
from typing import Optional

from backend.config import QualitySettings
from backend.models import (
    CandidateStatus,
    EpisodeNeed,
    HDRType,
    ScoreBreakdown,
    TorrentCandidate,
)
from backend.release_parser import (
    matches_target_episode,
    matches_target_movie,
    matches_target_show_title,
)


def _score_size_balance(
    size_gb: float,
    resolution: int,
    video_codec: str,
    runtime_minutes: float,
    cfg: QualitySettings,
) -> tuple[float, float, str]:
    """
    Score file size efficiency on a 0..22 scale using a sweet-spot curve (GB per hour).
    Penalizes both heavily over-compressed tiny files and bloated multi-audio/remux giants.
    """
    if size_gb <= 0:
        return 4.0, 0.0, "Tamanho desconhecido"

    hours = max(runtime_minutes, 15.0) / 60.0
    gb_per_hour = size_gb / hours

    if resolution >= 2160:
        ideal_min = cfg.ideal_2160p_min_gb_per_hour
        ideal_max = cfg.ideal_2160p_max_gb_per_hour
        hard_max = cfg.hard_max_2160p_gb_per_hour
        too_small = max(1.4, ideal_min * 0.55)
    elif resolution >= 1080:
        # HEVC 1080p needs slightly less bitrate than H.264 for same quality
        codec_factor = 0.8 if video_codec in ("HEVC", "AV1") else 1.0
        ideal_min = cfg.ideal_1080p_min_gb_per_hour * codec_factor
        ideal_max = cfg.ideal_1080p_max_gb_per_hour * codec_factor
        hard_max = cfg.hard_max_1080p_gb_per_hour * codec_factor
        too_small = max(0.45, ideal_min * 0.45)
    else:
        ideal_min = 0.6
        ideal_max = 1.8
        hard_max = 4.0
        too_small = 0.25

    max_pts = 22.0
    if ideal_min <= gb_per_hour <= ideal_max:
        # Peak in the middle of the sweet spot
        mid = (ideal_min + ideal_max) / 2.0
        half_span = max((ideal_max - ideal_min) / 2.0, 0.1)
        dist = abs(gb_per_hour - mid) / half_span
        score = max_pts - (dist * 2.5)
        return round(score, 2), round(gb_per_hour, 2), (
            f"Tamanho equilibrado ({gb_per_hour:.1f} GB/h — faixa ideal {ideal_min:.1f}–{ideal_max:.1f} GB/h)"
        )

    if gb_per_hour < ideal_min:
        if gb_per_hour <= too_small:
            ratio = max(gb_per_hour / too_small, 0.0)
            score = 2.0 + 4.0 * ratio
            return round(score, 2), round(gb_per_hour, 2), (
                f"Arquivo muito pequeno ({gb_per_hour:.1f} GB/h) — alta compressão pode degradar vídeo/áudio"
            )
        # Transition zone between too_small and ideal_min
        t = (gb_per_hour - too_small) / max(ideal_min - too_small, 0.1)
        score = 6.0 + t * 13.5
        return round(score, 2), round(gb_per_hour, 2), (
            f"Levemente compacto ({gb_per_hour:.1f} GB/h — abaixo do ideal {ideal_min:.1f} GB/h)"
        )

    # gb_per_hour > ideal_max
    if gb_per_hour >= hard_max:
        excess = min((gb_per_hour - hard_max) / hard_max, 1.0)
        score = max(3.0, 9.0 - excess * 6.0)
        return round(score, 2), round(gb_per_hour, 2), (
            f"Arquivo muito grande ({gb_per_hour:.1f} GB/h) — provável excesso de bitrate/faixas de áudio"
        )

    t = (gb_per_hour - ideal_max) / max(hard_max - ideal_max, 0.1)
    score = 19.5 - t * 10.5
    return round(score, 2), round(gb_per_hour, 2), (
        f"Acima do ponto ótimo ({gb_per_hour:.1f} GB/h — retornos decrescentes)"
    )


def _score_seeders(seeders: int, min_seeders: int) -> tuple[float, str]:
    """
    Score seeder availability on a 0..16 scale with logarithmic saturation so
    excessive seeders on a low-quality file never beat a healthy 4K HDR file.
    """
    if seeders <= 0:
        return 0.0, "Sem seeders"
    if seeders < min_seeders:
        return 3.0, f"Poucos seeders ({seeders} < mínimo {min_seeders})"
    if seeders <= 4:
        return 8.5, f"Seeders moderados ({seeders})"
    # Log saturation: 10 seeders ~ 12.5, 25 ~ 14.8, 60+ ~ 16.0
    score = min(16.0, 6.5 + 2.55 * math.log1p(seeders))
    label = "Excelente disponibilidade" if seeders >= 20 else "Boa disponibilidade"
    return round(score, 2), f"{label} ({seeders} seeders)"


def score_candidate(
    candidate: TorrentCandidate,
    need: EpisodeNeed,
    cfg: QualitySettings,
) -> TorrentCandidate:
    parsed = candidate.parsed
    notes: list[str] = []

    # --- Hard Rejection Rules ---
    if parsed.is_bad_release:
        candidate.status = CandidateStatus.REJECTED
        candidate.score = 0.0
        candidate.rejection_reason = "Release de baixa qualidade (CAM/TS/Screener/Sample)"
        return candidate

    if cfg.block_dovi_only and parsed.hdr_type == HDRType.DOVI_ONLY:
        candidate.status = CandidateStatus.REJECTED
        candidate.score = 0.0
        candidate.rejection_reason = (
            "Bloqueado: exclusivamente Dolby Vision (TV Samsung não suporta DoVi sem camada HDR)"
        )
        return candidate

    if not cfg.allow_hybrid_hdr_dovi and parsed.hdr_type == HDRType.HYBRID_HDR_DOVI:
        candidate.status = CandidateStatus.REJECTED
        candidate.score = 0.0
        candidate.rejection_reason = "Bloqueado nas configurações: híbrido HDR + DoVi desativado"
        return candidate

    if need.media_type == "movie":
        ok_match, match_err = matches_target_movie(
            parsed,
            need.show_title,
            need.show_year,
            aliases=need.show_aliases,
        )
    else:
        ok_title, title_err = matches_target_show_title(
            parsed,
            need.show_title,
            need.show_year,
            aliases=need.show_aliases,
        )
        if not ok_title:
            candidate.status = CandidateStatus.REJECTED
            candidate.score = 0.0
            candidate.rejection_reason = title_err
            return candidate
        ok_match, match_err = matches_target_episode(parsed, need.season, need.episode)
    if not ok_match:
        candidate.status = CandidateStatus.REJECTED
        candidate.score = 0.0
        candidate.rejection_reason = match_err
        return candidate

    if candidate.seeders <= 0:
        candidate.status = CandidateStatus.REJECTED
        candidate.score = 0.0
        candidate.rejection_reason = "Sem seeders disponíveis (0 seeders)"
        return candidate

    # Upgrade sanity check: don't recommend same or lower quality than what Plex already has
    if need.need_type in ("upgrade", "dovi_fix") and need.current_media:
        cur = need.current_media
        if need.need_type == "upgrade":
            is_better_res = parsed.resolution > cur.resolution
            is_better_hdr = (
                parsed.resolution >= cur.resolution
                and cur.hdr_type == HDRType.SDR
                and parsed.hdr_type != HDRType.SDR
            )
            if not (is_better_res or is_better_hdr):
                candidate.status = CandidateStatus.REJECTED
                candidate.score = 0.0
                candidate.rejection_reason = (
                    f"Não melhora o arquivo atual do Plex ({cur.resolution}p {cur.hdr_type.value})"
                )
                return candidate

    # --- Weighted Scoring (Total ~100 pts) ---

    # 1. Resolution (max 30 pts)
    if cfg.preferred_resolution == 720:
        res_map = {720: 30.0, 1080: 22.0, 2160: 14.0, 480: 8.0}
    elif not cfg.prefer_2160p or cfg.preferred_resolution == 1080:
        res_map = {1080: 30.0, 2160: 24.0, 720: 14.0, 480: 4.0}
    else:
        res_map = {2160: 30.0, 1080: 20.0, 720: 10.0, 480: 3.0}
    resolution_score = res_map.get(parsed.resolution, 5.0)
    notes.append(f"Resolução {parsed.resolution}p" if parsed.resolution else "Resolução não identificada")

    # 2. HDR / Samsung compatibility (max 22 pts)
    if cfg.prefer_hdr:
        hdr_map = {
            HDRType.HDR10_PLUS: 22.0,       # Native Samsung dynamic HDR!
            HDRType.HYBRID_HDR_DOVI: 21.0 if parsed.has_hdr10_plus else 19.5,
            HDRType.HDR10: 19.5,
            HDRType.HLG: 14.0,
            HDRType.SDR: 6.0,
            HDRType.DOVI_ONLY: 0.0,
        }
        hdr_score = hdr_map.get(parsed.hdr_type, 6.0)
    else:
        hdr_score = 12.0 if parsed.samsung_compatible else 0.0

    if parsed.hdr_type == HDRType.HDR10_PLUS:
        notes.append("HDR10+ nativo (máxima compatibilidade com TV Samsung)")
    elif parsed.hdr_type == HDRType.HYBRID_HDR_DOVI:
        notes.append("Híbrido HDR + DoVi (compatível com TV Samsung via fallback HDR)")
    elif parsed.hdr_type == HDRType.HDR10:
        notes.append("HDR10 (priorizado e compatível com TV Samsung)")
    elif parsed.hdr_type == HDRType.SDR:
        notes.append("SDR (sem HDR)")

    # 3. File size & compression balance (max 22 pts)
    size_gb = candidate.size_gb or (candidate.size_bytes / (1024 ** 3))
    candidate.size_gb = round(size_gb, 2)
    size_balance_score, gb_per_hour, size_note = _score_size_balance(
        size_gb=size_gb,
        resolution=parsed.resolution or 1080,
        video_codec=parsed.video_codec,
        runtime_minutes=need.runtime_minutes,
        cfg=cfg,
    )
    notes.append(size_note)

    # 4. Seeders (max 16 pts)
    seeder_score, seeder_note = _score_seeders(candidate.seeders, cfg.min_seeders)
    notes.append(seeder_note)

    # 5. Source, Codec & Audio (max 10 pts)
    source_audio_score = 0.0
    if parsed.source == "WEB-DL":
        source_audio_score += 5.5
    elif parsed.source == "BluRay":
        source_audio_score += 5.5
    elif parsed.source == "WEBRip":
        source_audio_score += 3.5
    elif parsed.source == "Remux":
        source_audio_score += 2.5 if cfg.penalize_remux else 5.5
    elif parsed.source == "HDTV":
        source_audio_score += 2.0
    else:
        source_audio_score += 2.5

    if parsed.streaming_service in ("ATVP", "AMZN", "DSNP", "NF", "HMAX"):
        source_audio_score += 1.0  # Official high-bitrate streaming WEB-DL

    if parsed.video_codec == "HEVC" and parsed.resolution >= 2160:
        source_audio_score += 1.5
    elif parsed.video_codec in ("HEVC", "H.264"):
        source_audio_score += 1.0

    if parsed.audio_codec in ("DDP5.1 Atmos", "DDP5.1", "TrueHD Atmos", "DTS-HD MA"):
        source_audio_score += 2.0
    elif parsed.audio_codec in ("AC3", "DTS", "Atmos"):
        source_audio_score += 1.2
    elif parsed.audio_codec == "AAC":
        source_audio_score += 0.6

    source_audio_score = min(10.0, round(source_audio_score, 2))
    src_desc = f"{parsed.source}" + (f" ({parsed.streaming_service})" if parsed.streaming_service else "")
    notes.append(f"Fonte {src_desc} · Vídeo {parsed.video_codec} · Áudio {parsed.audio_codec}")

    # 6. Penalties
    penalties = 0.0
    if cfg.penalize_multi_audio and parsed.is_multi_audio:
        # Penalize extra audio tracks since user watches in original language
        pen = 8.0 if gb_per_hour > cfg.ideal_2160p_max_gb_per_hour * 0.8 else 5.0
        penalties += pen
        notes.append(f"Penalidade (-{pen:.0f}): múltiplas faixas de áudio/dublagem desnecessárias")

    if cfg.penalize_remux and parsed.is_remux:
        penalties += 9.0
        notes.append("Penalidade (-9): Remux muito pesado para ganho marginal de qualidade")

    if candidate.seeders < cfg.min_seeders:
        penalties += 6.0
        notes.append(f"Penalidade (-6): abaixo do mínimo recomendado de {cfg.min_seeders} seeders")

    total = max(
        0.0,
        min(
            100.0,
            resolution_score
            + hdr_score
            + size_balance_score
            + seeder_score
            + source_audio_score
            - penalties,
        ),
    )
    candidate.score = round(total, 1)
    candidate.status = CandidateStatus.ELIGIBLE
    candidate.rejection_reason = None
    candidate.breakdown = ScoreBreakdown(
        resolution_score=round(resolution_score, 1),
        hdr_score=round(hdr_score, 1),
        size_balance_score=round(size_balance_score, 1),
        seeder_score=round(seeder_score, 1),
        source_audio_score=round(source_audio_score, 1),
        penalties=round(penalties, 1),
        gb_per_hour=gb_per_hour,
        notes=notes,
    )
    return candidate


def rank_candidates(
    candidates: list[TorrentCandidate],
    need: EpisodeNeed,
    cfg: QualitySettings,
) -> tuple[list[TorrentCandidate], Optional[TorrentCandidate]]:
    scored = [score_candidate(c, need, cfg) for c in candidates]
    # Sort eligible first by score desc, then seeders desc; rejected at bottom
    scored.sort(
        key=lambda c: (
            0 if c.status != CandidateStatus.REJECTED else 1,
            -c.score,
            -c.seeders,
        )
    )
    recommended: Optional[TorrentCandidate] = None
    for c in scored:
        if c.status != CandidateStatus.REJECTED:
            c.status = CandidateStatus.RECOMMENDED
            recommended = c
            break
    return scored, recommended
