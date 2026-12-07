"""A member's booked termini in his own calendar (7.12.2026).

The owner: "can we plan out an implementation to sync the google calendar
with our "raspored" so that clients who logged in via gmail can have synced
calendars?" Of a private link every calendar app subscribes to and a direct
Google connection: "A first, B later, yes"; "It goes in now"; a link with the
whole timetable for the trainer: "No need". So the first: one way, the app to
the calendar, a member's own bookings alone (docs/booking.md).

The pure module (kalendar.py): folding by octets with Croatian letters,
escaping, CRLF, UTC across both clock changes, every property the feed must
carry. The route GET /kalendar/<token>.ics: one plain 404 for every token
that is no account's (unknown, malformed, off, replaced, deleted), his live
bookings alone from 60 days back, nothing of him; its headers, the request
guard, no line printed with the token. The card on /profil (off, on, "Novi
link", "Isključi"), two presses at once making one token, staff acting as a
member seeing no card and turning nothing on, the raspored's way to the card
while it is off, the privacy notice's sentence, the migration. In a browser:
the card on a phone, its copy and its fallback, the raspored's link.
"""

from __future__ import annotations

import importlib.util
import os
import pathlib
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from html import unescape
from urllib.parse import quote, unquote, urlsplit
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
from sqlalchemy.exc import IntegrityError

from qmt import auth, config, copy, db, kalendar
from qmt.models import Base, Booking, User
from qmt.web.app import app

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8129    # test_copy's server is 8111, the others' 8112 to 8128
ZG = ZoneInfo("Europe/Zagreb")
BASE = "https://qmtraining.eu"
# the sentence the privacy notice says of it (copy.PRAVNO_PRIVATNOST, section 4)
PRIVACY = ("Ako u profilu uključiš kalendar, tvoje rezervirane termine (naziv termina, vrijeme i adresu dvorane) "
           "preko tajne poveznice može čitati kalendarska usluga u koju je dodaš, na primjer Google ili Apple "
           "kalendar; poveznicu u profilu možeš u svakom trenutku isključiti ili zamijeniti novom.")


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


def make_user(email: str, first: str = "", last: str = "Test", is_trainer: bool = False,
              plans: tuple[str, ...] = (), sex: str | None = None) -> int:
    """An account, verified, its profile complete: `first` (its email's first
    part with none) and `last` its names, `plans` recorded today, `sex`
    its "Spol" (none asked with None)."""
    first = first or email.split("@")[0]
    u = db.create_user(email, first, auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, first, last, date(1990, 1, 1), "", **({"sex": sex} if sex else {}))
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303, "login failed"
    return c


def termin(title: str, days: float = 2, minutes: int = 60, kind: str = "grupni") -> int:
    """A termin `days` from now (back with a negative number), its id."""
    return db.add_oneoff_session(title, datetime.now(config.TZ) + timedelta(days=days), minutes, None, None, kind=kind)


def booked(uid: int, sid: int) -> None:
    """uid's booking of sid, made directly (a past termin's too, as if made then)."""
    with db.session_scope() as s:
        s.add(Booking(user_id=uid, session_id=sid))


def token_of(uid: int) -> str | None:
    with db.session_scope() as s:
        return s.get(User, uid).calendar_token


def location(r) -> str:
    """A redirect's location as a person reads it."""
    return unquote(r.headers["location"]).replace("+", " ")


def events(body: str) -> list[dict[str, str]]:
    """A feed's VEVENTs, unfolded, each its properties by name."""
    out, cur = [], None
    for line in body.replace("\r\n ", "").split("\r\n"):
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT":
            out.append(cur)
            cur = None
        elif cur is not None:
            name, _, value = line.partition(":")
            cur[name] = value
    return out


def unescaped(value: str) -> str:
    """A TEXT value as written before kalendar.escape."""
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value)


def card(page: str) -> str:
    """The profile's card "Kalendar", "" for none."""
    m = re.search(r'<section class="card kal" id="kalendar".*?</section>', page, re.S)
    return m.group(0) if m else ""


def make_feed(termini, **given) -> str:
    args = dict(user_id=28, base_url=BASE, name="QMT termini", location="Virovska ulica 1, 10040 Zagreb",
                description="Termin otkazuješ ili mijenjaš u aplikaciji:", now=datetime(2026, 12, 7, 17, 0, tzinfo=ZG))
    return kalendar.feed(termini, **{**args, **given})


# ---------- the pure module ----------

