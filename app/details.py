"""Every sensor, hour by hour and minute by minute, for the Detailed readings page (ADR 0038).

Families see what the phone actually sent, in plain words, so they can see why
a person shows as active or not. The screen lighting up by itself, such as for a
notification while the phone lies still, is shown but not counted (ADR 0041).
Only what the person agreed to share on their phone is stored (the "activity"
profile: steps, light, battery, screen, activity and motion; never location), so
nothing here is new to the family, only more detailed. Every phone the person has had counts, as on the Today page.
"""

import math
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import activity, rules
from app.access import VisiblePerson
from app.overview import local_day_bounds

# Light (average lux) in words. Rough, as phones' light sensors differ.
DARK_LUX = 10.0  # below: a dark room, or the phone in a bag or pocket
DIM_LUX = 100.0  # below: a dim room; above: a lit room or daylight
# Movement (average acceleration without gravity, m/s²) in words.
STILL_MOTION = 0.1  # below: lying still, for example on a table
SMALL_MOTION = 0.6  # below: small movements, such as being held; above: carried or walking

LAST_MINUTES = 60  # the minute-by-minute table covers the last hour

ACTIVITY_WORDS = {
    "walking": "walking",
    "running": "running",
    "on_bicycle": "cycling",
    "in_vehicle": "in a vehicle",
    "still": "still",
    "tilting": "tilted",
    "unknown": "unclear",
}


def light_words(lux: float | None) -> str:
    """The light level in words: Dark, Dim or Bright; empty if there was none."""
    if lux is None:
        return ""
    if lux < DARK_LUX:
        return "Dark"
    return "Dim" if lux < DIM_LUX else "Bright"


def motion_words(level: float | None) -> str:
    """The movement level in words: Still, Small movements or Moving; empty if there was none."""
    if level is None:
        return ""
    if level < STILL_MOTION:
        return "Still"
    return "Small movements" if level < SMALL_MOTION else "Moving"


@dataclass
class Row:
    """One hour, or one minute, of readings."""

    start: datetime  # in the person's time zone
    steps: int = 0
    screen_on: int = 0  # times the screen turned on and someone used the phone (counted, app.activity)
    screen_lit: int = 0  # times it lit up by itself, such as for a notification (not counted)
    unlocked: int = 0  # times the phone was unlocked (phones from 0.7.3)
    screen_off: int = 0
    sensed: Counter[str] = field(default_factory=Counter)  # activity types the phone reported, and how often
    light: float | None = None  # average lux
    motion: float | None = None  # average m/s²
    battery: float | None = None  # 0 to 1, the newest reading
    charging: bool | None = None
    readings: int = 0  # items the phone sent for this period

    @property
    def active(self) -> bool:
        """Whether this period counts as activity, exactly as the alert rules decide (app/activity.py)."""
        walked = any(kind in rules.ACTIVE_TYPES for kind in self.sensed)
        return self.steps > 0 or self.screen_on > 0 or self.unlocked > 0 or walked

    @property
    def has_data(self) -> bool:
        """Whether the phone sent anything for this period."""
        screen = self.screen_on + self.screen_lit + self.unlocked + self.screen_off
        return self.readings > 0 or self.steps > 0 or screen > 0 or bool(self.sensed)

    @property
    def sensed_words(self) -> str:
        """What the phone sensed, most often first: "walking, still"."""
        return ", ".join(ACTIVITY_WORDS.get(kind, kind) for kind, _ in self.sensed.most_common())

    @property
    def light_words(self) -> str:
        """The light level in words."""
        return light_words(self.light)

    @property
    def motion_words(self) -> str:
        """The movement level in words."""
        return motion_words(self.motion)


def screen_words(row: Row) -> str:
    """The screen for one period in words: "2", "2, and 3 lit up by itself", or "0" (Detailed readings)."""
    lit = f", and {row.screen_lit} lit up by itself" if row.screen_lit else ""
    return f"{row.screen_on}{lit}"


