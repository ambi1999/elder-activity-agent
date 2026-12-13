"""Admin pages for the paid pilot: households, paid-until dates, stopping and resuming, new families (ADR 0032).

Only admins (ADMIN_EMAILS) see these pages, and only with a recent sign-in
(``admin.recent_signin_hours``). Everyone else gets 404, the same answer as for
a page that doesn't exist, so nobody can tell admin pages are there. Every form
needs the session's CSRF token, must come from this site, and needs a note,
which is kept with the action in the household's history (app/admin.py).

Pages:
    GET  /admin                                  households; ?q= searches names and email addresses
    GET  /admin/households/{id}                  one household: people, members, status, history
    POST /admin/households/{id}/paid-until       record the last day paid for
    POST /admin/households/{id}/stop             stop it (needs "confirm"); owners are emailed
    POST /admin/households/{id}/resume           restart it; owners are emailed
    POST /admin/households/{id}/left             record that it left (needs "confirm"); stopped, owners emailed
    POST /admin/households/{id}/rejoined         undo "left" (it stays stopped until resumed)
    POST /admin/households/{id}/delete           delete it and everything about it (needs its name typed);
                                                 owners are emailed (ADR 0034)
    POST /admin/households/{id}/limit            change whether it's a family or a care team, and its people limit
    GET  /admin/families/new                     form;  POST  create a family or care team, its person (optional)
                                                 and owner
    GET  /admin/settings                         the default people limits;  POST saves one (ADR 0045)
"""

from datetime import date, timedelta

from fastapi import APIRouter, BackgroundTasks, Form, Request
from fastapi.responses import HTMLResponse, Response

from app import admin, auth, db, demo, forms, households, legal, messages
from app.brand import get_brand
from app.settings import get_settings
from app.web import go, not_found, parse_id, refused, render, same_site, session_for, utc_now
from app.web_manage import TIMEZONES, _send

router = APIRouter()

DONE = {
    "paid": "Paid-until date saved.",
    "stopped": "Stopped. Its owners have been emailed.",
    "resumed": "Resumed. Its owners have been emailed.",
    "created": "Family created. The owner has been emailed a sign-in link.",
    "unchanged": "Nothing changed: it already had that status.",
    "left": "Recorded as left and stopped. Its owners have been emailed.",
    "rejoined": "No longer recorded as left. It is still stopped: resume it when it should get alerts again.",
    "deleted": "Household deleted. Its owners have been emailed.",
    "limit": "Saved. Owners can add people up to the new limit.",
    "settings": "Saved. New families and care teams start with this limit; existing ones keep theirs.",
}


def _admin(request: Request) -> auth.Session | Response:
    """The signed-in admin, or the response to send instead: sign in, 404, or "sign in again"."""
    session = session_for(request)
    if session is None:
        return go("/signin")
    if not admin.is_admin(session.user.email):
        return not_found(request, session)
    if not admin.signed_in_recently(session, utc_now(), get_settings()):
        hours = get_settings().admin.recent_signin_hours
        body = {
            "title": "Sign in again",
            "text": f"Admin pages need a sign-in within the last {hours} hours. Sign out, then sign in again.",
        }
        return render(request, "message.html", body, session, status=403)
    return session


def _household(request: Request, household_id: str) -> tuple[auth.Session, admin.HouseholdRow] | Response:
    """The admin and the household a page is about, or the response to send instead."""
    found = _admin(request)
    if isinstance(found, Response):
        return found
    hid = parse_id(household_id)
    with db.get_engine().connect() as conn:
        household = admin.find_household(conn, hid) if hid else None
    if household is None:
        return not_found(request, found)
    return found, household


def _paid_until(value: str) -> date | None:
    """A date from the form (YYYY-MM-DD), or None if left empty.

    Raises:
        ValueError: If it isn't a date.
    """
    if not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError as err:
        raise ValueError("Enter the date as YYYY-MM-DD, or leave it empty.") from err


def _today() -> date:
    return utc_now().date()


