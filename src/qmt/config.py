"""Central config: paths, .env, feature gates.

Mirrors macro_tracker's conventions on purpose — the two apps stay separate
entities, but sharing the same shape (env-gated cloud features, SECRET_KEY prod
guard, allowlist sign-up) is what keeps an eventual merge cheap.
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

TZ = ZoneInfo("Europe/Zagreb")

ENV = os.environ.get("ENV", "development").strip().lower()
IS_PROD = ENV == "production"

def _normalize_db_url(url: str) -> str:
    """A URL written `postgres://` or `postgresql://` (as managed hosts inject
    it; the box's env file names `+psycopg` itself) maps in SQLAlchemy to the
    psycopg2 dialect — but we install psycopg 3. Same lesson macro_tracker's
    config already encodes; forgetting it crashed the very first deploy (on
    Railway, the host until 24.10.2026) at `alembic upgrade head`."""
    for scheme in ("postgres://", "postgresql://", "postgresql+psycopg2://"):
        if url.startswith(scheme):
            return "postgresql+psycopg://" + url[len(scheme):]
    return url


DATABASE_URL = _normalize_db_url(
    os.environ.get("DATABASE_URL", "postgresql+psycopg:///qmt").strip()
)

_DEV_SECRET = "dev-secret-do-not-use-in-prod"
SECRET_KEY = os.environ.get("SECRET_KEY", _DEV_SECRET)
if IS_PROD and SECRET_KEY == _DEV_SECRET:
    raise RuntimeError("Set a real SECRET_KEY when ENV=production.")


def _env_email(name: str) -> str:
    # a value may come WITH surrounding quotes (Railway's raw editor stored
    # them so until 24.10.2026; an env file's line may carry them too): strip them.
    return os.environ.get(name, "").strip().strip("\"'").strip().lower()


# The app owner. May sign up whenever signup is not closed, passes every
# trainer gate, and is the only account that may manage roles (/korisnici).
OWNER_EMAIL = _env_email("OWNER_EMAIL")
if IS_PROD and not OWNER_EMAIL:
    raise RuntimeError("Set OWNER_EMAIL when ENV=production.")


def _allowlist() -> set[str]:
    raw = os.environ.get("ALLOWED_EMAILS", "")
    return {e.strip().strip("\"'").lower() for e in raw.split(",") if e.strip()}


SIGNUP_MODES = ("closed", "invite", "open")


def signup_mode() -> str:
    """Who may open an account right now. One switch, three words:

        closed   nobody                         (the DEFAULT)
        invite   the owner + ALLOWED_EMAILS
        open     anyone

    Set with SIGNUP_MODE. Missing or unrecognised config fails CLOSED: a lost or
    mistyped env var must never become an open door, and an empty ALLOWED_EMAILS
    is not an invitation to the whole internet either.

    Closed by default since 28.9.2026: the owner was advised that prices may be
    shown only to people who already have an account until the price list carries a
    prior price beside the current one, the way shop shelves do. So the members' price list (/moja-clanarina) is
    members-only and no new accounts are opened; existing accounts log in as
    always. Reopening is SIGNUP_MODE=invite in the box's env file
    (../webhost/env/qmt.env, then a deploy), no code change.
    """
    mode = os.environ.get("SIGNUP_MODE", "").strip().strip("\"'").lower()
    return mode if mode in SIGNUP_MODES else "closed"


def signup_open() -> bool:
    """Open to anyone, not only invited emails (drives the "samo uz poziv" copy)."""
    return signup_mode() == "open"


def prices_public() -> bool:
    """May someone who is not logged in see prices on the landing page?

    Yes, since 5.10.2026: the owner decided to show the offer and its prices on
    the homepage, reversing the members-only rule of 28.9. (see signup_mode).
    That rule existed on legal advice, so the way back is kept to one variable:
    PUBLIC_PRICES=off hides every price from guests again, no code change.
    /moja-clanarina (the old /cjenik) stays members-only either way; it is where plans are bought and
    managed, not the shop window.
    """
    v = os.environ.get("PUBLIC_PRICES", "").strip().strip("\"'").lower()
    return v not in ("0", "false", "no", "off")


def email_allowed(email: str) -> bool:
    mode = signup_mode()
    if mode == "closed":
        return False
    if mode == "open":
        return True
    e = email.strip().lower()
    if OWNER_EMAIL and e == OWNER_EMAIL:
        return True
    return e in _allowlist()


# Optional cross-link to the sibling app (the first, zero-coupling step of the
# eventual merge): set MOJIMAKROSI_URL and the nav shows a link. Nothing else is
# shared — no imports, no DB access.
MOJIMAKROSI_URL = os.environ.get("MOJIMAKROSI_URL", "https://mojimakrosi.com").strip()

# Uploaded media: the exercises' clips (the library, /treninzi/vjezbe), served
# only by the auth-gated /media, and the announcements' photos (/slika). Local
# disk without R2 (the four R2_* vars below), and a container keeps nothing
# across a deploy. Deliberately outside static/.
MEDIA_DIR = PROJECT_ROOT / "data" / "uploads"
# The largest exercise clip, in MB (30.10.2026). The owner's number was 100 MB
# a video ("we will change that when we get the actual videos"), but the box
# sits behind Cloudflare, whose free plan refuses a request body over 100 MB
# with its own 413 page before the app sees it: at 95 a refused clip meets the
# app's own sentence, and an allowed one leaves room for the multipart
# overhead. It replaces MAX_MEDIA_MB, the cap of the programme items' own
# images and videos, which went with them.
VIDEO_MAX_MB = int(os.environ.get("VIDEO_MAX_MB", "95"))

# Cloudflare R2 (S3-compatible) media storage. All four set => uploads go to
# the bucket and /media redirects to presigned URLs; any missing => local disk
# (data/uploads — fine in dev; a container keeps nothing across a deploy, so
# on the box all four are set).
R2_ACCOUNT_ID = os.environ.get("R2_ACCOUNT_ID", "").strip()
R2_ACCESS_KEY_ID = os.environ.get("R2_ACCESS_KEY_ID", "").strip()
R2_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY", "").strip()
R2_BUCKET = os.environ.get("R2_BUCKET", "").strip()

# The studio's contact, as the landing prints it (a real fact, no setting); the
# payment window's number is PaymentDetails.phone, this one until it is set.
STUDIO_PHONE = "+385 91 442 4418"
STUDIO_EMAIL = "qualitymovementtraining@gmail.com"

# Email (Resend) — verification + password reset. Unset in dev: the links are
# shown on-page instead of sent (never in prod — there they would be public).
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
EMAIL_FROM = os.environ.get("EMAIL_FROM", "QMT <onboarding@resend.dev>").strip()
# where a member's reply to an email goes (5.12.2026, the move to
# qmtraining.eu, whose sending address has no inbox): the studio's Gmail
EMAIL_REPLY_TO = os.environ.get("EMAIL_REPLY_TO", STUDIO_EMAIL).strip()
PUBLIC_BASE_URL = os.environ.get(
    "PUBLIC_BASE_URL", "http://127.0.0.1:8100"
).strip().rstrip("/")


def email_enabled() -> bool:
    return bool(RESEND_API_KEY)


# Stripe — card payments as monthly subscriptions. Secret key + webhook secret
# switch the feature on; one Price id per plan (created in the Stripe
# dashboard, pasted here). Any plan without a price simply keeps the manual
# "javi se treneru" path, so a half-configured Stripe never breaks /moja-clanarina.
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "").strip()
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "").strip()
STRIPE_PRICES = {
    plan: os.environ.get(f"STRIPE_PRICE_{plan.upper()}", "").strip()
    for plan in ("individualni", "poluindividualni", "rehabilitacija", "reformer", "online", "prehrana")
}
# Grupni is sold in tiers — the shop's 8 / 12 / 16 treninga a month — so it
# carries one Price per tier (STRIPE_PRICE_GRUPNI_8 / _12 / _16) instead.
GRUPNI_TIERS = (8, 12, 16)
STRIPE_TIER_PRICES = {
    "grupni": {n: os.environ.get(f"STRIPE_PRICE_GRUPNI_{n}", "").strip() for n in GRUPNI_TIERS}
}


def stripe_enabled() -> bool:
    return bool(STRIPE_SECRET_KEY and STRIPE_WEBHOOK_SECRET)


# Logging in with Google (7.12.2026, the owner: "I would implement google
# prijava now as well, yes"): the OAuth client of his Google Cloud project,
# its id and its secret, in the box's env file (never printed, never in a
# log). Dormant unless both are set (google_login), as Stripe is: no button
# anywhere, and its routes answer 404. The one redirect address registered
# for the client at Google is PUBLIC_BASE_URL + "/prijava/google/povratak"
# (google.py, the only file that talks to Google). Since 8.12.2026 the same
# client writes a member's termini into his Google Calendar, behind a switch
# of its own (GOOGLE_CALENDAR, below).
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()


def google_login() -> bool:
    """Is "Nastavi s Googleom" switched on: both of the client's values set."""
    return bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)


