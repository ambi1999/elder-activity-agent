"""A demo household with sample readings, to show the web app without a real phone (ADR 0039).

The admin makes it from the admin pages and becomes its owner. It has Mum and Dad, each
with a phone and the last 7 days of minute-by-minute readings in the same shape a real
phone sends: steps, the screen on, unlocked and off, activity, light, movement and battery,
and now and then the screen lit up by a message while the phone lies still. Mum usually
wakes once a night, but five times last night; Dad has short afternoon naps. The alert
check skips demo households (``households.demo``), and making it again replaces the
sample data, up to the minute, so it can be shown at any time.
"""

import random
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import auth, devices, households

DEMO_NAME = "Demo family"
TIMEZONE = "Australia/Brisbane"
DAYS = 7  # today and the six days before, as the web app shows
PEOPLE = ("Mum", "Dad")
WALKING = "walking"
STILL = "still"
SETTLING = timedelta(minutes=30)  # steps every minute this long after getting up and before bed


@dataclass
class Readings:
    """Sample rows for one phone, ready to insert."""

    steps: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    minutes: list[dict[str, Any]] = field(default_factory=list)


def make_demo(conn: Connection, owner: auth.User, now: datetime) -> uuid.UUID:
    """Create the admin's demo household, or refresh its sample data; returns its ID.

    Args:
        conn: Open connection; the caller commits.
        owner: The admin, who becomes (or already is) its owner.
        now: Current time (UTC); sample data runs up to it.
    """
    found = conn.execute(
        text("""
            SELECT h.id FROM households h JOIN members m ON m.household_id = h.id
            WHERE h.demo AND m.user_id = :owner ORDER BY h.created_at LIMIT 1
        """),
        {"owner": owner.id},
    ).scalar()
    household_id = found or _create(conn, owner)
    phones = conn.execute(
        text("""
            SELECT p.display_name, d.id FROM people p JOIN devices d ON d.person_id = p.id
            WHERE p.household_id = :household AND d.status = 'active' ORDER BY p.display_name
        """),
        {"household": household_id},
    ).all()
    for name, device_id in phones:
        _replace_readings(conn, device_id, sample(device_id, name, now))
    return household_id


def _create(conn: Connection, owner: auth.User) -> uuid.UUID:
    household = households.create_household(conn, DEMO_NAME)
    conn.execute(text("UPDATE households SET demo = true WHERE id = :id"), {"id": household.id})
    auth.add_member(conn, owner.id, household.id, "owner")
    for name in PEOPLE:
        person = households.add_person(conn, household.id, name, TIMEZONE)
        devices.create_device(conn, f"{name}'s phone (demo)", TIMEZONE, person_id=person.id)
    return household.id


def _replace_readings(conn: Connection, device_id: uuid.UUID, readings: Readings) -> None:
    conn.execute(text("DELETE FROM step_readings WHERE device_id = :d"), {"d": device_id})
    conn.execute(text("DELETE FROM device_events WHERE device_id = :d"), {"d": device_id})
    conn.execute(text("DELETE FROM minute_summary WHERE device_id = :d"), {"d": device_id})
    if readings.steps:
        conn.execute(
            text("""
                INSERT INTO step_readings (device_id, session_id, recorded_at, steps_total)
                VALUES (:device_id, :session_id, :at, :total)
            """),
            readings.steps,
        )
    if readings.events:
        conn.execute(
            text("""
                INSERT INTO device_events (device_id, sensor, recorded_at, value, confidence)
                VALUES (:device_id, :sensor, :at, :value, :confidence)
            """),
            readings.events,
        )
    if readings.minutes:
        conn.execute(
            text("""
                INSERT INTO minute_summary (device_id, minute, light_sum, light_samples, light_max, light_min,
                    motion_sum, motion_samples, motion_max, motion_min, battery_level, battery_charging,
                    battery_at, readings, updated_at)
                VALUES (:device_id, :minute, :light, 1, :light, :light, :motion, 1, :motion, :motion,
                    :battery, :charging, :minute, 3, now())
            """),
            readings.minutes,
        )
    conn.execute(text("UPDATE devices SET last_seen_at = now() WHERE id = :d"), {"d": device_id})


# ---------------------------------------------------------------------------
# The sample data
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DayPlan:
    """One sample day: when they got up and went to bed, walks, naps and night wake-ups."""

    wake: datetime
    sleep: datetime
    walks: list[tuple[datetime, datetime]]
    naps: list[tuple[datetime, datetime]]
    night_wakes: list[datetime]  # in the early hours of this day, before ``wake``


def plan(day: date, name: str, days_ago: int, zone: ZoneInfo) -> DayPlan:
    """A believable day for ``name``, the same each time for the same date."""
    rng = random.Random(f"{name}:{day.isoformat()}")  # noqa: S311 - sample data, not security
    start = datetime.combine(day, time(), zone)
    wake = start + timedelta(hours=6, minutes=30 + rng.randint(0, 50))
    sleep = start + timedelta(hours=21, minutes=rng.randint(0, 75))
    walks = [
        _span(start, 9, rng.randint(0, 40), rng.randint(30, 45)),
        _span(start, 15, rng.randint(0, 60), rng.randint(15, 30)),
    ]
    naps = [_span(start, 13, 30 + rng.randint(0, 30), rng.randint(40, 70))] if name == "Dad" else []
    # Mum usually wakes once a night, but five times last night (the early hours of today).
    usual = rng.choice([1, 1, 1, 0, 2]) if name == "Mum" else rng.choice([0, 1, 1])
    count = 5 if name == "Mum" and days_ago == 0 else usual
    # Between 1 am and 5 am, at least 35 minutes apart, so each one is a separate time awake.
    slots = sorted(rng.sample(range(60, 300, 45), count))
    night_wakes = [start + timedelta(minutes=m + rng.randint(0, 10)) for m in slots]
    return DayPlan(wake, sleep, walks, naps, night_wakes)


