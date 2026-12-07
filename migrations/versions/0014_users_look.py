"""The look each user chose for the web app (ADR 0042).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-07
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add users.look, empty for everyone: they get the site's look (web.look) until they choose."""
    op.execute("""
        ALTER TABLE users ADD COLUMN look text
            CONSTRAINT users_look_known CHECK (look IN ('clear', 'big', 'navy', 'classic'))
    """)
    op.execute(
        "COMMENT ON COLUMN users.look IS 'How the web app looks for this user, chosen in Settings: clear, big, "
        "navy or classic. Empty: the site''s default (web.look).'"
    )


def downgrade() -> None:
    """Remove users.look; everyone gets the site's look."""
    op.execute("ALTER TABLE users DROP COLUMN look")