def _people(household: admin.HouseholdRow) -> str:
    """The household's people for an email, e.g. "Mum and Dad"."""
    return " and ".join(household.people) or household.name


# ---------------------------------------------------------------------------
# Households
# ---------------------------------------------------------------------------


@router.get("/admin", response_class=HTMLResponse, include_in_schema=False)
def admin_home(request: Request, q: str = "", done: str = "") -> Response:
    """Every household, left (deletion due) and stopped first; search by name or email; deleted households."""
    found = _admin(request)
    if isinstance(found, Response):
        return found
    with db.get_engine().connect() as conn:
        rows = admin.list_households(conn, q)
        deleted = admin.deleted_households(conn)
    context = {
        "title": "Admin",
        "tab": "admin",
        "rows": rows,
        "deleted": deleted,
        "q": q,
        "today": _today(),
        "settings": get_settings(),
        "notice": DONE.get(done, ""),
    }
    return render(request, "admin.html", context, found)


@router.get("/admin/households/{household_id}", response_class=HTMLResponse, include_in_schema=False)
def admin_household(request: Request, household_id: str, done: str = "") -> Response:
    """One household: its people and phones, members, status, paid-until date and history."""
    found = _household(request, household_id)
    if isinstance(found, Response):
        return found
    session, household = found
    return _household_page(request, session, household, notice=DONE.get(done, ""))


def _household_page(
    request: Request,
    session: auth.Session,
    household: admin.HouseholdRow,
    notice: str = "",
    problems: dict[str, str] | None = None,
) -> Response:
    with db.get_engine().connect() as conn:
        people = admin.people_in(conn, household.id)
        members = auth.list_members(conn, household.id)
        detail = admin.family_detail(conn, household.id)
        events = admin.history(conn, household.id)
    context = {
        "title": household.name,
        "tab": "admin",
        "up": "/admin",
        "household": household,
        "people": people,
        "members": members,
        "detail": detail,
        "silent_after": timedelta(hours=get_settings().alerts.default_silent_hours),
        "terms_version": legal.TERMS_VERSION,
        "events": events,
        "today": _today(),
        "now": utc_now(),
        "settings": get_settings(),
        "notice": notice,
        "problems": problems or {},
    }
    return render(request, "admin_household.html", context, session, status=400 if problems else 200)


def _form_refused(request: Request, session: auth.Session, csrf: str) -> Response | None:
    if not (same_site(request) and auth.csrf_matches(session, csrf)):
        return refused(request, session)
    return None


@router.post("/admin/households/{household_id}/paid-until", response_class=HTMLResponse, include_in_schema=False)
def admin_paid_until(
    request: Request, household_id: str, csrf: str = Form(""), paid_until: str = Form(""), note: str = Form("")
) -> Response:
    """Record the last day the household has paid for (a record only: nothing stops by itself)."""
    found = _household(request, household_id)
    if isinstance(found, Response):
        return found
    session, household = found
    if (problem := _form_refused(request, session, csrf)) is not None:
        return problem
    problems: dict[str, str] = {}
    forms.check(problems, "paid_until", lambda: _paid_until(paid_until))
    forms.check(problems, "note-paid", lambda: admin.check_note(note))
    if problems:
        return _household_page(request, session, household, problems=problems)
    try:
        with db.get_engine().begin() as conn:
            admin.set_paid_until(conn, household, _paid_until(paid_until), note, session.user.email, utc_now())
    except ValueError as err:
        return _household_page(request, session, household, problems=forms.problem(err))
    return go(f"/admin/households/{household.id}?done=paid")


