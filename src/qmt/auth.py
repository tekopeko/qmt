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
Since 6.12.2026 (the second security review) its keys hold an email of a
bounded length (email_key, inbox_key), a key nobody asks about again goes
(Throttle._sweep), and the emails a stranger can make the app send have a
cap over them all (take_auth_email); a verification link verifies only
with the account's password (app.auth_verify_post), counted as a login.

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


# what no name holds: markup and a web address (name_ok)
_NOT_IN_A_NAME = ("<", ">", "://", "www.")


def name_ok(name: str | None) -> bool:
    """Whether a name someone typed may be stored (10.12.2026: a bot signed
    up on production with an advert and its link as the name, hoping the
    confirmation email would carry it to the address it gave; the owner:
    "yes, add both guards"). Refused: one that holds "<", ">", "://" or
    "www." (whatever the case). Not a list of what a name IS: people's names
    take the letters of every alphabet, hyphens, apostrophes, dots, and two
    members' names on production that day held other signs still. The
    emails were safe already (mailer._first greets a first name of letters
    alone, 6.12.2026) and every page escapes a name; this keeps the advert
    out of the account itself, so out of the owner's list of accounts too.
    Asked wherever a person types a name: the sign-up, the profile, the
    Google sign-up's completion page."""
    low = (name or "").lower()
    return not any(mark in low for mark in _NOT_IN_A_NAME)


# Deliberately loose — the point is to reject junk, not to adjudicate RFC 5322.
# The address is proven by the verification email either way.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")
EMAIL_MAX = 320                  # an address's most characters: the users.email column's
# characters no address of ours holds (6.12.2026, the second security
# review): with them `"x"<victim@gmail.com>` passed, and an email the app
# sends went to whatever the mail service read out of it
_EMAIL_REFUSED = frozenset('<>()[]\\,;:"')


def email_ok(email: str) -> bool:
    """Does this look like an address at all?

    The sign-up form has type="email", but that is browser-side only: a plain
    POST bypasses it entirely. Without this, open sign-up lets anything become a
    users row and a Resend send attempt — and repeatedly mailing addresses that
    cannot exist is how a sending domain earns a bad reputation. Since
    6.12.2026 none of `< > ( ) [ ] \\ , ; : "` nor a control character
    anywhere in it (_EMAIL_REFUSED): a display name, a comment, a quoted part
    or a second address is no address of a member's.
    """
    email = email.strip()
    return (bool(email) and len(email) <= EMAIL_MAX
            and not any(ch in _EMAIL_REFUSED or ord(ch) < 32 or 127 <= ord(ch) < 160 for ch in email)
            and bool(_EMAIL_RE.match(email)))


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
    """A verification link's token: the email alone. It proves the inbox;
    since 6.12.2026 (the second security review, its second batch) the
    link's page asks for the account's password too before anything is
    verified (app.auth_verify_post): a link alone, clicked by whoever got a
    stranger's sign-up in her inbox or opened by a mail scanner, verified
    the account with the stranger's password. (A marker of the password in
    the token, that morning, could not tell those apart.)"""
    return _serializer(_VERIFY_SALT).dumps(email.strip().lower())


def read_verify_token(token: str) -> str | None:
    """The email a good, unexpired token names, else None (a payload of
    another shape too: none is ever sent)."""
    try:
        email = _serializer(_VERIFY_SALT).loads(token, max_age=VERIFY_MAX_AGE_SECONDS)
    except (BadSignature, SignatureExpired):
        return None
    return email if isinstance(email, str) else None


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
VERIFY_EMAIL = 2                 # verification (or "you have an account") emails to one inbox
# 7.12.2026, the morning after sign-up opened to anyone: members sign up
# together in the studio, and its Wi-Fi is one address. Five came inside ten
# minutes; at 5 an address the sixth is told to wait a quarter of an hour
# (the owner, of 20: "we can implement this"). The verification emails asked
# from one address stay above the sign-ups (10 until then, under the new 20):
# past it a sign-up still makes its account, and its email never goes, the
# page as for one sent. The room above is the unverified logins' resends.
VERIFY_ADDR = 30                 # such emails asked for from one address, any emails
SIGNUPS_ADDR = 20                # sign-ups from one address
# 6.12.2026, the second security review: a used reset link's signature stays
# good for its hour, and each post of it cost a password's hash with no limit
RESET_POSTS_ADDR = 10            # new passwords posted from one address (POST /reset)
# 7.12.2026, logging in with Google: each start (GET /prijava/google) makes a
# session's state and sends the browser to Google, and each return trades a
# code at Google's token endpoint. A whole class at the studio signs in on
# one Wi-Fi address, some twice: room for that, not for a loop
GOOGLE_STARTS_ADDR = 60          # sign-ins with Google started from one address
KNOWN_LIMIT = 10 ** 9            # a known device's limit on its account's count from anywhere: counted, never refused
THROTTLE_MAX_KEYS = 10_000       # the most keys kept at once: past it the least recently used go
THROTTLE_SWEEP_S = 60            # how often take() drops every key whose times have all left the window


