"""Demo households, with sample data, for showing Elder Activity (ADR 0039).

- households.demo: true for a household the admin made with sample readings to show
  the web app without a real phone. The alert check skips it, so it never sends or
  opens an alert, and its sample data can be made again at any time.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-05
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

DESCRIPTION = (
    "True for a demo household the admin made with sample data, to show the web app (ADR 0039). "
    "The alert check skips it."
)


def _quote(text: str) -> str:
    """A SQL string literal. The description is a constant in this file, never user input."""
    return "'" + text.replace("'", "''") + "'"


def upgrade() -> None:
    """Add households.demo."""
    op.execute("ALTER TABLE households ADD COLUMN demo boolean NOT NULL DEFAULT false")
    op.execute("COMMENT ON COLUMN households.demo IS " + _quote(DESCRIPTION))


def downgrade() -> None:
    """Remove it. Demo households become ordinary ones; delete them first if they're not wanted."""
    op.execute("ALTER TABLE households DROP COLUMN demo")
