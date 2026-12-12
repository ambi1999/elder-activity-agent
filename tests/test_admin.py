"""Admin pages for the paid pilot, what a stopped household means (ADR 0032), and leaving and deleting (ADR 0034).

Verifies: EA-FR-ADM-001, EA-FR-ADM-002, EA-FR-ADM-003, EA-FR-ADM-004, EA-FR-ADM-005, EA-FR-ADM-006,
    EA-FR-ADM-007, EA-FR-ADM-008, EA-FR-ADM-009, EA-FR-ADM-010, EA-NFR-SEC-009, EA-NFR-PRIV-006
"""

import re
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from alert_helpers import NOW, SETTINGS, fakes, local, make_family
from sqlalchemy import text
from web_helpers import LINK, make_person, make_user, new_client, sign_in

from app import admin, alerts, auth, legal, web
from app.settings import get_settings

ADMIN = "boss@example.com"


@pytest.fixture
def notifiers(monkeypatch):
    fake = fakes()
    monkeypatch.setattr(web, "get_notifiers", lambda: fake)
    return fake


@pytest.fixture
def setup(migrated_db, monkeypatch):
    """An admin (in ADMIN_EMAILS), and Mum's household with Daughter (owner) and Son (viewer)."""
    monkeypatch.setenv("ADMIN_EMAILS", f" Other@Example.com , {ADMIN.upper()} ")
    household, mum, _ = make_person(migrated_db, "Mum")
    boss = make_user(migrated_db, ADMIN, "Boss", [])
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", [(household, "owner")])
    son = make_user(migrated_db, "son@example.com", "Son", [(household, "viewer")])
    return {"household": household, "mum": mum, "boss": boss, "daughter": daughter, "son": son}


def signed_in(migrated_db, user, hours_ago: float = 0):
    """A client signed in as the user, the sign-in having happened ``hours_ago``."""
    client = new_client()
    if not hours_ago:
        return client, sign_in(client, migrated_db, user)
    started, now = datetime.now(UTC) - timedelta(hours=hours_ago), datetime.now(UTC)
    with migrated_db.begin() as conn:
        legal.record_agreement(conn, user.id, now)
        session_id = auth.create_session(conn, user.id, started, get_settings())
        session = auth.find_session(conn, session_id, now)
    assert session is not None
    client.cookies.set(web.COOKIE, session_id)
    return client, session.csrf_token


def household_row(engine, household_id):
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT status, paid_until FROM households WHERE id = :id"), {"id": household_id}
        ).one()


def events(engine, household_id):
    with engine.connect() as conn:
        return [
            tuple(r)
            for r in conn.execute(
                text(
                    "SELECT action, detail, note, admin_email FROM admin_events "
                    "WHERE household_id = :id ORDER BY created_at DESC, action"
                ),
                {"id": household_id},
            )
        ]


def admin_paths(f) -> list[tuple[str, str]]:
    h = f["household"]
    return [
        ("get", "/admin"),
        ("get", f"/admin/households/{h}"),
        ("get", "/admin/families/new"),
        ("post", f"/admin/households/{h}/paid-until"),
        ("post", f"/admin/households/{h}/stop"),
        ("post", f"/admin/households/{h}/resume"),
        ("post", f"/admin/households/{h}/left"),
        ("post", f"/admin/households/{h}/rejoined"),
        ("post", f"/admin/households/{h}/delete"),
        ("post", f"/admin/households/{h}/review-signin"),
        ("post", "/admin/families/new"),
        ("post", f"/admin/households/{h}/limit"),
        ("get", "/admin/settings"),
        ("post", "/admin/settings"),
    ]


# ---------- who can see admin pages ----------


def test_admin_emails_are_trimmed_and_case_insensitive():
    environ = {"ADMIN_EMAILS": " A@Example.com,, b@example.com "}
    assert admin.admin_emails(environ) == {"a@example.com", "b@example.com"}
    assert admin.is_admin("A@EXAMPLE.COM", environ)
    assert not admin.is_admin("c@example.com", environ)
    assert admin.admin_emails({}) == frozenset()