class Throttle:
    """Recent events by key (a key: a tuple, its kind first), each key's
    times oldest first, kept behind a lock (the routes run in a thread
    pool) and pruned to its window (`window`, THROTTLE_WINDOW_S unless
    given; since 6.12.2026 a constructor argument: AUTH_EMAILS_DAY counts
    over a day) as they are read; never more than `max_keys` keys, the one
    used least recently going first. `clock` is the time it counts by
    (time.monotonic), which a test replaces."""

    def __init__(self, max_keys: int = THROTTLE_MAX_KEYS, window: float = THROTTLE_WINDOW_S):
        self.clock = time.monotonic
        self.max_keys = max_keys
        self.window = window
        self._hits: dict[tuple, list[float]] = {}    # in the order last used: the oldest first
        self._lock = threading.Lock()
        self._swept: float | None = None              # when _sweep last ran, by the clock

    def _recent(self, key: tuple, now: float) -> list[float]:
        """The key's times inside the window, the older ones dropped (and
        the key with them when none is left)."""
        times = self._hits.get(key)
        if times is None:
            return []
        while times and times[0] <= now - self.window:
            times.pop(0)
        if not times:
            del self._hits[key]
        return times

    def _sweep(self, now: float) -> None:
        """Every key whose newest time has left the window dropped, at most
        once a THROTTLE_SWEEP_S by the clock (6.12.2026, the second
        security review: a key was dropped only when it was read again, so
        one nobody asked about again stayed until the LRU cap pushed it
        out, and ten thousand logins with an email of a megabyte each held
        the container's memory). A clock behind the last sweep (a test's)
        sweeps too."""
        if self._swept is not None and self._swept <= now < self._swept + THROTTLE_SWEEP_S:
            return
        self._swept = now
        for key in [key for key, times in self._hits.items() if not times or times[-1] <= now - self.window]:
            del self._hits[key]

    def count(self, key: tuple) -> int:
        with self._lock:
            return len(self._recent(key, self.clock()))

    def take(self, limits: dict[tuple, int]) -> float | None:
        """One event more on every key of `limits` (key -> its limit), all
        or nothing: while each key holds fewer than its limit, the event's
        time (for drop), else None and nothing counted. Sweeps first
        (_sweep)."""
        with self._lock:
            now = self.clock()
            self._sweep(now)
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


def email_key(email: str) -> str:
    """An email as a throttle's key holds it (6.12.2026, the second security
    review: a login took an email of any length, up to the megabyte a
    form's field may be, and every key kept it whole): stripped and
    lower-cased, and past EMAIL_MAX (320) characters, which no account's
    address is, "#" and its SHA-256 instead."""
    e = email.strip().lower()
    return e if len(e) <= EMAIL_MAX else "#" + hashlib.sha256(e.encode()).hexdigest()


GMAIL_DOMAINS = ("gmail.com", "googlemail.com")


def inbox_key(email: str) -> str:
    """The inbox an email reaches, as the counts of the emails sent to one
    (VERIFY_EMAIL, RESETS_EMAIL) key it (6.12.2026, the second security
    review: "ivan+1@", "ivan+2@" … and Gmail's "i.van@" were each a new
    count, all of them one inbox flooded): lower-cased, the local part cut
    at its first "+", and at Gmail (GMAIL_DOMAINS) its dots gone and the
    domain gmail.com; past EMAIL_MAX characters email_key's. A key alone:
    an account is matched by its address exactly, as typed."""
    e = email.strip().lower()
    if len(e) > EMAIL_MAX:
        return email_key(e)
    local, at, domain = e.rpartition("@")
    if not at:
        return e
    local = local.split("+", 1)[0]
    if domain in GMAIL_DOMAINS:
        local, domain = local.replace(".", ""), "gmail.com"
    return f"{local}@{domain}"


