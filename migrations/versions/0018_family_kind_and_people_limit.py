"""A family or a care team, how many people it can look after, and the admin's defaults (ADR 0045).

- households.kind: 'family' or 'care_team' (a home care provider's nurses). The
  same pages and rules; only the words and the default limit differ.
- households.people_limit: how many people it can look after. Existing
  households get 5, or how many they already have if that's more.
- admin_settings: the defaults the admin changes on Admin, Settings.
- admin_events.action: 'limit' records a change of kind or limit.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-13
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

OLD_ACTIONS = "'created', 'paid_until', 'stopped', 'resumed', 'left', 'rejoined', 'deleted', 'review_signin'"
NEW_ACTIONS = OLD_ACTIONS + ", 'limit'"
OLD_DESCRIPTION = "created, paid_until, stopped, resumed, left, rejoined, deleted or review_signin."
NEW_DESCRIPTION = "created, paid_until, stopped, resumed, left, rejoined, deleted, review_signin or limit."

COMMENTS = [
    ("households", "kind", "family, or care_team for a home care provider's nurses: the same pages, other words."),
    ("households", "people_limit", "How many people it can look after (1 to 200). Set by an admin."),
    ("admin_settings", None, "Settings an admin changes on Admin, Settings: the default people limits (ADR 0045)."),
    ("admin_settings", "key", "family_people_limit or care_team_people_limit."),
    ("admin_settings", "value", "The setting's value: a number of people, 1 to 200."),
    ("admin_settings", "changed_at", "When an admin last changed it."),
    ("admin_settings", "changed_by", "Email address of the admin who last changed it."),
    ("admin_settings", "note", "The admin's note for that change."),
]


def _quote(text: str) -> str:
    """A SQL string literal. The texts are constants in this file, never user input."""
    return "'" + text.replace("'", "''") + "'"


def _actions(allowed: str, description: str) -> None:
    op.execute(f"""
        ALTER TABLE admin_events
            DROP CONSTRAINT admin_events_action_check,
            ADD CONSTRAINT admin_events_action_check CHECK (action IN ({allowed}))
    """)
    op.execute("COMMENT ON COLUMN admin_events.action IS " + _quote(description))


def upgrade() -> None:
    """Add the kind and limit, the defaults table and the 'limit' action."""
    op.execute("""
        ALTER TABLE households
            ADD COLUMN kind text NOT NULL DEFAULT 'family'
                CONSTRAINT households_kind_known CHECK (kind IN ('family', 'care_team')),
            ADD COLUMN people_limit integer NOT NULL DEFAULT 5
                CONSTRAINT households_people_limit_range CHECK (people_limit BETWEEN 1 AND 200)
    """)
    op.execute("""
        UPDATE households h SET people_limit = LEAST(200, GREATEST(5, (
            SELECT count(*) FROM people p WHERE p.household_id = h.id
        )))
    """)
    op.execute("""
        CREATE TABLE admin_settings (
            key         text PRIMARY KEY CHECK (key IN ('family_people_limit', 'care_team_people_limit')),
            value       integer NOT NULL CHECK (value BETWEEN 1 AND 200),
            changed_at  timestamptz,
            changed_by  text,
            note        text
        )
    """)
    op.execute(
        "INSERT INTO admin_settings (key, value) VALUES ('family_people_limit', 5), ('care_team_people_limit', 20)"
    )
    _actions(NEW_ACTIONS, NEW_DESCRIPTION)
    for table, column, comment in COMMENTS:
        target = f"TABLE {table}" if column is None else f"COLUMN {table}.{column}"
        op.execute(f"COMMENT ON {target} IS {_quote(comment)}")


def downgrade() -> None:
    """Remove them, with the 'limit' history."""
    op.execute("DELETE FROM admin_events WHERE action = 'limit'")
    _actions(OLD_ACTIONS, OLD_DESCRIPTION)
    op.execute("DROP TABLE admin_settings")
    op.execute("ALTER TABLE households DROP COLUMN kind, DROP COLUMN people_limit")
