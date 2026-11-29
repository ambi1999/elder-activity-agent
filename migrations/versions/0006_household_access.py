"""Pilot billing by hand: each household's status and paid-until date, and the admin history (ADR 0032).

- households.status: "active" or "stopped". The developer (an admin) can stop a
  household that hasn't paid: its members can still look, but nothing can be
  changed, no alerts are sent, and owners are emailed (EA-FR-ADM-004). Data is
  kept, and resuming restores everything.
- households.paid_until: the last day the household has paid for, typed by the
  admin after a bank transfer. Only a record: nothing stops automatically.
- admin_events: every admin action, with who did it, when and the admin's note.
  Rows are only ever added, never changed (EA-FR-ADM-006).

The full design (one bill per billing account, Stripe) comes with release B
(ADR 0030); paid_until then moves to the billing account.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-29
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

DESCRIPTIONS = {
    ("households", "status"): "active, or stopped by an admin (for example, not paid): members can still look, "
    "but nothing can be changed and no alerts are sent.",
    ("households", "paid_until"): "Last day the household has paid for, entered by an admin after a payment. "
    "A record only: nothing stops automatically. Empty if never entered.",
    ("admin_events", "id"): "Event ID.",
    ("admin_events", "household_id"): "The household the action was about. Empty if it has since been deleted.",
    ("admin_events", "household_name"): "The household's name at the time, kept if the household is deleted.",
    ("admin_events", "admin_email"): "Email address of the admin who did it.",
    ("admin_events", "action"): "created, paid_until, stopped or resumed.",
    ("admin_events", "detail"): "What changed, such as the new paid-until date.",
    ("admin_events", "note"): "The admin's reason, such as paid $5 by bank transfer on 1 Dec.",
    ("admin_events", "created_at"): "When it happened.",
}


def _quote(text: str) -> str:
    """A SQL string literal. The descriptions are constants in this file, never user input."""
    return "'" + text.replace("'", "''") + "'"


def upgrade() -> None:
    """Add the household status and paid-until date, and the admin history."""
    op.execute("""
        ALTER TABLE households
            ADD COLUMN status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'stopped')),
            ADD COLUMN paid_until date
    """)
    op.execute("""
        CREATE TABLE admin_events (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            household_id    uuid REFERENCES households(id) ON DELETE SET NULL,
            household_name  text NOT NULL,
            admin_email     text NOT NULL,
            action          text NOT NULL CHECK (action IN ('created', 'paid_until', 'stopped', 'resumed')),
            detail          text NOT NULL DEFAULT '',
            note            text NOT NULL CHECK (length(note) BETWEEN 1 AND 500),
            created_at      timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_admin_events_household ON admin_events (household_id, created_at DESC)")
    op.execute(
        "COMMENT ON TABLE admin_events IS "
        + _quote("Everything an admin did to a household (ADR 0032). Rows are only added, never changed.")
    )
    for (table, column), meaning in DESCRIPTIONS.items():
        op.execute(f"COMMENT ON COLUMN {table}.{column} IS {_quote(meaning)}")


def downgrade() -> None:
    """Remove the admin history and the household columns."""
    op.execute("DROP TABLE admin_events")
    op.execute("ALTER TABLE households DROP COLUMN paid_until, DROP COLUMN status")