def test_non_admins_get_not_found_on_every_admin_page(migrated_db, setup, notifiers):
    client, csrf = signed_in(migrated_db, setup["daughter"])
    form = {"csrf": csrf, "note": "x", "confirm": "yes", "confirm_name": "Household of Mum"}
    for method, path in admin_paths(setup):
        data = form if method == "post" else None
        response = getattr(client, method)(path, data=data) if data else client.get(path)
        assert response.status_code == 404, path
    assert household_row(migrated_db, setup["household"]).status == "active"
    with migrated_db.connect() as conn:
        assert admin.find_household(conn, setup["household"]) is not None
    assert "/admin" not in client.get("/settings").text


def test_without_admin_emails_nobody_is_an_admin(migrated_db, setup, monkeypatch):
    monkeypatch.delenv("ADMIN_EMAILS")
    client, _ = signed_in(migrated_db, setup["boss"])
    assert client.get("/admin").status_code == 404


def test_signed_out_visitors_are_sent_to_sign_in(migrated_db, setup):
    response = new_client().get("/admin")
    assert response.status_code == 303
    assert response.headers["location"] == "/signin"


def test_admin_pages_need_a_recent_sign_in(migrated_db, setup):
    hours = get_settings().admin.recent_signin_hours
    old, _ = signed_in(migrated_db, setup["boss"], hours_ago=hours + 1)
    response = old.get("/admin")
    assert response.status_code == 403
    assert "Sign in again" in response.text
    fresh, _ = signed_in(migrated_db, setup["boss"], hours_ago=hours - 1)
    assert fresh.get("/admin").status_code == 200


def test_admins_see_the_admin_menu(migrated_db, setup):
    client, _ = signed_in(migrated_db, setup["boss"])
    assert 'href="/admin"' in client.get("/settings").text


# ---------- the list and one household ----------


def test_list_shows_households_and_searches_names_and_emails(migrated_db, setup):
    make_person(migrated_db, "Dad")
    client, _ = signed_in(migrated_db, setup["boss"])
    page = client.get("/admin").text
    assert "Household of Mum" in page and "Household of Dad" in page
    assert "daughter@example.com" in page
    found = client.get("/admin", params={"q": "DAUGHTER@"}).text
    assert "Household of Mum" in found and "Household of Dad" not in found
    assert "Household of Dad" in client.get("/admin", params={"q": "dad"}).text
    # % and _ are matched literally, not as wildcards.
    assert "No household matches" in client.get("/admin", params={"q": "%"}).text


def test_household_page_shows_people_members_and_history(migrated_db, setup):
    client, _ = signed_in(migrated_db, setup["boss"])
    page = client.get(f"/admin/households/{setup['household']}").text
    for expected in ["Mum", "1 phone", "daughter@example.com", "owner", "son@example.com", "viewer", "Not recorded"]:
        assert expected in page
    assert client.get("/admin/households/not-an-id").status_code == 404
    assert client.get("/admin/households/00000000-0000-0000-0000-000000000000").status_code == 404


# ---------- paid until ----------


def test_paid_until_is_recorded_with_a_note(migrated_db, setup):
    client, csrf = signed_in(migrated_db, setup["boss"])
    path = f"/admin/households/{setup['household']}/paid-until"
    response = client.post(path, data={"csrf": csrf, "paid_until": "2026-12-31", "note": " paid  $5 by transfer "})
    assert response.status_code == 303
    assert household_row(migrated_db, setup["household"]).paid_until == date(2026, 12, 31)
    assert events(migrated_db, setup["household"]) == [
        ("paid_until", "paid until 2026-12-31", "paid $5 by transfer", ADMIN)
    ]
    # Cleared with an empty date.
    client.post(path, data={"csrf": csrf, "paid_until": "", "note": "mistake"})
    assert household_row(migrated_db, setup["household"]).paid_until is None