def test_a_line_is_folded_at_75_octets_and_never_inside_a_letter():
    """RFC 5545 3.1: no line longer than 75 octets, its CRLF not counted;
    each further piece after one space, which is its first octet; a cut as
    late as it can be, and never inside a character, wherever the cut falls
    in a two-octet Croatian letter (or a four-octet one). Unfolded, the line
    as it was; one of 75 octets is not folded, one of 76 is."""
    for lead in range(4):
        for letters in ("čćšžđ", "ČĆŠŽĐ", "a😀"):
            line = "SUMMARY:" + "x" * lead + letters * 40
            folded = kalendar.fold(line)
            pieces = folded.encode("utf-8").split(b"\r\n")
            assert len(pieces) > 2, (lead, letters)
            for piece in pieces:
                piece.decode("utf-8")                                   # a whole character at each end
                assert len(piece) <= 75, (lead, letters)
            assert not pieces[0].startswith(b" ") and all(p.startswith(b" ") for p in pieces[1:])
            assert all(len(p) >= 72 for p in pieces[:-1]), (lead, letters)    # cut as late as a letter lets it
            assert folded.replace("\r\n ", "") == line
    assert kalendar.fold("X" * 75) == "X" * 75 and kalendar.fold("X" * 76) == "X" * 75 + "\r\n X"


def test_a_text_is_escaped_and_made_one_line():
    """RFC 5545 3.3.11: the backslash, the semicolon and the comma escaped,
    a line break \\n, the backslash first (no escape escaped twice); the
    feed's texts are one line, with no control character."""
    assert kalendar.escape("a\\b;c,d\ne\r\nf") == "a\\\\b\\;c\\,d\\ne\\nf"
    assert kalendar.escape("\\,") == "\\\\\\,"
    assert kalendar.one_line(" Snaga\x07 i\tmobilnost\r\n  večer ") == "Snaga i mobilnost večer"


def test_the_feed_ends_every_line_in_crlf_and_carries_every_property():
    """The calendar's head as the brief names it, each termin one VEVENT with
    its UID (the session's and the member's, at the app's host), DTSTAMP,
    DTSTART, DTEND, SUMMARY, LOCATION, DESCRIPTION (the line and the
    raspored's address) and URL; no VALARM, no VTIMEZONE; every line ended
    in CRLF, none bare. An empty address leaves LOCATION out, an empty line
    the address alone."""
    body = make_feed([kalendar.Termin(5, "Snaga, mobilnost; večer", datetime(2026, 12, 9, 18, 0, tzinfo=ZG), 60)])
    assert body.endswith("\r\n") and "\n" not in body.replace("\r\n", "") and "\r" not in body.replace("\r\n", "")
    lines = body.replace("\r\n ", "").split("\r\n")[:-1]
    assert lines[:lines.index("BEGIN:VEVENT")] == [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//QMT//Raspored//HR", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
        "X-WR-CALNAME:QMT termini", "X-WR-TIMEZONE:Europe/Zagreb", "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
        "X-PUBLISHED-TTL:PT1H"]
    assert lines[-1] == "END:VCALENDAR"
    (event,) = events(body)
    assert event == {"UID": "termin-5-28@qmtraining.eu", "DTSTAMP": "20261207T160000Z",
                     "DTSTART": "20261209T170000Z", "DTEND": "20261209T180000Z",
                     "SUMMARY": "Snaga\\, mobilnost\\; večer", "LOCATION": "Virovska ulica 1\\, 10040 Zagreb",
                     "DESCRIPTION": "Termin otkazuješ ili mijenjaš u aplikaciji: https://qmtraining.eu/raspored",
                     "URL": "https://qmtraining.eu/raspored"}
    assert "VALARM" not in body and "VTIMEZONE" not in body
    bare = events(make_feed([kalendar.Termin(5, "Snaga", datetime(2026, 12, 9, 18, 0, tzinfo=ZG), 60)],
                            location="", description=""))[0]
    assert "LOCATION" not in bare and bare["DESCRIPTION"] == "https://qmtraining.eu/raspored"
    assert events(make_feed([])) == [] and make_feed([]).endswith("X-PUBLISHED-TTL:PT1H\r\nEND:VCALENDAR\r\n")


def test_every_time_is_utc_on_both_sides_of_both_clock_changes():
    """DTSTART and DTEND in UTC: a termin on each side of the last Sunday of
    October (25.10.2026, summer time ends) and of March (28.3.2027, it
    starts), an hour's termin across each change an hour long in UTC (an
    aware time plus a timedelta counts the wall's clock: an hour off in
    October), and a start as Postgres hands it (UTC's offset) the same.
    A naive time is refused: whose clock it was is unknown."""
    cases = [(datetime(2026, 10, 24, 18, 0, tzinfo=ZG), "20261024T160000Z", "20261024T170000Z"),
             (datetime(2026, 10, 26, 18, 0, tzinfo=ZG), "20261026T170000Z", "20261026T180000Z"),
             (datetime(2027, 3, 27, 18, 0, tzinfo=ZG), "20270327T170000Z", "20270327T180000Z"),
             (datetime(2027, 3, 29, 18, 0, tzinfo=ZG), "20270329T160000Z", "20270329T170000Z"),
             (datetime(2026, 10, 25, 2, 30, tzinfo=ZG), "20261025T003000Z", "20261025T013000Z"),
             (datetime(2027, 3, 28, 1, 30, tzinfo=ZG), "20270328T003000Z", "20270328T013000Z"),
             (datetime(2026, 10, 24, 16, 0, tzinfo=timezone.utc), "20261024T160000Z", "20261024T170000Z")]
    got = events(make_feed([kalendar.Termin(n, "Snaga", start, 60) for n, (start, _, _) in enumerate(cases)]))
    assert [(e["DTSTART"], e["DTEND"]) for e in got] == [(start, end) for _, start, end in cases]
    with pytest.raises(ValueError):
        make_feed([kalendar.Termin(1, "Snaga", datetime(2026, 12, 9, 18, 0), 60)])


