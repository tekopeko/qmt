"""Push notifications: the keys, the encryption and the sending.

30.11.2026. The owner asked for "app push notifications"; his answers: "Push
now, WhatsApp later", a member switches them on in his profile, they come at
the emails' hours and the emails keep going out. The browser's own push
(the Push API), so there is no service to pay and no account to open: each
browser gives an address at its maker's push service (Google's, Mozilla's,
Apple's, Microsoft's) and two keys of its own; the app encrypts a message for
those keys (RFC 8291 over RFC 8188's aes128gcm: the push service carries what
it cannot read), signs the request with its own key pair (VAPID, RFC 8292)
and posts it. The encryption is tests/test_push.py's against RFC 8291's
worked example.

The address comes from a browser, so from anyone who is logged in, and the
app posts to it: only the makers' own hosts are taken (HOSTS), over https, on
its own port, and a redirect is never followed, so no one can make the server
call anything else (its own network, the cloud's metadata address). It is
checked when it is stored and again before every send.

Pure: no database. db.py keeps the key pair and the devices, reminders.py says
what is sent and when, app.py's /profil/obavijesti switches them.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from typing import NamedTuple
from urllib.parse import urlsplit

# the browser makers' push services: Chrome, Edge on Android, Samsung, Opera
# (Google's); Firefox (Mozilla's); Safari and every iPhone's app on the home
# screen (Apple's); Edge on Windows (Microsoft's). A whole name or, after the
# leading dot, any name under it.
HOSTS = ("fcm.googleapis.com", ".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")
ENDPOINT_MAX = 1000              # characters (a real one has 150 to 500)
PAYLOAD_MAX = 3000               # bytes before encryption (a push service takes 4096 after it)
TIMEOUT = 10                     # seconds, for one device
TOKEN_HOURS = 12                 # the signature's life (RFC 8292: at most 24)


class Keys(NamedTuple):
    """The app's own pair (P-256), base64url: the private number, and the
    public point as the browser takes it (applicationServerKey)."""

    private: str
    public: str


def b64(data: bytes) -> str:
    """base64url with no padding, as every key here is written."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    """`text` read back; ValueError for anything else."""
    if not re.fullmatch(r"[A-Za-z0-9_-]*=*", text):
        raise ValueError("not base64url")
    text = text.rstrip("=")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def new_keys() -> Keys:
    """A new pair. Every device is tied to the pair it subscribed with, so
    the app makes one and keeps it (db.push_keys)."""
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    return Keys(b64(key.private_numbers().private_value.to_bytes(32, "big")), b64(_point(key.public_key())))


def _point(public) -> bytes:
    """A public key as the protocols write it: the uncompressed point, 65 bytes."""
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    return public.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def _private(text: str):
    from cryptography.hazmat.primitives.asymmetric import ec

    return ec.derive_private_key(int.from_bytes(unb64(text), "big"), ec.SECP256R1())


def allowed(endpoint: str) -> bool:
    """An address the app may post to: https, one of HOSTS, no port, user or
    password in it, nothing but plain ASCII."""
    if len(endpoint) > ENDPOINT_MAX or not re.fullmatch(r"https://[\x21-\x7e]+", endpoint) or "\\" in endpoint:
        return False
    try:
        parts = urlsplit(endpoint)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return False
    if parts.netloc.lower() != host or port is not None:
        return False                                      # a user, a password or a port beside the name
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host):
        return False
    return any(host.endswith(h) if h.startswith(".") else host == h for h in HOSTS)


def read_device(endpoint: str, p256dh: str, secret: str) -> bool:
    """Whether the three values a browser sent can be used: an allowed
    address, its public key a point of the curve, its secret 16 bytes."""
    from cryptography.hazmat.primitives.asymmetric import ec

    try:
        point = unb64(p256dh)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
        return allowed(endpoint) and len(point) == 65 and len(unb64(secret)) == 16
    except ValueError:
        return False


def encrypt(message: bytes, p256dh: str, secret: str, *, salt: bytes | None = None, own: str | None = None) -> bytes:
    """`message` for one device (RFC 8291, section 3.4; one record of RFC
    8188's aes128gcm). `salt` and `own`, the one-off key pair's private
    number, are new for every message: only the RFC's example gives them."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    if len(message) > PAYLOAD_MAX:
        raise ValueError("the message is too long")

    def derive(salt_: bytes, key: bytes, info: bytes, size: int) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=size, salt=salt_, info=info).derive(key)

    theirs = unb64(p256dh)
    mine = _private(own) if own else ec.generate_private_key(ec.SECP256R1())
    my_point, salt = _point(mine.public_key()), salt or os.urandom(16)
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
    key = derive(unb64(secret), shared, b"WebPush: info\x00" + theirs + my_point, 32)
    sealed = AESGCM(derive(salt, key, b"Content-Encoding: aes128gcm\x00", 16)).encrypt(
        derive(salt, key, b"Content-Encoding: nonce\x00", 12), message + b"\x02", None)     # 2: the last record
    return salt + (4096).to_bytes(4, "big") + bytes([len(my_point)]) + my_point + sealed


def signature(endpoint: str, keys: Keys, subject: str, now: float | None = None) -> str:
    """The Authorization header (VAPID, RFC 8292): a token for this push
    service alone, signed with the app's key (ES256: r and s side by side,
    not DER), good for TOKEN_HOURS. `subject` says who sends: an https: or
    mailto: address."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    parts = urlsplit(endpoint)
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(now or time.time()) + TOKEN_HOURS * 3600,
              "sub": subject}
    signed = ".".join(b64(json.dumps(x, separators=(",", ":")).encode()) for x in ({"typ": "JWT", "alg": "ES256"}, claims))
    r, s = decode_dss_signature(_private(keys.private).sign(signed.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={signed}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={keys.public}"


def _post(url: str, body: bytes, headers: dict[str, str]) -> int:
    """The one request this module makes (the suite replaces it: conftest)."""
    import httpx

    with httpx.Client(follow_redirects=False, timeout=TIMEOUT) as client:
        return client.post(url, content=body, headers=headers).status_code


def send(device, message: dict, ttl: int, keys: Keys, subject: str) -> str:
    """Send `message` (title, body, url, tag, and a chat message's badge
    since 10.12.2026: sw.js reads them) to one device
    (its endpoint, p256dh and secret): "sent"; "gone" when its push service
    no longer knows it (404 or 410: switched off, uninstalled), which the
    caller forgets; "failed" for anything else, to try again later. `ttl`
    is how many seconds it may wait for a phone that is off. A log line
    names the push service, never the address: whoever has that could try
    to send to it."""
    if not allowed(device.endpoint):
        return "failed"
    host = urlsplit(device.endpoint).hostname
    try:
        body = encrypt(json.dumps(message, ensure_ascii=False).encode(), device.p256dh, device.secret)
        status = _post(device.endpoint, body, {
            "Authorization": signature(device.endpoint, keys, subject), "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream", "TTL": str(ttl), "Urgency": "normal"})
    except Exception as e:                               # noqa: BLE001 — one device never stops the rest
        print(f"[push] {host}: {type(e).__name__}")
        return "failed"
    if status in (404, 410):
        return "gone"
    if 200 <= status < 300:
        return "sent"
    print(f"[push] {host}: {status}")
    return "failed"
