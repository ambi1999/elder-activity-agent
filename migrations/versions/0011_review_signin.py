"""A sign-in for Google Play's app review, recorded in the admin history (ADR 0037).

- admin_events.action gains "review_signin": an admin made a one-time sign-in
  (code and link, lasting ``admin.review_signin_days``) for a household member, to
  give Google Play's reviewers of the family app. The code itself is never stored;
  the sign-in is an ordinary signin_links row.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-03
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

OLD_ACTIONS = "'created', 'paid_until', 'stopped', 'resumed', 'left', 'rejoined', 'deleted'"
NEW_ACTIONS = OLD_ACTIONS + ", 'review_signin'"

OLD_DESCRIPTION = "created, paid_until, stopped, resumed, left, rejoined or deleted."
NEW_DESCRIPTION = "created, paid_until, stopped, resumed, left, rejoined, deleted or review_signin."


def _quote(text: str) -> str:
    """A SQL string literal. The descriptions are constants in this file, never user input."""
    return "'" + text.replace("'", "''") + "'"


def _actions(allowed: str, description: str) -> None:
    op.execute(f"""
        ALTER TABLE admin_events
            DROP CONSTRAINT admin_events_action_check,
            ADD CONSTRAINT admin_events_action_check CHECK (action IN ({allowed}))
    """)
    op.execute("COMMENT ON COLUMN admin_events.action IS " + _quote(description))


def upgrade() -> None:
    """Allow the review_signin action."""
    _actions(NEW_ACTIONS, NEW_DESCRIPTION)


def downgrade() -> None:
    """Remove it, with its history."""
    op.execute("DELETE FROM admin_events WHERE action = 'review_signin'")
    _actions(OLD_ACTIONS, OLD_DESCRIPTION)
