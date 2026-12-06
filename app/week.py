"""A person's last 7 days at a glance: steps, active hours, getting up, bedtime and waking in the night (ADR 0039).

"Activity" is exactly what the alert rules count (``app.activity``): steps, the phone being
unlocked or picked up, and the phone sensing walking, running or cycling. From those moments:

- **Went to bed**: the end of the first spell of activity after 7 pm that is followed by at
  least 90 quiet minutes.
- **Got up**: the start of the first spell of activity after bedtime, from 4 am, that lasts
  20 minutes or more.
- **Woke in the night**: the separate spells of activity between the two. Spells are moments
  less than 30 minutes apart.

These are the first of the patterns a later phase learns, so it can say when a night or a
day is unusual for this person (for example, waking five times when it's usually once).
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import activity
from app.access import VisiblePerson
from app.overview import DAYS_SHOWN, day_activity, day_label, local_day_bounds, today

SPELL_GAP = timedelta(minutes=30)  # moments closer than this are one spell of activity
SETTLED = timedelta(minutes=90)  # quiet for this long after a spell means they went to bed
UP_SPELL = timedelta(minutes=20)  # a spell this long in the morning means they got up
BED_FROM = time(19, 0)  # going to bed is looked for from 7 pm
UP_FROM = time(4, 0)  # getting up is looked for from 4 am
NIGHT_ENDS = time(14, 0)  # a night is looked at until 2 pm the next day


@dataclass(frozen=True)
class Night:
    """One night, from the evening before a day to that day's morning.

    Attributes:
        bed: When they went to bed, or None if it can't be told (no data, or no quiet spell).
        up: When they got up, or None if it can't be told yet.
        wakes: Times they were active in between, or None if the night can't be told.
    """

    bed: datetime | None
    up: datetime | None
    wakes: int | None


@dataclass(frozen=True)
class WeekDay:
    """One day's line on the This week page."""

    day: date
    label: str  # "Today", "Yesterday", "Wed 3 Dec"
    steps: int
    active_hours: int
    up: datetime | None  # got up that morning
    bed: datetime | None  # went to bed that evening
    wakes: int | None  # woke in the night before it


def spells(moments: list[datetime]) -> list[tuple[datetime, datetime]]:
    """Group sorted moments into spells of activity: (start, end), moments less than ``SPELL_GAP`` apart."""
    found: list[tuple[datetime, datetime]] = []
    for moment in moments:
        if found and moment - found[-1][1] < SPELL_GAP:
            found[-1] = (found[-1][0], moment)
        else:
            found.append((moment, moment))
    return found


def night(moments: list[datetime], day: date, zone: ZoneInfo) -> Night:
    """The night before ``day``, from that night's sorted activity moments (any outside it are ignored)."""
    evening = datetime.combine(day - timedelta(days=1), BED_FROM, zone)
    morning = datetime.combine(day, UP_FROM, zone)
    end = datetime.combine(day, NIGHT_ENDS, zone)
    found = spells([m for m in moments if evening <= m < end])
    bed_index = next(
        (i for i, (_, finish) in enumerate(found) if i + 1 == len(found) or found[i + 1][0] - finish >= SETTLED),
        None,
    )
    if bed_index is None:
        return Night(None, None, None)
    bed = found[bed_index][1]
    later = found[bed_index + 1 :]
    up_index = next(
        (i for i, (start, finish) in enumerate(later) if start >= morning and finish - start >= UP_SPELL),
        None,
    )
    if up_index is None:
        return Night(bed, None, None)
    return Night(bed, later[up_index][0], up_index)


def _moments(conn: Connection, person: VisiblePerson, start: datetime, end: datetime) -> list[datetime]:
    """Every moment of activity from ``start`` to ``end``, oldest first (the same test as the alert rules)."""
    rows = conn.execute(
        text(f"""
            WITH phones AS (SELECT id FROM devices WHERE person_id = :person AND status <> 'pending'),
            steps AS (
                SELECT recorded_at,
                       steps_total - lag(steps_total) OVER (
                           PARTITION BY device_id, session_id ORDER BY recorded_at) AS delta
                FROM step_readings
                WHERE device_id IN (SELECT id FROM phones) AND recorded_at >= :lookback AND recorded_at < :end
            )
            SELECT recorded_at FROM steps WHERE delta > 0 AND recorded_at >= :start
            UNION ALL
            SELECT e.recorded_at FROM device_events e
            WHERE e.device_id IN (SELECT id FROM phones) AND e.recorded_at >= :start AND e.recorded_at < :end
              AND {activity.COUNTED_EVENT}
            ORDER BY 1
        """),  # noqa: S608 - a constant SQL fragment (app.activity); values are bound
        {
            "person": person.id,
            "start": start,
            "end": end,
            "lookback": start - timedelta(hours=6),
            **activity.params(),
        },
    ).all()
    return [row[0] for row in rows]


def week(conn: Connection, person: VisiblePerson, now: datetime) -> list[WeekDay]:
    """Today and the six days before it, newest first."""
    zone = ZoneInfo(person.timezone)
    last = today(now, person.timezone)
    first = last - timedelta(days=DAYS_SHOWN - 1)
    start, _ = local_day_bounds(first - timedelta(days=1), person.timezone)
    moments = [m.astimezone(zone) for m in _moments(conn, person, start, now)]
    nights = {d: night(moments, d, zone) for d in (first + timedelta(days=n) for n in range(DAYS_SHOWN + 1))}
    days = []
    for n in range(DAYS_SHOWN):
        d = last - timedelta(days=n)
        activity = day_activity(conn, person, d)
        tonight = nights[d + timedelta(days=1)]
        days.append(
            WeekDay(
                day=d,
                label=day_label(d, now, person.timezone),
                steps=activity.steps,
                active_hours=activity.active_hours,
                up=nights[d].up,
                bed=tonight.bed if tonight.up is not None or d < last else None,
                wakes=nights[d].wakes,
            )
        )
    return days
