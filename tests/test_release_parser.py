from backend.models import HDRType
from backend.release_parser import (
    matches_target_episode,
    matches_target_movie,
    matches_target_show_title,
    parse_release_title,
)


def test_dovi_only_is_incompatible_with_samsung():
    parsed = parse_release_title(
        "Severance.S02E04.2160p.ATVP.WEB-DL.DDP5.1.Atmos.DV.H.265-FLUX"
    )
    assert parsed.resolution == 2160
    assert parsed.has_dovi is True
    assert parsed.has_hdr is False
    assert parsed.hdr_type == HDRType.DOVI_ONLY
    assert parsed.samsung_compatible is False


def test_dovi_keyword_variant_blocked():
    parsed = parse_release_title(
        "The.Last.of.Us.S02E01.2160p.MAX.WEB-DL.DDP5.1.DoVi.HEVC-NTb"
    )
    assert parsed.hdr_type == HDRType.DOVI_ONLY
    assert parsed.samsung_compatible is False


def test_hybrid_hdr_and_dovi_is_allowed_for_samsung():
    parsed = parse_release_title(
        "Severance.S02E04.2160p.ATVP.WEB-DL.DDP5.1.Atmos.DV.HDR.H.265-FLUX"
    )
    assert parsed.has_dovi is True
    assert parsed.has_hdr is True
    assert parsed.hdr_type == HDRType.HYBRID_HDR_DOVI
    assert parsed.samsung_compatible is True


def test_hybrid_hdr10plus_and_dovi_detected():
    parsed = parse_release_title(
        "Fallout.S01E02.2160p.AMZN.WEB-DL.DDP5.1.Atmos.DV.HDR10Plus.H.265-NTb"
    )
    assert parsed.has_dovi is True
    assert parsed.has_hdr10_plus is True
    assert parsed.hdr_type == HDRType.HYBRID_HDR_DOVI
    assert parsed.samsung_compatible is True


def test_hdr10_plus_native_samsung():
    parsed = parse_release_title(
        "The.Boys.S04E05.2160p.AMZN.WEB-DL.DDP5.1.HDR10+.HEVC-NTb"
    )
    assert parsed.hdr_type == HDRType.HDR10_PLUS
    assert parsed.samsung_compatible is True
    assert parsed.streaming_service == "AMZN"
    assert parsed.source == "WEB-DL"


def test_web_dl_does_not_false_positive_multi_audio():
    parsed = parse_release_title(
        "Andor.S02E03.2160p.DSNP.WEB-DL.DDP5.1.Atmos.HDR.H.265-FLUX"
    )
    assert parsed.is_multi_audio is False
    assert parsed.source == "WEB-DL"
    assert parsed.streaming_service == "DSNP"


def test_multi_audio_and_remux_detected():
    parsed = parse_release_title(
        "House.of.the.Dragon.S02E01.2160p.UHD.BluRay.REMUX.MULTI.HDR.TrueHD.Atmos.HEVC-FraMeSToR"
    )
    assert parsed.is_multi_audio is True
    assert parsed.is_remux is True
    assert parsed.audio_codec == "TrueHD Atmos"


def test_space_separated_knaben_ddp_and_hevc_hybrid():
    parsed = parse_release_title(
        "Severance S02E01 Hello Ms Cobel 2160p ATVP WEB-DL DDP5 1 Atmos DV HDR H 265-FLUX"
    )
    assert parsed.resolution == 2160
    assert parsed.hdr_type == HDRType.HYBRID_HDR_DOVI
    assert parsed.samsung_compatible is True
    assert parsed.video_codec == "HEVC"
    assert parsed.audio_codec == "DDP5.1 Atmos"
    assert parsed.streaming_service == "ATVP"


def test_episode_matching_and_season_pack_rejection():
    ep = parse_release_title("Show.S02E04.2160p.WEB-DL.HDR.HEVC-GRP")
    ok, _ = matches_target_episode(ep, 2, 4)
    assert ok is True

    wrong_ep = parse_release_title("Show.S02E05.2160p.WEB-DL.HDR.HEVC-GRP")
    ok2, _ = matches_target_episode(wrong_ep, 2, 4)
    assert ok2 is False

    pack = parse_release_title("Show.S02.2160p.WEB-DL.HDR.HEVC-GRP")
    assert pack.is_season_pack is True
    ok3, _ = matches_target_episode(pack, 2, 4)
    assert ok3 is False


def test_house_2004_strict_title_rejects_spartacus_and_house_of_the_dragon():
    aliases = ["House, M.D.", "House M.D."]

    # Real House (2004) variants MUST match
    for good in [
        "House.S01E01.Pilot.1080p.BluRay.x264-GROUP",
        "House.2004.S01E02.1080p.AMZN.WEB-DL.DDP5.1.H.264-NTb",
        "House.M.D.S01E03.1080p.BluRay.HEVC-PSA",
        "House.MD.S01E01.720p.WEB-DL-GRP",
        "[TGx] House.S01E01.1080p.BluRay.x265",
        "www.UIndex.org    -    House S01E01 1080p WEB-DL DDP5 1 H 265-GRP",
    ]:
        ok, err = matches_target_show_title(
            parse_release_title(good), "House", show_year=2004, aliases=aliases
        )
        assert ok is True, f"Should accept '{good}', got: {err}"

    # Lookalike series from user screenshot MUST be strictly rejected!
    for bad in [
        "Spartacus House Of Ashur S01E02 Forsaken 2160p STAN WEB-DL DD 5 1 Atmos HDR",
        "Spartacus House Of Ashur S01E01 Dominus 2160p STAN WEB-DL DDP5 1 HDR H 265-",
        "House.of.the.Dragon.S01E03.2160p.HMAX.WEB-DL.x265.10bit.HDR.DDP5",
        "House.of.Cards.US.S01E01.2160p.NF.WEB-DL.HDR",
        "Full.House.S01E01.1080p.WEB-DL",
        "The.Loud.House.S01E01.1080p.WEB-DL",
        "House.2025.S01E01.2160p.WEB-DL.HDR",
    ]:
        ok, err = matches_target_show_title(
            parse_release_title(bad), "House", show_year=2004, aliases=aliases
        )
        assert ok is False, f"Should reject lookalike '{bad}'"


def test_daredevil_2015_rejects_born_again_and_movie_lookalike_rejected():
    ok_dd, _ = matches_target_show_title(
        parse_release_title("Daredevil.S01E01.2160p.NF.WEB-DL.HDR.HEVC"),
        "Marvel's Daredevil",
        show_year=2015,
    )
    assert ok_dd is True

    ok_ba, _ = matches_target_show_title(
        parse_release_title("Daredevil.Born.Again.S01E01.2160p.DSNP.WEB-DL.HDR.HEVC"),
        "Marvel's Daredevil",
        show_year=2015,
    )
    assert ok_ba is False

    # Movie lookalike check: 'The Odyssey' (2026) must NOT match '2001 A Space Odyssey'
    ok_od, _ = matches_target_movie(
        parse_release_title("The.Odyssey.2026.2160p.WEB-DL.HDR.HEVC-FLUX"),
        "The Odyssey",
        year=2026,
    )
    assert ok_od is True

    ok_space, _ = matches_target_movie(
        parse_release_title("2001.A.Space.Odyssey.1968.2160p.UHD.BluRay.HDR.HEVC"),
        "The Odyssey",
        year=2026,
    )
    assert ok_space is False
