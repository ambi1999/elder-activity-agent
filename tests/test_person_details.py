"""A person's details, and a phone number to call them from an alert (ADR 0044).

Verifies: EA-FR-HH-011, EA-FR-HH-012, EA-FR-ALR-012
"""

import json
from dataclasses import replace

import pytest
from alert_helpers import NOW, check, fakes, local, make_family
from sqlalchemy import text
from web_helpers import add_alert, make_person, make_user, new_client, sign_in

from app import alerts, households, messages
from app.notifiers import push_payload

# ---------- the number itself ----------


@pytest.mark.parametrize(
    ("typed", "kept", "dialled"),
    [
        ("0412 345 678", "0412 345 678", "0412345678"),
        ("  (07)  3123-4567 ", "(07) 3123-4567", "0731234567"),
        ("+44 20 7946 0958", "+44 20 7946 0958", "+442079460958"),
        ("+61412345678", "+61412345678", "+61412345678"),
    ],
)
def test_australian_and_international_numbers_are_accepted(typed, kept, dialled):
    assert households.tidy_phone(typed) == kept
    assert households.dial(kept) == dialled


@pytest.mark.parametrize("typed", ["1234567", "0412 345 678 ext 2", "call me", "++61 412 345 678", "1" * 16])
def test_anything_else_is_refused_with_an_example(typed):
    with pytest.raises(ValueError, match="like 0412 345 678"):
        households.tidy_phone(typed)


def test_an_empty_number_means_none():
    assert households.tidy_phone("   ") is None


# ---------- the Details page ----------


def owner_and_viewer(engine):
    household, mum, _ = make_person(engine, "Mum")
    daughter = make_user(engine, "daughter@example.com", "Daughter", [(household, "owner")])
    son = make_user(engine, "son@example.com", "Son", [(household, "viewer")])
    return household, mum, daughter, son


def test_an_owner_changes_the_name_time_zone_and_number(migrated_db):
    _, mum, daughter, _ = owner_and_viewer(migrated_db)
    client = new_client()
    csrf = sign_in(client, migrated_db, daughter)
    page = client.get(f"/people/{mum}/details").text
    assert 'id="d-phone"' in page and "Phone to call (optional)" in page
    response = client.post(
        f"/people/{mum}/details",
        data={"csrf": csrf, "name": "Mum Lee", "timezone": "Australia/Sydney", "phone": " 0412  345 678 "},
    )
    assert response.status_code == 303
    with migrated_db.connect() as conn:
        person = households.find_person(conn, mum)
    assert person is not None
    assert (person.display_name, person.timezone, person.phone) == ("Mum Lee", "Australia/Sydney", "0412 345 678")
    assert "Saved." in client.get(f"/people/{mum}/details?done=saved").text

    # Emptying the number removes it.
    client.post(f"/people/{mum}/details", data={"csrf": csrf, "name": "Mum", "timezone": "Australia/Sydney"})
    with migrated_db.connect() as conn:
        assert households.find_person(conn, mum).phone is None


def test_a_wrong_number_or_time_zone_is_marked_on_its_field(migrated_db):
    _, mum, daughter, _ = owner_and_viewer(migrated_db)
    client = new_client()
    csrf = sign_in(client, migrated_db, daughter)
    response = client.post(
        f"/people/{mum}/details", data={"csrf": csrf, "name": "Mum", "timezone": "Mars/Base", "phone": "call me"}
    )
    assert response.status_code == 400
    assert 'id="d-tz-error"' in response.text and 'id="d-phone-error"' in response.text
    assert "like 0412 345 678" in response.text
    assert 'value="call me"' in response.text  # what they typed stays, to fix


