"""Admin: the developer looks after households by hand during the paid pilot (ADR 0032).

Who is an admin: the email addresses in the ADMIN_EMAILS environment variable
(comma-separated). It is an environment variable, not a setting, so personal
addresses never go into the repository. Admin pages also need a recent sign-in
(``admin.recent_signin_hours``), so a forgotten signed-in browser can't be used.

What an admin can do, each recorded in ``admin_events`` with their note:

- record the date a household has paid until (a record only: nothing stops by itself);
- stop a household (members can look but not change anything, no alerts are
  sent, owners are emailed) and resume it;
- create a family: a household, its person and an invited owner.

The pages are in app/web_admin.py; this module has the database work.
"""

import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import auth
from app.settings import Settings

ACTIVE, STOPPED = "active", "stopped"
MAX_NOTE = 500


def admin_emails(environ: Mapping[str, str] | None = None) -> frozenset[str]:
    """The admins' email addresses, in lower case, from ADMIN_EMAILS (empty if it isn't set)."""
    environ = os.environ if environ is None else environ
    raw = environ.get("ADMIN_EMAILS", "")
    return frozenset(part.strip().lower() for part in raw.split(",") if part.strip())


def is_admin(email: str, environ: Mapping[str, str] | None = None) -> bool:
    """Whether this signed-in address is an admin."""
    return email.lower() in admin_emails(environ)


def signed_in_recently(session: auth.Session, now: datetime, settings: Settings) -> bool:
    """Whether the session started within ``admin.recent_signin_hours``: admin pages need this."""
    return session.signed_in_at is not None and now - session.signed_in_at <= settings.admin.recent_signin


def check_note(note: str) -> str:
    """The note, trimmed.

    Raises:
        ValueError: If it's empty or longer than MAX_NOTE characters (every action needs a reason).
    """
    cleaned = " ".join(note.split())
    if not 1 <= len(cleaned) <= MAX_NOTE:
        raise ValueError(f"Add a note saying why, up to {MAX_NOTE} characters (for example: paid $5 by transfer).")
    return cleaned


@dataclass(frozen=True)
class HouseholdRow:
    """One household in the admin list."""

    id: uuid.UUID
    name: str
    status: str
    paid_until: date | None
    people: list[str]
    owners: list[str]  # owners' email addresses
    last_data_at: datetime | None

    @property
    def stopped(self) -> bool:
        """Whether an admin has stopped this household."""
        return self.status == STOPPED

    def overdue(self, today: date) -> bool:
        """Whether its paid-until date has passed (shown, never acted on by itself)."""
        return self.paid_until is not None and self.paid_until < today


def _like(search: str) -> str:
    """A LIKE pattern that matches the words literally (% and _ typed by the admin aren't wildcards)."""
    escaped = search.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def list_households(conn: Connection, search: str = "") -> list[HouseholdRow]:
    """Every household, or those whose name, person or member matches ``search``; stopped and overdue first."""
    rows = conn.execute(
        text(r"""
            SELECT h.id, h.name, h.status, h.paid_until,
                   coalesce(array_agg(DISTINCT p.display_name) FILTER (WHERE p.id IS NOT NULL), '{}'),
                   coalesce(array_agg(DISTINCT u.email) FILTER (WHERE m.role = 'owner'), '{}'),
                   max(d.last_seen_at)
            FROM households h
            LEFT JOIN people p ON p.household_id = h.id
            LEFT JOIN devices d ON d.person_id = p.id AND d.status = 'active'
            LEFT JOIN members m ON m.household_id = h.id
            LEFT JOIN users u ON u.id = m.user_id
            GROUP BY h.id
            HAVING :everything
                OR lower(h.name) LIKE :search ESCAPE '\'
                OR bool_or(lower(p.display_name) LIKE :search ESCAPE '\')
                OR bool_or(u.email LIKE :search ESCAPE '\')
                OR bool_or(lower(u.display_name) LIKE :search ESCAPE '\')
            ORDER BY h.status DESC, h.paid_until NULLS LAST, lower(h.name)
        """),
        {"search": _like(search), "everything": not search.strip()},
    ).all()
    return [HouseholdRow(r[0], r[1], r[2], r[3], sorted(r[4]), sorted(r[5]), r[6]) for r in rows]