def test_the_links_to_a_feed():
    """The profile's three: the address, the same as webcal://, and Google's
    page that adds it by its webcal address, URL-encoded; an address's port
    kept (development's)."""
    assert kalendar.links(BASE, "abc_DEF-123") == {
        "https": "https://qmtraining.eu/kalendar/abc_DEF-123.ics",
        "webcal": "webcal://qmtraining.eu/kalendar/abc_DEF-123.ics",
        "google": "https://calendar.google.com/calendar/r?cid=webcal%3A%2F%2Fqmtraining.eu%2Fkalendar%2Fabc_DEF-123.ics"}
    assert kalendar.links("http://127.0.0.1:8100/", "t")["webcal"] == "webcal://127.0.0.1:8100/kalendar/t.ics"


# ---------- the feed ----------

def test_the_feed_holds_his_live_bookings_from_60_days_back_and_nothing_of_him():
    """His termini alone, by their start: one ahead and one 59 days back
    are in; one 61 days back, one the trainer cancelled, one he dropped and
    another member's are not. Nothing of him: no name, no email, no plan.
    text/calendar, kept by no cache, listed by no search engine, with the
    security headers every answer carries."""
    ivan = make_user("ivan@test.local", "Vedran", "Kovačević", plans=("grupni",), sex="m")
    ana = make_user("ana@test.local", "Ana", "Babić", plans=("grupni",))
    ahead, recent = termin("Snaga i mobilnost", days=3), termin("Jutarnji krug", days=-59)
    old, called_off = termin("Davni krug", days=-61), termin("Otkazana večer", days=5)
    dropped, hers = termin("Napušteni termin", days=6), termin("Anina večer", days=2)
    for sid in (ahead, recent, old, called_off, dropped):
        booked(ivan, sid)
    booked(ana, hers)
    booked(ana, ahead)
    db.set_session_canceled(called_off, True)
    db.cancel_booking(ivan, dropped)
    token = db.calendar_on(ivan)
    r = TestClient(app).get(f"/kalendar/{token}.ics")
    assert r.status_code == 200 and r.headers["content-type"] == "text/calendar; charset=utf-8"
    assert r.headers["cache-control"] == "private, no-store" and r.headers["x-robots-tag"] == "noindex"
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    host = urlsplit(config.PUBLIC_BASE_URL).hostname
    got = events(r.text)
    assert [e["SUMMARY"] for e in got] == ["Jutarnji krug", "Snaga i mobilnost"]
    assert [e["UID"] for e in got] == [f"termin-{recent}-{ivan}@{host}", f"termin-{ahead}-{ivan}@{host}"]
    body = r.text.replace("\r\n ", "")
    for his in ("Vedran", "Kovačević", "ivan@test.local", "Grupni trening", "Babić", "Anina večer"):
        assert his not in body, his
    mine = TestClient(app).get(f"/kalendar/{db.calendar_on(ana)}.ics").text
    assert [e["SUMMARY"] for e in events(mine)] == ["Anina večer", "Snaga i mobilnost"]


def test_the_feeds_texts_are_the_slots_as_a_guest_reads_them():
    """The calendar's name, the address and the line before the raspored's
    address are slots (profil.kalendar.*), edited ones as edited, an
    emptied address none; a slash form stays both forms (the feed says
    nothing of him, his sex neither) and {grupa} is the group's size."""
    ivan = make_user("ivan@test.local", plans=("grupni",), sex="m")
    booked(ivan, termin("Snaga i mobilnost"))
    db.set_copy("profil.kalendar.name", "Moji QMT treninzi", None)
    db.set_copy("profil.kalendar.location", "", None)
    db.set_copy("profil.kalendar.description", "Ako nisi mogao/la doći, javi se. Grupa: {grupa}.", None)
    body = TestClient(app).get(f"/kalendar/{db.calendar_on(ivan)}.ics").text
    assert "\r\nX-WR-CALNAME:Moji QMT treninzi\r\n" in body
    (event,) = events(body)
    assert "LOCATION" not in event
    assert unescaped(event["DESCRIPTION"]) == (f"Ako nisi mogao/la doći, javi se. Grupa: {db.group_size()}. "
                                               f"{config.PUBLIC_BASE_URL}/raspored")


