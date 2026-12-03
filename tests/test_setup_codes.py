"""Adding a phone remotely with a one-time setup code or link (ADR 0035).

Verifies: EA-FR-HH-003, EA-FR-HH-004, EA-FR-HH-005, EA-FR-HH-007, EA-FR-HH-008, EA-FR-HH-009, EA-FR-MAN-001,
    EA-FR-BRD-004
"""

import re
from datetime import UTC, datetime, timedelta

import pytest
from alert_helpers import fakes
from sqlalchemy import text
from web_helpers import make_person, make_user, new_client, sign_in

from app import devices, households, main, web
from app.settings import load_settings

NOW = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)


@pytest.fixture
def notifiers(monkeypatch):
    fake = fakes()
    monkeypatch.setattr(web, "get_notifiers", lambda: fake)
    return fake


@pytest.fixture
def family(migrated_db):
    household, mum, _ = make_person(migrated_db, "Mum", phone=False)
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", [(household, "owner")])
    return {"mum": mum, "daughter": daughter}


def add_phone_page(migrated_db, family):
    """Daughter adds a phone; returns her client, her CSRF token, the page, and the code shown."""
    client = new_client()
    csrf = sign_in(client, migrated_db, family["daughter"])
    page = client.post(f"/people/{family['mum']}/phones/add", data={"csrf": csrf, "name": "Mum's phone"})
    assert page.status_code == 200
    code = re.search(r'<div class="mono big" id="setup-code">([^<]+)</div>', page.text).group(1)
    return client, csrf, page, code


def claim(code, ip="203.0.113.7"):
    return new_client().post("/v1/setup/claim", json={"code": code}, headers={"X-Forwarded-For": ip})


def upload(token):
    body = {
        "protocol": "phone-sensor-logger/v1",
        "session_id": "s-1",
        "batch_seq": 0,
        "sent_at": int(datetime.now(UTC).timestamp() * 1000),
        "timezone": "Australia/Brisbane",
        "app": {"name": "phone-sensor-logger", "version": "0.6.0"},
        "readings": [],
        "summaries": [],
    }
    return new_client().post("/v1/readings", json=body, headers={"Authorization": f"Bearer {token}"})


# ---------- the codes themselves ----------


def test_codes_are_readable_and_typing_is_forgiving():
    code = devices.new_setup_code()
    assert len(code) == 8 and all(c in devices.SETUP_CODE_ALPHABET for c in code)
    assert not set("01ILO") & set(devices.SETUP_CODE_ALPHABET)
    assert devices.show_setup_code("K7PQ4XM9") == "K7PQ-4XM9"
    assert devices.normalise_setup_code(" k7pq-4xm9 ") == "K7PQ4XM9"
    assert devices.normalise_setup_code("k7pq 4xm9") == "K7PQ4XM9"
    for bad in ["", "K7PQ4XM", "K7PQ4XM90", "K7PQ4XMO", "K7PQ4XM1"]:
        assert devices.normalise_setup_code(bad) is None, bad


def test_the_code_lasts_the_configured_hours(migrated_db):
    settings = load_settings(environ={"PAIRING__SETUP_CODE_HOURS": "48"})
    _, mum, _ = make_person(migrated_db, "Mum", phone=False)
    with migrated_db.begin() as conn:
        person = households.find_person(conn, mum)
        phone = households.add_phone(conn, person, "Mum's phone", NOW, settings)
    assert phone.expires_at == NOW + timedelta(hours=48)
    with migrated_db.begin() as conn:
        assert households.claim_phone(conn, phone.setup_code, NOW + timedelta(hours=49), settings) is None
        assert households.claim_phone(conn, phone.setup_code, NOW + timedelta(hours=47), settings) is not None


# ---------- the web page ----------


def test_adding_a_phone_shows_a_code_link_and_qr_code_and_stores_only_a_hash(migrated_db, family, notifiers):
    _, _, page, code = add_phone_page(migrated_db, family)
    plain = code.replace("-", "")
    link = f"{main.settings.server.public_url}/setup/{plain}"
    assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", code)
    assert link in page.text and "data:image/svg+xml" in page.text
    assert page.headers["cache-control"] == "no-store"
    assert f"enter the code {code}" in page.text  # the ready-written message for Share and Copy
    with migrated_db.connect() as conn:
        row = conn.execute(text("SELECT setup_code_hash, added_by, status FROM devices")).one()
    assert row.setup_code_hash == devices.hash_token(plain) and plain not in row.setup_code_hash
    assert row.added_by == family["daughter"].id and row.status == "pending"


def test_a_new_code_replaces_the_old_one(migrated_db, family, notifiers):
    client, csrf, page, old = add_phone_page(migrated_db, family)
    phones = client.get(f"/people/{family['mum']}/phones").text
    assert "New code" in phones
    phone_id = re.search(r'data-status="/people/[^/]+/phones/([^/]+)/status"', page.text).group(1)
    renewed = client.post(f"/people/{family['mum']}/phones/{phone_id}/new-code", data={"csrf": csrf})
    new = re.search(r'id="setup-code">([^<]+)<', renewed.text).group(1)
    assert new != old
    assert claim(old).status_code == 404
    details = claim(new)
    assert details.status_code == 200
    assert upload(details.json()["token"]).status_code == 200
    # Once connected, there's no new code to get.
    again = client.post(f"/people/{family['mum']}/phones/{phone_id}/new-code", data={"csrf": csrf})
    assert again.status_code == 303


# ---------- claiming ----------


