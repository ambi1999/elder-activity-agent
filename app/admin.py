"""Admin: the developer looks after households by hand during the paid pilot (ADR 0032).

Who is an admin: the email addresses in the ADMIN_EMAILS environment variable
(comma-separated). It is an environment variable, not a setting, so personal
addresses never go into the repository. Admin pages also need a recent sign-in
(``admin.recent_signin_hours``), so a forgotten signed-in browser can't be used.

What an admin can do, each recorded in ``admin_events`` with their note:

- record the date a household has paid until (a record only: nothing stops by itself);
- stop a household (members can look but not change anything, no alerts are
  sent, owners are emailed) and resume it;
- create a family or care team: a household, its kind and people limit, its person
  (optional) and an invited owner; and change its kind and limit later (ADR 0045);
- change the default people limits for new families and care teams (Admin, Settings);
- record that a household has left the service (it is stopped too, and shown
  as "Delete due" ``privacy.delete_after_left_days`` later), or undo that;
- delete a household and everything about it, when it asks or when deletion is
  due (ADR 0034). Its admin history stays, with its name, as the record.

The pages are in app/web_admin.py; this module has the database work.
"""

import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import auth, households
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
    left_on: date | None = None
    demo: bool = False  # sample data for showing the web app; never alerted (ADR 0039)
    kind: str = "family"  # or "care_team" (ADR 0045)
    people_limit: int = 5
    members: int = 0  # everyone who can sign in for it (ADR 0046)
    never_signed_in: int = 0  # members who haven't used their invitation yet

    @property
    def kind_word(self) -> str:
        """The word for it: Family or Care team."""
        return households.KINDS.get(self.kind, "family").capitalize()

    @property
    def stopped(self) -> bool:
        """Whether an admin has stopped this household."""
        return self.status == STOPPED

    @property
    def left(self) -> bool:
        """Whether an admin has recorded that this household left the service."""
        return self.left_on is not None

    def overdue(self, today: date) -> bool:
        """Whether its paid-until date has passed (shown, never acted on by itself)."""
        return self.paid_until is not None and self.paid_until < today

    def delete_on(self, settings: Settings) -> date | None:
        """The day its information is due to be deleted, if it has left (ADR 0034)."""
        if self.left_on is None:
            return None
        return self.left_on + timedelta(days=settings.privacy.delete_after_left_days)

    def delete_due(self, today: date, settings: Settings) -> bool:
        """Whether it left long enough ago that its information should now be deleted."""
        due = self.delete_on(settings)
        return due is not None and due <= today


def _like(search: str) -> str:
    """A LIKE pattern that matches the words literally (% and _ typed by the admin aren't wildcards)."""
    escaped = search.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def list_households(conn: Connection, search: str = "") -> list[HouseholdRow]:
    """Every household, or those whose name, person or member matches ``search``.

    Households that have left come first (oldest first, so deletions due are at the
    top), then stopped, then by paid-until date.
    """
    rows = conn.execute(
        text(r"""
            SELECT h.id, h.name, h.status, h.paid_until,
                   coalesce(array_agg(DISTINCT p.display_name) FILTER (WHERE p.id IS NOT NULL), '{}'),
                   coalesce(array_agg(DISTINCT u.email) FILTER (WHERE m.role = 'owner'), '{}'),
                   max(d.last_seen_at), h.left_on, h.demo, h.kind, h.people_limit,
                   (SELECT count(*) FROM members mm WHERE mm.household_id = h.id),
                   (SELECT count(*) FROM members mm JOIN users uu ON uu.id = mm.user_id
                     WHERE mm.household_id = h.id AND uu.last_signin_at IS NULL)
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
            ORDER BY h.left_on NULLS LAST, h.status DESC, h.paid_until NULLS LAST, lower(h.name)
        """),
        {"search": _like(search), "everything": not search.strip()},
    ).all()
    return [HouseholdRow(r[0], r[1], r[2], r[3], sorted(r[4]), sorted(r[5]), *r[6:]) for r in rows]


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


# ---------------------------------------------------------------------------
# Everything about one family, for support (ADR 0046): members, how alerts reach
# them, other contacts and phones. Read-only.
# ---------------------------------------------------------------------------

RECENT_SIGNIN = timedelta(days=7)