def test_an_unknown_malformed_off_replaced_or_deleted_token_is_one_plain_404():
    """Every token that is no account's now gets the same answer, words and
    headers alike, so none says that a token ever was: an unknown one of a
    token's shape, malformed ones (short, too long, a dot, a NUL, a quote,
    a megabyte's worth), one turned off, one replaced by "Novi link", one
    whose account staff deleted. A browser's request too."""
    owner = make_user("trener@test.local", "Tvrtko", "Vlasnik")
    ivan, ana, sara = (make_user(f"{n}@test.local", plans=("grupni",)) for n in ("ivan", "ana", "sara"))
    off, replaced, deleted = db.calendar_on(ivan), db.calendar_on(ana), db.calendar_on(sara)
    db.calendar_off(ivan)
    assert db.calendar_renew(ana) not in (None, replaced)
    db.delete_account(sara, owner)
    tokens = ["A" * 43, "kratak", "a" * 44, "a" * 20 + "." + "a" * 22, "%00", "a%22b", "x" * 4000, off, replaced, deleted]
    answers = set()
    for token in tokens:
        for headers in ({}, {"accept": "text/html", "sec-fetch-mode": "navigate"}):
            r = TestClient(app).get(f"/kalendar/{token}.ics", headers=headers)
            answers.add((r.status_code, r.text, r.headers["content-type"], r.headers["cache-control"],
                         r.headers["x-robots-tag"]))
    assert answers == {(404, "Stranica ne postoji.", "text/plain; charset=utf-8", "private, no-store", "noindex")}


def test_the_feed_answers_a_head_as_its_get():
    """Some calendar apps ask HEAD before they read (Fable's review,
    7.12.2026: the route was GET alone, 405 to them): a HEAD of his feed is
    the GET's status and headers, of an unknown token the same plain 404."""
    ivan = make_user("ivan@test.local", plans=("grupni",))
    token = db.calendar_on(ivan)
    got, head = TestClient(app).get(f"/kalendar/{token}.ics"), TestClient(app).head(f"/kalendar/{token}.ics")
    assert (head.status_code, head.headers["content-type"], head.headers["cache-control"]) == \
        (got.status_code, got.headers["content-type"], got.headers["cache-control"]) == \
        (200, "text/calendar; charset=utf-8", "private, no-store")
    assert TestClient(app).head("/kalendar/" + "A" * 43 + ".ics").status_code == 404


def test_the_feed_passes_the_request_guard_and_its_writes_do_not_from_another_site():
    """A calendar's read is a GET from anywhere (Google's, Apple's servers):
    the request guard lets it be, the security headers on it. The card's
    writes are guarded as every write: one from another site runs nothing."""
    ivan = make_user("ivan@test.local", plans=("grupni",))
    token = db.calendar_on(ivan)
    r = TestClient(app).get(f"/kalendar/{token}.ics", headers={"sec-fetch-site": "cross-site",
                                                               "origin": "https://calendar.google.com"})
    assert r.status_code == 200 and r.text.startswith("BEGIN:VCALENDAR\r\n")
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin" and "frame-ancestors" in r.headers[
        "content-security-policy"]
    c = client_for("ivan@test.local")
    for path in ("/profil/kalendar/novi", "/profil/kalendar/iskljuci"):
        assert c.post(path, headers={"sec-fetch-site": "cross-site"}, follow_redirects=False).status_code == 403, path
    assert token_of(ivan) == token


def test_no_line_the_app_prints_names_the_token(capsys):
    """The token is the whole secret: nothing the app prints names it, as
    it is turned on, read, replaced, read dead, and turned off."""
    ivan = make_user("ivan@test.local", plans=("grupni",))
    booked(ivan, termin("Snaga i mobilnost"))
    c, guest = client_for("ivan@test.local"), TestClient(app)
    c.post("/profil/kalendar")
    first = token_of(ivan)
    assert guest.get(f"/kalendar/{first}.ics").status_code == 200
    c.post("/profil/kalendar/novi")
    second = token_of(ivan)
    assert guest.get(f"/kalendar/{first}.ics").status_code == 404 and guest.get(f"/kalendar/{second}.ics").status_code == 200
    c.post("/profil/kalendar/iskljuci")
    printed = capsys.readouterr()
    assert first not in printed.out + printed.err and second not in printed.out + printed.err


