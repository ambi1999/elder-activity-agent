"""Lowest light and motion per minute, and a description of every table and column.

- minute_summary: light_min and motion_min. Phones already send each minute's
  smallest value (protocol v1 summaries have "min"); until now it was checked
  and dropped. Phase 2 uses it to tell "lights switched on" from "lights already
  on" (EA-FR-ING-011). Rows stored before this migration have no minimum.
- COMMENT ON every table and column (EA-NFR-MNT-004). Database tools show these
  descriptions next to the data (Neon's table view, psql's describe command), and
  docs/data-dictionary.md is generated from them, so they can't drift apart.

Every later migration that adds a table or column describes it too:
tests/test_data_dictionary.py fails otherwise.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-29
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

# Table -> (what one row is, {column: what it holds}). Times are UTC unless a
# column says otherwise; the web app shows them in each person's time zone.
DESCRIPTIONS: dict[str, tuple[str, dict[str, str]]] = {
    "households": (
        "A family or care group. Everything else (people, phones, contacts, members) belongs to one household.",
        {
            "id": "Household ID.",
            "name": "A label for the household, such as Family 1. Shown to its members only.",
            "created_at": "When the household was created.",
        },
    ),
    "people": (
        "A person being looked after. They never sign in; their phone sends data for them (ADR 0024).",
        {
            "id": "Person ID.",
            "household_id": "The household this person belongs to. Deleting the household deletes the person.",
            "display_name": "A nickname, such as Mum, not a full name (ADR 0022).",
            "timezone": "IANA time zone, such as Australia/Brisbane. Waking hours and daily views use it.",
            "created_at": "When the person was added.",
        },
    ),
    "devices": (
        "A phone that sends data, linked to one person. Only a hash of its token is stored (ADR 0011).",
        {
            "id": "Device ID.",
            "name": "A label for the phone, such as Mum's phone.",
            "timezone": "Time zone given when the phone was registered (Sensor Logger adapter). "
            "Protocol v1 batches carry their own time zone.",
            "token_hash": "SHA-256 hash of the phone's device token. The token itself is never stored.",
            "created_at": "When the phone was added.",
            "last_seen_at": "When the phone's last batch was accepted. Used for the phone-not-sending alert.",
            "revoked_at": "When the phone was removed. Its token stops working from then on.",
            "person_id": "The person this phone belongs to. Empty only for phones registered before households.",
            "status": "pending (setup code made, first upload not yet arrived), active, or revoked.",
            "pending_expires_at": "For a pending phone: when its setup code stops working if no batch has "
            "arrived. Empty for other phones.",
        },
    ),
    "ingested_batches": (
        "Batches already processed, so a batch a phone sends twice is stored once (EA-FR-ING-005).",
        {
            "device_id": "The phone that sent the batch.",
            "session_id": "The phone's recording session the batch belongs to.",
            "batch_seq": "The batch's number within its session. With device and session, identifies the batch.",
            "reading_count": "How many readings and summaries the batch contained, including ignored ones.",
            "received_at": "When the batch was accepted.",
        },
    ),
    "step_readings": (
        "The phone's step counter, as raw running totals. Steps per minute or hour are worked out in queries.",
        {
            "device_id": "The phone that counted the steps.",
            "session_id": "The recording session. Totals restart at 0 in each session and when the phone restarts.",
            "recorded_at": "When the phone read its step counter.",
            "steps_total": "The counter's running total at that moment. Steps in a period = the increase.",
        },
    ),
    "minute_summary": (
        "One row per phone per minute, combining light, motion and battery. Totals and counts are stored "
        "instead of averages, so a minute that arrives in several batches stays exact (ADR 0013).",
        {
            "device_id": "The phone the readings came from.",
            "minute": "Start of the minute, in UTC.",
            "light_sum": "Total of the light readings in this minute, in lux. Average = light_sum / light_samples.",
            "light_samples": "How many light readings were added together.",
            "light_max": "Brightest light reading in this minute, in lux. Empty when there were none.",
            "battery_level": "Battery charge from 0 to 1 (0.23 = 23%), from the newest battery reading in this minute.",
            "battery_charging": "Whether the phone was charging at that battery reading.",
            "battery_at": "Exact time of that battery reading, so the newest one wins whatever the batch order.",
            "readings": "How many items from all sensors went into this minute. Shows how busy it was.",
            "updated_at": "When this row last changed.",
            "motion_sum": "Total of the movement readings (acceleration without gravity, m/s²). "
            "Average = motion_sum / motion_samples.",
            "motion_samples": "How many movement readings were added together.",
            "motion_max": "Strongest movement reading in this minute, in m/s². Empty when there were none.",
            "light_min": "Darkest light reading in this minute, in lux. Empty when there were none, and for "
            "minutes stored before migration 0005.",
            "motion_min": "Smallest movement reading in this minute, in m/s². Empty when there were none, and for "
            "minutes stored before migration 0005.",
        },
    ),
    "device_events": (
        "Changes reported by a phone: the screen turning on or off, and the kind of activity it detects.",
        {
            "device_id": "The phone that reported the change.",
            "sensor": "screen or activity.",
            "recorded_at": "When the change happened.",
            "value": "For screen: on or off. For activity: still, walking, running, on_bicycle, in_vehicle, "
            "tilting or unknown.",
            "confidence": "For activity: how sure the phone was, 0 to 100. Empty for screen.",
        },
    ),
    "alert_contacts": (
        "Who is told about a household's alerts, and how (ADR 0026). A contact gets messages once confirmed.",
        {
            "id": "Contact ID.",
            "household_id": "The household whose alerts this contact receives.",
            "display_name": "The contact's name as shown in messages and the web app, such as Daughter.",
            "channel": "email or telegram.",
            "address": "The email address, or the Telegram chat ID once the contact has pressed Start.",
            "confirmed_at": "When the contact confirmed the address. Empty until then; no messages are sent before.",
            "link_token_hash": "Hash of the one-time link that confirms the address or links the Telegram chat.",
            "link_expires_at": "When that link stops working.",
            "quiet_from": "Start of the contact's quiet time, local time in the person's time zone. "
            "Messages wait until it ends.",
            "quiet_to": "End of the contact's quiet time. Set together with quiet_from, or neither.",
            "created_at": "When the contact was added.",
        },
    ),
    "alert_settings": (
        "When to raise alerts for one person. A person without a row uses the defaults in config/settings.toml.",
        {
            "person_id": "The person these settings are for.",
            "waking_from": "Start of the person's usual waking hours, local time. No-activity alerts only "
            "count time inside waking hours.",
            "waking_to": "End of the person's usual waking hours, local time.",
            "inactive_hours": "Hours of waking time without activity, while the phone is sending, before a "
            "no-activity alert.",
            "silent_hours": "Hours without any data from the phone before a phone-not-sending alert.",
            "updated_at": "When these settings last changed.",
        },
    ),
    "alerts": (
        "One row per alert, from open through acknowledged to resolved. At most one unresolved alert per "
        "person and rule.",
        {
            "id": "Alert ID.",
            "person_id": "The person the alert is about.",
            "rule": "Which rule raised it: inactivity (no activity) or phone_silent (phone not sending).",
            "status": "open, acknowledged (someone is checking) or resolved.",
            "since": "What the rule saw: the last activity (inactivity) or the last data from the phone "
            "(phone_silent).",
            "explanation": "The plain-words message sent to contacts.",
            "explained_by": "Who wrote the explanation: llm (Gemini) or template (when the LLM wasn't used).",
            "opened_at": "When the alert was raised.",
            "acknowledged_at": "When someone tapped I'm checking.",
            "acknowledged_by": "Name of who tapped I'm checking, as shown to the others.",
            "resolved_at": "When the cause went away and the alert closed.",
            "resends": "How many times the alert has been sent again because nobody acknowledged it.",
        },
    ),
    "alert_deliveries": (
        "Every message for an alert: sent, deferred (quiet time) or failed. Used to resend and retry.",
        {
            "id": "Delivery ID.",
            "alert_id": "The alert this message is about.",
            "contact_id": "Who the message was for.",
            "kind": "opened, resend, acknowledged or resolved: which moment in the alert's life it reports.",
            "result": "sent, deferred (waiting for the contact's quiet time to end) or failed.",
            "ack_token_hash": "Hash of the one-time I'm checking link in an email. Empty for other messages.",
            "created_at": "When the message was sent, deferred or failed.",
        },
    ),
    "users": (
        "People who sign in to the web app (family members, nurses), by email address only (ADR 0025).",
        {
            "id": "User ID.",
            "email": "Email address, stored in lower case. Sign-in links are sent here.",
            "display_name": "Name shown to other members, such as Daughter.",
            "created_at": "When the user was invited.",
            "last_signin_at": "When the user last signed in. Empty if never.",
        },
    ),
    "members": (
        "Which households a user belongs to, and their role there. A nurse can belong to many (ADR 0028).",
        {
            "user_id": "The user.",
            "household_id": "The household.",
            "role": "owner (can change settings, phones, contacts and members) or viewer (can see and "
            "acknowledge alerts).",
            "created_at": "When the user was added to the household.",
        },
    ),
    "signin_links": (
        "One-time sign-in links sent by email. Only a hash of each link's token is stored.",
        {
            "token_hash": "Hash of the link's token, so a database leak can't be used to sign in.",
            "user_id": "The user the link signs in.",
            "expires_at": "When the link stops working.",
            "used_at": "When the link was used. A link works once.",
            "created_at": "When the link was made.",
        },
    ),
    "sessions": (
        "Who is signed in, one row per browser. Deleting a row signs that browser out.",
        {
            "id_hash": "Hash of the session cookie's value. The value itself is never stored.",
            "user_id": "The signed-in user.",
            "csrf_token": "Sent back in every form, so another site can't submit forms as this user.",
            "created_at": "When the user signed in on this browser.",
            "expires_at": "When the session ends and the user must sign in again.",
        },
    ),
}


def _quote(text: str) -> str:
    """A SQL string literal. The descriptions are constants in this file, never user input."""
    return "'" + text.replace("'", "''") + "'"


def upgrade() -> None:
    """Add the minimum columns, then describe every table and column."""
    op.execute("""
        ALTER TABLE minute_summary
            ADD COLUMN light_min double precision,
            ADD COLUMN motion_min double precision
    """)
    for table, (about, columns) in DESCRIPTIONS.items():
        op.execute(f"COMMENT ON TABLE {table} IS {_quote(about)}")
        for column, meaning in columns.items():
            op.execute(f"COMMENT ON COLUMN {table}.{column} IS {_quote(meaning)}")


def downgrade() -> None:
    """Remove the descriptions and the minimum columns."""
    for table, (_, columns) in DESCRIPTIONS.items():
        op.execute(f"COMMENT ON TABLE {table} IS NULL")
        for column in columns:
            if column not in ("light_min", "motion_min"):
                op.execute(f"COMMENT ON COLUMN {table}.{column} IS NULL")
    op.execute("ALTER TABLE minute_summary DROP COLUMN motion_min, DROP COLUMN light_min")
