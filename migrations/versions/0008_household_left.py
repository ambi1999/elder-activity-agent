"""Households that have left, and deleting households from the admin pages (ADR 0034).

- households.left_on: the day the admin recorded that the household left the
  service. Leaving also stops it (no alerts). Its information is deleted
  ``privacy.delete_after_left_days`` (90) days later: the admin list shows
  "Delete due", and the admin deletes it (nothing is deleted automatically).
- admin_events.action gains "left", "rejoined" and "deleted". A deleted
  household's events stay, with its name, as the record of what was done.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-30
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

OLD_ACTIONS = "'created', 'paid_until', 'stopped', 'resumed'"
NEW_ACTIONS = OLD_ACTIONS + ", 'left', 'rejoined', 'deleted'"

DESCRIPTIONS = {
    ("households", "left_on"): "Day an admin recorded that the household left the service (it is also stopped). "
    "Its information is deleted privacy.delete_after_left_days later. Empty while it is a customer.",
    ("admin_events", "action"): "created, paid_until, stopped, resumed, left, rejoined or deleted.",
}


def _quote(text: str) -> str:
    """A SQL string literal. The descriptions are constants in this file, never user input."""
    return "'" + text.replace("'", "''") + "'"


def _actions(allowed: str) -> None:
    op.execute(f"""
        ALTER TABLE admin_events
            DROP CONSTRAINT admin_events_action_check,
            ADD CONSTRAINT admin_events_action_check CHECK (action IN ({allowed}))
    """)


def upgrade() -> None:
    """Add the day a household left, and the new admin actions."""
    op.execute("ALTER TABLE households ADD COLUMN left_on date")
    _actions(NEW_ACTIONS)
    for (table, column), meaning in DESCRIPTIONS.items():
        op.execute(f"COMMENT ON COLUMN {table}.{column} IS {_quote(meaning)}")


def downgrade() -> None:
    """Remove them. The history of leaving, rejoining and deleting is removed with them."""
    op.execute("DELETE FROM admin_events WHERE action IN ('left', 'rejoined', 'deleted')")
    _actions(OLD_ACTIONS)
    op.execute("COMMENT ON COLUMN admin_events.action IS " + _quote("created, paid_until, stopped or resumed."))
    op.execute("ALTER TABLE households DROP COLUMN left_on")
