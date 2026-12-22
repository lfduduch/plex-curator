from datetime import date
from backend.discover_client import (
    classify_movie_release_channel,
    compute_recommendation_score,
    format_upcoming_date_pt,
    parse_plex_ratings,
)


def test_parse_imdb_and_rotten_tomatoes_ratings():
    meta = {
        "Rating": [
            {"image": "imdb://image.rating", "type": "audience", "value": 8.6},
            {"image": "rottentomatoes://image.rating.ripe", "type": "critic", "value": 9.4},
            {"image": "rottentomatoes://image.rating.upright", "type": "audience", "value": 9.1},
        ]
    }
    parsed = parse_plex_ratings(meta)
    assert parsed["imdb"] == 8.6
    assert parsed["rt_critic"] == 94
    assert parsed["rt_audience"] == 91


def test_recommendation_score_filters_low_rated_and_rewards_affinity():
    bad = compute_recommendation_score(
        ratings={"imdb": 5.4, "rt_critic": 38, "rt_audience": 42},
        genre_overlap=2,
        from_seed_match=True,
        year=2025,
    )
    assert bad is None

    great_match = compute_recommendation_score(
        ratings={"imdb": 8.5, "rt_critic": 93, "rt_audience": 90},
        genre_overlap=2,
        from_seed_match=True,
        year=2025,
    )
    great_generic = compute_recommendation_score(
        ratings={"imdb": 8.5, "rt_critic": 93, "rt_audience": 90},
        genre_overlap=0,
        from_seed_match=False,
        year=2015,
    )
    assert great_match is not None and great_generic is not None
    assert great_match > great_generic


def test_format_upcoming_date_pt():
    ref = date(2026, 12, 21)
    assert format_upcoming_date_pt("2026-12-22", today=ref) == ("22 dez", "Amanhã", 1)
    assert format_upcoming_date_pt("2026-12-25", today=ref) == ("25 dez", "Em 4 dias", 4)
    assert format_upcoming_date_pt("2027-01-13", today=ref) == ("13 jan 2027", "Em 23 dias", 23)


def test_classify_movie_release_channel_cinema_vs_vod():
    # Cinema tickets -> Cinemas
    ch, lbl, prov = classify_movie_release_channel(
        jw_offers=[{"monetizationType": "CINEMA", "package": {"clearName": "Fandango"}}],
        jw_upcoming=[],
        studios=["Sony Pictures"],
    )
    assert ch == "cinema"
    assert "Cinemas" in lbl
    assert prov is None

    # Upcoming Netflix release -> VOD · Netflix
    ch2, lbl2, prov2 = classify_movie_release_channel(
        jw_offers=[],
        jw_upcoming=[{"releaseDate": "2027-01-15", "package": {"clearName": "Netflix"}}],
        studios=["Genre Films", "Netflix"],
    )
    assert ch2 == "vod"
    assert lbl2 == "📺 VOD · Netflix"
    assert prov2 == "Netflix"

    # Physical bookstore pre-order (Barnes & Noble) alongside CINEMA tickets -> still Cinemas
    ch4, lbl4, _ = classify_movie_release_channel(
        jw_offers=[
            {"monetizationType": "BUY", "package": {"clearName": "Barnes & Noble"}},
            {"monetizationType": "CINEMA", "package": {"clearName": "Fandango"}},
        ],
        jw_upcoming=[],
        studios=[],
    )
    assert ch4 == "cinema"
    assert "Cinemas" in lbl4

    # Studio fallback when JustWatch has no offers yet
    ch3, lbl3, _ = classify_movie_release_channel([], [], ["Paramount Pictures"])
    assert ch3 == "cinema"
    assert "Cinemas" in lbl3


