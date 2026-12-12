"""The words of every alert message, in one place (ADR 0026, docs/design.md "Tone").

Plain and calm: facts first (what the phone shows and since when), then the
explanation, labelled as written by the agent when it was. Phone problems are
worded as phone problems. No location, no medical claims, no raw data.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from app.rules import INACTIVITY

# Added to the end of every email (ADR 0033), so no message can be mistaken for an emergency service.
EMAIL_FOOTER = "Wellness aid, not an emergency service. In an emergency, call 000."


@dataclass(frozen=True)
class Message:
    """One message to one contact.

    Attributes:
        subject: Email subject; the first line of a Telegram message.
        text: The body, plain text.
        ack_url: For emails about an open alert, the one-time "I'm checking" link.
        ack_alert_id: For Telegram messages about an open alert, the alert to
            acknowledge from its "I'm checking" button.
        alert_id: The alert it's about, if any: a phone notification opens that alert (ADR 0043).
        call: "To call Mum: 0412 345 678", added to emails and Telegram messages but never to
            phone notifications, which show on lock screens (ADR 0044).
        urgent: True for a new or repeated "no activity" alert: on phones set to urgent it
            makes a sound and a strong vibration, sent as high priority. Updates are never urgent.
    """

    subject: str
    text: str
    ack_url: str | None = None
    ack_alert_id: str | None = None
    alert_id: str | None = None
    urgent: bool = False
    call: str | None = None


def clock(moment: datetime, timezone: str) -> str:
    """A time as people say it, in the person's timezone, e.g. "9:05 am"."""
    local = moment.astimezone(ZoneInfo(timezone))
    return local.strftime("%I:%M %p").lstrip("0").lower()


def headline(rule: str, person: str, hours: int) -> str:
    """The alert's title, e.g. "No activity for 4 hours: Mum"."""
    if rule == INACTIVITY:
        return f"No activity for {hours} hours: {person}"
    return f"{person}'s phone has stopped sending"


def template_explanation(
    rule: str, person: str, since: datetime, timezone: str, since_is_wake_start: bool, battery: float | None
) -> str:
    """The fixed explanation, used when the AI isn't available (and always as its fallback)."""
    if rule == INACTIVITY:
        battery_note = f" (battery {round(battery * 100)}%)" if battery is not None else ""
        start = "the start of waking hours, " if since_is_wake_start else ""
        return (
            f"{person}'s phone is still sending data{battery_note}, but there have been no steps, "
            f"phone use or walking since {start}{clock(since, timezone)}."
        )
    return (
        f"{person}'s phone hasn't sent any data since {clock(since, timezone)}. It may be switched off, "
        "out of battery or without internet; this is about the phone, not necessarily about "
        f"{person}."
    )


def opened(
    rule: str, person: str, hours: int, explanation: str, by_llm: bool, ack_url: str | None, alert_id: str
) -> Message:
    """The first message (and any repeat) about an alert."""
    note = "\n(Explanation written by the agent from activity summaries.)" if by_llm else ""
    action = f"\n\nTo let the others know you're checking: {ack_url}" if ack_url else ""
    return Message(
        subject=headline(rule, person, hours),
        text=f"{explanation}{note}{action}",
        ack_url=ack_url,
        ack_alert_id=alert_id,
        alert_id=alert_id,
        urgent=rule == INACTIVITY,
    )


def acknowledged(rule: str, person: str, hours: int, by: str, at: datetime, timezone: str) -> Message:
    """Tells everyone that someone is checking."""
    return Message(
        subject=f"{by} is checking on {person}",
        text=f"{by} is checking on {person} ({clock(at, timezone)}). Alert: {headline(rule, person, hours)}.",
    )


def resolved(rule: str, person: str, at: datetime, timezone: str) -> Message:
    """Tells everyone the alert is over."""
    what = "Activity resumed" if rule == INACTIVITY else f"{person}'s phone is sending data again"
    return Message(subject=f"All clear: {person}", text=f"{what} at {clock(at, timezone)}. Alert closed.")


def call_line(person: str, phone: str) -> str:
    """The line in an alert email or Telegram message with the number to call (ADR 0044)."""
    return f"To call {person}: {phone}"


def push_test(person: str) -> Message:
    """The test notification a family member sends to their own phone (ADR 0043)."""
    return Message(
        subject="Test: alerts arrive like this",
        text=f"Alerts about {person} will arrive on this phone like this. Tap one to see it and say you're checking.",
        urgent=True,
    )


def confirm_email(name: str, link: str, minutes: int) -> Message:
    """Asks a new email contact to confirm their address."""
    return Message(
        subject="Confirm your email for Elder Activity alerts",
        text=(
            f"Hello {name},\n\nYou've been added as an alert contact. Open this link to confirm your "
            f"email address and start receiving alerts (it works once, for {minutes} minutes):\n\n{link}\n\n"
            "If you weren't expecting this, ignore this email and nothing will be sent to you."
        ),
    )


def telegram_linked(name: str) -> Message:
    """Confirms to a new Telegram contact that their chat is linked."""
    return Message(
        subject="Linked",
        text=f"Thanks {name}: this chat will now receive Elder Activity alerts. This is a test message.",
    )


def _show_code(code: str) -> str:
    """A 6-digit code as people read it: "482 913"."""
    return f"{code[:3]} {code[3:]}"


