"""A member's booked termini written into his own Google Calendar: when, and
with what (8.12.2026, the second step of docs/booking.md's "His termini in
his own calendar").

The owner, after the first step (a private link his calendar reads when it
wants): "I booked 3 slots but still not there"; he had expected "do the
users then need to just click this toggle somewhere and allow the app to add
events to their calendar"; "Lets start with step B then". So: one approval
on Google's page, then every booking, cancellation and change of a termin is
in his Google Calendar within seconds, nothing to press per booking. One
way only, the app to Google.

Three modules. google.py is the only one that talks to Google; gcal.py is
pure (the events his termini are, and what to change); this one joins them
to the database (db.py's "a member's Google calendar") and decides when:

- sync(member): his termini from today on (the database) against what the
  app's calendar holds (events.list): the missing inserted (a 409 on the
  app's own id means Google holds it as deleted: written back, confirmed),
  the changed written back, the unwanted deleted (gcal.diff). So an event he
  deleted or moved by hand comes back, and a write the app missed heals
  itself. No calendar yet: one is made (its name the slot
  profil.kalendar.name, Europe/Zagreb), its id stored. The calendar gone (he
  deleted it in Google): a new one, its id stored, and the sync again, once.
  Google refuses his token (invalid_grant: he took the access away): the
  row is marked broken and its token deleted, and nothing calls Google for
  him again until he connects anew. A timeout or a 5xx: left for the next
  pass.
- soon(members): after a write that changes whose termini are whose or a
  termin itself (app.py adds it as a background task, so it runs after the
  database's commit and after the response): each member's sync goes to a
  small pool of its own (WORKERS threads), never the request's. A booking
  never waits on Google and never fails because of it.
- run_pass(): every PASS_SECONDS (app._lifespan, beside the reminders'
  loop) every connected member whose connection works, as soon() does: it
  heals whatever a write's sync missed.
- connect / disconnect / forget: the consent stored (the refresh token
  ENCRYPTED: seal); "Odspoji" (the calendar deleted at Google, the token
  revoked, the row deleted; each best effort, the row always goes); an
  account deleted (the same at Google, after the deletion, in the pool).

Two syncs of one member at once are harmless (the event ids are the app's
own, the same at every write) and do not double the work: one member's
syncs take turns on a lock of his in this process (_lock), and soon() keeps
at most one waiting while one runs (_job). Nothing here logs a token, a code
or a key: a failure is logged by its kind (google.GoogleError's words say a
status, never a value).

Dormant unless config.google_calendar(): soon() and run_pass() then do
nothing, and app.py draws nothing of it and its routes answer 404.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime

from . import config, copy, db, gcal, google
from .kalendar import Termin

PASS_SECONDS = 10 * 60           # the pass's interval (the brief of 8.12.2026: every 10 minutes)
FIRST_PASS_SECONDS = 60          # the first pass after a start: the boot and the reminders' first pass first
WORKERS = 2                      # the pool's threads: Google's slowness never takes the app's own
DISCONNECT_WAIT = 15             # seconds "Odspoji" waits for a sync of his under way before it goes on
# the key that encrypts a refresh token is derived from config.SECRET_KEY
# (HKDF-SHA256) with this fixed info: another SECRET_KEY reads none of the
# stored tokens, and every member connects again
SEAL_INFO = b"qmt google calendar refresh token v1"
TEXT_KEYS = ("profil.kalendar.name", "profil.kalendar.location", "profil.kalendar.description")

_POOL = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="gcal")
_GUARD = threading.Lock()                 # guards the four below
_LOCKS: dict[int, threading.Lock] = {}    # a member's syncs take turns on his
_QUEUED: set[int] = set()                 # a job of his waits in the pool or runs
_AGAIN: set[int] = set()                  # asked for again while his job ran: it runs once more
_FUTURES: set[Future] = set()             # every job not done yet (idle)


class _Gone(Exception):
    """The app's calendar is not in his Google account any more."""


# ---------- the refresh token, encrypted ----------

