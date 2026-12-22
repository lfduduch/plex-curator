from __future__ import annotations

import re
from typing import Optional

from backend.models import EpisodeNeed, HDRType, ParsedRelease

_SEP = r"(?:^|[\s._\-\[\(\+])"
_END = r"(?=$|[\s._\-\]\)\+])"

# Resolution
_RES_2160 = re.compile(rf"{_SEP}(?:2160p|4K|UHD){_END}", re.IGNORECASE)
_RES_1080 = re.compile(rf"{_SEP}1080[pi]{_END}", re.IGNORECASE)
_RES_720 = re.compile(rf"{_SEP}720p{_END}", re.IGNORECASE)
_RES_480 = re.compile(rf"{_SEP}(?:480p|576p|SD){_END}", re.IGNORECASE)

# HDR & Dolby Vision (Samsung TV critical logic)
# Handle HDR10+ explicitly since '+' is a non-word character
_HDR10_PLUS = re.compile(
    r"(?:^|[\s._\-\[\(])HDR10(?:\+|Plus|P)(?=$|[\s._\-\]\)\+])",
    re.IGNORECASE,
)
_HDR10_OR_HDR = re.compile(
    r"(?:^|[\s._\-\[\(\+])(?:HDR10|HDR|PQ10)(?=$|[\s._\-\]\)\+])",
    re.IGNORECASE,
)
_HLG = re.compile(rf"{_SEP}HLG{_END}", re.IGNORECASE)
_DOVI = re.compile(
    r"(?:^|[\s._\-\[\(\+])(?:DoVi|Dolby[\s._-]?Vision|DV)(?=$|[\s._\-\]\)\+])",
    re.IGNORECASE,
)

# Source & Streaming Service
_REMUX = re.compile(rf"{_SEP}REMUX{_END}", re.IGNORECASE)
_BLURAY = re.compile(rf"{_SEP}(?:Blu[\s._-]?Ray|BDRip|BRRip){_END}", re.IGNORECASE)
_WEBDL = re.compile(rf"{_SEP}(?:WEB[\s._-]?DL|WEB){_END}", re.IGNORECASE)
_WEBRIP = re.compile(rf"{_SEP}WEB[\s._-]?Rip{_END}", re.IGNORECASE)
_HDTV = re.compile(rf"{_SEP}(?:HDTV|PDTV|DSR){_END}", re.IGNORECASE)
_BAD_RELEASE = re.compile(
    rf"{_SEP}(?:CAM|HDCAM|TS|TELESYNC|TC|TELECINE|SCR|SCREENER|R5|WORKPRINT|SAMPLE){_END}",
    re.IGNORECASE,
)

_STREAMING_SERVICES = [
    ("ATVP", re.compile(rf"{_SEP}(?:ATVP|AppleTV\+?){_END}", re.IGNORECASE)),
    ("AMZN", re.compile(rf"{_SEP}(?:AMZN|Amazon){_END}", re.IGNORECASE)),
    ("NF", re.compile(rf"{_SEP}(?:NF|Netflix){_END}", re.IGNORECASE)),
    ("DSNP", re.compile(rf"{_SEP}(?:DSNP|Disney\+?){_END}", re.IGNORECASE)),
    ("HMAX", re.compile(rf"{_SEP}(?:HMAX|MAX|HBO){_END}", re.IGNORECASE)),
    ("PMTP", re.compile(rf"{_SEP}(?:PMTP|PCOK|Paramount\+?){_END}", re.IGNORECASE)),
    ("HULU", re.compile(rf"{_SEP}HULU{_END}", re.IGNORECASE)),
    ("STAN", re.compile(rf"{_SEP}STAN{_END}", re.IGNORECASE)),
]

# Video Codec
_HEVC = re.compile(rf"{_SEP}(?:x265|H[\s._-]?265|HEVC){_END}", re.IGNORECASE)
_H264 = re.compile(rf"{_SEP}(?:x264|H[\s._-]?264|AVC){_END}", re.IGNORECASE)
_AV1 = re.compile(rf"{_SEP}AV1{_END}", re.IGNORECASE)

