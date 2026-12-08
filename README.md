# Elder Activity Agent

An AI agent that watches phone sensor data (movement, light, charging) for signs that an older person has had a normal, active day, and will send a daily summary plus alerts to family. No wearable needed: it uses the phone they already own.

> **Not a medical device or emergency service.** It reports activity patterns and can miss events, for example when the phone is left behind ([ADR 0002](docs/adr/0002-wellness-not-medical-device.md)).

**Status:** Phase 1 in progress. Phones stream data to the cloud, where it is authenticated per device and stored as per-minute summaries in Postgres.

- [Architecture](docs/architecture.md) (C4 diagrams of the system today)
- [Requirements (SRS)](docs/requirements/srs.md) and the [traceability matrix](docs/requirements/traceability.md): every requirement linked to its stories and tests
- [Architecture Decision Records](docs/adr/README.md) (why it's built this way)
- [Threat model](docs/security/threat-model.md) and [security policy](SECURITY.md)

## Stack

| Layer | Choice |
|---|---|
| Language / packaging | Python 3.12, uv (lockfile for reproducible installs) |
| API | FastAPI |
| Web app | Server-rendered pages (Jinja2 templates), plain CSS, one small script; installable on a phone (ADR 0025) |
| Database | Neon serverless Postgres, SQLAlchemy, Alembic migrations |
| LLM | Google Gemini Flash via `google-genai` |
| Data collection | Sensor Logger (Android) for now; own Kotlin app planned |
| Container | Docker (uv-based image, non-root user, migrations on start-up) |
| Hosting | Render free web service |
| CI/CD | GitHub Actions: tests against a Postgres container, dependency audit, gated deploys |
| Security tooling | Dependabot, CodeQL, pip-audit, GitHub secret scanning |

## API

| Endpoint | Auth | Description |
|---|---|---|
| `POST /v1/readings` | Device token (`Authorization: Bearer`) | Receives a [phone-sensor-logger protocol v1](protocol/README.md) batch; returns `status` (`ok` or `duplicate`) and counts `stored`, `ignored` and `dropped`; errors as Problem Details (401, 413, 422, 429, 503) |
| `POST /ingest` | Device token (`Authorization` header) | Sensor Logger batches, kept until no test phone uses it (ADR 0014) |
| `POST /chat` | `X-API-Key` | Tool-using agent; returns the answer and a trace of tool calls |
| `GET /health` | none | App status and deployed commit (never touches the database) |
| `GET /health/db` | `X-API-Key` | Database connectivity and schema revision |
| `GET /docs` | none | Interactive API documentation |
| `/`, `/signin`, `/people`, `/alerts`, `/settings` … | Session cookie (email sign-in code or link) | The family and care web app; see [Web app](#web-app) |

## Run locally

Install [uv](https://docs.astral.sh/uv/) and Docker, then:

```bash
uv sync
cp .env.example .env              # Windows: copy .env.example .env, then fill in real values

docker compose up -d              # throwaway Postgres for tests, on port 5433
uv run --env-file .env pytest -rs # all tests, including database tests
uv run pytest -rs                 # without a database: database tests are skipped

uv run --env-file .env uvicorn app.main:app --reload   # http://localhost:8000/docs
```

Before pushing, run the same checks as CI: `uv run ruff check .`, `uv run ruff format .` and `uv run mypy` (see [CONTRIBUTING.md](CONTRIBUTING.md)).

Behaviour is configured in [`config/settings.toml`](config/settings.toml): every setting is commented with its unit and allowed range, and any one can be overridden with an environment variable named `SECTION__KEY`, for example `PAIRING__PENDING_TOKEN_EXPIRY_MINUTES=60`.

Tests never touch the production database: they use `TEST_DATABASE_URL` and refuse to run against Neon.

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini access and model name |
| `APP_API_KEY` | Required on `/chat` and `/health/db` |
| `DATABASE_URL` | Neon connection string (direct, not pooled) |
| `TEST_DATABASE_URL` | Local Docker database for tests |
| `DEVICE_TOKEN` | Optional; a phone's token, for `scripts/check_token.py` |
| `JOBS_TOKEN` | Required on `/jobs/check-alerts`; same value as the GitHub secret `JOBS_TOKEN` |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` | Telegram alerts (empty: logged only) |
| `RESEND_API_KEY` | Email alerts (empty: logged only) |
| `WEB_PUSH_PRIVATE_KEY` | Alerts as notifications on family members' phones (ADR 0043); make it once with `uv run python scripts/make_push_key.py` (empty: the Settings switch is hidden, messages logged only) |
| `PHONE_TOKEN` | Optional; a phone's token, for `scripts/simulate_phone.py` |
| `ADMIN_EMAILS` | Comma-separated email addresses that may use the admin pages (`/admin`); empty: nobody. Set in Render, never in the repository |

## Households and phones

Until the family web app exists, households are set up from the command line ([ADR 0024](docs/adr/0024-households-and-pairing.md)):

```bash
uv run --env-file .env python scripts/household.py create --name "Family 1" --person Mum --timezone Australia/Brisbane
uv run --env-file .env python scripts/household.py add-phone --person PERSON_ID --name "Mum's phone"
uv run --env-file .env python scripts/household.py list
uv run --env-file .env python scripts/household.py revoke DEVICE_ID
uv run --env-file .env python scripts/household.py delete HOUSEHOLD_ID --note "asked by email"
```

Replace `PERSON_ID`, `DEVICE_ID` and `HOUSEHOLD_ID` with the IDs that `create` and `list` print. `delete` shows what will be removed and asks you to type the household's name: it permanently deletes the household's people, phones (their tokens stop working) and all their stored data.

`add-phone` prints a one-time **setup code**, its **link** and a QR code holding the link ([ADR 0035](docs/adr/0035-remote-phone-setup-codes.md)). Scan the QR code in the Elder Activity Sensor app on the phone (Settings > Connection > Scan setup code), or send the link or code to the phone and enter it there (Settings > Connection > Enter setup code). The app swaps the code for a device token (`POST /v1/setup/claim`), and the phone's owner agrees on its consent screen. The code works once, for `pairing.setup_code_hours` (24); then the phone has `pairing.pending_token_expiry_minutes` (30) to send its first data, after which it is active. Only hashes of the code and token are stored. `--with-token` prints the old provisioning QR code with the token itself, for tools without setup codes.

Phones that use the Sensor Logger app are registered directly:

```bash
uv run --env-file .env python scripts/register_device.py add --name "Test phone" --timezone Australia/Brisbane
uv run --env-file .env python scripts/register_device.py list
uv run --env-file .env python scripts/register_device.py revoke DEVICE_ID
```

`add` prints the device's token once; only a SHA-256 hash is stored. Put the token in the phone app's `Authorization` header.

## Alerts

The rules decide, the LLM only explains ([ADR 0026](docs/adr/0026-rules-decide-llm-explains.md)):

- **No activity:** no steps, phone use (unlocked, or picked up; not the screen lighting up by itself) or walking for `inactive_hours` (default 4) during waking hours (default 08:00–21:00, the person's time), while the phone is still sending.
- **Phone silent:** no data for `silent_hours` (default 6), worded as a phone problem.

Each alert goes to the household's confirmed contacts by Telegram (with an "I'm checking" button) or email (with an "I'm checking" link), respecting each contact's quiet hours. It repeats every `resend_after_minutes` (default 60, at most `max_resends` times) until someone acknowledges it, and an "All clear" follows when activity resumes. The explanation is a fixed template; Gemini writes it instead only when `alerts.llm_explanations` is true (off by default until the paid tier, ADR 0033), and only if it answers within `llm_timeout_seconds`. Defaults are in `config/settings.toml` under `[alerts]`.

**The check runs every 5 minutes** from [cron-job.org](https://cron-job.org), a free scheduler, which also keeps the free Render service awake. A GitHub Actions workflow (`.github/workflows/check-alerts.yml`) runs it hourly as a backup and has a **Run workflow** button. Only one check runs at a time, so overlapping calls are harmless ([ADR 0031](docs/adr/0031-external-scheduler-for-alert-checks.md)).

Setting up cron-job.org (once): **Create cronjob** with URL `https://<your service>/jobs/check-alerts`, every 5 minutes; under **Advanced**, request method `POST`, a header `Authorization` with the value `Bearer ` followed by `JOBS_TOKEN`, and the longest timeout. **Test run** should answer 200. Turn on its failure emails. While the free Render service is asleep, Render answers cron-job.org with **429 Too Many Requests** without waking it; open the site once (or run the GitHub workflow), and the 5-minute calls then keep it awake.

**Contacts and settings from the command line** (the same as the web app's pages):

```bash
uv run --env-file .env python scripts/household.py add-contact --household HOUSEHOLD_ID --name Daughter --telegram
uv run --env-file .env python scripts/household.py add-contact --household HOUSEHOLD_ID --name Son --email son@example.com
uv run --env-file .env python scripts/household.py contacts --household HOUSEHOLD_ID
uv run --env-file .env python scripts/household.py quiet-hours CONTACT_ID --from 22:00 --to 07:00
uv run --env-file .env python scripts/household.py alert-settings --person PERSON_ID --waking 08:00-21:00 --inactive-hours 4
```

A Telegram contact opens the printed link and presses **Start**; an email contact opens the confirmation email's link and presses **Confirm**. Nothing is sent to a contact until then.

**Trying it without the logger app:** add a phone (`add-phone`), put its token in `.env` as `PHONE_TOKEN`, then send simulated data:

```bash
uv run --env-file .env python scripts/simulate_phone.py quiet --hours 5    # activity 5 hours ago, nothing since
uv run --env-file .env python scripts/simulate_phone.py active             # activity now: the alert clears
```

The next check (within 5 minutes, or press **Run workflow** on the `check-alerts` workflow, or **Test run** on cron-job.org) sends the alert. Outside the person's waking hours there is no inactivity alert; for a test at night, set `--waking 00:00-23:59` with `alert-settings`.

Without `TELEGRAM_BOT_TOKEN`, `RESEND_API_KEY` or `WEB_PUSH_PRIVATE_KEY`, messages are written to the log instead of sent ("logged only"), so everything works before the accounts exist.

## Web app

The family and care web app is served by the same service ([ADR 0025](docs/adr/0025-family-web-app.md), [ADR 0028](docs/adr/0028-access-by-person-and-care-overview.md)). Open the service's address (locally `http://localhost:8000/`) and sign in with an emailed link: there are no passwords.

- **Who sees what:** a user sees every person in the households they are a member of. Someone with one person goes straight to that person's day; someone with several (a nurse) gets the **care overview** first: needs attention (red), phone not sending (amber), all OK (green), each with an icon and words. Pages about anyone else answer 404.
- **Pages:** the overview, a person's day (status, steps, active hours, battery, when the phone last sent, steps by hour with a table version), past days (7), alerts with **I'm checking**, settings, help and about. **How it decides** (linked as "Why?" from each status) explains what counts as activity and when alerts are sent, with the person's own settings, and **Detailed readings** shows every sensor by hour and, for today, the last hour by minute; one phone per person, with **Replace phone** ([ADR 0038](docs/adr/0038-show-families-how-it-decides.md)). **Detailed readings** draws a chart per sensor, **This week** compares the last 7 days (steps, active hours, getting up, bedtime, waking in the night), and the overview shows today's steps; a visitor who isn't signed in sees a front page, and the admin can make a **demo family** with sample data ([ADR 0039](docs/adr/0039-charts-week-demo-and-front-page.md)). Four looks to choose from in Settings, "clear" (large, clear text) by default ([ADR 0042](docs/adr/0042-four-looks.md)). Using the phone (unlocked, or picked up) counts as activity; the screen lighting up by itself for a message doesn't ([ADR 0041](docs/adr/0041-using-the-phone-not-the-screen-lighting-up.md)). **Getting started** (`/guide`, public) shows families and the phone's owner what to tap, with pictures ([ADR 0040](docs/adr/0040-getting-started-guide.md)).
- **Managing (owners):** add a phone (a one-time setup code, link and QR code, shown once, that work on a phone anywhere for `pairing.setup_code_hours`; **Share** and **Copy** send a ready-written message; the page says when the phone connects and whoever added it is emailed; **New code** replaces a lost one) or remove one; alert times; contacts (they confirm by email before alerts reach them); members (invite by email, as owner or viewer; remove); add a person, in a new household or one you own. Viewers see the same pages without the forms, and the server refuses their changes (403). Your own name is under **Settings → Profile**.
- **Accounts are invite only while testing.** An owner invites people from the household's **Members** page, or from the command line, as `owner` (may change settings) or `viewer`:

```bash
uv run --env-file .env python scripts/household.py add-member --household HOUSEHOLD_ID --email daughter@example.com --name Daughter --role owner
uv run --env-file .env python scripts/household.py members --household HOUSEHOLD_ID
uv run --env-file .env python scripts/household.py user --email nurse@example.com   # their households, roles and people
```

  They then sign in at `/signin` with that address. While Resend can only email your own address (no verified domain yet), print a one-time link for another user instead, and open it in their browser:

```bash
uv run --env-file .env python scripts/household.py signin-link --email nurse@example.com
```

  The link signs in as that user until it is used or expires, so treat it like a password.
- **On Google Play:** the family app **Elder Activity** (`android/`) is this website in a Trusted Web Activity, so website changes need no app release; `/.well-known/assetlinks.json` names it once `family_app.android_cert_sha256` is set, and the admin can make a one-time sign-in for Google's app review ([ADR 0037](docs/adr/0037-family-app-on-google-play.md), [steps](docs/guides/family-app-play.md)).
- **Security:** each sign-in email has a 6-digit code and a link ([ADR 0036](docs/adr/0036-sign-in-codes.md)); either works once, for `web.signin_link_minutes` (15), the code only for its address and until `web.signin_code_attempts` (5) wrong tries; both are stored only as hashes; requests are limited per address and per network; sessions are server-side, in a `__Host-` cookie (Secure, HttpOnly, SameSite=Lax), last `web.session_days` (30) and end at once on Sign out; every form carries a CSRF token and must come from this site; pages have a strict Content Security Policy and are never cached.
- **Admin (paid pilot, [ADR 0032](docs/adr/0032-paid-pilot-billed-by-hand.md)):** addresses in `ADMIN_EMAILS` see **Admin** in the menu (and under Settings): every household with its status and paid-until date, searchable by name or email; a household's people, members and history; **set paid until** (a record only: nothing stops automatically), **stop** (no alerts, no changes, members can still look, owners emailed) and **resume**; **create a family** (household, person, owner invited by email); **record that a household left** (stopped, owners told the deletion date; shown as **Delete due** after `privacy.delete_after_left_days`, 90) and **delete a household** (type its name; everything about it goes, owners emailed, its history stays under **Deleted households**; [ADR 0034](docs/adr/0034-leaving-and-deleting-households.md)). Nothing stops or is deleted by itself. Every action needs a note and is kept in the history. How long information is kept (30 days after a request, 90 after leaving, payment records 5 years, backups 7 days) is in the commented `[privacy]` section of `config/settings.toml`, and the privacy policy shows those figures; changing one means a new `TERMS_VERSION`. Admin pages need a sign-in within the last `admin.recent_signin_hours` (12). The same actions from the command line:

```bash
uv run --env-file .env python scripts/household.py paid-until HOUSEHOLD_ID --date 2026-12-31 --note "paid 5 AUD by transfer"
uv run --env-file .env python scripts/household.py stop HOUSEHOLD_ID --note "not paid"
uv run --env-file .env python scripts/household.py resume HOUSEHOLD_ID --note "paid"
uv run --env-file .env python scripts/household.py delete HOUSEHOLD_ID --note "asked by email"
```

- **Terms and privacy ([ADR 0033](docs/adr/0033-terms-privacy-and-notices.md)):** `/terms` and `/privacy` are public, plain-English drafts (**a lawyer must review them before real customers**). Every user agrees once at their first visit (`/agree`); the version and time are recorded, and changing `TERMS_VERSION` in `app/legal.py` asks everyone again. Every page and email ends with "Wellness aid, not an emergency service. In an emergency, call 000." Set the company's ABN in `config/brand.toml` (`company.abn`) and the contact address with `ADMIN__SUPPORT_EMAIL`.
- **Brand:** company, product name, logo and colours come from [`config/brand.toml`](config/brand.toml) only; `tests/test_brand.py` checks the colours' contrast (WCAG 2.2 AA).
- **On a phone:** open the address in Chrome, then **⋮ → Add to home screen**, or in Safari **Share → Add to Home Screen**.

## Delivery pipeline

1. Every change goes through a pull request; `main` is protected.
2. **test** runs pytest against a Postgres service container; **audit** runs `pip-audit` on the locked dependencies.
3. On `main`, after both pass, GitHub Actions triggers Render's deploy hook (Render auto-deploy is off).
4. The container runs `alembic upgrade head`, then starts the app. A failed migration means the new version never goes live.
5. The pipeline polls `/health` until it reports the exact commit that was pushed.

## Roadmap

Full plan: [docs/ROADMAP.md](docs/ROADMAP.md). User stories: [docs/backlog/working-version.md](docs/backlog/working-version.md).

- [x] **Phase 0:** tool-using agent, tests, Docker, CI/CD
- [x] **Phase 1, Stage A:** Postgres, migrations, database tests in CI
- [x] **Phase 1, Stage B:** per-device tokens, idempotent ingestion, per-minute summaries
- [x] Security baseline: threat model, supply-chain checks, request limits
- [x] Phone app: phone-sensor-logger, a separate product in a private repository (ADR 0023)
- [x] **Step A:** foundations (typed settings, ruff, mypy), `POST /v1/readings` for the logger's protocol v1, households and QR pairing by script
- [ ] **Step B (logger):** connect by QR with consent, uploads
- [x] **Step C:** inactivity and phone-silent alerts by Telegram and email (**working prototype**, tried with simulated phone data until logger step B)
- [x] **Step D1:** web app: email sign-in, access by set of people, care overview, a person's day, alerts with I'm checking, brand from configuration
- [x] **Step D2:** web app: past days, phones (add by QR), contacts, alert times, members and invitations, add a person
- [x] **Backend SRS**, written from what was built, with a traceability check in CI
- [ ] **Phases 2–5:** activity features, personal baseline, agent summaries, evaluation
- [ ] Before real users: legal review, Australian hosting, least-privilege logins, retention
