"""Using the phone counts as activity; the screen lighting up by itself doesn't (ADR 0041).

Verifies: EA-FR-RUL-002, EA-FR-VIEW-013
"""

from datetime import UTC, datetime, timedelta

from alert_helpers import NOW, SETTINGS, make_family
from sqlalchemy import text
from test_insight import add_minute, client_for, family  # noqa: F401 - the fixture is used by name

from app import alerts, details, rules
from app.protocol_v1 import BatchEnvelope, to_batch

T = 1_794_800_000_000


def screen(conn, device, at: datetime, value: str) -> None:
    conn.execute(
        text("INSERT INTO device_events (device_id, sensor, recorded_at, value) VALUES (:d, 'screen', :t, :v)"),
        {"d": device, "t": at, "v": value},
    )


def last_activity(engine, fam) -> datetime | None:
    with engine.connect() as conn:
        timing = alerts.get_timing(conn, fam.person.id, SETTINGS)
        return alerts.snapshot(conn, fam.person, timing, NOW).state.last_activity_at


def test_the_phone_sends_unlocked_as_a_screen_reading():
    envelope = {
        "protocol": "phone-sensor-logger/v1",
        "session_id": "s1",
        "batch_seq": 0,
        "sent_at": T,
        "timezone": "Australia/Brisbane",
        "summaries": [],
        "readings": [
            {"sensor": "screen", "t": T, "on": True},
            {"sensor": "screen", "t": T + 1, "on": True, "unlocked": True},
            {"sensor": "screen", "t": T + 2, "on": False, "unlocked": True},  # off can't be unlocked
            {"sensor": "screen", "t": T + 3, "on": False},
        ],
    }
    batch = to_batch(BatchEnvelope.model_validate(envelope), ("screen",))
    assert [e.value for e in batch.events] == ["on", "unlocked", "off", "off"]


def test_a_notification_lighting_the_screen_isnt_activity(migrated_db):
    fam = make_family(migrated_db)  # sending, but no activity
    lit = NOW - timedelta(minutes=30)
    with migrated_db.begin() as conn:
        screen(conn, fam.device_id, lit, "on")
        screen(conn, fam.device_id, lit + timedelta(seconds=10), "off")
        add_minute(conn, fam.device_id, lit, light=40.0, motion=0.05, battery=0.8)  # lying still
    assert last_activity(migrated_db, fam) is None


def test_unlocking_or_picking_up_the_phone_is_activity(migrated_db):
    fam = make_family(migrated_db)
    picked_up, unlocked = NOW - timedelta(minutes=50), NOW - timedelta(minutes=20)
    with migrated_db.begin() as conn:
        screen(conn, fam.device_id, picked_up, "on")
        add_minute(conn, fam.device_id, picked_up + timedelta(minutes=1), light=40.0, motion=1.5, battery=0.8)
    assert last_activity(migrated_db, fam) == picked_up
    with migrated_db.begin() as conn:
        screen(conn, fam.device_id, unlocked, "on")
        screen(conn, fam.device_id, unlocked + timedelta(seconds=5), "unlocked")
    # The screen turning on counts when it was unlocked soon after, and so does the unlocking.
    assert last_activity(migrated_db, fam) == unlocked + timedelta(seconds=5)
    assert SETTINGS.alerts.picked_up_motion == 0.8
    assert "walking" in rules.ACTIVE_TYPES


def test_detailed_readings_show_lit_up_but_dont_count_it(migrated_db, family):  # noqa: F811
    now = datetime.now(UTC)
    at = now - timedelta(minutes=3)
    with migrated_db.begin() as conn:
        screen(conn, family["device"], at, "on")
        add_minute(conn, family["device"], at, light=40.0, motion=0.02, battery=0.7)
    client, _ = client_for(migrated_db, family["son"])
    minutes = client.get(f"/people/{family['mum']}/readings").text.split("The last hour, minute by minute")[1]
    assert "1 lit up by itself, not counted" in minutes and "<td>No</td>" in minutes
    row = details.Row(start=at, screen_lit=2, readings=1)
    assert row.has_data and not row.active and details.screen_words(row) == "0, and 2 lit up by itself"
    assert details.Row(start=at, unlocked=1).active