@dataclass(frozen=True)
class MemberDetail:
    """A member, as the admin's family page shows them.

    Attributes:
        invited_by: Name and email of who added them, or None if not recorded.
        email_alerts: "confirmed", "waiting" (to confirm) or None (no email contact with their address).
        phones: Their phones with notifications on, as (label, level), such as ("Android", "urgent").
    """

    name: str
    email: str
    role: str
    joined: datetime
    invited_by: str | None
    last_signin_at: datetime | None
    terms_version: str | None
    terms_accepted_at: datetime | None
    email_alerts: str | None = None
    phones: tuple[tuple[str, str], ...] = ()

    def state(self, now: datetime) -> str:
        """Recent (signed in within 7 days), idle (longer ago) or never: "recent", "idle" or "never"."""
        if self.last_signin_at is None:
            return "never"
        return "recent" if now - self.last_signin_at <= RECENT_SIGNIN else "idle"


@dataclass(frozen=True)
class ContactDetail:
    """An alert contact who isn't a member (a neighbour by email, a Telegram chat)."""

    name: str
    channel: str
    address: str | None  # shown for email only
    confirmed: bool


@dataclass(frozen=True)
class PhoneDetail:
    """One of the family's phones (not removed ones)."""

    name: str
    person: str
    status: str  # pending or active
    last_seen_at: datetime | None
    added_by: str | None
    battery: float | None  # 0 to 1, from its newest reading

    def state(self, now: datetime, silent_after: timedelta) -> str:
        """Sending, silent (nothing for longer than ``silent_after``) or pending (not connected yet)."""
        if self.status == "pending" or self.last_seen_at is None:
            return "pending"
        return "sending" if now - self.last_seen_at <= silent_after else "silent"


@dataclass(frozen=True)
class FamilyDetail:
    """Members, other contacts, phones and open alerts of one family."""

    members: list[MemberDetail]
    others: list[ContactDetail]
    phones: list[PhoneDetail]
    open_alerts: int


def family_detail(conn: Connection, household_id: uuid.UUID) -> FamilyDetail:
    """Everything the admin's family page shows about its members, contacts and phones."""
    contacts = conn.execute(
        text("""
            SELECT display_name, channel, address, confirmed_at IS NOT NULL, user_id, push_level, push_label
            FROM alert_contacts WHERE household_id = :id ORDER BY created_at
        """),
        {"id": household_id},
    ).all()
    member_rows = conn.execute(
        text("""
            SELECT u.id, u.display_name, u.email, m.role, m.created_at,
                   CASE WHEN inv.id IS NULL THEN NULL ELSE inv.display_name || ' (' || inv.email || ')' END,
                   u.last_signin_at, u.terms_version, u.terms_accepted_at
            FROM members m JOIN users u ON u.id = m.user_id LEFT JOIN users inv ON inv.id = m.invited_by
            WHERE m.household_id = :id ORDER BY m.role, lower(u.display_name)
        """),
        {"id": household_id},
    ).all()
    emails = {row[2] for row in member_rows}
    members = []
    for user_id, name, email, role, joined, invited_by, last_signin_at, terms_version, terms_at in member_rows:
        mail = [c for c in contacts if c[1] == "email" and (c[2] or "").lower() == email]
        email_alerts = None if not mail else ("confirmed" if any(c[3] for c in mail) else "waiting")
        phones = tuple((c[6] or "phone", c[5]) for c in contacts if c[1] == "push" and c[4] == user_id)
        members.append(
            MemberDetail(
                name, email, role, joined, invited_by, last_signin_at, terms_version, terms_at, email_alerts, phones
            )
        )
    others = [
        ContactDetail(c[0], c[1], c[2] if c[1] == "email" else None, c[3])
        for c in contacts
        if c[1] == "telegram" or (c[1] == "email" and (c[2] or "").lower() not in emails)
    ]
    phone_rows = conn.execute(
        text("""
            SELECT d.name, p.display_name, d.status, d.last_seen_at, ab.display_name,
                   (SELECT battery_level FROM minute_summary s
                     WHERE s.device_id = d.id AND s.battery_at IS NOT NULL ORDER BY s.battery_at DESC LIMIT 1)
            FROM devices d JOIN people p ON p.id = d.person_id LEFT JOIN users ab ON ab.id = d.added_by
            WHERE p.household_id = :id AND d.status IN ('active', 'pending')
            ORDER BY lower(p.display_name), d.created_at
        """),
        {"id": household_id},
    ).all()
    open_alerts = conn.execute(
        text("""
            SELECT count(*) FROM alerts a JOIN people p ON p.id = a.person_id
            WHERE p.household_id = :id AND a.status IN ('open', 'acknowledged')
        """),
        {"id": household_id},
    ).scalar_one()
    return FamilyDetail(members, others, [PhoneDetail(*row) for row in phone_rows], open_alerts)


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


