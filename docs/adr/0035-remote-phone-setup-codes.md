# 0035. Add a phone remotely with a one-time setup code or link, swapped for its token

- **Status:** Accepted (agent side built; the logger's "Enter setup code" and link handling follow)
- **Date:** 2026-12-03

## Context

Phones were paired with a provisioning v1 QR code holding the phone's token (ADR 0024). The family member and the older person's phone had to be together: the phone can't scan a code on its own screen, and typing an address plus a 43-character token isn't realistic. Many pilot families live away from their parent. And because the QR code held the token itself, it had to expire in 30 minutes and could be shown only once.

## Decision

- **A one-time setup code instead of the token.** "Add a phone" creates a pending phone with an 8-character code (letters and digits without look-alikes, shown as `K7PQ-4XM9`; about 850 billion combinations). Only its SHA-256 hash is stored (`devices.setup_code_hash`).
- **Three ways to use it, all the same code:** the code itself (typed in the app, or read out on a call), a **link** (`<public_url>/setup/<code>`), and a **QR code that holds the link**. The web page has **Share** and **Copy** buttons with a ready-written message.
- **Claiming:** the app sends the code to `POST /v1/setup/claim` and gets provisioning v1 contents with a **new** token; the code is cleared, and the token made when the phone was added stops working. One answer (404) for unknown, used, replaced and expired codes, so guessing teaches nothing; `pairing.setup_claims_per_hour_per_ip` (10) attempts per network per hour.
- **Lifetimes, all settings:** the code works for `pairing.setup_code_hours` (24). After a claim the phone has `pairing.pending_token_expiry_minutes` (30), or until the code's expiry if later, to send its first batch. **New code** on the Phones page replaces a lost code.
- **The link in a browser** opens a page that says to install the app (`pairing.install_url`, the closed-test opt-in link during the pilot) and enter the code. It never looks the code up. Once the app is on Google Play, `pairing.android_cert_sha256` turns on `/.well-known/assetlinks.json`, so the link opens the app directly (Android App Links).
- **Who added the phone** (`devices.added_by`) is emailed when it sends its first data.
- The command line's `add-phone` prints the code, link and QR code; `--with-token` keeps the old token QR code for tools without setup codes.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| Setup code plus link, swapped for a token (chosen) | Works anywhere and on a phone call; token never on a screen or in a message; single use | A claim endpoint and a little app work |
| Link only | Simplest for the user | No fallback when a link opens in a messaging app's browser or on an old phone |
| Send the token QR code as a picture | No new code | The phone can't scan its own screen; the token travels in a message |
| Keep QR only | Nothing to build | Remote families need a visit or a second screen |

## Consequences

- Migration 0009 adds `devices.setup_code_hash` and `devices.added_by`.
- The logger needs "Enter setup code", opening from the link, and the claim step (protocol v1.1 documents the claim as optional for receivers); it keeps reading old token QR codes.
- The QR code on the web page holds the link, so the current logger can't scan it until its update: test phones need the updated app.
- `public_url` decides the link's address: set `SERVER__PUBLIC_URL` to `https://elderactivity.techdatainnovate.com.au` once that address works.
- In-memory claim limits are per instance (as for sign-in, ADR 0025).

## When to revisit

If codes are guessed (raise the length or lower the limit), when several instances run (shared limits), or if the families' messaging apps break links.
