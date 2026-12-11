"""His booked termini in his own Google Calendar (8.12.2026): docs/booking.md's
"His termini in his own calendar".

The owner, after the first step (a private link his calendar reads when it
wants): "I booked 3 slots but still not there"; he had expected "do the users
then need to just click this toggle somewhere and allow the app to add events
to their calendar"; "Lets start with step B then". One approval on Google's
page, then every booking, cancellation and change of a termin in a calendar
the app made in his Google account within seconds; one way only. The same day
the link went ("I prefer google only, remove it completely and put the google
sync option for people who are eligible for that on the raspored tab"; of
disconnecting: "can we implement a desync option in the "profil" tab
instead?"): its routes 404, its column dropped two releases later
(11.12.2026, migration f74b0a3dc5e6), kalendar.py gone; what tests/test_kalendar.py held
that is still true is here (the texts as a guest reads them, the address
helper, nothing of the member in an event).

Google is never called. google._send, the one function google.py sends a
request with, is FakeGoogle here: Google's token endpoint (a code traded for
the grant a test sets, a refresh token refreshed, "invalid_grant" for one
taken away), its revocation, and a Calendar API that keeps Google's rules (an
event's id the letters a to v and the digits alone, 5 to 1024 of them; 409
for an id the calendar holds, a deleted one too; 404 for a calendar gone; 410
for an event deleted twice; a list that leaves the deleted out, bounds by the
end, pages, and writes the times in UTC as Google may), each call to Google's
hosts over https within a few seconds, or a stray the test fails on.

What is held: the switch and its three modes (off, on, test with its list,
staff), dormant without it; the consent's start and its parameters; the
answer's two kinds kept apart, the wrong user, a replayed state, Google's no,
no refresh token, the calendar's access unticked; the token encrypted at rest
and read by the app alone (another SECRET_KEY reads none and breaks it);
connecting makes the calendar and writes his termini from today on, none
before; a booking, a cancellation and the series there after the sync that
follows the response; the trainer cancelling and restoring a termin, and a
termin changed, reaching every connected member who holds it and nobody else;
an event deleted, moved or renamed by hand coming back, his own never
touched; the calendar deleted in Google, a new one; the making of a calendar
waiting longer than any other call, never repeated at the next pass after a
failure, and breaking the connection at the third without an answer
(11.12.2026: four members' accounts were asked for a calendar at every pass
for up to two and a half days); invalid_grant breaking
the connection, no more calls, Profil's sentence, "Poveži ponovno" mending
it; Google failing or hanging changing nothing of a booking's answer; two
syncs at once; the pass and its loop; "Odspoji", each of its steps failing
alone; an account deleted; staff acting as a member; no printed line with a
token; the privacy notice; the raspored's card (#gkal) in each state and for
each reader, the profile's card in each state; where a consent comes back to
(`next`: the raspored or the profile, anything else the profile) with its
flash, failures too; the link's routes gone and nothing left of its token;
the migration; google.py's calls and their kinds; the pure module
(gcal.py) on its own; in a browser, the profile's card in each state on a
phone, the raspored's card at 390 and 360px in both themes, and its ✕ hiding
it on that device alone until the connection breaks.
"""

from __future__ import annotations

import ast
import base64
import importlib.util
import json
import os
import pathlib
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from html import unescape
from urllib.parse import parse_qsl, unquote, urlsplit
from zoneinfo import ZoneInfo

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import inspect as sa_inspect, text as sa_text

from qmt import auth, config, copy, db, gcal, gcal_sync, google
from qmt.gcal import Termin
from qmt.models import Base, Booking, GoogleCalendar, Membership, TrainingSession, User
from qmt.web.app import app

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8131    # test_copy's server is 8111, the others' 8112 to 8130
ZG = ZoneInfo("Europe/Zagreb")
CLIENT_ID = "1234-test.apps.googleusercontent.com"
SECRET = "test-secret-value"
SUB = "108374651209847561234"
CODE = "4/0Ab-calendar-code"
GMAIL = "ivan.horvat@gmail.com"
GRANTED = f"openid https://www.googleapis.com/auth/userinfo.email {google.CALENDAR_SCOPE}"
REAL_SEND = google._send                     # before any fixture puts its own in its place
CARD_FAILED = "Povezivanje s Google kalendarom nije uspjelo. Pokušaj ponovno."
CARD_DENIED = "Nisi dopustio/la pristup kalendaru, pa ništa nije povezano."


# ---------- Google, in memory ----------

class FakeGoogle:
    """Google's token endpoint, its revocation and its Calendar API, in
    memory, as google._send: the module's docstring says what it keeps."""

    API = "/calendar/v3/calendars"

    def __init__(self):
        self.lock = threading.RLock()
        self.calendars: dict[str, dict] = {}     # id -> {"summary", "timeZone", "events": {id: event}}
        self.grants: dict[str, dict] = {}        # refresh token -> {"revoked": bool}
        self.access: dict[str, str] = {}         # access token -> its refresh token
        self.answer: dict | None = None          # what the next code is traded for
        self.calls: list[tuple[str, str | None]] = []    # (kind, the calendar's id or None)
        self.fail: dict[str, object] = {}        # a call's kind ("*": any) -> an exception, or a status
        self.hang: threading.Event | None = None
        self.waiting = 0                          # calls that reached the hang
        self.page = 2                             # events a page, whatever maxResults asks
        self.strays: list[str] = []
        self.inside = 0
        self.most_inside = 0
        self.slow = 0.0
        self.timeouts: dict[str, set] = {}        # a call's kind -> the waits it was sent with

    # what a call is
    def kind(self, method: str, path: str, form) -> tuple[str, str | None, str | None]:
        if path == "/token":
            return "token:" + (form or {}).get("grant_type", "?"), None, None
        if path == "/revoke":
            return "revoke", None, None
        if not path.startswith(self.API):
            return f"? {method} {path}", None, None
        parts = [unquote(p) for p in path[len(self.API):].split("/")[1:]]
        if not parts:
            return {"POST": "calendars.insert"}.get(method, "?"), None, None
        cid = parts[0]
        if len(parts) == 1:
            return {"DELETE": "calendars.delete", "GET": "calendars.get"}.get(method, "?"), cid, None
        if len(parts) == 2 and parts[1] == "events":
            return {"GET": "events.list", "POST": "events.insert"}.get(method, "?"), cid, None
        return ({"PUT": "events.update", "PATCH": "events.patch", "DELETE": "events.delete"}.get(method, "?"),
                cid, parts[2] if len(parts) > 2 else None)

    def __call__(self, method, url, *, form=None, body=None, params=None, token=None, timeout=None):
        parts = urlsplit(url)
        kind, cid, eid = self.kind(method, parts.path, form)
        # a few seconds a call; the making of a calendar alone its own longer wait (11.12.2026)
        longest = google.CALENDAR_MAKE_TIMEOUT if kind == "calendars.insert" else 10
        if (parts.scheme != "https" or parts.hostname not in google.HOSTS or parts.port is not None
                or timeout is None or timeout > longest):
            self.strays.append(f"{method} {parts.scheme}://{parts.hostname} timeout={timeout}")
            raise AssertionError("not Google, or no timeout")
        if self.hang is not None:
            with self.lock:
                self.waiting += 1
            self.hang.wait(30)
        with self.lock:
            self.calls.append((kind, cid))
            self.timeouts.setdefault(kind, set()).add(timeout)
            self.inside += 1
            self.most_inside = max(self.most_inside, self.inside)
        try:
            if self.slow:
                time.sleep(self.slow)
            failure = self.fail.get(kind, self.fail.get("*"))
            if isinstance(failure, BaseException):
                raise failure
            if isinstance(failure, int):
                return failure, json.dumps({"error": {"code": failure, "message": "failed"}}).encode()
            with self.lock:
                return self.answer_for(kind, cid, eid, form, body, params, token)
        finally:
            with self.lock:
                self.inside -= 1

    def new_access(self, refresh: str) -> str:
        token = "ya29." + secrets.token_urlsafe(24)
        self.access[token] = refresh
        return token

    def answer_for(self, kind, cid, eid, form, body, params, token):
        if kind == "token:authorization_code":
            if form.get("client_id") != CLIENT_ID or form.get("client_secret") != SECRET or not form.get("code"):
                return 401, b'{"error": "invalid_client"}'
            if self.answer is None:
                return 400, b'{"error": "invalid_grant"}'
            given, self.answer = self.answer, None
            refresh = given.get("refresh_token")
            if refresh:
                self.grants[refresh] = {"revoked": False}
            out = {"access_token": self.new_access(refresh) if refresh else "ya29.no-refresh", "expires_in": 3599,
                   "token_type": "Bearer", **given}
            return 200, json.dumps({k: v for k, v in out.items() if v is not None}).encode()
        if kind == "token:refresh_token":
            grant = self.grants.get(form.get("refresh_token"))
            if grant is None or grant["revoked"]:
                return 400, b'{"error": "invalid_grant", "error_description": "Token has been expired or revoked."}'
            if form.get("client_id") != CLIENT_ID or form.get("client_secret") != SECRET:
                return 401, b'{"error": "invalid_client"}'
            return 200, json.dumps({"access_token": self.new_access(form["refresh_token"]), "expires_in": 3599,
                                    "scope": GRANTED, "token_type": "Bearer"}).encode()
        if kind == "revoke":
            grant = self.grants.get(form.get("token"))
            if grant is None or grant["revoked"]:
                return 400, b'{"error": "invalid_token"}'
            grant["revoked"] = True
            return 200, b""
        refresh = self.access.get(token)
        if refresh is None or self.grants[refresh]["revoked"]:
            return 401, b'{"error": {"code": 401, "message": "Invalid Credentials"}}'
        if kind == "calendars.insert":
            made = f"c_{secrets.token_hex(16)}@group.calendar.google.com"
            self.calendars[made] = {"summary": body["summary"], "timeZone": body["timeZone"], "events": {}}
            return 200, json.dumps({"kind": "calendar#calendar", "id": made, "summary": body["summary"],
                                    "timeZone": body["timeZone"]}).encode()
        cal = self.calendars.get(cid)
        if cal is None:
            return 404, b'{"error": {"code": 404, "message": "Not Found"}}'
        if kind == "calendars.delete":
            del self.calendars[cid]
            return 204, b""
        events = cal["events"]
        if kind == "events.list":
            since = datetime.fromisoformat(params["timeMin"])
            shown = sorted((e for e in events.values()
                            if (params.get("showDeleted") == "true" or e["status"] != "cancelled")
                            and gcal.moment(e["end"]) > since), key=lambda e: gcal.moment(e["start"]))
            first = int(params.get("pageToken") or 0)
            size = min(int(params.get("maxResults", 250)), self.page)
            page = {"kind": "calendar#events", "items": [self.listed(e) for e in shown[first:first + size]]}
            if first + size < len(shown):
                page["nextPageToken"] = str(first + size)
            return 200, json.dumps(page).encode()
        if kind == "events.insert":
            new = body.get("id", "")
            if not re.fullmatch(r"[a-v0-9]{5,1024}", new):
                return 400, b'{"error": {"code": 400, "message": "Invalid resource id value."}}'
            if new in events:
                return 409, b'{"error": {"code": 409, "message": "The requested identifier already exists."}}'
            events[new] = {**json.loads(json.dumps(body)), "status": body.get("status", "confirmed")}
            return 200, json.dumps(events[new]).encode()
        if eid not in events:
            return 404, b'{"error": {"code": 404, "message": "Not Found"}}'
        if kind == "events.update":
            events[eid] = {**json.loads(json.dumps(body)), "id": eid, "status": body.get("status", "confirmed")}
            return 200, json.dumps(events[eid]).encode()
        if kind == "events.delete":
            if events[eid]["status"] == "cancelled":
                return 410, b'{"error": {"code": 410, "message": "Resource has been deleted"}}'
            events[eid]["status"] = "cancelled"
            return 204, b""
        return 400, b'{"error": {"code": 400}}'

    @staticmethod
    def listed(e: dict) -> dict:
        """An event as a list gives it: its times in UTC ("Z"), as Google may."""
        out = json.loads(json.dumps(e))
        for key in ("start", "end"):
            moment = gcal.moment(out.get(key))
            if moment is not None and "dateTime" in out[key]:
                out[key] = {"dateTime": moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "timeZone": "UTC"}
        return out

    def live(self, cid: str) -> dict[str, dict]:
        """A calendar's events that are not deleted, by id."""
        return {k: e for k, e in self.calendars[cid]["events"].items() if e["status"] != "cancelled"}

    def count(self, kind: str, cid: str | None = None) -> int:
        with self.lock:
            return sum(1 for k, c in self.calls if k == kind and (cid is None or c == cid))


# ---------- fixtures and helpers ----------

@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


@pytest.fixture(autouse=True)
def _quiet_pool():
    """No sync of a test runs into the next: each waits for the pool."""
    yield
    assert gcal_sync.idle(30), "a sync still runs"


@pytest.fixture
def fake(monkeypatch):
    """Google, in memory, in google._send's place; a stray call fails the test."""
    g = FakeGoogle()
    monkeypatch.setattr(google, "_send", g)
    yield g
    if g.hang is not None:
        g.hang.set()
    assert gcal_sync.idle(30), "a sync still runs"
    assert g.strays == []


@pytest.fixture
def on(monkeypatch, fake):
    """The connection switched on for every account: Google's client values
    and GOOGLE_CALENDAR=on."""
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setattr(config, "GOOGLE_CLIENT_SECRET", SECRET)
    monkeypatch.setenv("GOOGLE_CALENDAR", "on")
    yield fake


def make_user(email: str, first: str = "", is_trainer: bool = False, plans: tuple[str, ...] = ("grupni",)) -> int:
    first = first or email.split("@")[0].capitalize()
    u = db.create_user(email, first, auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, first, "Test", date(1990, 1, 1), "")
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def client_for(email: str, raise_errors: bool = True) -> TestClient:
    c = TestClient(app, raise_server_exceptions=raise_errors)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303, "login failed"
    return c


def termin(title: str, days: float = 2, minutes: int = 60) -> int:
    """A group termin `days` from now (back with a negative number), its id."""
    return db.add_oneoff_session(title, datetime.now(config.TZ) + timedelta(days=days), minutes, None, None)


def booked(uid: int, sid: int) -> None:
    """uid's booking of sid, made directly (a past termin's too, as if made then)."""
    with db.session_scope() as s:
        s.add(Booking(user_id=uid, session_id=sid))


def session_row(sid: int) -> TrainingSession:
    with db.session_scope() as s:
        return s.get(TrainingSession, sid)


