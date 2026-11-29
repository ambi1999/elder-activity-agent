"""Every table and column is described, and docs/data-dictionary.md matches the database.

Verifies: EA-NFR-MNT-004
"""

from pathlib import Path

from app.data_dictionary import Column, Table, missing_descriptions, read_schema, render

PAGE = Path(__file__).resolve().parents[1] / "docs" / "data-dictionary.md"
FIX = "regenerate it with: uv run --env-file .env python scripts/make_data_dictionary.py"


def test_every_table_and_column_has_a_description(migrated_db):
    with migrated_db.connect() as conn:
        tables = read_schema(conn)
    # If this fails, add COMMENT ON TABLE / COMMENT ON COLUMN in the migration that adds them.
    assert missing_descriptions(tables) == []


def test_the_page_matches_the_database(migrated_db):
    with migrated_db.connect() as conn:
        expected = render(read_schema(conn))
    assert PAGE.read_text(encoding="utf-8") == expected, f"docs/data-dictionary.md is out of date; {FIX}"


def test_alembic_bookkeeping_is_left_out(migrated_db):
    with migrated_db.connect() as conn:
        names = [t.name for t in read_schema(conn)]
    assert "alembic_version" not in names
    assert "minute_summary" in names


def test_missing_descriptions_are_named():
    tables = [
        Table("a", None, [Column("x", "text", True, "Described.")]),
        Table("b", "Described.", [Column("y", "integer", False, None)]),
    ]
    assert missing_descriptions(tables) == ["a", "b.y"]


def test_pipes_and_line_breaks_cant_break_the_table():
    page = render([Table("t", "One | two\nthree", [Column("c", "text", True, "a|b")])])
    assert "One \\| two three" in page
    assert "| `c` | text | yes | a\\|b |" in page