@router.post("/admin/households/{household_id}/limit", response_class=HTMLResponse, include_in_schema=False)
def admin_limit(
    request: Request,
    household_id: str,
    csrf: str = Form(""),
    kind: str = Form(""),
    people_limit: str = Form(""),
    note: str = Form(""),
) -> Response:
    """Change whether it's a family or a care team, and how many people it can look after (ADR 0045)."""
    found = _household(request, household_id)
    if isinstance(found, Response):
        return found
    session, household = found
    if (problem := _form_refused(request, session, csrf)) is not None:
        return problem
    problems: dict[str, str] = {}
    forms.check(problems, "kind", lambda: admin.check_kind(kind))
    forms.check(problems, "people_limit", lambda: admin.check_limit(people_limit))
    forms.check(problems, "note-limit", lambda: admin.check_note(note))
    if problems:
        return _household_page(request, session, household, problems=problems)
    with db.get_engine().begin() as conn:
        changed = admin.set_kind_and_limit(
            conn, household, kind, admin.check_limit(people_limit), note, session.user.email, utc_now()
        )
    return go(f"/admin/households/{household.id}?done={'limit' if changed else 'unchanged'}")


@router.post("/admin/households/{household_id}/stop", response_class=HTMLResponse, include_in_schema=False)
def admin_stop(
    request: Request,
    background: BackgroundTasks,
    household_id: str,
    csrf: str = Form(""),
    note: str = Form(""),
    confirm: str = Form(""),
) -> Response:
    """Stop a household: members can look but not change anything, no alerts are sent, owners are emailed."""
    return _change_status(request, background, household_id, csrf, note, admin.STOPPED, confirmed=confirm == "yes")


@router.post("/admin/households/{household_id}/resume", response_class=HTMLResponse, include_in_schema=False)
def admin_resume(
    request: Request, background: BackgroundTasks, household_id: str, csrf: str = Form(""), note: str = Form("")
) -> Response:
    """Restart a stopped household; owners are emailed."""
    return _change_status(request, background, household_id, csrf, note, admin.ACTIVE, confirmed=True)


def _change_status(
    request: Request,
    background: BackgroundTasks,
    household_id: str,
    csrf: str,
    note: str,
    status: str,
    confirmed: bool,
) -> Response:
    found = _household(request, household_id)
    if isinstance(found, Response):
        return found
    session, household = found
    if (problem := _form_refused(request, session, csrf)) is not None:
        return problem
    if status == admin.ACTIVE and household.left:
        problems = {"": 'This household has left. Undo "left" first, then resume it.'}
        return _household_page(request, session, household, problems=problems)
    form = "stop" if status == admin.STOPPED else "resume"
    problems = {}
    forms.check(problems, f"note-{form}", lambda: admin.check_note(note))
    if not confirmed:
        problems["confirm-stop"] = "Tick the box to confirm: stopping means no alerts are sent for this household."
    if problems:
        return _household_page(request, session, household, problems=problems)
    try:
        with db.get_engine().begin() as conn:
            changed = admin.set_status(conn, household, status, note, session.user.email, utc_now())
            owners = admin.owner_emails(conn, household.id)
    except ValueError as err:
        return _household_page(request, session, household, problems=forms.problem(err))
    if not changed:
        return go(f"/admin/households/{household.id}?done=unchanged")
    # Owners are always told: a silent stop could leave a family thinking someone is still watching.
    product, people = get_brand().product.name, _people(household)
    message = (
        messages.household_stopped(product, people, get_settings().admin.support_email)
        if status == admin.STOPPED
        else messages.household_resumed(product, people)
    )
    for address in owners:
        background.add_task(_send, address, message)
    return go(f"/admin/households/{household.id}?done={'stopped' if status == admin.STOPPED else 'resumed'}")


# ---------------------------------------------------------------------------
# Leaving, and deleting (ADR 0034)
# ---------------------------------------------------------------------------


