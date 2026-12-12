# 0043. Alerts as notifications on family members' phones (web push)

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

Families heard about an alert by email, or by Telegram if someone set it up, or when they opened the app. An email can sit unread for hours. Families asked for a free way to be told at once, on the phone they carry. SMS costs money per message and is planned after the pilot. The family app on Google Play is the website in a Trusted Web Activity (ADR 0037), so it has no native code to receive notifications. On iPhone there is no app at all yet.

## Decision

- **Web push.** Browsers can receive notifications for a website even when it's closed: Chrome on Android (and in the family app), Safari on iPhone 16.4 or later once the site is added to the Home Screen, and desktop browsers. It's free: each browser maker runs a push service (Google, Apple, Mozilla).
- **The site's key:** `WEB_PUSH_PRIVATE_KEY`, made once with `scripts/make_push_key.py`, a secret in Render only. Messages are encrypted for each phone (RFC 8291) and signed with this key (VAPID, RFC 8292) in `app/webpush.py`, using `cryptography`, which the service already has. The push services carry them without being able to read them. Without the key, the switch says notifications aren't set up and messages are logged only, like email without `RESEND_API_KEY`.
- **A phone is a contact.** Turning alerts on adds an `alert_contacts` row with channel `push` in each household the member belongs to (migration 0015): the address is the phone's push service address, with its two keys, the member, a level and a label (Android, iPhone). It's confirmed at once, because the member turned it on on their own phone. So everything alerts already do applies unchanged: first message, repeats until someone is checking, retries, quiet time, "I'm checking" to everyone, the all clear, and the record of every message.
- **Turned on in Settings**, under "Alerts on this phone", by each member for their own phone. Any member may, owners and viewers: they can already see the alerts. Opening Settings again refreshes the phone's keys and adds households joined since. Owners see these phones on the Contacts page and can remove them. Leaving a household removes them for it. A phone that someone else turns on with their own sign-in becomes theirs.
- **How loud, per phone:** **urgent** (the default: sound and a strong vibration, sent with high urgency; on computers it stays on screen until clicked, while Android ignores that and keeps it in the notification list), **normal** (like a message) or **quiet** (no sound). Only a new or repeated "no activity" alert is urgent. "Someone is checking", the all clear and phone problems (amber) are always normal. The phone's own Do Not Disturb and sound settings still apply: a website can't override them. Some Android phones (Oppo, Realme, OnePlus) turn sound and pop-up banners off for a new app's notifications, leaving only a small icon in the status bar, so Settings and the guide say how to turn them on. A website can't ask for banners itself.
- **A tap opens the alert.** An open alert's page fills the screen in red (amber for a phone problem) with one big button, **I'm checking on Mum**. Pressing it tells everyone else, by every channel, and stops the repeats (EA-FR-ALR-005).
- **Notifications are short and replace each other:** the headline, the first 300 characters of the explanation, and the alert's id as the tag, so a repeat replaces the earlier notification. Undelivered notifications expire after 6 hours (the phone was off): by then they'd be old news.
- **Gone phones are forgotten:** when a push service says a phone no longer exists (404 or 410), the next alert check removes it.
- **The service worker** (`/sw.js`) only shows notifications and opens the alert. It caches nothing, so private pages are never kept on the phone.
- **The family app** 1.1.0 asks Android for permission to show notifications (Android 13 and newer) and shows them with its own bell icon (notification delegation in the Trusted Web Activity).

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| Web push (chosen) | Free; no new account; works in the family app, Chrome, and iPhone from the Home Screen | iPhone needs Add to Home Screen; can't take over a locked screen or ignore Do Not Disturb |
| SMS | Reaches any phone, loud | Costs per message; needs a provider account; planned after the pilot |
| Firebase Cloud Messaging in a native app | Can ring like an alarm | A native family app to build and keep in step with the website; a Google account to manage |
| Telegram only | Already built | Families must install Telegram and link it; many don't |
| A push library (pywebpush) | Less code | A new dependency for about 100 lines of well-specified cryptography, checked against RFC 8291's example |
| A separate table for subscriptions | Cleaner separation | Every alert step (repeats, retries, records, acknowledging) would need a second path |

## Consequences

- New secret `WEB_PUSH_PRIVATE_KEY` in Render. Changing it means every member has to turn alerts off and on again on their phone.
- Each push service (Google, Apple, Mozilla) learns that a notification was sent to a phone, and when, but not what it says. The privacy policy says so.
- The person's name and the headline show on the member's lock screen.
- Release family app 1.1.0 (`family-v1.1.0`) for notifications in the Android app; Chrome works without it.

## When to revisit

If families need an alert that rings through Do Not Disturb (a native app with an alarm), or when SMS arrives after the pilot.
