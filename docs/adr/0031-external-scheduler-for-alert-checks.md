# 0031. Run the alert check from an external scheduler, with GitHub Actions as a backup

- **Status:** Accepted (implemented)
- **Date:** 2026-11-29

## Context

Alerts depend on `POST /jobs/check-alerts` running every 5 minutes (ADR 0026, EA-FR-ALR-001). The free Render plan has no background worker, so a GitHub Actions schedule called the endpoint. GitHub runs schedules on a best-effort basis. In practice, on 24–25 November 2026, the `*/5` schedule ran **4 times in 27 hours**, with gaps of 7 to 10 hours. A phone-not-sending alert stayed open for hours after the phone was sending again, and a real no-activity alert could have arrived hours late.

Two more reasons to move: the repository may become private, where Actions minutes are limited (about 8,600 runs a month would exceed the free allowance), and a call every 5 minutes keeps the free Render service awake, so the check never waits for a cold start.

## Decision

- **cron-job.org calls the endpoint every 5 minutes.** It's free, schedules to the minute, sends a `POST` with the `Authorization: Bearer <JOBS_TOKEN>` header, keeps a run history and emails on failures.
- **GitHub Actions stays as an hourly backup** (`17 * * * *`), and for the **Run workflow** button. Until cron-job.org is set up, the workflow keeps its 5-minute schedule.
- *Update 2026-11-30:* cron-job.org runs (200 every 5 minutes), and the workflow is now hourly. Every call from cron-job.org got **429 Too Many Requests** from Render while the free service was asleep, without reaching the app; after a deploy woke it, the calls succeeded and kept it awake. So if the service is ever restarted or put to sleep, the check stops until something else wakes it: a visitor, a deploy or this hourly workflow. The failure emails show when that happens. A paid instance, which never sleeps, removes the gap.
- **One check at a time.** `check_all` takes a Postgres transaction-level advisory lock (`pg_try_advisory_xact_lock`). A run that finds it taken does nothing and reports `skipped: 1`; the next run catches up. The lock is released whenever the run's transaction ends, so a failed run can't leave it held.
- `JOBS_TOKEN` is the same value in Render, the GitHub secret and cron-job.org. It only starts a check, which is harmless to repeat.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| cron-job.org, GitHub hourly as backup (chosen) | Free; on time; run history and failure emails; keeps the service awake; no code to run | A third party holds the job token; no service-level guarantee |
| GitHub Actions every 5 minutes (before) | Already set up; in the repository | Measured 4 runs in 27 hours; uses Actions minutes if the repository goes private |
| Render cron job or background worker | Same platform; reliable | Paid plans only |
| A scheduler inside the app (APScheduler) | No outside service | Doesn't run while the free service sleeps; runs twice with more than one instance |

## Consequences

- Alerts are checked on time, and the free service no longer sleeps. One always-on service fits within Render's 750 free hours a month.
- The response of `/jobs/check-alerts` gains a `skipped` count.
- Set-up and failure checks are in the README and the threat model's runbook. If cron-job.org is dropped, rotate `JOBS_TOKEN`.

## When to revisit

Before real users, or when moving to a paid Render plan: a Render cron job or worker removes the third party.