# A member's booked termini written into his own Google Calendar (8.12.2026,
# the second step of docs/booking.md's "His termini in his own calendar";
# the owner: "Lets start with step B then"): the same OAuth client, and a
# switch of its own, GOOGLE_CALENDAR, which the owner sets once his Cloud
# project has the Calendar API and its scope (without them Google refuses
# every call). Read at every ask, as SIGNUP_MODE is:
#
#     unset, or anything else   off: no UI of it anywhere, its routes 404, no pass
#     on                        every account
#     test                      staff (the owner, a trainer) and the addresses
#                               in GOOGLE_CALENDAR_TESTERS
#
# `test` is the owner's own trial (8.12.2026, Fable's addition to the
# brief): a few named accounts and staff connect first, before every member
# is offered it. It was meant to wait for Google's review of the app (an
# "unverified app" warning, 100 people at most), but that day the owner's
# Cloud console listed calendar.app.created under "Your non-sensitive
# scopes", and its Verification Center said "Verification is not required
# since your app is not requesting any sensitive or restricted scopes": the
# console's word on 8.12.2026, not a promise. One more reason never to widen
# the scope (google.CALENDAR_SCOPE): a wider calendar scope needs the review.
GOOGLE_CALENDAR_MODES = ("on", "test")


def google_calendar_mode() -> str:
    """"on", "test", or "off" for anything else (GOOGLE_CALENDAR)."""
    mode = os.environ.get("GOOGLE_CALENDAR", "").strip().strip("\"'").lower()
    return mode if mode in GOOGLE_CALENDAR_MODES else "off"