def test_paid_until_needs_a_note_a_date_and_the_csrf_token(migrated_db, setup):
    client, csrf = signed_in(migrated_db, setup["boss"])
    path = f"/admin/households/{setup['household']}/paid-until"
    assert client.post(path, data={"csrf": csrf, "paid_until": "2026-12-31", "note": " "}).status_code == 400
    assert client.post(path, data={"csrf": csrf, "paid_until": "31/12/2026", "note": "x"}).status_code == 400
    assert client.post(path, data={"csrf": "wrong", "paid_until": "2026-12-31", "note": "x"}).status_code == 403
    assert household_row(migrated_db, setup["household"]).paid_until is None
    assert events(migrated_db, setup["household"]) == []


def test_overdue_households_are_shown_but_never_stopped_by_themselves(migrated_db, setup):
    with migrated_db.begin() as conn:
        conn.execute(text("UPDATE households SET paid_until = '2000-01-01' WHERE id = :id"), {"id": setup["household"]})
    client, _ = signed_in(migrated_db, setup["boss"])
    assert "Overdue" in client.get("/admin").text
    assert household_row(migrated_db, setup["household"]).status == "active"


# ---------- stopping and resuming ----------


def test_stopping_needs_confirmation_and_a_note(migrated_db, setup, notifiers):
    client, csrf = signed_in(migrated_db, setup["boss"])
    path = f"/admin/households/{setup['household']}/stop"
    assert client.post(path, data={"csrf": csrf, "note": "not paid"}).status_code == 400
    assert client.post(path, data={"csrf": csrf, "note": "", "confirm": "yes"}).status_code == 400
    assert household_row(migrated_db, setup["household"]).status == "active"
    assert notifiers["email"].sent == []


def test_stopping_emails_owners_and_makes_the_household_read_only(migrated_db, setup, notifiers):
    boss, csrf = signed_in(migrated_db, setup["boss"])
    path = f"/admin/households/{setup['household']}/stop"
    response = boss.post(path, data={"csrf": csrf, "note": "not paid", "confirm": "yes"})
    assert response.status_code == 303
    assert household_row(migrated_db, setup["household"]).status == "stopped"
    assert [a for a, _ in notifiers["email"].sent] == ["daughter@example.com"]  # owners only
    assert "paused" in notifiers["email"].subjects[0]
    assert "no alerts are sent" in notifiers["email"].sent[0][1].text
    assert events(migrated_db, setup["household"])[0][:3] == ("stopped", "", "not paid")

    # The owner can still look, sees why, and can't change anything.
    owner, owner_csrf = signed_in(migrated_db, setup["daughter"])
    mum = setup["mum"]
    page = owner.get(f"/people/{mum}").text
    assert "Service paused" in page
    assert "Add a phone" not in page
    refused = owner.post(
        f"/people/{mum}/alert-times",
        data={
            "csrf": owner_csrf,
            "waking_from": "07:00",
            "waking_to": "22:00",
            "inactive_hours": "3",
            "silent_hours": "6",
        },
    )
    assert refused.status_code == 403
    assert "paused" in refused.text
    assert owner.get(f"/people/{mum}/phones/add").status_code == 403
    assert "Service paused" in owner.get("/people/list").text


def test_stopping_twice_changes_nothing(migrated_db, setup, notifiers):
    client, csrf = signed_in(migrated_db, setup["boss"])
    path = f"/admin/households/{setup['household']}/stop"
    client.post(path, data={"csrf": csrf, "note": "not paid", "confirm": "yes"})
    again = client.post(path, data={"csrf": csrf, "note": "again", "confirm": "yes"})
    assert again.headers["location"].endswith("done=unchanged")
    assert len(notifiers["email"].sent) == 1
    assert len(events(migrated_db, setup["household"])) == 1


def test_resuming_restores_everything_and_emails_owners(migrated_db, setup, notifiers):
    client, csrf = signed_in(migrated_db, setup["boss"])
    base = f"/admin/households/{setup['household']}"
    client.post(f"{base}/stop", data={"csrf": csrf, "note": "not paid", "confirm": "yes"})
    assert client.post(f"{base}/resume", data={"csrf": csrf, "note": "paid"}).status_code == 303
    assert household_row(migrated_db, setup["household"]).status == "active"
    assert "working again" in notifiers["email"].subjects[-1]
    owner, _ = signed_in(migrated_db, setup["daughter"])
    assert "Service paused" not in owner.get(f"/people/{setup['mum']}").text
    assert sorted(e[0] for e in events(migrated_db, setup["household"])) == ["resumed", "stopped"]


