"""Four looks for the web app, chosen in Settings; "clear" by default (ADR 0042).

Verifies: EA-NFR-USE-001
"""

import re
from pathlib import Path

from sqlalchemy import text
from web_helpers import make_user, new_client, sign_in

from app import looks
from app.brand import contrast

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
CLEAR = (STATIC / "look-clear.css").read_text(encoding="utf-8")


def sheets(page: str) -> list[str]:
    return re.findall(r'href="/static/(look-[a-z]+\.css)"', page)


def test_the_default_look_is_clear_even_before_signing_in(migrated_db):
    assert sheets(new_client().get("/").text) == ["look-clear.css"]
    assert sheets(new_client().get("/guide").text) == ["look-clear.css"]


def test_a_user_picks_their_look_in_settings(migrated_db):
    user = make_user(migrated_db, "daughter@example.com", "Daughter", [])
    client = new_client()
    csrf = sign_in(client, migrated_db, user)
    page = client.get("/settings").text
    for name in ["Clear", "Big text", "Navy", "Classic"]:
        assert name in page, name
    assert 'value="clear" checked' in page
    for look, expected in [
        ("big", ["look-clear.css", "look-big.css"]),
        ("navy", ["look-clear.css", "look-navy.css"]),
        ("classic", []),
        ("clear", ["look-clear.css"]),
    ]:
        answer = client.post("/settings/look", data={"csrf": csrf, "look": look})
        assert answer.headers["location"] == "/settings?done=look#look"
        assert sheets(client.get("/settings").text) == expected, look
    assert "✓ Saved" in client.get("/settings?done=look").text
    # An unknown look, or a form from elsewhere, changes nothing.
    client.post("/settings/look", data={"csrf": csrf, "look": "pink"})
    assert client.post("/settings/look", data={"csrf": "wrong", "look": "big"}).status_code == 403
    with migrated_db.connect() as conn:
        assert conn.execute(text("SELECT look FROM users")).scalar() == "clear"


def test_every_look_is_served_with_its_font():
    client = new_client()
    for look in looks.LOOKS.values():
        for sheet in look.stylesheets:
            assert client.get(f"/static/{sheet}").status_code == 200
    for weight in ("regular", "semibold", "bold"):
        assert f"/static/fonts/inter-{weight}.woff" in CLEAR
        assert client.get(f"/static/fonts/inter-{weight}.woff").status_code == 200


def test_clear_text_is_large_and_dark_enough():
    sizes = [float(s) for s in re.findall(r"font-size:\s*([0-9.]+)rem", CLEAR)]
    assert sizes and min(sizes) * 16 >= 14  # nothing under 14 px
    assert "font-size: 1.0625rem" in CLEAR  # body text 17 px
    muted = re.search(r"--muted: (#[0-9A-Fa-f]{6})", CLEAR).group(1)
    assert contrast(muted, "#FFFFFF") >= 7 and contrast(muted, "#EEF1F5") >= 7
    navy = (STATIC / "look-navy.css").read_text(encoding="utf-8")
    assert contrast("#C9D4E2", "#12305A") >= 7 and "--muted: #C9D4E2" in navy  # secondary text on navy cards
