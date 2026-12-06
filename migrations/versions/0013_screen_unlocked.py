"""The screen's "unlocked" event (ADR 0041).

No new columns: device_events.value for the screen may now also be "unlocked",
sent by phones from 0.7.3 (protocol 1.2.0) when someone gets past the lock screen.
This updates the descriptions so the data dictionary says so.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-06
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

TABLE = (
    "Changes reported by a phone: the screen turning on or off, the phone being unlocked, "
    "and the kind of activity it detects."
)
VALUE = (
    "For screen: on, off or unlocked (someone got past the lock screen; phones from 0.7.3). "
    "For activity: still, walking, running, on_bicycle, in_vehicle, tilting or unknown."
)
OLD_TABLE = "Changes reported by a phone: the screen turning on or off, and the kind of activity it detects."
OLD_VALUE = "For screen: on or off. For activity: still, walking, running, on_bicycle, in_vehicle, tilting or unknown."


def _quote(text: str) -> str:
    """A SQL string literal. The description is a constant in this file, never user input."""
    return "'" + text.replace("'", "''") + "'"


def upgrade() -> None:
    """Describe the unlocked value."""
    op.execute("COMMENT ON TABLE device_events IS " + _quote(TABLE))
    op.execute("COMMENT ON COLUMN device_events.value IS " + _quote(VALUE))


def downgrade() -> None:
    """Put the old descriptions back. Stored "unlocked" events stay; older code ignores them."""
    op.execute("COMMENT ON TABLE device_events IS " + _quote(OLD_TABLE))
    op.execute("COMMENT ON COLUMN device_events.value IS " + _quote(OLD_VALUE))
