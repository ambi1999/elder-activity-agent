"""The admin's view of one family: members, how alerts reach them, other contacts and phones (ADR 0046).

Verifies: EA-FR-ADM-014
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from web_helpers import make_person, make_user, new_client, sign_in

from app import admin, auth, contacts, legal, webpush

ADMIN = "boss@example.com"


@pytest.fixture
def boss(migrated_db, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", ADMIN)
    user = make_user(migrated_db, ADMIN, "Boss", [])
    client = new_client()
    return client, sign_in(client, migrated_db, user)


def contact(conn, household, name, channel, address, confirmed):
    conn.execute(
        text("""
            INSERT INTO alert_contacts (household_id, display_name, channel, address, confirmed_at)
            VALUES (:h, :name, :channel, :address, CASE WHEN :confirmed THEN now() END)
        """),
        {"h": household, "name": name, "channel": channel, "address": address, "confirmed": confirmed},
    )


@pytest.fixture
def family(migrated_db):
    """Mum with a phone; Daughter (owner, signed in, email and phone alerts); Son (invited by her, never signed in,
    email not confirmed); a neighbour by email and a Telegram chat who aren't members."""
    household, _, _ = make_person(migrated_db, "Mum")
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", [(household, "owner")])
    with migrated_db.begin() as conn:
        son = auth.add_user(conn, "son@example.com", "Son")
        auth.add_member(conn, son.id, household, "viewer", invited_by=daughter.id)
        conn.execute(
            text(
                "UPDATE users SET last_signin_at = now(), terms_version = :v, terms_accepted_at = now() WHERE id = :id"
            ),
            {"v": legal.TERMS_VERSION, "id": daughter.id},
        )
        contact(conn, household, "Daughter", "email", "daughter@example.com", True)
        contact(conn, household, "Son", "email", "son@example.com", False)
        contact(conn, household, "Neighbour", "email", "neighbour@example.com", True)
        contact(conn, household, "Uncle", "telegram", "4242", True)
        sub = webpush.Subscription(
            "https://push.example.com/1", webpush.b64(b"\x04" + bytes(64)), webpush.b64(bytes(16))
        )
        contacts.turn_on_push(conn, daughter.id, "Daughter", [household], sub, datetime.now(UTC), label="Android")
    return household


def test_the_detail_says_how_each_member_is_reached(migrated_db, family):
    with migrated_db.connect() as conn:
        detail = admin.family_detail(conn, family)
    daughter, son = detail.members
    now = datetime.now(UTC)
    assert (daughter.name, daughter.role, daughter.state(now)) == ("Daughter", "owner", "recent")
    assert daughter.email_alerts == "confirmed" and daughter.phones == (("Android", "urgent"),)
    assert daughter.terms_version == legal.TERMS_VERSION and daughter.invited_by is None
    assert (son.role, son.state(now), son.email_alerts, son.phones) == ("viewer", "never", "waiting", ())
    assert son.invited_by == "Daughter (daughter@example.com)"
    assert [(c.name, c.channel, c.address, c.confirmed) for c in detail.others] == [
        ("Neighbour", "email", "neighbour@example.com", True),
        ("Uncle", "telegram", None, True),
    ]
    [phone] = detail.phones
    assert (phone.name, phone.person, phone.state(now, timedelta(hours=6))) == ("Mum's phone", "Mum", "sending")
    assert phone.state(now + timedelta(hours=7), timedelta(hours=6)) == "silent"
    assert detail.open_alerts == 0


def test_the_family_page_shows_it_at_a_glance(migrated_db, boss, family):
    client, _ = boss
    page = client.get(f"/admin/households/{family}").text
    for expected in [
        'class="tiles"',
        "1 never signed in",
        "Phones sending",
        "Never signed in",
        "invited by Daughter (daughter@example.com)",
        "invited by not recorded",
        "✓ Email",
        "Email, not confirmed",
        "✓ Android, urgent",
        "Other alert contacts",
        "Neighbour",
        "Telegram",
        "Sending: last sent",
    ]:
        assert expected in page, expected


def test_the_list_counts_members_and_flags_unused_invitations(migrated_db, boss, family):
    client, _ = boss
    page = client.get("/admin").text
    assert "2 members" in page and "1 never signed in" in page


def test_who_invited_each_member_is_recorded(migrated_db, boss):
    client, csrf = boss
    form = {
        "csrf": csrf,
        "household": "Lee family",
        "kind": "family",
        "people_limit": "",
        "person": "Mum",
        "timezone": "Australia/Brisbane",
        "owner_name": "Lee",
        "owner_email": "lee@example.com",
        "paid_until": "",
        "note": "trial",
    }
    assert client.post("/admin/families/new", data=form).status_code == 303
    with migrated_db.connect() as conn:
        [row] = admin.list_households(conn, "lee family")
        lee = auth.find_user(conn, "lee@example.com")
        mum = conn.execute(text("SELECT id FROM people WHERE household_id = :h"), {"h": row.id}).scalar_one()
    assert lee is not None
    owner = new_client()
    owner_csrf = sign_in(owner, migrated_db, lee)
    invite = {"csrf": owner_csrf, "email": "kim@example.com", "name": "Kim", "role": "viewer"}
    assert owner.post(f"/people/{mum}/members/invite", data=invite).status_code in (200, 303)
    with migrated_db.connect() as conn:
        by = dict(
            conn.execute(
                text("""
                    SELECT u.email, inv.email FROM members m JOIN users u ON u.id = m.user_id
                    LEFT JOIN users inv ON inv.id = m.invited_by WHERE m.household_id = :h
                """),
                {"h": row.id},
            ).all()
        )
    assert by == {"lee@example.com": ADMIN, "kim@example.com": "lee@example.com"}
