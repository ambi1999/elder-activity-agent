"""A phone number to call each person looked after, optional (ADR 0044).

Carers and family can call the person straight from an alert. It's entered by
an owner on the person's Details page, shown to the household's members and in
alert emails and Telegram messages, and never in phone notifications, which show
on lock screens.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-13
"""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add people.phone."""
    op.execute("""
        ALTER TABLE people ADD COLUMN phone text
            CONSTRAINT people_phone_length CHECK (char_length(phone) BETWEEN 8 AND 30)
    """)
    op.execute(
        "COMMENT ON COLUMN people.phone IS 'A phone number to call the person, as an owner typed it "
        "(tidied), such as 0412 345 678; optional. Shown to members and in alert emails and Telegram "
        "messages, never in phone notifications (ADR 0044).'"
    )


def downgrade() -> None:
    """Remove people.phone."""
    op.execute("ALTER TABLE people DROP COLUMN phone")
