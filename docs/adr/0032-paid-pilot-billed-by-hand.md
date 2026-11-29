# 0032. Run a paid pilot billed by hand: admin pages, paid-until dates and a household switch

- **Status:** Accepted (implemented)
- **Date:** 2026-11-29

## Context

The goal is to reach paying customers quickly, with fewer features: a one-month pilot with a few families, then improvements from their feedback, then a wider launch. Stripe billing (ADR 0030, release B) is several pull requests away and isn't worth it for a handful of families. The pilot price is a token amount ($5 a month), agreed with each family and paid by bank transfer, with bank details sent by email.

The developer needs to set up families, record who has paid, and be able to stop the service for a household that doesn't pay, even if that's never used.

## Decision

- **Admin pages inside the web app** (`/admin`), only for addresses in the `ADMIN_EMAILS` environment variable, with a sign-in in the last `admin.recent_signin_hours` (12). Everyone else gets 404, so the pages can't be found. `scripts/household.py` has the same actions (`paid-until`, `stop`, `resume`) as a fallback.
- **On each household, a paid-until date:** a record typed by the admin after a transfer. **Nothing stops automatically** when it passes; the list shows the household as overdue.
- **On each household, a status: active or stopped.** Stopping needs a confirmation tick and a note. A stopped household:
  - sends **no alerts** (the alert check skips it);
  - refuses **every change** (forms answer 403 with "Service paused");
  - can still be **looked at** by its members, with a notice;
  - **keeps its data.**

  Its **owners are emailed** when it's stopped and when it's resumed. A silent stop could leave a family believing someone is still watching.
- **A history (`admin_events`)** records every admin action with who, when and the note. Rows are only added, never changed.
- **The app shows no prices or bank details.** The admin agrees those with each family by email.
- **Create a family** in one form: household, person, owner, an optional paid-until date; the owner is emailed an invitation.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| Admin pages, paid-until record and a manual switch (chosen) | Live in days; no payment provider; the developer stays in control; carries over to Stripe | Manual work for each payment; only practical for a few families |
| Stripe now (ADR 0030) | Automatic; scales | Several pull requests, business set-up first; slower to the first paying family |
| Stop automatically when paid-until passes | No manual step | The developer didn't want it; a late transfer would stop a family's alerts |
| Edit the database directly in Neon | Nothing to build | Easy to get wrong; no history; owners not told |
| A separate admin site | More separation | A second app to build and run, for one user |

## Consequences

- Migration 0006 adds `households.status`, `households.paid_until` and `admin_events`.
- `ADMIN_EMAILS` is set in Render. The admin needs a sign-in within the last 12 hours.
- When Stripe arrives, `paid_until` moves to the billing account and can be set by Stripe's webhook instead of by hand. The stop switch stays as the admin's override.
- Terms for the pilot (no change-of-mind refunds, Australian Consumer Law rights kept, wellness not emergency) come in the next pull request.

## When to revisit

When manual payments take too long (roughly 10 to 20 families), move to Stripe (ADR 0030).
