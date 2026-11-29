"""Rebuild docs/data-dictionary.md from the database's table and column descriptions (EA-NFR-MNT-004).

Run after adding or changing a migration, with the local test database running
(docker compose up -d):

  uv run --env-file .env python scripts/make_data_dictionary.py

It migrates the database named by TEST_DATABASE_URL to the latest version, reads
every table's and column's description, and writes the page. It refuses a Neon
(production) database: the page must come from the migrations, not from
whatever production happens to hold.
"""

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import db  # noqa: E402  (needs the project folder on the path first)
from app.data_dictionary import missing_descriptions, read_schema, render  # noqa: E402

OUTPUT = ROOT / "docs" / "data-dictionary.md"


def main() -> int:
    """Migrate the test database, then write the page; 1 if a description is missing."""
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        print("Set TEST_DATABASE_URL to the local test database (see CONTRIBUTING.md).")
        return 1
    if "neon.tech" in url:
        print("Refusing to use a Neon (production) database; use the local test database.")
        return 1
    url = db.normalize_url(url)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["url"] = url
    command.upgrade(cfg, "head")

    engine = create_engine(url)
    with engine.connect() as conn:
        tables = read_schema(conn)
    engine.dispose()

    OUTPUT.write_text(render(tables), encoding="utf-8")
    print(f"Wrote {OUTPUT.relative_to(ROOT)} ({len(tables)} tables)")
    missing = missing_descriptions(tables)
    if missing:
        print("No description (add COMMENT ON in the migration):\n  " + "\n  ".join(missing))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
