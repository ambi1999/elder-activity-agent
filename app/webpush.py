"""Web push: the encryption and signature that let this site send notifications to a phone (ADR 0043).

A browser that allows notifications gives the site a *subscription*: an address
at its push service (Google's for Chrome, Apple's for Safari, Mozilla's for
Firefox) and two keys. To send a notification the site:

1. encrypts the message with those keys (RFC 8291, "aes128gcm"), so the push
   service carries it without being able to read it, and
2. signs a short token with the site's own key (VAPID, RFC 8292), so the push
   service knows the message comes from the site the phone subscribed to.

The site's key is the secret ``WEB_PUSH_PRIVATE_KEY``: 32 bytes, base64url, made
once with ``uv run scripts/make_push_key.py``. Its public half goes to browsers
when they subscribe. This module only does the cryptography; app/notifiers.py
sends the result.
"""

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

RECORD_SIZE = 4096  # one record holds the whole message
MAX_PAYLOAD = 3000  # bytes of JSON; push services accept about 4 KB after encryption
TOKEN_HOURS = 12  # how long a VAPID token is valid (push services accept up to 24)


def b64(data: bytes) -> str:
    """Base64url without padding, as web push uses everywhere."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    """Decode base64url, with or without padding.

    Raises:
        ValueError: If it isn't base64url.
    """
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError) as err:
        raise ValueError("not base64url") from err


@dataclass(frozen=True)
class Subscription:
    """Where to send one phone's notifications, and its keys (from the browser's PushSubscription).

    Attributes:
        endpoint: The push service's https address for this phone.
        p256dh: The browser's public key (65 bytes, base64url).
        auth: The browser's 16-byte secret (base64url).
    """

    endpoint: str
    p256dh: str
    auth: str


def check_subscription(endpoint: str, p256dh: str, auth: str) -> Subscription:
    """A subscription from the browser, after checking it can be used.

    Raises:
        ValueError: If the address isn't https or a key has the wrong length.
    """
    parts = urlsplit(endpoint)
    if parts.scheme != "https" or not parts.hostname or len(endpoint) > 1000:
        raise ValueError("The push address must be an https address.")
    if len(unb64(p256dh)) != 65 or len(unb64(auth)) != 16:
        raise ValueError("The push keys aren't the right length.")
    return Subscription(endpoint, p256dh, auth)


# ---------------------------------------------------------------------------
# The site's key (VAPID)
# ---------------------------------------------------------------------------


def new_private_key() -> str:
    """A new site key, base64url: keep it secret (WEB_PUSH_PRIVATE_KEY)."""
    key = ec.generate_private_key(ec.SECP256R1())
    return b64(key.private_numbers().private_value.to_bytes(32, "big"))


def load_private_key(text: str) -> ec.EllipticCurvePrivateKey:
    """The site key from its base64url form.

    Raises:
        ValueError: If it isn't a valid P-256 private key.
    """
    raw = unb64(text.strip())
    if len(raw) != 32:
        raise ValueError("WEB_PUSH_PRIVATE_KEY must be 32 bytes, base64url (scripts/make_push_key.py).")
    return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())


def _raw_public(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def public_key(private: ec.EllipticCurvePrivateKey) -> str:
    """The public half, base64url: browsers need it to subscribe (applicationServerKey)."""
    return b64(_raw_public(private.public_key()))


def site_key() -> ec.EllipticCurvePrivateKey | None:
    """The site key from WEB_PUSH_PRIVATE_KEY, or None when web push isn't set up."""
    text = os.getenv("WEB_PUSH_PRIVATE_KEY", "")
    return load_private_key(text) if text else None


def vapid_header(private: ec.EllipticCurvePrivateKey, endpoint: str, subject: str, now: float | None = None) -> str:
    """The Authorization header for one push service (RFC 8292).

    Args:
        private: The site key.
        endpoint: The subscription's address; the token names its origin.
        subject: How the push service can reach the site: its https address or a mailto: address.
        now: Unix time, for tests.
    """
    parts = urlsplit(endpoint)
    claims = {
        "aud": f"{parts.scheme}://{parts.netloc}",
        "exp": int((now if now is not None else time.time()) + TOKEN_HOURS * 3600),
        "sub": subject,
    }
    header = b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    body = b64(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{header}.{body}".encode()
    r, s = decode_dss_signature(private.sign(signing_input, ec.ECDSA(hashes.SHA256())))
    signature = b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={header}.{body}.{signature}, k={public_key(private)}"


# ---------------------------------------------------------------------------
# Encrypting a message (RFC 8291)
# ---------------------------------------------------------------------------


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def encrypt(
    subscription: Subscription,
    plaintext: bytes,
    salt: bytes | None = None,
    sender: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """Encrypt a message for one subscription, as the request body ("Content-Encoding: aes128gcm").

    Args:
        subscription: Whose keys to use.
        plaintext: The message (at most MAX_PAYLOAD bytes).
        salt: 16 random bytes; only tests pass their own.
        sender: A new key for every message; only tests pass their own (RFC 8291's example).

    Raises:
        ValueError: If the message is too long.
    """
    if len(plaintext) > MAX_PAYLOAD:
        raise ValueError("The notification is too long.")
    browser_public = unb64(subscription.p256dh)
    auth_secret = unb64(subscription.auth)
    salt = salt if salt is not None else os.urandom(16)

    ours = sender or ec.generate_private_key(ec.SECP256R1())  # a new key for every message
    our_public = _raw_public(ours.public_key())
    theirs = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), browser_public)
    shared = ours.exchange(ec.ECDH(), theirs)

    # HKDF with SHA-256, written out as RFC 8291 does: extract, then one block of expand.
    ikm = _hmac(_hmac(auth_secret, shared), b"WebPush: info\x00" + browser_public + our_public + b"\x01")
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]

    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)  # \x02: the last (only) record
    header = salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(our_public)]) + our_public
    return header + ciphertext
