# Threat model

A living document: update it in the same pull request as any change that affects what the system stores, who can reach it, or how it is deployed.

**Last reviewed:** 2026-11-23 (step C built) (working-version plan added: rows marked 🟡 with a step are designed in ADRs 0023 to 0026 and built in that step of the [roadmap](../ROADMAP.md))

## 1. What we are protecting

| Asset | Why it matters |
|---|---|
| **Activity data** (steps, light, battery per minute) | Reveals an older person's routine: when they wake, when they are active, and when they may be alone or unwell. In the wrong hands this is a **physical safety** risk, not only a privacy one. |
| **Device tokens** | Let a phone write data for one device. |
| **Family accounts and sessions** | A session shows one household's data and, for owners, lets them add phones and contacts. |
| **Alert contacts** (email addresses, Telegram chat ids) | Personal data of family members; also a way to send them convincing fake alerts. |
| **Setup QR codes** | Contain a device token in protocol v1, so a photo of one is a token until it expires or is used. |
| **Database credentials** (`DATABASE_URL`) | Full read and write access to all data. Neon is reachable from the internet, so the password is the main barrier. |
| **API keys** (`GEMINI_API_KEY`, `APP_API_KEY`, `EMAIL_API_KEY`, `TELEGRAM_BOT_TOKEN`, `JOBS_TOKEN`) | Gemini quota; access to `/chat` and `/health/db`; sending email and Telegram messages as the service; running the alert check. |
| **Deployment pipeline** (GitHub, deploy hook, Render) | Whoever controls it can run any code in production. |
| **Developer accounts** (GitHub, Render, Neon, Google) | Control everything above. |

## 2. Who might attack, and how

| Actor | Example |
|---|---|
| Opportunistic internet attacker | Scans for open endpoints, leaked keys and known vulnerable packages. |
| Someone with a lost or stolen phone | Uses the phone's token to send fake data. |
| Malicious or compromised dependency | A package update that steals environment variables. |
| Account takeover | Phished or reused password on GitHub, Render or Neon. |
| Curious or hostile family member | A member of one household tries ids from another, or a former partner keeps a viewer account. |
| Phisher | Sends fake "sign-in" or "alert" messages that look like the service's. |
| Developer mistake | Secrets pasted into chats, logs or commits. **This has already happened** during development (an ingest token and a database password); both were rotated and verified. |

## 3. Trust boundaries

```mermaid
flowchart LR
    phone["Phone<br/>(Sensor Logger)"] -- "HTTPS + device token" --> api["API on Render"]
    api -- "TLS + password" --> neon[("Neon Postgres")]
    api -- "HTTPS + API key<br/>(summaries only, planned)" --> gemini["Gemini API"]
    dev["Developer computer"] -- "TLS + password<br/>(register_device.py)" --> neon
    gh["GitHub Actions"] -- "secret deploy hook" --> render["Render"]
    browser["Family browser (planned)"] -- "HTTPS + session cookie + CSRF token" --> api
    gh -. "job token, every 5 min (planned)" .-> api
    api -. "HTTPS + API key / bot token (planned)" .-> notify["Email API, Telegram"]
```

Every arrow crosses the public internet, so every one is encrypted and authenticated.

## 4. Threats and measures

Status: ✅ implemented · 🟡 planned · ⚪ accepted risk (see section 5)

### Spoofing (pretending to be someone else)

