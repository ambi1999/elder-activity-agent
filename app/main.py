"""HTTP API around the agent and the phones' uploads. Render runs this.

Routes:
    GET  /health          liveness, without touching the database
    GET  /health/db       database check (needs APP_API_KEY)
    POST /chat            ask the agent (needs APP_API_KEY)
    POST /v1/readings     phone-sensor-logger protocol v1 uploads (ADR 0023)
    POST /v1/setup/claim  a phone swaps its setup code for its connection details (ADR 0035)
    GET  /.well-known/assetlinks.json   links this site to the phone app and the family app (Android App Links)
    POST /ingest          Sensor Logger uploads, until no test phone uses it (ADR 0014)
    Alert routes (check job, Telegram webhook, email links): see app/alert_routes.py
    The family and care web app (sign-in, people, alerts): see app/web.py
    Managing a person (past days, phones, alert times, contacts, members): see app/web_manage.py
    How it decides, and detailed readings: see app/web_insight.py
    Admin pages for the paid pilot (households, paid-until dates, stopping): see app/web_admin.py
    Phone notifications for family members, and the service worker: see app/web_push.py
    GET  /static/...      the web app's stylesheet, script and icons
"""

import hmac
import json
import logging
import os
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app import (
    agent,
    alert_routes,
    db,
    devices,
    households,
    messages,
    protocol_v1,
    rate_limit,
    sensor_logger,
    storage,
    web,
    web_admin,
    web_insight,
    web_manage,
    web_push,
)
from app.brand import STATIC, contrast_problems, get_brand
from app.legal import MustAgree
from app.limits import BodyTooLarge, MaxBodySizeMiddleware
from app.problems import Problem, handle_problem
from app.settings import Settings, get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)

# Loaded here so a wrong setting stops the app at startup, naming the setting (story A-1).
settings = get_settings()
# The brand too (story D-4): a wrong value in config/brand.toml stops the app, naming it.
brand = get_brand()
for problem in contrast_problems(brand.colours):
    # CI fails on these (tests/test_brand.py); here a warning, so a deploy isn't stopped by a colour.
    log.warning("Brand colour contrast too low: %s", problem)

app = FastAPI(title="Elder Activity Agent", version=web.VERSION)
app.add_middleware(MaxBodySizeMiddleware, max_bytes=settings.ingest.max_body_bytes)
app.add_exception_handler(Problem, handle_problem)


async def ask_to_agree(request: Request, exc: Exception) -> RedirectResponse:
    """A signed-in user who hasn't agreed to the current terms goes to /agree first (ADR 0033)."""
    return RedirectResponse("/agree", status_code=303)