def login_limits(email: str, addr: str, known: bool = False) -> dict[tuple, int]:
    """A failed login's three counts and their limits: the email from this
    address (LOGIN_FAILS_EMAIL_ADDR), the email from anywhere
    (LOGIN_FAILS_EMAIL), this address for any emails (LOGIN_FAILS_ADDR).
    The first is login_pair's. From a device `known` for this email
    (is_known) the second counts but never refuses (KNOWN_LIMIT). The email
    as email_key holds it."""
    return {login_pair(email, addr): LOGIN_FAILS_EMAIL_ADDR,
            ("login-email", email_key(email)): KNOWN_LIMIT if known else LOGIN_FAILS_EMAIL,
            ("login-addr", addr): LOGIN_FAILS_ADDR}


def login_pair(email: str, addr: str) -> tuple:
    """The count of one email's failed logins from one address: the one a
    successful login there forgets."""
    return ("login", email_key(email), addr)


def reset_limits(email: str, addr: str, known: bool = False) -> dict[tuple, int]:
    """A reset email's two counts and their limits: the inbox it goes to
    (RESETS_EMAIL, inbox_key; from a device `known` for the email,
    KNOWN_LIMIT), the address that asked (RESETS_ADDR)."""
    return {("reset-email", inbox_key(email)): KNOWN_LIMIT if known else RESETS_EMAIL,
            ("reset-addr", addr): RESETS_ADDR}


def verify_limits(email: str, addr: str) -> dict[tuple, int]:
    """A verification email's (or the sign-up's "you have an account")
    two counts: the inbox it goes to (VERIFY_EMAIL, inbox_key), the address
    that asked (VERIFY_ADDR)."""
    return {("verify-email", inbox_key(email)): VERIFY_EMAIL, ("verify-addr", addr): VERIFY_ADDR}


def signup_limits(addr: str) -> dict[tuple, int]:
    """A sign-up's count: the address it comes from (SIGNUPS_ADDR)."""
    return {("signup-addr", addr): SIGNUPS_ADDR}


def reset_post_limits(addr: str) -> dict[tuple, int]:
    """A new password's post's count (POST /reset): the address it comes
    from (RESET_POSTS_ADDR)."""
    return {("reset-post", addr): RESET_POSTS_ADDR}


def google_limits(addr: str) -> dict[tuple, int]:
    """A sign-in with Google's count, taken as it starts (GET
    /prijava/google): the address it comes from (GOOGLE_STARTS_ADDR)."""
    return {("google-addr", addr): GOOGLE_STARTS_ADDR}


# ---------- every email a stranger can make the app send (6.12.2026) ----------
#
# The second security review: each limit above holds one inbox or one
# address, and a thousand addresses (or IPv6 /64s) asking for a thousand
# inboxes each pass them all, every email the Resend account's, which
# mojimakrosi sends through too. Over all of them together, the
# verification, "you have an account" and reset emails (never the
# reminders nor the owner's notices): AUTH_EMAILS_WINDOW in the window
# (THROTTLE_MAIL) and AUTH_EMAILS_DAY in a day (THROTTLE_DAY). Each count
# is an instance of its own (the window's since the same day's second
# batch: in THROTTLE ten thousand other keys could push it out of the LRU
# cap, its count starting again), and the day's window is another. Past
# either none goes, the page as for one sent, as the limits above do, and
# the log says so.

AUTH_EMAILS_WINDOW = 100         # such emails in THROTTLE_WINDOW_S, all inboxes together
AUTH_EMAILS_DAY = 500            # the same in a day
DAY_S = 24 * 60 * 60
CAPPED_LOG_S = 60                # the log says the cap holds at most once a minute
THROTTLE_MAIL = Throttle()
THROTTLE_DAY = Throttle(window=DAY_S)
_AUTH_EMAILS = ("auth-emails",)
_capped_said: list[float | None] = [None]      # when the log last said it, by THROTTLE_MAIL's clock


def take_auth_email() -> bool:
    """Whether a verification, "you have an account" or reset email may go
    (the section's comment): counted on the window's and the day's caps,
    True; past either, False, nothing counted (the window's count taken
    back when the day's refuses) and a line in the log at most once a
    minute. Each sender asks it after its own limits on the inbox and on
    the address have passed, so an email those refuse never uses this."""
    at = THROTTLE_MAIL.take({_AUTH_EMAILS: AUTH_EMAILS_WINDOW})
    if at is None:
        _say_capped("window")
        return False
    if THROTTLE_DAY.take({_AUTH_EMAILS: AUTH_EMAILS_DAY}) is None:
        THROTTLE_MAIL.drop([_AUTH_EMAILS], at)
        _say_capped("day")
        return False
    return True


