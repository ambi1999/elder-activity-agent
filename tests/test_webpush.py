"""Web push encryption and the site's signature, checked the way a browser and a push service would (ADR 0043).

Verifies: EA-FR-ALR-010
"""

import base64
import hashlib
import hmac
import json

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app import webpush


def _browser() -> tuple[ec.EllipticCurvePrivateKey, bytes, webpush.Subscription]:
    """A browser's keys and the subscription it would give the site."""
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth = bytes(range(16))
    sub = webpush.Subscription("https://push.example.com/send/abc", webpush.b64(public), webpush.b64(auth))
    return key, auth, sub


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def _decrypt(key: ec.EllipticCurvePrivateKey, auth: bytes, body: bytes) -> bytes:
    """What the browser does with the body (RFC 8291), written separately from app.webpush."""
    salt, record_size, id_length = body[:16], int.from_bytes(body[16:20], "big"), body[20]
    sender = body[21 : 21 + id_length]
    ciphertext = body[21 + id_length :]
    assert record_size == 4096 and id_length == 65
    receiver = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    shared = key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))
    prk_key = _hmac(auth, shared)
    ikm = _hmac(prk_key, b"WebPush: info\x00" + receiver + sender + b"\x01")
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    padded = AESGCM(cek).decrypt(nonce, ciphertext, None)
    assert padded.endswith(b"\x02")
    return padded[:-1]


def test_only_the_browser_can_read_the_message():
    key, auth, sub = _browser()
    message = json.dumps({"title": "No activity for 4 hours: Mum"}).encode()
    body = webpush.encrypt(sub, message)
    assert message not in body
    assert _decrypt(key, auth, body) == message
    # A new key and salt every time: the same message never looks the same twice.
    assert webpush.encrypt(sub, message) != body


def test_matches_the_example_in_rfc_8291():
    # Appendix A of RFC 8291: the keys, salt and secret in, the content key and nonce it derives.
    sender = webpush.load_private_key("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw")
    sub = webpush.Subscription(
        "https://push.example.net/push/JzLQ3raZJfFBR0aqvOMsLrt54w4rJUsV",
        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "BTBZMqHH6r4Tts7J_aSIgg",
    )
    message = b"When I grow up, I want to be a watermelon"
    body = webpush.encrypt(sub, message, salt=webpush.unb64("DGv6ra1nlYgDCS1FRnbzlw"), sender=sender)
    assert len(body) == 86 + len(message) + 1 + 16  # the header, the message, its delimiter and the tag
    cek, nonce = webpush.unb64("oIhVW04MRdy2XN9CiKLxTg"), webpush.unb64("4h_95klXJ5E_qnoN")
    assert AESGCM(cek).decrypt(nonce, body[86:], None) == message + b"\x02"


def test_a_message_that_is_too_long_is_refused():
    _, _, sub = _browser()
    with pytest.raises(ValueError, match="too long"):
        webpush.encrypt(sub, b"x" * (webpush.MAX_PAYLOAD + 1))


def test_the_signature_names_the_push_service_and_checks_out():
    private = webpush.load_private_key(webpush.new_private_key())
    header = webpush.vapid_header(private, "https://fcm.example.com/wp/abc", "https://site.example", now=1000)
    token, key = header.removeprefix("vapid t=").split(", k=")
    assert key == webpush.public_key(private)
    head, claims, signature = token.split(".")
    assert json.loads(webpush.unb64(head)) == {"typ": "JWT", "alg": "ES256"}
    assert json.loads(webpush.unb64(claims)) == {
        "aud": "https://fcm.example.com",
        "exp": 1000 + 12 * 3600,
        "sub": "https://site.example",
    }
    raw = webpush.unb64(signature)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.unb64(key))
    public.verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))  # raises if forged
    with pytest.raises(InvalidSignature):
        public.verify(der, f"{head}.{claims}x".encode(), ec.ECDSA(hashes.SHA256()))


def test_the_site_key_round_trips_and_bad_keys_are_refused():
    text = webpush.new_private_key()
    assert len(webpush.unb64(text)) == 32
    assert webpush.public_key(webpush.load_private_key(text)) == webpush.public_key(webpush.load_private_key(text))
    with pytest.raises(ValueError):
        webpush.load_private_key(base64.urlsafe_b64encode(b"short").decode())


def test_subscriptions_from_the_browser_are_checked():
    _, _, sub = _browser()
    assert webpush.check_subscription(sub.endpoint, sub.p256dh, sub.auth) == sub
    with pytest.raises(ValueError, match="https"):
        webpush.check_subscription("http://push.example.com/x", sub.p256dh, sub.auth)
    with pytest.raises(ValueError, match="length"):
        webpush.check_subscription(sub.endpoint, sub.p256dh, webpush.b64(b"short"))
    with pytest.raises(ValueError):
        webpush.check_subscription(sub.endpoint, "***", sub.auth)
