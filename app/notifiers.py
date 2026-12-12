"""Sending messages by Telegram, email and phone notification (ADR 0026, ADR 0043).

Each channel has a ``Notifier``: ``send(address, message)`` returns True if
the message was accepted for delivery. Which notifier is used depends on
whether the channel's secret is set:

- ``TELEGRAM_BOT_TOKEN`` set: real Telegram messages; otherwise logged only.
- ``RESEND_API_KEY`` set: real emails through Resend; otherwise logged only.
- ``WEB_PUSH_PRIVATE_KEY`` set: real phone notifications (web push); otherwise logged only.

"Logged only" (``ConsoleNotifier``) lets everything be developed and tested
without accounts. Logs never contain addresses, chat ids or tokens.
"""

import json
import logging
import os
from typing import Protocol

import httpx
from cryptography.hazmat.primitives.asymmetric import ec

from app import webpush
from app.messages import EMAIL_FOOTER, Message
from app.settings import Settings

log = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(10.0)


class Notifier(Protocol):
    """Sends a message on one channel."""

    channel: str

    def send(self, address: str, message: Message) -> bool:
        """Send a message. Returns True if the service accepted it."""
        ...


class ConsoleNotifier:
    """Writes messages to the log instead of sending them (no account configured).

    Args:
        channel: "email" or "telegram".
    """

    def __init__(self, channel: str) -> None:
        self.channel = channel

    def send(self, address: str, message: Message) -> bool:
        """Log the message's subject (not its address) and report it as sent."""
        log.info("[%s not configured, logged only] %s", self.channel, message.subject)
        return True


class TelegramNotifier:
    """Sends Telegram messages through the Bot API.

    Args:
        token: The bot's token (secret).
        client: HTTP client, passed in so tests can replace it.
    """

    channel = "telegram"

    def __init__(self, token: str, client: httpx.Client | None = None) -> None:
        self._url = f"https://api.telegram.org/bot{token}"
        self._client = client or httpx.Client(timeout=TIMEOUT)

    def _call(self, method: str, payload: dict[str, object]) -> bool:
        try:
            response = self._client.post(f"{self._url}/{method}", json=payload)
        except httpx.HTTPError as err:
            # The URL contains the bot token, so log only the error type.
            log.warning("Telegram %s failed: %s", method, type(err).__name__)
            return False
        if response.status_code != 200:
            log.warning("Telegram %s returned %s", method, response.status_code)
            return False
        return True

    def send(self, address: str, message: Message) -> bool:
        """Send to a chat id, with an "I'm checking" button for open alerts."""
        words = f"{message.subject}\n\n{message.text}" + (f"\n\n{message.call}" if message.call else "")
        payload: dict[str, object] = {"chat_id": address, "text": words}
        if message.ack_alert_id:
            button = {"text": "I'm checking", "callback_data": f"ack:{message.ack_alert_id}"}
            payload["reply_markup"] = {"inline_keyboard": [[button]]}
        return self._call("sendMessage", payload)

    def answer_button(self, callback_query_id: str, text: str) -> bool:
        """Show a short notice after someone presses a button."""
        return self._call("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": text})

    def set_webhook(self, url: str, secret: str) -> bool:
        """Tell Telegram where to send updates (button presses, /start), with a secret header."""
        return self._call(
            "setWebhook",
            {"url": url, "secret_token": secret, "allowed_updates": ["message", "callback_query"]},
        )


class EmailNotifier:
    """Sends email through Resend's HTTP API.

    Args:
        api_key: Resend API key (secret).
        from_address: Sender, e.g. "Elder Activity <alerts@example.com>".
        client: HTTP client, passed in so tests can replace it.
    """

    channel = "email"

    def __init__(self, api_key: str, from_address: str, client: httpx.Client | None = None) -> None:
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._from = from_address
        self._client = client or httpx.Client(timeout=TIMEOUT)

    def send(self, address: str, message: Message) -> bool:
        """Send a plain-text email, with the notice that this isn't an emergency service at the end."""
        call = f"\n\n{message.call}" if message.call else ""
        body = f"{message.text}{call}\n\n--\n{EMAIL_FOOTER}"
        payload = {"from": self._from, "to": [address], "subject": message.subject, "text": body}
        try:
            response = self._client.post("https://api.resend.com/emails", json=payload, headers=self._headers)
        except httpx.HTTPError as err:
            log.warning("Email failed: %s", type(err).__name__)
            return False
        if response.status_code not in (200, 201, 202):
            log.warning("Email service returned %s", response.status_code)
            return False
        return True


