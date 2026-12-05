"""Auth: bcrypt password hashing + signed email tokens (mojimakrosi ancestry).

Login is password-based, sessions ride a signed cookie. A token is the signed,
lower-cased email validated by signature + max-age — no server-side store.
Password-reset tokens additionally carry a marker of the CURRENT password hash,
so a used token dies the moment the password changes (single-use); since
29.11.2026 a login's session carries it too (app._session_user: a session
from before a reset is no session).

Since 29.11.2026 also the login's throttle (THROTTLE, the section at the
bottom): failed logins and reset emails counted in memory, past a limit
refused. Since 5.12.2026 (the security review before sign-up opens to
anyone) the verification emails and the sign-ups too, and a device that
has logged in as an account before (KNOWN_COOKIE) is never refused by that
account's count from everywhere: whoever fills it cannot lock its owner out.

Only file that imports `bcrypt`.
"""

from __future__ import annotations

import re
import threading
import time

import bcrypt

_MIN_PASSWORD_LEN = 8


# ---------- passwords ----------

def _pw_bytes(password: str) -> bytes:
    # bcrypt hard-limits the input to 72 bytes; truncate so long inputs don't error.
    return password.encode("utf-8")[:72]


def password_ok(password: str) -> bool:
    """Minimal strength check enforced before hashing."""
    return len(password) >= _MIN_PASSWORD_LEN


# Deliberately loose — the point is to reject junk, not to adjudicate RFC 5322.
# The address is proven by the verification email either way.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")


def email_ok(email: str) -> bool:
    """Does this look like an address at all?

    The sign-up form has type="email", but that is browser-side only: a plain
    POST bypasses it entirely. Without this, open sign-up lets anything become a
    users row and a Resend send attempt — and repeatedly mailing addresses that
    cannot exist is how a sending domain earns a bad reputation.
    """
    email = email.strip()
    return bool(email) and len(email) <= 320 and bool(_EMAIL_RE.match(email))


