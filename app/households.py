"""Households, the people in them, and adding their phones (ADR 0024, story A-2).

A household is the unit of isolation: everything about a person and their
phones belongs to exactly one household. Until the family web app exists
(step D), households are managed with ``scripts/household.py``.

Adding a phone creates a pending device and returns the contents of its setup
QR code, in phone-sensor-logger's provisioning v1 format. The QR code contains
the device token, so it is a secret: it is shown once and never stored or logged.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import devices
from app.settings import Settings

PROVISIONING_TYPE = "phone-sensor-logger/provisioning"
PROVISIONING_VERSION = 1
MAX_DEVICE_NAME = 100  # the provisioning schema's limit


# What screens call each kind of household (ADR 0045): the same pages and rules, other words.
KINDS = {"family": "family", "care_team": "care team"}
MAX_PEOPLE_LIMIT = 200


class PeopleLimitReached(ValueError):
    """The household already looks after as many people as its limit allows (ADR 0045)."""

    def __init__(self, kind: str, limit: int) -> None:
        super().__init__(f"This {KINDS.get(kind, 'family')} can look after up to {limit} people.")
        self.kind = kind
        self.limit = limit


@dataclass(frozen=True)
class Household:
    """A family (or a care team) using the service: in code and the database, a household."""

    id: uuid.UUID
    name: str


@dataclass(frozen=True)
class Person:
    """The person being looked after, who carries the phone.

    Attributes:
        phone: A number to call them, or None (ADR 0044).
    """

    id: uuid.UUID
    household_id: uuid.UUID
    display_name: str
    timezone: str
    phone: str | None = None


@dataclass(frozen=True)
class NewPhone:
    """A phone just added to a household, with what its owner needs to connect it.

    Attributes:
        device: The pending device.
        expires_at: When its setup code (and its first token) stop working if it hasn't connected.
        provisioning: Provisioning v1 contents with the first token (secret). Shown only by the
            command line's --with-token; the web app uses the setup code instead (ADR 0035).
        setup_code: The one-time setup code, e.g. "K7PQ4XM9" (secret until used).
    """

    device: devices.Device
    expires_at: datetime
    provisioning: dict[str, Any]
    setup_code: str


def check_timezone(timezone: str) -> None:
    """Raise ValueError unless ``timezone`` is a known IANA name such as Europe/London."""
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as err:
        raise ValueError(f"Unknown timezone {timezone!r}. Use an IANA name such as Australia/Brisbane.") from err


def create_household(conn: Connection, name: str, kind: str = "family", people_limit: int = 5) -> Household:
    """Create a household: a family or a care team, and how many people it can look after. The caller commits.

    Raises:
        ValueError: For an unknown kind or a limit outside 1 to MAX_PEOPLE_LIMIT.
    """
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if not 1 <= people_limit <= MAX_PEOPLE_LIMIT:
        raise ValueError(f"people_limit must be from 1 to {MAX_PEOPLE_LIMIT}")
    row = conn.execute(
        text("INSERT INTO households (name, kind, people_limit) VALUES (:name, :kind, :limit) RETURNING id, name"),
        {"name": name, "kind": kind, "limit": people_limit},
    ).one()
    return Household(*row)


PHONE_PROBLEM = "Enter a phone number, like 0412 345 678 or +44 20 7946 0958."
_PHONE_CHARACTERS = re.compile(r"\+?[0-9 ()\-]+")


def tidy_phone(typed: str) -> str | None:
    """A phone number as typed, with spaces tidied; None when it's empty (ADR 0044).

    Australian and international numbers are both accepted: digits, spaces,
    brackets and dashes, an optional leading +, and 8 to 15 digits.

    Raises:
        ValueError: If it doesn't look like a phone number.
    """
    phone = " ".join(typed.split())
    if not phone:
        return None
    digits = sum(c.isdigit() for c in phone)
    if not _PHONE_CHARACTERS.fullmatch(phone) or not 8 <= digits <= 15 or len(phone) > 30:
        raise ValueError(PHONE_PROBLEM)
    return phone


def dial(phone: str) -> str:
    """The number for a tel: link: its digits, with the leading + if it has one."""
    digits = "".join(c for c in phone if c.isdigit())
    return f"+{digits}" if phone.startswith("+") else digits


def add_person(
    conn: Connection, household_id: uuid.UUID, display_name: str, timezone: str, phone: str | None = None
) -> Person:
    """Add the person being looked after to a household.

    Raises:
        ValueError: If the timezone is unknown or the phone number isn't one.
        PeopleLimitReached: If the household already looks after as many people as it may (ADR 0045).
    """
    check_timezone(timezone)
    phone = tidy_phone(phone or "")
    kind, limit, count = conn.execute(
        text("""
            SELECT kind, people_limit, (SELECT count(*) FROM people WHERE household_id = h.id)
            FROM households h WHERE id = :id FOR UPDATE
        """),
        {"id": household_id},
    ).one()
    if count >= limit:
        raise PeopleLimitReached(kind, limit)
    row = conn.execute(
        text("""
            INSERT INTO people (household_id, display_name, timezone, phone)
            VALUES (:household_id, :display_name, :timezone, :phone)
            RETURNING id, household_id, display_name, timezone, phone
        """),
        {"household_id": household_id, "display_name": display_name, "timezone": timezone, "phone": phone},
    ).one()
    return Person(*row)


def update_person(
    conn: Connection, person_id: uuid.UUID, display_name: str, timezone: str, phone: str | None
) -> Person | None:
    """Change a person's name, time zone and phone number (the Details page). None if there's no such person.

    Raises:
        ValueError: If the timezone is unknown or the phone number isn't one.
    """
    check_timezone(timezone)
    phone = tidy_phone(phone or "")
    row = conn.execute(
        text("""
            UPDATE people SET display_name = :display_name, timezone = :timezone, phone = :phone
            WHERE id = :id
            RETURNING id, household_id, display_name, timezone, phone
        """),
        {"id": person_id, "display_name": display_name, "timezone": timezone, "phone": phone},
    ).first()
    return Person(*row) if row else None


def find_person(conn: Connection, person_id: uuid.UUID) -> Person | None:
    """The person with this ID, or None."""
    row = conn.execute(
        text("SELECT id, household_id, display_name, timezone, phone FROM people WHERE id = :id"),
        {"id": person_id},
    ).first()
    return Person(*row) if row else None


def provisioning_payload(endpoint: str, token: str, device_name: str, profile: str) -> dict[str, Any]:
    """The setup QR code's contents, in phone-sensor-logger's provisioning v1 format.

    Args:
        endpoint: HTTPS upload URL, e.g. https://example.com/v1/readings.
        token: The device token (secret).
        device_name: Shown on the phone's consent screen as the receiver's label.
        profile: The logger profile to recommend, e.g. "activity".
    """
    return {
        "type": PROVISIONING_TYPE,
        "version": PROVISIONING_VERSION,
        "endpoint": endpoint,
        "token": token,
        "device_name": device_name,
        "profile": profile,
    }


def add_phone(
    conn: Connection,
    person: Person,
    device_name: str,
    now: datetime,
    settings: Settings,
    added_by: uuid.UUID | None = None,
) -> NewPhone:
    """Add a pending phone for a person, with a one-time setup code (ADR 0035).

    Args:
        conn: Open connection; the caller commits.
        person: Who will carry the phone.
        device_name: Nickname, e.g. "Mum's phone".
        now: Current time in UTC.
        settings: For the endpoint, the expiry and the recommended profile.
        added_by: The user adding it, emailed when it connects.

    Returns:
        The pending device, when its setup code expires, the code and the provisioning contents.

    Raises:
        ValueError: If the phone's name is empty or longer than the QR format allows.
    """
    if not 1 <= len(device_name) <= MAX_DEVICE_NAME:
        raise ValueError(f"A phone's name must be 1 to {MAX_DEVICE_NAME} characters.")
    # One phone per person (ADR 0038): a new code replaces any phone still waiting to connect.
    # A connected phone keeps working until the new one connects (retire_replaced_phones).
    conn.execute(
        text("""
            UPDATE devices SET status = 'revoked', revoked_at = now(), pending_expires_at = NULL,
                               setup_code_hash = NULL
            WHERE person_id = :person AND status = 'pending'
        """),
        {"person": person.id},
    )
    expires_at = now + settings.pairing.setup_code_lifetime
    code = devices.new_setup_code()
    device, token = devices.create_device(
        conn,
        device_name,
        person.timezone,
        person_id=person.id,
        pending_expires_at=expires_at,
        setup_code=code,
        added_by=added_by,
    )
    payload = provisioning_payload(
        settings.server.readings_endpoint, token, device_name, settings.pairing.device_profile
    )
    return NewPhone(device=device, expires_at=expires_at, provisioning=payload, setup_code=code)


def retire_replaced_phones(conn: Connection, device_id: uuid.UUID) -> list[str]:
    """Remove the person's other phones once this one has connected (one phone per person, ADR 0038).

    The old phone kept sending until now, so there's no gap. Its data stays.

    Returns:
        The names of the phones removed, for the "connected" email.
    """
    rows = conn.execute(
        text("""
            UPDATE devices SET status = 'revoked', revoked_at = now(), pending_expires_at = NULL,
                               setup_code_hash = NULL
            WHERE person_id = (SELECT person_id FROM devices WHERE id = :id)
              AND id <> :id AND status <> 'revoked'
            RETURNING name
        """),
        {"id": device_id},
    ).all()
    return sorted(row.name for row in rows)


def setup_link(code: str, settings: Settings) -> str:
    """The link a family sends to the phone: it opens the app, or a page that explains (ADR 0035)."""
    return f"{settings.server.public_url}/setup/{code}"


def claim_phone(conn: Connection, code: str, now: datetime, settings: Settings) -> dict[str, Any] | None:
    """Swap a setup code for the phone's provisioning v1 contents, once (POST /v1/setup/claim).

    Returns:
        The contents the app would have read from a QR code (with a new token), or None if
        the code is unknown, used, replaced or expired.
    """
    claimed = devices.claim_setup_code(conn, code, now, settings.pairing.pending_token_expiry)
    if claimed is None:
        return None
    device, token = claimed
    return provisioning_payload(settings.server.readings_endpoint, token, device.name, settings.pairing.device_profile)


def find_household(conn: Connection, household_id: uuid.UUID) -> Household | None:
    """The household with this ID, or None."""
    row = conn.execute(
        text("SELECT id, name FROM households WHERE id = :id"),
        {"id": household_id},
    ).first()
    return Household(*row) if row else None


def count_household_data(conn: Connection, household_id: uuid.UUID) -> dict[str, int]:
    """How much would be deleted with a household: people, phones and stored data rows."""
    row = (
        conn.execute(
            text("""
                SELECT
                    (SELECT count(*) FROM people WHERE household_id = :id) AS people,
                    (SELECT count(*) FROM devices d JOIN people p ON p.id = d.person_id
                      WHERE p.household_id = :id) AS phones,
                    (SELECT count(*) FROM minute_summary m JOIN devices d ON d.id = m.device_id
                      JOIN people p ON p.id = d.person_id WHERE p.household_id = :id)
                  + (SELECT count(*) FROM step_readings s JOIN devices d ON d.id = s.device_id
                      JOIN people p ON p.id = d.person_id WHERE p.household_id = :id)
                  + (SELECT count(*) FROM device_events e JOIN devices d ON d.id = e.device_id
                      JOIN people p ON p.id = d.person_id WHERE p.household_id = :id) AS data_rows
            """),
            {"id": household_id},
        )
        .mappings()
        .one()
    )
    return dict(row)


def delete_household(conn: Connection, household_id: uuid.UUID) -> bool:
    """Delete a household and, through the database's cascades, everything about it.

    Its people, their phones (whose tokens stop working), and every reading,
    event and summary from those phones are removed. This cannot be undone.

    Returns:
        False if there was no such household.
    """
    result = conn.execute(text("DELETE FROM households WHERE id = :id"), {"id": household_id})
    return result.rowcount == 1


def list_households(conn: Connection) -> list[dict[str, Any]]:
    """Every household with its people and their phones, for the command line.

    Tokens are never included: the database doesn't have them.
    """
    rows = (
        conn.execute(
            text("""
                SELECT h.id AS household_id, h.name AS household,
                       p.id AS person_id, p.display_name AS person, p.timezone,
                       d.id AS device_id, d.name AS device, d.status, d.last_seen_at, d.pending_expires_at
                FROM households h
                LEFT JOIN people p ON p.household_id = h.id
                LEFT JOIN devices d ON d.person_id = p.id
                ORDER BY h.created_at, p.created_at, d.created_at
            """)
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def connected_notice(conn: Connection, device_id: uuid.UUID) -> tuple[str, str, uuid.UUID, str] | None:
    """For the "phone connected" email: who added the phone, the person, their ID and the phone's name.

    Returns:
        None if nobody is to be told (added from the command line, or the user was deleted).
    """
    row = conn.execute(
        text("""
            SELECT u.email, p.display_name, p.id, d.name
            FROM devices d JOIN people p ON p.id = d.person_id JOIN users u ON u.id = d.added_by
            WHERE d.id = :id
        """),
        {"id": device_id},
    ).first()
    return (row[0], row[1], row[2], row[3]) if row else None
