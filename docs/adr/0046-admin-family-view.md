# 0046. The admin sees a family's members, alert reach and phones at a glance

- **Status:** Accepted
- **Date:** 2026-12-13

## Context

Support questions are usually "is her phone working?", "why didn't my brother get the alert?" and "did my sister ever sign in?". The admin's family page listed members' names, emails and roles only, so answering meant looking in the database.

## Decision

- **Tiles at the top** of a family's admin page: people (of its limit), members (and how many never signed in), phones sending, the ways alerts reach someone, open alerts. Amber when something needs a look, red for an open alert.
- **A card per member:** role; when they joined and **who invited them**; when they last signed in (green within 7 days, grey longer, amber never); whether they agreed to the current terms; how alerts reach them: their email as a contact (confirmed or not) and each phone with notifications on, with its level.
- **Other alert contacts** who aren't members (a neighbour by email, a Telegram chat), and **each phone** with when it last sent (silent after the default silent hours), its battery and who added it.
- **The admin list** shows each family's member count and an amber "N never signed in".
- **Who invited** is a new column, `members.invited_by` (migration 0019), recorded from now on: the admin for an owner they create, otherwise the inviting owner. Earlier members show "not recorded"; guessing would be worse.
- **Read-only.** Nothing changes from these pages; the readings themselves aren't shown. The privacy policy says the people who run the service can see these details to help.
- **Not shown:** how many browsers each member is signed in on (rarely answers a support question, and less personal detail is easier to defend), and the phone app's version, which the phone doesn't send yet: add it the next time the phone app and protocol change.

## Consequences

- Support answers come from one page.
- An email contact counts as a member's when its address is the member's email; Telegram contacts can't be matched to members, so they're listed with the other contacts.
