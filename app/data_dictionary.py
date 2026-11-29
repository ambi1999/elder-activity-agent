"""The data dictionary: every table and column with its description (EA-NFR-MNT-004).

Descriptions live in the database itself, as COMMENT ON, written by the
migration that adds each table or column. Database tools show them next to the
data. This module reads them back and renders docs/data-dictionary.md, so the
page is generated, never typed, and can't drift from the database.

To regenerate the page after a migration: uv run --env-file .env python scripts/make_data_dictionary.py
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection

# Alembic's own bookkeeping table: not part of the data model.
IGNORED_TABLES = ("alembic_version",)

_QUERY = """
    SELECT c.relname                              AS table_name,
           obj_description(c.oid, 'pg_class')     AS table_description,
           a.attname                              AS column_name,
           format_type(a.atttypid, a.atttypmod)   AS data_type,
           a.attnotnull                           AS required,
           col_description(c.oid, a.attnum)       AS column_description
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_attribute a ON a.attrelid = c.oid
    WHERE n.nspname = 'public' AND c.relkind = 'r'
      AND a.attnum > 0 AND NOT a.attisdropped
    ORDER BY c.relname, a.attnum
"""


@dataclass
class Column:
    """One column, in the order the database keeps them.

    Attributes:
        name: Column name.
        data_type: Postgres type, such as "timestamp with time zone".
        required: True if the column can't be empty (NOT NULL).
        description: Its COMMENT, or None if it has none.
    """

    name: str
    data_type: str
    required: bool
    description: str | None


@dataclass
class Table:
    """One table and its columns.

    Attributes:
        name: Table name.
        description: Its COMMENT, or None if it has none.
        columns: Its columns.
    """

    name: str
    description: str | None
    columns: list[Column] = field(default_factory=list)


def read_schema(conn: Connection) -> list[Table]:
    """Every table in the public schema with its columns and descriptions, sorted by table name."""
    from sqlalchemy import text  # imported here so render() works without the database packages

    tables: dict[str, Table] = {}
    for row in conn.execute(text(_QUERY)).mappings():
        if row["table_name"] in IGNORED_TABLES:
            continue
        table = tables.setdefault(row["table_name"], Table(row["table_name"], row["table_description"]))
        table.columns.append(
            Column(row["column_name"], row["data_type"], bool(row["required"]), row["column_description"])
        )
    return list(tables.values())


def missing_descriptions(tables: list[Table]) -> list[str]:
    """Tables and columns with no description, as "table" or "table.column"."""
    missing = [t.name for t in tables if not t.description]
    missing += [f"{t.name}.{c.name}" for t in tables for c in t.columns if not c.description]
    return missing


def _cell(text: str | None) -> str:
    """Text that is safe inside a Markdown table cell."""
    return (text or "").replace("|", "\\|").replace("\n", " ")


def render(tables: list[Table]) -> str:
    """docs/data-dictionary.md for these tables."""
    lines = [
        "# Data dictionary",
        "",
        "Every table and column in the database, with what it holds. **Generated, don't edit:** the",
        "descriptions are `COMMENT ON` statements in the migrations (`migrations/versions/`), and this page is",
        "rebuilt from a migrated database with `uv run --env-file .env python scripts/make_data_dictionary.py`.",
        "`tests/test_data_dictionary.py` fails if a table or column has no description or this page is out of date.",
        "",
        "Times are UTC unless a description says otherwise; the web app shows them in each person's time zone.",
        "**Required** means the column can't be empty.",
        "",
        "| Table | What one row is |",
        "|---|---|",
    ]
    lines += [f"| [{t.name}](#{t.name.replace('_', '-')}) | {_cell(t.description)} |" for t in tables]
    for table in tables:
        lines += ["", f"## {table.name}", "", _cell(table.description), ""]
        lines += ["| Column | Type | Required | Description |", "|---|---|---|---|"]
        lines += [
            f"| `{c.name}` | {c.data_type} | {'yes' if c.required else 'no'} | {_cell(c.description)} |"
            for c in table.columns
        ]
    return "\n".join(lines) + "\n"