def test_a_stopped_household_gets_no_alert_checks(migrated_db):
    family = make_family(migrated_db, activity=local(9, 5))  # inactive since 9:05, so it would alert
    with migrated_db.begin() as conn:
        conn.execute(text("UPDATE households SET status = 'stopped' WHERE id = :id"), {"id": family.household_id})
    totals = alerts.check_all(migrated_db, NOW, SETTINGS, fakes())
    assert totals["people"] == 0 and totals["opened"] == 0
    with migrated_db.begin() as conn:
        conn.execute(text("UPDATE households SET status = 'active' WHERE id = :id"), {"id": family.household_id})
    totals = alerts.check_all(
        migrated_db, NOW, SETTINGS, fakes(), explainer=lambda *a: alerts.explain.Explanation(a[2], "template")
    )
    assert totals["opened"] == 1


# ---------- creating a family ----------


def test_creating_a_family_invites_its_owner(migrated_db, setup, notifiers):
    client, csrf = signed_in(migrated_db, setup["boss"])
    form = {
        "csrf": csrf,
        "household": "Family 4",
        "person": "Gran",
        "timezone": "Australia/Sydney",
        "owner_name": "Grandson",
        "owner_email": "Grandson@Example.com",
        "paid_until": "2026-12-31",
        "note": "pilot family",
    }
    response = client.post("/admin/families/new", data=form)
    assert response.status_code == 303
    with migrated_db.connect() as conn:
        [row] = admin.list_households(conn, "family 4")
        assert row.people == ["Gran"] and row.owners == ["grandson@example.com"]
        assert row.paid_until == date(2026, 12, 31)
        assert sorted(e.action for e in admin.history(conn, row.id)) == ["created", "paid_until"]
    [(address, message)] = notifiers["email"].sent
    assert address == "grandson@example.com"
    assert LINK.search(message.text)
    assert "Gran" in message.text


def test_a_family_can_be_created_without_a_person_and_its_owner_adds_them(migrated_db, setup, notifiers):
    # ADR 0044: the person looked after is optional; the owner is asked to add the first one.
    client, csrf = signed_in(migrated_db, setup["boss"])
    form = {
        "csrf": csrf,
        "household": "Sunrise Home Care",
        "person": "",
        "timezone": "",  # not needed without a person
        "owner_name": "Nurse Lee",
        "owner_email": "lee@example.com",
        "paid_until": "",
        "note": "care team trial",
    }
    response = client.post("/admin/families/new", data=form)
    assert response.status_code == 303
    with migrated_db.connect() as conn:
        [row] = admin.list_households(conn, "sunrise")
        assert row.people == []
    [(_, message)] = notifiers["email"].sent
    assert "add the people you look after" in message.text
    assert "the phone of each person you look after" in message.text
    assert "Nobody added yet" in client.get(f"/admin/households/{row.id}").text

    with migrated_db.connect() as conn:
        lee = auth.find_user(conn, "lee@example.com")
    assert lee is not None
    owner, _ = signed_in(migrated_db, lee)
    people = owner.get("/people").text
    assert "Add the first person you look after" in people and 'href="/people/add"' in people
    assert "Add the first person" in owner.get("/people/list").text


