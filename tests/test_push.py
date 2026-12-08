"""Alerts as notifications on family members' phones (ADR 0043).

Verifies: EA-FR-ALR-010, EA-FR-ALR-011
"""

import json
import uuid
from datetime import timedelta

import httpx
import pytest
from alert_helpers import NOW, SETTINGS, check, fakes, local, make_family
from test_webpush import _browser, _decrypt
from web_helpers import add_alert, make_person, make_user, new_client, sign_in

from app import alert_routes, alerts, auth, contacts, messages, web_push, webpush
from app.notifiers import PushNotifier, push_payload

KEY = webpush.new_private_key()


def phone(n: int = 1) -> webpush.Subscription:
    """A phone's subscription, as its browser would give it."""
    _, _, sub = _browser()
    return webpush.Subscription(f"https://push.example.com/send/{n}", sub.p256dh, sub.auth)


def from_browser(sub: webpush.Subscription) -> dict[str, object]:
    """PushSubscription.toJSON(), as app.js sends it."""
    return {"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}}


def pushes(engine, household_id: uuid.UUID) -> list[contacts.Contact]:
    with engine.connect() as conn:
        return [c for c in contacts.list_contacts(conn, household_id) if c.channel == "push"]


# ---------- the alert reaches the phone ----------


def test_an_alert_reaches_a_members_phone_urgently_and_so_does_who_is_checking(migrated_db):
    family = make_family(migrated_db, activity=local(9, 5))
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", [(family.household_id, "viewer")])
    sub = phone()
    with migrated_db.begin() as conn:
        assert contacts.turn_on_push(conn, daughter.id, "Daughter", [family.household_id], sub, NOW) == 1
    fake = fakes()
    check(migrated_db, family, NOW, fake)

    [(address, message)] = fake["push"].sent
    assert json.loads(address) == {"endpoint": sub.endpoint, "p256dh": sub.p256dh, "auth": sub.auth, "level": "urgent"}
    assert message.subject == "No activity for 4 hours: Mum"
    assert message.urgent and message.alert_id
    assert fake["email"].subjects == ["No activity for 4 hours: Mum"]  # Son's email still goes

    with migrated_db.begin() as conn:
        alert_id = uuid.UUID(message.alert_id)
        assert alerts.acknowledge(conn, alert_id, "Son", NOW + timedelta(minutes=5), SETTINGS, fake)
    _, update = fake["push"].sent[-1]
    assert update.subject == "Son is checking on Mum"
    assert update.alert_id == message.alert_id
    assert not update.urgent


def test_a_phone_problem_is_never_urgent():
    message = messages.opened("phone_silent", "Mum", 6, "No data since 7:00 am.", False, None, str(uuid.uuid4()))
    assert not message.urgent
    assert push_payload(message, "urgent")["urgent"] is False


# ---------- turning on, levels, leaving ----------


def test_one_phone_covers_every_household_keeps_its_level_and_belongs_to_one_member(migrated_db):
    mum_household, _, _ = make_person(migrated_db, "Mum")
    dad_household, _, _ = make_person(migrated_db, "Dad")
    both = [(mum_household, "owner"), (dad_household, "viewer")]
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", both)
    sub = phone()
    with migrated_db.begin() as conn:
        households = [mum_household, dad_household]
        assert contacts.turn_on_push(conn, daughter.id, "Daughter", households, sub, NOW, label="Android") == 2
        assert contacts.set_push_level(conn, daughter.id, sub.endpoint, "quiet")
        contacts.turn_on_push(conn, daughter.id, "Daughter", households, sub, NOW)  # Settings opened again
        found = contacts.push_contact(conn, daughter.id, sub.endpoint)
        assert found is not None and found.confirmed_at is not None
        assert (found.push_level, found.push_label) == ("quiet", "Android")
        with pytest.raises(ValueError):
            contacts.set_push_level(conn, daughter.id, sub.endpoint, "loud")

        # Son signs in on the same phone and turns alerts on: it's his phone now.
        son = auth.add_user(conn, "son@example.com", "Son")
        auth.add_member(conn, son.id, mum_household, "viewer")
        contacts.turn_on_push(conn, son.id, "Son", [mum_household], sub, NOW)
        assert contacts.push_contact(conn, daughter.id, sub.endpoint) is None
    assert [c.display_name for c in pushes(migrated_db, mum_household)] == ["Son"]
    assert pushes(migrated_db, dad_household) == []

    # Leaving a household stops its alerts on the member's phone.
    with migrated_db.begin() as conn:
        auth.remove_member(conn, son.id, mum_household)
    assert pushes(migrated_db, mum_household) == []


# ---------- sending ----------


def test_the_notifier_encrypts_signs_and_notes_phones_that_are_gone():
    seen: list[httpx.Request] = []

    def push_service(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(410 if request.url.path.endswith("/gone") else 201)

    client = httpx.Client(transport=httpx.MockTransport(push_service))
    notifier = PushNotifier(webpush.load_private_key(KEY), "https://site.example", client)
    key, secret, sub = _browser()
    alert_id = str(uuid.UUID(int=1))
    message = messages.opened("inactivity", "Mum", 4, "No steps since 9:05 am.", False, None, alert_id)

    def address(endpoint: str, level: str) -> str:
        return json.dumps({"endpoint": endpoint, "p256dh": sub.p256dh, "auth": sub.auth, "level": level})

    assert notifier.send(address(sub.endpoint, "urgent"), message)
    sent = seen[0]
    assert str(sent.url) == sub.endpoint
    assert sent.headers["urgency"] == "high"
    assert sent.headers["content-encoding"] == "aes128gcm"
    assert sent.headers["ttl"] == str(6 * 3600)
    assert sent.headers["topic"] == uuid.UUID(int=1).hex
    assert sent.headers["authorization"].startswith("vapid t=")
    assert json.loads(_decrypt(key, secret, sent.content)) == {
        "title": "No activity for 4 hours: Mum",
        "body": "No steps since 9:05 am.",
        "url": f"/alerts/{alert_id}",
        "tag": alert_id,
        "urgent": True,
        "silent": False,
    }

    assert notifier.send(address(sub.endpoint, "quiet"), message)
    assert seen[1].headers["urgency"] == "normal"
    shown = json.loads(_decrypt(key, secret, seen[1].content))
    assert (shown["urgent"], shown["silent"]) == (False, True)

    assert not notifier.send(address(sub.endpoint + "/gone", "urgent"), message)
    assert notifier.gone == {sub.endpoint + "/gone"}


def test_long_words_are_shortened_and_a_test_opens_settings():
    payload = push_payload(messages.Message("Title", "x" * 400), "normal")
    assert len(str(payload["body"])) == 298 and str(payload["body"]).endswith("…")
    assert payload["url"] == "/settings#push"
    assert push_payload(messages.push_test("Mum"), "urgent")["urgent"] is True


def test_the_check_forgets_phones_that_are_gone(migrated_db, monkeypatch):
    household, _, _ = make_person(migrated_db, "Mum")
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", [(household, "viewer")])
    sub = phone()
    with migrated_db.begin() as conn:
        contacts.turn_on_push(conn, daughter.id, "Daughter", [household], sub, NOW)
    notifier = PushNotifier(webpush.load_private_key(KEY), "https://site.example")
    notifier.gone.add(sub.endpoint)
    monkeypatch.setattr(alert_routes, "get_notifiers", lambda: {"push": notifier})
    assert alert_routes.forget_gone_phones() == 1
    assert pushes(migrated_db, household) == []
    assert notifier.gone == set()


# ---------- the Settings switch ----------


@pytest.fixture
def push_site(monkeypatch):
    monkeypatch.setenv("WEB_PUSH_PRIVATE_KEY", KEY)
    fake = fakes()
    monkeypatch.setattr(web_push, "get_notifiers", lambda: fake)
    return fake


def test_a_member_turns_alerts_on_chooses_how_loud_tests_and_turns_them_off(migrated_db, push_site):
    household, mum, _ = make_person(migrated_db, "Mum")
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", [(household, "owner")])
    client = new_client()
    csrf = sign_in(client, migrated_db, daughter)
    page = client.get("/settings").text
    assert 'id="push-box"' in page
    assert f'data-key="{webpush.public_key(webpush.load_private_key(KEY))}"' in page
    sub, headers = phone(), {"X-CSRF": csrf}

    assert client.post("/push/on", json={"subscription": from_browser(sub)}).status_code == 403  # no CSRF token
    on = client.post("/push/on", json={"subscription": from_browser(sub), "label": "Android"}, headers=headers)
    assert on.status_code == 200
    assert on.json() == {"on": True, "level": "urgent"}
    assert "Notifications on their Android" in client.get(f"/people/{mum}/contacts").text

    level = client.post("/push/level", json={"endpoint": sub.endpoint, "level": "normal"}, headers=headers)
    assert level.json() == {"on": True, "level": "normal"}
    assert (
        client.post("/push/level", json={"endpoint": sub.endpoint, "level": "loud"}, headers=headers).status_code == 400
    )

    assert client.post("/push/test", json={"endpoint": sub.endpoint}, headers=headers).json() == {"sent": True}
    [(address, message)] = push_site["push"].sent
    assert json.loads(address)["level"] == "normal"
    assert "Mum" in message.text

    off = client.post("/push/off", json={"endpoint": sub.endpoint}, headers=headers)
    assert off.json() == {"on": False, "level": None}
    assert client.post("/push/test", json={"endpoint": sub.endpoint}, headers=headers).status_code == 404
    assert pushes(migrated_db, household) == []

    bad = {"endpoint": "http://push.example.com/x", "keys": {"p256dh": sub.p256dh, "auth": sub.auth}}
    assert client.post("/push/on", json={"subscription": bad}, headers=headers).status_code == 400


def test_without_a_site_key_phones_cannot_turn_alerts_on(migrated_db, monkeypatch):
    monkeypatch.delenv("WEB_PUSH_PRIVATE_KEY", raising=False)
    household, _, _ = make_person(migrated_db, "Mum")
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", [(household, "viewer")])
    client = new_client()
    csrf = sign_in(client, migrated_db, daughter)
    assert "Phone notifications aren" in client.get("/settings").text
    response = client.post("/push/on", json={"subscription": from_browser(phone())}, headers={"X-CSRF": csrf})
    assert response.status_code == 503


def test_the_service_worker_is_served_from_the_root(migrated_db):
    response = new_client().get("/sw.js")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")
    assert "showNotification" in response.text


# ---------- the alert page a notification opens ----------


def test_an_open_alert_fills_the_screen_with_one_button(migrated_db):
    household, mum, _ = make_person(migrated_db, "Mum")
    daughter = make_user(migrated_db, "daughter@example.com", "Daughter", [(household, "viewer")])
    client = new_client()
    sign_in(client, migrated_db, daughter)
    page = client.get(f"/alerts/{add_alert(migrated_db, mum)}").text
    assert 'class="alertfull red"' in page
    assert "I&#39;m checking on Mum" in page
    checking = client.get(
        f"/alerts/{add_alert(migrated_db, mum, rule='phone_silent', status='acknowledged', by='Son')}"
    )
    assert "alertfull" not in checking.text
    assert "Son is checking" in checking.text