@router.post("/admin/households/{household_id}/left", response_class=HTMLResponse, include_in_schema=False)
def admin_left(
    request: Request,
    background: BackgroundTasks,
    household_id: str,
    csrf: str = Form(""),
    note: str = Form(""),
    confirm: str = Form(""),
) -> Response:
    """Record that the household has left: it is stopped, and shown as "Delete due" later. Owners are emailed."""
    found = _household(request, household_id)
    if isinstance(found, Response):
        return found
    session, household = found
    if (problem := _form_refused(request, session, csrf)) is not None:
        return problem
    problems: dict[str, str] = {}
    forms.check(problems, "note-left", lambda: admin.check_note(note))
    if confirm != "yes":
        problems["confirm-left"] = (
            "Tick the box to confirm: leaving stops alerts, and the information is deleted later."
        )
    if problems:
        return _household_page(request, session, household, problems=problems)
    settings = get_settings()
    try:
        with db.get_engine().begin() as conn:
            changed = admin.mark_left(conn, household, note, session.user.email, utc_now(), settings)
            owners = admin.owner_emails(conn, household.id)
    except ValueError as err:
        return _household_page(request, session, household, problems=forms.problem(err))
    if not changed:
        return go(f"/admin/households/{household.id}?done=unchanged")
    delete_on = _today() + timedelta(days=settings.privacy.delete_after_left_days)
    message = messages.household_left(
        get_brand().product.name, _people(household), delete_on.strftime("%-d %B %Y"), settings.admin.support_email
    )
    for address in owners:
        background.add_task(_send, address, message)
    return go(f"/admin/households/{household.id}?done=left")


@router.post("/admin/households/{household_id}/rejoined", response_class=HTMLResponse, include_in_schema=False)
def admin_rejoined(request: Request, household_id: str, csrf: str = Form(""), note: str = Form("")) -> Response:
    """Undo "left": nothing is due for deletion. It stays stopped until resumed."""
    found = _household(request, household_id)
    if isinstance(found, Response):
        return found
    session, household = found
    if (problem := _form_refused(request, session, csrf)) is not None:
        return problem
    try:
        with db.get_engine().begin() as conn:
            changed = admin.undo_left(conn, household, note, session.user.email, utc_now())
    except ValueError as err:
        return _household_page(request, session, household, problems=forms.problem(err, "note-rejoined"))
    return go(f"/admin/households/{household.id}?done={'rejoined' if changed else 'unchanged'}")


@router.post("/admin/households/{household_id}/delete", response_class=HTMLResponse, include_in_schema=False)
def admin_delete(
    request: Request,
    background: BackgroundTasks,
    household_id: str,
    csrf: str = Form(""),
    note: str = Form(""),
    confirm_name: str = Form(""),
) -> Response:
    """Delete the household and everything about it, after its name is typed. Owners are emailed."""
    found = _household(request, household_id)
    if isinstance(found, Response):
        return found
    session, household = found
    if (problem := _form_refused(request, session, csrf)) is not None:
        return problem
    problems: dict[str, str] = {}
    forms.check(problems, "note-delete", lambda: admin.check_note(note))
    if confirm_name.strip() != household.name:
        problems["confirm-name"] = f"Type the household's name exactly ({household.name}) to delete it."
    if problems:
        return _household_page(request, session, household, problems=problems)
    try:
        with db.get_engine().begin() as conn:
            owners = admin.owner_emails(conn, household.id)
            admin.delete_household(
                conn, household, note, session.user.email, utc_now(), keep_users=admin.admin_emails()
            )
    except ValueError as err:
        return _household_page(request, session, household, problems=forms.problem(err))
    message = messages.household_deleted(get_brand().product.name, _people(household))
    for address in owners:
        background.add_task(_send, address, message)
    return go("/admin?done=deleted")


@router.post("/admin/households/{household_id}/review-signin", response_class=HTMLResponse, include_in_schema=False)
def admin_review_signin(
    request: Request, household_id: str, csrf: str = Form(""), email: str = Form(""), note: str = Form("")
) -> Response:
    """Make a sign-in for Google Play's app review and show its code and link once (ADR 0037)."""
    found = _household(request, household_id)
    if isinstance(found, Response):
        return found
    session, household = found
    if (problem := _form_refused(request, session, csrf)) is not None:
        return problem
    problems: dict[str, str] = {}
    forms.check(problems, "note-review", lambda: admin.check_note(note))
    if problems:
        return _household_page(request, session, household, problems=problems)
    try:
        with db.get_engine().begin() as conn:
            review = admin.create_review_signin(
                conn, household, email, note, session.user.email, utc_now(), get_settings()
            )
    except ValueError as err:
        return _household_page(request, session, household, problems=forms.problem(err, "review-email"))
    context = {
        "title": "Sign-in for app review",
        "tab": "admin",
        "up": f"/admin/households/{household.id}",
        "household": household,
        "review": review,
        "signin_page": f"{get_settings().server.public_url}/signin/code",
    }
    return render(request, "admin_review_signin.html", context, session)


