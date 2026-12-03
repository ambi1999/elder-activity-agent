"""Phones (devices) and their tokens (ADR 0011, ADR 0024).

Each phone gets its own random token. Only a SHA-256 hash of the token is stored,
so someone who reads the database still can't use the tokens. A plain hash is enough
because the tokens are long and random: they can't be guessed, unlike passwords.

A device is pending, active or revoked. A phone added to a household starts
pending: its token works only until ``pending_expires_at``, unless its first
batch arrives before then, which makes it active (see ``storage._mark_seen``).
"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection


@dataclass(frozen=True)
class Device:
    """A phone that may send data.

    Attributes:
        id: The device's ID.
        name: A nickname such as "Mum's phone" (not a full name, ADR 0022).
        timezone: IANA timezone, e.g. "Australia/Brisbane".
        status: "pending", "active" or "revoked".
    """

    id: uuid.UUID
    name: str
    timezone: str
    status: str = "active"


# Setup codes (ADR 0035): 8 characters from an alphabet without look-alikes
# (no 0/O, 1/I/L), so they can be read out on a phone call. 31^8 is about 850
# billion codes; with single use, expiry and a per-network attempt limit they
# can't practically be guessed.
SETUP_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
SETUP_CODE_LENGTH = 8


def new_setup_code() -> str:
    """A random setup code, such as "K7PQ4XM9" (shown as "K7PQ-4XM9")."""
    return "".join(secrets.choice(SETUP_CODE_ALPHABET) for _ in range(SETUP_CODE_LENGTH))


def normalise_setup_code(typed: str) -> str | None:
    """The code as stored, from what someone typed ("k7pq 4xm9" → "K7PQ4XM9"), or None if it can't be one."""
    code = "".join(typed.split()).replace("-", "").upper()
    if len(code) != SETUP_CODE_LENGTH or any(c not in SETUP_CODE_ALPHABET for c in code):
        return None
    return code


def show_setup_code(code: str) -> str:
    """The code as people see it, in two halves: "K7PQ-4XM9"."""
    half = SETUP_CODE_LENGTH // 2
    return f"{code[:half]}-{code[half:]}"


def hash_token(token: str) -> str:
    """The SHA-256 hash stored in place of a token."""
    return hashlib.sha256(token.encode()).hexdigest()


def create_device(
    conn: Connection,
    name: str,
    timezone: str,
    person_id: uuid.UUID | None = None,
    pending_expires_at: datetime | None = None,
    setup_code: str | None = None,
    added_by: uuid.UUID | None = None,
) -> tuple[Device, str]:
    """Create a device and its token.

    Args:
        conn: Open connection; the caller commits.
        name: Nickname for the phone.
        timezone: IANA timezone of the phone's owner.
        person_id: The person who carries it, for phones added to a household.
        pending_expires_at: If given, the device starts pending and its token
            stops working at this time unless its first batch arrives first.
        setup_code: A setup code the phone can swap for a new token (only its hash is stored).
        added_by: The user adding it, emailed when it connects.

    Returns:
        The device and its token. The token is returned only here and never
        stored: the database keeps its hash.
    """
    token = secrets.token_urlsafe(32)  # 256 bits of randomness
    status = "pending" if pending_expires_at else "active"
    row = conn.execute(
        text("""
            INSERT INTO devices
                (name, timezone, token_hash, person_id, status, pending_expires_at, setup_code_hash, added_by)
            VALUES
                (:name, :timezone, :token_hash, :person_id, :status, :pending_expires_at, :setup_code_hash, :added_by)
            RETURNING id, name, timezone, status
        """),
        {
            "name": name,
            "timezone": timezone,
            "token_hash": hash_token(token),
            "person_id": person_id,
            "status": status,
            "pending_expires_at": pending_expires_at,
            "setup_code_hash": hash_token(setup_code) if setup_code else None,
            "added_by": added_by,
        },
    ).one()
    return Device(*row), token


def find_device(conn: Connection, token: str, now: datetime) -> Device | None:
    """The device that owns this token, if the token currently works.

    A token works if its device is active, or pending and not yet expired.

    Args:
        conn: Open connection.
        token: The bearer token the phone sent.
        now: Current time in UTC, passed in so tests control the clock.

    Returns:
        The device, or None for an empty, unknown, revoked or expired token.
    """
    if not token:
        return None
    row = conn.execute(
        text("""
            SELECT id, name, timezone, status FROM devices
            WHERE token_hash = :token_hash
              AND (status = 'active' OR (status = 'pending' AND pending_expires_at > :now))
        """),
        {"token_hash": hash_token(token), "now": now},
    ).first()
    return Device(*row) if row else None


def revoke_device(conn: Connection, device_id: uuid.UUID) -> bool:
    """Stop a device's token from working. Returns False if it was already revoked."""
    result = conn.execute(
        text("""
            UPDATE devices SET status = 'revoked', revoked_at = now(), pending_expires_at = NULL
            WHERE id = :id AND status <> 'revoked'
        """),
        {"id": device_id},
    )
    return result.rowcount == 1


def list_devices(conn: Connection) -> list[dict[str, Any]]:
    """All devices with their status, oldest first, for the command-line tools."""
    rows = (
        conn.execute(
            text("""
                SELECT id, name, timezone, status, person_id, created_at, last_seen_at,
                       pending_expires_at, revoked_at
                FROM devices ORDER BY created_at
            """)
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def claim_setup_code(
    conn: Connection, code: str, now: datetime, first_data_within: timedelta
) -> tuple[Device, str] | None:
    """Swap a pending phone's setup code for a new token (ADR 0035). The code works once.

    The token made when the phone was added is replaced, so only the phone that
    used the code can send data. The phone then has until the code's expiry, or
    ``first_data_within`` from now if that's later, to send its first batch.

    Args:
        conn: Open connection; the caller commits.
        code: The setup code, as returned by :func:`normalise_setup_code`.
        now: Current time in UTC.
        first_data_within: ``pairing.pending_token_expiry``.

    Returns:
        The device and its new token, or None if the code is unknown, used, replaced or expired.
    """
    token = secrets.token_urlsafe(32)
    row = conn.execute(
        text("""
            UPDATE devices SET
                token_hash = :token_hash,
                setup_code_hash = NULL,
                pending_expires_at = GREATEST(pending_expires_at, :first_data_by)
            WHERE setup_code_hash = :code_hash AND status = 'pending' AND pending_expires_at > :now
            RETURNING id, name, timezone, status
        """),
        {
            "token_hash": hash_token(token),
            "code_hash": hash_token(code),
            "now": now,
            "first_data_by": now + first_data_within,
        },
    ).first()
    return (Device(*row), token) if row else None


def renew_setup_code(
    conn: Connection, device_id: uuid.UUID, now: datetime, lifetime: timedelta
) -> tuple[str, datetime] | None:
    """Give a pending phone a new setup code; the old code stops working (ADR 0035).

    Returns:
        The new code and when it expires, or None if the phone isn't pending.
    """
    code, expires_at = new_setup_code(), now + lifetime
    changed = conn.execute(
        text("""
            UPDATE devices SET setup_code_hash = :code_hash, pending_expires_at = :expires_at
            WHERE id = :id AND status = 'pending'
        """),
        {"code_hash": hash_token(code), "expires_at": expires_at, "id": device_id},
    ).rowcount
    return (code, expires_at) if changed else None