# Audio Codec
_ATMOS = re.compile(rf"{_SEP}Atmos{_END}", re.IGNORECASE)
_TRUEHD = re.compile(rf"{_SEP}TrueHD{_END}", re.IGNORECASE)
_DTS_HD = re.compile(rf"{_SEP}DTS[\s._-]?HD(?:[\s._-]?MA)?{_END}", re.IGNORECASE)
_DDP = re.compile(
    rf"{_SEP}(?:DDP|DD\+|EAC3|E[\s._-]?AC[\s._-]?3)(?:[\s._-]?[257](?:[\s._]?[01])?)?{_END}",
    re.IGNORECASE,
)
_AC3 = re.compile(rf"{_SEP}(?:DD5\.1|DD2\.0|AC3|AC[\s._-]?3){_END}", re.IGNORECASE)
_DTS = re.compile(rf"{_SEP}DTS{_END}", re.IGNORECASE)
_AAC = re.compile(rf"{_SEP}AAC(?:[\s._-]?[25]\.?[01])?{_END}", re.IGNORECASE)

# Multi-audio / bloated dubs detection (avoid matching WEB-DL!)
_MULTI_AUDIO = re.compile(
    rf"{_SEP}(?:MULTI|MULTi|DUAL(?:[\s._-]?AUDIO)?|TRIPLE|DUBBED|TRUEFRENCH|VFF|VFQ|SUBFRENCH|ITA[\s._-]ENG|GER[\s._-]ENG|SPA[\s._-]ENG|RUS[\s._-]ENG|PT[\s._-]?BR|DUBLADO|NACIONAL|[2-9]x(?:Rus|Eng|Dub)){_END}",
    re.IGNORECASE,
)
_GERMAN_DL = re.compile(
    rf"{_SEP}(?:German|French|Italian|Spanish|Russian|Polish)[\s._-]+DL{_END}",
    re.IGNORECASE,
)

# Episode / Season extraction
_SEASON_EP_RANGE = re.compile(
    r"(?:^|[\s._\-\[\(])S(\d{1,2})E(\d{1,3})(?:[\s._-]?E?(\d{1,3}))?(?=$|[\s._\-\]\)])",
    re.IGNORECASE,
)
_ALT_SEASON_EP = re.compile(r"(?:^|[\s._\-\[\(])(\d{1,2})x(\d{2,3})(?=$|[\s._\-\]\)])", re.IGNORECASE)
_SEASON_PACK = re.compile(
    r"(?:^|[\s._\-\[\(])(?:S(\d{1,2})|Season[\s._-]?(\d{1,2}))(?=$|[\s._\-\]\)])",
    re.IGNORECASE,
)
_RELEASE_GROUP = re.compile(r"-([A-Za-z0-9]{2,20})(?:\.[a-z0-9]{2,4})?$")


