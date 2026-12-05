"""Charts, This week, the demo family and the public front page (ADR 0039).

Verifies: EA-FR-VIEW-013, EA-FR-VIEW-014, EA-FR-VIEW-015, EA-FR-ADM-011, EA-FR-BRD-006
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text
from web_helpers import make_person, make_user, new_client, sign_in

from app import access, alerts, auth, demo, details, legal, overview, web, week
from app.settings import get_settings

ADMIN = "boss@example.com"
ZONE = ZoneInfo(demo.TIMEZONE)
# Mid-afternoon in Brisbane today, so last night and this morning are complete.
NOW = datetime.combine(datetime.now(ZONE).date(), time(14, 0), ZONE).astimezone(UTC)


@pytest.fixture
def boss(migrated_db, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", ADMIN)
    return make_user(migrated_db, ADMIN, "Boss", [])


def demo_people(engine, user):
    with engine.begin() as conn:
        demo.make_demo(conn, user, NOW)
    with engine.connect() as conn:
        people = access.people_for(conn, user.id)
    return {p.display_name: p for p in people}


# ---------- working out nights ----------


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), ZONE)


def busy(start: datetime, minutes: int) -> list[datetime]:
    """A moment every 5 minutes: one spell of activity."""
    return [start + timedelta(minutes=m) for m in range(0, minutes + 1, 5)]


def test_a_night_has_a_bedtime_wake_ups_and_a_getting_up():
    day = date(2026, 12, 5)
    evening = busy(at(day - timedelta(days=1), 19), 150)  # until 9:30 pm, then quiet
    wakes = [at(day, 1, 10), at(day, 1, 12), at(day, 3, 0)]  # two separate times awake
    morning = busy(at(day, 6, 50), 60)
    found = week.night(sorted(evening + wakes + morning), day, ZONE)
    assert found.bed == at(day - timedelta(days=1), 21, 30)
    assert found.up == at(day, 6, 50)
    assert found.wakes == 2


def test_a_night_without_data_or_without_getting_up_is_not_guessed():
    day = date(2026, 12, 5)
    assert week.night([], day, ZONE) == week.Night(None, None, None)
    evening = busy(at(day - timedelta(days=1), 19), 120)
    only_bed = week.night(evening + [at(day, 2)], day, ZONE)
    assert only_bed.bed is not None and only_bed.up is None and only_bed.wakes is None
    assert len(week.spells(busy(at(day, 9), 60) + busy(at(day, 11), 10))) == 2


# ---------- the demo family ----------


def test_the_admin_makes_a_demo_family_that_never_alerts(migrated_db, boss):
    client = new_client()
    csrf = sign_in(client, migrated_db, boss)
    assert "Create or refresh the demo family" in client.get("/admin").text
    assert client.post("/admin/demo", data={"csrf": csrf}).headers["location"] == "/people"
    with migrated_db.connect() as conn:
        household = conn.execute(text("SELECT id, name, demo FROM households")).one()
        assert household.demo and household.name == "Demo family"
        assert [m.role for m in auth.list_members(conn, household.id)] == ["owner"]
        names = conn.execute(text("SELECT display_name FROM people ORDER BY display_name")).scalars().all()
        assert names == ["Dad", "Mum"]
        assert conn.execute(text("SELECT count(*) FROM minute_summary")).scalar() > 1000
        assert alerts.people_to_check(conn) == []  # demo households are never checked
    assert "Demo" in client.get("/admin").text
    # Making it again refreshes the sample data; it doesn't add a second family.
    assert client.post("/admin/demo", data={"csrf": csrf}).status_code == 303
    with migrated_db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM households")).scalar() == 1
    assert client.post("/admin/demo", data={"csrf": "wrong"}).status_code == 403


def test_a_non_admin_cant_make_a_demo(migrated_db, boss):
    household, _, _ = make_person(migrated_db, "Nan")
    owner = make_user(migrated_db, "grandson@example.com", "Grandson", [(household, "owner")])
    client = new_client()
    csrf = sign_in(client, migrated_db, owner)
    assert client.post("/admin/demo", data={"csrf": csrf}).status_code == 404


def test_the_demo_week_shows_mums_restless_night(migrated_db, boss):
    people = demo_people(migrated_db, boss)
    with migrated_db.connect() as conn:
        mum = week.week(conn, people["Mum"], NOW)
        dad = week.week(conn, people["Dad"], NOW)
    assert mum[0].label == "Today" and len(mum) == overview.DAYS_SHOWN
    assert mum[0].wakes == 5  # usually once; five times last night
    # The oldest day is left out: the evening before it is older than the data kept, so its night can be misread.
    assert all(d.wakes is None or d.wakes <= 2 for d in mum[1:-1])
    assert all(d.wakes is None or d.wakes <= 1 for d in dad[:-1])
    assert mum[0].up is not None and mum[1].bed is not None and mum[0].steps > 0


# ---------- pages ----------


def test_charts_this_week_and_the_overview_sparkline(migrated_db, boss):
    people = demo_people(migrated_db, boss)
    client = new_client()
    sign_in(client, migrated_db, boss)
    mum = people["Mum"].id
    readings = client.get(f"/people/{mum}/readings").text
    for title in ["Through the day", "Steps", "Screen turned on", "Moving about", "Light", "Movement", "Battery"]:
        assert title in readings, title
    page = client.get(f"/people/{mum}/week")
    assert page.status_code == 200
    for expected in ["This week", "Got up", "Went to bed", "Woke in the night", "Show as a table"]:
        assert expected in page.text, expected
    assert f'href="/people/{mum}/week"' in client.get(f"/people/{mum}").text
    with migrated_db.connect() as conn:
        statuses = overview.overview(conn, list(people.values()), [], NOW, get_settings(), "Boss")
    assert all(len(s.spark) == 24 and max(s.spark) == 1 for s in statuses)


def test_charts_from_rows():
    row = details.Row(start=datetime(2026, 12, 5, 9), steps=300, screen_on=2, light=500.0, motion=1.0, battery=0.5)
    charts = {c.title: c for c in details.day_charts([row])}
    assert charts["Steps"].heights[9] == 1 and charts["Steps"].values[9] == "300"
    assert charts["Steps"].values[10] == ""  # nothing sent at 10 am
    assert 0.8 < charts["Light"].heights[9] < 1 and "Bright" in charts["Light"].values[9]
    assert charts["Movement"].heights[9] == 0.5 and charts["Battery"].values[9] == "50%"


def test_a_visitor_sees_what_it_is_and_how_to_join(migrated_db):
    page = new_client().get("/")
    assert page.status_code == 200
    for expected in ["How it works", "Join the pilot", 'href="/signin"', "call 000", 'href="/privacy"']:
        assert expected in page.text, expected
    assert legal.TERMS_VERSION == "2026-12-05"
    assert web.TEMPLATES.env.filters["zip"] is zip
