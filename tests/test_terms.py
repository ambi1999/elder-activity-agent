"""Terms, privacy and agreeing to them; the "not an emergency service" notices; the AI switched off (ADR 0033).

Verifies: EA-FR-LEG-001, EA-FR-LEG-002, EA-FR-LEG-003, EA-FR-LEG-004, EA-NFR-PRIV-005
"""

import re
from datetime import UTC, datetime

import httpx
import pytest
from alert_helpers import NOW, SETTINGS, fakes, local, make_family
from sqlalchemy import text
from web_helpers import make_person, make_user, new_client, sign_in

from app import alerts, legal, messages
from app.notifiers import EmailNotifier
from app.settings import load_settings


@pytest.fixture
def daughter(migrated_db):
    household, mum, _ = make_person(migrated_db, "Mum")
    return make_user(migrated_db, "daughter@example.com", "Daughter", [(household, "owner")]), mum


def csrf_on(page: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


def agreement(engine, user_id):
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT terms_version, terms_accepted_at FROM users WHERE id = :id"), {"id": user_id}
        ).one()


# ---------- the pages ----------


def test_terms_and_privacy_are_public_and_say_what_matters():
    client = new_client()
    terms = client.get("/terms")
    assert terms.status_code == 200
    for words in [
        "not a medical device",
        "not an emergency service",
        "call 000",
        "Australian Consumer Law",
        legal.PILOT_PRICE,
        "change your mind",
        f"Version {legal.TERMS_VERSION}",
        "Queensland",
    ]:
        assert words in terms.text, words
    privacy = client.get("/privacy")
    assert privacy.status_code == 200
    for words in [
        "health information",
        "never collect",
        "location",
        "United States",
        "oaic.gov.au",
        "Remove connection",
        "don't sell",
    ]:
        assert words in privacy.text, words


def test_every_page_says_it_isnt_an_emergency_service(migrated_db, daughter):
    user, mum = daughter
    client = new_client()
    assert "In an emergency, call 000." in client.get("/signin").text
    sign_in(client, migrated_db, user)
    for path in [f"/people/{mum}", "/alerts", "/settings"]:
        page = client.get(path).text
        assert "In an emergency, call 000." in page, path
        assert 'href="/terms"' in page and 'href="/privacy"' in page, path


# ---------- agreeing ----------


def test_a_user_must_agree_before_using_the_app(migrated_db, daughter):
    user, mum = daughter
    client = new_client()
    sign_in(client, migrated_db, user, agreed=False)
    for path in ["/", "/people", f"/people/{mum}", "/alerts", "/settings"]:
        assert client.get(path).headers["location"] == "/agree", path
    # The terms, the privacy policy and signing out still work.
    assert client.get("/terms").status_code == 200
    page = client.get("/agree")
    assert page.status_code == 200
    assert "not a medical device or an emergency service" in page.text


def test_agreeing_records_the_version_and_time(migrated_db, daughter):
    user, mum = daughter
    client = new_client()
    sign_in(client, migrated_db, user, agreed=False)
    csrf = csrf_on(client.get("/agree").text)
    # Without ticking the box, nothing is recorded.
    assert client.post("/agree", data={"csrf": csrf}).headers["location"] == "/agree?error=1"
    assert agreement(migrated_db, user.id).terms_version is None
    # A form from another site is refused.
    other = client.post("/agree", data={"csrf": "wrong", "agreed": "yes"})
    assert other.status_code == 403
    response = client.post("/agree", data={"csrf": csrf, "agreed": "yes"})
    assert response.headers["location"] == "/"
    version, at = agreement(migrated_db, user.id)
    assert version == legal.TERMS_VERSION
    assert abs((datetime.now(UTC) - at).total_seconds()) < 60
    assert client.get(f"/people/{mum}").status_code == 200
    assert client.get("/agree").headers["location"] == "/"


def test_new_terms_mean_agreeing_again(migrated_db, daughter, monkeypatch):
    user, mum = daughter
    client = new_client()
    sign_in(client, migrated_db, user)
    assert client.get(f"/people/{mum}").status_code == 200
    monkeypatch.setattr(legal, "TERMS_VERSION", "2099-01-01")
    assert client.get(f"/people/{mum}").headers["location"] == "/agree"
    assert "have changed" in client.get("/agree").text


def test_signing_out_works_before_agreeing(migrated_db, daughter):
    user, _ = daughter
    client = new_client()
    csrf = sign_in(client, migrated_db, user, agreed=False)
    assert client.post("/signout", data={"csrf": csrf}).headers["location"] == "/signin?out=1"


def test_signed_out_visitors_go_to_sign_in_not_agree(migrated_db):
    assert new_client().get("/agree").headers["location"] == "/signin"


# ---------- emails and the AI ----------


def test_every_email_ends_with_the_notice():
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"id": "x"})

    notifier = EmailNotifier("key", "Alerts <a@example.com>", httpx.Client(transport=httpx.MockTransport(handler)))
    assert notifier.send("son@example.com", messages.Message("Subject", "Body text."))
    body = sent[0].read().decode()
    assert "Body text." in body
    assert messages.EMAIL_FOOTER in body


def test_the_ai_is_off_by_default_so_alerts_use_the_template(migrated_db):
    settings = load_settings(environ={})
    assert settings.alerts.llm_explanations is False
    make_family(migrated_db, activity=local(9, 5))
    called = []

    def explainer(*args):
        called.append(args)
        return alerts.explain.Explanation("From the AI.", "llm")

    totals = alerts.check_all(migrated_db, NOW, settings, fakes(), explainer=explainer)
    assert totals["opened"] == 1
    assert called == []  # nothing was sent to the AI
    with migrated_db.connect() as conn:
        assert conn.execute(text("SELECT explained_by FROM alerts")).scalar_one() == "template"
    # With it switched on, the explainer is used.
    assert SETTINGS.alerts.llm_explanations is True