def signin_link(product: str, link: str, minutes: int, code: str = "") -> Message:
    """The email with a one-time sign-in code and link for the web app (story C3-1, ADR 0036)."""
    if not code:
        return Message(
            subject=f"Sign in to {product}",
            text=(
                f"Open this link to sign in to {product}. It works once, for {minutes} minutes:\n\n{link}\n\n"
                "If you didn't ask to sign in, ignore this email: nobody can sign in without the link."
            ),
        )
    return Message(
        subject=f"Your {product} sign-in code: {_show_code(code)}",
        text=(
            f"Your sign-in code for {product} is:\n\n    {_show_code(code)}\n\n"
            f"Type it on the sign-in page, or open this link instead. Either works once, for {minutes} minutes:"
            f"\n\n{link}\n\n"
            "If you didn't ask to sign in, ignore this email: nobody can sign in without this code or link. "
            "We will never ask you for it by phone or message."
        ),
    )


def invitation(product: str, by: str, people: str, link: str, hours: int, code: str = "", guide: str = "") -> Message:
    """The email inviting someone to see a household in the web app (step D2); with a sign-in code (ADR 0036).

    ``guide`` is the address of the getting started guide (ADR 0040), shown when given. ``people`` may be
    empty: a family the admin created without a person yet, whose owner adds them after signing in.
    """
    how = (
        f"Open this link to sign in. It works once, for {hours} hours:\n\n{link}"
        if not code
        else (
            f'Open this link to sign in. Or, on the sign-in page, choose "I have a code" and enter this '
            f"email address and the code {_show_code(code)}. Either works once, for {hours} hours:\n\n{link}"
        )
    )
    phones = f"{people}'s phone" if people else "the phone of each person you look after"
    return Message(
        subject=f"{by} invited you to {product}",
        text=(
            (
                f"{by} invited you to see how {people} is doing in {product}, and to get its alerts if they add "
                f"you as a contact.\n\n"
                if people
                else f"{by} set up {product} for you. Sign in, add the people you look after, and connect "
                f"their phones.\n\n"
            )
            + f"{how}\n\n"
            f"Later, sign in with this email address at the same site: a new code and link are emailed each time."
            + (
                f"\n\nNew to {product}? A short guide with pictures, for you and for {phones}:\n{guide}"
                if guide
                else ""
            )
        ),
    )


def _contact(support_email: str) -> str:
    """Who to contact about the service, e.g. "contact help@example.com"."""
    return f"contact {support_email}" if support_email else "contact the person who set up your account"


def household_stopped(product: str, people: str, support_email: str) -> Message:
    """The email to a household's owners when an admin stops it (ADR 0032)."""
    return Message(
        subject=f"{product} is paused for {people}",
        text=(
            f"The {product} service for {people} has been paused. While it's paused, no alerts are sent: "
            f"please make other arrangements to check on {people}. You can still sign in and look, but "
            f"nothing can be changed. Your information is kept.\n\nTo restart it, {_contact(support_email)}."
        ),
    )


def household_left(product: str, people: str, delete_on: str, support_email: str) -> Message:
    """The email to a household's owners when an admin records that it has left (ADR 0034)."""
    return Message(
        subject=f"{product} has ended for {people}",
        text=(
            f"The {product} service for {people} has ended. No alerts are sent any more: please make other "
            f"arrangements to check on {people}. You can still sign in and look until {delete_on}, when we "
            f"delete the household and its information.\n\nTo keep it or to come back before then, "
            f"{_contact(support_email)}."
        ),
    )


def household_deleted(product: str, people: str) -> Message:
    """The email to a household's owners when an admin deletes it (ADR 0034)."""
    return Message(
        subject=f"{product}: {people}'s information has been deleted",
        text=(
            f"As promised in our privacy policy, the {product} household for {people} and its information "
            "have been deleted: the people, phones, readings, alerts and contacts. Phones connected to it no "
            "longer send anything, and accounts that belonged only to this household have been removed. "
            "We keep a short record that it was deleted, and payment records as the law requires."
        ),
    )


def phone_connected(product: str, phone: str, person: str, link: str, replaced: Sequence[str] = ()) -> Message:
    """The email to whoever added a phone, when it sends its first data (ADR 0035).

    ``replaced`` names the phones it took over from (one phone per person, ADR 0038).
    """
    old = ""
    if replaced:
        names = " and ".join(replaced)
        old = f" It replaces {names}, which has been removed: only {phone} sends from now on."
    return Message(
        subject=f"{product}: {phone} is connected",
        text=(
            f"{phone} has connected and sent its first data.{old} {person}'s day will show their activity "
            f"from now on:\n{link}\n\nIf you didn't set up this phone, remove it on the Phone page."
        ),
    )


def setup_message(product: str, app: str, person: str, link: str, code: str, until: str) -> str:
    """The text the family sends to the phone with Share or Copy (ADR 0035). ``app`` is the phone app's name."""
    return (
        f"Set up {product} on {person}'s phone: install the {app} app from Google Play, then tap this link "
        f"(or open the app and enter the code {code} under Family). "
        f"It works once, until {until}.\n{link}"
    )


def household_resumed(product: str, people: str) -> Message:
    """The email to a household's owners when an admin restarts it (ADR 0032)."""
    return Message(
        subject=f"{product} is working again for {people}",
        text=(
            f"The {product} service for {people} has restarted. Alerts are sent again, and you can change "
            "settings as before."
        ),
    )
