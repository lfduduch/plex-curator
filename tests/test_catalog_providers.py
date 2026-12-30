from backend.catalog_providers import (
    _cinemeta_meta_to_card,
    _imdb_suggest_item_to_card,
    _justwatch_node_to_card,
    _tvmaze_show_to_card,
    merge_catalog_items,
)
from backend.image_optimizer import is_allowed_remote_image_url


def test_parse_black_swan_across_all_repositories_and_merge():
    jw = _justwatch_node_to_card(
        {
            "id": "tm111",
            "objectType": "MOVIE",
            "content": {
                "title": "Cisne Negro",
                "originalTitle": "Black Swan",
                "originalReleaseYear": 2010,
                "shortDescription": "Uma bailarina busca a perfeição em O Lago dos Cisnes.",
                "posterUrl": "/poster/123/{profile}/cisne-negro.{format}",
                "backdrops": [{"backdropUrl": "/backdrop/456/{profile}/cisne-negro.{format}"}],
                "genres": [{"shortName": "drm", "translation": "Drama"}, {"shortName": "trl", "translation": "Suspense"}],
                "externalIds": {"imdbId": "tt0947798"},
                "scoring": {"imdbScore": 8.0, "tomatoMeter": 85},
            },
        }
    )
    cm = _cinemeta_meta_to_card(
        {
            "imdb_id": "tt0947798",
            "name": "Black Swan",
            "releaseInfo": "2010",
            "imdbRating": "8.0",
            "genres": ["Drama", "Thriller"],
            "description": "A committed dancer struggles to maintain her sanity.",
        },
        media_type="movie",
    )
    imdb = _imdb_suggest_item_to_card(
        {
            "id": "tt0947798",
            "l": "Black Swan",
            "y": 2010,
            "qid": "movie",
            "s": "Natalie Portman, Mila Kunis",
            "i": {"imageUrl": "https://m.media-amazon.com/images/M/test._V1_.jpg"},
        }
    )

    assert jw is not None and cm is not None and imdb is not None
    merged = merge_catalog_items([[jw], [cm], [imdb]], query="Black Swan", limit=10)
    # All three sources have the same IMDb ID tt0947798 -> deduplicated into 1 rich record
    assert len(merged) == 1
    item = merged[0]
    assert item["imdb_id"] == "tt0947798"
    assert item["title"] == "Cisne Negro"
    assert item["original_title"] == "Black Swan"
    assert item["year"] == 2010
    assert item["ratings"]["imdb"] == 8.0
    assert item["ratings"]["rt_critic"] == 85
    assert item["poster_url"].startswith("https://images.justwatch.com/")
    assert item["art_url"].startswith("https://images.justwatch.com/")


def test_tvmaze_and_imdb_suggest_filter_out_non_media_and_parse_series():
    person = _imdb_suggest_item_to_card({"id": "nm0000204", "l": "Natalie Portman", "qid": "name"})
    assert person is None

    short_vid = _imdb_suggest_item_to_card({"id": "tt9999999", "l": "Behind the Scenes", "qid": "short"})
    assert short_vid is None

    show = _tvmaze_show_to_card(
        {
            "id": 44933,
            "name": "Severance",
            "premiered": "2022-02-18",
            "genres": ["Drama", "Science-Fiction", "Thriller"],
            "rating": {"average": 8.7},
            "externals": {"imdb": "tt11280740"},
            "summary": "<p>Mark leads a team of office workers.</p>",
            "image": {"original": "https://static.tvmaze.com/uploads/images/original_untouched/1.jpg"},
        }
    )
    assert show is not None
    assert show["media_type"] == "show"
    assert show["imdb_id"] == "tt11280740"
    assert show["year"] == 2022
    assert show["summary"] == "Mark leads a team of office workers."
    assert "Ficção Científica" in show["genres"]


def test_metahub_space_images_are_allowlisted_for_proxy():
    assert is_allowed_remote_image_url("https://images.metahub.space/poster/medium/tt0947798/img")
    assert is_allowed_remote_image_url("https://images.metahub.space/background/medium/tt0947798/img")
