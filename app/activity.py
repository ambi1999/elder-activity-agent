"""What counts as activity in a phone's events, in one place for every query (ADR 0041).

Activity is steps increasing (worked out from ``step_readings`` by each query), or one of
these events in ``device_events``:

- the phone sensing **walking, running or cycling** (``rules.ACTIVE_TYPES``);
- the phone being **unlocked** (``screen`` = ``unlocked``, sent by phones from 0.7.3);
- the screen turning **on** when someone **handled** the phone: it moved at least
  ``alerts.picked_up_motion`` (strongest movement in a minute, m/s²) within a minute of
  the screen turning on, or it was unlocked within 2 minutes.

A notification can turn the screen on by itself while the phone lies still, perhaps while
the person can't reach it, so that alone is **not** activity; nor is the screen turning
off, which happens by itself. Those are still stored and shown, as "lit up by itself".

Every query uses :data:`COUNTED_EVENT` against ``device_events`` aliased ``e``, with the
values from :func:`params`, so the alerts, Today, This week and Detailed readings agree.
"""

from typing import Any

from app import rules
from app.settings import Settings, get_settings

# A device_events row (aliased e) that counts as activity. Needs :active_types and :picked_up_motion.
COUNTED_EVENT = """(
    (e.sensor = 'activity' AND e.value = ANY(:active_types))
    OR (e.sensor = 'screen' AND e.value = 'unlocked')
    OR (e.sensor = 'screen' AND e.value = 'on' AND (
        EXISTS (
            SELECT 1 FROM minute_summary ms
            WHERE ms.device_id = e.device_id
              AND ms.minute >= date_trunc('minute', e.recorded_at) - interval '1 minute'
              AND ms.minute <= date_trunc('minute', e.recorded_at) + interval '1 minute'
              AND ms.motion_max >= :picked_up_motion
        )
        OR EXISTS (
            SELECT 1 FROM device_events u
            WHERE u.device_id = e.device_id AND u.sensor = 'screen' AND u.value = 'unlocked'
              AND u.recorded_at >= e.recorded_at AND u.recorded_at < e.recorded_at + interval '2 minutes'
        )
    ))
)"""


def params(settings: Settings | None = None) -> dict[str, Any]:
    """The values :data:`COUNTED_EVENT` needs."""
    settings = settings or get_settings()
    return {"active_types": list(rules.ACTIVE_TYPES), "picked_up_motion": settings.alerts.picked_up_motion}
