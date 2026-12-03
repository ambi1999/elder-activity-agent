# 0037. The family app on Google Play is the website in a Trusted Web Activity

- **Status:** Accepted
- **Date:** 2026-12-03

## Context

Families use the website (ADR 0025), which can already be added to a phone's home screen (EA-FR-BRD-003). Families expect to find "Elder Activity" on Google Play, next to the phone app "Elder Activity Sensor" (`au.com.techdatainnovate.elderactivity.sensor`, in phone-sensor-logger). A second, native app would double the work for every change to the website. Google's reviewers must also be able to sign in, but sign-in is by email only (ADR 0036), and they can't receive our email.

## Decision

- **A Trusted Web Activity (TWA)** in `android/`: Google's Android Browser Helper opens `https://elderactivity.techdatainnovate.com.au/` in Chrome (or another browser that supports it) full screen, without an address bar. It has no code of its own, so every change to the website is in the app at once, with no new release.
- **Names:** "Elder Activity", application ID `au.com.techdatainnovate.elderactivity` (the phone app keeps "Elder Activity Sensor" and `.sensor`).
- **Digital Asset Links both ways:** the app names the site (`asset_statements`), and `/.well-known/assetlinks.json` names the app once `family_app.android_cert_sha256` is set to Play's app signing certificate. It also names the phone app when `pairing.android_cert_sha256` is set (ADR 0035). Without the fingerprint the app works, with a thin address bar.
- **Links:** sign-in links (`/signin/link/...`) open the app when it's installed; setup links (`/setup/...`) stay with the phone app.
- **Signing:** its own upload key (`family-upload.jks`), in GitHub secrets `FAMILY_UPLOAD_KEYSTORE_BASE64`, `FAMILY_SIGNING_STORE_PASSWORD`, `FAMILY_SIGNING_KEY_ALIAS` and `FAMILY_SIGNING_KEY_PASSWORD`. `.github/workflows/family-app.yml` builds and lints on pull requests and builds the signed bundle on a `family-v*` tag. Google keeps the app signing key (Play App Signing).
- **One way in, two apps:** families start with "Elder Activity" (or the website); the older person's phone gets "Elder Activity Sensor" from the setup link the family sends. The sign-in page asks "Is this the phone of the person being looked after?" and links to the phone app, and each store listing starts by pointing to the other app. One combined app was rejected: every family member's phone would carry the phone app's health, location and always-on recording declarations and permissions.
- **App review:** the admin makes a sign-in for a member of a test household that works once for `admin.review_signin_days` (30) days, shown once (code and link), recorded in the history without the code (EA-FR-ADM-010). It goes in Play Console → App content → App access.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| Trusted Web Activity (chosen) | One code base; the website's changes need no app release; small | Needs a browser that supports it (Chrome does on almost every Android phone); the site must be reachable |
| WebView wrapper | No browser needed | Not Chrome's sign-in cookies or security updates; Google discourages it for whole sites |
| Native app | Best phone feel; push notifications | A second app to build and keep in step with the website |
| No Play app (home screen only) | No work | Families look for it on Google Play |
| A permanent review password | Simple for reviewers | A standing password that bypasses email sign-in |

## Consequences

- The repository gains an Android build; the Python service is unaffected and Render still deploys only it (`android/` isn't in the Docker image's sources).
- Releasing the app is only needed for changes to the app itself (icon, name, links, library updates); Dependabot watches the Gradle build.
- Migration 0011 adds the `review_signin` admin action.
- Steps: `docs/guides/family-app-play.md`.

## When to revisit

If families need notifications on their phone (web push in a TWA, or a native app), or if Google Play stops accepting Trusted Web Activities.