def test_the_service_worker_keeps_static_files_alone():
    """The worker never caches the feed: it caches /static/ alone (a
    navigation and anything else go to the network)."""
    sw = (ROOT / "src" / "qmt" / "web" / "static" / "sw.js").read_text(encoding="utf-8")
    fetch = sw.split('self.addEventListener("fetch"', 1)[1].split('self.addEventListener("push"', 1)[0]
    assert fetch.count(".put(") == 1 and 'if (url.pathname.startsWith("/static/")) {' in fetch
    assert "/kalendar" not in sw


# ---------- turning it on, a new link, off ----------

def test_the_card_turns_it_on_makes_a_new_link_and_turns_it_off():
    """"Uključi kalendar" makes his token (a second press keeps it); "Novi
    link" a new one, the old address a 404; "Isključi" none, every address
    a 404; each back on the card with its flash. "Novi link" from a page
    drawn before "Isključi" turns nothing on. A guest is sent to log in."""
    ivan = make_user("ivan@test.local", plans=("grupni",))
    booked(ivan, termin("Snaga i mobilnost"))
    c, guest = client_for("ivan@test.local"), TestClient(app)
    r = c.post("/profil/kalendar", follow_redirects=False)
    assert r.status_code == 303 and location(r) == "/profil?ok=Kalendar je uključen.#kalendar"
    first = token_of(ivan)
    assert first and re.fullmatch(r"[A-Za-z0-9_-]{43}", first) and guest.get(f"/kalendar/{first}.ics").status_code == 200
    c.post("/profil/kalendar")
    assert token_of(ivan) == first
    r = c.post("/profil/kalendar/novi", follow_redirects=False)
    assert location(r) == "/profil?ok=Napravljen je novi link — dodaj ga u kalendar ponovno.#kalendar"
    second = token_of(ivan)
    assert second and second != first
    assert guest.get(f"/kalendar/{first}.ics").status_code == 404 and guest.get(f"/kalendar/{second}.ics").status_code == 200
    r = c.post("/profil/kalendar/iskljuci", follow_redirects=False)
    assert location(r) == "/profil?ok=Kalendar je isključen.#kalendar" and token_of(ivan) is None
    assert guest.get(f"/kalendar/{second}.ics").status_code == 404
    r = c.post("/profil/kalendar/novi", follow_redirects=False)
    assert location(r) == "/profil#kalendar" and token_of(ivan) is None
    for path in ("/profil/kalendar", "/profil/kalendar/novi", "/profil/kalendar/iskljuci"):
        assert guest.post(path, follow_redirects=False).headers["location"] == "/login", path