def find_household(conn: Connection, household_id: uuid.UUID) -> HouseholdRow | None:
    """One household as in the list, or None."""
    for row in list_households(conn):
        if row.id == household_id:
            return row
    return None


@dataclass(frozen=True)
class PersonRow:
    """A person in a household, with their phones, for the admin's household page."""

    id: uuid.UUID
    display_name: str
    timezone: str
    phones: int  # active phones
    last_data_at: datetime | None


def people_in(conn: Connection, household_id: uuid.UUID) -> list[PersonRow]:
    """The household's people, by name, with how many active phones and when one last sent data."""
    rows = conn.execute(
        text("""
            SELECT p.id, p.display_name, p.timezone,
                   count(d.id) FILTER (WHERE d.status = 'active'),
                   max(d.last_seen_at) FILTER (WHERE d.status = 'active')
            FROM people p LEFT JOIN devices d ON d.person_id = p.id
            WHERE p.household_id = :household
            GROUP BY p.id ORDER BY lower(p.display_name)
        """),
        {"household": household_id},
    ).all()
    return [PersonRow(*row) for row in rows]


@dataclass(frozen=True)
class Event:
    """One admin action, for the household's history."""

    created_at: datetime
    admin_email: str
    action: str
    detail: str
    note: str


def history(conn: Connection, household_id: uuid.UUID) -> list[Event]:
    """Everything admins did to this household, newest first."""
    rows = conn.execute(
        text("""
            SELECT created_at, admin_email, action, detail, note FROM admin_events
            WHERE household_id = :household ORDER BY created_at DESC
        """),
        {"household": household_id},
    ).all()
    return [Event(*row) for row in rows]


def _record(
    conn: Connection, household: HouseholdRow, admin: str, action: str, detail: str, note: str, now: datetime
) -> None:
    conn.execute(
        text("""
            INSERT INTO admin_events (household_id, household_name, admin_email, action, detail, note, created_at)
            VALUES (:household, :name, :admin, :action, :detail, :note, :now)
        """),
        {
            "household": household.id,
            "name": household.name,
            "admin": admin,
            "action": action,
            "detail": detail,
            "note": note,
            "now": now,
        },
    )


def set_paid_until(
    conn: Connection, household: HouseholdRow, paid_until: date | None, note: str, admin: str, now: datetime
) -> None:
    """Record the last day a household has paid for (or clear it), with the admin's note.

    Raises:
        ValueError: If the note is missing or too long.
    """
    note = check_note(note)
    conn.execute(
        text("UPDATE households SET paid_until = :day WHERE id = :id"), {"day": paid_until, "id": household.id}
    )
    detail = f"paid until {paid_until.isoformat()}" if paid_until else "paid-until date cleared"
    _record(conn, household, admin, "paid_until", detail, note, now)


def set_status(conn: Connection, household: HouseholdRow, status: str, note: str, admin: str, now: datetime) -> bool:
    """Stop or resume a household, with the admin's note.

    Returns:
        False if it already had that status (nothing changed or recorded).

    Raises:
        ValueError: If the status is unknown or the note is missing or too long.
    """
    if status not in (ACTIVE, STOPPED):
        raise ValueError(f"A status must be {ACTIVE} or {STOPPED}.")
    note = check_note(note)
    changed = conn.execute(
        text("UPDATE households SET status = :status WHERE id = :id AND status <> :status"),
        {"status": status, "id": household.id},
    ).rowcount
    if not changed:
        return False
    _record(conn, household, admin, "stopped" if status == STOPPED else "resumed", "", note, now)
    return True


def owner_emails(conn: Connection, household_id: uuid.UUID) -> list[str]:
    """The household's owners' email addresses (told when it's stopped or resumed)."""
    return [m.user.email for m in auth.list_members(conn, household_id) if m.role == "owner"]


def record_created(conn: Connection, household: HouseholdRow, note: str, admin: str, now: datetime) -> None:
    """Record that an admin created this family.

    Raises:
        ValueError: If the note is missing or too long.
    """
    _record(conn, household, admin, "created", "", check_note(note), now)
