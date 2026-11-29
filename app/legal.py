"""Terms and privacy: which version is current, and recording each user's agreement (ADR 0033).

Every signed-in user must agree to the current terms and privacy policy before
using the web app. ``web.session_for`` raises ``MustAgree`` for a user who
hasn't agreed to ``TERMS_VERSION``, and the app answers by sending them to
/agree. Changing the terms or the privacy policy in a way that matters means
changing ``TERMS_VERSION`` to the new date, so everyone is asked again.

The words are in app/templates/terms.html and privacy.html. They are a plain
English draft and need a lawyer's review before real customers.
"""

import uuid
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.engine import Connection

# The date of the current terms and privacy policy, shown on both pages.
TERMS_VERSION = "2026-11-29"

# What a pilot household pays, as written in the terms. Changing it means a new TERMS_VERSION.
PILOT_PRICE = "$5 a month"


class MustAgree(Exception):  # noqa: N818 (a signal, not an error: the user is sent to /agree)
    """The signed-in user hasn't agreed to the current terms yet."""


def record_agreement(conn: Connection, user_id: uuid.UUID, now: datetime) -> None:
    """Record that a user agreed to the current terms and privacy policy, and when."""
    conn.execute(
        text("UPDATE users SET terms_version = :version, terms_accepted_at = :now WHERE id = :id"),
        {"version": TERMS_VERSION, "now": now, "id": user_id},
    )
