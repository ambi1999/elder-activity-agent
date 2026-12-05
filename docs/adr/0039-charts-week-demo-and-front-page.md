# 0039. Charts of every sensor, This week, a demo family and a front page

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

To show Elder Activity to families quickly, the web app needed to make patterns visible and be demonstrable without a real phone. Families asked to see more than steps (light, movement, the screen), and how a day compares with the rest of the week. A later phase will learn each person's usual pattern and alert on unusual nights or days (for example, waking five times when it's usually once), which needs the same measures. Light and movement were recorded but not explained.

## Decision

- **Charts in Detailed readings:** one small bar chart per sensor for the chosen day by local hour: steps, screen turned on, moving about (walking, running, cycling sensed), light (log scale, as eyes see it), movement and battery. Each has a table version.
- **This week** (`/people/{id}/week`): the last 7 days side by side. Charts of steps, active hours and times woken in the night; a table with when they got up and went to bed. Worked out from the alert rules' activity test, in `app/week.py`:
  - *Went to bed*: the end of the first spell of activity after 7 pm followed by 90 quiet minutes.
  - *Got up*: the start of the first spell from 4 am lasting 20 minutes or more.
  - *Woke in the night*: separate spells between them (moments under 30 minutes apart are one spell).
  A dash where it can't be told. These are the measures the pattern phase will learn.
- **Overview sparkline:** each person's card shows today's steps by hour.
- **Why light and movement are kept:** How it decides and the privacy policy say they don't affect alerts yet and are kept (7 days) to learn usual waking and bedtimes. Terms version 2026-12-05, so everyone agrees again.
- **Demo family:** an admin button creates, or refreshes, a household "Demo family" (`households.demo`, migration 0012) owned by the admin, with Mum and Dad and 7 days of believable sample readings up to now (Mum usually wakes once a night, five times last night). The alert check skips demo households.
- **Front page:** a visitor who isn't signed in sees what it is, how it works, privacy, "not an emergency service", and how to join the pilot, with Sign in. No prices or payment steps, as the family app shows this page (Google Play's payments policy).

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| Charts and a week view (chosen) | Patterns at a glance; the measures the pattern phase needs | More on screen |
| Tables only | Simple | Patterns are hard to see |
| "Up since" headline | Reassuring | Wrong after a nap or an early night; dropped |
| Demo with screenshots only | No code | Can't be clicked through or refreshed |

## Consequences

- No new readings are stored; `households.demo` is the only schema change.
- Daily summaries kept longer, with a configurable number of days, are the next step, then pattern alerts once there are a few weeks of data.

## When to revisit

If the bedtime and getting-up rules misread real phones (tune the times in `app/week.py`), or when the pattern phase replaces fixed times with each person's usual range.