| Threat | Measure | Status |
|---|---|---|
| Fake phone sends data | Per-device random tokens (256 bits), checked by hash; unknown tokens get 401 | ✅ |
| Lost phone keeps sending | `register_device.py revoke` disables one device without affecting others | ✅ |
| Token guessed | 256-bit random tokens can't be guessed in practice | ✅ |
| Photographed setup QR code used to send data | Pending tokens expire unless a first batch arrives within `pairing.pending_token_expiry_minutes` (server setting, default 30, allowed 5 to 1440); the owner sees "Phone connected" and can revoke; QR shown once | ✅ (`scripts/household.py`, and the web app's Add a phone page in step D2: shown once, never cached) |
| Setup code or link intercepted or guessed (ADR 0035) | Single use; works only for `pairing.setup_code_hours` (24); one 404 answer for unknown, used and expired codes; `pairing.setup_claims_per_hour_per_ip` (10) attempts per network; about 850 billion codes; only hashes stored; the token is issued only on claim and never shown; the phone owner still agrees on the consent screen, which names the receiver; whoever added the phone is emailed when it connects and can remove it | ✅ |
| Someone signs in as a family member | Email magic links: single-use, 15 minutes, stored as hashes, rate-limited per address and IP; same response for unknown addresses; the link opens a page with a button, so email scanners can't use it up; invite only while testing | ✅ (step D1, ADR 0025) |
| Stolen session cookie | `Secure`, `HttpOnly`, `SameSite=Lax`, `__Host-` cookie; server-side sessions (only a hash of the id stored) that sign-out ends at once; HTTPS only (HSTS) | ✅ (step D1); owners revoking other members' sessions in step D2 |
| Fake alerts or sign-in emails (phishing) | Messages never ask for anything; links go only to the service's own domain | ✅ (step C) |
| Fake alerts from a lookalike sender | SPF, DKIM and DMARC on our own sending domain (Resend's test sender until then) | 🟡 (before real users) |
| Someone links their Telegram chat as a contact | One-time Telegram start codes (hashed, expire after `alerts.link_expiry_minutes`); a contact gets nothing until confirmed; the webhook only accepts calls carrying `TELEGRAM_WEBHOOK_SECRET` | ✅ (step C) |
| Someone acknowledges an alert they shouldn't | Email "I'm checking" links are one-time tokens per message (hashed), opening a page whose button acknowledges (email scanners don't); Telegram buttons only work from a confirmed contact's chat in the alert's household (tested) | ✅ (step C) |
| Developer account takeover | Two-factor authentication (ideally passkeys) on GitHub, Render, Neon and Google | 🟡 (manual setting, ADR 0019) |

### Tampering (changing data or code)

| Threat | Measure | Status |
|---|---|---|
| Untested or malicious code reaches production | Protected `main`; changes only through pull requests; CI must pass; Render auto-deploy off | ✅ |
| Malformed or implausible data | Validation, unknown sensors ignored, stale and future timestamps dropped | ✅ |
| Replayed batches double-count data | Batch IDs recorded; repeats skipped | ✅ |
| Cross-site request forgery changes settings or contacts | CSRF token on every form; forms from other sites refused (Origin header); `SameSite=Lax` cookies | ✅ (step D1) |
| Injected script in the web app | Jinja2 auto-escaping; Content Security Policy allowing only the app's own scripts and styles; no inline scripts or styles; pages can't be framed | ✅ (step D1) |
| Alert check triggered by strangers | `/jobs/check-alerts` needs `JOBS_TOKEN` (constant-time check); repeated calls are harmless (open alerts aren't resent), and overlapping ones are skipped (advisory lock) | ✅ (step C) |
| Vulnerable or malicious dependency | Lockfile, Dependabot, `pip-audit` gate before deploy, CodeQL | ✅ (this PR) |

### Repudiation (denying actions)

| Threat | Measure | Status |
|---|---|---|
| Can't tell which device sent data | Every batch is recorded with its device and time; one log line per batch | ✅ |
| No record of admin actions | Device creation and revocation are timestamped in the database | ✅ |
| Family member denies changing settings or acknowledging an alert | Acknowledgements record who and when, and every message sent is recorded in `alert_deliveries` (step C ✅); audit log of member actions in the web app | 🟡 (audit log before real users) |

### Information disclosure (data leaking)

| Threat | Measure | Status |
|---|---|---|
| Tokens in logs or URLs | Tokens only accepted in the `Authorization` header; logs contain counts, never values or tokens | ✅ |
| Database read by an attacker | Only token hashes stored; TLS in transit and AES-256 at rest (Neon) | ✅ |
| Secrets committed to Git | `.env` ignored; GitHub secret scanning and push protection | ✅ / 🟡 (enable in settings) |
| Tests wipe or read production data | Tests refuse to run against Neon; separate throwaway database | ✅ |
| Personal data sent to the LLM or used for training | Only anonymised summaries; Gemini paid tier before real users | 🟡 (ADR 0005) |
| One household sees another's data | All household data read through one scoped-query module; tests check every route returns 404 for another household's ids; row-level security before real users | ✅ (step D1: `app/access.py`, `tests/test_web_access.py`); row-level security before real users |
| Former member keeps access | Owners remove members; access is checked on every request, so removal works from the member's next page (their sessions stay, but see nothing of that household); a household always keeps an owner | ✅ (step D2) |
| Alerts reveal too much in email or Telegram | Messages say what the rule saw and when, never location or raw data | ✅ (step C, ADR 0026) |
| Location shown or stored | Phones use the logger's `activity` profile; location readings are ignored and never stored, and `ingest.accepted_sensors` can't include it (tested) | ✅ (ADR 0023; no location view in step D either) |
| Personal data in LLM prompts | Prompts contain summaries only, no names, emails or chat ids (tested) | ✅ (step C) |
| Over-collection | No GPS, microphone or camera; summaries instead of raw data | ✅ |
| Data kept forever, or stored overseas | Retention and residency policy | 🟡 (ADR 0022, proposed) |
| Job token held by a third party (cron-job.org) | The token only starts an alert check, which is harmless to repeat; cron-job.org account with two-factor sign-in; rotate `JOBS_TOKEN` (Render, GitHub secret, cron-job.org) if the service is dropped or breached | ✅ (ADR 0031) |

### Denial of service

| Threat | Measure | Status |
|---|---|---|
| Huge requests exhaust memory | 1 MB body limit, 10,000 readings per batch | ✅ |
| Flood of requests from one device | Per-device rate limiting on `/v1/readings`: `ingest.batches_per_minute_per_device`, then 429 with `Retry-After` (in memory, one instance) | ✅ (ADR 0020) |
| Strangers keep the database awake (cost) | `/health` never touches the database; `/health/db` needs the API key | ✅ |
| Strangers use up Gemini quota | `/chat` needs the API key | ✅ |
| Sign-in link requests used to flood someone's inbox or our email quota | Rate limits per address (`web.signin_emails_per_hour`) and per network (`web.signin_requests_per_hour_per_ip`) | ✅ (step D1) |
| Sign-in code guessed (6 digits) (ADR 0036) | Works only for its email address, for 15 minutes, once; locked after `web.signin_code_attempts` (5) wrong codes for the address; codes typed are limited per network (`web.signin_requests_per_hour_per_ip`); the same answer for unknown addresses; stored only as a hash of user ID and code. A guess succeeds about 5 times in a million per email sent | ✅ |
| Someone tricked into reading their code to a scammer | The email says we never ask for the code by phone or message; a code only signs in to the family web app, where members can be removed by an owner | ⚠️ accepted |
| Alert checks stop running (late alerts) | cron-job.org every 5 minutes with failure emails; GitHub Actions hourly as a backup; both visible in their run histories | ✅ (ADR 0031) |
| Alert storms when many phones go silent at once (an outage on our side) | Phone-silent alerts paused when most devices stop at the same time; a single developer alert instead. Not needed at a handful of households | 🟡 (before real users) |

### Elevation of privilege

| Threat | Measure | Status |
|---|---|---|
| Compromised app gets full database control | Separate least-privilege logins for the app and for migrations | 🟡 (ADR 0015, 0019) |
| Compromised container gets root | Container runs as a non-root user | ✅ |
| Viewer changes settings or adds phones | Role checked on the server for every change; viewers get 403 (tested for each change) | ✅ (step D2) |
| Someone reaches the admin pages | Admins only from the `ADMIN_EMAILS` environment variable; a sign-in within `admin.recent_signin_hours`; everyone else gets 404 on every admin page (tested); CSRF and same-origin checks; every action needs a note and is recorded in `admin_events`, which is never changed | ✅ (ADR 0032) |
| A stopped household silently loses alerts | Stopping needs a confirmation tick; owners are always emailed when it's stopped and resumed; members see "Service paused" | ✅ (ADR 0032) |

## 5. Accepted risks (for now)

| Risk | Why it's accepted | When to revisit |
|---|---|---|
| Neon is reachable from the whole internet (password only) | IP allowlisting needs a paid plan | Before real users |
| Sensor Logger is third-party software holding a device token | Testing only, on the developer's own phone | Replaced by the native app |
| Gemini free tier may use prompts to improve Google's products | Off by default (`alerts.llm_explanations = false`): alerts use the template and nothing is sent to Google (ADR 0033) | Before turning it on: the paid tier, and the privacy policy updated |
| The API docs page (`/docs`) is public | It reveals the API's shape, not data; all data endpoints need credentials | If the API gains admin endpoints |
| Single developer with full access | Personal project | When others join |
| Setup QR code contains the device token (protocol v1) | Short expiry while pending, revocation, consent on the phone | If codes are seen being shared; pairing codes in protocol v2 |
| Alert check timing depends on GitHub's best-effort schedule | Testing only; alerts may be minutes late | Before real users (a real scheduler) |

## 6. Incident runbook (short version)

**A secret leaks** (in a chat, log, screenshot or commit):

1. Rotate it immediately at its source (Neon, Google AI Studio, Render, or `register_device.py revoke` for device tokens).
2. Update it everywhere it's used (Render, `.env`, the phone).
3. Verify the old value is rejected (`scripts/check_token.py`, or `/health/db` for the database).
4. If it was committed, rotating is mandatory: deleting the commit doesn't help.

**A phone is lost:** revoke it (web app Devices page, or `register_device.py revoke`), then add the replacement.

**Alerts stop arriving:** check cron-job.org's run history (every 5 minutes, status 200) and the hourly `check-alerts` workflow in GitHub Actions, then the service log for `check-alerts` lines and `Alert check failed`; a contact who gets nothing may be unconfirmed or in quiet hours (`household.py contacts`).

**A family asks for their data to be deleted:** the admin deletes the household on its admin page (or `scripts/household.py delete HOUSEHOLD_ID --note ...`), within 30 days as the privacy policy promises. That removes the household, its people, phones (tokens stop working), all their readings, events, summaries, alerts and contacts, and members' accounts that belong to no other household; the admin history keeps a record with the household's name (ADR 0034).

**A family account is compromised:** revoke its sessions and remove it from the household; check the household's audit log for changes to contacts and devices.

**Suspicious activity** (bursts of 401s, unknown devices in `register_device.py list`): revoke affected devices, rotate `DATABASE_URL`, check Render and Neon access logs, and review recent deploys.
