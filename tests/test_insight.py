"""How Elder Activity decides, Detailed readings, one phone per person, and clearer wording (ADR 0038).

Verifies: EA-FR-VIEW-010, EA-FR-VIEW-011, EA-FR-VIEW-012, EA-FR-HH-010
"""

import re
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from alert_helpers import fakes
from sqlalchemy import text
from web_helpers import TZ, make_person, make_user, new_client, sign_in

from app import details, messages, web


@pytest.fixture
def notifiers(monkeypatch):
    fake = fakes()
    monkeypatch.setattr(web, "get_notifiers", lambda: fake)
    return fake


@pytest.fixture
def family(migrated_db):
    """Mum with a connected phone, Daughter (owner) and Son (viewer); and Dad elsewhere."""
    household, mum, device = make_person(migrated_db, "Mum")
    _, dad, _ = make_person(migrated_db, "Dad")
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", [(household, "owner")])
    son = make_user(migrated_db, "son@example.com", "Son", [(household, "viewer")])
    return {"mum": mum, "dad": dad, "device": device, "daughter": daughter, "son": son}


def client_for(migrated_db, user):
    client = new_client()
    return client, sign_in(client, migrated_db, user)


def add_minute(conn, device, at: datetime, light: float, motion: float, battery: float, charging: bool = False):
    conn.execute(
        text("""
            INSERT INTO minute_summary (device_id, minute, light_sum, light_samples, light_max, light_min,
                motion_sum, motion_samples, motion_max, motion_min, battery_level, battery_charging, battery_at,
                readings, updated_at)
            VALUES (:d, date_trunc('minute', :t), :light, 1, :light, :light, :motion, 1, :motion, :motion,
                :battery, :charging, :t, 3, now())
        """),
        {"d": device, "t": at, "light": light, "motion": motion, "battery": battery, "charging": charging},
    )


# ---------- how it decides ----------


def test_how_it_works_uses_the_persons_own_settings(migrated_db, family):
    client, csrf = client_for(migrated_db, family["daughter"])
    mum = family["mum"]
    data = {"csrf": csrf, "waking_from": "07:30", "waking_to": "21:00", "inactive_hours": "3", "silent_hours": "8"}
    assert client.post(f"/people/{mum}/alert-times", data=data).status_code == 303
    page = client.get(f"/people/{mum}/how-it-works").text
    for expected in ["7:30 am", "9:00 pm", "<b>3 hours</b>", "<b>8 hours</b>", "walking, running, cycling", "000"]:
        assert expected in page, expected
    assert "Change alert times" in page  # owners may change them
    # The Today page links to it from the status.
    assert f'href="/people/{mum}/how-it-works">Why?' in client.get(f"/people/{mum}").text


def test_how_it_works_for_viewers_and_from_help(migrated_db, family):
    client, _ = client_for(migrated_db, family["son"])
    page = client.get(f"/people/{family['mum']}/how-it-works").text
    assert "How it decides" in page and "Change alert times" not in page
    assert 'href="/how-it-works"' in client.get("/help").text
    general = client.get("/how-it-works").text
    assert "settings a new person starts with" in general
    assert client.get(f"/people/{family['dad']}/how-it-works").status_code == 404  # not their household
    assert new_client().get("/how-it-works").headers["location"] == "/signin"


# ---------- detailed readings ----------


def test_detailed_readings_show_every_sensor_in_plain_words(migrated_db, family):
    now = datetime.now(UTC)
    at = now - timedelta(minutes=3)
    with migrated_db.begin() as conn:
        add_minute(conn, family["device"], at, light=4.0, motion=1.2, battery=0.42, charging=True)
        conn.execute(
            text(
                "INSERT INTO device_events (device_id, sensor, recorded_at, value, confidence) "
                "VALUES (:d, 'activity', :t, 'walking', 90)"
            ),
            {"d": family["device"], "t": at},
        )
    client, _ = client_for(migrated_db, family["son"])  # viewers see it too
    page = client.get(f"/people/{family['mum']}/readings")
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    minutes = page.text.split("The last hour, minute by minute")[1]
    for expected in ["Dark", "(4 lux)", "Moving", "42%", "charging", "walking", "Yes"]:
        assert expected in minutes, expected
    if at.astimezone(ZoneInfo(TZ)).date() == now.astimezone(ZoneInfo(TZ)).date():
        assert "walking" in page.text.split("By hour")[1].split("The last hour")[0]
    assert f'href="/people/{family["mum"]}/readings"' in client.get(f"/people/{family['mum']}").text