def _fernet():
    """Fernet (the cryptography package, which push.py's encryption
    brings) with a key derived from config.SECRET_KEY by HKDF-SHA256 and
    SEAL_INFO. A rotated SECRET_KEY derives another key: no stored token
    reads (unseal None), each connection breaks at its next sync, and the
    members connect again (Profil says so)."""
    import base64

    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=SEAL_INFO).derive(config.SECRET_KEY.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def seal(token: str) -> str:
    """A refresh token as the database keeps it: encrypted and
    authenticated (Fernet), never the token itself."""
    return _fernet().encrypt(token.encode()).decode("ascii")


def unseal(sealed: str | None) -> str | None:
    """seal's text read back; None for one this key cannot read (another
    SECRET_KEY's, or tampered with) or none."""
    from cryptography.fernet import InvalidToken

    if not sealed:
        return None
    try:
        return _fernet().decrypt(sealed.encode("ascii")).decode()
    except (InvalidToken, ValueError, UnicodeError):
        return None


# ---------- one member's sync ----------

def _say(user_id: int | None, what: str, e: BaseException | None = None) -> None:
    """A line of the log: whose (his id), what, and a failure's kind (its
    type, and google.py's words, which never hold a value)."""
    kind = ""
    if e is not None:
        kind = f": {type(e).__name__}" + (f" ({e})" if isinstance(e, google.GoogleError) and str(e) else "")
    print(f"[gcal] member {user_id}: {what}{kind}")


def _lock(user_id: int) -> threading.Lock:
    with _GUARD:
        return _LOCKS.setdefault(user_id, threading.Lock())


def _today_start() -> datetime:
    """Today's start in Zagreb: the sync's `since` (his past is not touched)."""
    today = config.today()
    return datetime(today.year, today.month, today.day, tzinfo=config.TZ)


def _texts() -> dict[str, str]:
    """The calendar's name, the studio's address and the line about the
    app (profil.kalendar.*) as the feed reads them: as edited, as a guest
    reads them (no slash form resolved: nothing here says whose sex), the
    group's size where one says {grupa}."""
    texts, size, out = db.copy_texts(), None, {}
    for key in TEXT_KEYS:
        text = texts.get(key, copy.SLOTS[key].default)
        if copy.GROUP_TOKEN in text:
            size = db.group_size() if size is None else size
            text = text.replace(copy.GROUP_TOKEN, str(size))
        out[key] = text
    return out


def _made(user_id: int, before: str | None, access: str, texts: dict[str, str]) -> str | None:
    """A new calendar of the app's in his Google account, its id stored in
    place of `before` (db.set_google_calendar_id); None, and the new one
    deleted again, when his row changed meanwhile (he disconnected or
    connected anew while this ran)."""
    made = google.calendar_insert(access, texts["profil.kalendar.name"])
    if db.set_google_calendar_id(user_id, before, made):
        return made
    try:
        google.calendar_delete(access, made)
    except google.GoogleError as e:
        _say(user_id, "a calendar made for a connection gone stays", e)
    return None


def _write(user_id: int, access: str, calendar_id: str, texts: dict[str, str]) -> gcal.Changes:
    """The calendar made to hold his termini from today on (gcal.diff:
    inserted, written back, deleted). _Gone when Google has no such
    calendar."""
    since = _today_start()
    wanted = [gcal.event(Termin(*row), base_url=config.PUBLIC_BASE_URL, location=texts["profil.kalendar.location"],
                         description=texts["profil.kalendar.description"])
              for row in db.google_calendar_termini(user_id, since)]
    try:
        have = google.events_list(access, calendar_id, since)
    except google.NotFound:
        raise _Gone from None
    changes = gcal.diff(wanted, have, since)
    for body in changes.insert:
        try:
            google.event_insert(access, calendar_id, body)
        except google.Conflict:                   # Google holds the app's id as deleted: back, confirmed
            google.event_update(access, calendar_id, body["id"], body)
    for body in changes.update:
        google.event_update(access, calendar_id, body["id"], body)
    for event_id in changes.delete:
        try:
            google.event_delete(access, calendar_id, event_id)
        except google.NotFound:                   # gone already
            pass
    return changes


def sync(user_id: int) -> str:
    """His Google calendar made to hold his termini (the module's
    docstring), under his lock: one of his syncs at a time in this process.
    What happened, a word: "off" (the switch is off), "none" (no working
    connection: none, broken; or it went while this ran), "done", "broken"
    (Google refused the token, or it cannot be read: marked so now), "later"
    (Google failed otherwise: the next pass tries again)."""
    if not config.google_calendar():
        return "off"
    with _lock(user_id):
        return _sync(user_id)


def _sync(user_id: int) -> str:
    row = db.google_calendar_of(user_id)
    if row is None or row.broken_at is not None or not row.refresh_sealed:
        return "none"
    refresh_token = unseal(row.refresh_sealed)
    if refresh_token is None:
        db.break_google_calendar(user_id, row.refresh_sealed)
        _say(user_id, "broken: its token cannot be read (another SECRET_KEY?)")
        return "broken"
    try:
        access = google.refresh(refresh_token)
    except google.AccessRevoked as e:
        db.break_google_calendar(user_id, row.refresh_sealed)
        _say(user_id, "broken: Google refused the token", e)
        return "broken"
    except google.GoogleError as e:
        _say(user_id, "no access token, the next pass tries again", e)
        return "later"
    texts = _texts()
    calendar_id = row.calendar_id
    try:
        if calendar_id is None:
            calendar_id = _made(user_id, None, access, texts)
            if calendar_id is None:
                return "none"
        try:
            _write(user_id, access, calendar_id, texts)
        except _Gone:                             # he deleted it in Google: a new one, once
            _say(user_id, "its calendar is gone: a new one")
            calendar_id = _made(user_id, calendar_id, access, texts)
            if calendar_id is None:
                return "none"
            _write(user_id, access, calendar_id, texts)
    except (google.GoogleError, _Gone) as e:
        _say(user_id, "not synced, the next pass tries again", e)
        return "later"
    return "done"


# ---------- when: after a write, and the pass ----------

def _submit(fn, *args) -> Future:
    future = _POOL.submit(fn, *args)
    with _GUARD:
        _FUTURES.add(future)
    future.add_done_callback(_done)
    return future


def _done(future: Future) -> None:
    with _GUARD:
        _FUTURES.discard(future)


def _job(user_id: int) -> None:
    """His syncs from the pool: one, and one more for each time he was
    asked for while it ran (soon), so a write made during a sync is never
    left out; never more than one waiting."""
    while True:
        with _GUARD:
            _AGAIN.discard(user_id)               # what was asked for before this read is in it
        try:
            sync(user_id)
        except Exception as e:                    # noqa: BLE001 — a bug or the database: never the pool's thread
            _say(user_id, "sync failed", e)
        with _GUARD:
            if user_id not in _AGAIN:
                _QUEUED.discard(user_id)
                return


def soon(user_ids) -> None:
    """Each member's sync in the pool, now (a background task of the route
    that changed his termini: after its commit and its response). Nothing
    while the switch is off; a member with no working connection costs his
    sync one read. Never waits, never raises."""
    if not config.google_calendar():
        return
    for user_id in dict.fromkeys(user_ids):
        with _GUARD:
            if user_id in _QUEUED:
                _AGAIN.add(user_id)
                continue
            _QUEUED.add(user_id)
        try:
            _submit(_job, user_id)
        except RuntimeError:                      # the pool shut down with the process
            with _GUARD:
                _QUEUED.discard(user_id)


def _holders(session_id: int) -> None:
    soon(db.google_calendar_holders(session_id))


def soon_holders(session_id: int) -> None:
    """A termin changed (the trainer cancelled or restored it): the sync of
    every member with a working connection who has it booked, from the
    pool (whose they are is read there, not in the request)."""
    if not config.google_calendar():
        return
    try:
        _submit(_holders, session_id)
    except RuntimeError:
        pass


def run_pass() -> int:
    """The pass (every PASS_SECONDS, app._lifespan): every member whose
    connection works, as soon() does; how many. Nothing while the switch is
    off."""
    if not config.google_calendar():
        return 0
    members = db.google_calendar_members()
    soon(members)
    return len(members)


def idle(timeout: float = 10.0) -> bool:
    """Whether every job asked of the pool has run, waiting up to `timeout`
    seconds (the suite's way to wait for the syncs a write started)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with _GUARD:
            if not _FUTURES and not _QUEUED:
                return True
        time.sleep(0.01)
    return False


# ---------- connecting, disconnecting, an account deleted ----------

def connect(user_id: int, sub: str, email: str, refresh_token: str) -> None:
    """His consent stored (db.connect_google_calendar), the refresh token
    sealed. The caller asks soon([user_id]) after its response: the first
    sync makes the calendar and writes his termini."""
    db.connect_google_calendar(user_id, sub, email, seal(refresh_token))


def _at_google(user_id: int | None, sealed: str | None, calendar_id: str | None) -> None:
    """What a connection leaves at Google, taken away, best effort, each
    step whatever the one before did: the app's calendar deleted (with its
    events; an access token from the refresh token first), then the refresh
    token revoked (the whole grant with it). A failure is logged by its
    kind; nothing raises."""
    refresh_token = unseal(sealed)
    if refresh_token is None:                     # broken: nothing to reach Google with
        return
    if calendar_id:
        try:
            google.calendar_delete(google.refresh(refresh_token), calendar_id)
        except google.NotFound:                   # he deleted it himself
            pass
        except google.GoogleError as e:
            _say(user_id, "its calendar was not deleted at Google", e)
    try:
        google.revoke(refresh_token)
    except google.GoogleError as e:
        _say(user_id, "its access was not revoked at Google", e)


def disconnect(user_id: int) -> None:
    """"Odspoji" (it asked first): at Google the app's calendar deleted and
    the token revoked (_at_google), then the row deleted; each best effort,
    the row always goes. Waits up to DISCONNECT_WAIT seconds for a sync of
    his under way (his lock), then goes on: a sync that then finds his
    calendar or his row gone stops (db.set_google_calendar_id's guard)."""
    lock = _lock(user_id)
    held = lock.acquire(timeout=DISCONNECT_WAIT)
    try:
        row = db.google_calendar_of(user_id)
        if row is not None:
            _at_google(user_id, row.refresh_sealed, row.calendar_id)
    except Exception as e:                        # noqa: BLE001 — the row goes whatever happened
        _say(user_id, "disconnecting at Google failed", e)
    finally:
        try:
            db.drop_google_calendar(user_id)
        finally:
            if held:
                lock.release()


def forget(row) -> None:
    """An account deleted (Korisnici): what its connection left at Google
    taken away as "Odspoji" does, from the row read before the account
    went (its row goes with it), in the pool: the deletion never waits on
    Google nor fails because of it. Needs Google's client values (they
    refresh and revoke), not the switch: what was connected once is cleaned
    up even while the connection is off."""
    if row is None or not config.google_login():
        return
    try:
        _submit(_at_google, row.user_id, row.refresh_sealed, row.calendar_id)
    except RuntimeError:
        pass
