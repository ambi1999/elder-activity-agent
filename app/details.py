"""Every sensor, hour by hour and minute by minute, for the Detailed readings page (ADR 0038).

Families see what the phone actually sent, in plain words, so they can see why
a person shows as active or not. Only what the person agreed to share on their
phone is stored (the "activity" profile: steps, light, battery, screen, activity
and motion; never location), so nothing here is new to the family, only more
detailed. Every phone the person has had counts, as on the Today page.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import rules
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
    screen_on: int = 0  # times the screen turned on
    screen_off: int = 0
    sensed: Counter[str] = field(default_factory=Counter)  # activity types the phone reported, and how often
    light: float | None = None  # average lux
    motion: float | None = None  # average m/s²
    battery: float | None = None  # 0 to 1, the newest reading
    charging: bool | None = None
    readings: int = 0  # items the phone sent for this period

    @property
    def active(self) -> bool:
        """Whether this period counts as activity, exactly as the alert rules decide (app/rules.py)."""
        walked = any(kind in rules.ACTIVE_TYPES for kind in self.sensed)
        return self.steps > 0 or self.screen_on > 0 or self.screen_off > 0 or walked

    @property
    def has_data(self) -> bool:
        """Whether the phone sent anything for this period."""
        return self.readings > 0 or self.steps > 0 or self.screen_on + self.screen_off > 0 or bool(self.sensed)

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
        text("""
            SELECT date_trunc(:unit, recorded_at AT TIME ZONE :tz) AS at, sensor, value, count(*) AS n
            FROM device_events
            WHERE device_id IN (SELECT id FROM devices WHERE person_id = :person AND status <> 'pending')
                  AND recorded_at >= :start AND recorded_at < :end
            GROUP BY 1, 2, 3
        """),
        params,
    ).all()
    for r in events:
        target = row(r.at)
        if r.sensor == "screen":
            if r.value == "on":
                target.screen_on += r.n
            else:
                target.screen_off += r.n
        else:
            target.sensed[r.value] += r.n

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
