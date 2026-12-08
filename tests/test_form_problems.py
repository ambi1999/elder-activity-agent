"""Every form marks the field with the problem, says what to enter, and stars what must be filled in.

Verifies: EA-NFR-USE-001
"""

import re

import pytest
from web_helpers import make_person, make_user, new_client, sign_in

from app import forms

ADMIN = "boss@example.com"


@pytest.fixture
def family(migrated_db, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", ADMIN)
    household, mum, _ = make_person(migrated_db, "Mum")
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", [(household, "owner")])
    boss = make_user(migrated_db, ADMIN, "Boss", [])
    return {"household": household, "mum": mum, "daughter": daughter, "boss": boss}


def signed_in(engine, user):
    client = new_client()
    return client, sign_in(client, engine, user)


def marked(page: str) -> list[str]:
    """The ids of the fields marked as having a problem, in page order."""
    return re.findall(r'id="([^"]+)"[^>]*aria-invalid="true"', page)


def assert_shows(page: str, ids: list[str], words: str) -> None:
    assert marked(page) == ids, marked(page)
    for field in ids:
        assert f'id="{field}-error"' in page and f'href="#{field}"' in page, field
    assert words in page
    assert re.search(rf'id="{ids[0]}"[^>]*autofocus', page)  # the cursor goes to the first one


def test_the_family_forms_mark_the_right_field(migrated_db, family):
    client, csrf = signed_in(migrated_db, family["daughter"])
    mum = family["mum"]
    page = client.post("/people/add", data={"csrf": csrf, "name": "", "timezone": "Mars/Base"}).text
    assert_shows(page, ["p-name", "p-tz"], "Enter their name")
    page = client.post(f"/people/{mum}/contacts/add", data={"csrf": csrf, "name": "", "email": "x"}).text
    assert_shows(page, ["c-name", "c-email"], "Enter the contact&#39;s name")
    page = client.post(f"/people/{mum}/members/invite", data={"csrf": csrf, "email": "son@"}).text
    assert_shows(page, ["m-email"], "Enter their email address")
    times = {"csrf": csrf, "waking_from": "8am", "waking_to": "21:00", "inactive_hours": "3", "silent_hours": "x"}
    page = client.post(f"/people/{mum}/alert-times", data=times).text
    assert_shows(page, ["waking_from", "silent_hours"], "Enter the time waking hours start")
    assert_shows(client.post("/profile", data={"csrf": csrf, "name": " "}).text, ["u-name"], "name")
    page = client.post(f"/people/{mum}/phones/add", data={"csrf": csrf, "name": " "}).text
    assert marked(page) == ["name"]


def test_signing_in_marks_the_right_field(migrated_db, family):
    page = new_client().post("/signin/code", data={"email": "daughter@example.com", "code": "12"}).text
    assert_shows(page, ["code"], "Enter the 6-digit code")
    page = new_client().post("/signin/code", data={"email": "nope", "code": ""}).text
    assert_shows(page, ["email", "code"], "Enter the email address the code was sent to")
    assert_shows(new_client().post("/signin", data={"email": "nope"}).text, ["email"], "email address")


def test_the_admin_forms_mark_the_right_field(migrated_db, family):
    client, csrf = signed_in(migrated_db, family["boss"])
    base = f"/admin/households/{family['household']}"
    page = client.post(f"{base}/stop", data={"csrf": csrf, "note": ""}).text
    assert_shows(page, ["note-stop", "confirm-stop"], "Tick the box to confirm")
    page = client.post(f"{base}/delete", data={"csrf": csrf, "note": "asked", "confirm_name": "nope"}).text
    assert_shows(page, ["confirm-name"], "Type the household&#39;s name exactly")
    page = client.post(f"{base}/paid-until", data={"csrf": csrf, "paid_until": "soon", "note": ""}).text
    assert_shows(page, ["paid_until", "note-paid"], "Enter the date as YYYY-MM-DD")


def test_fields_that_must_be_filled_in_have_a_star(migrated_db, family):
    client, _ = signed_in(migrated_db, family["daughter"])
    star = r'<span class="req" aria-hidden="true"> \*</span></label>'
    for path, at_least in [
        ("/people/add", 2),
        (f"/people/{family['mum']}/contacts", 1),
        (f"/people/{family['mum']}/members", 1),
        (f"/people/{family['mum']}/alert-times", 4),
        ("/profile", 1),
    ]:
        page = client.get(path).text
        assert len(re.findall(star, page)) >= at_least, path
    members = client.get(f"/people/{family['mum']}/members").text
    assert "Name (optional)</label>" in members  # optional fields say so, with no star
    assert len(re.findall(star, new_client().get("/signin/code").text)) == 2


def test_a_field_error_names_its_field():
    assert forms.problem(forms.FieldError("c-email", "Enter an email")) == {"c-email": "Enter an email"}
    assert forms.problem(ValueError("Something else"), "note") == {"note": "Something else"}
    assert forms.problem(ValueError("Something else")) == {"": "Something else"}
    problems: dict[str, str] = {}
    forms.check(problems, "a", lambda: int("x"), "Choose a number.")
    forms.check(problems, "b", lambda: 1)
    assert problems == {"a": "Choose a number."}
