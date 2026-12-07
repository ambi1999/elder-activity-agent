"""How the web app looks: four looks to choose from (ADR 0042).

"classic" is app/static/app.css alone. The others add stylesheets on top of it:
"clear" adds look-clear.css (Inter, larger text, stronger contrast; the default),
"big" and "navy" add look-clear.css and then their own file. Each family member
chooses in Settings (``users.look``); ``web.look`` is the default for everyone
else and for pages before signing in.
"""

from dataclasses import dataclass

from app.auth import Session
from app.settings import get_settings


@dataclass(frozen=True)
class Look:
    """One look, as Settings offers it."""

    id: str
    name: str
    description: str
    stylesheets: tuple[str, ...]  # added after app.css, in order


LOOKS: dict[str, Look] = {
    look.id: look
    for look in (
        Look("clear", "Clear", "Large, clear text with strong contrast. Recommended.", ("look-clear.css",)),
        Look("big", "Big text", "Even larger text and bold black outlines.", ("look-clear.css", "look-big.css")),
        Look("navy", "Navy", "Light text on dark navy.", ("look-clear.css", "look-navy.css")),
        Look("classic", "Classic", "The original look, with smaller text.", ()),
    )
}


def for_session(session: Session | None) -> Look:
    """The look for this browser: the user's choice, or the site's default (``web.look``)."""
    chosen = session.look if session is not None else None
    return LOOKS.get(chosen or "") or LOOKS[get_settings().web.look]
