"""Phone notifications: a family member's phone becomes an alert contact (ADR 0043).

A contact with channel 'push' is one phone of one signed-in member. Its address
is the push service's address for that phone; the two keys encrypt messages to
it. It's confirmed when it's added, because the member turned it on themselves.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-08
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

COMMENTS = {
    "channel": "email, telegram, or push (notifications on a member's phone, ADR 0043).",
    "address": "The email address, the Telegram chat ID once the contact has pressed Start, "
    "or for push the push service's address for the phone.",
    "user_id": "For push: the member whose phone this is. They turn it on and off themselves.",
    "push_p256dh": "For push: the phone browser's public key, used to encrypt each notification.",
    "push_auth": "For push: the phone browser's secret, used with push_p256dh.",
    "push_level": "For push: urgent (sound, stays on screen until tapped), normal, or quiet (no sound).",
    "push_label": "For push: which phone, such as Android or iPhone, so a member with two phones can tell them apart.",
}


def upgrade() -> None:
    """Allow push contacts, with their keys, their member and how loud they are."""
    op.execute("ALTER TABLE alert_contacts DROP CONSTRAINT alert_contacts_channel_check")
    op.execute("""
        ALTER TABLE alert_contacts
            ADD CONSTRAINT alert_contacts_channel_check CHECK (channel IN ('email', 'telegram', 'push')),
            ADD COLUMN user_id uuid REFERENCES users(id) ON DELETE CASCADE,
            ADD COLUMN push_p256dh text,
            ADD COLUMN push_auth text,
            ADD COLUMN push_level text CONSTRAINT alert_contacts_push_level_known
                CHECK (push_level IN ('urgent', 'normal', 'quiet')),
            ADD COLUMN push_label text,
            ADD CONSTRAINT alert_contacts_push_complete CHECK (
                (channel = 'push' AND num_nonnulls(user_id, push_p256dh, push_auth, push_level) = 4)
                OR (channel <> 'push' AND num_nonnulls(user_id, push_p256dh, push_auth, push_level, push_label) = 0)
            )
    """)
    op.execute("CREATE INDEX ix_alert_contacts_user ON alert_contacts (user_id) WHERE user_id IS NOT NULL")
    for column, comment in COMMENTS.items():
        quoted = comment.replace("'", "''")
        op.execute(f"COMMENT ON COLUMN alert_contacts.{column} IS '{quoted}'")


def downgrade() -> None:
    """Remove push contacts and their columns."""
    op.execute("DELETE FROM alert_contacts WHERE channel = 'push'")
    op.execute("""
        ALTER TABLE alert_contacts
            DROP CONSTRAINT alert_contacts_push_complete,
            DROP COLUMN user_id,
            DROP COLUMN push_p256dh,
            DROP COLUMN push_auth,
            DROP COLUMN push_level,
            DROP COLUMN push_label,
            DROP CONSTRAINT alert_contacts_channel_check,
            ADD CONSTRAINT alert_contacts_channel_check CHECK (channel IN ('email', 'telegram'))
    """)
    op.execute("COMMENT ON COLUMN alert_contacts.channel IS 'email or telegram.'")
    op.execute(
        "COMMENT ON COLUMN alert_contacts.address IS 'The email address, or the Telegram chat ID once the contact "
        "has pressed Start.'"
    )