def event_of(sid: int, base: str | None = None) -> dict:
    """The event the app writes for termin sid, its texts the slots' defaults."""
    t = session_row(sid)
    return gcal.event(Termin(t.id, t.title, t.starts_at, t.duration_min), base_url=base or config.PUBLIC_BASE_URL,
                      location=copy.SLOTS["profil.kalendar.location"].default,
                      description=copy.SLOTS["profil.kalendar.description"].default)


def row_of(uid: int) -> GoogleCalendar | None:
    return db.google_calendar_of(uid)


def location(r) -> str:
    return unquote(r.headers["location"]).replace("+", " ")


def b64(data) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def id_token(nonce: str, **claims) -> str:
    """An id_token as Google's token endpoint gives it (any signature:
    google.claims does not verify it, its docstring says why)."""
    payload = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": SUB, "email": GMAIL,
               "email_verified": True, "nonce": nonce, "iat": int(time.time()), "exp": int(time.time()) + 3600}
    payload.update(claims)
    return f"{b64({'alg': 'RS256', 'typ': 'JWT'})}.{b64({k: v for k, v in payload.items() if v is not None})}.c2ln"


def session_of(c: TestClient) -> dict:
    from itsdangerous import TimestampSigner

    raw = c.cookies.get("session")
    return json.loads(base64.b64decode(TimestampSigner(str(config.SECRET_KEY)).unsign(raw.encode()))) if raw else {}


