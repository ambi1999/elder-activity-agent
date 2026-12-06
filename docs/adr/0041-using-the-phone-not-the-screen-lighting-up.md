# 0041. Using the phone counts as activity, not the screen lighting up

- **Status:** Accepted
- **Date:** 2026-12-06

## Context

Activity was steps, walking, or the **screen turning on or off** ([ADR 0026](0026-rules-decide-llm-explains.md), EA-FR-RUL-002). Android sends the same "screen on" signal whether a person pressed the button or a message lit the screen by itself, and the screen then turns off by itself. On phones that wake the screen for notifications, every WhatsApp message counted as activity.

That error is in the unsafe direction: if Mum has fallen and the family group chat keeps messaging her, the service kept seeing "activity" and might never raise the no-activity alert.

## Decision

- **The phone app records unlocking** (logger 0.7.3, protocol 1.2.0): a `screen` reading with `on: true, unlocked: true` when someone gets past the lock screen (Android's `ACTION_USER_PRESENT`). It's stored as a `screen` event with the value `unlocked` (migration 0013 describes it).
- **What counts as activity** (`app/activity.py`, one SQL test used by the alerts, Today, This week and Detailed readings):
  - steps increasing; walking, running or cycling, as before;
  - the phone being **unlocked**;
  - the screen turning **on** when the phone was **handled**: it moved at least `alerts.picked_up_motion` (0.8 m/s², the strongest movement in a minute) within a minute, or it was unlocked within 2 minutes. This covers checking the time without unlocking, and phones that send no `unlocked` (before 0.7.3).
- **No longer activity:** the screen turning on while the phone lies still and isn't unlocked, and the screen turning off.
- **Shown, not hidden:** Detailed readings shows these as "lit up by itself, not counted", and How it decides says why, so families can see what happened.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| Unlocking, or screen on with movement (chosen) | Notifications on a still phone don't count; checking the time still does | Needs a phone app update for `unlocked`; the movement threshold is a first guess |
| Screen on with movement only (no app change) | Quicker | Misses someone checking the time with the phone on a table |
| Stop counting the screen | Simplest | Misses someone in bed using their phone: more false alerts |

## Consequences

- An alert can no longer be held off by messages alone. Someone who only glances at a phone lying flat, without unlocking or moving it, isn't counted; their steps and walking still are.
- `alerts.picked_up_motion` is a first guess. Detailed readings shows the movement and every "lit up by itself", so it can be tuned from pilot data. A phone vibrating hard on a table might pass it; unlocking is the stronger signal.
- Older phones keep working: their screen-on counts when the phone moved.

## When to revisit

After a few weeks of pilot data, check how often "lit up by itself" appears and whether `picked_up_motion` should move.
