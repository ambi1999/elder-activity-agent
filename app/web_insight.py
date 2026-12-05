"""Pages that show families how Elder Activity decides, and what the phone sent (ADR 0038).

    GET /how-it-works                       how activity and alerts are decided, with the default settings
    GET /people/{id}/how-it-works           the same, with this person's own alert settings
    GET /people/{id}/readings?day=...       every sensor for one day as charts and by hour, and the last hour by minute
    GET /people/{id}/week                   the last 7 days: steps, active hours, getting up, bed, nights (ADR 0039)

Any member of the person's household may see them, owners and viewers alike.
"""

from datetime import date, time, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from app import alerts, db, details, overview, rules, week
from app.settings import get_settings
from app.web import go, not_found, render, session_for, utc_now
from app.web_manage import _base, _person

router = APIRouter()


def _timing_words(timing: rules.AlertTiming) -> dict[str, str | int]:
    """A person's alert settings as the page shows them: "8:00 am", "9:00 pm", hours."""

    def clock(t: time) -> str:
        return t.strftime("%-I:%M %p").lower()

    return {
        "waking_from": clock(timing.waking_from),
        "waking_to": clock(timing.waking_to),
        "inactive_hours": timing.inactive_hours,
        "silent_hours": timing.silent_hours,
    }


def _context(timing: rules.AlertTiming) -> dict[str, object]:
    return {
        "timing": _timing_words(timing),
        "active_types": [details.ACTIVITY_WORDS[t] for t in rules.ACTIVE_TYPES],
        "stale_hours": int(overview.STALE_DATA.total_seconds() // 3600),
    }


@router.get("/how-it-works", response_class=HTMLResponse, include_in_schema=False)
def how_it_works(request: Request) -> Response:
    """How Elder Activity decides, with the default alert settings (linked from Help)."""
    session = session_for(request)
    if session is None:
        return go("/signin")
    timing = alerts.default_timing(get_settings())
    context = {"title": "How Elder Activity decides", "tab": "settings", "up": "/help", "person": None}
    return render(request, "how_it_works.html", {**context, **_context(timing)}, session)


@router.get("/people/{person_id}/how-it-works", response_class=HTMLResponse, include_in_schema=False)
def person_how_it_works(request: Request, person_id: str) -> Response:
    """How Elder Activity decides, with this person's own alert settings (the "Why?" link)."""
    found = _person(request, person_id)
    if isinstance(found, Response):
        return found
    session, person = found
    with db.get_engine().connect() as conn:
        timing = alerts.get_timing(conn, person.id, get_settings())
    context = _base(person, "How it decides", **_context(timing))
    return render(request, "how_it_works.html", context, session)


@router.get("/people/{person_id}/readings", response_class=HTMLResponse, include_in_schema=False)
def readings_page(request: Request, person_id: str, day: str = "") -> Response:
    """Every sensor for one of the days the app keeps, by hour; for today, also the last hour by minute."""
    found = _person(request, person_id)
    if isinstance(found, Response):
        return found
    session, person = found
    now = utc_now()
    today = overview.today(now, person.timezone)
    try:
        wanted = date.fromisoformat(day) if day else today
    except ValueError:
        return not_found(request, session)
    if not 0 <= (today - wanted).days < overview.DAYS_SHOWN:
        return not_found(request, session)  # only the days the app keeps
    with db.get_engine().connect() as conn:
        hours = details.by_hour(conn, person, wanted, now)
        minutes = details.last_hour(conn, person, now) if wanted == today else []
    label = overview.day_label(wanted, now, person.timezone)
    days = [today - timedelta(days=n) for n in range(overview.DAYS_SHOWN)]
    context = _base(
        person,
        "Detailed readings",
        hours=hours,
        charts=details.day_charts(hours),
        minutes=minutes,
        label=label,
        day=wanted,
        days=[(d, overview.day_label(d, now, person.timezone)) for d in days],
        is_today=wanted == today,
        thresholds={
            "dark": details.DARK_LUX,
            "dim": details.DIM_LUX,
            "still": details.STILL_MOTION,
            "small": details.SMALL_MOTION,
        },
    )
    return render(request, "readings.html", context, session)


@router.get("/people/{person_id}/week", response_class=HTMLResponse, include_in_schema=False)
def week_page(request: Request, person_id: str) -> Response:
    """The last 7 days at a glance, to compare days: steps, active hours, getting up, bed, nights."""
    found = _person(request, person_id)
    if isinstance(found, Response):
        return found
    session, person = found
    now = utc_now()
    with db.get_engine().connect() as conn:
        days = week.week(conn, person, now)
    oldest_first = list(reversed(days))
    biggest_steps = max((d.steps for d in days), default=0) or 1
    biggest_wakes = max((d.wakes or 0 for d in days), default=0) or 1
    context = _base(
        person,
        "This week",
        days=days,
        labels=[d.day.strftime("%a") for d in oldest_first],
        charts=[
            ("Steps", [d.steps / biggest_steps for d in oldest_first], [f"{d.steps:,}" for d in oldest_first]),
            ("Active hours", [d.active_hours / 24 for d in oldest_first], [str(d.active_hours) for d in oldest_first]),
            (
                "Woke in the night",
                [(d.wakes or 0) / biggest_wakes for d in oldest_first],
                ["–" if d.wakes is None else str(d.wakes) for d in oldest_first],
            ),
        ],
        table_days=[d.label for d in oldest_first],
    )
    return render(request, "week.html", context, session)