def start(c: TestClient) -> dict[str, str]:
    """GET /profil/kalendar/google: Google's address, its parameters."""
    r = c.get("/profil/kalendar/google", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith(google.AUTH_ENDPOINT + "?"), r.status_code
    return dict(parse_qsl(urlsplit(r.headers["location"]).query))


def back(c: TestClient, q: dict[str, str], extra: str = ""):
    return c.get(f"/prijava/google/povratak?code={CODE}&state={q['state']}{extra}", follow_redirects=False)


def connect(c: TestClient, fake: FakeGoogle, *, sub: str = SUB, email: str = GMAIL, scope: str = GRANTED,
            refresh: str | None = "new"):
    """The whole consent through the routes: the start, Google's answer
    with a grant of `scope` (a refresh token unless None), back."""
    q = start(c)
    fake.answer = {"id_token": id_token(q["nonce"], sub=sub, email=email), "scope": scope,
                   "refresh_token": f"1//0g-{secrets.token_urlsafe(24)}" if refresh == "new" else refresh}
    return back(c, q)


def connected(fake: FakeGoogle, uid: int, *, sub: str = SUB, email: str = GMAIL) -> str:
    """A connection made directly (gcal_sync.connect) with a grant Google
    knows: its refresh token."""
    refresh = f"1//0g-{secrets.token_urlsafe(24)}"
    fake.grants[refresh] = {"revoked": False}
    gcal_sync.connect(uid, sub, email, refresh)
    return refresh


def card(page: str) -> str:
    """The profile's card "Kalendar", "" for none."""
    m = re.search(r'<section class="card kal" id="kalendar".*?</section>', page, re.S)
    return m.group(0) if m else ""


def gblock(page: str) -> str:
    """The profile's Google block, as read, "" for none: since the link went
    (8.12.2026) the card "Kalendar" is the block alone."""
    return unescape(card(page))


def gkal(page: str) -> str:
    """The raspored's Google calendar card (#gkal), as read, "" for none."""
    m = re.search(r'<section class="card gkal" id="gkal".*?</section>', page, re.S)
    return unescape(m.group(0)) if m else ""


# the raspored's card, not connected and broken, and the profile's buttons'
# words it prints (profil.kalendar.g_connect, .g_again: one slot each)
GKAL_LEAD = "Termini odmah u tvom kalendaru."
GKAL_BROKEN = "Veza s Google kalendarom je prekinuta."
GKAL_GO = '<a class="act gk-go" href="/profil/kalendar/google?next=/raspored">'
GKAL_X = '<button type="button" class="gk-x" aria-label="Sakrij">✕</button>'
# the script before the card that reads this device's choice (and the ✕'s,
# in the page's scripts, that stores it)
GKAL_READ = 'try { document.documentElement.setAttribute("data-gkal", localStorage.getItem("qmt-gkal") ? "hidden" : "shown"); }'
GKAL_STORE = 'localStorage.setItem("qmt-gkal", String(Date.now()))'


# ---------- the switch ----------

def test_the_switch_and_its_three_modes(monkeypatch):
    """GOOGLE_CALENDAR: unset or anything it does not know is off, "on" and
    "test" (any case, quoted, spaced) on; on at all only with Google's two
    client values. Whom it is for: off nobody; on everyone; test staff and
    the addresses of GOOGLE_CALENDAR_TESTERS, matched as the app matches an
    address (case and surrounding spaces folded, a Gmail dot or "+" another
    address); an empty list with test is staff alone."""
    assert os.environ["GOOGLE_CALENDAR"] == os.environ["GOOGLE_CALENDAR_TESTERS"] == ""
    assert config.google_calendar_mode() == "off" and config.google_calendar() is False
    for raw, mode in (("on", "on"), (" ON ", "on"), ('"test"', "test"), ("Test", "test"), ("yes", "off"),
                      ("off", "off"), ("1", "off"), ("", "off")):
        monkeypatch.setenv("GOOGLE_CALENDAR", raw)
        assert config.google_calendar_mode() == mode, raw
    monkeypatch.setenv("GOOGLE_CALENDAR", "on")
    assert config.google_calendar() is False and config.google_calendar_for("a@b.c", True) is False   # no client
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", CLIENT_ID)
    assert config.google_calendar() is False                                                      # one value alone
    monkeypatch.setattr(config, "GOOGLE_CLIENT_SECRET", SECRET)
    assert config.google_calendar() is True
    assert config.google_calendar_for("anyone@x.hr", False) and config.google_calendar_for(None, False)
    monkeypatch.setenv("GOOGLE_CALENDAR", "test")
    assert config.google_calendar() is True
    assert config.google_calendar_for("ivan.horvat@gmail.com", False) is False                   # an empty list
    assert config.google_calendar_for("trener@test.local", True) is True                          # staff alone
    monkeypatch.setenv("GOOGLE_CALENDAR_TESTERS", ' "Ivan.Horvat@Gmail.com" , ana@test.local,,')
    for email, yes in ((" IVAN.HORVAT@GMAIL.COM ", True), ("ivan.horvat@gmail.com", True), ("ana@test.local", True),
                       ("ivanhorvat@gmail.com", False), ("ivan.horvat+qmt@gmail.com", False),
                       ("ivan.horvat@googlemail.com", False), ("sara@test.local", False), ("", False)):
        assert config.google_calendar_for(email, False) is yes, email
    assert config.google_calendar_for("sara@test.local", True) is True
    monkeypatch.setenv("GOOGLE_CALENDAR", "off")
    assert config.google_calendar_for("ana@test.local", True) is False


def test_dormant_without_the_switch_nothing_is_drawn_and_nothing_runs(fake, monkeypatch):
    """Google's client values set (the login with Google on) but
    GOOGLE_CALENDAR unset, or a word it does not know: no card "Kalendar"
    on the profile (since the link went, 8.12.2026, the card is the
    connection's alone) and none on the raspored, the start and "Odspoji"
    a 404, and nothing reaches Google: no pass (run_pass nothing), no sync
    after a booking or a trainer's change, not for a member who has a row
    from before either."""
    ivan = make_user("ivan@test.local")
    make_user("trener@test.local")
    sid = termin("Snaga i mobilnost")
    c = client_for("ivan@test.local")
    page = c.get("/profil").text
    assert card(page) == "" and 'id="kalendar"' not in page and gkal(c.get("/raspored").text) == ""
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setattr(config, "GOOGLE_CLIENT_SECRET", SECRET)
    connected(fake, ivan)                                          # a row from a time it was on
    for value in ("", "yes"):
        monkeypatch.setenv("GOOGLE_CALENDAR", value)
        page = c.get("/profil").text
        assert card(page) == "" and "/profil/kalendar/google" not in page, value
        assert 'id="gkal"' not in c.get("/raspored").text and 'id="gkal"' not in c.get("/raspored?view=week").text
        assert c.get("/profil/kalendar/google", follow_redirects=False).status_code == 404
        r = c.post("/profil/kalendar/google/odspoji", follow_redirects=False)
        assert r.status_code == 404 and "Stranica ne postoji." in r.text
        assert gcal_sync.run_pass() == 0 and gcal_sync.sync(ivan) == "off"
        c.post(f"/book/{sid}")
        c.post(f"/cancel/{sid}")
        client_for("trener@test.local").post(f"/admin/session/{sid}/cancel")
        gcal_sync.soon([ivan])
        gcal_sync.soon_holders(sid)
        assert gcal_sync.idle(10) and fake.calls == []
    assert row_of(ivan) is not None                                # nothing taken away either


def test_the_test_mode_offers_it_to_the_listed_and_to_staff_alone(on, monkeypatch):
    """GOOGLE_CALENDAR=test: an address on the list (its case and spaces
    aside) gets the card and its start, on the profile and on the raspored;
    one off it neither (no card on either, the start a 404, Google's answer
    for a flow of his a 404 too); staff get the profile's whatever the list
    (their raspored never: they book no termini). "on": everyone."""
    monkeypatch.setenv("GOOGLE_CALENDAR", "test")
    monkeypatch.setenv("GOOGLE_CALENDAR_TESTERS", " IVAN@test.local ")
    ivan_id = make_user("ivan@test.local")
    make_user("ana@test.local")
    make_user("trener@test.local", plans=())
    ivan, ana, staff = (client_for(f"{n}@test.local") for n in ("ivan", "ana", "trener"))
    assert "Poveži Google kalendar" in gblock(ivan.get("/profil").text)
    assert GKAL_LEAD in gkal(ivan.get("/raspored").text)
    assert start(ivan)["scope"].endswith(google.CALENDAR_SCOPE)
    page = ana.get("/profil").text
    assert gblock(page) == "" and 'id="kalendar"' not in page and gkal(ana.get("/raspored").text) == ""
    assert ana.get("/profil/kalendar/google", follow_redirects=False).status_code == 404
    assert ana.get("/profil/kalendar/google?next=/raspored", follow_redirects=False).status_code == 404
    assert "Poveži Google kalendar" in gblock(staff.get("/profil").text) and start(staff)
    assert gkal(staff.get("/raspored").text) == ""
    q = start(ivan)                                                 # a flow of his, then the list changes
    monkeypatch.setenv("GOOGLE_CALENDAR_TESTERS", "")
    on.answer = {"id_token": id_token(q["nonce"]), "scope": GRANTED, "refresh_token": "1//0g-x"}
    assert back(ivan, q).status_code == 404 and row_of(ivan_id) is None
    monkeypatch.setenv("GOOGLE_CALENDAR", "on")
    assert "Poveži Google kalendar" in gblock(ana.get("/profil").text) and start(ana)
    assert GKAL_LEAD in gkal(ana.get("/raspored").text)


def test_a_tester_taken_off_the_list_stays_synced_and_disconnects(on, monkeypatch):
    """A tester connected, then taken off the list: his bookings still go
    to his calendar (the syncs and the pass follow the rows), his block
    still says which account and offers "Odspoji", but no "Poveži" and its
    start a 404; "Odspoji" works, and then he has no block."""
    monkeypatch.setenv("GOOGLE_CALENDAR", "test")
    monkeypatch.setenv("GOOGLE_CALENDAR_TESTERS", "ivan@test.local")
    ivan = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    assert location(connect(c, on)) == "/profil?ok=Google kalendar je povezan.#kalendar"
    assert gcal_sync.idle(10) and row_of(ivan).calendar_id
    monkeypatch.setenv("GOOGLE_CALENDAR_TESTERS", "")
    sid = termin("Snaga i mobilnost")
    c.post(f"/book/{sid}")
    assert gcal_sync.idle(10)
    cid = row_of(ivan).calendar_id
    assert list(on.live(cid)) == [gcal.event_id(sid)]
    assert gcal_sync.run_pass() == 1
    block = gblock(c.get("/profil").text)
    assert f"Povezano s računom {GMAIL}." in re.sub(r"<[^>]+>", "", block) and "Odspoji" in block
    assert "Poveži" not in block and gkal(c.get("/raspored").text) == ""
    assert c.get("/profil/kalendar/google", follow_redirects=False).status_code == 404
    r = c.post("/profil/kalendar/google/odspoji", follow_redirects=False)
    assert location(r) == "/profil?ok=Google kalendar je odspojen.#kalendar" and row_of(ivan) is None
    assert cid not in on.calendars and gblock(c.get("/profil").text) == "" and gkal(c.get("/raspored").text) == ""


# ---------- the consent ----------

def test_the_start_sends_googles_parameters_and_keeps_the_flow_in_the_session(on):
    """Google's consent page: the code flow for our client, back to the
    login's own address, the scopes openid, email and the calendar's one,
    a refresh token (offline, consent asked every time), the account picked
    (select_account: one signed in to several picks whose calendar), the
    scopes given before kept, no language forced; a state and a nonce of 43 characters
    kept in the session as the login's g_flow with its kind, whose it is
    and where it comes back to (the profile, with no `next`). A member
    connected already goes back where he started; a guest to the login."""
    ivan = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    q = start(c)
    assert {k: v for k, v in q.items() if k not in ("state", "nonce")} == {
        "response_type": "code", "client_id": CLIENT_ID,
        "redirect_uri": config.PUBLIC_BASE_URL + "/prijava/google/povratak",
        "scope": f"openid email {google.CALENDAR_SCOPE}", "access_type": "offline",
        "prompt": "consent select_account", "include_granted_scopes": "true"}
    assert "hl" not in q and re.fullmatch(r"[A-Za-z0-9_-]{43}", q["state"]) and re.fullmatch(r"[A-Za-z0-9_-]{43}", q["nonce"])
    flow = session_of(c)["g_flow"]
    assert (flow["kind"], flow["user"], flow["state"], flow["nonce"]) == ("kalendar", ivan, q["state"], q["nonce"])
    assert flow["next"] == "/profil" and abs(flow["at"] - time.time()) < 60
    assert start(c)["state"] != q["state"]                              # a new start, a new state
    connect(c, on)
    assert gcal_sync.idle(10)
    r = c.get("/profil/kalendar/google", follow_redirects=False)
    assert location(r) == "/profil#kalendar"
    assert location(c.get("/profil/kalendar/google?next=/raspored", follow_redirects=False)) == "/raspored"
    assert TestClient(app).get("/profil/kalendar/google", follow_redirects=False).headers["location"] == "/login"


def test_connecting_makes_the_calendar_and_writes_his_termini_from_today_on(on):
    """Connected: the card says so; his row holds the Google account (its
    subject, its address: not the one he logs in with) and, after the first
    sync, the calendar the app made (its name the slot's, Zagreb's time);
    in it every termin he has booked from today on, each as gcal.event
    writes it, and none before today, none the trainer cancelled, none of
    another member's, none he dropped."""
    ivan = make_user("ivan@test.local")
    ana = make_user("ana@test.local")
    ahead, later = termin("Snaga i mobilnost", days=2), termin("Večernji krug", days=9)
    past, called_off = termin("Jučerašnji krug", days=-1), termin("Otkazani termin", days=3)
    dropped, hers = termin("Napušteni", days=4), termin("Anin termin", days=5)
    for sid in (ahead, later, past, called_off, dropped):
        booked(ivan, sid)
    booked(ana, hers)
    db.set_session_canceled(called_off, True)
    db.cancel_booking(ivan, dropped)
    c = client_for("ivan@test.local")
    r = connect(c, on)
    assert location(r) == "/profil?ok=Google kalendar je povezan.#kalendar"
    assert gcal_sync.idle(10)
    row = row_of(ivan)
    assert (row.google_sub, row.email, row.broken_at) == (SUB, GMAIL, None) and row.calendar_id
    cal = on.calendars[row.calendar_id]
    assert (cal["summary"], cal["timeZone"]) == ("QMT termini", "Europe/Zagreb") and len(on.calendars) == 1
    assert on.live(row.calendar_id) == {gcal.event_id(s): {**event_of(s)} for s in (ahead, later)}
    assert "Povezano s računom" in gblock(c.get("/profil").text)
    assert on.count("events.insert") == 2


def test_the_answers_kinds_are_kept_apart(on, monkeypatch):
    """The one address answers both consents, the session's flow says which.
    A calendar's consent never signs anyone in: answered with the address
    of another account here, Ivan stays Ivan and his calendar is connected
    to that Google account. A sign-in's answer never connects a calendar,
    though Google's grant carry the calendar's scope and a refresh token."""
    monkeypatch.setenv("SIGNUP_MODE", "invite")
    ivan = make_user("ivan@test.local")
    ana = make_user("ana@test.local")
    c = client_for("ivan@test.local")
    r = connect(c, on, email="ana@test.local", sub="999")
    assert location(r) == "/profil?ok=Google kalendar je povezan.#kalendar"
    assert session_of(c)["user_id"] == ivan and row_of(ivan).email == "ana@test.local" and row_of(ana) is None
    assert db.get_user(ana).google_sub is None and db.get_user(ivan).google_sub is None
    assert gcal_sync.idle(10)
    a = client_for("ana@test.local")
    login = a.get("/prijava/google", follow_redirects=False)
    q = dict(parse_qsl(urlsplit(login.headers["location"]).query))
    assert google.CALENDAR_SCOPE not in q["scope"] and "kind" not in session_of(a)["g_flow"]
    on.answer = {"id_token": id_token(q["nonce"], email="ana@test.local", sub="555"), "scope": GRANTED,
                 "refresh_token": "1//0g-login"}
    r = a.get(f"/prijava/google/povratak?code={CODE}&state={q['state']}", follow_redirects=False)
    assert r.status_code == 303 and session_of(a)["user_id"] == ana and row_of(ana) is None
    assert db.get_user(ana).google_sub == "555" and on.count("token:authorization_code") == 2


def test_every_failed_answer_stores_nothing_and_says_why(on, monkeypatch, capsys):
    """Each failure leaves no row and says its sentence on the card, the log
    its kind alone: the session's user not the one who started it (another
    logged in meanwhile), a state not the session's, a state used twice
    (the replay finds no flow: the sign-in's sentence, on /login), one too
    old, Google's "access_denied" (he said no), another error of Google's,
    the code not traded, a token whose claims fail, the calendar's access
    unticked on Google's page, no refresh token."""
    ivan = make_user("ivan@test.local")
    ana = make_user("ana@test.local")
    c = client_for("ivan@test.local")

    def nothing():
        assert row_of(ivan) is None and row_of(ana) is None

    q = start(c)                                                   # another logs in before Google answers
    c.post("/login", data={"email": "ana@test.local", "password": "lozinka123"})
    assert session_of(c)["user_id"] == ana and session_of(c)["g_flow"]["user"] == ivan
    on.answer = {"id_token": id_token(q["nonce"]), "scope": GRANTED, "refresh_token": "1//0g-a"}
    assert location(back(c, q)) == f"/profil?error={CARD_FAILED}#kalendar"
    nothing()
    c = client_for("ivan@test.local")
    for extra, sentence in (("&error=access_denied", CARD_DENIED), ("&error=server_error", CARD_FAILED)):
        q = start(c)
        assert location(back(c, q, extra)) == f"/profil?error={sentence}#kalendar"
        nothing()
    start(c)                                                       # Google's no with a state not the session's
    r = c.get(f"/prijava/google/povratak?code={CODE}&state={'x' * 43}&error=access_denied", follow_redirects=False)
    assert location(r) == f"/profil?error={CARD_FAILED}#kalendar"
    q = start(c)
    on.answer = {"id_token": id_token(q["nonce"]), "scope": GRANTED, "refresh_token": "1//0g-b"}
    assert location(back(c, q)) == "/profil?ok=Google kalendar je povezan.#kalendar"
    assert gcal_sync.idle(10)
    replay = back(c, q)                                            # used once: no flow left for it
    assert replay.status_code == 303 and location(replay).startswith("/login?error=Prijava Googleom nije uspjela.")
    c.post("/profil/kalendar/google/odspoji")
    nothing()
    q = start(c)
    with monkeypatch.context() as m:                               # Google answers after ten minutes
        m.setattr("qmt.web.app._clock", lambda: time.time() + 11 * 60)
        assert location(back(c, q)) == f"/profil?error={CARD_FAILED}#kalendar"
    nothing()
    on.answer = None
    cases = ((None, None, CARD_FAILED),                                          # Google trades no code
             ({"nonce": "another"}, GRANTED, CARD_FAILED),                       # the claims fail
             ({}, "openid https://www.googleapis.com/auth/userinfo.email", CARD_DENIED),   # unticked
             ({}, GRANTED, CARD_FAILED))                                         # no refresh token
    for n, (claims, scope, sentence) in enumerate(cases):
        q = start(c)
        if claims is not None:
            on.answer = {"id_token": id_token(claims.get("nonce", q["nonce"])), "scope": scope,
                         "refresh_token": None if n == 3 else "1//0g-c"}
        assert location(back(c, q)) == f"/profil?error={sentence}#kalendar", n
        nothing()
    printed = capsys.readouterr().out
    for kind in ("user", "state", "google", "TokenError", "ClaimsError", "scope", "refresh_token"):
        assert f"[google] calendar connection failed: {kind}\n" in printed, kind
    assert "1//0g" not in printed and CODE not in printed


def test_the_refresh_token_is_encrypted_and_only_the_app_reads_it(on, monkeypatch):
    """At rest the refresh token is Fernet's text under a key derived from
    SECRET_KEY: not in its row, not anywhere in the table, read back by the
    app alone; the access token is stored nowhere. Another SECRET_KEY (a
    rotated one) reads none: the connection breaks at its next sync, its
    token deleted, and he connects again."""
    ivan = make_user("ivan@test.local")
    refresh = connected(on, ivan)
    row = row_of(ivan)
    assert row.refresh_sealed and refresh not in row.refresh_sealed and row.refresh_sealed.startswith("gAAAAA")
    with db.engine.connect() as conn:
        dump = " ".join(str(v) for r in conn.execute(sa_text("SELECT * FROM google_calendars")) for v in r)
    assert refresh not in dump and "ya29." not in dump
    assert gcal_sync.unseal(row.refresh_sealed) == refresh and gcal_sync.seal(refresh) != row.refresh_sealed
    assert gcal_sync.unseal("gAAAAAbroken") is None and gcal_sync.unseal(None) is None
    assert gcal_sync.sync(ivan) == "done"
    with db.engine.connect() as conn:
        dump = " ".join(str(v) for r in conn.execute(sa_text("SELECT * FROM google_calendars")) for v in r)
    assert not any(token in dump for token in on.access)
    monkeypatch.setattr(config, "SECRET_KEY", "another-secret-key-after-a-rotation")
    assert gcal_sync.unseal(row.refresh_sealed) is None
    calls = len(on.calls)
    assert gcal_sync.sync(ivan) == "broken" and len(on.calls) == calls
    assert row_of(ivan).broken_at is not None and row_of(ivan).refresh_sealed is None


# ---------- bookings, the trainer's changes, the calendar by hand ----------

def test_a_booking_a_cancellation_and_the_series_are_there_after_the_sync(on):
    """POST /book: the booking's event in his calendar after the sync that
    follows the response; POST /cancel: gone; "Isti termin svaki tjedan"
    (series=1 on the booking, and its own route afterwards): every termin
    of the run there, as his bookings are."""
    ivan = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    connect(c, on)
    assert gcal_sync.idle(10)
    cid = row_of(ivan).calendar_id
    sid = termin("Snaga i mobilnost")
    r = c.post(f"/book/{sid}", follow_redirects=False)
    assert location(r) == f"/raspored?ok=Rezervirano ✓&series={sid}"
    assert gcal_sync.idle(10) and on.live(cid) == {gcal.event_id(sid): event_of(sid)}
    assert location(c.post(f"/cancel/{sid}", follow_redirects=False)) == "/raspored?ok=Rezervacija je otkazana."
    assert gcal_sync.idle(10) and on.live(cid) == {}
    day = config.today() + timedelta(days=2)
    tid = db.add_template("Jutarnji krug", day.weekday(), 18 * 60, 60, None, None)
    db.materialize_week(day - timedelta(days=day.weekday()))
    with db.session_scope() as s:
        first = s.scalar(db.select(TrainingSession.id).where(TrainingSession.template_id == tid))
    assert c.post(f"/book/{first}", data={"series": "1"}, follow_redirects=False).status_code == 303
    assert gcal_sync.idle(10)
    with db.session_scope() as s:
        mine = set(s.scalars(db.select(Booking.session_id).where(Booking.user_id == ivan)))
    assert len(mine) >= 3 and set(on.live(cid)) == {gcal.event_id(s) for s in mine}
    for s in mine - {first}:
        db.cancel_booking(ivan, s)
    gcal_sync.soon([ivan])
    assert gcal_sync.idle(10) and set(on.live(cid)) == {gcal.event_id(first)}
    assert c.post(f"/book/{first}/series", follow_redirects=False).status_code == 303
    assert gcal_sync.idle(10)
    with db.session_scope() as s:
        mine = set(s.scalars(db.select(Booking.session_id).where(Booking.user_id == ivan)))
    assert len(mine) >= 3 and set(on.live(cid)) == {gcal.event_id(s) for s in mine}


def test_the_trainer_cancelling_restoring_or_changing_a_termin_reaches_every_holder(on):
    """The trainer cancels a termin (its roster's "Otkaži"): its event goes
    from the calendar of every connected member who holds it; restored, it
    comes back (Google holds it as deleted: written back, confirmed). A
    termin's time or title changed (no route changes a booked one today: a
    row changed here as one would) reaches each holder's calendar. A
    connected member who does not hold it is not even asked for."""
    ivan, ana, sara = make_user("ivan@test.local"), make_user("ana@test.local"), make_user("sara@test.local")
    make_user("trener@test.local", plans=())
    sid, other = termin("Snaga i mobilnost", days=3), termin("Drugi termin", days=4)
    for uid in (ivan, ana):
        booked(uid, sid)
    booked(sara, other)
    for uid, sub in ((ivan, "1"), (ana, "2"), (sara, "3")):
        connected(on, uid, sub=sub)
        assert gcal_sync.sync(uid) == "done"
    cals = {uid: row_of(uid).calendar_id for uid in (ivan, ana, sara)}
    eid = gcal.event_id(sid)
    t = client_for("trener@test.local")
    mark = len(on.calls)
    assert t.post(f"/admin/session/{sid}/cancel", follow_redirects=False).status_code == 303
    assert gcal_sync.idle(10)
    assert eid not in on.live(cals[ivan]) and eid not in on.live(cals[ana])
    assert gcal.event_id(other) in on.live(cals[sara])
    assert not any(c == cals[sara] for _, c in on.calls[mark:])
    t.post(f"/admin/session/{sid}/cancel", data={"undo": "1"})
    assert gcal_sync.idle(10)
    assert on.live(cals[ivan])[eid] == on.live(cals[ana])[eid] == event_of(sid)
    with db.session_scope() as s:
        row = s.get(TrainingSession, sid)
        row.title, row.starts_at, row.duration_min = "Snaga — pomaknuto", row.starts_at + timedelta(hours=2), 90
    gcal_sync.soon_holders(sid)
    assert gcal_sync.idle(10)
    for uid in (ivan, ana):
        got = on.live(cals[uid])[eid]
        assert got == event_of(sid) and got["summary"] == "Snaga — pomaknuto"
    assert eid not in on.calendars[cals[sara]]["events"]


def test_a_termin_staff_add_him_to_after_it_began_is_there_as_his_own_booking_would_be(on):
    """10.12.2026, the roster's "Dodaj člana" and "Ukloni" (db.add_late,
    gcal_sync.soon_termin): a termin that began earlier today is the sync's,
    by state, its event in after the add; one of three days back, which the
    sync never looks at, has its one event written, as it would be had he
    booked it before it began, and his own booking of two days back (made
    before he connected) stays out of it; "Ukloni" takes each away again.
    Nobody else's calendar is touched."""
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    make_user("coach@test.local", is_trainer=True, plans=())
    with db.session_scope() as s:                        # his plan's cycle holds the week back, whatever the date
        s.scalar(db.select(Membership).where(Membership.user_id == ivan)).next_payment = config.today() + timedelta(days=20)
    own_past = termin("Njegov prošli", days=-2)
    booked(ivan, own_past)
    for uid, sub in ((ivan, "1"), (ana, "2")):
        connected(on, uid, sub=sub)
        assert gcal_sync.sync(uid) == "done"
    cid, hers = row_of(ivan).calendar_id, row_of(ana).calendar_id
    start = datetime.combine(config.today(), datetime.min.time(), tzinfo=config.TZ)
    this_morning = db.add_oneoff_session("Jutros", start + (datetime.now(config.TZ) - start) / 2, 60, None, None)
    days_back = db.add_oneoff_session("Prije tri dana", datetime.combine(
        config.today() - timedelta(days=3), datetime.min.time(), tzinfo=config.TZ) + timedelta(hours=18), 60, None, None)
    t = client_for("coach@test.local")
    mark = len(on.calls)
    for sid in (this_morning, days_back):
        r = t.post(f"/admin/session/{sid}/dodaj", data={"user_id": str(ivan)}, follow_redirects=False)
        assert location(r) == f"/admin/session/{sid}?ok=Dodano u termin: Ivan Test."
    assert gcal_sync.idle(10)
    assert on.live(cid) == {gcal.event_id(this_morning): event_of(this_morning), gcal.event_id(days_back): event_of(days_back)}
    for sid in (this_morning, days_back):
        r = t.post(f"/admin/session/{sid}/ukloni", data={"user_id": str(ivan)}, follow_redirects=False)
        assert location(r) == f"/admin/session/{sid}?ok=Uklonjeno iz termina: Ivan Test."
    assert gcal_sync.idle(10) and on.live(cid) == {}
    assert not any(c == hers for _, c in on.calls[mark:]) and on.live(hers) == {}


def test_an_event_deleted_moved_or_renamed_by_hand_comes_back_and_his_own_stay(on):
    """In Google, by hand: the app's event deleted, moved, renamed, made an
    all-day one: each comes back as the app has it at the next sync. An
    event of his own (another id's shape) is never touched; an event of the
    app's for a termin he no longer holds goes, unless it is before today
    (his past stays)."""
    ivan = make_user("ivan@test.local")
    a, b, c_, d = (termin(n, days=k) for n, k in (("Prvi", 2), ("Drugi", 3), ("Treći", 4), ("Četvrti", 5)))
    for sid in (a, b, c_, d):
        booked(ivan, sid)
    connected(on, ivan)
    assert gcal_sync.sync(ivan) == "done"
    cid = row_of(ivan).calendar_id
    events = on.calendars[cid]["events"]
    events[gcal.event_id(a)]["status"] = "cancelled"
    events[gcal.event_id(b)]["start"] = {"dateTime": "2031-01-01T08:00:00+01:00", "timeZone": "Europe/Zagreb"}
    events[gcal.event_id(c_)]["summary"] = "Preimenovao sam ga"
    events[gcal.event_id(d)]["start"], events[gcal.event_id(d)]["end"] = {"date": "2031-01-01"}, {"date": "2031-01-02"}
    tomorrow = datetime.now(ZG) + timedelta(days=1)
    own = {"id": "abcdefghijklmnopqrstuv0123", "summary": "Moj sastanak", "status": "confirmed",
           "start": {"dateTime": tomorrow.isoformat()}, "end": {"dateTime": (tomorrow + timedelta(hours=1)).isoformat()}}
    gone = termin("Ne drži ga više", days=6)
    past = termin("Prošli", days=-2)
    stale = {**event_of(gone), "status": "confirmed"}
    old = {**event_of(past), "status": "confirmed"}
    events.update({own["id"]: dict(own), stale["id"]: stale, old["id"]: old})
    assert gcal_sync.sync(ivan) == "done"
    live = on.live(cid)
    assert {k: live[k] for k in map(gcal.event_id, (a, b, c_, d))} == {gcal.event_id(s): event_of(s) for s in (a, b, c_, d)}
    assert live[own["id"]] == own and live[old["id"]] == old and stale["id"] not in live
    calls = len(on.calls)
    assert gcal_sync.sync(ivan) == "done"            # all as it should be: the list's three pages, nothing written
    assert [k for k, _ in on.calls[calls:]] == ["token:refresh_token", "events.list", "events.list", "events.list"]


def test_a_calendar_deleted_in_google_is_made_anew(on):
    """He deleted the app's calendar in Google: the next sync makes a new
    one, stores its id and writes his termini into it, once; the old one is
    not made again."""
    ivan = make_user("ivan@test.local")
    sid = termin("Snaga i mobilnost")
    booked(ivan, sid)
    connected(on, ivan)
    assert gcal_sync.sync(ivan) == "done"
    old = row_of(ivan).calendar_id
    del on.calendars[old]
    assert gcal_sync.sync(ivan) == "done"
    new = row_of(ivan).calendar_id
    assert new != old and old not in on.calendars and list(on.calendars) == [new]
    assert on.live(new) == {gcal.event_id(sid): event_of(sid)} and on.count("calendars.insert") == 2


def test_the_making_of_a_calendar_waits_longer_than_any_other_call(on):
    """Google takes longer to make a calendar than to do anything else with
    one (5.6 to 7.5 seconds measured on production on 11.12.2026, when the
    wait was CALENDAR_TIMEOUT's 5 and four members' answer was never read):
    calendars.insert alone is sent with CALENDAR_MAKE_TIMEOUT, four times
    the slowest measured at least; every other call keeps its few seconds.
    A making with no answer is NoAnswer (an Unavailable, so every other
    caller reads it as before); one Google refuses or cannot serve is not:
    it made nothing."""
    ivan = make_user("ivan@test.local")
    booked(ivan, termin("Snaga i mobilnost"))
    refresh = connected(on, ivan)
    assert gcal_sync.sync(ivan) == "done"
    assert on.timeouts["calendars.insert"] == {google.CALENDAR_MAKE_TIMEOUT}
    assert google.CALENDAR_MAKE_TIMEOUT >= 4 * 7.5
    others = set().union(*(waits for kind, waits in on.timeouts.items() if kind != "calendars.insert"))
    assert {"token:refresh_token", "events.list", "events.insert"} <= set(on.timeouts)
    assert max(others) <= google.TIMEOUT < google.CALENDAR_MAKE_TIMEOUT
    access = google.refresh(refresh)
    for failure, kinds, never in ((httpx.ReadTimeout("timed out"), (google.NoAnswer, google.Unavailable), ()),
                                  (httpx.ConnectError("refused"), (google.NoAnswer, google.Unavailable), ()),
                                  (503, (google.Unavailable,), (google.NoAnswer,)),
                                  (403, (google.CalendarError,), (google.Unavailable,))):
        on.fail["calendars.insert"] = failure
        with pytest.raises(google.CalendarError) as caught:
            google.calendar_insert(access, "QMT termini")
        assert all(isinstance(caught.value, kind) for kind in kinds), failure
        assert not any(isinstance(caught.value, kind) for kind in never), failure
    on.fail["events.list"] = httpx.ReadTimeout("timed out")
    with pytest.raises(google.NoAnswer):
        google.events_list(access, row_of(ivan).calendar_id, datetime.now(ZG))


def _makings_clock(monkeypatch) -> list[float]:
    """gcal_sync._make's clock, moved by hand: [seconds]."""
    clock = [1000.0]
    monkeypatch.setattr(gcal_sync, "_now", lambda: clock[0])
    return clock


NOT_MADE = ("its calendar was not made (one may exist in his Google account that the app cannot see), "
            "no new try for 60 minutes: NoAnswer (no answer (ReadTimeout))")


def test_a_making_without_an_answer_is_not_tried_again_at_the_next_pass_and_the_third_breaks_it(on, monkeypatch, capsys):
    """A calendar has no id of the app's own: one made whose answer was
    lost can never be found or deleted by the app, and until 11.12.2026
    every pass asked for another (four members' accounts, for up to two and
    a half days). Now a making that got no answer is not tried again for
    MAKE_GAP_SECONDS: the passes in between ask Google nothing for him and
    print nothing. The MAKE_TRIES-th making without an answer breaks the
    connection as a refused token does (the row broken, the token deleted,
    no call any more, Profil's "Poveži ponovno"); he connects again, Google
    answers, and his calendar is made at once with his termini in it."""
    clock = _makings_clock(monkeypatch)
    ivan = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    sid = termin("Snaga i mobilnost")
    booked(ivan, sid)
    connected(on, ivan)
    on.fail["calendars.insert"] = httpx.ReadTimeout("timed out")
    assert gcal_sync.sync(ivan) == "later" and on.count("calendars.insert") == 1
    assert capsys.readouterr().out == f"[gcal] member {ivan}: {NOT_MADE}\n"
    calls = len(on.calls)
    for _ in range(5):                                              # the hour's other passes
        clock[0] += gcal_sync.PASS_SECONDS
        assert gcal_sync.run_pass() == 1 and gcal_sync.idle(10)
    c.post(f"/cancel/{sid}")                                        # and a write's sync
    c.post(f"/book/{sid}")
    assert gcal_sync.idle(10) and gcal_sync.sync(ivan) == "later"
    assert len(on.calls) == calls and "[gcal]" not in capsys.readouterr().out
    assert row_of(ivan).broken_at is None and row_of(ivan).calendar_id is None
    clock[0] += gcal_sync.PASS_SECONDS                              # the hour is over: the second try
    assert gcal_sync.MAKE_GAP_SECONDS == 6 * gcal_sync.PASS_SECONDS
    assert gcal_sync.sync(ivan) == "later" and on.count("calendars.insert") == 2
    assert gcal_sync.sync(ivan) == "later" and on.count("calendars.insert") == 2
    assert row_of(ivan).broken_at is None
    clock[0] += gcal_sync.MAKE_GAP_SECONDS                          # the third
    assert gcal_sync.MAKE_TRIES == 3 and gcal_sync.sync(ivan) == "broken" and on.count("calendars.insert") == 3
    row = row_of(ivan)
    assert row.broken_at is not None and row.refresh_sealed is None and row.calendar_id is None
    out = capsys.readouterr().out
    assert out.count(NOT_MADE) == 1 and out.count("[gcal]") == 2
    assert (f"[gcal] member {ivan}: broken: the making of its calendar got no answer 3 times (one may exist in his "
            "Google account that the app cannot see): NoAnswer (no answer (ReadTimeout))") in out
    calls = len(on.calls)
    clock[0] += 10 * gcal_sync.MAKE_GAP_SECONDS
    assert gcal_sync.sync(ivan) == "none" and gcal_sync.run_pass() == 0 and gcal_sync.idle(10) and len(on.calls) == calls
    block = gblock(c.get("/profil").text)
    assert "Veza s Google kalendarom je prekinuta. Poveži ga ponovno." in block and "Poveži ponovno" in block
    on.fail.clear()
    assert location(connect(c, on)) == "/profil?ok=Google kalendar je povezan.#kalendar"
    assert gcal_sync.idle(10)
    row = row_of(ivan)
    assert row.broken_at is None and row.calendar_id in on.calendars and on.count("calendars.insert") == 4
    assert on.live(row.calendar_id) == {gcal.event_id(sid): event_of(sid)} and gcal_sync._MAKES == {}


def test_a_making_google_refuses_is_waited_out_and_never_breaks_and_connecting_again_tries_at_once(on, monkeypatch, capsys):
    """A making Google answers with a refusal (its 403 to a member it has
    made too many calendars for, a 5xx) made nothing: it is held back for
    MAKE_GAP_SECONDS like any, but never counted, so the connection is not
    broken however often; once Google makes it, the count is forgotten. A
    calendar he deleted in Google whose new one is not made is held back
    the same way (its sync reads the old one's absence, and asks for no new
    one), and says it was made anew only once it is. A making held back is
    forgotten when he connects again himself (after "Odspoji"; a connection
    that works offers no second consent): the next sync tries at once."""
    clock = _makings_clock(monkeypatch)
    ivan = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    sid = termin("Snaga i mobilnost")
    booked(ivan, sid)
    connected(on, ivan)
    for tries, failure in enumerate((403, 403, 503, 403, 429, 403), start=1):       # more than MAKE_TRIES
        on.fail["calendars.insert"] = failure
        assert gcal_sync.sync(ivan) == "later" and on.count("calendars.insert") == tries
        assert gcal_sync.sync(ivan) == "later" and on.count("calendars.insert") == tries
        assert row_of(ivan).broken_at is None and row_of(ivan).refresh_sealed
        clock[0] += gcal_sync.MAKE_GAP_SECONDS
    out = capsys.readouterr().out
    assert out.count("its calendar was not made, no new try for 60 minutes: CalendarError (the calendar API answered 403)") == 4
    assert "cannot see" not in out and "broken" not in out
    on.fail.clear()
    assert gcal_sync.sync(ivan) == "done" and gcal_sync._MAKES == {}
    first = row_of(ivan).calendar_id
    assert on.live(first) == {gcal.event_id(sid): event_of(sid)}
    del on.calendars[first]                                         # he deletes it in Google; the new one is not made
    on.fail["calendars.insert"] = httpx.ReadTimeout("timed out")
    made = on.count("calendars.insert")
    assert gcal_sync.sync(ivan) == "later" and on.count("calendars.insert") == made + 1
    assert gcal_sync.sync(ivan) == "later" and on.count("calendars.insert") == made + 1
    assert row_of(ivan).calendar_id == first and "a new one made" not in capsys.readouterr().out
    on.fail.clear()
    assert gcal_sync.sync(ivan) == "later" and on.count("calendars.insert") == made + 1     # Google is back, the hour is not over
    clock[0] += gcal_sync.MAKE_GAP_SECONDS
    assert gcal_sync.sync(ivan) == "done" and on.count("calendars.insert") == made + 2
    second = row_of(ivan).calendar_id
    assert second != first and on.live(second) == {gcal.event_id(sid): event_of(sid)}
    assert f"[gcal] member {ivan}: its calendar was gone: a new one made" in capsys.readouterr().out
    c.post("/profil/kalendar/google/odspoji")                       # a making held back, then he connects again himself
    assert row_of(ivan) is None
    connected(on, ivan)
    on.fail["calendars.insert"] = httpx.ReadTimeout("timed out")
    made = on.count("calendars.insert")
    assert gcal_sync.sync(ivan) == "later" and gcal_sync.sync(ivan) == "later" and on.count("calendars.insert") == made + 1
    on.fail.clear()
    c.post("/profil/kalendar/google/odspoji")
    assert row_of(ivan) is None and gcal_sync._MAKES != {}
    assert location(connect(c, on)) == "/profil?ok=Google kalendar je povezan.#kalendar"
    assert gcal_sync.idle(10) and on.count("calendars.insert") == made + 2
    assert row_of(ivan).calendar_id in on.calendars and gcal_sync._MAKES == {}


def test_invalid_grant_breaks_the_connection_until_he_connects_again(on):
    """He took the access away in his Google account: the next sync meets
    invalid_grant, marks the row broken and deletes its token; no sync, no
    pass calls Google for him any more; Profil says so with "Poveži
    ponovno", and so does the raspored's card, back, with no ✕. Connected again with
    the same Google account, the row works, its calendar kept, and what he
    booked meanwhile is there."""
    ivan = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    connect(c, on)
    assert gcal_sync.idle(10)
    cid = row_of(ivan).calendar_id
    for grant in on.grants.values():
        grant["revoked"] = True
    sid = termin("Snaga i mobilnost")
    c.post(f"/book/{sid}")
    assert gcal_sync.idle(10)
    row = row_of(ivan)
    assert row.broken_at is not None and row.refresh_sealed is None and row.calendar_id == cid
    calls = len(on.calls)
    gcal_sync.soon([ivan])
    assert gcal_sync.run_pass() == 0 and gcal_sync.sync(ivan) == "none" and gcal_sync.idle(10)
    c.post(f"/cancel/{sid}")
    c.post(f"/book/{sid}")
    assert gcal_sync.idle(10) and len(on.calls) == calls
    block = gblock(c.get("/profil").text)
    assert "Veza s Google kalendarom je prekinuta. Poveži ga ponovno." in block
    assert '<a class="btn btn-sm" href="/profil/kalendar/google?next=/profil"><span class="t">Poveži ponovno</span></a>' in block
    assert "Odspoji" not in block and "Povezano" not in block
    broken = gkal(c.get("/raspored").text)
    assert GKAL_BROKEN in broken and f'{GKAL_GO}<span class="t">Poveži ponovno</span></a>' in broken
    assert 'class="gk-x"' not in broken
    assert location(connect(c, on)) == "/profil?ok=Google kalendar je povezan.#kalendar"
    assert gcal_sync.idle(10)
    row = row_of(ivan)
    assert row.broken_at is None and row.refresh_sealed and row.calendar_id == cid
    assert on.live(cid) == {gcal.event_id(sid): event_of(sid)}
    assert 'id="gkal"' not in c.get("/raspored").text


def test_google_failing_or_hanging_changes_nothing_of_a_booking(on):
    """Google refusing every connection: a booking answers as without
    Google, at once, and is in; its sync is left for the next pass (the row
    neither broken nor changed). Google hanging: a booking and a
    cancellation answer at once, as without it; once Google answers, the
    calendar holds what the database does."""
    ivan = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    connected(on, ivan)
    assert gcal_sync.sync(ivan) == "done"
    cid = row_of(ivan).calendar_id
    on.fail["*"] = httpx.ConnectError("refused")
    first = termin("Snaga i mobilnost", days=2)
    r = c.post(f"/book/{first}", follow_redirects=False)
    assert location(r) == f"/raspored?ok=Rezervirano ✓&series={first}" and db.user_booking_ids(ivan, [first])
    assert gcal_sync.idle(10) and gcal_sync.sync(ivan) == "later"
    assert row_of(ivan).broken_at is None and on.live(cid) == {}
    on.fail.clear()
    on.hang = threading.Event()
    second = termin("Večernji krug", days=3)
    began = time.monotonic()
    r = c.post(f"/book/{second}", follow_redirects=False)
    assert location(r) == f"/raspored?ok=Rezervirano ✓&series={second}"
    r = c.post(f"/cancel/{first}", follow_redirects=False)
    assert location(r) == "/raspored?ok=Rezervacija je otkazana." and time.monotonic() - began < 3
    assert not gcal_sync.idle(0.3)                                  # its sync waits on Google
    on.hang.set()
    assert gcal_sync.idle(20) and on.live(cid) == {gcal.event_id(second): event_of(second)}


def test_two_syncs_at_once_take_turns_and_write_each_termin_once(on):
    """Two syncs of one member at once: they take turns (never two of his
    calls under way together), both done, each termin one event, the
    second inserting nothing. Asked for ten times while one runs: one more
    sync after it, not ten."""
    ivan = make_user("ivan@test.local")
    sids = [termin(f"Termin {n}", days=n + 1) for n in range(3)]
    for sid in sids:
        booked(ivan, sid)
    connected(on, ivan)
    on.page, on.slow = 100, 0.03                                    # one list call a sync
    done: list[str] = []
    threads = [threading.Thread(target=lambda: done.append(gcal_sync.sync(ivan))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    cid = row_of(ivan).calendar_id
    assert done == ["done", "done"] and on.most_inside == 1
    assert set(on.live(cid)) == {gcal.event_id(s) for s in sids} and on.count("events.insert") == 3
    assert on.count("calendars.insert") == 1
    on.slow = 0
    on.hang = threading.Event()
    lists = on.count("events.list")
    gcal_sync.soon([ivan])
    deadline = time.monotonic() + 10
    while on.waiting < 1 and time.monotonic() < deadline:
        time.sleep(0.01)
    for _ in range(9):
        gcal_sync.soon([ivan])
    on.hang.set()
    assert gcal_sync.idle(20)
    assert on.count("token:refresh_token") - 2 == 2 and on.count("events.list") - lists == 2


def test_the_pass_syncs_every_working_connection_and_runs_every_ten_minutes(on, monkeypatch):
    """run_pass: every member whose connection works, from the pool (a
    broken one and a member with none not); the app's loop runs it every
    PASS_SECONDS (10 minutes) while the connection is on, and starts no loop
    while it is off."""
    ivan, ana, sara = make_user("ivan@test.local"), make_user("ana@test.local"), make_user("sara@test.local")
    sid = termin("Snaga i mobilnost")
    booked(ivan, sid)
    connected(on, ivan, sub="1")
    refresh = connected(on, ana, sub="2")
    db.break_google_calendar(ana, row_of(ana).refresh_sealed)
    assert refresh and sara
    assert gcal_sync.run_pass() == 1 and gcal_sync.idle(10)
    assert on.count("token:refresh_token") == 1 and on.live(row_of(ivan).calendar_id) == {gcal.event_id(sid): event_of(sid)}
    assert gcal_sync.PASS_SECONDS == 600
    ran: list[float] = []
    monkeypatch.setattr(gcal_sync, "run_pass", lambda: ran.append(time.monotonic()) or 0)
    monkeypatch.setattr(gcal_sync, "FIRST_PASS_SECONDS", 0)
    monkeypatch.setattr(gcal_sync, "PASS_SECONDS", 0.05)
    with TestClient(app):
        deadline = time.monotonic() + 5
        while len(ran) < 3 and time.monotonic() < deadline:
            time.sleep(0.02)
    assert len(ran) >= 3
    monkeypatch.setenv("GOOGLE_CALENDAR", "")
    ran.clear()
    with TestClient(app):
        time.sleep(0.4)
    assert ran == []


# ---------- disconnecting, an account deleted, staff acting ----------

def test_disconnecting_and_each_of_its_steps_failing_alone(on, monkeypatch):
    """"Odspoji": the app's calendar deleted at Google, his access revoked,
    the row deleted. Each step failing alone leaves the others done: the
    calendar's deletion refused (revoked, the row gone), the revocation
    refused (the calendar gone, the row gone), no access token (nothing
    deleted, revoked, the row gone), the row's deletion failing (the
    answer an error page, Google's part done: the row left breaks at its
    next sync and calls Google no more)."""
    ivan = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    booked(ivan, termin("Snaga i mobilnost"))

    def fresh() -> tuple[str, str]:
        refresh = connected(on, ivan)
        assert gcal_sync.sync(ivan) == "done"
        return refresh, row_of(ivan).calendar_id

    refresh, cid = fresh()
    r = c.post("/profil/kalendar/google/odspoji", follow_redirects=False)
    assert location(r) == "/profil?ok=Google kalendar je odspojen.#kalendar"
    assert row_of(ivan) is None and cid not in on.calendars and on.grants[refresh]["revoked"]
    for failing, calendar_gone, revoked in (("calendars.delete", False, True), ("revoke", True, False),
                                            ("token:refresh_token", False, True)):
        refresh, cid = fresh()
        on.fail[failing] = 503 if failing != "revoke" else httpx.ReadTimeout("timed out")
        r = c.post("/profil/kalendar/google/odspoji", follow_redirects=False)
        on.fail.clear()
        assert location(r) == "/profil?ok=Google kalendar je odspojen.#kalendar", failing
        assert row_of(ivan) is None, failing
        assert (cid not in on.calendars, on.grants[refresh]["revoked"]) == (calendar_gone, revoked), failing
    refresh, cid = fresh()
    real = db.drop_google_calendar

    def refused(user_id):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(db, "drop_google_calendar", refused)
    r = client_for("ivan@test.local", raise_errors=False).post("/profil/kalendar/google/odspoji", follow_redirects=False)
    monkeypatch.setattr(db, "drop_google_calendar", real)
    assert r.status_code == 500 and cid not in on.calendars and on.grants[refresh]["revoked"]
    assert row_of(ivan) is not None and gcal_sync.sync(ivan) == "broken"
    calls = len(on.calls)
    assert gcal_sync.sync(ivan) == "none" and len(on.calls) == calls


def test_an_account_deleted_takes_its_connection_away_at_google(on):
    """Staff delete a connected member (Korisnici): his row goes with the
    account, and after the answer the app's calendar is deleted at Google
    and his access revoked. A deletion refused calls nothing."""
    owner = make_user("trener@test.local", plans=())
    ivan = make_user("ivan@test.local")
    booked(ivan, termin("Snaga i mobilnost"))
    refresh = connected(on, ivan)
    assert gcal_sync.sync(ivan) == "done"
    cid = row_of(ivan).calendar_id
    t = client_for("trener@test.local")
    calls = len(on.calls)
    r = t.post(f"/korisnici/{owner}/obrisi", data={"potvrda": "OBRIŠI"}, follow_redirects=False)
    assert "error=" in r.headers["location"] and gcal_sync.idle(10) and len(on.calls) == calls
    r = t.post(f"/korisnici/{ivan}/obrisi", data={"potvrda": "OBRIŠI"}, follow_redirects=False)
    assert "ok=" in r.headers["location"] and db.get_user(ivan) is None and row_of(ivan) is None
    assert gcal_sync.idle(10) and cid not in on.calendars and on.grants[refresh]["revoked"]


def test_staff_acting_as_a_member_see_no_block_and_change_nothing(on):
    """While staff act as a member: no Google card on his profile (his
    connection neither) nor on his raspored (connected, broken or not
    connected: the consent is his), the start (from either page) and
    "Odspoji" refused with the card's sentence, his connection untouched; a
    consent the trainer started for his own calendar and answered while
    acting stores nothing for either."""
    trainer = make_user("trener@test.local", plans=())
    ivan = make_user("ivan@test.local")
    booked(ivan, termin("Snaga i mobilnost"))
    connected(on, ivan)
    t = client_for("trener@test.local")
    q = start(t)
    assert t.post(f"/kao/{ivan}", follow_redirects=False).status_code == 303
    page = t.get("/profil").text
    assert card(page) == "" and "/profil/kalendar/google" not in page and GMAIL not in page
    for path in ("/profil/kalendar/google", "/profil/kalendar/google?next=/raspored"):
        r = t.get(path + ("&" if "?" in path else "?") + f"kao={ivan}", follow_redirects=False)
        assert location(r) == "/profil?error=Kalendar član uključuje sam.", path
    r = t.post(f"/profil/kalendar/google/odspoji?kao={ivan}", follow_redirects=False)
    assert location(r) == "/profil?error=Kalendar član uključuje sam."
    on.answer = {"id_token": id_token(q["nonce"]), "scope": GRANTED, "refresh_token": "1//0g-z"}
    assert location(back(t, q)) == f"/profil?error={CARD_FAILED}#kalendar"
    assert row_of(ivan).email == GMAIL and row_of(trainer) is None
    for state in ("on", "broken", "off"):                           # still in his view: his card's three states
        if state == "broken":
            db.break_google_calendar(ivan, row_of(ivan).refresh_sealed)
        if state == "off":
            db.drop_google_calendar(ivan)
        for view in ("/raspored", "/raspored?view=week"):
            page = t.get(view).text
            assert 'class="kao-bar"' in page and 'id="gkal"' not in page and "/profil/kalendar/google" not in page, \
                (state, view)
        assert card(t.get("/profil").text) == "", state


def test_no_line_printed_names_a_token(on, capsys):
    """Connected, booked, broken by Google, connected again, a revocation
    failing at "Odspoji", an account deleted: no line the app printed names
    a refresh token, an access token, the code, the client's secret or a
    stored token's text; the log says what happened and whose."""
    make_user("trener@test.local", plans=())
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    c = client_for("ivan@test.local")
    sealed = []
    connect(c, on)
    assert gcal_sync.idle(10)
    sealed.append(row_of(ivan).refresh_sealed)
    sid = termin("Snaga i mobilnost")
    c.post(f"/book/{sid}")
    assert gcal_sync.idle(10)
    for grant in on.grants.values():
        grant["revoked"] = True
    assert gcal_sync.sync(ivan) == "broken"
    connect(c, on)
    assert gcal_sync.idle(10)
    sealed.append(row_of(ivan).refresh_sealed)
    on.fail["revoke"] = 503
    c.post("/profil/kalendar/google/odspoji")
    on.fail.clear()
    connected(on, ana, sub="2")
    sealed.append(row_of(ana).refresh_sealed)
    on.fail["events.list"] = httpx.ConnectError("x")
    assert gcal_sync.sync(ana) == "later"
    on.fail.clear()
    client_for("trener@test.local").post(f"/korisnici/{ana}/obrisi", data={"potvrda": "OBRIŠI"})
    assert gcal_sync.idle(10)
    printed = capsys.readouterr()
    text = printed.out + printed.err
    secrets_ = [*on.grants, *on.access, CODE, SECRET, *sealed]
    assert len(secrets_) > 6 and not [s for s in secrets_ if s in text]
    assert "[gcal] member" in text and "AccessRevoked" in text


# ---------- what members read ----------

def test_the_privacy_notice_says_what_the_connection_does():
    """/privatnost: after the fonts' line and before the transfers', one
    paragraph: what the app does with Google Calendar, each sentence as the
    brief of 8.12.2026 gave it, then the sign-in with Google's. The calendar
    link's sentence went with the link the same day: nothing of a secret
    link, of turning a calendar on or of a new link."""
    said = ("Ako povežeš Google kalendar, aplikacija u tvom Google računu stvara vlastiti kalendar i u njega upisuje "
            "tvoje rezervirane termine (naziv, vrijeme i adresu dvorane). Tvoje druge kalendare i događaje ne čita i "
            "ne mijenja. Čuvamo samo ono što je za to potrebno: šifrirani ključ za taj pristup, adresu i oznaku tog "
            "Google računa te oznaku kalendara koji smo stvorili; ne dijelimo ih ni s kim i ne koristimo ih ni za što "
            "drugo. Vezu prekidaš u profilu („Odspoji“) ili u postavkama svog Google računa; ključ tada brišemo.")
    text = copy.SLOTS["pravno.privatnost.text"].default
    line = next(line for line in text.splitlines() if said in line)
    assert line.startswith(said + " Ako se prijaviš Google računom,")
    assert line.endswith("tvoju Google lozinku nikad ne vidimo.")
    assert text.index("Stranica učitava fontove") < text.index(line) < text.index("Neki od tih pružatelja")
    for gone in ("Ako u profilu uključiš kalendar", "tajne poveznice", "kalendarska usluga", "zamijeniti novom",
                 "poveznicu u profilu"):
        assert gone not in text, gone
    page = unescape(TestClient(app).get("/privatnost").text)
    assert said in page and "tajne poveznice" not in page


def test_the_raspored_card_in_each_state_and_for_each_reader(on, monkeypatch):
    """#gkal on a member's own raspored, the month and the week alike. Not
    connected: directly under "Tvoj sljedeći termin" (nothing seen between
    them: the script before the card that reads this device's choice), its
    caption, its sentence, "Poveži Google kalendar" a grey .act to the
    consent and back here (no filled button: the page's is booking's), its
    ✕ (shown by that script's word) and what stores its choice; with no
    termin ahead, in the next termin's place, first under the head (before
    the questionnaire's card and the calendar). Connected: none. Broken:
    the sentence, "Poveži ponovno", no ✕ and nothing that reads the
    device's choice: shown whatever it hid. The connection off: none.
    Never a guest's (no raspored), never staff's in either view, never
    while staff act as a member."""
    ivan, sara = make_user("ivan@test.local"), make_user("sara@test.local")
    make_user("trener@test.local", plans=())
    booked(ivan, termin("Snaga i mobilnost", days=2))
    c, s = client_for("ivan@test.local"), client_for("sara@test.local")
    for view in ("/raspored", "/raspored?view=month", "/raspored?view=week"):
        page = c.get(view).text
        mine = gkal(page)
        after = page.split('<section class="card next-termin"', 1)[1].split("</section>", 1)[1].lstrip()
        script, _, rest = after.partition("</script>")
        assert script.startswith("<script>") and GKAL_READ in script, view                 # before the card is parsed
        assert rest.lstrip().startswith('<section class="card gkal" id="gkal"'), view       # directly under it
        assert '<div class="sec-kicker" id="gkalKicker"><span class="t">Google kalendar</span></div>' in mine, view
        assert f'<p class="hint gk-say"><span class="t">{GKAL_LEAD}</span></p>' in mine
        assert f'{GKAL_GO}<span class="t">Poveži Google kalendar</span></a>' in mine and GKAL_X in mine
        assert "btn" not in mine and GKAL_STORE in page                  # a grey pill: no filled button on the card
        page = s.get(view).text                                          # no termin ahead: in its place
        head = page.split('<div class="week-head">', 1)[1]
        assert 'class="card next-termin"' not in page and GKAL_LEAD in gkal(page), view
        assert head.index('id="gkal"') < head.index('class="card up-ask"') < head.index('class="span-nav')
    connected(on, ivan)
    for view in ("/raspored", "/raspored?view=week"):
        assert 'id="gkal"' not in c.get(view).text, view                # connected: his calendar is the proof
    db.break_google_calendar(ivan, row_of(ivan).refresh_sealed)
    for view in ("/raspored", "/raspored?view=week"):
        page = c.get(view).text
        broken = gkal(page)
        assert f'<p class="gk-say cl-off"><span class="t">{GKAL_BROKEN}</span></p>' in broken, view
        assert f'{GKAL_GO}<span class="t">Poveži ponovno</span></a>' in broken
        assert "gk-x" not in broken and GKAL_READ not in page           # no ✕, nothing reads what this device hid
    monkeypatch.setenv("GOOGLE_CALENDAR", "")
    assert 'id="gkal"' not in c.get("/raspored").text and 'id="gkal"' not in s.get("/raspored?view=week").text
    monkeypatch.setenv("GOOGLE_CALENDAR", "on")
    guest = TestClient(app)
    assert guest.get("/raspored", follow_redirects=False).status_code == 303
    assert 'id="gkal"' not in guest.get("/raspored").text               # the login's page
    t = client_for("trener@test.local")
    for staff_view in ("member", "admin"):
        assert t.post("/pogled", data={"view": staff_view}, follow_redirects=False).status_code == 303
        for view in ("/raspored", "/raspored?view=week"):
            page = t.get(view).text
            assert 'id="gkal"' not in page and "/profil/kalendar/google" not in page, (staff_view, view)
    assert t.post(f"/kao/{sara}", follow_redirects=False).status_code == 303
    for view in ("/raspored", "/raspored?view=week"):
        page = t.get(view).text
        assert 'class="kao-bar"' in page and 'id="gkal"' not in page, view


def test_the_profile_card_in_each_state_and_none_when_not_offered(on, monkeypatch):
    """The card "Kalendar" is the Google block alone: its caption, no h3, no
    second block, no hairline, nothing of the link. Not connected, its lead
    and the card's one filled button, "Poveži Google kalendar", to the
    consent and back here; connected, the account and the quiet "Odspoji"
    (the owner's "desync option"), asking first in its own words; broken,
    the sentence and "Poveži ponovno" (filled, back here). Not offered and
    no row (the testers' list leaves him out; the switch off): no card."""
    ivan = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    flat = " ".join(unescape(card(c.get("/profil").text)).split())
    assert '<h2 id="kalTitle"><span class="t">Kalendar</span></h2>' in flat
    assert "<h3" not in flat and "kal-other" not in flat and "Drugi kalendari" not in flat
    assert ("Poveži svoj Google račun i svaki rezervirani termin upisuje se u tvoj Google kalendar odmah, a otkazani "
            "nestaje. Aplikacija radi samo sa svojim kalendarom i ne vidi tvoje druge događaje.") in flat
    assert ('<a class="btn btn-sm" href="/profil/kalendar/google?next=/profil"><span class="t">Poveži Google '
            'kalendar</span></a>') in flat and flat.count('class="btn btn-sm"') == 1
    for gone in ('action="/profil/kalendar"', "/profil/kalendar/novi", "/profil/kalendar/iskljuci", "webcal", ".ics",
                 "kalCopy", "Kopiraj link", "Uključi kalendar", "Novi link", "iPhone"):
        assert gone not in flat, gone
    connect(c, on)
    assert gcal_sync.idle(10)
    flat = " ".join(unescape(card(c.get("/profil").text)).split())
    assert f'<p class="kal-g-on"><span class="t">Povezano s računom</span> <span class="kal-mail">{GMAIL}</span>.</p>' in flat
    assert ('action="/profil/kalendar/google/odspoji" data-confirm-title="Odspojiti Google kalendar?" '
            'data-confirm="Kalendar s tvojim terminima uklanja se iz tvog Google kalendara." '
            'data-confirm-cta="Odspoji"') in flat
    assert '<button type="submit" class="act act-quiet"><span class="t">Odspoji</span></button>' in flat
    assert "Poveži" not in flat and 'class="btn' not in flat
    db.break_google_calendar(ivan, row_of(ivan).refresh_sealed)
    flat = " ".join(unescape(card(c.get("/profil").text)).split())
    assert ('<p class="kal-g-broken"><span class="t">Veza s Google kalendarom je prekinuta. Poveži ga ponovno.'
            '</span></p>') in flat
    assert '<a class="btn btn-sm" href="/profil/kalendar/google?next=/profil"><span class="t">Poveži ponovno</span></a>' in flat
    assert "Odspoji" not in flat and "Povezano" not in flat
    db.drop_google_calendar(ivan)
    monkeypatch.setenv("GOOGLE_CALENDAR", "test")                       # the list leaves him out
    page = c.get("/profil").text
    assert 'id="kalendar"' not in page and "/profil/kalendar/google" not in page
    monkeypatch.setenv("GOOGLE_CALENDAR", "")
    assert 'id="kalendar"' not in c.get("/profil").text


def test_the_start_keeps_where_he_started_the_raspored_or_the_profile(on):
    """`next` says where the consent comes back to: /raspored and /profil as
    they are, anything else the profile: none, an empty one, another site's
    address, one with no scheme ("//host"), a path with a scheme, a
    backslash, another page of the app, the raspored with a query or a
    slash after it, another case."""
    make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    cases = {"/raspored": "/raspored", "/profil": "/profil", None: "/profil", "": "/profil",
             "https://evil.example/raspored": "/profil", "//evil.example/raspored": "/profil",
             "/\\evil.example/raspored": "/profil", "javascript:alert(1)": "/profil", "http:/raspored": "/profil",
             "/karton": "/profil", "/raspored?view=week": "/profil", "/raspored/": "/profil", "/Raspored": "/profil",
             " /raspored": "/profil"}
    for given, kept in cases.items():
        r = c.get("/profil/kalendar/google", params={} if given is None else {"next": given}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith(google.AUTH_ENDPOINT + "?"), given
        assert session_of(c)["g_flow"]["next"] == kept, given


def test_the_answer_lands_where_he_started_with_its_flash(on):
    """Started on the raspored, every failure comes back to it with its
    sentence, the card still there (he said no; he unticked the calendar's
    access; another error of Google's; a state not the session's; no
    refresh token; another account logged in meanwhile), and connected, to
    it with its own ok flash, "Google kalendar je povezan.", and no card.
    Started on the profile, back at its card, both ways."""
    ivan = make_user("ivan@test.local")
    make_user("ana@test.local")
    booked(ivan, termin("Snaga i mobilnost"))
    c = client_for("ivan@test.local")

    def from_raspored(client) -> dict[str, str]:
        r = client.get("/profil/kalendar/google?next=/raspored", follow_redirects=False)
        return dict(parse_qsl(urlsplit(r.headers["location"]).query))

    def answered(client, q, scope=GRANTED, refresh="1//0g-r") -> str:
        on.answer = {"id_token": id_token(q["nonce"]), "scope": scope, "refresh_token": refresh}
        return location(back(client, q))

    q = from_raspored(c)
    assert location(back(c, q, "&error=access_denied")) == f"/raspored?error={CARD_DENIED}"
    q = from_raspored(c)
    assert location(back(c, q, "&error=server_error")) == f"/raspored?error={CARD_FAILED}"
    from_raspored(c)
    r = c.get(f"/prijava/google/povratak?code={CODE}&state={'x' * 43}", follow_redirects=False)
    assert location(r) == f"/raspored?error={CARD_FAILED}"
    q = from_raspored(c)
    assert answered(c, q, scope="openid https://www.googleapis.com/auth/userinfo.email") == f"/raspored?error={CARD_DENIED}"
    q = from_raspored(c)
    assert answered(c, q, refresh=None) == f"/raspored?error={CARD_FAILED}"
    q = from_raspored(c)
    c.post("/login", data={"email": "ana@test.local", "password": "lozinka123"})
    assert answered(c, q) == f"/raspored?error={CARD_FAILED}"
    assert row_of(ivan) is None
    c = client_for("ivan@test.local")
    page = c.get("/raspored", params={"error": CARD_FAILED}).text
    alert = page.split('<div class="alert" role="alert">', 1)[1].split("</div>", 1)[0]
    assert CARD_FAILED in unescape(alert) and GKAL_LEAD in gkal(page)
    q = from_raspored(c)
    on.answer = {"id_token": id_token(q["nonce"]), "scope": GRANTED, "refresh_token": "1//0g-ok"}
    r = back(c, q)
    assert location(r) == "/raspored?ok=Google kalendar je povezan."
    assert gcal_sync.idle(10) and row_of(ivan).calendar_id
    page = c.get(r.headers["location"]).text
    ok = page.split('<div class="alert ok" role="status">', 1)[1].split("</div>", 1)[0]
    assert "Google kalendar je povezan." in ok and 'id="gkal"' not in page
    assert location(c.post("/profil/kalendar/google/odspoji", follow_redirects=False)) == \
        "/profil?ok=Google kalendar je odspojen.#kalendar"
    for asked in ("/profil/kalendar/google", "/profil/kalendar/google?next=/profil"):
        r = c.get(asked, follow_redirects=False)
        q = dict(parse_qsl(urlsplit(r.headers["location"]).query))
        assert location(back(c, q, "&error=access_denied")) == f"/profil?error={CARD_DENIED}#kalendar", asked
    q = start(c)
    assert answered(c, q, refresh="1//0g-p") == "/profil?ok=Google kalendar je povezan.#kalendar"
    assert gcal_sync.idle(10)


def test_the_links_routes_are_gone_and_nothing_reads_its_token():
    """The calendar link went on 8.12.2026: a link's address (GET and HEAD)
    and the profile's three writes are a 404, a member's and a guest's
    alike; db.py has none of the link's functions, kalendar.py is gone and
    no file of the app imports it, and the acting guard lets no such
    address be. The account's token is gone too: the model's line since
    10.12.2026, the database's column one release later (11.12.2026,
    migration f74b0a3dc5e6: a rollback of the release between still found
    it), so no file of the app names it and the table has no such column."""
    from qmt.web import app as web

    make_user("ivan@test.local")
    c, guest = client_for("ivan@test.local"), TestClient(app)
    for who in (c, guest):
        assert who.get("/kalendar/" + "A" * 43 + ".ics").status_code == 404
        assert who.head("/kalendar/" + "A" * 43 + ".ics").status_code == 404
        for path in ("/profil/kalendar", "/profil/kalendar/novi", "/profil/kalendar/iskljuci"):
            assert who.post(path, follow_redirects=False).status_code == 404, path
    assert not hasattr(User, "calendar_token") and "calendar_token" not in User.__table__.columns
    assert "calendar_token" not in {col["name"] for col in sa_inspect(db.engine).get_columns("users")}
    for name in ("calendar_on", "calendar_renew", "calendar_off", "calendar_feed", "CALENDAR_TOKEN_BYTES"):
        assert not hasattr(db, name), name
    assert not (ROOT / "src" / "qmt" / "kalendar.py").exists()
    assert not [p for p in web._ACTING_FREE if "kalendar" in p] and web._page_kind("/kalendar/x.ics") is None
    for path in sorted((ROOT / "src").rglob("*")):
        if path.suffix == ".py":
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    assert not (node.module or "").endswith("kalendar"), path
                    assert "kalendar" not in [a.name for a in node.names], path
                elif isinstance(node, ast.Import):
                    assert not [a.name for a in node.names if a.name.endswith("kalendar")], path
                assert not (isinstance(node, ast.Attribute) and node.attr == "calendar_token"), path
                assert not (isinstance(node, ast.Name) and node.id == "calendar_token"), path
                assert not (isinstance(node, ast.keyword) and node.arg == "calendar_token"), path
                assert not (isinstance(node, ast.Constant) and node.value == "calendar_token"), path
        elif path.suffix in (".html", ".css", ".js"):
            assert "calendar_token" not in path.read_text(encoding="utf-8"), path


# ---------- the migration ----------

def _migration(file: str):
    path = ROOT / "alembic" / "versions" / file
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(step) -> None:
    with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        step()


def test_the_migration_makes_the_table_and_takes_it_away():
    """e63a9f2cb4d5 after d52f8e1ba3c4, run on qmt_test as before it: the
    table as the model has it, one row a member (unique), gone with the
    account; downgrade drops it, the accounts staying; upgraded again."""
    from alembic.autogenerate import compare_metadata

    mig = _migration("e63a9f2cb4d5_google_calendars.py")
    assert (mig.revision, mig.down_revision) == ("e63a9f2cb4d5", "d52f8e1ba3c4")
    ivan = make_user("ivan@test.local")
    with db.engine.begin() as conn:
        conn.execute(sa_text("DROP TABLE google_calendars"))
    _run(mig.upgrade)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if "google_calendars" in repr(d)] == []
    cols = {c["name"]: c for c in sa_inspect(db.engine).get_columns("google_calendars")}
    assert {n: c["nullable"] for n, c in cols.items()} == {
        "id": False, "user_id": False, "google_sub": False, "email": False, "refresh_sealed": True,
        "calendar_id": True, "connected_at": False, "broken_at": True}
    gcal_sync.connect(ivan, SUB, GMAIL, "1//0g-m")
    with pytest.raises(Exception):
        with db.engine.begin() as conn:
            conn.execute(sa_text("INSERT INTO google_calendars (user_id, google_sub, email) VALUES (:u, 'x', 'y')"),
                         {"u": ivan})
    with db.engine.begin() as conn:
        conn.execute(sa_text("DELETE FROM users WHERE id = :u"), {"u": ivan})
        assert conn.execute(sa_text("SELECT count(*) FROM google_calendars")).scalar() == 0
    make_user("ana@test.local")
    _run(mig.downgrade)
    assert "google_calendars" not in sa_inspect(db.engine).get_table_names()
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT count(*) FROM users")).scalar() == 1
    _run(mig.upgrade)
    assert "google_calendars" in sa_inspect(db.engine).get_table_names()


def test_the_migration_drops_the_links_token_and_brings_it_back_empty():
    """f74b0a3dc5e6 after 93ad451b36ea, run on qmt_test as before it (the
    link's column as c41e7d0a92b3 made it, its unique rule, a token in it):
    the column and its rule go, the accounts stay, the table is the model's;
    downgrade brings the column back as it was made (64 characters, NULL,
    unique), empty; upgraded again, gone."""
    from alembic.autogenerate import compare_metadata

    mig = _migration("f74b0a3dc5e6_drop_calendar_token.py")
    assert (mig.revision, mig.down_revision) == ("f74b0a3dc5e6", "93ad451b36ea")
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")

    def columns() -> dict:
        return {col["name"]: col for col in sa_inspect(db.engine).get_columns("users")}

    def rules() -> list:
        return [(u["name"], u["column_names"]) for u in sa_inspect(db.engine).get_unique_constraints("users")]

    with db.engine.begin() as conn:                                     # the table as before the revision
        conn.execute(sa_text("ALTER TABLE users ADD COLUMN calendar_token VARCHAR(64)"))
        conn.execute(sa_text("ALTER TABLE users ADD CONSTRAINT uq_users_calendar_token UNIQUE (calendar_token)"))
        conn.execute(sa_text("UPDATE users SET calendar_token = :t WHERE id = :u"), {"t": "A" * 43, "u": ivan})
    _run(mig.upgrade)
    assert "calendar_token" not in columns() and ("uq_users_calendar_token", ["calendar_token"]) not in rules()
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
        assert conn.execute(sa_text("SELECT count(*) FROM users")).scalar() == 2
    assert [d for d in diffs if "calendar_token" in repr(d)] == []
    assert db.get_user(ivan).email == "ivan@test.local"
    _run(mig.downgrade)
    col = columns()["calendar_token"]
    assert col["nullable"] and str(col["type"]) == "VARCHAR(64)"
    assert ("uq_users_calendar_token", ["calendar_token"]) in rules()
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT count(*) FROM users WHERE calendar_token IS NOT NULL")).scalar() == 0
    with pytest.raises(Exception):                                     # unique, as it was
        with db.engine.begin() as conn:
            conn.execute(sa_text("UPDATE users SET calendar_token = 'x' WHERE id IN (:i, :a)"), {"i": ivan, "a": ana})
    _run(mig.upgrade)
    assert "calendar_token" not in columns()


# ---------- google.py's calls ----------

def test_google_py_calls_googles_hosts_alone_and_fails_as_its_kinds(on, monkeypatch):
    """The real _send refuses another host, http and a port before any
    request; the refresh: an access token, "invalid_grant" AccessRevoked,
    another refusal CalendarError, 429 / a 5xx Unavailable, no answer its
    NoAnswer (11.12.2026: what a caller that must not repeat a call reads); the
    revocation: 200 fine, else CalendarError; the Calendar API's statuses as
    their kinds (404 and 410 NotFound, 409 Conflict). No error's words hold
    a token, the secret or an id. A Grant's repr holds no token."""
    for url in ("https://example.com/token", "http://oauth2.googleapis.com/token",
                "https://www.googleapis.com:8443/calendar/v3/calendars", "https://googleapis.com.evil/x"):
        with pytest.raises(google.GoogleError):
            REAL_SEND("GET", url)
    answers: list = []

    def send(method, url, **kw):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(google, "_send", send)
    secret_refresh = "1//0g-very-secret-refresh"

    def refresh_with(answer):
        answers[:] = [answer]
        return google.refresh(secret_refresh)

    assert refresh_with((200, b'{"access_token": "ya29.ok", "expires_in": 3599}')) == "ya29.ok"
    for answer, kind in (((400, b'{"error": "invalid_grant"}'), google.AccessRevoked),
                         ((401, b'{"error": "invalid_client"}'), google.CalendarError),
                         ((400, b'not json'), google.CalendarError),
                         ((200, b'{"token_type": "Bearer"}'), google.CalendarError),
                         ((429, b"{}"), google.Unavailable), ((503, b"{}"), google.Unavailable),
                         (httpx.ConnectTimeout("timed out"), google.NoAnswer)):
        with pytest.raises(kind) as e:
            refresh_with(answer)
        assert type(e.value) is kind and issubclass(google.NoAnswer, google.Unavailable), answer
        assert secret_refresh not in str(e.value) and SECRET not in str(e.value)
    answers[:] = [(200, b"")]
    google.revoke(secret_refresh)
    answers[:] = [(400, b'{"error": "invalid_token"}')]
    with pytest.raises(google.CalendarError):
        google.revoke(secret_refresh)
    cid = "c_abc@group.calendar.google.com"
    for status, kind in ((404, google.NotFound), (410, google.NotFound), (409, google.Conflict),
                         (500, google.Unavailable), (429, google.Unavailable), (403, google.CalendarError),
                         (401, google.CalendarError)):
        answers[:] = [(status, b'{"error": {}}')]
        with pytest.raises(kind) as e:
            google.event_delete("ya29.secret-access", cid, "qmt0000000001")
        assert "ya29" not in str(e.value) and cid not in str(e.value) and str(status) in str(e.value)
    # Google's word for a refusal is said after the status (11.12.2026: "403" alone hid for two and a
    # half days that Google was refusing to make more calendars); a word of letters alone, never a value
    said = {}
    for reason in ("rateLimitExceeded", "insufficientPermissions", "ya29.secret-access", cid, "x" * 41, 7, None):
        body = json.dumps({"error": {"code": 403, "message": f"no to {cid}", "errors": [{"domain": "usageLimits", "reason": reason}]}})
        answers[:] = [(403, body.encode())]
        with pytest.raises(google.CalendarError) as e:
            google.calendar_insert("ya29.secret-access", "QMT termini")
        said[reason] = str(e.value)
    assert said["rateLimitExceeded"] == "the calendar API answered 403 (rateLimitExceeded)"
    assert said["insufficientPermissions"] == "the calendar API answered 403 (insufficientPermissions)"
    assert {said[r] for r in ("ya29.secret-access", cid, "x" * 41, 7, None)} == {"the calendar API answered 403"}
    answers[:] = [(503, b'{"error": {"errors": [{"reason": "backendError"}]}}')]
    with pytest.raises(google.Unavailable) as e:
        google.calendar_insert("ya29.a", "QMT termini")
    assert str(e.value) == "the calendar API answered 503 (backendError)"
    for raw in (b"", b"not json", b"[]", b'{"error": "x"}', b'{"error": {"errors": "x"}}', b'{"error": {"errors": []}}'):
        assert google._reason(raw) == "", raw
    answers[:] = [(204, b"")]
    assert google.event_delete("ya29.a", cid, "qmt0000000001") is None
    answers[:] = [(200, b'{"summary": "x"}')]
    with pytest.raises(google.CalendarError):
        google.calendar_insert("ya29.a", "QMT termini")
    grant = google.Grant("a.b.c", secret_refresh, frozenset({google.CALENDAR_SCOPE}))
    assert secret_refresh not in repr(grant) and "a.b.c" not in repr(grant)


# ---------- the pure module ----------

def test_an_event_id_is_ours_and_the_same_at_every_write():
    """"qmt" and the termin's id in base 32hex, ten digits: Google's rule for
    an id a client gives (a to v and digits, 5 to 1024), the same for a
    termin at every write, another for every termin; nothing but a positive
    whole number makes one. is_ours knows the app's shape alone."""
    assert gcal.event_id(1) == "qmt0000000001" and gcal.event_id(44) == "qmt000000001c"
    assert gcal.event_id(32 ** 10 - 1) == "qmt" + "v" * 10
    ids = {gcal.event_id(n) for n in (1, 31, 32, 33, 1023, 1024, 123456789)}
    assert len(ids) == 7 and all(re.fullmatch(r"[a-v0-9]{5,1024}", i) and gcal.is_ours(i) for i in ids)
    for bad in (0, -1, 32 ** 10, True, "5", 1.0, None):
        with pytest.raises(ValueError):
            gcal.event_id(bad)
    for other in ("qmt000000001w", "QMT000000001c", "qmt00000001c", "qmt0000000001c", "abcdefghijklmnopqrstuv0123",
                  "", None, 44):
        assert not gcal.is_ours(other), other


def test_a_text_is_one_line_and_an_address_keeps_the_apps_own():
    """(tests/test_kalendar.py's until the link went, 8.12.2026) one_line:
    whitespace and line breaks one space, no control character, nothing for
    none; _address: the app's address (config.PUBLIC_BASE_URL) and a path,
    its port and its own path kept, a trailing slash not doubled."""
    assert gcal.one_line(" Snaga\x07 i\tmobilnost\r\n  večer ") == "Snaga i mobilnost večer"
    assert gcal.one_line(None) == "" and gcal.one_line("\x00\x1f\x7f") == ""
    assert gcal._address("https://qmtraining.eu", "/raspored") == "https://qmtraining.eu/raspored"
    assert gcal._address("http://127.0.0.1:8100/", "/raspored") == "http://127.0.0.1:8100/raspored"
    assert gcal._address("https://primjer.hr/qmt/", "/raspored") == "https://primjer.hr/qmt/raspored"
    t = Termin(44, "Snaga", datetime(2026, 12, 9, 18, 0, tzinfo=ZG), 60)
    assert gcal.event(t, base_url="http://127.0.0.1:8100/", location="", description="Termin u aplikaciji:")[
        "description"] == "Termin u aplikaciji: http://127.0.0.1:8100/raspored"


def test_the_events_texts_are_the_slots_as_a_guest_reads_them(on):
    """(tests/test_kalendar.py's for the link's feed until it went) The
    calendar's name, the studio's address and the line before the
    raspored's address are slots (profil.kalendar.*): edited ones as
    edited, an emptied address none; a slash form stays both forms (an
    event says nothing of him, his sex neither) and {grupa} is the group's
    size."""
    ivan = make_user("ivan@test.local")
    db.update_profile(ivan, "Ivan", "Test", date(1990, 1, 1), "", sex="m")
    sid = termin("Snaga i mobilnost")
    booked(ivan, sid)
    db.set_copy("profil.kalendar.name", "Moji QMT treninzi", None)
    db.set_copy("profil.kalendar.location", "", None)
    db.set_copy("profil.kalendar.description", "Ako nisi mogao/la doći, javi se. Grupa: {grupa}.", None)
    connected(on, ivan)
    assert gcal_sync.sync(ivan) == "done"
    cid = row_of(ivan).calendar_id
    assert on.calendars[cid]["summary"] == "Moji QMT treninzi"
    (event,) = on.live(cid).values()
    assert "location" not in event and event["description"] == (
        f"Ako nisi mogao/la doći, javi se. Grupa: {db.group_size()}. {config.PUBLIC_BASE_URL}/raspored")


def test_nothing_of_the_member_is_in_his_calendar(on):
    """(tests/test_kalendar.py's for the feed until it went) What the app
    writes into his Google Calendar is his termini alone: no name, no
    email, no plan, nothing of the karton; an event's id is the termin's
    (gcal.event_id), never his."""
    ivan = make_user("ivan@test.local", first="Vedran")
    db.update_profile(ivan, "Vedran", "Kovačević", date(1990, 1, 1), "0911234567", sex="m")
    db.set_limitations(ivan, "Bol u lijevom koljenu")
    sid = termin("Snaga i mobilnost")
    booked(ivan, sid)
    connected(on, ivan)
    assert gcal_sync.sync(ivan) == "done"
    cid = row_of(ivan).calendar_id
    assert list(on.live(cid)) == [gcal.event_id(sid)]
    written = json.dumps([on.calendars[cid]["summary"], *on.live(cid).values()], ensure_ascii=False)
    for his in ("Vedran", "Kovačević", "ivan@test.local", GMAIL, "0911234567", "Grupni trening", "koljenu"):
        assert his not in written, his


def test_an_event_says_a_termins_title_time_address_and_line():
    """Its title, its start and end in Zagreb's time (the end its start plus
    its minutes in UTC, so true across both clock changes), the studio's
    address (none when empty), the line about the app with the raspored's
    address, confirmed; each text one line. A naive start is refused."""
    base = "https://qmtraining.eu"
    t = Termin(44, "Snaga,\n mobilnost", datetime(2026, 12, 9, 18, 0, tzinfo=ZG), 60)
    assert gcal.event(t, base_url=base, location="Virovska ulica 1, 10040 Zagreb",
                      description="Termin otkazuješ ili mijenjaš u aplikaciji:") == {
        "id": "qmt000000001c", "summary": "Snaga, mobilnost",
        "start": {"dateTime": "2026-12-09T18:00:00+01:00", "timeZone": "Europe/Zagreb"},
        "end": {"dateTime": "2026-12-09T19:00:00+01:00", "timeZone": "Europe/Zagreb"},
        "location": "Virovska ulica 1, 10040 Zagreb",
        "description": "Termin otkazuješ ili mijenjaš u aplikaciji: https://qmtraining.eu/raspored",
        "status": "confirmed"}
    bare = gcal.event(t, base_url=base, location=" ", description="")
    assert "location" not in bare and bare["description"] == "https://qmtraining.eu/raspored"
    for starts, end in ((datetime(2026, 10, 25, 2, 30, tzinfo=ZG), "2026-10-25T02:30:00+01:00"),
                        (datetime(2027, 3, 28, 1, 30, tzinfo=ZG), "2027-03-28T03:30:00+02:00"),
                        (datetime(2026, 7, 1, 16, 0, tzinfo=timezone.utc), "2026-07-01T19:00:00+02:00")):
        got = gcal.event(Termin(1, "x", starts, 60), base_url=base, location="", description="")
        assert got["end"]["dateTime"] == end
        assert gcal.moment(got["end"]) - gcal.moment(got["start"]) == timedelta(minutes=60)
    with pytest.raises(ValueError):
        gcal.event(Termin(1, "x", datetime(2026, 12, 9, 18, 0), 60), base_url=base, location="", description="")
    second = gcal.event(Termin(1, "x", datetime(2026, 12, 9, 18, 0, 59, 999999, tzinfo=ZG), 60), base_url=base,
                        location="", description="")                  # to the second, as Google keeps and lists it
    assert (second["start"]["dateTime"], second["end"]["dateTime"]) == ("2026-12-09T18:00:59+01:00",
                                                                         "2026-12-09T19:00:59+01:00")


def test_a_moment_is_read_as_google_writes_it():
    """A "dateTime" with an offset, in UTC with "Z", with no offset (read in
    its timeZone), an all-day "date" (from its day's start in Zagreb); none
    for anything unreadable."""
    want = datetime(2026, 12, 9, 18, 0, tzinfo=ZG)
    for when in ({"dateTime": "2026-12-09T18:00:00+01:00"}, {"dateTime": "2026-12-09T17:00:00Z"},
                 {"dateTime": "2026-12-09T18:00:00", "timeZone": "Europe/Zagreb"},
                 {"dateTime": "2026-12-09T12:00:00-05:00", "timeZone": "America/New_York"}):
        assert gcal.moment(when) == want, when
    assert gcal.moment({"date": "2026-12-09"}) == datetime(2026, 12, 9, tzinfo=ZG)
    for bad in (None, {}, {"dateTime": "sutra"}, {"dateTime": "2026-12-09T18:00:00", "timeZone": "Mars/Base"},
                {"date": "9.12.2026."}, "2026-12-09", {"dateTime": 5}):
        assert gcal.moment(bad) is None, bad


def test_the_diff_inserts_writes_back_and_deletes_by_state():
    """What to change, the termini against the calendar: the missing
    inserted; one that differs written back (its title, start, end, address,
    line, a status but confirmed, made all-day), but not one written in
    another offset that is the same moment; the app's not wanted deleted
    from `since` on, never one before, never one whose start cannot be
    read, never one with another id's shape; a deleted one is not there."""
    since = datetime(2026, 12, 8, tzinfo=ZG)
    base = "https://qmtraining.eu"

    def ev(n: int, day: int, hour: int = 18, **over) -> dict:
        t = Termin(n, f"Termin {n}", datetime(2026, 12, day, hour, 0, tzinfo=ZG), 60)
        return {**gcal.event(t, base_url=base, location="Virovska 1", description="U aplikaciji:"), **over}

    wanted = [ev(1, 9), ev(2, 10), ev(3, 11), ev(4, 12), ev(5, 13), ev(6, 14), ev(7, 15), ev(8, 16), ev(9, 17)]
    have = [FakeGoogle.listed(ev(1, 9)),                                   # the same moment, written in UTC
            ev(2, 10, summary="Drugo ime"), ev(3, 11, hour=8), ev(4, 12, location=""),
            ev(5, 13, description="nešto"), ev(6, 14, status="tentative"),
            {**ev(7, 15), "start": {"date": "2026-12-15"}, "end": {"date": "2026-12-16"}},
            ev(8, 16, status="cancelled"),                                 # deleted: not there
            ev(20, 18), ev(21, 7), {**ev(22, 19), "start": {"dateTime": "nije datum"}},
            {**ev(23, 20), "id": "abcdefghijklmnopqrstuv0123"}]
    got = gcal.diff(wanted, have, since)
    assert [e["id"] for e in got.insert] == [gcal.event_id(8), gcal.event_id(9)]
    assert [e["id"] for e in got.update] == [gcal.event_id(n) for n in (2, 3, 4, 5, 6, 7)]
    assert got.update[0] == ev(2, 10) and got.delete == (gcal.event_id(20),)
    assert got and not gcal.diff([ev(1, 9)], [ev(1, 9)], since) and gcal.diff([], [], since) == gcal.Changes()
    end_moved = {**ev(1, 9), "end": {"dateTime": "2026-12-09T19:30:00+01:00"}}
    assert [e["id"] for e in gcal.diff([ev(1, 9)], [end_moved], since).update] == [gcal.event_id(1)]


# ---------- in a browser ----------

@pytest.fixture(scope="module")
def server():
    import uvicorn
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning", lifespan="off"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{PORT}/healthz", timeout=1).status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{PORT}"
    srv.should_exit = True
    th.join(timeout=5)


OVERFLOW = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
# the card's boxes past its right edge or the screen's, and its controls under 32px tall
INSIDE = """() => { const c = document.getElementById('kalendar').getBoundingClientRect();
  const shown = [...document.querySelectorAll('#kalendar *')].filter(x => x.getClientRects().length);
  return {out: shown.map(x => x.getBoundingClientRect()).filter(r => r.right > c.right + 0.5 || r.right > innerWidth).length,
          small: shown.filter(x => x.matches('a, button')).map(x => x.getBoundingClientRect().height).filter(h => h < 32)}; }"""


def test_the_card_in_each_state_on_a_phone(server, on):
    """At 390 and 360px, a touch phone, both themes, the profile's card not
    connected, connected (a long address) and broken: nothing in it past
    its edge, the page never sideways, every control 32px tall at least,
    each state's words and controls shown. "Poveži Google kalendar" goes to
    Google's consent (the request stopped before it leaves); "Odspoji" asks
    first and disconnects. No page errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    ivan = make_user("ivan@test.local")
    booked(ivan, termin("Snaga i mobilnost"))
    long_mail = "ivan.horvat.vrlo.dugo.ime.racuna.za.probu@gmail.com"
    problems: list[str] = []

    def state(name: str) -> None:
        db.drop_google_calendar(ivan)
        if name != "off":
            connected(on, ivan, email=long_mail)
        if name == "broken":
            db.break_google_calendar(ivan, row_of(ivan).refresh_sealed)

    seen = {"off": "#kalendar a.btn", "on": ".kal-g-on", "broken": ".kal-g-broken"}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in (390, 360):
            for theme in ("dark", "light"):
                ctx = browser.new_context(viewport={"width": width, "height": 844}, has_touch=True, is_mobile=True)
                pg = ctx.new_page()
                errors: list[str] = []
                pg.on("pageerror", lambda e: errors.append(f"page error: {e}"))
                asked: list[str] = []
                pg.route("https://accounts.google.com/**",
                         lambda route: (asked.append(route.request.url), route.fulfill(status=200, body="Google")))
                pg.goto(server + "/login")
                pg.evaluate("t => { localStorage.setItem('qmt-theme', t); localStorage.setItem('qmt-a2hs', 'installed'); "
                            "localStorage.setItem('qmt-phone', String(Date.now())); "
                            "localStorage.setItem('qmt-push-ask', String(Date.now())); }", theme)
                pg.fill("main input[name=email]", "ivan@test.local")
                pg.fill("main input[name=password]", "lozinka123")
                pg.click("main button[type=submit]")
                pg.wait_for_load_state("networkidle")
                for name in ("off", "on", "broken"):
                    state(name)
                    pg.goto(server + f"/profil?v={name}#kalendar")         # another address: a load, not a jump
                    pg.wait_for_load_state("networkidle")
                    m = pg.evaluate(INSIDE)
                    if pg.evaluate(OVERFLOW) or m["out"] or m["small"]:
                        problems.append(f"{width} {theme} {name}: {m}")
                    if not pg.locator(seen[name]).is_visible():
                        problems.append(f"{width} {theme} {name}: its state is not shown")
                    if name == "on" and long_mail not in pg.locator(".kal-g-on").inner_text():
                        problems.append(f"{width} {theme}: the address")
                if (width, theme) == (390, "dark"):
                    state("off")
                    pg.goto(server + "/profil?v=go#kalendar")
                    pg.locator("#kalendar a.btn").tap()
                    pg.wait_for_url(re.compile(r"https://accounts\.google\.com/.*"))
                    q = dict(parse_qsl(urlsplit(asked[-1]).query)) if asked else {}
                    if q.get("scope") != f"openid email {google.CALENDAR_SCOPE}" or q.get("client_id") != CLIENT_ID:
                        problems.append(f"the consent's address: {q}")
                    state("on")
                    pg.goto(server + "/profil?v=odspoji#kalendar")
                    pg.locator("#kalendar form[action='/profil/kalendar/google/odspoji'] button").tap()
                    pg.wait_for_selector("#confirmDlg[open]")
                    with pg.expect_navigation(url=re.compile(r".*/profil\?ok=[^#]+#kalendar$")):
                        pg.locator("#confirmGo").tap()
                    if row_of(ivan) is not None or not pg.locator("#kalendar a.btn").is_visible():
                        problems.append("Odspoji")
                problems += errors
                ctx.close()
        browser.close()
    assert problems == []


# the raspored's card against the screen and the next termin's card above it
GKAL_BOX = """() => { const c = document.getElementById('gkal'), n = document.querySelector('.next-termin');
  const h = document.querySelector('.week-head').getBoundingClientRect();
  if (!c || c.hidden || !c.getClientRects().length) return {shown: false};
  const r = c.getBoundingClientRect(), x = c.querySelector('.gk-x');
  const kids = [...c.querySelectorAll('*')].filter(e => e.getClientRects().length);
  return {shown: true, height: r.height, top: r.top - (n ? n.getBoundingClientRect().bottom : h.bottom),
          next: n ? n.getBoundingClientRect().height : null, x: !!x && !x.hidden && x.getClientRects().length > 0,
          out: kids.map(e => e.getBoundingClientRect()).filter(b => b.right > r.right + 0.5 || b.right > innerWidth).length,
          small: kids.filter(e => e.matches('a, button')).map(e => e.getBoundingClientRect().height).filter(v => v < 32)}; }"""


def _phone_in(browser, server: str, email: str, width: int, theme: str):
    """A logged-in touch phone at `width` in `theme`, the install banner
    and the two reminders out of its way: (context, page, its page errors)."""
    ctx = browser.new_context(viewport={"width": width, "height": 844}, has_touch=True, is_mobile=True)
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(f"page error: {e}"))
    pg.goto(server + "/login")
    pg.evaluate("t => { localStorage.setItem('qmt-theme', t); localStorage.setItem('qmt-a2hs', 'installed'); "
                "localStorage.setItem('qmt-phone', String(Date.now())); "
                "localStorage.setItem('qmt-push-ask', String(Date.now())); }", theme)
    pg.fill("main input[name=email]", email)
    pg.fill("main input[name=password]", "lozinka123")
    pg.click("main button[type=submit]")
    pg.wait_for_load_state("networkidle")
    return ctx, pg, errors


def test_the_raspored_card_on_a_phone_and_its_x(server, on):
    """At 390 and 360px, a touch phone, both themes, the month and the week:
    the card right under the next termin's (its margin apart), nothing in
    it past its edge, the page never sideways, its pill and its ✕ 32px tall
    at least; with no termin ahead, in the next termin's place. Its ✕ hides
    it on this device: gone at once and after a reload, in both views,
    while another device still shows it and Profil still offers the
    connection; the connection broken, the card is back on this device
    too, with no ✕. No page errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    ivan, sara = make_user("ivan@test.local"), make_user("sara@test.local")
    booked(ivan, termin("Snaga i mobilnost", days=2))
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in (390, 360):
            for theme in ("dark", "light"):
                where = f"{width} {theme}"
                db.drop_google_calendar(ivan)
                ctx, pg, errors = _phone_in(browser, server, "ivan@test.local", width, theme)
                for view in ("/raspored", "/raspored?view=week"):
                    pg.goto(server + view)
                    pg.wait_for_load_state("networkidle")
                    m = pg.evaluate(GKAL_BOX)
                    if (not m["shown"] or not m["x"] or m["out"] or m["small"] or pg.evaluate(OVERFLOW)
                            or not 0 <= m["top"] <= 20):
                        problems.append(f"{where} {view}: {m}")
                pg.goto(server + "/raspored")
                pg.locator("#gkal .gk-x").tap()
                if pg.evaluate(GKAL_BOX)["shown"] or not pg.evaluate("localStorage.getItem('qmt-gkal')"):
                    problems.append(f"{where}: the ✕ did not hide it")
                for view in ("/raspored", "/raspored?view=week"):
                    pg.goto(server + view)
                    pg.wait_for_load_state("networkidle")
                    if pg.evaluate(GKAL_BOX)["shown"] or pg.evaluate(OVERFLOW):
                        problems.append(f"{where} {view}: back after a reload")
                pg.goto(server + "/profil")
                if not pg.locator("#kalendar a.btn", has_text="Poveži Google kalendar").is_visible():
                    problems.append(f"{where}: Profil no longer offers it")
                if (width, theme) == (390, "dark"):
                    other, opg, oerr = _phone_in(browser, server, "ivan@test.local", width, theme)
                    opg.goto(server + "/raspored")
                    if not opg.evaluate(GKAL_BOX)["shown"]:
                        problems.append("another device does not show it")
                    problems += oerr
                    other.close()
                connected(on, ivan)
                db.break_google_calendar(ivan, row_of(ivan).refresh_sealed)
                for view in ("/raspored", "/raspored?view=week"):
                    pg.goto(server + view)
                    pg.wait_for_load_state("networkidle")
                    m = pg.evaluate(GKAL_BOX)
                    if not m["shown"] or m["x"] or m["out"] or m["small"] or pg.evaluate(OVERFLOW):
                        problems.append(f"{where} {view} broken: {m}")
                    if not pg.locator("#gkal", has_text=GKAL_BROKEN).is_visible():
                        problems.append(f"{where} {view}: the broken sentence")
                problems += errors
                ctx.close()
                ctx, pg, errors = _phone_in(browser, server, "sara@test.local", width, theme)
                for view in ("/raspored", "/raspored?view=week"):
                    pg.goto(server + view)
                    pg.wait_for_load_state("networkidle")
                    m = pg.evaluate(GKAL_BOX)
                    if not m["shown"] or m["next"] is not None or not 0 <= m["top"] <= 20 or pg.evaluate(OVERFLOW):
                        problems.append(f"{where} {view} sara: {m}")
                problems += errors
                ctx.close()
        browser.close()
    assert problems == []
