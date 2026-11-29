"""Each user's agreement to the terms and privacy policy (ADR 0033).

Users who signed up before this have no agreement recorded, so they are asked
to agree the next time they open the web app.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-29
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add the agreement columns, with their descriptions."""
    op.execute("ALTER TABLE users ADD COLUMN terms_version text, ADD COLUMN terms_accepted_at timestamptz")
    op.execute(
        "COMMENT ON COLUMN users.terms_version IS 'Date of the terms and privacy policy the user last agreed to "
        "(app/legal.py TERMS_VERSION). Empty until they agree; asked again when it changes.'"
    )
    op.execute("COMMENT ON COLUMN users.terms_accepted_at IS 'When the user agreed to that version.'")


def downgrade() -> None:
    """Remove the agreement columns."""
    op.execute("ALTER TABLE users DROP COLUMN terms_accepted_at, DROP COLUMN terms_version")
