"""Phone notifications for family members: turning them on, how loud, a test, and the service worker (ADR 0043).

Routes (JSON, called by app/static/app.js on the Settings page; each needs the
session's CSRF token in the ``X-CSRF`` header and must come from this site):

    POST /push/on      {subscription, level?, label?}  this phone gets alerts in every household of the member
    POST /push/level   {endpoint, level}               urgent, normal or quiet
    POST /push/off     {endpoint}                      no more notifications on this phone
    POST /push/test    {endpoint}                      a test notification to this phone
    GET  /sw.js        the service worker that shows notifications (it must be at the site's root)

A phone is identified by its push service address (the subscription's
endpoint), which only the browser on that phone knows.
"""

import logging
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from app import access, auth, contacts, db, messages, webpush
from app.alert_routes import get_notifiers
from app.brand import STATIC
from app.web import same_site, session_for, utc_now, web_push_key

log = logging.getLogger(__name__)
router = APIRouter()


def _problem(words: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"problem": words}, status_code=status)


async def _signed_in_json(request: Request) -> tuple[auth.Session, dict[str, Any]] | JSONResponse:
    """The session and the JSON body, or the response that refuses the request."""
    session = session_for(request)
    if session is None:
        return _problem("Sign in again.", 401)
    if not (same_site(request) and auth.csrf_matches(session, request.headers.get("x-csrf", ""))):
        return _problem("Refused: reload the page and try again.", 403)
    try:
        body = await request.json()
    except ValueError:
        return _problem("That wasn't JSON.")
    if not isinstance(body, dict):
        return _problem("That wasn't a JSON object.")
    return session, body


def _endpoint(body: dict[str, Any]) -> str:
    value = body.get("endpoint")
    return value if isinstance(value, str) else ""


@router.post("/push/on", include_in_schema=False)
async def push_on(request: Request) -> Response:
    """This phone gets alerts for every household the member is in (or refreshes its keys and households)."""
    checked = await _signed_in_json(request)
    if isinstance(checked, JSONResponse):
        return checked
    session, body = checked
    if not web_push_key():
        return _problem("Phone notifications aren't set up on this site yet.", 503)
    sub = body.get("subscription")
    keys = sub.get("keys") if isinstance(sub, dict) else None
    if not isinstance(sub, dict) or not isinstance(keys, dict):
        return _problem("No subscription from the browser.")
    level, label = body.get("level"), body.get("label")
    if level is not None and level not in contacts.PUSH_LEVELS:
        return _problem("Choose urgent, normal or quiet.")
    try:
        subscription = webpush.check_subscription(
            str(sub.get("endpoint", "")), str(keys.get("p256dh", "")), str(keys.get("auth", ""))
        )
    except ValueError:
        # Fixed words, never the error's own text (CodeQL: no exception details in responses).
        return _problem("This browser's notification details couldn't be used. Reload the page and try again.")
    with db.get_engine().begin() as conn:
        households = {p.household_id for p in access.people_for(conn, session.user.id)}
        count = contacts.turn_on_push(
            conn,
            session.user.id,
            session.user.display_name,
            sorted(households, key=str),
            subscription,
            utc_now(),
            level=level,
            label=label if isinstance(label, str) else None,
        )
        contact = contacts.push_contact(conn, session.user.id, subscription.endpoint)
    log.info("push turned on households=%s", count)
    return JSONResponse({"on": contact is not None, "level": contact.push_level if contact else None})


@router.post("/push/level", include_in_schema=False)
async def push_level(request: Request) -> Response:
    """Change how loud this phone's notifications are: urgent, normal or quiet."""
    checked = await _signed_in_json(request)
    if isinstance(checked, JSONResponse):
        return checked
    session, body = checked
    level = body.get("level")
    if level not in contacts.PUSH_LEVELS:
        return _problem("Choose urgent, normal or quiet.")
    with db.get_engine().begin() as conn:
        changed = contacts.set_push_level(conn, session.user.id, _endpoint(body), str(level))
    if not changed:
        return _problem("Notifications aren't on for this phone.", 404)
    return JSONResponse({"on": True, "level": level})


@router.post("/push/off", include_in_schema=False)
async def push_off(request: Request) -> Response:
    """No more notifications on this phone, in any household."""
    checked = await _signed_in_json(request)
    if isinstance(checked, JSONResponse):
        return checked
    session, body = checked
    with db.get_engine().begin() as conn:
        contacts.turn_off_push(conn, session.user.id, _endpoint(body))
    return JSONResponse({"on": False, "level": None})


@router.post("/push/test", include_in_schema=False)
async def push_test(request: Request) -> Response:
    """Send a test notification to this phone, at its level, so the member sees and hears what an alert is like."""
    checked = await _signed_in_json(request)
    if isinstance(checked, JSONResponse):
        return checked
    session, body = checked
    with db.get_engine().connect() as conn:
        contact = contacts.push_contact(conn, session.user.id, _endpoint(body))
        people = access.people_for(conn, session.user.id)
    address = contacts.delivery_address(contact) if contact else None
    if address is None:
        return _problem("Notifications aren't on for this phone.", 404)
    names = sorted({p.display_name for p in people})
    who = names[0] if len(names) == 1 else "the people you look after"
    if not get_notifiers()["push"].send(address, messages.push_test(who)):
        return _problem("The test couldn't be sent. Turn notifications off and on again on this phone.", 502)
    return JSONResponse({"sent": True})


@router.get("/sw.js", include_in_schema=False)
def service_worker() -> Response:
    """The service worker, from the site's root so it may handle notifications for every page."""
    response = FileResponse(STATIC / "sw.js", media_type="text/javascript")
    response.headers["Cache-Control"] = "no-cache"  # a new version reaches phones at the next visit
    return response