def test_creating_a_family_checks_every_field(migrated_db, setup, notifiers):
    client, csrf = signed_in(migrated_db, setup["boss"])
    good = {
        "csrf": csrf,
        "household": "Family 5",
        "person": "Pop",
        "timezone": "Australia/Brisbane",
        "owner_name": "Daughter",
        "owner_email": "pop@example.com",
        "paid_until": "",
        "note": "pilot",
    }
    for field, value in [
        ("household", ""),
        ("person", "x" * 61),
        ("owner_name", ""),
        ("owner_email", "not-an-email"),
        ("timezone", "Mars/Base"),
        ("paid_until", "tomorrow"),
        ("note", ""),
    ]:
        response = client.post("/admin/families/new", data={**good, field: value})
        assert response.status_code == 400, field
        assert re.search(r'class="banner red"', response.text), field
        # Only that field is marked, its message sits under it, and the list at the top links to it.
        assert response.text.count('aria-invalid="true"') == 1, field
        assert f'id="f-{field}-error"' in response.text and f'href="#f-{field}"' in response.text, field
        assert re.search(rf'id="f-{field}"[^>]*autofocus', response.text), field
    # The message names the field that is missing, and every problem is listed at once.
    response = client.post("/admin/families/new", data={**good, "household": "", "note": ""})
    assert "Enter the name, up to 60 characters" in response.text and "Please fix these 2" in response.text
    assert response.text.count('aria-invalid="true"') == 2
    with migrated_db.connect() as conn:
        assert admin.list_households(conn, "family 5") == []
    assert notifiers["email"].sent == []


# ---------- leaving and deleting (ADR 0034) ----------


def left_on(engine, household_id):
    with engine.connect() as conn:
        return conn.execute(text("SELECT left_on FROM households WHERE id = :id"), {"id": household_id}).scalar_one()


def test_delete_is_due_the_set_number_of_days_after_leaving():
    settings = get_settings()
    days = settings.privacy.delete_after_left_days
    row = admin.HouseholdRow(uuid.uuid4(), "H", "stopped", None, [], [], None, date(2027, 1, 1))
    assert row.left and row.delete_on(settings) == date(2027, 1, 1) + timedelta(days=days)
    assert not row.delete_due(date(2027, 1, 1) + timedelta(days=days - 1), settings)
    assert row.delete_due(date(2027, 1, 1) + timedelta(days=days), settings)
    staying = admin.HouseholdRow(uuid.uuid4(), "H", "active", None, [], [], None)
    assert not staying.left and staying.delete_on(settings) is None and not staying.delete_due(date.max, settings)


def test_leaving_needs_confirmation_and_a_note(migrated_db, setup, notifiers):
    client, csrf = signed_in(migrated_db, setup["boss"])
    path = f"/admin/households/{setup['household']}/left"
    assert client.post(path, data={"csrf": csrf, "note": "cancelled"}).status_code == 400
    assert client.post(path, data={"csrf": csrf, "note": "", "confirm": "yes"}).status_code == 400
    assert client.post(path, data={"csrf": "wrong", "note": "cancelled", "confirm": "yes"}).status_code == 403
    assert left_on(migrated_db, setup["household"]) is None
    assert notifiers["email"].sent == []


def test_leaving_stops_the_household_emails_owners_and_shows_when_to_delete(migrated_db, setup, notifiers):
    client, csrf = signed_in(migrated_db, setup["boss"])
    base = f"/admin/households/{setup['household']}"
    response = client.post(f"{base}/left", data={"csrf": csrf, "note": "cancelled by email", "confirm": "yes"})
    assert response.status_code == 303
    assert response.headers["location"].endswith("done=left")
    today = datetime.now(UTC).date()
    assert left_on(migrated_db, setup["household"]) == today
    assert household_row(migrated_db, setup["household"]).status == "stopped"
    [(address, message)] = notifiers["email"].sent
    assert address == "daughter@example.com"
    due = today + timedelta(days=get_settings().privacy.delete_after_left_days)
    assert "has ended" in message.subject and due.strftime("%-d %B %Y") in message.text
    [(action, detail, note, who)] = events(migrated_db, setup["household"])
    assert (action, note, who) == ("left", "cancelled by email", ADMIN)
    assert detail == f"left on {today.isoformat()}; delete due {due.isoformat()}"
    listing = client.get("/admin").text
    assert "Left" in listing and f"delete due {due.strftime('%-d %b %Y')}" in listing
    again = client.post(f"{base}/left", data={"csrf": csrf, "note": "again", "confirm": "yes"})
    assert again.headers["location"].endswith("done=unchanged")
    assert len(notifiers["email"].sent) == 1


