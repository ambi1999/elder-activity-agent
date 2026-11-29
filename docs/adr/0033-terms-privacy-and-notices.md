# 0033. Agree to terms and a privacy policy before using the app; say "not an emergency service" everywhere

- **Status:** Accepted (implemented; the words need a lawyer's review before real customers)
- **Date:** 2026-11-29

## Context

The paid pilot (ADR 0032) means strangers pay, and their parents' activity data, which can be health information, is stored. The developer wants it clear that the service takes no responsibility for missed alerts. Under Australian Consumer Law, consumer guarantees for services can't be excluded, and a blanket "no liability" or "no refunds" term can itself be misleading. What can be done: say clearly what the service is and isn't, limit liability as far as the law allows, refuse change-of-mind refunds while keeping consumer-law rights, and have every user agree, with a record of when.

Alerts are currently explained by Gemini's free tier, whose terms allow prompts to be used to improve Google's products (ADR 0005).

## Decision

- **`/terms` and `/privacy`** in plain English, public, with a version date (`app/legal.py TERMS_VERSION`). They cover:
  - what the service is and isn't: a wellness aid, not a medical device or an emergency service, depends on the phone and outside services, alerts can be late, missed or wrong;
  - the pilot, and the family's responsibilities, including the person's consent;
  - fees: $5 a month, no change-of-mind refunds, Australian Consumer Law rights kept;
  - pausing; liability limited as far as the law allows; Queensland law;
  - what's collected and never collected, who sees it, where it's stored (currently the United States), how long it's kept, rights, and complaints to the OAIC.
- **Agreement before use:** a signed-in user who hasn't agreed to `TERMS_VERSION` sees only `/agree` (plus the terms, privacy policy and sign-out). Ticking the box records `users.terms_version` and `terms_accepted_at`. Changing the version asks everyone again.
- **The notice everywhere:** every page's footer and every email end with "Wellness aid, not an emergency service. In an emergency, call 000."
- **The AI is off by default** (`alerts.llm_explanations = false`): alerts use the template, and nothing goes to Google until the paid tier and an updated privacy policy.
- The company's ABN is optional brand configuration (`company.abn`); the contact is `admin.support_email`.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| Plain-English terms, agreement recorded, notice everywhere (chosen) | Clear to families; evidence of agreement; lawful wording | A lawyer still needs to check the words |
| A blanket "we accept no liability" / "no refunds" | Short | Likely misleading and unenforceable under the Australian Consumer Law |
| A purchased terms template | Quick | Doesn't describe this service's real limits or data |
| Agreement only for owners | Fewer prompts | Viewers and nurses see health information too; everyone should agree |

## Consequences

- Migration 0007 adds the two `users` columns; existing users agree the next time they open the app.
- Tests sign users in as having agreed unless a test is about agreeing.
- Changing the price or anything that matters in the terms means a new `TERMS_VERSION`.
- Before real customers: a lawyer's review, then a new `TERMS_VERSION` if the words change.

## When to revisit

After the lawyer's review; when storage moves to Australia (ADR 0022); before turning the AI on; when Stripe replaces manual billing (ADR 0030).