def test_a_code_works_once_and_gives_a_new_token_that_connects_the_phone(migrated_db, family, notifiers):
    _, _, _, code = add_phone_page(migrated_db, family)
    response = claim(code.lower())
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    details = response.json()
    assert details["endpoint"] == main.settings.server.readings_endpoint
    assert details["device_name"] == "Mum's phone" and details["profile"] == "activity"

    assert claim(code).status_code == 404  # used
    assert upload(details["token"]).status_code == 200
    with migrated_db.connect() as conn:
        assert conn.execute(text("SELECT status FROM devices")).scalar() == "active"
    # Whoever added the phone hears that it connected.
    [(address, message)] = notifiers["email"].sent
    assert address == "daughter@example.com" and "Mum's phone is connected" in message.subject


def test_the_first_token_stops_working_once_the_code_is_used(migrated_db):
    settings = load_settings(environ={})
    _, mum, _ = make_person(migrated_db, "Mum", phone=False)
    now = datetime.now(UTC)
    with migrated_db.begin() as conn:
        phone = households.add_phone(conn, households.find_person(conn, mum), "Mum's phone", now, settings)
        details = households.claim_phone(conn, phone.setup_code, now, settings)
    with migrated_db.connect() as conn:
        assert devices.find_device(conn, phone.provisioning["token"], now) is None
        assert devices.find_device(conn, details["token"], now) is not None


def test_unknown_expired_and_malformed_codes_are_refused(migrated_db, family, notifiers):
    _, _, _, code = add_phone_page(migrated_db, family)
    assert claim("ABCD-EFGH").status_code == 404
    bad = claim("not a code")
    assert bad.status_code == 400 and bad.headers["content-type"] == "application/problem+json"
    with migrated_db.begin() as conn:
        conn.execute(text("UPDATE devices SET pending_expires_at = now() - interval '1 minute'"))
    assert claim(code).status_code == 404


def test_guessing_is_limited_per_network(migrated_db):
    limit = main.settings.pairing.setup_claims_per_hour_per_ip
    for _ in range(limit):
        assert claim("ABCD-EFGH").status_code == 404
    blocked = claim("ABCD-EFGH")
    assert blocked.status_code == 429 and "retry-after" in blocked.headers
    assert claim("ABCD-EFGH", ip="198.51.100.1").status_code == 404  # another network isn't affected


def test_a_phone_added_from_the_command_line_connects_without_an_email(migrated_db, notifiers):
    settings = load_settings(environ={})
    _, mum, _ = make_person(migrated_db, "Mum", phone=False)
    now = datetime.now(UTC)
    with migrated_db.begin() as conn:
        phone = households.add_phone(conn, households.find_person(conn, mum), "Mum's phone", now, settings)
        details = households.claim_phone(conn, phone.setup_code, now, settings)
    assert upload(details["token"]).status_code == 200
    assert notifiers["email"].sent == []


# ---------- the link opened in a browser, and App Links ----------


def test_the_setup_link_explains_what_to_do_without_looking_the_code_up(migrated_db):
    page = new_client().get("/setup/K7PQ4XM9")  # no sign-in needed, and the code doesn't exist
    assert page.status_code == 200
    assert "K7PQ-4XM9" in page.text and "Enter setup code" in page.text
    assert "Elder Activity Sensor" in page.text  # the phone app's name, pairing.android_app_name
    play = "https://play.google.com/store/apps/details?id=au.com.techdatainnovate.elderactivity.sensor"
    assert f'href="{play}"' in page.text  # no pairing.install_url: the app's Play page
    assert new_client().get("/setup/nonsense").status_code == 404


def test_app_links_are_served_once_the_fingerprint_is_set(migrated_db, monkeypatch):
    assert new_client().get("/.well-known/assetlinks.json").status_code == 404
    fingerprint = ":".join(["AB"] * 32)
    pairing = main.settings.pairing.model_copy(update={"android_cert_sha256": fingerprint})
    monkeypatch.setattr(main, "settings", main.settings.model_copy(update={"pairing": pairing}))
    [statement] = new_client().get("/.well-known/assetlinks.json").json()
    assert statement["target"]["package_name"] == "au.com.techdatainnovate.elderactivity.sensor"
    assert statement["target"]["sha256_cert_fingerprints"] == [fingerprint]


def test_app_links_name_the_family_app_too_once_its_fingerprint_is_set(migrated_db, monkeypatch):
    """The family app (ADR 0037) opens this site full screen only when this file names it."""
    phone, family = ":".join(["AB"] * 32), ":".join(["CD"] * 32)
    pairing = main.settings.pairing.model_copy(update={"android_cert_sha256": phone})
    family_app = main.settings.family_app.model_copy(update={"android_cert_sha256": family})
    monkeypatch.setattr(main, "settings", main.settings.model_copy(update={"family_app": family_app}))
    [only] = new_client().get("/.well-known/assetlinks.json").json()
    assert only["target"] == {
        "namespace": "android_app",
        "package_name": "au.com.techdatainnovate.elderactivity",
        "sha256_cert_fingerprints": [family],
    }
    assert only["relation"] == ["delegate_permission/common.handle_all_urls"]
    both = main.settings.model_copy(update={"family_app": family_app, "pairing": pairing})
    monkeypatch.setattr(main, "settings", both)
    names = [s["target"]["package_name"] for s in new_client().get("/.well-known/assetlinks.json").json()]
    assert names == ["au.com.techdatainnovate.elderactivity.sensor", "au.com.techdatainnovate.elderactivity"]
