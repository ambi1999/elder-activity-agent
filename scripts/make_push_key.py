"""Make the site's key for phone notifications, WEB_PUSH_PRIVATE_KEY (ADR 0043).

Run once, then put the printed value in Render (Environment, as a secret) and
nowhere else:
    uv run python scripts/make_push_key.py

Keep the same key from then on: a new key means every family member has to turn
alerts on their phone off and on again.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import webpush  # noqa: E402  (needs the project folder on the path first)

key = webpush.new_private_key()
print("WEB_PUSH_PRIVATE_KEY (secret, for Render only):")
print(key)
print()
print("Its public half (not secret; the site works it out itself):")
print(webpush.public_key(webpush.load_private_key(key)))
