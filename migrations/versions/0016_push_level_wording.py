"""Describe the urgent level as Android shows it (ADR 0043): no table or data changes.

Android keeps an urgent alert in the notification list rather than on screen, so
the column's description no longer says "stays on screen until tapped".

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-09
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Reword alert_contacts.push_level's description."""
    op.execute(
        "COMMENT ON COLUMN alert_contacts.push_level IS 'For push: urgent (sound and a strong vibration, sent as "
        "high priority), normal, or quiet (no sound).'"
    )


def downgrade() -> None:
    """Restore the earlier description."""
    op.execute(
        "COMMENT ON COLUMN alert_contacts.push_level IS 'For push: urgent (sound, stays on screen until tapped), "
        "normal, or quiet (no sound).'"
    )
