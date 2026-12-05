# 0038. Show families how it decides, every reading, and one phone per person

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

Testing showed three sources of doubt. The Today page said "All OK" with only steps, active hours and battery, so families couldn't see why; light, movement and activity type were stored but never shown. A newly connected phone said "No activity in the last 2 days", which sounded like a problem with the person. And a person could have several phones: alerts combine them (activity from any phone; "phone silent" only when all are silent), so a forgotten second phone could hide a dead main phone, and families weren't sure which phone counted.

## Decision

- **How it decides** (`/people/{id}/how-it-works`, and `/how-it-works` from Help with the default settings): what counts as activity (steps, screen on or off, walking, running or cycling, exactly `app/rules.py`), the two alerts with the person's own waking hours and hours, and what it can't know. Every status banner on the Today page links to it ("Why?").
- **Detailed readings** (`/people/{id}/readings?day=`): for each of the 7 days kept, by local hour, and for today the last hour by minute: Active? (the rules' own test), steps, screen turned on, what the phone sensed, light (Dark under 10 lux, Dim under 100, Bright) and movement (Still under 0.1 m/s², Small movements under 0.6, Moving) with their values, and battery. All members see it, as they see the rest of the person's day. It shows nothing the person didn't agree to share on their phone; the privacy policy now says members see these readings.
- **Plain words:** a connected phone with no activity yet is "Phone connected · no activity seen yet"; Settings says "Household: … · you're an owner".
- **One phone per person:** while a person has a phone, "Add a phone" becomes "Replace phone". A new code replaces any phone still waiting to connect at once; a connected phone keeps sending until the new one sends its first data, when it is removed and whoever added the new phone is told by email. No migration: existing extra phones stay until one is removed or replaced.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| Explain and show the readings (chosen) | Families see why, which builds trust; nothing new is collected | More detail on screen; light at night hints at sleep |
| Keep the summary only | Simplest, least revealing | "All OK" is taken on trust; questions go to support |
| Readings for admins only | Helps support | Families still can't see why; the provider sees more than needed |
| Block a second phone | Simple | A phone change means a gap in alerts |
| Allow several phones (before) | Flexible | A forgotten phone can hide a dead one; confusing |

## Consequences

- New modules `app/details.py` (queries) and `app/web_insight.py` (pages); no new tables.
- `households.retire_replaced_phones` runs when a pending phone's first batch is stored; the "connected" email names the replaced phone.
- The thresholds for light and movement words are rough and phone-dependent; they only label the values, which are shown too, and never affect alerts.

## When to revisit

If families find the detail worrying rather than reassuring (consider an owner setting to hide it from viewers), or if tablets or watches become a second source of activity.
