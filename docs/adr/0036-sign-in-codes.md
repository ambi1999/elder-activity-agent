# 0036. Send a 6-digit sign-in code with every sign-in link

- **Status:** Accepted
- **Date:** 2026-12-03

## Context

The web app signs people in with a one-time emailed link (ADR 0025), with no passwords. Links alone fail in three common cases: the email is read on a phone while signing in on a computer (the link signs in the phone); the family app installed from Google Play (a wrapper around the website) can't receive a link that opens in the browser; and some work email filters open links to check them. Many sites now email a short code as well.

## Decision

- **Every sign-in and invitation email carries a 6-digit code and the link.** The subject shows the code ("Your Elder Activity sign-in code: 482 913"). Using either uses both (they share one `signin_links` row).
- **Typing the code:** after "Email me a sign-in code" the page asks for the code; "I have a code" on the sign-in page (`/signin/code`) takes an email address and a code, for invitations.
- **Limits:** a code works only for its email address, while its link is valid (15 minutes; invitations 72 hours), once. After `web.signin_code_attempts` (5) wrong codes for that address, open codes stop working (the links still do). Codes typed per network are limited like sign-in requests. Unknown addresses get the same "doesn't work" answer.
- **Storage:** only `SHA-256(user ID : code)`; the email says we never ask for the code by phone or message.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| Code and link in one email (chosen) | Works across devices and in the app; one tap still works on the same device | Two ways to explain |
| Code only | One way to explain | Loses one-tap sign-in |
| Link only (before) | Simplest | Fails across devices, in the installed app, and with link-checking filters |
| Passwords | Familiar | Forgotten, reused and leaked passwords; resets by email anyway |

## Consequences

- Migration 0010 adds `signin_links.code_hash` and `code_attempts`.
- A guess succeeds about 5 times in a million per email sent; with per-address email limits that's negligible.
- The family app (ADR 0037, next) relies on codes for signing in inside the app.

## When to revisit

If codes are phished in practice (consider showing the device asking), or if the family app moves to its own sign-in.