def parse_release_title(title: str) -> ParsedRelease:
    raw = title.strip()
    warnings: list[str] = []

    # 1. Resolution
    resolution = 0
    if _RES_2160.search(raw):
        resolution = 2160
    elif _RES_1080.search(raw):
        resolution = 1080
    elif _RES_720.search(raw):
        resolution = 720
    elif _RES_480.search(raw):
        resolution = 480

    # 2. HDR / Dolby Vision detection (Samsung TV compatibility)
    has_hdr10_plus = bool(_HDR10_PLUS.search(raw))
    has_hdr = has_hdr10_plus or bool(_HDR10_OR_HDR.search(raw))
    has_hlg = bool(_HLG.search(raw))
    has_dovi = bool(_DOVI.search(raw))

    if has_dovi and not (has_hdr or has_hlg):
        hdr_type = HDRType.DOVI_ONLY
        samsung_compatible = False
        warnings.append("Exclusivamente Dolby Vision (incompatível com TV Samsung)")
    elif has_dovi and (has_hdr or has_hlg):
        hdr_type = HDRType.HYBRID_HDR_DOVI
        samsung_compatible = True
    elif has_hdr10_plus:
        hdr_type = HDRType.HDR10_PLUS
        samsung_compatible = True
    elif has_hdr:
        hdr_type = HDRType.HDR10
        samsung_compatible = True
    elif has_hlg:
        hdr_type = HDRType.HLG
        samsung_compatible = True
    else:
        hdr_type = HDRType.SDR
        samsung_compatible = True

    # 3. Source & streaming service
    is_remux = bool(_REMUX.search(raw))
    is_bad = bool(_BAD_RELEASE.search(raw))
    if is_bad:
        source = "CAM/LowQuality"
        warnings.append("Fonte de baixa qualidade (CAM/TS/Screener/Sample)")
    elif is_remux:
        source = "Remux"
    elif _WEBRIP.search(raw):
        source = "WEBRip"
    elif _WEBDL.search(raw):
        source = "WEB-DL"
    elif _BLURAY.search(raw):
        source = "BluRay"
    elif _HDTV.search(raw):
        source = "HDTV"
    else:
        source = "Unknown"

    streaming_service: Optional[str] = None
    for name, pattern in _STREAMING_SERVICES:
        if pattern.search(raw):
            streaming_service = name
            break

    # 4. Video codec
    if _HEVC.search(raw):
        video_codec = "HEVC"
    elif _AV1.search(raw):
        video_codec = "AV1"
    elif _H264.search(raw):
        video_codec = "H.264"
    else:
        video_codec = "Unknown"

    # 5. Audio codec
    has_atmos = bool(_ATMOS.search(raw))
    if _TRUEHD.search(raw):
        audio_codec = "TrueHD Atmos" if has_atmos else "TrueHD"
    elif _DTS_HD.search(raw):
        audio_codec = "DTS-HD MA"
    elif _DDP.search(raw):
        audio_codec = "DDP5.1 Atmos" if has_atmos else "DDP5.1"
    elif _AC3.search(raw):
        audio_codec = "AC3"
    elif _DTS.search(raw):
        audio_codec = "DTS"
    elif _AAC.search(raw):
        audio_codec = "AAC"
    elif has_atmos:
        audio_codec = "Atmos"
    else:
        audio_codec = "Unknown"

    # 6. Multi-audio / extra dubs check
    is_multi_audio = bool(_MULTI_AUDIO.search(raw) or _GERMAN_DL.search(raw))
    if is_multi_audio:
        warnings.append("Múltiplas faixas de áudio/dublagem detectadas")

    # 7. Season / Episode parsing
    season: Optional[int] = None
    episode: Optional[int] = None
    episode_end: Optional[int] = None
    is_season_pack = False

    m_se = _SEASON_EP_RANGE.search(raw)
    if m_se:
        season = int(m_se.group(1))
        episode = int(m_se.group(2))
        if m_se.group(3):
            ep2 = int(m_se.group(3))
            if ep2 >= episode:
                episode_end = ep2
    else:
        m_alt = _ALT_SEASON_EP.search(raw)
        if m_alt:
            season = int(m_alt.group(1))
            episode = int(m_alt.group(2))
        else:
            m_pack = _SEASON_PACK.search(raw)
            if m_pack:
                season = int(m_pack.group(1) or m_pack.group(2))
                is_season_pack = True

    # 8. Release group
    release_group: Optional[str] = None
    m_grp = _RELEASE_GROUP.search(raw)
    if m_grp:
        release_group = m_grp.group(1)

    return ParsedRelease(
        raw_title=raw,
        resolution=resolution,
        hdr_type=hdr_type,
        has_hdr=has_hdr or has_hlg,
        has_dovi=has_dovi,
        has_hdr10_plus=has_hdr10_plus,
        samsung_compatible=samsung_compatible,
        source=source,
        streaming_service=streaming_service,
        video_codec=video_codec,
        audio_codec=audio_codec,
        is_remux=is_remux,
        is_multi_audio=is_multi_audio,
        is_bad_release=is_bad,
        is_season_pack=is_season_pack,
        season=season,
        episode=episode,
        episode_end=episode_end,
        release_group=release_group,
        warnings=warnings,
    )


def matches_target_episode(parsed: ParsedRelease, season: int, episode: int) -> tuple[bool, str]:
    """Verify whether a parsed torrent actually corresponds to the requested episode."""
    if parsed.is_season_pack:
        if parsed.season == season:
            return False, "Season pack completo (evitado ao buscar episódio único)"
        return False, f"Season pack de outra temporada (S{parsed.season or 0:02d})"

    if parsed.season is not None and parsed.season != season:
        return False, f"Temporada incorreta (esperado S{season:02d}, encontrado S{parsed.season:02d})"

    if parsed.episode is not None:
        if parsed.episode == episode:
            return True, ""
        if parsed.episode_end is not None and parsed.episode <= episode <= parsed.episode_end:
            return True, ""
        return False, f"Episódio incorreto (esperado E{episode:02d}, encontrado E{parsed.episode:02d})"

    return False, "Não foi possível confirmar temporada/episódio no título"