def test_viewers_see_the_details_but_cannot_change_them(migrated_db):
    _, mum, daughter, son = owner_and_viewer(migrated_db)
    owner = new_client()
    csrf = sign_in(owner, migrated_db, daughter)
    owner.post(
        f"/people/{mum}/details",
        data={"csrf": csrf, "name": "Mum", "timezone": "Australia/Brisbane", "phone": "0412 345 678"},
    )
    viewer = new_client()
    viewer_csrf = sign_in(viewer, migrated_db, son)
    page = viewer.get(f"/people/{mum}/details").text
    assert 'href="tel:0412345678"' in page and "Only an owner" in page and 'id="d-phone"' not in page
    refused = viewer.post(
        f"/people/{mum}/details", data={"csrf": viewer_csrf, "name": "X", "timezone": "Australia/Brisbane"}
    )
    assert refused.status_code == 403
    with migrated_db.connect() as conn:
        assert households.find_person(conn, mum).display_name == "Mum"


def test_a_number_can_be_given_when_adding_a_person(migrated_db):
    household, _, daughter, _ = owner_and_viewer(migrated_db)
    client = new_client()
    csrf = sign_in(client, migrated_db, daughter)
    data = {
        "csrf": csrf,
        "name": "Dad",
        "timezone": "Australia/Brisbane",
        "phone": "+61 7 3123 4567",
        "household": str(household),
    }
    assert client.post("/people/add", data=data).status_code == 303
    with migrated_db.connect() as conn:
        phone = conn.execute(text("SELECT phone FROM people WHERE display_name = 'Dad'")).scalar()
    assert phone == "+61 7 3123 4567"
    bad = client.post("/people/add", data={**data, "name": "Uncle", "phone": "123"})
    assert bad.status_code == 400 and 'id="p-phone-error"' in bad.text


# ---------- calling from the pages ----------


def test_the_person_and_alert_pages_have_a_call_button(migrated_db):
    _, mum, daughter, son = owner_and_viewer(migrated_db)
    with migrated_db.begin() as conn:
        conn.execute(text("UPDATE people SET phone = '0412 345 678' WHERE id = :id"), {"id": mum})
    client = new_client()
    sign_in(client, migrated_db, son)  # a viewer, as a carer often is
    call = 'href="tel:0412345678"'
    assert call in client.get(f"/people/{mum}").text
    assert call in client.get(f"/alerts/{add_alert(migrated_db, mum)}").text
    checking = add_alert(migrated_db, mum, rule="phone_silent", status="acknowledged", by="Daughter")
    assert call in client.get(f"/alerts/{checking}").text


def test_without_a_number_there_is_no_call_button(migrated_db):
    _, mum, _, son = owner_and_viewer(migrated_db)
    client = new_client()
    sign_in(client, migrated_db, son)
    assert "tel:" not in client.get(f"/people/{mum}").text
    assert "tel:" not in client.get(f"/alerts/{add_alert(migrated_db, mum)}").text


# ---------- calling from the alert message ----------


def test_alert_emails_carry_the_number_but_phone_notifications_never_do(migrated_db):
    family = make_family(migrated_db, activity=local(9, 5))
    with migrated_db.begin() as conn:
        conn.execute(text("UPDATE people SET phone = '0412 345 678' WHERE id = :id"), {"id": family.person.id})
    fake = fakes()
    check(migrated_db, replace(family, person=replace(family.person, phone="0412 345 678")), NOW, fake)
    [(_, message)] = fake["email"].sent
    assert message.call == "To call Mum: 0412 345 678"
    assert "0412" not in json.dumps(push_payload(message, "urgent"))
    assert messages.call_line("Mum", "0412 345 678") == "To call Mum: 0412 345 678"


def test_the_alert_check_reads_the_number_itself(migrated_db):
    family = make_family(migrated_db)
    with migrated_db.begin() as conn:
        conn.execute(text("UPDATE people SET phone = '0412 345 678' WHERE id = :id"), {"id": family.person.id})
        [person] = [p for p in alerts.people_to_check(conn) if p.id == family.person.id]
    assert person.phone == "0412 345 678"