def test_two_presses_at_once_make_one_token():
    """The guarded UPDATE (db.calendar_on), with two connections: while a
    third holds the member's row, two presses wait on it; let go, one makes
    the token and the other finds it and changes nothing, so both answer
    the same token, the one stored. Then a crowd of presses at once: one
    token for all."""
    ivan = make_user("ivan@test.local")
    got: list[str | None] = []
    hold = db.engine.connect()
    tx = hold.begin()
    hold.execute(sa_text("SELECT id FROM users WHERE id = :u FOR UPDATE"), {"u": ivan})
    presses = [threading.Thread(target=lambda: got.append(db.calendar_on(ivan))) for _ in range(2)]
    for t in presses:
        t.start()
    time.sleep(0.5)
    assert all(t.is_alive() for t in presses) and got == []                 # both wait on the row
    tx.commit()
    hold.close()
    for t in presses:
        t.join(10)
    assert len(got) == 2 and got[0] == got[1] == token_of(ivan) and got[0]
    db.calendar_off(ivan)
    crowd: list[str | None] = []
    start = threading.Barrier(8)

    def press():
        start.wait()
        crowd.append(db.calendar_on(ivan))

    threads = [threading.Thread(target=press) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert len(crowd) == 8 and len(set(crowd)) == 1 and crowd[0] == token_of(ivan)


def test_the_profile_card_off_and_on():
    """Off: its title, its lead, "Uključi kalendar" (a form to
    /profil/kalendar), no address. On: "Dodaj u Google kalendar" (Google's
    page with the webcal address, a new tab), "Dodaj u kalendar na ovom
    uređaju" (webcal://), "Kopiraj link" (the script's: drawn hidden, the
    address beside it and in its read-only fallback field, hidden), the
    hint, and the two quiet actions, each asking first in its own words.
    Staff's own profile has it too."""
    ivan = make_user("ivan@test.local", plans=("grupni",))
    make_user("trener@test.local", "Tvrtko", "Vlasnik")
    c = client_for("ivan@test.local")
    off = card(c.get("/profil").text)
    assert '<h2 id="kalTitle"><span class="t">Kalendar</span></h2>' in off
    assert "Tvoji rezervirani termini mogu se sami pojavljivati" in off
    assert '<form method="post" action="/profil/kalendar" class="kal-on">' in off and "Uključi kalendar" in off
    assert "/kalendar/" not in off and "Novi link" not in off
    c.post("/profil/kalendar")
    token = token_of(ivan)
    on = unescape(card(c.get("/profil").text))
    netloc = urlsplit(config.PUBLIC_BASE_URL).netloc
    https, webcal = f"{config.PUBLIC_BASE_URL}/kalendar/{token}.ics", f"webcal://{netloc}/kalendar/{token}.ics"
    assert (f'<a class="act" href="https://calendar.google.com/calendar/r?cid={quote(webcal, safe="")}" '
            f'target="_blank" rel="noopener"><span class="t">Dodaj u Google kalendar</span></a>') in on
    assert f'<a class="act" href="{webcal}"><span class="t">Dodaj u kalendar na ovom uređaju</span></a>' in on
    assert f'id="kalCopy" data-link="{https}" hidden><span class="t">Kopiraj link</span></button>' in on
    assert f'id="kalField" type="text" value="{https}" readonly aria-label="Link kalendara" hidden>' in on
    assert '<p class="kal-say" id="kalSaid" hidden><span class="t">Link je kopiran.</span></p>' in on
    assert "U Google kalendar ga je najlakše dodati na računalu. Link je samo tvoj: tko ga ima, vidi tvoje termine." in on
    assert ('data-confirm-title="Napraviti novi link?" data-confirm="Stari link prestaje vrijediti. Kalendar ćeš '
            'morati dodati ponovno." data-confirm-cta="Napravi novi link"') in re.sub(r"\s+", " ", on)
    assert ('data-confirm-title="Isključiti kalendar?" data-confirm="Link prestaje vrijediti i kalendar se više neće '
            'osvježavati." data-confirm-cta="Isključi kalendar"') in re.sub(r"\s+", " ", on)
    assert on.count('class="act act-quiet"') == 2 and "Uključi kalendar" not in on
    t = client_for("trener@test.local")
    assert 'action="/profil/kalendar"' in card(t.get("/profil").text)
    assert location(t.post("/profil/kalendar", follow_redirects=False)) == "/profil?ok=Kalendar je uključen.#kalendar"
    owner = db.get_user_by_email("trener@test.local").id
    staff_feed = TestClient(app).get(f"/kalendar/{token_of(owner)}.ics")
    assert staff_feed.status_code == 200 and events(staff_feed.text) == []


def test_staff_acting_as_a_member_see_no_card_and_turn_nothing():
    """While staff act as a member the card is not drawn (his link is his
    secret, its consent his), not with his calendar on either, and each of
    its three writes is refused with its sentence, nothing changed. In a
    tab's view the feed's address is no page of either side: reading one
    ends nothing."""
    make_user("trener@test.local", "Tvrtko", "Vlasnik")
    ivan = make_user("ivan@test.local", plans=("grupni",))
    c = client_for("trener@test.local")
    assert c.post(f"/kao/{ivan}", follow_redirects=False).status_code == 303
    page = c.get("/profil").text
    assert card(page) == "" and "/profil/kalendar" not in page
    for path in ("/profil/kalendar", "/profil/kalendar/novi", "/profil/kalendar/iskljuci"):
        r = c.post(f"{path}?kao={ivan}", follow_redirects=False)
        assert location(r) == "/profil?error=Kalendar član uključuje sam.", path
    assert token_of(ivan) is None
    token = db.calendar_on(ivan)
    page = c.get("/profil").text
    assert card(page) == "" and token not in page
    for path in ("/profil/kalendar/novi", "/profil/kalendar/iskljuci"):
        assert location(c.post(f"{path}?kao={ivan}", follow_redirects=False)) == "/profil?error=Kalendar član uključuje sam."
    assert token_of(ivan) == token
    c.post("/kao/izlaz")
    assert c.post("/karton/clan", data={"clan": str(ivan)}, follow_redirects=False).status_code == 303
    r = c.get(f"/kalendar/{token}.ics", headers={"accept": "text/html", "sec-fetch-mode": "navigate"},
              follow_redirects=False)
    assert r.status_code == 200 and r.text.startswith("BEGIN:VCALENDAR")
    assert 'class="kao-bar"' in c.get("/karton").text                         # still in his karton's view


# ---------- the raspored ----------

def test_the_raspored_offers_the_calendar_by_the_next_termin_while_it_is_off():
    """A member with a booking: under "Tvoj sljedeći termin", in the month
    and in the week, "Termini u tvom kalendaru →" to the card; once his
    calendar is on, nothing. Never staff's (no next termin of theirs) nor
    while they act as him (the card is not there for them)."""
    make_user("trener@test.local", "Tvrtko", "Vlasnik")
    ivan = make_user("ivan@test.local", plans=("grupni",))
    booked(ivan, termin("Snaga i mobilnost", days=2))
    c = client_for("ivan@test.local")
    link = '<a class="act act-quiet nt-cal" href="/profil#kalendar"><span class="t">Termini u tvom kalendaru →</span></a>'
    for view in ({}, {"view": "week"}):
        page = c.get("/raspored", params=view).text
        nt = page.split('<section class="card next-termin"', 1)[1].split("</section>", 1)[0]
        assert link in nt, view
    mark = 'class="act act-quiet nt-cal"'
    db.calendar_on(ivan)
    assert mark not in c.get("/raspored").text
    db.calendar_off(ivan)
    t = client_for("trener@test.local")
    assert mark not in t.get("/raspored").text
    t.post(f"/kao/{ivan}")
    page = t.get("/raspored").text
    assert 'class="card next-termin"' in page and mark not in page
    sara = make_user("sara@test.local", plans=("grupni",))                    # no booking, no card, no link
    assert sara and mark not in client_for("sara@test.local").get("/raspored").text


# ---------- the privacy notice, the account, the migration ----------

def test_the_privacy_notice_says_what_the_calendar_reads():
    """/privatnost, near its list of processors: if he turns the calendar on,
    his booked termini (the title, the time, the studio's address) can be
    read through a secret link by the calendar service he adds it to."""
    html = unescape(TestClient(app).get("/privatnost").text)
    assert PRIVACY in html
    text = copy.SLOTS["pravno.privatnost.text"].default
    assert text.index("Stranica učitava fontove") < text.index(PRIVACY) < text.index("Neki od tih pružatelja")


def test_a_deleted_accounts_calendar_goes_with_it():
    """The token is the account's own column: staff delete the account
    (Korisnici) as before, its link a 404; the question's counts are as
    before (nothing of the calendar to count)."""
    owner = make_user("trener@test.local", "Tvrtko", "Vlasnik")
    ivan = make_user("ivan@test.local", plans=("grupni",))
    booked(ivan, termin("Snaga i mobilnost"))
    token = db.calendar_on(ivan)
    assert db.account_contents([ivan])[ivan] == {"bookings": 1, "memberships": 1}
    t = client_for("trener@test.local")
    r = t.post(f"/korisnici/{ivan}/obrisi", data={"potvrda": "OBRIŠI"}, follow_redirects=False)
    assert "ok=" in r.headers["location"] and db.get_user(ivan) is None and owner
    assert TestClient(app).get(f"/kalendar/{token}.ics").status_code == 404


def _migration(file: str):
    path = ROOT / "alembic" / "versions" / file
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(step) -> None:
    """A revision's upgrade() or downgrade(), run for real on qmt_test."""
    with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        step()


def test_the_migration_adds_the_token_and_takes_it_away():
    """c41e7d0a92b3, run on qmt_test as before it (users with no token, a
    member in it): the column as the model has it (64 characters, NULL),
    NULL on the account there, unique (two accounts never share one);
    downgrade drops it, the account staying; a second upgrade makes it
    again."""
    from alembic.autogenerate import compare_metadata

    mig = _migration("c41e7d0a92b3_calendar_token.py")
    assert (mig.revision, mig.down_revision) == ("c41e7d0a92b3", "b981ce74a23b")
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    with db.engine.begin() as conn:                                          # the table as before the revision
        conn.execute(sa_text("ALTER TABLE users DROP COLUMN calendar_token"))
    _run(mig.upgrade)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if "calendar_token" in repr(d)] == []
    col = {c["name"]: c for c in sa_inspect(db.engine).get_columns("users")}["calendar_token"]
    assert col["nullable"] and str(col["type"]) == "VARCHAR(64)"
    assert {"name": "uq_users_calendar_token", "column_names": ["calendar_token"]} in [
        {k: u[k] for k in ("name", "column_names")} for u in sa_inspect(db.engine).get_unique_constraints("users")]
    assert token_of(ivan) is None
    db.calendar_on(ivan)
    with pytest.raises(IntegrityError):
        with db.engine.begin() as conn:
            conn.execute(sa_text("UPDATE users SET calendar_token = (SELECT calendar_token FROM users WHERE id = :i) "
                                 "WHERE id = :a"), {"i": ivan, "a": ana})
    _run(mig.downgrade)
    assert "calendar_token" not in {c["name"] for c in sa_inspect(db.engine).get_columns("users")}
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT count(*) FROM users")).scalar() == 2
    _run(mig.upgrade)
    assert "calendar_token" in {c["name"] for c in sa_inspect(db.engine).get_columns("users")}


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
# a write's way back: the profile, its flash, at the card
BACK = re.compile(r".*/profil\?ok=[^#]+#kalendar$")
# the card's boxes against the screen: whether any reaches past the card's right edge or the screen's
INSIDE = """() => { const c = document.getElementById('kalendar').getBoundingClientRect();
  return [...document.querySelectorAll('#kalendar *')].filter(x => x.getClientRects().length)
    .map(x => x.getBoundingClientRect()).filter(r => r.right > c.right + 0.5 || r.right > innerWidth).length; }"""