def test_detailed_readings_only_for_the_days_kept(migrated_db, family):
    client, _ = client_for(migrated_db, family["daughter"])
    mum = family["mum"]
    today = datetime.now(ZoneInfo(TZ)).date()
    old = client.get(f"/people/{mum}/readings?day={(today - timedelta(days=6)).isoformat()}")
    assert old.status_code == 200 and "The last hour" not in old.text
    assert client.get(f"/people/{mum}/readings?day={(today - timedelta(days=7)).isoformat()}").status_code == 404
    assert client.get(f"/people/{mum}/readings?day=yesterday").status_code == 404
    assert client.get(f"/people/{family['dad']}/readings").status_code == 404


def test_words_for_light_and_movement():
    assert [details.light_words(x) for x in (None, 2, 50, 500)] == ["", "Dark", "Dim", "Bright"]
    assert [details.motion_words(x) for x in (None, 0.01, 0.3, 2)] == ["", "Still", "Small movements", "Moving"]
    row = details.Row(start=datetime(2026, 12, 5, 9), readings=5)
    assert row.has_data and not row.active
    row.sensed["in_vehicle"] += 1
    assert not row.active  # a vehicle isn't activity, as in the alert rules
    row.sensed["walking"] += 1
    assert row.active and row.sensed_words.startswith(("in a vehicle", "walking"))


# ---------- one phone per person ----------


def claim_and_upload(code: str) -> None:
    details_ = new_client().post("/v1/setup/claim", json={"code": code}).json()
    body = {
        "protocol": "phone-sensor-logger/v1",
        "session_id": "s-new",
        "batch_seq": 0,
        "sent_at": int(datetime.now(UTC).timestamp() * 1000),
        "timezone": TZ,
        "app": {"name": "phone-sensor-logger", "version": "0.6.1"},
        "readings": [],
        "summaries": [],
    }
    headers = {"Authorization": f"Bearer {details_['token']}"}
    assert new_client().post("/v1/readings", json=body, headers=headers).status_code == 200


def statuses(migrated_db, person):
    with migrated_db.connect() as conn:
        rows = conn.execute(
            text("SELECT name, status FROM devices WHERE person_id = :p ORDER BY created_at"), {"p": person}
        ).all()
    return [tuple(r) for r in rows]


def test_a_new_phone_replaces_the_old_one_when_it_connects(migrated_db, family, notifiers):
    client, csrf = client_for(migrated_db, family["daughter"])
    mum = family["mum"]
    phones = client.get(f"/people/{mum}/phones").text
    assert "Replace phone" in phones and "Add a phone" not in phones
    form = client.get(f"/people/{mum}/phones/add").text
    assert "This replaces Mum&#39;s phone" in form and "keeps sending until the new phone connects" in form

    page = client.post(f"/people/{mum}/phones/add", data={"csrf": csrf, "name": "New phone"}).text
    code = re.search(r'id="setup-code">([^<]+)<', page).group(1)
    assert statuses(migrated_db, mum) == [("Mum's phone", "active"), ("New phone", "pending")]
    assert "When New phone connects, Mum&#39;s phone will be removed" in client.get(f"/people/{mum}/phones").text

    claim_and_upload(code)
    assert statuses(migrated_db, mum) == [("Mum's phone", "revoked"), ("New phone", "active")]
    [(address, message)] = notifiers["email"].sent
    assert address == "daughter@example.com"
    assert "It replaces Mum's phone, which has been removed" in message.text


def test_a_second_code_replaces_a_phone_still_waiting(migrated_db, family, notifiers):
    client, csrf = client_for(migrated_db, family["daughter"])
    mum, dad = family["mum"], family["dad"]
    client.post(f"/people/{mum}/phones/add", data={"csrf": csrf, "name": "First try"})
    client.post(f"/people/{mum}/phones/add", data={"csrf": csrf, "name": "Second try"})
    assert statuses(migrated_db, mum) == [
        ("Mum's phone", "active"),
        ("First try", "revoked"),
        ("Second try", "pending"),
    ]
    # Dad's phone, in another household, is untouched.
    assert statuses(migrated_db, dad) == [("Dad's phone", "active")]


def test_the_connected_email_without_a_replacement():
    message = messages.phone_connected("Elder Activity", "Mum's phone", "Mum", "https://x/people/1")
    assert "replaces" not in message.text


# ---------- clearer words ----------


def test_a_connected_phone_without_activity_is_described_plainly(migrated_db):
    household, quiet, _ = make_person(migrated_db, "Nan", activity_minutes_ago=None)
    owner = make_user(migrated_db, "grandson@example.com", "Grandson", [(household, "owner")])
    client, _ = client_for(migrated_db, owner)
    assert "Phone connected · no activity seen yet" in client.get("/people/list").text
    page = client.get(f"/people/{quiet}").text
    assert "phone is connected, but hasn&#39;t shown any activity yet" in page
    assert "No activity in the last 2 days" not in page
    assert "you&#39;re an owner" in client.get("/settings").text