def _span(start: datetime, hour: int, offset: int, length: int) -> tuple[datetime, datetime]:
    begin = start + timedelta(hours=hour, minutes=offset)
    return begin, begin + timedelta(minutes=length)


def _within(moment: datetime, spans: list[tuple[datetime, datetime]]) -> bool:
    return any(begin <= moment < end for begin, end in spans)


def sample(device_id: uuid.UUID, name: str, now: datetime) -> Readings:
    """Minute-by-minute sample readings for the last ``DAYS`` days, up to ``now``."""
    zone = ZoneInfo(TIMEZONE)
    today = now.astimezone(zone).date()
    readings = Readings()
    # One day more than shown, so the oldest day's night (from the evening before) is complete.
    for days_ago in range(DAYS, -1, -1):
        day = today - timedelta(days=days_ago)
        _sample_day(readings, device_id, plan(day, name, days_ago, zone), now)
    return readings


def _sample_day(readings: Readings, device_id: uuid.UUID, day: DayPlan, now: datetime) -> None:
    rng = random.Random(f"{device_id}:{day.wake.isoformat()}")  # noqa: S311 - sample data
    start = day.wake.replace(hour=0, minute=0)
    session = f"demo-{start.date().isoformat()}"
    wakes = [(w, w + timedelta(minutes=5)) for w in day.night_wakes]
    total, next_screen = 0, day.wake
    for minute in range(24 * 60):
        moment = start + timedelta(minutes=minute)
        if moment > now:
            break
        awake = day.wake <= moment < day.sleep and not _within(moment, day.naps)
        walking, night_wake = _within(moment, day.walks), _within(moment, wakes)
        # Busy for a while after getting up and before bed, so both are clear in every sample.
        settling = day.wake <= moment < day.wake + SETTLING or day.sleep - SETTLING <= moment < day.sleep
        if walking:
            steps = rng.randint(60, 90)
        elif settling or (awake and rng.random() < 0.15):
            steps = rng.randint(5, 25)
        else:
            steps = 0
        steps += rng.randint(10, 25) if night_wake and moment in day.night_wakes else 0
        if steps:
            total += steps
            readings.steps.append({"device_id": device_id, "session_id": session, "at": moment, "total": total})
        if moment in day.night_wakes or (awake and moment >= next_screen):
            _screen(readings, device_id, moment, rng.randint(2, 5))
            next_screen = moment + timedelta(minutes=rng.randint(35, 90))
        elif not awake and not night_wake and minute % 97 == 0 and rng.random() < 0.3:
            _lit(readings, device_id, moment)
        for begin, end in day.walks:
            if moment in (begin, end):
                value = WALKING if moment == begin else STILL
                readings.events.append(_event(device_id, "activity", moment, value, 90))
        readings.minutes.append(_minute(device_id, moment, day, awake, walking, night_wake, rng))


def _screen(readings: Readings, device_id: uuid.UUID, moment: datetime, minutes: int) -> None:
    """Someone used the phone: the screen on, unlocked, then off."""
    readings.events.append(_event(device_id, "screen", moment, "on", None))
    readings.events.append(_event(device_id, "screen", moment + timedelta(seconds=4), "unlocked", None))
    readings.events.append(_event(device_id, "screen", moment + timedelta(minutes=minutes), "off", None))


def _lit(readings: Readings, device_id: uuid.UUID, moment: datetime) -> None:
    """A message lit the screen while nobody touched the phone: shown, but not activity (ADR 0041)."""
    readings.events.append(_event(device_id, "screen", moment, "on", None))
    readings.events.append(_event(device_id, "screen", moment + timedelta(seconds=10), "off", None))


def _event(device_id: uuid.UUID, sensor: str, at: datetime, value: str, confidence: int | None) -> dict[str, Any]:
    return {"device_id": device_id, "sensor": sensor, "at": at, "value": value, "confidence": confidence}


def _minute(
    device_id: uuid.UUID,
    moment: datetime,
    day: DayPlan,
    awake: bool,
    walking: bool,
    night_wake: bool,
    rng: random.Random,
) -> dict[str, Any]:
    hour = moment.hour
    if night_wake:
        light, motion = rng.uniform(90, 160), rng.uniform(0.2, 0.4)
    elif awake:
        light = rng.uniform(300, 900) if 8 <= hour < 17 else rng.uniform(80, 160)
        motion = rng.uniform(1.2, 2.0) if walking else rng.uniform(0.1, 0.45)
    else:
        light, motion = rng.uniform(0, 2), rng.uniform(0.0, 0.03)
    if moment >= day.sleep:
        charging, level = True, min(1.0, 0.3 + (moment - day.sleep).total_seconds() / 60 * 0.01)
    elif moment < day.wake:
        charging, level = True, 1.0
    else:
        charging, level = False, max(0.15, 1.0 - (moment - day.wake).total_seconds() / 60 * 0.0008)
    return {
        "device_id": device_id,
        "minute": moment,
        "light": round(light, 1),
        "motion": round(motion, 3),
        "battery": round(level, 2),
        "charging": charging,
    }