def _phone(browser, server: str, email: str, width: int, theme: str):
    """A logged-in phone at `width`, its theme set, the install banner, the
    phone and the notifications reminders out of the way: (context, page,
    errors)."""
    ctx = browser.new_context(viewport={"width": width, "height": 844}, has_touch=True, is_mobile=True)
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(f"page error: {e}"))
    pg.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
    pg.goto(server + "/login")
    pg.evaluate("t => { localStorage.setItem('qmt-theme', t); localStorage.setItem('qmt-a2hs', 'installed'); "
                "localStorage.setItem('qmt-phone', String(Date.now())); "
                "localStorage.setItem('qmt-push-ask', String(Date.now())); }", theme)
    pg.fill("main input[name=email]", email)
    pg.fill("main input[name=password]", "lozinka123")
    pg.click("main button[type=submit]")
    pg.wait_for_load_state("networkidle")
    return ctx, pg, errors


def test_the_card_on_a_phone_copies_the_link_and_never_widens_the_page(server):
    """At 390 and 360px, both themes: the raspored's "Termini u tvom
    kalendaru →" under the next termin leads to the card, whose "Uključi
    kalendar" turns it on (the page back at the card, its flash said); on,
    nothing in the card reaches past it and the page never scrolls
    sideways; "Kopiraj link" puts the address on the clipboard and says
    "Link je kopiran."; where the clipboard refuses, the address stands in
    its read-only field, focused and wholly selected. "Isključi" asks first
    and turns it off. No page errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    ivan = make_user("ivan@test.local", plans=("grupni",))
    booked(ivan, termin("Snaga i mobilnost", days=2))
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in (390, 360):
            for theme in ("dark", "light"):
                db.calendar_off(ivan)
                ctx, pg, errors = _phone(browser, server, "ivan@test.local", width, theme)
                pg.add_init_script("window.copied = []; Object.defineProperty(navigator, 'clipboard', {configurable: "
                                   "true, value: {writeText: t => { if (window.refuse) return Promise.reject(new "
                                   "Error('no')); window.copied.push(t); return Promise.resolve(); }}});")
                pg.goto(server + "/raspored")
                pg.wait_for_load_state("networkidle")
                link = pg.locator(".next-termin a.nt-cal")
                if pg.evaluate(OVERFLOW) or not link.is_visible():
                    problems.append(f"{width} {theme}: the raspored's link")
                link.tap()
                pg.wait_for_url(re.compile(r".*/profil#kalendar$"))
                pg.wait_for_load_state("networkidle")
                if pg.evaluate(OVERFLOW) or pg.evaluate(INSIDE):
                    problems.append(f"{width} {theme}: the card off overflows")
                with pg.expect_navigation(url=BACK):
                    pg.locator("#kalendar .kal-on button").tap()
                pg.wait_for_load_state("networkidle")
                token = token_of(ivan)
                https = f"{config.PUBLIC_BASE_URL}/kalendar/{token}.ics"
                if not token or pg.evaluate(OVERFLOW) or pg.evaluate(INSIDE):
                    problems.append(f"{width} {theme}: the card on overflows")
                copy_btn = pg.locator("#kalCopy")
                copy_btn.tap()
                pg.wait_for_function("!document.getElementById('kalSaid').hidden")
                if pg.evaluate("window.copied") != [https] or not pg.locator("#kalField").is_hidden():
                    problems.append(f"{width} {theme}: the copy")
                pg.evaluate("window.refuse = true; document.getElementById('kalSaid').hidden = true")
                copy_btn.tap()
                pg.wait_for_function("!document.getElementById('kalField').hidden")
                sel = pg.evaluate("(() => { const f = document.getElementById('kalField'); return "
                                  "[document.activeElement === f, f.selectionStart, f.selectionEnd, f.value]; })()")
                if sel != [True, 0, len(https), https] or pg.evaluate(OVERFLOW) or pg.evaluate(INSIDE):
                    problems.append(f"{width} {theme}: the fallback {sel}")
                pg.locator("#kalendar form[action='/profil/kalendar/iskljuci'] button").tap()
                pg.wait_for_selector("#confirmDlg[open]")
                with pg.expect_navigation(url=BACK):                  # the page is at BACK already: a new load of it
                    pg.locator("#confirmGo").tap()
                if token_of(ivan) is not None or pg.locator("#kalendar .kal-on").count() != 1:   # off: the card's button back
                    problems.append(f"{width} {theme}: Isključi")
                problems += errors
                ctx.close()
        browser.close()
    assert problems == []