def _say_capped(which: str) -> None:
    """`[mail] auth emails capped (window)` (or `(day)`) in the log, at most
    once a CAPPED_LOG_S by THROTTLE_MAIL's clock: a flood says it once a
    minute, not once an email."""
    now, said = THROTTLE_MAIL.clock(), _capped_said[0]
    if said is not None and said <= now < said + CAPPED_LOG_S:
        return
    _capped_said[0] = now
    print(f"[mail] auth emails capped ({which})")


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


# ---------- the tablet's PIN (17.12.2026) ----------
#
# A staff account locks a termin's window on the gym's tablet (app.py, "the
# termin's window and its lock"; the owner: "I want the lock") and its own
# PIN opens it again (users.tablet_pin, kept as a password is: hash_password).
# Four digits are ten thousand PINs, and the tablet stands in the gym for
# anyone to try. As the login's throttle (THROTTLE, above): in this
# process's memory, each try counted as it starts (tries sent at once cannot
# pass the limit together), a right PIN forgetting the account's wrong ones
# (they count in a row). PIN_FAILS wrong ones in a row and every try is
# refused for PIN_BLOCK_S, the right PIN too; then the count starts over.
# Two instances, each its own window: the wrong ones in a row (THROTTLE_PIN,
# the login's 15 minutes) and the minute after the fifth (THROTTLE_PIN_BLOCK).
#
# And an end to it (Fable's review, 17.12.2026): at five tries a minute a
# patient hand is through all ten thousand PINs in a day and a half of the
# gym's hours, and behind the lock is the admin's whole account. PIN_OUT
# wrong ones in a row (a day's window, THROTTLE_PIN_OUT; the right PIN
# forgets them) and pin_wrong says so: the caller ends the session whole (a
# logout), and whoever locked the tablet logs in again with his password.
# Ten guesses a login, one PIN in a thousand; what it costs is that ten
# wrong PINs log the tablet out, which is the safe side to fall on.

PIN_DIGITS = 4                   # a PIN is exactly this many digits
PIN_FAILS = 5                    # wrong PINs in a row for one account …
PIN_BLOCK_S = 60                 # … then every try refused for this long
PIN_OUT = 10                     # wrong PINs in a row for one account: its locked session ends
THROTTLE_PIN = Throttle()
THROTTLE_PIN_BLOCK = Throttle(window=PIN_BLOCK_S)
THROTTLE_PIN_OUT = Throttle(window=24 * 3600)


def pin_ok(pin: str) -> bool:
    """Whether a typed PIN has a PIN's shape: PIN_DIGITS digits, 0 to 9."""
    return len(pin) == PIN_DIGITS and all(ch in "0123456789" for ch in pin)


def pin_try(staff_id: int) -> float | None:
    """One try at an account's PIN, counted before the PIN is checked: its
    time, or None while the account is blocked (the minute after its
    PIN_FAILS-th wrong one in a row) or while the tries counted already fill
    PIN_FAILS (tries at once: one of them was the last allowed)."""
    if THROTTLE_PIN_BLOCK.count(("pin-block", staff_id)):
        return None
    return THROTTLE_PIN.take({("pin", staff_id): PIN_FAILS})


def pin_right(staff_id: int) -> None:
    """The right PIN: the account's wrong ones forgotten (in a row), the
    ones counted toward PIN_OUT too."""
    THROTTLE_PIN.forget(("pin", staff_id))
    THROTTLE_PIN_OUT.forget(("pin-out", staff_id))


def pin_wrong(staff_id: int) -> bool:
    """A wrong PIN, its try counted by pin_try: the PIN_FAILS-th in a row
    blocks every try for PIN_BLOCK_S, and the count starts over. True when
    it was the account's PIN_OUT-th wrong one in a row (counted over a day,
    forgotten then): the caller ends the session."""
    if THROTTLE_PIN.count(("pin", staff_id)) >= PIN_FAILS:
        THROTTLE_PIN_BLOCK.take({("pin-block", staff_id): 1})
        THROTTLE_PIN.forget(("pin", staff_id))
    THROTTLE_PIN_OUT.take({("pin-out", staff_id): PIN_OUT})
    if THROTTLE_PIN_OUT.count(("pin-out", staff_id)) < PIN_OUT:
        return False
    THROTTLE_PIN_OUT.forget(("pin-out", staff_id))
    return True