def test_sort_explore_items_modes():
    from backend.discover_client import sort_explore_items

    sample = [
        {"title": "Zodiac", "year": 2007, "match_score": 82.0, "hype": False, "ratings": {"imdb": 7.7, "rt_critic": 90}},
        {"title": "Arrival", "year": 2016, "match_score": 88.0, "hype": True, "ratings": {"imdb": 7.9, "rt_critic": 94}},
        {"title": "Dune: Part Two", "year": 2024, "match_score": 95.0, "hype": True, "ratings": {"imdb": 8.6, "rt_critic": 92}},
    ]
    assert [x["title"] for x in sort_explore_items(sample, "alpha")] == ["Arrival", "Dune: Part Two", "Zodiac"]
    assert [x["title"] for x in sort_explore_items(sample, "year")] == ["Dune: Part Two", "Arrival", "Zodiac"]
    assert [x["title"] for x in sort_explore_items(sample, "rating")] == ["Dune: Part Two", "Arrival", "Zodiac"]
    assert [x["title"] for x in sort_explore_items(sample, "latest")] == ["Dune: Part Two", "Arrival", "Zodiac"]
    assert [x["title"] for x in sort_explore_items(sample, "trending")][0] == "Dune: Part Two"


def test_pick_matching_discover_candidate_never_returns_unrelated_movie():
    from backend.discover_client import pick_matching_discover_candidate

    unrelated_results = [
        {"ratingKey": "5d776f2dfb0d55001f5d978f", "title": "Paulo Autran - O Senhor dos Palcos", "year": 2017},
        {"ratingKey": "5d7760000000000000000001", "title": "O Senhor da Guerra", "year": 2005},
    ]
    # Portuguese title with no real match in English search -> MUST return None (not Paulo Autran!)
    assert (
        pick_matching_discover_candidate(
            candidates=unrelated_results,
            target_titles=["O Senhor dos Anéis: A Sociedade do Anel"],
            target_year=2001,
        )
        is None
    )

    # Exact match with originalTitle + year -> returns exact Discover ratingKey
    good_results = [
        {"ratingKey": "5d776f2dfb0d55001f5d978f", "title": "Paulo Autran - O Senhor dos Palcos", "year": 2017},
        {
            "ratingKey": "5d776825880197001ec9038e",
            "title": "The Lord of the Rings: The Fellowship of the Ring",
            "year": 2001,
        },
    ]
    assert (
        pick_matching_discover_candidate(
            candidates=good_results,
            target_titles=["The Lord of the Rings: The Fellowship of the Ring", "O Senhor dos Anéis: A Sociedade do Anel"],
            target_year=2001,
        )
        == "5d776825880197001ec9038e"
    )


def test_parse_justwatch_popular_node_extracts_pt_title_original_title_and_1440_backdrop():
    from backend.discover_client import parse_justwatch_popular_node

    node = {
        "id": "tm12345",
        "objectType": "MOVIE",
        "content": {
            "title": "A Odisseia",
            "originalTitle": "The Odyssey",
            "originalReleaseYear": 2026,
            "shortDescription": "Adaptação épica dirigida por Christopher Nolan.",
            "posterUrl": "/poster/347364107/{profile}/a-odisseia.{format}",
            "backdrops": [{"backdropUrl": "/backdrop/348440200/{profile}/a-odisseia.{format}"}],
            "genres": [{"translation": "Ação"}, {"translation": "Aventura"}],
            "externalIds": {"imdbId": "tt33764258"},
            "scoring": {"imdbScore": 8.3, "tomatoMeter": 94},
        },
    }
    parsed = parse_justwatch_popular_node(node, current_year=2026)
    assert parsed is not None
    assert parsed["title"] == "A Odisseia"
    assert parsed["original_title"] == "The Odyssey"
    assert parsed["imdb_id"] == "tt33764258"
    assert parsed["poster_url"] == "https://images.justwatch.com/poster/347364107/s592/a-odisseia.jpg"
    assert parsed["art_url"] == "https://images.justwatch.com/backdrop/348440200/s1440/a-odisseia.jpg"
    assert parsed["ratings"]["imdb"] == 8.3
    assert parsed["ratings"]["rt_critic"] == 94