def test_households_due_for_deletion_come_first(migrated_db, setup):
    other, _, _ = make_person(migrated_db, "Dad")
    long_ago = datetime.now(UTC).date() - timedelta(days=get_settings().privacy.delete_after_left_days)
    with migrated_db.begin() as conn:
        conn.execute(
            text("UPDATE households SET left_on = :day, status = 'stopped' WHERE id = :id"),
            {"day": long_ago, "id": other},
        )
        rows = admin.list_households(conn)
    assert rows[0].id == other
    client, _ = signed_in(migrated_db, setup["boss"])
    assert "Delete due" in client.get("/admin").text
    assert "(now)" in client.get(f"/admin/households/{other}").text


def test_undoing_left_keeps_it_stopped_and_resume_waits_for_it(migrated_db, setup, notifiers):
    client, csrf = signed_in(migrated_db, setup["boss"])
    base = f"/admin/households/{setup['household']}"
    client.post(f"{base}/left", data={"csrf": csrf, "note": "cancelled", "confirm": "yes"})
    blocked = client.post(f"{base}/resume", data={"csrf": csrf, "note": "paid"})
    assert blocked.status_code == 400 and "Undo" in blocked.text
    response = client.post(f"{base}/rejoined", data={"csrf": csrf, "note": "changed their mind"})
    assert response.headers["location"].endswith("done=rejoined")
    assert left_on(migrated_db, setup["household"]) is None
    assert household_row(migrated_db, setup["household"]).status == "stopped"
    assert client.post(f"{base}/resume", data={"csrf": csrf, "note": "paid"}).status_code == 303
    assert household_row(migrated_db, setup["household"]).status == "active"
    assert [e[0] for e in events(migrated_db, setup["household"])][:3] == ["resumed", "rejoined", "left"]
    assert (
        client.post(f"{base}/rejoined", data={"csrf": csrf, "note": "x"}).headers["location"].endswith("done=unchanged")
    )


def test_deleting_needs_the_name_typed_and_a_note(migrated_db, setup, notifiers):
    client, csrf = signed_in(migrated_db, setup["boss"])
    path = f"/admin/households/{setup['household']}/delete"
    for form in [
        {"csrf": csrf, "note": "asked", "confirm_name": "household of mum"},
        {"csrf": csrf, "note": "asked", "confirm_name": ""},
        {"csrf": csrf, "note": "", "confirm_name": "Household of Mum"},
    ]:
        assert client.post(path, data=form).status_code == 400, form
    assert client.post(path, data={"csrf": "wrong", "note": "a", "confirm_name": "Household of Mum"}).status_code == 403
    with migrated_db.connect() as conn:
        assert admin.find_household(conn, setup["household"]) is not None
    assert notifiers["email"].sent == []


def test_deleting_removes_everything_keeps_the_record_and_emails_owners(migrated_db, setup, notifiers):
    other, _, _ = make_person(migrated_db, "Dad")
    nurse = make_user(migrated_db, "nurse@example.com", "Nurse", [(setup["household"], "viewer"), (other, "viewer")])
    with migrated_db.begin() as conn:
        auth.add_member(conn, setup["boss"].id, setup["household"], "viewer")  # an admin who is also a member
    client, csrf = signed_in(migrated_db, setup["boss"])
    base = f"/admin/households/{setup['household']}"
    client.post(f"{base}/paid-until", data={"csrf": csrf, "paid_until": "2026-12-31", "note": "paid 5 AUD"})
    response = client.post(
        f"{base}/delete", data={"csrf": csrf, "note": "asked by email", "confirm_name": "Household of Mum"}
    )
    assert response.status_code == 303 and response.headers["location"] == "/admin?done=deleted"
    with migrated_db.connect() as conn:
        assert admin.find_household(conn, setup["household"]) is None
        people = list(conn.execute(text("SELECT display_name FROM people")).scalars())
        phones = list(conn.execute(text("SELECT name FROM devices")).scalars())
        readings = conn.execute(
            text("SELECT count(*) FROM device_events e JOIN devices d ON d.id = e.device_id WHERE d.name <> :dad"),
            {"dad": "Dad's phone"},
        ).scalar_one()
        emails = set(conn.execute(text("SELECT email FROM users")).scalars())
        record = conn.execute(
            text("SELECT action, household_id, household_name FROM admin_events ORDER BY created_at")
        ).all()
    assert people == ["Dad"] and phones == ["Dad's phone"] and readings == 0  # only Dad's household remains
    # Daughter and Son belonged only to Mum's household; the nurse and the admin stay.
    assert emails == {ADMIN, nurse.email}
    assert [(r[0], r[1], r[2]) for r in record] == [
        ("paid_until", None, "Household of Mum"),
        ("deleted", None, "Household of Mum"),
    ]
    assert sorted(address for address, _ in notifiers["email"].sent) == ["daughter@example.com"]
    assert "has been deleted" in notifiers["email"].subjects[-1]
    page = client.get("/admin?done=deleted").text
    assert "Household deleted" in page and "Deleted households" in page and "asked by email" in page
    # The admin was signed in throughout and still is.
    assert client.get("/admin").status_code == 200