# ---------------------------------------------------------------------------
# Families and care teams: kind and people limit (ADR 0045)
# ---------------------------------------------------------------------------

DEFAULT_KEYS = {"family": "family_people_limit", "care_team": "care_team_people_limit"}
LIMIT_PROBLEM = f"Enter a number of people from 1 to {households.MAX_PEOPLE_LIMIT}."


def check_kind(kind: str) -> str:
    """The kind, if it's known.

    Raises:
        ValueError: Unless it's "family" or "care_team".
    """
    if kind not in households.KINDS:
        raise ValueError("Choose Family or Care team.")
    return kind


def check_limit(typed: str) -> int:
    """A people limit from what the admin typed.

    Raises:
        ValueError: Unless it's a whole number from 1 to MAX_PEOPLE_LIMIT.
    """
    try:
        limit = int(typed.strip())
    except ValueError as err:
        raise ValueError(LIMIT_PROBLEM) from err
    if not 1 <= limit <= households.MAX_PEOPLE_LIMIT:
        raise ValueError(LIMIT_PROBLEM)
    return limit


@dataclass(frozen=True)
class DefaultLimit:
    """A default people limit, as Admin, Settings shows it."""

    kind: str
    value: int
    changed_at: datetime | None
    changed_by: str | None
    note: str | None


def default_limits(conn: Connection) -> dict[str, DefaultLimit]:
    """The default people limit for a new family and a new care team, by kind."""
    rows = conn.execute(text("SELECT key, value, changed_at, changed_by, note FROM admin_settings")).all()
    by_key = {row[0]: row for row in rows}
    found = {}
    for kind, key in DEFAULT_KEYS.items():
        row = by_key.get(key)
        if row is not None:
            found[kind] = DefaultLimit(kind, row[1], row[2], row[3], row[4])
    return found


def set_default_limit(conn: Connection, kind: str, value: int, note: str, admin: str, now: datetime) -> None:
    """Change the default people limit for new families or care teams. Existing ones keep theirs.

    Raises:
        ValueError: For an unknown kind, a limit out of range, or a missing note.
    """
    check_kind(kind)
    check_limit(str(value))
    conn.execute(
        text("""
            UPDATE admin_settings SET value = :value, changed_at = :now, changed_by = :admin, note = :note
            WHERE key = :key
        """),
        {"value": value, "now": now, "admin": admin, "note": check_note(note), "key": DEFAULT_KEYS[kind]},
    )


def set_kind_and_limit(
    conn: Connection, household: HouseholdRow, kind: str, limit: int, note: str, admin: str, now: datetime
) -> bool:
    """Change whether a household is a family or a care team, and how many people it can look after.

    A limit below how many it looks after now is allowed: nobody is removed, but no one can be added.

    Returns:
        False if nothing changed (nothing recorded).

    Raises:
        ValueError: For an unknown kind, a limit out of range, or a missing note.
    """
    check_kind(kind)
    check_limit(str(limit))
    note = check_note(note)
    if (kind, limit) == (household.kind, household.people_limit):
        return False
    conn.execute(
        text("UPDATE households SET kind = :kind, people_limit = :limit WHERE id = :id"),
        {"kind": kind, "limit": limit, "id": household.id},
    )
    detail = f"{households.KINDS[kind]}, up to {limit} people"
    _record(conn, household, admin, "limit", detail, note, now)
    return True


@dataclass(frozen=True)
class ReviewSignIn:
    """A sign-in made for Google Play's app review (secret: show it once, never log it).

    Attributes:
        email: The member it signs in.
        signin: Its link and 6-digit code.
        expires_at: When it stops working, if it hasn't been used.
    """

    email: str
    signin: auth.SignIn
    expires_at: datetime