# The cost of a password's hash: 2**12 rounds, bcrypt's own default, about a
# quarter of a second for each hash and each check. A constant, not a setting:
# no variable on the server can lower it. Only the test suite does, in its own
# process (tests/conftest.py, 27.11.2026): it makes and logs in a member a few
# thousand times a run, which was minutes of nothing but hashing. A check costs
# what the stored hash says, so a hash made here is always checked at full cost.
BCRYPT_ROUNDS = 12


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_pw_bytes(password), bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(password: str, password_hash: str | None) -> bool:
    """Constant-time check of a password against a stored hash."""
    if not password_hash:
        return False
    try:
        return bcrypt.checkpw(_pw_bytes(password), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


_DUMMY_HASH: str | None = None


def dummy_hash() -> str:
    """The hash of a random password nobody knows (29.11.2026), made once, on
    first use, at the module's cost (hash_password): a login for an email
    with no account checks its password against it, so its answer takes as
    long as one for an account and never says which emails have one."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        import secrets

        _DUMMY_HASH = hash_password(secrets.token_hex(16))
    return _DUMMY_HASH


# ---------- signed email tokens ----------

import hashlib

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from . import config

_VERIFY_SALT = "qmt-verify-email"
_RESET_SALT = "qmt-reset-password"
VERIFY_MAX_AGE_SECONDS = 24 * 60 * 60   # sign-up links: 24 h
RESET_MAX_AGE_SECONDS = 60 * 60         # reset links: 1 h


def _serializer(salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(str(config.SECRET_KEY), salt=salt)


def make_verify_token(email: str) -> str:
    return _serializer(_VERIFY_SALT).dumps(email.strip().lower())


def read_verify_token(token: str) -> str | None:
    try:
        return _serializer(_VERIFY_SALT).loads(token, max_age=VERIFY_MAX_AGE_SECONDS)
    except (BadSignature, SignatureExpired):
        return None


def pw_marker(password_hash: str | None) -> str:
    """Short fingerprint of the current hash — embedded in reset tokens so each
    token works exactly once (the marker stops matching after the change)."""
    return hashlib.sha256((password_hash or "none").encode()).hexdigest()[:16]


def make_reset_token(email: str, password_hash: str | None) -> str:
    return _serializer(_RESET_SALT).dumps(
        {"e": email.strip().lower(), "m": pw_marker(password_hash)})


def read_reset_token(token: str) -> tuple[str, str] | None:
    """(email, marker) or None."""
    try:
        d = _serializer(_RESET_SALT).loads(token, max_age=RESET_MAX_AGE_SECONDS)
        return d["e"], d["m"]
    except (BadSignature, SignatureExpired, KeyError, TypeError):
        return None


# ---------- the login's throttle (29.11.2026) ----------
#
# The trainer's login email is the contact address on the public landing, and
# his account opens every member's health documents: a login's password
# guesses are counted, and past a limit the login is refused before the
# password is checked (app.login). /forgot sends a real email at every post
# (the Resend account is mojimakrosi's too): its emails are counted the same
# way, and past a limit none goes, the page saying what it says for one sent
# (app.forgot). One uvicorn process serves the app, so the counts live in its
# memory (THROTTLE): a restart forgets them, which costs nothing worth a
# table. Every limit is over the same sliding window.

THROTTLE_WINDOW_S = 15 * 60      # a sliding 15 minutes: an event older than this no longer counts
LOGIN_FAILS_EMAIL_ADDR = 5       # failed logins for one email from one address: one guesser at one account
LOGIN_FAILS_EMAIL = 20           # failed logins for one email from anywhere: many addresses at one account
LOGIN_FAILS_ADDR = 50            # failed logins from one address, any emails: one address at many accounts
RESETS_EMAIL = 3                 # reset emails for one email: nobody's inbox flooded with them
RESETS_ADDR = 10                 # reset emails asked for from one address, any emails: one sender at many inboxes
# 5.12.2026, the security review: an unverified account's login sent a new
# verification email at every right password, a sign-up one at every post,
# with no limit at all (anyone's inbox flooded, the Resend account with it)
VERIFY_EMAIL = 2                 # verification (or "you have an account") emails to one address
VERIFY_ADDR = 10                 # such emails asked for from one address, any emails
SIGNUPS_ADDR = 5                 # sign-ups from one address
KNOWN_LIMIT = 10 ** 9            # a known device's limit on its account's count from anywhere: counted, never refused
THROTTLE_MAX_KEYS = 10_000       # the most keys kept at once: past it the least recently used go


class Throttle:
    """Recent events by key (a key: a tuple, its kind first), each key's
    times oldest first, kept behind a lock (the routes run in a thread
    pool) and pruned to THROTTLE_WINDOW_S as they are read; never more than
    `max_keys` keys, the one used least recently going first. `clock` is
    the time it counts by (time.monotonic), which a test replaces."""

    def __init__(self, max_keys: int = THROTTLE_MAX_KEYS):
        self.clock = time.monotonic
        self.max_keys = max_keys
        self._hits: dict[tuple, list[float]] = {}    # in the order last used: the oldest first
        self._lock = threading.Lock()

    def _recent(self, key: tuple, now: float) -> list[float]:
        """The key's times inside the window, the older ones dropped (and
        the key with them when none is left)."""
        times = self._hits.get(key)
        if times is None:
            return []
        while times and times[0] <= now - THROTTLE_WINDOW_S:
            times.pop(0)
        if not times:
            del self._hits[key]
        return times

    def count(self, key: tuple) -> int:
        with self._lock:
            return len(self._recent(key, self.clock()))

    def take(self, limits: dict[tuple, int]) -> float | None:
        """One event more on every key of `limits` (key -> its limit), all
        or nothing: while each key holds fewer than its limit, the event's
        time (for drop), else None and nothing counted."""
        with self._lock:
            now = self.clock()
            if any(len(self._recent(key, now)) >= limit for key, limit in limits.items()):
                return None
            for key in limits:
                times = self._hits.pop(key, [])
                times.append(now)
                self._hits[key] = times                 # last: the most recently used
            while len(self._hits) > self.max_keys:
                del self._hits[next(iter(self._hits))]  # the least recently used goes
            return now

    def drop(self, keys, at: float) -> None:
        """The event `take` counted at `at` taken back from each key."""
        with self._lock:
            for key in keys:
                times = self._hits.get(key)
                if times and at in times:
                    times.remove(at)
                    if not times:
                        del self._hits[key]

    def forget(self, key: tuple) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


THROTTLE = Throttle()


def login_limits(email: str, addr: str, known: bool = False) -> dict[tuple, int]:
    """A failed login's three counts and their limits: the email from this
    address (LOGIN_FAILS_EMAIL_ADDR), the email from anywhere
    (LOGIN_FAILS_EMAIL), this address for any emails (LOGIN_FAILS_ADDR).
    The first is login_pair's. From a device `known` for this email
    (is_known) the second counts but never refuses (KNOWN_LIMIT)."""
    e = email.strip().lower()
    return {login_pair(e, addr): LOGIN_FAILS_EMAIL_ADDR,
            ("login-email", e): KNOWN_LIMIT if known else LOGIN_FAILS_EMAIL, ("login-addr", addr): LOGIN_FAILS_ADDR}


def login_pair(email: str, addr: str) -> tuple:
    """The count of one email's failed logins from one address: the one a
    successful login there forgets."""
    return ("login", email.strip().lower(), addr)


def reset_limits(email: str, addr: str, known: bool = False) -> dict[tuple, int]:
    """A reset email's two counts and their limits: the email
    (RESETS_EMAIL; from a device `known` for it, KNOWN_LIMIT), the address
    that asked (RESETS_ADDR)."""
    e = email.strip().lower()
    return {("reset-email", e): KNOWN_LIMIT if known else RESETS_EMAIL, ("reset-addr", addr): RESETS_ADDR}


def verify_limits(email: str, addr: str) -> dict[tuple, int]:
    """A verification email's (or the sign-up's "you have an account")
    two counts: the email it goes to (VERIFY_EMAIL), the address that asked
    (VERIFY_ADDR)."""
    return {("verify-email", email.strip().lower()): VERIFY_EMAIL, ("verify-addr", addr): VERIFY_ADDR}


def signup_limits(addr: str) -> dict[tuple, int]:
    """A sign-up's count: the address it comes from (SIGNUPS_ADDR)."""
    return {("signup-addr", addr): SIGNUPS_ADDR}


# ---------- the known device (5.12.2026) ----------
#
# The security review: 20 wrong passwords from anywhere for one email shut
# that account's login for everyone, its owner too, before his password was
# checked, and anyone could keep it shut (the trainer's email is the public
# contact address). A login sets a cookie on its device, signed, naming the
# account by a hash of its email (never the email itself), half a year; from
# that device the account's count from everywhere never refuses.

KNOWN_COOKIE = "qmt_known"
KNOWN_MAX_AGE_SECONDS = 180 * 24 * 60 * 60
_KNOWN_SALT = "qmt-known-device"


def _email_mark(email: str) -> str:
    return hashlib.sha256(("qmt-known:" + email.strip().lower()).encode()).hexdigest()[:24]


def make_known(email: str) -> str:
    """The known device's cookie for `email`."""
    return _serializer(_KNOWN_SALT).dumps(_email_mark(email))


def is_known(token: str | None, email: str) -> bool:
    """Whether a known device's cookie (`token`) names `email`."""
    if not token:
        return False
    try:
        return _serializer(_KNOWN_SALT).loads(token, max_age=KNOWN_MAX_AGE_SECONDS) == _email_mark(email)
    except (BadSignature, SignatureExpired):
        return False