_YEAR_RE = re.compile(r"(?:^|[\s._\-\(\[])(19\d{2}|20\d{2})(?=$|[\s._\-\)\]])")
_LEADING_TAG_RE = re.compile(
    r"^(?:(?:\[[^\]]+\][\s._-]*)|(?:(?:https?://)?www\.[a-z0-9.-]+\.[a-z]{2,}\s*[-–—:|]+\s*))+",
    re.IGNORECASE,
)
_EP_SPLIT_RE = re.compile(r"(?:^|[\s._\-\[\(])(?:S\d{1,2}E\d{1,3}|\d{1,2}x\d{2,3})(?=$|[\s._\-\]\)])", re.IGNORECASE)
_MOVIE_BOUNDARY_RE = re.compile(
    r"(?:^|[\s._\-\(\[])(?:19\d{2}|20\d{2}|2160p|4K|UHD|1080[pi]|720p|480p|WEB[\s._-]?DL|WEB[\s._-]?Rip|Blu[\s._-]?Ray|BDRip|BRRip|HDTV|REMUX)(?=$|[\s._\-\)\]])",
    re.IGNORECASE,
)
_TRAILING_REGION_RE = re.compile(r"[\s._\-\(\[]+(?:US|UK|AU|CA|NZ)[\)\]]*$", re.IGNORECASE)
_POSSESSIVE_PREFIX_RE = re.compile(r"^[A-Za-z0-9\s]+['’]s\s+", re.IGNORECASE)


def _normalize_title_tokens(text: str) -> list[str]:
    """Normalize a show/movie title into clean lowercase alphanumeric tokens."""
    s = (text or "").strip()
    s = s.replace("&", " and ")
    # Collapse dotted initials like M.D. -> MD, S.H.I.E.L.D. -> SHIELD
    s = re.sub(r"\b(?:[A-Za-z]\.){2,}", lambda m: m.group(0).replace(".", ""), s)
    # Remove apostrophes inside words (Marvel's -> Marvels, Don't -> Dont)
    s = re.sub(r"['’`]", "", s)
    s = re.sub(r"[^a-zA-Z0-9]+", " ", s).lower().strip()
    tokens = s.split()
    # Collapse consecutive single-letter initials separated by spaces (e.g. "m d" -> "md")
    merged: list[str] = []
    i = 0
    while i < len(tokens):
        if len(tokens[i]) == 1 and i + 1 < len(tokens) and len(tokens[i + 1]) == 1:
            j = i
            letters = []
            while j < len(tokens) and len(tokens[j]) == 1:
                letters.append(tokens[j])
                j += 1
            merged.append("".join(letters))
            i = j
        else:
            merged.append(tokens[i])
            i += 1
    return merged


def _build_acceptable_title_forms(title: str, aliases: Optional[list[str]] = None) -> set[tuple[str, ...]]:
    """
    Build the set of exact normalized token sequences acceptable for a show/movie title.
    Handles leading articles ('The'), possessive prefixes ('Marvel's Daredevil' -> 'Daredevil'),
    and explicit official aliases (e.g. 'House' <-> 'House M.D.').
    """
    raw_names = [title] + list(aliases or [])
    forms: set[tuple[str, ...]] = set()

    for name in raw_names:
        if not name:
            continue
        variants = [name]
        # Strip trailing year in parentheses like "The Office (2005)"
        variants.append(re.sub(r"\s*\((?:19|20)\d{2}\)\s*$", "", name).strip())
        # Strip possessive brand prefix like "Marvel's Daredevil" -> "Daredevil"
        stripped_poss = _POSSESSIVE_PREFIX_RE.sub("", name).strip()
        if stripped_poss and stripped_poss != name:
            variants.append(stripped_poss)
        # If title has "Brand: Subtitle" where subtitle is main name (e.g. "Star Wars: Andor")
        if ":" in name:
            after_colon = name.split(":", 1)[1].strip()
            if len(after_colon) >= 4:
                variants.append(after_colon)

        for v in variants:
            toks = _normalize_title_tokens(v)
            if not toks:
                continue
            forms.add(tuple(toks))
            # Also allow dropping leading "the"
            if len(toks) >= 2 and toks[0] == "the":
                forms.add(tuple(toks[1:]))
            # Also allow concatenated version for compact titles ("housemd")
            if len(toks) == 2 and len(toks[1]) <= 2:
                forms.add((toks[0] + toks[1],))

    return forms


