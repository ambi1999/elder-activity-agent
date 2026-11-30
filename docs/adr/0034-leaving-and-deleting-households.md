# 0034. Delete households from the admin pages, and delete a household's information 90 days after it leaves

- **Status:** Accepted (implemented; the periods need a lawyer's review before real customers)
- **Date:** 2026-11-30

## Context

The paid pilot (ADR 0032) keeps activity data about older people, which can be health information. Australia's privacy principles expect personal information to be destroyed once it's no longer needed (APP 11.2), and families must be able to ask for deletion. The privacy policy (ADR 0033) promised deletion "when a household stops, or when you ask", but nothing in the web app could delete a household, and "stopped" means "paused, often for not paying", not "ended". Deleting was only possible from the command line, with no record of who did it or why.

## Decision

- **"Left" is separate from "stopped".** The admin records that a household has left (with a note and a confirmation box). That also stops it, so no alerts are sent, and emails its owners that alerts have ended and the date its information will be deleted. `households.left_on` holds the day. A household that has left can't be resumed until "left" is undone; undoing leaves it stopped.
- **90 days, shown, not automatic.** From `privacy.delete_after_left_days` (90) days after leaving, the admin list shows the household as **Delete due**, at the top. The admin deletes it. Nothing is deleted by itself, as nothing stops by itself (ADR 0032): with a few households a reminder is enough, and an automatic job's mistake can't be undone.
- **Delete on the household's admin page**, after typing its name and giving a note. The database's cascades remove its people, phones (their tokens stop working), readings, alerts, contacts and memberships; members who then belong to no household are deleted too, except admins (`ADMIN_EMAILS`). Owners are emailed. The command line's `delete` does the same and now needs `--note`.
- **The record stays.** A "deleted" event, with counts, is written before deleting; it and the household's earlier events (such as paid-until notes, which are payment records) keep the household's name (`admin_events.household_id` becomes empty). The admin list shows **Deleted households**.
- **The privacy policy promises**: deletion within 30 days of a request; 90 days after leaving; payment records kept 5 years (Australian tax record-keeping); deleted information can remain in the database provider's backups for up to 7 days. The four figures are settings, together and commented in the `[privacy]` section of `config/settings.toml` (each can also be set by an environment variable such as `PRIVACY__BACKUP_DAYS`), and the policy page shows whatever they are set to. The terms version moves to 2026-11-30, so everyone agrees again.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| "Left" with a "Delete due" reminder, admin deletes (chosen) | Nothing lost by mistake; same as how stopping works; simple | The admin must look at the list |
| Delete automatically 90 days after leaving | Nothing to remember | A wrong date or bug deletes data permanently |
| Keep for a year after leaving | More time to come back | Longer than needed (APP 11.2) for health information |
| A "reset the whole database" button | Quick start-over | One click deletes every family; never needed once customers exist |
| Delete only from the command line | No new code | No record of why; needs the developer's PC and the database password |

## Consequences

- Migration 0008 adds `households.left_on` and the actions `left`, `rejoined` and `deleted`.
- Changing any `[privacy]` figure changes a promise in the privacy policy, so it needs a new `TERMS_VERSION`. They are settings rather than brand, because they describe how the service runs, not how it looks.
- The "up to 7 days" backup figure must stay at least as long as the database provider's restore window.
- A deleted household's events keep its name but not its ID, so two households with the same name can't be told apart in old events; the household names are chosen by the admin, so this is avoidable.

## When to revisit

After the lawyer's review; when there are too many households to check the list by hand (then delete automatically, with a warning email first); when Stripe arrives (ADR 0030), as payment records move there.
