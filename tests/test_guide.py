"""The getting started guide, with pictures, and the links to it (ADR 0040).

Verifies: EA-FR-BRD-007
"""

import re
from pathlib import Path

from web_helpers import make_user, new_client, sign_in

from app import messages

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


def test_anyone_can_read_the_guide_with_its_pictures(migrated_db):
    page = new_client().get("/guide")
    assert page.status_code == 200
    for expected in [
        "Getting started",
        'id="family"',
        'id="phone"',
        "Agree and connect",
        "Start recording",
        "Keep recording overnight",
        "Never where she is",
        "call 000",
        "Big text",  # the looks (ADR 0042)
        "lit up by itself",  # what counts as activity (ADR 0041)
    ]:
        assert expected in page.text, expected
    images = re.findall(r'src="/static/(guide/[^"]+\.png)"', page.text)
    assert len(images) >= 10
    for image in images:
        assert (STATIC / image).is_file(), image
    assert new_client().get(f"/static/{images[0]}").status_code == 200
    assert 'href="/" aria-label="Back"' in page.text  # a visitor goes back to the front page


def test_the_guide_is_linked_from_the_front_page_help_and_the_invitation(migrated_db):
    assert 'href="/guide"' in new_client().get("/").text
    assert 'href="/guide#phone"' in new_client().get("/").text
    user = make_user(migrated_db, "daughter@example.com", "Daughter", [])
    client = new_client()
    sign_in(client, migrated_db, user)
    assert 'href="/guide"' in client.get("/help").text
    assert 'href="/help" aria-label="Back"' in client.get("/guide").text
    with_guide = messages.invitation(
        "Elder Activity", "Daughter", "Mum", "https://x.example/l", 72, "123456", guide="https://x.example/guide"
    )
    assert with_guide.text.endswith("for you and for Mum's phone:\nhttps://x.example/guide")
    assert "guide" not in messages.invitation("Elder Activity", "Daughter", "Mum", "https://x.example/l", 72).text