app.add_exception_handler(MustAgree, ask_to_agree)
app.include_router(alert_routes.router)
# web_manage first: its /people/add must match before web's /people/{person_id}.
app.include_router(web_manage.router)
app.include_router(web_insight.router)
app.include_router(web_admin.router)
app.include_router(web_push.router)
app.include_router(web.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class ChatRequest(BaseModel):
    """A question for the agent."""

    message: str = Field(min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    """The agent's answer, with the tools it called on the way."""

    answer: str
    tool_calls: list[dict[str, Any]]


def _matches(given: str | None, expected: str) -> bool:
    # Constant-time comparison, so attackers can't guess the secret by timing responses.
    return hmac.compare_digest((given or "").encode(), expected.encode())


def _require_api_key(x_api_key: str | None) -> None:
    expected = os.getenv("APP_API_KEY")
    if expected and not _matches(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


def _bearer_token(authorization: str | None) -> str:
    """The token from an ``Authorization: Bearer <token>`` header, or ""."""
    return (authorization or "").removeprefix("Bearer ").strip()


@app.get("/health")
def health() -> dict[str, str]:
    """Report that the app is running, and which commit is deployed."""
    # Deliberately does NOT touch the database: Render calls this every few seconds,
    # and querying Neon each time would stop it from ever sleeping (ADR 0016).
    return {"status": "ok", "commit": os.getenv("RENDER_GIT_COMMIT", "dev")}


@app.get("/health/db")
def health_db(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
    """Check the database and report its schema revision."""
    # Protected, so strangers can't keep the database awake by calling it.
    _require_api_key(x_api_key)
    try:
        with db.get_engine().connect() as conn:
            revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception as err:
        log.exception("Database check failed")
        raise HTTPException(status_code=503, detail="Database unavailable") from err
    return {"database": "ok", "schema_revision": revision}


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
    """Answer a question with the agent."""
    # The URL is public, so require a key; otherwise anyone could use up your Gemini quota.
    _require_api_key(x_api_key)
    try:
        return agent.run_agent(request.message)
    except Exception as err:
        log.exception("Agent failed")
        raise HTTPException(
            status_code=502, detail="The AI model is unavailable right now. Try again shortly."
        ) from err


# ---------------------------------------------------------------------------
# Protocol v1 uploads (ADR 0023)
# ---------------------------------------------------------------------------


@app.post("/v1/readings")
async def readings_v1(
    request: Request, background: BackgroundTasks, authorization: str | None = Header(default=None)
) -> dict[str, Any]:
    """Receive one phone-sensor-logger protocol v1 batch.

    Responses follow protocol v1 section 9: 200 with counts (``status`` "ok" or
    "duplicate"), or Problem Details for 401, 413, 422, 429 and 503. A pending
    phone's first batch connects it, and whoever added it is emailed (ADR 0035).
    """
    try:
        body = await request.body()
    except BodyTooLarge as err:
        raise Problem(413, f"Request body larger than {settings.ingest.max_body_bytes} bytes.") from err
    # Database work is blocking, so it runs in a worker thread, not the event loop.
    result, connected = await run_in_threadpool(_receive_v1, body, _bearer_token(authorization), settings)
    if connected is not None:
        background.add_task(_tell_phone_connected, *connected)
    return result


def _tell_phone_connected(device_id: Any, replaced: list[str]) -> None:
    """Email whoever added the phone that it has connected, and which phones it replaced (failures are only logged)."""
    try:
        with db.get_engine().connect() as conn:
            notice = households.connected_notice(conn, device_id)
        if notice is None:
            return
        address, person, person_id, phone = notice
        link = f"{settings.server.public_url}/people/{person_id}"
        message = messages.phone_connected(brand.product.name, phone, person, link, replaced)
        web.get_notifiers()["email"].send(address, message)
    except Exception:  # noqa: BLE001 - the upload already succeeded; an email problem must not surface
        log.exception("Phone-connected email failed")


def _receive_v1(body: bytes, token: str, settings: Settings) -> tuple[dict[str, Any], Any]:
    """Authenticate, limit, validate and store a protocol v1 batch (blocking).

    Returns:
        The response body, and, if this batch connected a pending phone, its ID and the names of
        the person's phones it replaced (one phone per person, ADR 0038); else None.
    """
    now = datetime.now(UTC)
    try:
        engine = db.get_engine()
        with engine.connect() as conn:
            device = devices.find_device(conn, token, now)
    except SQLAlchemyError as err:
        log.exception("Device lookup failed")
        raise Problem(503, "Storage unavailable, please retry.") from err
    if device is None:
        # Same answer for missing, unknown, revoked and expired tokens: nothing to learn by guessing.
        raise Problem(401, "Missing, unknown, revoked or expired device token.", {"WWW-Authenticate": "Bearer"})

    wait = rate_limit.uploads.check(str(device.id), settings.ingest.batches_per_minute_per_device, now)
    if wait is not None:
        raise Problem(429, "Too many batches from this phone; retry later.", {"Retry-After": str(wait)})

    envelope = _parse_envelope(body)
    limit = settings.ingest.max_items_per_batch
    if len(envelope.readings) > limit or len(envelope.summaries) > limit:
        raise Problem(413, f"At most {limit} readings and {limit} summaries per batch; send smaller batches.")

    batch = protocol_v1.to_batch(envelope, settings.ingest.accepted_sensors)
    rules = storage.Plausibility(
        max_future=timedelta(minutes=settings.ingest.max_future_minutes),
        max_age=timedelta(days=settings.ingest.max_reading_age_days),
    )
    try:
        result = storage.save_batch(engine, device.id, batch, now=now, rules=rules)
    except SQLAlchemyError as err:
        # Nothing was saved (the transaction rolled back); the phone can safely retry.
        log.exception("Saving batch failed")
        raise Problem(503, "Storage unavailable, please retry.") from err

    # One line per batch: counts only, never sensor values or tokens.
    log.info(
        "v1 device=%s session=%s batch=%s status=%s stored=%s ignored=%s dropped=%s",
        str(device.id)[:8],
        envelope.session_id[:8],
        envelope.batch_seq,
        result.status,
        result.stored,
        result.ignored,
        result.dropped,
    )
    if device.status != "pending" or result.status != "ok":
        return asdict(result), None
    try:
        with engine.begin() as conn:
            replaced = households.retire_replaced_phones(conn, device.id)
    except SQLAlchemyError:
        # The batch is saved and the new phone is connected; only removing the old one failed.
        # It isn't retried (the phone is no longer pending), so the family removes it by hand.
        log.exception("Removing the replaced phone failed")
        replaced = []
    return asdict(result), (device.id, replaced)


class SetupClaim(BaseModel):
    """The body of POST /v1/setup/claim."""

    code: str = Field(max_length=40)


@app.post("/v1/setup/claim")
def setup_claim(request: Request, body: SetupClaim) -> JSONResponse:
    """Swap a phone's one-time setup code for its connection details (ADR 0035).

    Answers 200 with provisioning v1 contents (a new device token), the same as a
    setup QR code holds; 404 if the code is unknown, used, replaced or expired
    (one answer for all, so guessing teaches nothing); 400 if it can't be a code;
    429 after ``pairing.setup_claims_per_hour_per_ip`` attempts from one network.
    """
    now = datetime.now(UTC)
    limit = settings.pairing.setup_claims_per_hour_per_ip
    wait = rate_limit.setup_claims_by_ip.check(web.client_ip(request), limit, now)
    if wait is not None:
        raise Problem(429, "Too many setup codes tried from this network; try again later.", {"Retry-After": str(wait)})
    code = devices.normalise_setup_code(body.code)
    if code is None:
        raise Problem(400, "That isn't a setup code: it has 8 letters and digits, like K7PQ-4XM9.")
    try:
        with db.get_engine().begin() as conn:
            details = households.claim_phone(conn, code, now, settings)
    except SQLAlchemyError as err:
        log.exception("Setup claim failed")
        raise Problem(503, "Storage unavailable, please retry.") from err
    if details is None:
        raise Problem(404, "This setup code doesn't work: it was already used, replaced, or has expired.")
    # The answer holds a token: never cache it.
    return JSONResponse(details, headers={"Cache-Control": "no-store"})


@app.get("/.well-known/assetlinks.json", include_in_schema=False)
def asset_links() -> JSONResponse:
    """Android App Links for both apps whose fingerprint is set (404 until one is).

    The phone app (``pairing``) opens setup links (ADR 0035); the family app
    (``family_app``) shows this site full screen and opens sign-in links (ADR 0037).
    """
    apps = [
        (settings.pairing.android_package, settings.pairing.android_cert_sha256),
        (settings.family_app.android_package, settings.family_app.android_cert_sha256),
    ]
    statements = [
        {
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {"namespace": "android_app", "package_name": package, "sha256_cert_fingerprints": [fingerprint]},
        }
        for package, fingerprint in apps
        if fingerprint
    ]
    if not statements:
        return JSONResponse({"detail": "Not set up"}, status_code=404)
    return JSONResponse(statements)


def _parse_envelope(body: bytes) -> protocol_v1.BatchEnvelope:
    """Decode and validate a batch's top level, or raise 422 naming the bad fields."""
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as err:
        raise Problem(422, "The body is not valid JSON.") from err
    try:
        return protocol_v1.BatchEnvelope.model_validate(data)
    except ValidationError as err:
        # Field names only: values could be sensor data.
        fields = sorted({".".join(str(p) for p in e["loc"]) or "(batch)" for e in err.errors()})
        raise Problem(422, f"Invalid batch; check these fields: {', '.join(fields)}.") from err


# ---------------------------------------------------------------------------
# Sensor Logger uploads (ADR 0014), kept until no test phone uses them
# ---------------------------------------------------------------------------


@app.post("/ingest")
def ingest(
    batch: sensor_logger.SensorLoggerBatch,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Receive one batch from the Sensor Logger app's HTTP push."""
    # Each phone has its own token, sent in the Authorization header (ADR 0011).
    token = _bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Invalid or missing token")

    now = datetime.now(UTC)
    try:
        engine = db.get_engine()
        with engine.connect() as conn:
            device = devices.find_device(conn, token, now)
        if device is None:
            raise HTTPException(status_code=401, detail="Invalid or missing token")
        result = storage.save_batch(engine, device.id, sensor_logger.to_batch(batch), now=now)
    except SQLAlchemyError as err:
        # Nothing was saved (the transaction rolled back); the phone can safely retry.
        log.exception("Saving batch failed")
        raise HTTPException(status_code=503, detail="Storage unavailable, please retry") from err

    # One line per batch: counts only, never sensor values or tokens.
    log.info(
        "ingest device=%s session=%s batch=%s status=%s stored=%s ignored=%s dropped=%s",
        str(device.id)[:8],
        batch.sessionId[:8],
        batch.messageId,
        result.status,
        result.stored,
        result.ignored,
        result.dropped,
    )
    return asdict(result)