@router.post("/admin/demo", response_class=HTMLResponse, include_in_schema=False)
def admin_demo(request: Request, csrf: str = Form("")) -> Response:
    """Create the admin's demo family, or refresh its sample data up to now, then show it (ADR 0039)."""
    found = _admin(request)
    if isinstance(found, Response):
        return found
    session = found
    if (problem := _form_refused(request, session, csrf)) is not None:
        return problem
    with db.get_engine().begin() as conn:
        demo.make_demo(conn, session.user, utc_now())
    return go("/people")


# ---------------------------------------------------------------------------
# A new family
# ---------------------------------------------------------------------------


def _family_form(**values: str) -> dict[str, str]:
    blank = {
        "household": "",
        "kind": "family",
        "people_limit": "",
        "person": "",
        "timezone": TIMEZONES[0],
        "owner_name": "",
        "owner_email": "",
        "paid_until": "",
        "note": "",
    }
    return {**blank, **values}


def _family_problems(form: dict[str, str]) -> dict[str, str]:
    """What's wrong with the new-family form, by field id, in the form's order; empty if nothing."""
    problems: dict[str, str] = {}
    if not 1 <= len(form["household"].strip()) <= 60:
        problems["f-household"] = "Enter the name, up to 60 characters, such as Smith family or Sunrise Home Care."
    forms.check(problems, "f-kind", lambda: admin.check_kind(form["kind"]))
    if form["people_limit"].strip():  # empty: the default for its kind (Admin, Settings)
        forms.check(problems, "f-people_limit", lambda: admin.check_limit(form["people_limit"]))
    # The person is optional: without one, the owner adds the people they look after after signing in.
    if len(form["person"].strip()) > 60:
        problems["f-person"] = "Shorten the name of the person looked after to 60 characters or fewer."
    if form["person"].strip():
        forms.check(
            problems,
            "f-timezone",
            lambda: households.check_timezone(form["timezone"].strip()),
            "Choose where they live from the list, such as Australia/Brisbane.",
        )
    if not 1 <= len(form["owner_name"].strip()) <= 60:
        problems["f-owner_name"] = "Enter the owner's name, up to 60 characters."
    forms.check(
        problems,
        "f-owner_email",
        lambda: auth.normalize_email(form["owner_email"]),
        "Enter the owner's email address, like name@example.com.",
    )
    forms.check(problems, "f-paid_until", lambda: _paid_until(form["paid_until"]))
    forms.check(problems, "f-note", lambda: admin.check_note(form["note"]))
    return problems


def _family_page(request: Request, session: auth.Session, form: dict[str, str], problems: dict[str, str]) -> Response:
    with db.get_engine().connect() as conn:
        defaults = admin.default_limits(conn)
    context = {
        "defaults": {kind: d.value for kind, d in defaults.items()},
        "title": "Create a family",
        "tab": "admin",
        "up": "/admin",
        "form": form,
        "problems": problems,
        "zones": TIMEZONES,
    }
    return render(request, "admin_family.html", context, session, status=400 if problems else 200)


@router.get("/admin/families/new", response_class=HTMLResponse, include_in_schema=False)
def admin_family_page(request: Request) -> Response:
    """The form to create a household, its person and its owner."""
    found = _admin(request)
    if isinstance(found, Response):
        return found
    return _family_page(request, found, _family_form(), {})


