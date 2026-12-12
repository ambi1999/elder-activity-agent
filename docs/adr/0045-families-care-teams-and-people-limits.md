# 0045. Families and care teams, a people limit, and only the admin creates them

- **Status:** Accepted
- **Date:** 2026-12-13

## Context

Home care providers (nurses visiting clients who live alone) may pay for the service, and they should see that it's meant for them. Until now every household was simply a household: any signed-in user could add any number of people, and could start a new household of their own under Settings, Add a person, which also went around the admin's invitation-only, paid pilot.

The care-organisation requirements already written (SRS 3.15, EA-FR-TEAM) stay for later; this is the first, small step.

## Decision

- **Kind:** each household is a **family** or a **care team** (`households.kind`). The code, pages and rules are the same; screens say "family" or "care team", and the front page has a "For home care providers" section that asks them to get in touch. No price: each provider is agreed by email.
- **People limit:** each household can look after up to `households.people_limit` people (1 to 200). Add a person shows "2 of 5 people", and refuses one more with the limit and the support address. The check is in `households.add_person`, so nothing can go around it. A lower limit removes nobody.
- **Defaults the admin changes:** 5 for a family and 20 for a care team at first, in `admin_settings`, changed on Admin, Settings with a note. The Create a family form uses them when its limit is left empty; the admin can type any number. Existing households keep their own; the admin changes those on their page, recorded in the history (`limit`).
- **Existing households:** a family with a limit of 5, or of how many people they already have if that's more.
- **Members are not limited.** More family watching makes Mum safer, and members cost almost nothing (email and phone notifications are free). If SMS comes, its contacts may need a limit then.
- **Only the admin creates households.** Add a person no longer offers "a new household"; someone who owns none is told to ask an owner or the support address.
- **Words:** member-facing screens and emails say family or care team. "Household" stays in the code, the database, the admin's own pages and, until the next legal review, the terms and privacy policy.

## Alternatives considered

| Option | Why not |
|---|---|
| Limit members | No cost or business reason; it would annoy families |
| Separate code for care teams | Twice the pages to keep in step, for the same behaviour |
| Limits fixed in config/settings.toml | The admin couldn't change them without a code change |
| Keep self-made households | They go around the limit and the invitation-only pilot |
| Assign nurses to clients now (EA-FR-TEAM) | Wait for a provider who needs it, and legal advice |

## Consequences

- A provider is set up by the admin as a care team, with a limit agreed with them.
- A family that needs more people asks the support address, and the admin raises its limit.
- The kind is where care-team features switch on later (assigning nurses, shifts).