class PushNotifier:
    """Sends phone notifications by web push (ADR 0043).

    The address is the JSON from ``app.contacts.delivery_address``: the phone's
    push service address, its keys and how loud it should be. Each message is
    encrypted for that phone and signed with the site's key, so the push service
    (Google, Apple or Mozilla) carries it without being able to read it.

    A phone whose push service answers 404 or 410 no longer takes notifications
    (the app was removed, or they were blocked): its address goes into ``gone``,
    and the alert check removes it.

    Args:
        key: The site's key (``WEB_PUSH_PRIVATE_KEY``).
        subject: How push services can reach the site: its public https address.
        client: HTTP client, passed in so tests can replace it.
    """

    channel = "push"
    TTL_SECONDS = 6 * 3600  # undelivered after 6 hours (phone off): dropped, it would be old news

    def __init__(self, key: ec.EllipticCurvePrivateKey, subject: str, client: httpx.Client | None = None) -> None:
        self._key = key
        self._subject = subject
        self._client = client or httpx.Client(timeout=TIMEOUT)
        self.gone: set[str] = set()

    def send(self, address: str, message: Message) -> bool:
        """Encrypt and send one notification. Returns True if the push service accepted it."""
        target = json.loads(address)
        subscription = webpush.Subscription(target["endpoint"], target["p256dh"], target["auth"])
        level = target.get("level") or "urgent"
        urgent = message.urgent and level == "urgent"
        body = webpush.encrypt(subscription, json.dumps(push_payload(message, level)).encode())
        headers = {
            "Authorization": webpush.vapid_header(self._key, subscription.endpoint, self._subject),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(self.TTL_SECONDS),
            "Urgency": "high" if urgent else "normal",
        }
        if message.alert_id:
            # A newer message about the same alert replaces one still waiting for the phone.
            headers["Topic"] = message.alert_id.replace("-", "")
        try:
            response = self._client.post(subscription.endpoint, content=body, headers=headers)
        except httpx.HTTPError as err:
            log.warning("Push failed: %s", type(err).__name__)  # never the address: it identifies the phone
            return False
        if response.status_code in (404, 410):
            self.gone.add(subscription.endpoint)
            log.info("Push service says a phone no longer takes notifications")
            return False
        if response.status_code not in (200, 201, 202):
            log.warning("Push service returned %s", response.status_code)
            return False
        return True


def push_payload(message: Message, level: str) -> dict[str, object]:
    """What the phone's service worker (app/static/sw.js) shows: title, words, where a tap goes, how loud."""
    body = message.text if len(message.text) <= 300 else message.text[:297].rstrip() + "…"
    return {
        "title": message.subject,
        "body": body,
        "url": f"/alerts/{message.alert_id}" if message.alert_id else "/settings#push",
        "tag": message.alert_id or "elder-activity",
        "urgent": message.urgent and level == "urgent",
        "silent": level == "quiet",
    }


def build(settings: Settings) -> dict[str, Notifier]:
    """The notifier for each channel, real if its secret is set, logged-only otherwise."""
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    api_key = os.getenv("RESEND_API_KEY")
    push_key = webpush.site_key()
    return {
        "telegram": TelegramNotifier(token) if token else ConsoleNotifier("telegram"),
        "email": EmailNotifier(api_key, settings.email.from_address) if api_key else ConsoleNotifier("email"),
        "push": PushNotifier(push_key, settings.server.public_url) if push_key else ConsoleNotifier("push"),
    }