def extract_show_prefix_and_year(raw_title: str) -> tuple[str, Optional[int]]:
    """
    Extract the show name portion appearing BEFORE 'SxxExx' (or '1x01') and any
    explicit year attached to the show name (e.g. 'House.2004.S01E01' -> ('House', 2004)).
    """
    cleaned = _LEADING_TAG_RE.sub("", (raw_title or "").strip())
    m = _EP_SPLIT_RE.search(cleaned)
    prefix = cleaned[: m.start()].strip(" ._-([") if m else cleaned

    prefix_year: Optional[int] = None
    ym = list(_YEAR_RE.finditer(prefix))
    if ym:
        last_y = ym[-1]
        # Only strip trailing year if there is a show name before it
        before_y = prefix[: last_y.start()].strip(" ._-([")
        if before_y:
            prefix_year = int(last_y.group(1))
            prefix = before_y

    # Strip trailing country tag like (US) / US / UK
    prefix = _TRAILING_REGION_RE.sub("", prefix).strip(" ._-([")
    return prefix, prefix_year


def matches_target_show_title(
    parsed: ParsedRelease,
    show_title: str,
    show_year: Optional[int] = None,
    aliases: Optional[list[str]] = None,
) -> tuple[bool, str]:
    """
    Strictly verify that the torrent's show-name prefix (before SxxExx) actually matches
    the requested TV series — preventing lookalike series like 'Spartacus House Of Ashur'
    or 'House of the Dragon' from ever matching 'House (2004)'.
    """
    prefix, prefix_year = extract_show_prefix_and_year(parsed.raw_title)
    if not prefix:
        return False, "Nome da série ausente antes de SxxExx"

    # If the torrent specifies a show year (e.g. 'House 2025 S01E01'), verify it matches!
    if show_year and prefix_year and abs(prefix_year - show_year) > 1:
        return False, f"Ano da série incompatível (esperado {show_year}, encontrado {prefix_year})"

    prefix_tokens = _normalize_title_tokens(prefix)
    if not prefix_tokens:
        return False, "Não foi possível validar o nome da série no título"

    acceptable = _build_acceptable_title_forms(show_title, aliases=aliases)

    candidates_to_check = [tuple(prefix_tokens)]
    if len(prefix_tokens) >= 2 and prefix_tokens[0] == "the":
        candidates_to_check.append(tuple(prefix_tokens[1:]))

    if any(cand in acceptable for cand in candidates_to_check):
        return True, ""

    return False, f"Série diferente detectada ('{prefix}' ≠ '{show_title}')"


def matches_target_movie(
    parsed: ParsedRelease,
    title: str,
    year: Optional[int] = None,
    aliases: Optional[list[str]] = None,
) -> tuple[bool, str]:
    """Strictly verify whether a parsed torrent matches the requested movie (title + year)."""
    if parsed.is_season_pack or parsed.season is not None or parsed.episode is not None:
        return False, "Arquivo de série/temporada (não é filme)"

    cleaned = _LEADING_TAG_RE.sub("", parsed.raw_title.strip())
    found_years = [int(m.group(1)) for m in _YEAR_RE.finditer(cleaned)]
    if year and found_years and not any(abs(y - year) <= 1 for y in found_years):
        return False, f"Ano incompatível (esperado {year}, encontrado {found_years[0]})"

    # Extract movie title prefix before year / resolution / source
    mb = _MOVIE_BOUNDARY_RE.search(cleaned)
    prefix = cleaned[: mb.start()].strip(" ._-([") if mb else cleaned
    prefix_tokens = _normalize_title_tokens(prefix)
    if not prefix_tokens:
        return False, "Não foi possível confirmar o título do filme"

    acceptable = _build_acceptable_title_forms(title, aliases=aliases)
    candidates_to_check = [tuple(prefix_tokens)]
    if len(prefix_tokens) >= 2 and prefix_tokens[0] == "the":
        candidates_to_check.append(tuple(prefix_tokens[1:]))

    if any(cand in acceptable for cand in candidates_to_check):
        return True, ""

    return False, f"Filme diferente detectado ('{prefix}' ≠ '{title}')"