def create_review_signin(
    conn: Connection, household: HouseholdRow, email: str, note: str, admin: str, now: datetime, settings: Settings
) -> ReviewSignIn:
    """Make a sign-in for one of the household's members that works once, for ``admin.review_signin_days``.

    For Google Play's app review of the family app, which can't receive our email
    (ADR 0037): the admin gives the reviewer the email address and the code.
    Recorded in the history, without the code.

    Raises:
        ValueError: If the email isn't a member's, or the note is missing or too long.
    """
    note = check_note(note)
    wanted = auth.normalize_email(email)
    member = next((m for m in auth.list_members(conn, household.id) if m.user.email == wanted), None)
    if member is None:
        raise ValueError("Choose one of this household's members.")
    lifetime = settings.admin.review_signin_lifetime
    signin = auth.create_signin(conn, member.user, now, settings, lifetime=lifetime)
    expires_at = now + lifetime
    detail = f"for {member.user.email}; works once until {expires_at.date().isoformat()}"
    _record(conn, household, admin, "review_signin", detail, note, now)
    return ReviewSignIn(email=member.user.email, signin=signin, expires_at=expires_at)


def mark_left(
    conn: Connection, household: HouseholdRow, note: str, admin: str, now: datetime, settings: Settings
) -> bool:
    """Record that a household has left the service today. It is stopped too, so no alerts are sent.

    Returns:
        False if it had already left (nothing changed or recorded).

    Raises:
        ValueError: If the note is missing or too long.
    """
    note = check_note(note)
    today = now.date()
    changed = conn.execute(
        text("UPDATE households SET left_on = :today, status = :stopped WHERE id = :id AND left_on IS NULL"),
        {"today": today, "stopped": STOPPED, "id": household.id},
    ).rowcount
    if not changed:
        return False
    due = today + timedelta(days=settings.privacy.delete_after_left_days)
    detail = f"left on {today.isoformat()}; delete due {due.isoformat()}"
    _record(conn, household, admin, "left", detail, note, now)
    return True


def undo_left(conn: Connection, household: HouseholdRow, note: str, admin: str, now: datetime) -> bool:
    """Undo "left": the household stays, and stays stopped until it's resumed.

    Returns:
        False if it hadn't left (nothing changed or recorded).

    Raises:
        ValueError: If the note is missing or too long.
    """
    note = check_note(note)
    changed = conn.execute(
        text("UPDATE households SET left_on = NULL WHERE id = :id AND left_on IS NOT NULL"), {"id": household.id}
    ).rowcount
    if not changed:
        return False
    _record(conn, household, admin, "rejoined", "", note, now)
    return True


def delete_household(
    conn: Connection,
    household: HouseholdRow,
    note: str,
    admin: str,
    now: datetime,
    keep_users: frozenset[str] = frozenset(),
) -> int:
    """Delete a household and everything about it (ADR 0034). This cannot be undone.

    Its people, phones (whose tokens stop working), readings, alerts, contacts and
    memberships go, through the database's cascades. Members who then belong to no
    household are deleted too, except addresses in ``keep_users`` (the admins).
    A "deleted" event is recorded first; it and the household's earlier events stay,
    with the household's name, as the record of what was done.

    Returns:
        How many user accounts were deleted with it.

    Raises:
        ValueError: If the note is missing or too long.
    """
    note = check_note(note)
    counts = households.count_household_data(conn, household.id)
    detail = f"{counts['people']} person(s), {counts['phones']} phone(s), {counts['data_rows']} data row(s)"
    _record(conn, household, admin, "deleted", detail, note, now)
    members = [
        row[0]
        for row in conn.execute(text("SELECT user_id FROM members WHERE household_id = :id"), {"id": household.id})
    ]
    households.delete_household(conn, household.id)
    if not members:
        return 0
    return conn.execute(
        text("""
            DELETE FROM users u
            WHERE u.id = ANY(:ids)
              AND NOT EXISTS (SELECT 1 FROM members m WHERE m.user_id = u.id)
              AND NOT (lower(u.email) = ANY(:keep))
        """),
        {"ids": members, "keep": sorted(keep_users) or [""]},
    ).rowcount


@dataclass(frozen=True)
class Deleted:
    """The record kept of a deleted household."""

    created_at: datetime
    admin_email: str
    household_name: str
    detail: str
    note: str


def deleted_households(conn: Connection) -> list[Deleted]:
    """The record of every deleted household, newest first, for the admin list."""
    rows = conn.execute(
        text("""
            SELECT created_at, admin_email, household_name, detail, note FROM admin_events
            WHERE action = 'deleted' ORDER BY created_at DESC
        """)
    ).all()
    return [Deleted(*row) for row in rows]
