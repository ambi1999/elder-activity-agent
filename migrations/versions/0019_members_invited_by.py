"""Who invited each member, for the admin's family page (ADR 0046).

Recorded from now on: the admin who created the family, for its first owner, or
the owner who invited them. Members from before stay empty ("Not recorded").

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-13
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add members.invited_by."""
    op.execute("ALTER TABLE members ADD COLUMN invited_by uuid REFERENCES users(id) ON DELETE SET NULL")
    op.execute(
        "COMMENT ON COLUMN members.invited_by IS 'Who added them: the admin who created the family, or the owner "
        "who invited them. Empty for members from before 13 Dec 2026, or if that user was deleted.'"
    )


def downgrade() -> None:
    """Remove members.invited_by."""
    op.execute("ALTER TABLE members DROP COLUMN invited_by")
