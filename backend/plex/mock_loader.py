from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from backend.db.schema import DEFAULT_DB_PATH, upsert_media_items

MOCK_FIXTURE_PATH = Path(__file__).with_name("mock_library.json")


def is_read_only_enabled() -> bool:
    """Enforce PLEX_READ_ONLY=true by default."""
    raw = os.getenv("PLEX_READ_ONLY", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def load_mock_fixture(fixture_path: Path | str = MOCK_FIXTURE_PATH) -> list[dict[str, Any]]:
    """Load the local realistic 40-movie mock dataset."""
    path = Path(fixture_path)
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, list):
        raise ValueError("Mock fixture must contain a JSON array of media items.")
    return data


def sync_mock_to_db(
    db_path: Path | str = DEFAULT_DB_PATH,
    fixture_path: Path | str = MOCK_FIXTURE_PATH,
) -> dict[str, int]:
    """Upsert the mock dataset into SQLite without contacting any Plex server."""
    items = load_mock_fixture(fixture_path)
    return upsert_media_items(db_path, items)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load Plex Curator mock library into SQLite.")
    parser.add_argument(
        "--mock",
        action="store_true",
        required=True,
        help="Populate SQLite from the bundled 40-movie mock fixture.",
    )
    parser.add_argument(
        "--db",
        default=os.getenv("SQLITE_DB_PATH", str(DEFAULT_DB_PATH)),
        help="Target SQLite database path.",
    )
    args = parser.parse_args(argv)

    result = sync_mock_to_db(args.db)
    print(json.dumps({"mode": "mock", "read_only": is_read_only_enabled(), **result}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
