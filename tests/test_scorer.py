from backend.config import QualitySettings
from backend.models import CandidateStatus, EpisodeNeed, HDRType, PlexMediaQuality, TorrentCandidate
from backend.release_parser import parse_release_title
from backend.scorer import rank_candidates


def _make_candidate(cid: str, title: str, size_gb: float, seeders: int) -> TorrentCandidate:
    return TorrentCandidate(
        id=cid,
        title=title,
        indexer="TestIndexer",
        size_bytes=int(size_gb * (1024 ** 3)),
        size_gb=size_gb,
        seeders=seeders,
        parsed=parse_release_title(title),
    )


def _need(need_type: str = "missing", current_media=None) -> EpisodeNeed:
    return EpisodeNeed(
        show_title="Severance",
        show_rating_key="100",
        library_section_id="1",
        library_title="Séries",
        season=2,
        episode=4,
        runtime_minutes=55.0,
        need_type=need_type,
        current_media=current_media,
    )


def test_samsung_scoring_prefers_balanced_4k_hdr_and_rejects_dovi_only():
    cfg = QualitySettings()
    cands = [
        _make_candidate("dovi_only", "Severance.S02E04.2160p.ATVP.WEB-DL.DDP5.1.Atmos.DV.H.265-FLUX", 5.8, 120),
        _make_candidate("hybrid", "Severance.S02E04.2160p.ATVP.WEB-DL.DDP5.1.Atmos.DV.HDR.H.265-FLUX", 6.0, 35),
        _make_candidate("hdr10p", "Severance.S02E04.2160p.ATVP.WEB-DL.DDP5.1.Atmos.HDR10Plus.H.265-NTb", 5.7, 25),
        _make_candidate("tiny_4k", "Severance.S02E04.2160p.WEBRip.HDR.x265-Micro", 1.1, 80),
        _make_candidate("bloated_remux", "Severance.S02E04.2160p.BluRay.REMUX.MULTI.HDR.TrueHD.HEVC-BIG", 28.0, 40),
        _make_candidate("1080p_sdr", "Severance.S02E04.1080p.ATVP.WEB-DL.DDP5.1.H.264-NTb", 2.5, 200),
    ]

    ranked, rec = rank_candidates(cands, _need(), cfg)
    by_id = {c.id: c for c in ranked}

    # DoVi-only must be strictly rejected even with 120 seeders
    assert by_id["dovi_only"].status == CandidateStatus.REJECTED
    assert "Samsung" in (by_id["dovi_only"].rejection_reason or "")

    # Best pick must be HDR10+ or Hybrid 4K balanced WEB-DL (definitely not tiny, remux, or 1080p SDR)
    assert rec is not None
    assert rec.id in ("hdr10p", "hybrid")
    assert by_id["hdr10p"].score > by_id["tiny_4k"].score
    assert by_id["hdr10p"].score > by_id["bloated_remux"].score
    assert by_id["hdr10p"].score > by_id["1080p_sdr"].score

    # Hybrid HDR + DoVi must be eligible and high-scoring
    assert by_id["hybrid"].status != CandidateStatus.REJECTED
    assert by_id["hybrid"].score >= 85.0


def test_zero_seeders_rejected():
    cfg = QualitySettings()
    cands = [
        _make_candidate("dead", "Severance.S02E04.2160p.ATVP.WEB-DL.HDR.H.265-NTb", 5.5, 0),
    ]
    ranked, rec = rank_candidates(cands, _need(), cfg)
    assert rec is None
    assert ranked[0].status == CandidateStatus.REJECTED


def test_upgrade_rejects_same_or_worse_quality():
    cfg = QualitySettings()
    current = PlexMediaQuality(
        resolution=1080,
        hdr_type=HDRType.SDR,
        samsung_compatible=True,
    )
    cands = [
        _make_candidate("same_1080", "Severance.S02E04.1080p.WEB-DL.H.264-NTb", 2.4, 50),
        _make_candidate("up_4k_hdr", "Severance.S02E04.2160p.ATVP.WEB-DL.HDR.H.265-NTb", 5.8, 20),
    ]
    ranked, rec = rank_candidates(cands, _need(need_type="upgrade", current_media=current), cfg)
    by_id = {c.id: c for c in ranked}
    assert by_id["same_1080"].status == CandidateStatus.REJECTED
    assert rec is not None and rec.id == "up_4k_hdr"