@router.post("/admin/families/new", response_class=HTMLResponse, include_in_schema=False)
def admin_family_create(
    request: Request,
    background: BackgroundTasks,
    csrf: str = Form(""),
    household: str = Form(""),
    kind: str = Form("family"),
    people_limit: str = Form(""),
    person: str = Form(""),
    timezone: str = Form(""),
    owner_name: str = Form(""),
    owner_email: str = Form(""),
    paid_until: str = Form(""),
    note: str = Form(""),
) -> Response:
    """Create the household, its person and owner, record it, and email the owner an invitation."""
    found = _admin(request)
    if isinstance(found, Response):
        return found
    session = found
    if (problem := _form_refused(request, session, csrf)) is not None:
        return problem
    settings, now = get_settings(), utc_now()
    form = _family_form(
        household=household,
        kind=kind,
        people_limit=people_limit,
        person=person,
        timezone=timezone,
        owner_name=owner_name,
        owner_email=owner_email,
        paid_until=paid_until,
        note=note,
    )
    if problems := _family_problems(form):
        return _family_page(request, session, form, problems)
    try:
        until = _paid_until(paid_until)
        with db.get_engine().begin() as conn:
            defaults = admin.default_limits(conn)
            limit = admin.check_limit(people_limit) if people_limit.strip() else defaults[kind].value
            new_household = households.create_household(conn, household.strip(), kind, limit)
            if person.strip():
                households.add_person(conn, new_household.id, person.strip(), timezone.strip())
            owner = auth.add_user(conn, owner_email, owner_name.strip())
            auth.add_member(conn, owner.id, new_household.id, "owner", invited_by=session.user.id)
            row = admin.find_household(conn, new_household.id)
            if row is None:  # just created in this transaction, so never expected
                raise RuntimeError("New household not found")
            admin.record_created(conn, row, note, session.user.email, now)
            if until is not None:
                admin.set_paid_until(conn, row, until, note, session.user.email, now)
            signin = auth.create_signin(conn, owner, now, settings, lifetime=settings.web.invite_link_expiry)
    except ValueError as err:  # checked above, so not expected; shown at the top
        return _family_page(request, session, form, {"": str(err)})
    message = messages.invitation(
        get_brand().product.name,
        session.user.display_name,
        person.strip(),
        signin.link,
        settings.web.invite_link_hours,
        signin.code,
        guide=f"{settings.server.public_url}/guide",
    )
    background.add_task(_send, owner.email, message)
    return go(f"/admin/households/{new_household.id}?done=created")


# ---------------------------------------------------------------------------
# Settings: the default people limits (ADR 0045)
# ---------------------------------------------------------------------------


def _settings_page(
    request: Request, session: auth.Session, notice: str = "", problems: dict[str, str] | None = None
) -> Response:
    with db.get_engine().connect() as conn:
        defaults = admin.default_limits(conn)
    context = {
        "title": "Admin settings",
        "tab": "admin",
        "up": "/admin",
        "defaults": defaults,
        "notice": notice,
        "problems": problems or {},
    }
    return render(request, "admin_settings.html", context, session, status=400 if problems else 200)


@router.get("/admin/settings", response_class=HTMLResponse, include_in_schema=False)
def admin_settings_page(request: Request, done: str = "") -> Response:
    """The default people limits for new families and care teams."""
    found = _admin(request)
    if isinstance(found, Response):
        return found
    return _settings_page(request, found, notice=DONE.get(done, ""))


@router.post("/admin/settings", response_class=HTMLResponse, include_in_schema=False)
def admin_settings_save(
    request: Request, csrf: str = Form(""), kind: str = Form(""), value: str = Form(""), note: str = Form("")
) -> Response:
    """Save one default people limit, with a note. Existing families and care teams keep theirs."""
    found = _admin(request)
    if isinstance(found, Response):
        return found
    session = found
    if (problem := _form_refused(request, session, csrf)) is not None:
        return problem
    if kind not in admin.DEFAULT_KEYS:
        return _settings_page(request, session, problems={"": "Choose which default to change."})
    problems: dict[str, str] = {}
    forms.check(problems, f"value-{kind}", lambda: admin.check_limit(value))
    forms.check(problems, f"note-{kind}", lambda: admin.check_note(note))
    if problems:
        return _settings_page(request, session, problems=problems)
    with db.get_engine().begin() as conn:
        admin.set_default_limit(conn, kind, admin.check_limit(value), note, session.user.email, utc_now())
    return go("/admin/settings?done=settings")