def _rows(conn: Connection, person: VisiblePerson, start: datetime, end: datetime, unit: str) -> list[Row]:
    """Readings from ``start`` to ``end``, by ``unit`` ("hour" or "minute") in the person's time zone."""
    tz = person.timezone
    params: dict[str, Any] = {"person": person.id, "tz": tz, "start": start, "end": end, "unit": unit}
    # Each query buckets by local wall-clock time (date_trunc of "AT TIME ZONE"), so
    # hours follow the person's clock, daylight saving included. Pending phones have no data.
    rows: dict[datetime, Row] = {}

    def row(local: datetime) -> Row:
        if local not in rows:
            rows[local] = Row(start=local)
        return rows[local]

    steps = conn.execute(
        text("""
            WITH steps AS (
                SELECT recorded_at,
                       steps_total - lag(steps_total) OVER (
                           PARTITION BY device_id, session_id ORDER BY recorded_at) AS delta
                FROM step_readings
                WHERE device_id IN (SELECT id FROM devices WHERE person_id = :person AND status <> 'pending')
                  AND recorded_at >= :lookback AND recorded_at < :end
            )
            SELECT date_trunc(:unit, recorded_at AT TIME ZONE :tz) AS at, sum(delta)::bigint AS steps
            FROM steps WHERE delta > 0 AND recorded_at >= :start GROUP BY 1
        """),
        {**params, "lookback": start - timedelta(hours=6)},
    ).all()
    for r in steps:
        row(r.at).steps += int(r.steps)

    events = conn.execute(
        text(f"""
            SELECT date_trunc(:unit, e.recorded_at AT TIME ZONE :tz) AS at, e.sensor, e.value,
                   {activity.COUNTED_EVENT} AS counted, count(*) AS n
            FROM device_events e
            WHERE e.device_id IN (SELECT id FROM devices WHERE person_id = :person AND status <> 'pending')
                  AND e.recorded_at >= :start AND e.recorded_at < :end
            GROUP BY 1, 2, 3, 4
        """),  # noqa: S608 - a constant SQL fragment (app.activity); values are bound
        {**params, **activity.params()},
    ).all()
    for r in events:
        target = row(r.at)
        if r.sensor != "screen":
            target.sensed[r.value] += r.n
        elif r.value == "unlocked":
            target.unlocked += r.n
        elif r.value == "on" and r.counted:
            target.screen_on += r.n
        elif r.value == "on":
            target.screen_lit += r.n
        else:
            target.screen_off += r.n

    summaries = conn.execute(
        text("""
            SELECT date_trunc(:unit, minute AT TIME ZONE :tz) AS at,
                   sum(light_sum) / nullif(sum(light_samples), 0) AS light,
                   sum(motion_sum) / nullif(sum(motion_samples), 0) AS motion,
                   (array_agg(battery_level ORDER BY battery_at DESC) FILTER (WHERE battery_at IS NOT NULL))[1]
                       AS battery,
                   (array_agg(battery_charging ORDER BY battery_at DESC) FILTER (WHERE battery_at IS NOT NULL))[1]
                       AS charging,
                   sum(readings)::bigint AS readings
            FROM minute_summary
            WHERE device_id IN (SELECT id FROM devices WHERE person_id = :person AND status <> 'pending')
                  AND minute >= :start AND minute < :end
            GROUP BY 1
        """),
        params,
    ).all()
    for r in summaries:
        target = row(r.at)
        target.light, target.motion = r.light, r.motion
        target.battery, target.charging = r.battery, r.charging
        target.readings += int(r.readings or 0)

    return [rows[k] for k in sorted(rows)]


def by_hour(conn: Connection, person: VisiblePerson, day: date, now: datetime) -> list[Row]:
    """The person's readings for one local day, by hour; hours with nothing sent are left out."""
    start, end = local_day_bounds(day, person.timezone)
    return [r for r in _rows(conn, person, start, min(end, now), "hour") if r.has_data]


