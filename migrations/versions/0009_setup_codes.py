"""Setup codes for adding a phone remotely, and who added each phone (ADR 0035).

- devices.setup_code_hash: SHA-256 hash of the phone's one-time setup code (the
  code itself is never stored). The family sends the code or its link to the
  phone; the app swaps it for a token (POST /v1/setup/claim). Emptied when the
  code is used or replaced.
- devices.added_by: the user who added the phone, emailed when it connects.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-03
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

DESCRIPTIONS = {
    ("devices", "setup_code_hash"): "SHA-256 hash of the pending phone's one-time setup code (never the code). "
    "Empty once the code is used or replaced, and for phones added another way.",
    ("devices", "added_by"): "The user who added the phone; emailed when it connects. "
    "Empty for phones added from the command line or if the user was deleted.",
}


def _quote(text: str) -> str:
    """A SQL string literal. The descriptions are constants in this file, never user input."""
    return "'" + text.replace("'", "''") + "'"


def upgrade() -> None:
    """Add the setup code hash and who added the phone."""
    op.execute("""
        ALTER TABLE devices
            ADD COLUMN setup_code_hash text UNIQUE,
            ADD COLUMN added_by uuid REFERENCES users(id) ON DELETE SET NULL
    """)
    for (table, column), meaning in DESCRIPTIONS.items():
        op.execute(f"COMMENT ON COLUMN {table}.{column} IS {_quote(meaning)}")


def downgrade() -> None:
    """Remove them."""
    op.execute("ALTER TABLE devices DROP COLUMN added_by, DROP COLUMN setup_code_hash")