def google_calendar() -> bool:
    """Is the direct connection to Google Calendar switched on at all:
    Google's two client values (google_login) and GOOGLE_CALENDAR on or
    test. Off, nothing of it is drawn, its routes answer 404 and no pass
    runs (docs/booking.md)."""
    return google_login() and google_calendar_mode() != "off"


def _calendar_testers() -> set[str]:
    """GOOGLE_CALENDAR_TESTERS: comma-separated addresses, each stripped
    (of quotes too, as ALLOWED_EMAILS) and lower-cased."""
    raw = os.environ.get("GOOGLE_CALENDAR_TESTERS", "")
    return {e.strip().strip("\"'").strip().lower() for e in raw.split(",") if e.strip()}


def google_calendar_for(email: str | None, staff: bool) -> bool:
    """May this account connect its Google Calendar (the one question the
    profile's block, the start of the flow and its answer ask): off, nobody;
    on, everyone; test, a staff account (`staff`: the owner, a trainer) or
    an address in GOOGLE_CALENDAR_TESTERS, matched as the app matches an
    address (stripped and lower-cased, nothing else folded: a Gmail dot or a
    "+" makes another address). An empty list with test is staff alone.
    What a member connected stays synced whatever the list says later: the
    pass and the syncs follow the rows (gcal_sync.py)."""
    if not google_calendar():
        return False
    if google_calendar_mode() == "on":
        return True
    return bool(staff) or (email or "").strip().lower() in _calendar_testers()


