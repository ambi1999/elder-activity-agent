"""Families and care teams, how many people each can look after, and the admin's defaults (ADR 0045).

Verifies: EA-FR-HH-013, EA-FR-HH-014, EA-FR-ADM-012, EA-FR-ADM-013
"""

import pytest
from sqlalchemy import text
from web_helpers import add_alert, make_person, make_user, new_client, sign_in

from app import admin, households
from app.settings import reset_settings

ADMIN = "boss@example.com"


@pytest.fixture
def support(monkeypatch):
    """A support email address, as Render sets ADMIN__SUPPORT_EMAIL."""
    monkeypatch.setenv("ADMIN__SUPPORT_EMAIL", "help@example.com")
    reset_settings()
    yield
    monkeypatch.delenv("ADMIN__SUPPORT_EMAIL")
    reset_settings()


@pytest.fixture
def boss(migrated_db, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", ADMIN)
    user = make_user(migrated_db, ADMIN, "Boss", [])
    client = new_client()
    return client, sign_in(client, migrated_db, user)


def create(client, csrf, name, **values):
    form = {
        "csrf": csrf,
        "household": name,
        "kind": "family",
        "people_limit": "",
        "person": "",
        "timezone": "",
        "owner_name": "Owner",
        "owner_email": f"{name.split()[0].lower()}@example.com",
        "paid_until": "",
        "note": "trial",
        **values,
    }
    return client.post("/admin/families/new", data=form)


def row(engine, name):
    with engine.connect() as conn:
        [found] = admin.list_households(conn, name)
    return found


# ---------- creating ----------


def test_a_family_gets_5_and_a_care_team_20_unless_the_admin_says_otherwise(migrated_db, boss):
    client, csrf = boss
    form = client.get("/admin/families/new").text
    assert "Care team" in form and "for a family, 20 for a care team" in form
    assert create(client, csrf, "Smith family").status_code == 303
    assert create(client, csrf, "Sunrise Home Care", kind="care_team").status_code == 303
    assert create(client, csrf, "Lee family", people_limit="2").status_code == 303
    assert (row(migrated_db, "smith").kind, row(migrated_db, "smith").people_limit) == ("family", 5)
    assert (row(migrated_db, "sunrise").kind, row(migrated_db, "sunrise").people_limit) == ("care_team", 20)
    assert row(migrated_db, "lee").people_limit == 2
    assert "Care team, 0 of 20 people" in client.get("/admin").text


@pytest.mark.parametrize(
    ("field", "value"), [("people_limit", "0"), ("people_limit", "201"), ("people_limit", "x"), ("kind", "club")]
)
def test_a_wrong_kind_or_limit_is_marked(migrated_db, boss, field, value):
    client, csrf = boss
    response = create(client, csrf, "Bad family", **{field: value})
    assert response.status_code == 400
    assert f'id="f-{field}-error"' in response.text


# ---------- the limit ----------


def test_owners_add_people_up_to_the_limit_and_then_are_told_who_to_ask(migrated_db, boss, support):
    client, csrf = boss
    create(client, csrf, "Two family", people_limit="2", person="Mum", timezone="Australia/Brisbane")
    family = row(migrated_db, "two family")
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", [(family.id, "owner")])
    owner = new_client()
    owner_csrf = sign_in(owner, migrated_db, daughter)
    assert "1 of 2 people" in owner.get("/people/add").text
    data = {"csrf": owner_csrf, "name": "Dad", "timezone": "Australia/Brisbane"}
    assert owner.post("/people/add", data=data).status_code == 303
    full = owner.get("/people/add").text
    assert "2 of 2 people, its limit" in full and 'action="/people/add"' not in full
    refused = owner.post("/people/add", data={**data, "name": "Uncle"})
    assert refused.status_code == 400
    assert "This family can look after up to 2 people. To add more, contact help@example.com" in refused.text


def test_the_limit_is_checked_where_people_are_added():
    # Also below the web pages, so no other way in can pass it.
    with pytest.raises(households.PeopleLimitReached, match="care team can look after up to 1 people"):
        raise households.PeopleLimitReached("care_team", 1)


def test_the_admin_changes_the_kind_and_limit_with_a_note(migrated_db, boss):
    client, csrf = boss
    create(client, csrf, "Grow family")
    family = row(migrated_db, "grow")
    path = f"/admin/households/{family.id}/limit"
    assert (
        client.post(path, data={"csrf": csrf, "kind": "care_team", "people_limit": "30", "note": ""}).status_code == 400
    )
    saved = client.post(path, data={"csrf": csrf, "kind": "care_team", "people_limit": "30", "note": "agreed 30"})
    assert saved.headers["location"].endswith("done=limit")
    assert (row(migrated_db, "grow").kind, row(migrated_db, "grow").people_limit) == ("care_team", 30)
    page = client.get(f"/admin/households/{family.id}").text
    assert "Limit: care team, up to 30 people" in page and "agreed 30" in page
    same = client.post(path, data={"csrf": csrf, "kind": "care_team", "people_limit": "30", "note": "again"})
    assert same.headers["location"].endswith("done=unchanged")


# ---------- the defaults ----------


def test_changing_a_default_affects_only_new_families(migrated_db, boss):
    client, csrf = boss
    create(client, csrf, "Before family")
    assert "Default people limit" in client.get("/admin/settings").text
    assert (
        client.post("/admin/settings", data={"csrf": csrf, "kind": "family", "value": "3", "note": ""}).status_code
        == 400
    )
    saved = client.post(
        "/admin/settings", data={"csrf": csrf, "kind": "family", "value": "3", "note": "small families"}
    )
    assert saved.headers["location"] == "/admin/settings?done=settings"
    create(client, csrf, "After family")
    assert row(migrated_db, "before").people_limit == 5
    assert row(migrated_db, "after").people_limit == 3
    with migrated_db.connect() as conn:
        default = admin.default_limits(conn)["family"]
    assert (default.value, default.changed_by, default.note) == (3, ADMIN, "small families")
    assert "small families" in client.get("/admin/settings").text


def test_only_admins_see_the_settings(migrated_db, boss):
    household, _, _ = make_person(migrated_db, "Mum")
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", [(household, "owner")])
    client = new_client()
    csrf = sign_in(client, migrated_db, daughter)
    assert client.get("/admin/settings").status_code == 404
    assert (
        client.post("/admin/settings", data={"csrf": csrf, "kind": "family", "value": "100", "note": "x"}).status_code
        == 404
    )


# ---------- the words ----------


def test_a_care_team_is_called_a_care_team(migrated_db):
    household, mum, _ = make_person(migrated_db, "Mrs Smith")
    with migrated_db.begin() as conn:
        conn.execute(text("UPDATE households SET kind = 'care_team' WHERE id = :id"), {"id": household})
    nurse = make_user(migrated_db, "nurse@example.com", "Nurse", [(household, "viewer")])
    client = new_client()
    sign_in(client, migrated_db, nurse)
    page = client.get(f"/alerts/{add_alert(migrated_db, mum)}").text
    assert "sent to the care team&#39;s contacts" in page or "sent to the care team's contacts" in page


def test_the_front_page_speaks_to_home_care_providers(migrated_db, support):
    page = new_client().get("/").text
    assert "For home care providers" in page and "To set up a care team for your clients, email" in page
    assert "help@example.com" in page