def last_hour(conn: Connection, person: VisiblePerson, now: datetime) -> list[Row]:
    """The person's readings for the last hour, by minute, newest first."""
    rows = _rows(conn, person, now - timedelta(minutes=LAST_MINUTES), now, "minute")
    return [r for r in reversed(rows) if r.has_data]


# ---------------------------------------------------------------------------
# Charts: each sensor through the day, to see the pattern at a glance
# ---------------------------------------------------------------------------

HOURS = 24
LIGHT_TOP = 1000.0  # lux at the top of the light chart (bright indoor light); brighter is drawn as full
MOVEMENT_TOP = 2.0  # m/s² at the top of the movement chart (walking); more is drawn as full


@dataclass(frozen=True)
class Chart:
    """One sensor through a day, by local hour: bar heights from 0 to 1, and the same as words for the table.

    Attributes:
        title: What it shows, e.g. "Steps".
        note: How to read it, in one short line.
        heights: 24 bar heights, 0 to 1 (0 where nothing was sent).
        values: 24 values in words for the table version ("" where nothing was sent).
    """

    title: str
    note: str
    heights: list[float]
    values: list[str]


def _scaled(values: list[float | None], top: float | None = None) -> list[float]:
    """Heights from 0 to 1: each value over ``top``, or over the largest value if no ``top``."""
    biggest = top or max((v for v in values if v), default=0.0)
    return [min(1.0, (v or 0.0) / biggest) if biggest else 0.0 for v in values]


def _light_height(lux: float | None) -> float:
    """Light on a log scale, as eyes see it: 1 lux is low, 10 a dim room, 1000 bright indoor light."""
    if not lux or lux <= 0:
        return 0.0
    return min(1.0, math.log10(lux + 1) / math.log10(LIGHT_TOP + 1))


def day_charts(rows: list[Row]) -> list[Chart]:
    """One chart per sensor for a day, from its rows by hour (``by_hour``)."""
    hour: dict[int, Row] = {r.start.hour: r for r in rows}
    each = [hour.get(h) for h in range(HOURS)]

    def words(make: Callable[[Row], str]) -> list[str]:
        return [make(r) if r is not None and r.has_data else "" for r in each]

    moving = [sum(n for kind, n in r.sensed.items() if kind in rules.ACTIVE_TYPES) if r else 0 for r in each]
    return [
        Chart(
            "Steps",
            "From the phone's step counter, while it's carried.",
            _scaled([r.steps if r else 0 for r in each]),
            words(lambda r: f"{r.steps:,}"),
        ),
        Chart(
            "Phone used",
            "Times the screen was turned on and the phone unlocked or picked up. Lit up by itself doesn't count.",
            _scaled([r.screen_on if r else 0 for r in each]),
            words(screen_words),
        ),
        Chart(
            "Moving about",
            "Times the phone sensed walking, running or cycling.",
            _scaled([float(n) for n in moving]),
            [str(n) if each[h] is not None else "" for h, n in enumerate(moving)],
        ),
        Chart(
            "Light",
            "Room light at the phone: low bars are dark, high bars bright.",
            [_light_height(r.light if r else None) for r in each],
            words(lambda r: f"{r.light_words} ({round(r.light)} lux)" if r.light is not None else ""),
        ),
        Chart(
            "Movement",
            "How much the phone itself moved.",
            _scaled([r.motion if r else None for r in each], MOVEMENT_TOP),
            words(lambda r: r.motion_words),
        ),
        Chart(
            "Battery",
            "The phone's charge at the end of each hour.",
            [r.battery if r and r.battery is not None else 0.0 for r in each],
            words(
                lambda r: (
                    f"{round(r.battery * 100)}%" + (" charging" if r.charging else "") if r.battery is not None else ""
                )
            ),
        ),
    ]