def test_privacy_policy_shows_the_figures_from_the_settings(migrated_db, monkeypatch):
    keeping = get_settings().privacy
    page = new_client().get("/privacy").text
    assert f"within {keeping.delete_after_request_days} days" in page
    assert f"{keeping.delete_after_left_days} days later" in page
    assert f"{keeping.keep_payment_records_years} years" in page
    assert f"up to {keeping.backup_days} days" in page
    changed = keeping.model_copy(update={"delete_after_left_days": 120, "backup_days": 14})
    settings = get_settings().model_copy(update={"privacy": changed})
    monkeypatch.setattr(web, "get_settings", lambda: settings)
    page = new_client().get("/privacy").text
    assert "120 days later" in page and "up to 14 days" in page


# ---------- a sign-in for Google Play's app review (ADR 0037) ----------


def review_signin(client, csrf, household, **form):
    data = {"csrf": csrf, "email": "son@example.com", "note": "family app 1.0.0 review", **form}
    return client.post(f"/admin/households/{household}/review-signin", data=data)


def test_a_review_signin_lasts_30_days_works_once_and_is_recorded_without_its_code(migrated_db, setup):
    client, csrf = signed_in(migrated_db, setup["boss"])
    household = setup["household"]
    assert "Make a review sign-in" in client.get(f"/admin/households/{household}").text
    before = datetime.now(UTC)
    page = review_signin(client, csrf, household, email=" Son@Example.com ")
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    code = re.search(r'id="review-code">(\d{6})<', page.text).group(1)
    assert LINK.search(page.text) and "son@example.com" in page.text

    with migrated_db.connect() as conn:
        expires_at = conn.execute(
            text("SELECT expires_at FROM signin_links WHERE user_id = :user"), {"user": setup["son"].id}
        ).scalar_one()
    assert before + timedelta(days=30) <= expires_at <= datetime.now(UTC) + timedelta(days=30)
    [(action, detail, note, who)] = events(migrated_db, household)
    assert (action, note, who) == ("review_signin", "family app 1.0.0 review", ADMIN)
    assert detail == f"for son@example.com; works once until {expires_at.date().isoformat()}"
    assert code not in detail

    # Google's reviewer types the email address and the code, once.
    assert new_client().post("/signin/code", data={"email": "son@example.com", "code": code}).status_code == 303
    assert new_client().post("/signin/code", data={"email": "son@example.com", "code": code}).status_code == 400


def test_a_review_signin_is_only_for_a_member_with_a_note(migrated_db, setup):
    client, csrf = signed_in(migrated_db, setup["boss"])
    household = setup["household"]
    assert review_signin(client, csrf, household, email="stranger@example.com").status_code == 400
    assert review_signin(client, csrf, household, email=ADMIN).status_code == 400
    assert review_signin(client, csrf, household, note=" ").status_code == 400
    assert review_signin(client, "wrong", household).status_code == 403
    assert events(migrated_db, household) == []
    with migrated_db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM signin_links")).scalar() == 0