# Booking rules. A client may cancel a booking until CANCEL_CUTOFF_HOURS before
# the termin (4 h, the owner's call of 25.11.2026: "Instead of 12 hours ahead of
# training for a cancellation, lets allow 4 hours"; 12 h from 17.10.2026;
# db.cancel_deadline); a termin the trainer canceled can always be dropped. A
# termin nobody has booked closes CLOSE_EMPTY_HOURS before it starts (4 h, the
# owner's call of 29.10.2026; db.is_closed): one booking keeps it open until it
# starts, so a booked termin inside the cutoff is still on the calendar, its
# booking no longer cancellable. Termini can be booked in the running week and
# BOOKING_WEEKS - 1 more (db.booking_window: this week and three more, the
# owner's "four weeks in total"), never past the plan's dospijeće. Since
# 27.11.2026 the cutoff is also when a termin's gym training opens for its
# member (the owner: "Lets also connect this 4 hours with the same paremeter
# which decides when the training slot is confirmed and cant be cancelled
# anymore"; db.gym_window asks db.cancel_deadline): one number for both, its
# own knob until then (26.11.2026, build 3 of the gym training) gone.
CANCEL_CUTOFF_HOURS = int(os.environ.get("CANCEL_CUTOFF_HOURS", "4"))
CLOSE_EMPTY_HOURS = int(os.environ.get("CLOSE_EMPTY_HOURS", "4"))
BOOKING_WEEKS = int(os.environ.get("BOOKING_WEEKS", "4"))
# An online pass (the player's, models.WorkoutLog) with no activity for
# PASS_STALE_HOURS (2 h, the owner's call of 31.10.2026: no hanging training;
# activity is its start or its last saved exercise, WorkoutLog.stale) can no
# longer be continued, only finished with its osvrt or discarded, and its
# length runs to its last save, not to the osvrt a day later.
PASS_STALE_HOURS = int(os.environ.get("PASS_STALE_HOURS", "2"))
# Staff acting as a member ("Gledaj kao član", 26.11.2026, the owner: "Amir
# can look at the app just like the user sees the app and he can do
# everything the user does in the same way"): after ACT_AS_IDLE_MINUTES (30)
# with no request the view ends, and the first request after it, GET or POST,
# executes nothing and goes back to the picker (app._acting_guard; a logout
# still logs out).
ACT_AS_IDLE_MINUTES = int(os.environ.get("ACT_AS_IDLE_MINUTES", "30"))
# The load next time (25.11.2026, the owner: an exercise rated "7 or harder
# then the next appearance of that particular exercise does not increase its
# difficulty but stays the same or if its 9 or 10 out of 10 difficulty, then
# it gets slightly reduced by a certain percentage"; db.next_load): rated 6
# or lower, a weight goes up PROGRESS_UP_PERCENT % (5; to the nearest half
# kilo, half a kilo at least), a set with no weight PROGRESS_REPS_STEP reps
# (1), a timed one PROGRESS_SECONDS_STEP seconds (5; since 26.11.2026 to the
# next multiple of 5 at or past that); rated 9 or 10, a weight and the reps
# go down PROGRESS_DOWN_PERCENT % (10; a step at least), the seconds the same
# and down to a multiple of 5, 5 less at least; 7 or 8, and no rating, as he
# did it.
PROGRESS_UP_PERCENT = int(os.environ.get("PROGRESS_UP_PERCENT", "5"))
PROGRESS_DOWN_PERCENT = int(os.environ.get("PROGRESS_DOWN_PERCENT", "10"))
PROGRESS_REPS_STEP = int(os.environ.get("PROGRESS_REPS_STEP", "1"))
PROGRESS_SECONDS_STEP = int(os.environ.get("PROGRESS_SECONDS_STEP", "5"))


def today() -> date:
    from datetime import datetime

    return datetime.now(TZ).date()
