"""A termin's window and the gym tablet's lock (17.12.2026).

The owner: "Okay, we built a feature where Amir can choose a particular
timeslot and see who booked the training on that time slot. What we need to
implement is a window which opens when he clicks on a particular training
slot. The purpose of this window is to show the window which would show on
each user's phone when doing a training where they track and add their
exercises, but the goal is for him to setup a tablet in the middle of the gym
and then people can use the tablet instead of their phones to track their
trainings. … On one swipe to the left or right or by selecting their names
they go to their own training … We would replace the current popup we
currently have with that." To three questions: "I want the lock", "yes that
is unavoidable IMO, everyone can see the progress of everyone else", "Yes,
the feedback note is private and should be input from their own phone".

Here: the window (staff's and a Trener's page; its names strip in the
alphabet's order, folded; "Termin"'s tools as the panel's were; a name
opening that member's training and no other's; the swipe's targets in the
page; the window's view: its scope, the Back to another name, the idle end
at the window, the record); the PIN (set twice, kept hashed, "Promijeni
PIN", five wrong ones in a row and the next tries refused for a minute, the
clock moved as the login's tests move it); the lock tried to break (every
route of the app, GET and POST, as a page and as a fetch, from the name
picker and from a member's training; the closed four; a member on no termin
of today; a termin of another day; a removed termin; a member of another of
today's termini; another member's marker; 31 idle minutes; the staff
account made a member; a logout; the member's own rights); what the lock
shows; the record; the chips' marks; the migration; and in a browser at
1024 × 768 the lock with a PIN, a name, a tick, a swipe to the next name, the
first one's pause counting on its chip, the browser's Back, the PIN, and the
picker at 390 and 360px; the Back again with the browser's back-forward cache
off (a page of before the lock from the HTTP cache).

"Today" is a termin at 00:05 Zagreb time or a few minutes after (its
training's window is open from the evening before to the end of tomorrow:
at any hour of today); "another day" is yesterday or tomorrow. Each test
holds at any hour and on any weekday.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import pathlib
import re
import threading
import time
from datetime import date, datetime, time as dtime, timedelta
from urllib.parse import unquote

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import inspect as sa_inspect, select, text as sa_text

from qmt import auth, config, copy, db
from qmt.models import ActingLog, Base, Booking, GymTraining, User
from qmt.web import app as web
from qmt.web.app import app

ROOT = pathlib.Path(__file__).resolve().parents[1]
PORT = 8137    # test_copy's server is 8111, the others' 8112 to 8133, test_raspored_uredi's 8136
PIN = "2468"
NAV = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}     # a browser's page, or a form it sends
JSON = {"Accept": "application/json"}                                   # a page's script's fetch


@pytest.fixture(autouse=True)
def clean_db(tmp_path, monkeypatch):
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    # a file a test asks /media for lands nowhere real (a developer's .env may carry live R2_* keys)
    monkeypatch.setattr(config, "MEDIA_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "R2_ACCOUNT_ID", "")
    # the PIN's throttle counts in this process's memory, as the login's
    for counted in (auth.THROTTLE_PIN, auth.THROTTLE_PIN_BLOCK, auth.THROTTLE_PIN_OUT):
        counted.clear()
    yield
    for counted in (auth.THROTTLE_PIN, auth.THROTTLE_PIN_BLOCK, auth.THROTTLE_PIN_OUT):
        counted.clear()


def make_user(email: str, name: str, role: str = "clan", plans: tuple[str, ...] = ("grupni",)) -> int:
    """An account of `role` ("clan", "trener", "admin"), verified, its
    profile complete, `plans` recorded today."""
    first, _, last = name.partition(" ")
    u = db.create_user(email, first, auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, first, last, date(1990, 1, 1), "")
    if role in ("trener", "admin"):
        assert db.set_trainer_id(u.id, True)
    if role == "admin":
        assert db.set_admin_id(u.id, True)
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303, "login failed"
    return c


def location(r) -> str:
    """A redirect's location as a person reads it."""
    return unquote(r.headers["location"]).replace("+", " ")


def locked_body(page: str) -> bool:
    """Whether a page was drawn locked (its body's data-lock)."""
    return bool(re.search(r"<body[^>]*\sdata-lock=", page))


def today_at(minute: int = 5, days: int = 0) -> datetime:
    """00:<minute> Zagreb time, `days` from today: a termin of today's
    training window is open at any hour of today."""
    return datetime.combine(config.today() + timedelta(days=days), dtime(0, minute), tzinfo=config.TZ)


def termin(starts: datetime, title: str = "Grupni trening", kind: str = "grupni", places: int | None = None) -> int:
    return db.add_oneoff_session(title, starts, 60, places, None, kind=kind)


def booked(uid: int, *sids: int) -> None:
    """His own bookings, made directly (book() refuses a termin that has begun)."""
    with db.session_scope() as s:
        for sid in sids:
            s.add(Booking(user_id=uid, session_id=sid))


def training_of(uid: int, sid: int) -> int | None:
    with db.session_scope() as s:
        return s.scalar(select(GymTraining.id).where(GymTraining.user_id == uid, GymTraining.session_id == sid))


def station(tid: int, uid: int, exercise: int, sets: int = 1, reps: int = 10, rest: int | None = None) -> int:
    """A Stanica after the training's last block, its exercise and plan (staff's write): its id."""
    bid = db.add_gym_block(tid, uid, "stanica", staff=True)
    db.set_gym_station(bid, uid, exercise, sets, reps, None, None, rest, "", staff=True)
    return bid


def blocks_of(tid: int) -> int:
    with db.session_scope() as s:
        return len(s.get(GymTraining, tid).blocks)


def session_of(c: TestClient) -> dict:
    """The client's session as the app keeps it (Starlette's signed cookie)."""
    from itsdangerous import TimestampSigner

    raw = c.cookies.get("session")
    if not raw:
        return {}
    return json.loads(base64.b64decode(TimestampSigner(str(config.SECRET_KEY)).unsign(raw.encode())))


def lock(c: TestClient, sid: int, pin: str | None = PIN):
    """"Zaključaj za dvoranu", the PIN typed twice when it is given."""
    data = {"pin": pin, "pin2": pin} if pin is not None else {}
    return c.post(f"/admin/session/{sid}/zakljucaj", data=data, follow_redirects=False)


def name(c: TestClient, sid: int, uid: int, **kw):
    """A tap on a name in a termin's window (its chip's form)."""
    return c.post(f"/admin/session/{sid}/clan/{uid}", follow_redirects=False, **kw)


def unlock(c: TestClient, pin: str = PIN, natrag: str = ""):
    return c.post("/admin/otkljucaj", data={"pin": pin, "natrag": natrag}, follow_redirects=False)


def add_block(c: TestClient, tid: int, kao: int | None, headers: dict | None = None):
    """"+ Stanica" on a training's page, its page's marker `kao`."""
    params = {"kao": str(kao)} if kao is not None else {}
    return c.post(f"/dvoranski/trening/{tid}/blok", data={"vrsta": "stanica"}, params=params,
                  headers=headers or {}, follow_redirects=False)


def strip(page: str) -> list[tuple]:
    """The names strip's chips in order: (whose: "termin" or the member's
    id, its swipe ("prev", "next", ""), whether it is the current one)."""
    nav = page[page.index('<nav class="tw-strip"'):]
    nav = nav[:nav.index("</nav>")]
    out = []
    for m in re.finditer(r'<a class="tw-chip" href="/admin/session/\d+"([^>]*)>Termin</a>'
                         r'|<form method="post" action="/admin/session/\d+/clan/(\d+)">\s*'
                         r'<button type="submit" class="tw-chip"([^>]*)>', nav):
        attrs = m.group(1) if m.group(2) is None else m.group(3)
        swipe = re.search(r'data-swipe="(\w+)"', attrs)
        out.append(("termin" if m.group(2) is None else int(m.group(2)), swipe.group(1) if swipe else "",
                    'aria-current="page"' in attrs))
    return out


def shown(html: str) -> str:
    """Some markup as it reads: tags dropped, whitespace collapsed."""
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def state() -> dict[str, str]:
    """Every table's rows, as one digest a table."""
    with db.engine.connect() as conn:
        return {t: conn.execute(sa_text(f"SELECT coalesce(md5(string_agg(x::text, '|' ORDER BY x::text)), '') "
                                        f"FROM {t} x")).scalar()
                for t in Base.metadata.tables}


def cast() -> dict:
    """Amir, an admin (staff, the lock's account), Mia a Trener; four
    members on today's termin T, their names chosen so the alphabet's order
    is folded (Čedo before Cvita); Petra on another of today's termini, T2;
    Sara on none. Each member has grupni running."""
    ids = {"amir": make_user("amir@test.local", "Amir Šoša", "admin", plans=()),
           "mia": make_user("mia@test.local", "Mia Trenerica", "trener", plans=()),
           "cvita": make_user("cvita@test.local", "Cvita Lovrić"),
           "cedo": make_user("cedo@test.local", "Čedo Anić"),
           "ana": make_user("ana@test.local", "Ana Zorić"),
           "ivan": make_user("ivan@test.local", "Ivan Horvat"),
           "petra": make_user("petra@test.local", "Petra Novak"),
           "sara": make_user("sara@test.local", "Sara Jurić")}
    ids["T"] = termin(today_at(5))
    ids["T2"] = termin(today_at(10), title="Reformer", kind="reformer", places=4)
    for who in ("cvita", "cedo", "ana", "ivan"):
        booked(ids[who], ids["T"])
    booked(ids["petra"], ids["T2"])
    return ids


# ---------- the window ----------

def test_the_window_is_staffs_its_names_in_order_and_termin_holds_the_panels_tools():
    """/admin/session/<id>, an admin's and a Trener's (a member 403, a
    guest the login): its head, "← Raspored" to the termin's week on its
    day, the lock on today's termin; the strip "Termin" first and current,
    then every booked member in the alphabet's order folded (Ana, Čedo,
    Cvita, Ivan), each whole and in his status's colour, a form to his name
    (no swipe here: a swipe is a member's training's). Under it "Termin", what the panel was:
    "Dodaj člana", the roster with "Kao član →" (his whole app, "Izađi" back
    here), "Ukloni samo ovaj termin". Another day's window: no lock, a line
    why."""
    ids = cast()
    sid = ids["T"]
    for who in ("amir@test.local", "mia@test.local"):
        page = client_for(who).get(f"/admin/session/{sid}").text
        assert '<h1 class="tw-title">00:05–01:05 · Grupni trening</h1>' in page, who
        assert "Grupni trening · 60 min · 4/8 mjesta" in page
        monday = config.today() - timedelta(days=config.today().weekday())
        assert f'href="/raspored?week={monday}&amp;day={config.today()}">← Raspored</a>' in page
        assert strip(page) == [("termin", "", True), (ids["ana"], "", False), (ids["cedo"], "", False),
                               (ids["cvita"], "", False), (ids["ivan"], "", False)], who   # a swipe: a training's
        assert '<span class="st st-active">Ana Zorić<span class="st-sr">, članarina aktivna</span></span>' in page
        assert 'data-dialog="lockDlg"' in page and 'id="lockDlg"' in page
        assert '<summary class="btn btn-sm">Dodaj člana</summary>' in page
        assert f'<input type="hidden" name="natrag" value="/admin/session/{sid}">' in page
        assert '<button type="submit" class="act act-kao">Kao član →</button>' in page
        assert "Ukloni samo ovaj termin" in page and 'class="kao-bar"' not in page and not locked_body(page)
    other = termin(today_at(5, days=1))
    page = client_for("amir@test.local").get(f"/admin/session/{other}").text
    assert 'data-dialog="lockDlg"' not in page and 'id="lockDlg"' not in page
    assert "Za dvoranu se zaključava termin današnjeg dana koji nije uklonjen." in page
    assert client_for("ana@test.local").get(f"/admin/session/{sid}").status_code == 403
    assert client_for("ana@test.local").post(f"/admin/session/{sid}/clan/{ids['ana']}").status_code == 403
    assert location(TestClient(app).get(f"/admin/session/{sid}", follow_redirects=False)) == "/login"


def test_a_name_opens_that_members_training_of_the_termin_in_the_window_and_no_others():
    """A name: his training of this termin (made the first time, staff's
    rights unlocked), drawn under the window's head and strip: his name
    large, his chip current, no "Gledaš kao" strip, the page's marker his,
    "← Natrag" the window; the swipe's targets his neighbours, the first
    name's previous "Termin". Each name its own member's training; a name
    off the termin (Petra, Sara), staff's (Amir) or nobody's opens none.
    The entry is a row of the record, as every entry."""
    ids = cast()
    sid, t = ids["T"], client_for("amir@test.local")
    r = name(t, sid, ids["ana"])
    tid = training_of(ids["ana"], sid)
    assert tid is not None and location(r) == f"/dvoranski/trening/{tid}"
    page = t.get(location(r)).text
    assert '<p class="tw-who"><span class="st st-active">Ana Zorić' in page
    assert f'data-kao="{ids["ana"]}"' in page and re.search(r"<body[^>]* data-tw>", page) and 'class="kao-bar"' not in page
    assert f'<a class="act act-quiet" href="/admin/session/{sid}">' in page          # "← Natrag": the window
    assert strip(page) == [("termin", "prev", False), (ids["ana"], "", True), (ids["cedo"], "next", False),
                           (ids["cvita"], "", False), (ids["ivan"], "", False)]
    assert session_of(t)["as_scope"] == "termin" and session_of(t)["as_termin"] == sid
    r = name(t, sid, ids["cvita"], params={"kao": ids["ana"]})                     # from Ana's page: her marker
    assert location(r) == f"/dvoranski/trening/{training_of(ids['cvita'], sid)}"
    assert strip(t.get(location(r)).text)[2:5] == [(ids["cedo"], "prev", False), (ids["cvita"], "", True),
                                                    (ids["ivan"], "next", False)]
    r = t.get(f"/dvoranski/trening/{tid}", headers=NAV, follow_redirects=False)    # Ana's: Cvita's view, so the window
    assert location(r) == f"/admin/session/{sid}" and "as_user_id" not in session_of(t)
    for who in ("petra", "sara", "amir"):
        r = name(t, sid, ids[who])
        assert location(r) == f"/admin/session/{sid}" and training_of(ids[who], sid) is None, who
    assert t.post(f"/admin/session/999999999/clan/{ids['ana']}").status_code == 404
    rows, _ = db.acting_log()
    assert [(x.member_id, x.path) for x in rows][-2:] == [(ids["cvita"], f"/admin/session/{sid}/clan/{ids['cvita']}"),
                                                          (ids["ana"], f"/admin/session/{sid}/clan/{ids['ana']}")]


def test_the_windows_view_is_his_training_of_that_termin_alone():
    """In the window's view the request is the member's on his training of
    THAT termin alone (its page and writes, /dvoranski/termin/<it>, /media);
    a tick there is a row of the record, the marker asked, as acting is.
    The window's own routes ("Termin", another name) end or move the view,
    no flash; another of his pages ends it as a tab's view ends; the
    browser's Back to another name's training goes to the window; idle 31
    minutes, the next request runs nothing and goes back to the window."""
    ids = cast()
    sid, t = ids["T"], client_for("amir@test.local")
    plank = db.create_exercise("Plank")
    tid = db.gym_training_for(ids["ivan"], sid, staff=True)
    bid = station(tid, ids["ivan"], plank, sets=2)
    other = db.gym_training_for(ids["ana"], sid, staff=True)
    name(t, sid, ids["ivan"])
    data = {"polja": "reps,kg", "rows": "1", "reps_1": "10", "kg_1": ""}
    r = t.post(f"/dvoranski/trening/{tid}/blok/{bid}/odradeno", data=data, headers={**JSON, "X-QMT-Kao": str(ids["ivan"])})
    assert r.json()["ok"] and r.json()["mark"] == "1/2"
    rows, _ = db.acting_log()
    assert (rows[0].member_id, rows[0].path, rows[0].status) == (ids["ivan"], f"/dvoranski/trening/{tid}/blok/{bid}/odradeno", 200)
    r = t.post(f"/dvoranski/trening/{tid}/blok/{bid}/odradeno", data=data, headers=JSON, follow_redirects=False)
    assert r.status_code == 303 and location(r).startswith(f"/admin/session/{sid}?error=")   # no marker: nothing
    name(t, sid, ids["ivan"])
    assert location(t.get(f"/dvoranski/termin/{sid}", follow_redirects=False)) == f"/dvoranski/trening/{tid}"
    r = t.get(f"/dvoranski/trening/{other}", headers=NAV, follow_redirects=False)        # Back to Ana's
    assert location(r) == f"/admin/session/{sid}" and "as_user_id" not in session_of(t)
    name(t, sid, ids["ivan"])
    r = t.get("/clanarine", headers=NAV, follow_redirects=False)
    assert location(r) == "/clanarine?ok=Izašao/la si iz pregleda člana." and "as_user_id" not in session_of(t)
    name(t, sid, ids["ivan"])
    page = t.get(f"/admin/session/{sid}").text                                   # "Termin": no flash
    assert "as_user_id" not in session_of(t) and "Izašao" not in page and strip(page)[0] == ("termin", "", True)
    name(t, sid, ids["ivan"])
    later = time.time() + 31 * 60
    with pytest.MonkeyPatch.context() as m:
        m.setattr(web, "_clock", lambda: later)
        r = t.get(f"/dvoranski/trening/{tid}", headers=NAV, follow_redirects=False)
    assert location(r) == f"/admin/session/{sid}?error=Pregled kao član je istekao — odaberi člana ponovno."
    assert "as_user_id" not in session_of(t)


# ---------- the PIN ----------

def test_the_pin_is_set_twice_kept_hashed_changed_and_unlocks_and_nothing_of_it_is_in_the_session():
    """The first lock asks the PIN twice (4 digits, alike: each refusal its
    sentence in the dialog); the row keeps a bcrypt hash, never the digits;
    the session holds the lock (the account's id, the termin), nothing of
    the PIN. A later lock asks nothing; "Promijeni PIN" takes a new one
    twice; the old one opens nothing, the new one does, back to "Termin"."""
    ids = cast()
    sid, t = ids["T"], client_for("amir@test.local")
    for pin, pin2, said in (("12a4", "12a4", web.PIN_SHAPE), ("123", "123", web.PIN_SHAPE),
                            ("1234", "4321", web.PIN_TWICE), ("", "", web.PIN_SHAPE)):
        r = t.post(f"/admin/session/{sid}/zakljucaj", data={"pin": pin, "pin2": pin2}, follow_redirects=False)
        assert location(r) == f"/admin/session/{sid}?zakljucaj=1&error={said}" and "lock" not in session_of(t)
    page = t.get(location(r)).text
    assert f'<p class="tw-err" role="alert">{said}</p>' in page and '<dialog id="lockDlg"' in page
    assert location(lock(t, sid)) == f"/admin/session/{sid}"
    with db.session_scope() as s:
        stored = s.get(User, ids["amir"]).tablet_pin
    assert stored.startswith("$2") and PIN not in stored and auth.verify_password(PIN, stored)
    kept = session_of(t)
    assert (kept["lock"], kept["lock_termin"]) == (ids["amir"], sid)
    assert PIN not in json.dumps(kept) and stored not in json.dumps(kept)
    r = unlock(t, PIN)
    assert location(r) == f"/admin/session/{sid}?ok=Tablet je otključan." and "lock" not in session_of(t)
    page = t.get(f"/admin/session/{sid}").text
    assert 'id="lockPin"' not in page and "Promijeni PIN" in page                 # set: asked no more
    assert location(lock(t, sid, pin=None)) == f"/admin/session/{sid}" and session_of(t)["lock"] == ids["amir"]
    assert location(unlock(t)) == f"/admin/session/{sid}?ok=Tablet je otključan."
    r = t.post(f"/admin/session/{sid}/pin", data={"pin": "1357", "pin2": "7531"}, follow_redirects=False)
    assert location(r) == f"/admin/session/{sid}?zakljucaj=1&promijeni=1&error={web.PIN_TWICE}"
    r = t.post(f"/admin/session/{sid}/pin", data={"pin": "1357", "pin2": "1357"}, follow_redirects=False)
    assert location(r) == f"/admin/session/{sid}?ok=PIN je promijenjen."
    lock(t, sid, pin=None)
    assert location(unlock(t, PIN)).endswith("?otkljucaj=1&pin=pogresan") and session_of(t)["lock"]
    assert location(unlock(t, "1357")) == f"/admin/session/{sid}?ok=Tablet je otključan."


def test_five_wrong_pins_in_a_row_and_every_try_is_refused_for_a_minute(monkeypatch):
    """Four wrong, then the right one: it opens (it forgets the wrong ones:
    they count in a row). Five wrong in a row: the sixth is refused though it
    is right, and so is any other for a minute; after its minute the right
    one opens. The clocks moved, as the login's tests move theirs."""
    ids = cast()
    sid, t = ids["T"], client_for("amir@test.local")
    now = [1000.0]
    monkeypatch.setattr(auth.THROTTLE_PIN, "clock", lambda: now[0])
    monkeypatch.setattr(auth.THROTTLE_PIN_BLOCK, "clock", lambda: now[0])
    lock(t, sid)
    page = f"/admin/session/{sid}"
    for _ in range(4):
        assert location(unlock(t, "0000", natrag=page)) == page + "?otkljucaj=1&pin=pogresan"
    assert location(unlock(t)) == page + "?ok=Tablet je otključan."
    lock(t, sid, pin=None)
    for _ in range(5):
        now[0] += 1
        assert location(unlock(t, "0000", natrag=page)) == page + "?otkljucaj=1&pin=pogresan"
    now[0] += 1
    assert location(unlock(t, natrag=page)) == page + "?otkljucaj=1&pin=cekaj" and session_of(t)["lock"]
    now[0] += auth.PIN_BLOCK_S - 2
    assert location(unlock(t, natrag=page)) == page + "?otkljucaj=1&pin=cekaj"
    assert "Previše pogrešnih PIN-ova — pokušaj ponovno za minutu." in t.get(page + "?otkljucaj=1&pin=cekaj").text
    now[0] += 2
    assert location(unlock(t, natrag=page)) == page + "?ok=Tablet je otključan." and "lock" not in session_of(t)
    assert (auth.PIN_FAILS, auth.PIN_BLOCK_S, auth.PIN_DIGITS) == (5, 60, 4)


def test_ten_wrong_pins_in_a_row_end_the_session_and_the_right_one_forgets_them(monkeypatch):
    """Five tries a minute would be every PIN in a day and a half of the
    gym's hours, and behind the lock is the admin's account (Fable's review,
    17.12.2026): the account's tenth wrong PIN in a row ends the session
    whole, the login page saying why, and the tablet is nobody's until its
    account logs in again. A right PIN in between forgets the wrong ones: nine
    wrong, the right one, nine wrong again and the lock still holds."""
    ids = cast()
    sid, t = ids["T"], client_for("amir@test.local")
    now = [1000.0]
    for counted in (auth.THROTTLE_PIN, auth.THROTTLE_PIN_BLOCK, auth.THROTTLE_PIN_OUT):
        monkeypatch.setattr(counted, "clock", lambda: now[0])
    page = f"/admin/session/{sid}"

    def wrong(n: int) -> list[str]:
        """`n` wrong PINs, each after the minute a fifth one costs: where each led."""
        led = []
        for _ in range(n):
            now[0] += auth.PIN_BLOCK_S + 1
            led.append(location(unlock(t, "0000", natrag=page)))
        return led

    lock(t, sid)
    assert set(wrong(auth.PIN_OUT - 1)) == {page + "?otkljucaj=1&pin=pogresan"} and session_of(t)["lock"]
    now[0] += auth.PIN_BLOCK_S + 1
    assert location(unlock(t)) == page + "?ok=Tablet je otključan."            # the right one: the nine forgotten
    lock(t, sid, pin=None)
    assert set(wrong(auth.PIN_OUT - 1)) == {page + "?otkljucaj=1&pin=pogresan"} and session_of(t)["lock"]
    [last] = wrong(1)                                                         # the tenth in a row
    assert last == "/login?error=" + web.PIN_OUT and auth.PIN_OUT == 10
    assert session_of(t) == {}                                                # no lock, no account: a logout
    assert location(t.get(page, headers=NAV, follow_redirects=False)).startswith("/login")
    assert web.PIN_OUT in t.get(last).text
    again = client_for("amir@test.local")                                     # its account logs in again: unlocked, its PIN as it was
    assert "lock" not in session_of(again) and again.get(page).status_code == 200
    lock(again, sid, pin=None)
    now[0] += auth.PIN_BLOCK_S + 1                                            # the tenth was a fifth in a row too: its minute
    assert location(unlock(again)) == page + "?ok=Tablet je otključan."


def test_in_the_lock_media_is_an_exercises_clip_of_his_training_and_never_his_kartons_file():
    """The guard lets /media through for the member whose training is on
    screen ("Kako se izvodi"). His karton's files are his own by /media's
    rule, so the tablet would serve them to whoever knew a name (Fable's
    review, 17.12.2026): in the lock /media answers 404 for every file but
    the clip of an exercise in one of his gym trainings. Unlocked, and on
    his own phone, his file is his as ever."""
    ids = cast()
    sid, c = ids["T"], client_for("amir@test.local")
    config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    for stored in ("plank-clip.mp4", "druga-vjezba.mp4", "napredak-ana.jpg"):
        (config.MEDIA_DIR / stored).write_bytes(b"x" * 64)
    plank = db.create_exercise("Plank")
    other = db.create_exercise("Sklek")
    with db.session_scope() as s:
        from qmt.models import Exercise
        s.get(Exercise, plank).video, s.get(Exercise, other).video = "plank-clip.mp4", "druga-vjezba.mp4"
    assert db.set_photo(ids["ana"], config.today().replace(day=1), "napredak-ana.jpg") is None
    assert db.file_owner("napredak-ana.jpg") == ids["ana"]
    tid = db.gym_training_for(ids["ana"], sid, staff=True)
    station(tid, ids["ana"], plank)
    hers = client_for("ana@test.local")
    assert hers.get("/media/napredak-ana.jpg").status_code == 200             # on her own phone: hers
    lock(c, sid)
    name(c, sid, ids["ana"])
    assert c.get("/media/plank-clip.mp4").status_code == 200                  # her training's exercise: its clip
    assert c.get("/media/napredak-ana.jpg").status_code == 404                # her karton's photo: never on the tablet
    assert c.get("/media/druga-vjezba.mp4").status_code == 404                # an exercise that is in none of her trainings
    assert location(unlock(c)).endswith("?ok=Tablet je otključan.")
    assert c.get("/media/napredak-ana.jpg").status_code == 200                # unlocked: staff see a member's file, as ever


# ---------- the lock, tried to break ----------

FREE = web._ACTING_FREE


def walk(c: TestClient, ids: dict, fill: dict, before, runs: set) -> list[str]:
    """Every route of the app, GET as a page and as a fetch, POST as a form
    and as a fetch (each with the marker of the view's member, Ana), its
    parameters `fill`ed, `before` run before each request (the view or the
    picker as it was): what each answers, checked against the lock. A route
    of `runs` (method, its path as the router names it) may run; any other
    must be refused, a page asked for to the name picker (303), a form with
    ?odbijeno=1, anything else a bare 403. The answers that are not so, as
    lines."""
    home, wrong = f"/admin/session/{ids['T']}", []
    for route in app.routes:
        if not isinstance(route, APIRoute) or route.path == "/logout":
            continue
        path = re.sub(r"\{(\w+)(?::\w+)?\}", lambda m: str(fill.get(m.group(1), 1)), route.path)
        for method in sorted(route.methods & {"GET", "POST"}):
            for headers in (NAV, {}):
                before()
                if method == "GET":
                    r = c.get(path, headers=headers, follow_redirects=False)
                else:
                    r = c.post(path, data={}, params={"kao": str(ids["ana"])}, headers=headers, follow_redirects=False)
                where, ran = r.headers.get("location", ""), (method, route.path) in runs
                refused = ((r.status_code == 403 and r.content == b"")
                           or (r.status_code == 303 and headers and where == home + ("?odbijeno=1" if method == "POST" else "")))
                if path.startswith(FREE):
                    continue
                if not ran and not refused:
                    wrong.append(f"{method} {path} {'page' if headers else 'fetch'}: {r.status_code} {where}")
                if r.status_code == 200 and re.search(r"[a-z]+@test\.local|class=\"st st-", r.text):
                    wrong.append(f"{method} {path}: an email or a status colour in the lock")
    return wrong


def test_every_route_of_the_app_in_the_lock_runs_nothing_but_the_locks_list():
    """The lock walked whole (as tests/test_uloge.py walks the routes): with
    a locked session, from the name picker and from Ana's training (her view,
    her marker on every write), every route GET and POST, as a page and as a
    fetch. Its parameters naming what is not hers (another day's termin,
    Ivan's training, Ivan): nothing runs but the lock's own pages (the day's
    termini) and its door (a wrong PIN: the picker), a page asked for goes
    to the picker, a form to it with its sentence, anything else a bare 403;
    no row changes, the record none. Its parameters naming her own (today's
    termin, her training of it, Ana): exactly the lock's list runs: the
    picker and a name, the day's termini, the PIN's door, and in her view
    her training's page, its writes but the osvrt, its deletion,
    "Isprazni trening" and its date, the termin's way into it and /media."""
    ids = cast()
    sid, c = ids["T"], client_for("amir@test.local")
    tomorrow = termin(today_at(5, days=1))
    booked(ids["ana"], tomorrow)
    ana_tid = db.gym_training_for(ids["ana"], sid, staff=True)
    ivan_tid = db.gym_training_for(ids["ivan"], sid, staff=True)
    station(ana_tid, ids["ana"], db.create_exercise("Plank"))
    lock(c, sid)

    def view():
        name(c, sid, ids["ana"])

    def picker():
        c.get(f"/admin/session/{sid}")

    theirs = {"session_id": tomorrow, "training_id": ivan_tid, "user_id": ids["ivan"], "member_id": ids["ivan"],
              "day": config.today().isoformat(), "name": "x.jpg", "key": "hero.kicker", "plan": "grupni",
              "tier": "start", "section": "trening"}
    lock_pages = {("GET", "/admin/danas"), ("GET", "/admin/session/{session_id}"),
                  ("POST", "/admin/session/{session_id}/clan/{user_id}"), ("POST", "/admin/otkljucaj")}
    before = state()
    assert walk(c, ids, theirs, view, lock_pages | {("GET", "/media/{name}")}) == []
    assert walk(c, ids, theirs, picker, lock_pages) == []
    assert state() == before
    auth.THROTTLE_PIN.clear(), auth.THROTTLE_PIN_OUT.clear()     # the walks' wrong PINs
    hers = {**theirs, "session_id": sid, "training_id": ana_tid, "user_id": ids["ana"], "member_id": ids["ana"]}
    training = {(m, r.path) for r in app.routes if isinstance(r, APIRoute) for m in r.methods & {"GET", "POST"}
                if r.path == "/dvoranski/termin/{session_id}" or r.path.startswith("/dvoranski/trening/{training_id}")
                or r.path == "/media/{name}"}
    closed = {(m, f"/dvoranski/trening/{{training_id}}/{what}") for m in ("GET", "POST")
              for what in ("osvrt", "obrisi", "isprazni", "datum")}
    assert closed - training <= {("GET", "/dvoranski/trening/{training_id}/obrisi"),
                                 ("GET", "/dvoranski/trening/{training_id}/isprazni"),
                                 ("GET", "/dvoranski/trening/{training_id}/datum")}
    assert walk(c, ids, hers, view, lock_pages | (training - closed)) == []
    auth.THROTTLE_PIN.clear(), auth.THROTTLE_PIN_OUT.clear()
    assert walk(c, ids, hers, picker, lock_pages) == []
    rows, _ = db.acting_log()
    assert [x.path for x in rows] == [f"/admin/session/{sid}/zakljucaj"]       # the lock's own, no write's


def test_the_lock_closes_the_osvrt_the_trainings_deletion_isprazni_and_its_date():
    """Her own, in her view, with her marker: the osvrt (its page and its
    save), the training's deletion, "Isprazni trening" and its date run
    nothing: a page goes to the picker, a form with the sentence, a fetch a
    bare 403. Her page says where "Završi trening" stood that the osvrt is
    written on her phone, and shows no saved osvrt, no "Isprazni trening"."""
    ids = cast()
    sid, c = ids["T"], client_for("amir@test.local")
    tid = db.gym_training_for(ids["ana"], sid, staff=True)
    station(tid, ids["ana"], db.create_exercise("Plank"), sets=2)
    db.finish_gym_training(tid, ids["ana"], 7, None, "Bilješka koju vidi samo ona", staff=True)
    lock(c, sid)
    name(c, sid, ids["ana"])
    page = c.get(f"/dvoranski/trening/{tid}").text
    assert copy.SLOTS["tablet.osvrt"].default in page and f"/dvoranski/trening/{tid}/osvrt" not in page
    assert "Bilješka koju vidi samo ona" not in page and "napor 7/10" not in page
    assert f'action="/dvoranski/trening/{tid}/isprazni"' not in page
    assert f'<span class="t">{copy.SLOTS["gym.foot.empty"].default}</span>' not in page
    before = state()
    home = f"/admin/session/{sid}"
    assert location(c.get(f"/dvoranski/trening/{tid}/osvrt", headers=NAV, follow_redirects=False)) == home
    for what in ("osvrt", "obrisi", "isprazni", "datum"):
        r = c.post(f"/dvoranski/trening/{tid}/{what}", data={"effort": "3", "day": config.today().isoformat()},
                   params={"kao": ids["ana"]}, headers=NAV, follow_redirects=False)
        assert location(r) == home + "?odbijeno=1", what
        name(c, sid, ids["ana"])
        r = c.post(f"/dvoranski/trening/{tid}/{what}", data={"effort": "3"}, headers={"X-QMT-Kao": str(ids["ana"])},
                   follow_redirects=False)
        assert (r.status_code, r.content) == (403, b""), what
    assert state() == before
    assert copy.SLOTS["tablet.refused"].default in c.get(home + "?odbijeno=1").text


def test_the_lock_holds_to_todays_termini_their_members_and_each_ones_own_training():
    """A member booked on no termin of today (Sara, tomorrow's): no name,
    no training. A termin of another day, and a removed one of today: no
    window (the day's termini), no name, her training of it refused though
    her view is on. A member of another of today's termini (Petra): the
    tablet moves there, and her training of THAT termin runs; hers of
    another day and one of hers outside a termin do not. A write that
    carries another member's marker runs nothing."""
    ids = cast()
    sid, c = ids["T"], client_for("amir@test.local")
    tomorrow, yesterday = termin(today_at(5, days=1)), termin(today_at(5, days=-1))
    removed = termin(today_at(20))
    db.set_session_canceled(removed, True)
    booked(ids["sara"], tomorrow)
    booked(ids["ana"], tomorrow, yesterday, removed)
    booked(ids["petra"], tomorrow)
    ana_other = {x: db.gym_training_for(ids["ana"], x, staff=True) for x in (tomorrow, yesterday)}
    petra_tomorrow = db.gym_training_for(ids["petra"], tomorrow, staff=True)
    petra_outside = db.add_gym_outside(ids["petra"], config.today())
    sara_tomorrow = db.gym_training_for(ids["sara"], tomorrow, staff=True)
    lock(c, sid)
    home = f"/admin/session/{sid}"
    assert location(name(c, sid, ids["sara"])) == home and "as_user_id" not in session_of(c)
    assert location(c.get(f"/dvoranski/trening/{sara_tomorrow}", headers=NAV, follow_redirects=False)) == home
    for other in (tomorrow, yesterday, removed):
        assert location(c.get(f"/admin/session/{other}", follow_redirects=False)) == "/admin/danas", other
        assert location(name(c, other, ids["ana"])) == "/admin/danas", other
    name(c, sid, ids["ana"])
    for other, tid in ana_other.items():
        assert location(c.get(f"/dvoranski/trening/{tid}", headers=NAV, follow_redirects=False)) == home, other
        assert add_block(c, tid, ids["ana"]).status_code == 403
    assert c.get(f"/admin/session/{ids['T2']}").status_code == 200 and session_of(c)["lock_termin"] == ids["T2"]
    r = name(c, ids["T2"], ids["petra"])
    tid = training_of(ids["petra"], ids["T2"])
    assert location(r) == f"/dvoranski/trening/{tid}" and c.get(location(r)).status_code == 200
    assert location(add_block(c, tid, ids["petra"], NAV)) == f"/dvoranski/trening/{tid}?blok={blocks_and_last(tid)}"
    T2 = f"/admin/session/{ids['T2']}"
    for other in (petra_tomorrow, petra_outside):
        assert location(c.get(f"/dvoranski/trening/{other}", headers=NAV, follow_redirects=False)) == T2
        assert add_block(c, other, ids["petra"]).status_code == 403 and blocks_of(other) == 0
    before = blocks_of(tid)
    r = add_block(c, tid, ids["ana"], NAV)                                       # Ana's marker on Petra's view
    assert location(r) == T2 + "?odbijeno=1" and blocks_of(tid) == before
    name(c, ids["T2"], ids["petra"])
    assert add_block(c, tid, ids["ana"]).status_code == 403 and blocks_of(tid) == before


def blocks_and_last(tid: int) -> int:
    """The id of a training's last block."""
    with db.session_scope() as s:
        return s.get(GymTraining, tid).blocks[-1].id


def test_the_lock_never_ends_by_idleness_and_ends_whole_with_its_account_or_a_logout():
    """31 idle minutes (the clock moved): still locked, still confined, her
    view still hers (a write runs). The lock's account made a member while
    locked: the session cleared whole, the request to the front page, the
    window then a guest's (the login). A logout: the session gone too."""
    ids = cast()
    sid, c = ids["T"], client_for("amir@test.local")
    tid = db.gym_training_for(ids["ana"], sid, staff=True)
    lock(c, sid)
    name(c, sid, ids["ana"])
    later = time.time() + 31 * 60
    with pytest.MonkeyPatch.context() as m:
        m.setattr(web, "_clock", lambda: later)
        assert location(c.get("/clanarine", headers=NAV, follow_redirects=False)) == f"/admin/session/{sid}"
        assert c.get(f"/dvoranski/trening/{tid}").status_code == 200
        assert location(add_block(c, tid, ids["ana"], NAV)).startswith(f"/dvoranski/trening/{tid}?blok=")
        assert session_of(c)["lock"] == ids["amir"]
    assert db.set_trainer_id(ids["amir"], False)                                 # made a member, admin rights gone too
    r = c.get(f"/dvoranski/trening/{tid}", headers=NAV, follow_redirects=False)
    assert location(r) == "/" and session_of(c) == {}
    assert location(c.get(f"/admin/session/{sid}", follow_redirects=False)) == "/login"
    assert db.set_trainer_id(ids["amir"], True)
    c = client_for("amir@test.local")
    lock(c, sid, pin=None)
    r = c.post("/logout", follow_redirects=False)
    assert location(r) == "/?prijava=1" and session_of(c) == {}
    assert location(c.get(f"/admin/session/{sid}", follow_redirects=False)) == "/login"


def test_in_the_lock_the_rights_are_the_members_own(monkeypatch):
    """With her training's window not open yet (rule 1; db.gym_window moved
    a day ahead): in the lock her page is as she sees it before it opens
    (no form, rule 2's sentence) and a write is refused, nothing changed;
    unlocked, staff in the window write it, as staff may at any time."""
    ids = cast()
    sid, c = ids["T"], client_for("amir@test.local")
    tid = db.gym_training_for(ids["ana"], sid, staff=True)
    later = datetime.now(config.TZ) + timedelta(days=1)
    monkeypatch.setattr(db, "gym_window", lambda starts_at: (later, later + timedelta(days=1)))
    lock(c, sid)
    name(c, sid, ids["ana"])
    page = c.get(f"/dvoranski/trening/{tid}").text
    assert db.gym_opens_text() in page and f'action="/dvoranski/trening/{tid}/blok"' not in page
    r = add_block(c, tid, ids["ana"], NAV)
    assert location(r) == f"/dvoranski/trening/{tid}?error={db.GYM_CLOSED}" and blocks_of(tid) == 0
    unlock(c)
    name(c, sid, ids["ana"])
    assert f'action="/dvoranski/trening/{tid}/blok"' in c.get(f"/dvoranski/trening/{tid}").text
    assert location(add_block(c, tid, ids["ana"], NAV)).startswith(f"/dvoranski/trening/{tid}?blok=")
    assert blocks_of(tid) == 1


# ---------- what the lock shows, the record, the chips ----------

def test_what_the_lock_shows_plain_names_no_email_no_colour_no_termin_and_the_days_termini():
    """The picker: the sentence, the names as large buttons, "Ana Z." (two
    alike told apart by their whole last names: Ivan Horvat and Ivan
    Hrstić), no email, no status colour, no "Termin", no bar, no bubble, no
    editor; "Termini danas" and "Otključaj". Her training in the lock: the
    strip of plain names without "Termin", hers current, her name large and
    plain. The day's termini: today's not removed, each its time, its title,
    how many on it, the one the tablet stands on marked; a termin with
    nobody says so; a day with none says so."""
    ids = cast()
    hrstic = make_user("hrstic@test.local", "Ivan Hrstić")
    sid = ids["T"]
    booked(hrstic, sid)
    removed = termin(today_at(20), title="Uklonjeni")
    db.set_session_canceled(removed, True)
    empty = termin(today_at(25), title="Prazni")
    c = client_for("amir@test.local")
    lock(c, sid)
    page = c.get(f"/admin/session/{sid}").text
    assert copy.SLOTS["tablet.pick"].default in page
    names = re.findall(r'<button type="submit" class="tw-pbtn"[^>]*><span class="tw-pn">([^<]+)</span>', page)
    assert names == ["Ana Z.", "Čedo A.", "Cvita L.", "Ivan Horvat", "Ivan Hrstić"]
    # the markup, not the words: base.html's styles name .st-sr in a comment
    assert not re.search(r"@test\.local", page) and 'class="st st-' not in page and 'class="st-sr"' not in page
    assert ">Termin</a>" not in page and '<header class="topbar' not in page and 'id="chatFab"' not in page
    assert 'id="copyToggle"' not in page and '<nav class="tw-strip"' not in page
    assert '<a class="act" href="/admin/danas">Termini danas</a>' in page and 'data-dialog="pinDlg"' in page
    assert locked_body(page) and 'id="lockDlg"' not in page
    r = name(c, sid, ids["ana"])
    tr = c.get(location(r)).text
    assert strip(tr) == [(ids["ana"], "", True), (ids["cedo"], "next", False), (ids["cvita"], "", False),
                         (ids["ivan"], "", False), (hrstic, "", False)]
    assert '<p class="tw-who">Ana Z.</p>' in tr and not re.search(r"@test\.local", tr)
    assert 'class="st st-' not in tr and 'class="st-sr"' not in tr
    assert '<header class="topbar' not in tr and 'class="kao-bar"' not in tr and ">Termin</a>" not in tr
    danas = c.get("/admin/danas").text
    rows = re.findall(r'<a class="tw-day" href="/admin/session/(\d+)"( aria-current="page")?>'
                      r'<span class="tw-day-t">([^<]+)</span><span class="tw-day-n">([^<]+)</span>'
                      r'<span class="tw-day-c">([^<]+)</span>', danas)
    assert [(int(i), bool(cur), when, title, n) for i, cur, when, title, n in rows] == [
        (sid, True, "00:05–01:05", "Grupni trening", "5/8"), (ids["T2"], False, "00:10–01:10", "Reformer", "1/4"),
        (empty, False, "00:25–01:25", "Prazni", "0/8")]
    assert copy.SLOTS["tablet.nobody"].default in c.get(f"/admin/session/{empty}").text
    for t in (sid, ids["T2"], empty):
        db.set_session_canceled(t, True)
    assert copy.SLOTS["tablet.none_today"].default in c.get("/admin/danas").text
    assert location(c.get(f"/admin/session/{sid}", follow_redirects=False)) == "/admin/danas"


def test_the_record_one_row_at_the_lock_one_at_the_unlock_none_for_a_write_in_it():
    """The lock and the unlock, one row each (who, when; as nobody: "—"); a
    tap on a name and a tick in the lock, none; unlocked, a name and a tick
    in the window a row each, as acting always was."""
    ids = cast()
    sid, c = ids["T"], client_for("amir@test.local")
    tid = db.gym_training_for(ids["ana"], sid, staff=True)
    bid = station(tid, ids["ana"], db.create_exercise("Plank"), sets=2)
    data = {"polja": "reps,kg", "rows": "1", "reps_1": "10", "kg_1": ""}
    lock(c, sid)
    name(c, sid, ids["ana"])
    r = c.post(f"/dvoranski/trening/{tid}/blok/{bid}/odradeno", data=data, headers={**JSON, "X-QMT-Kao": str(ids["ana"])})
    assert r.json()["ok"]
    unlock(c)
    rows, _ = db.acting_log()
    assert [(x.actor_id, x.member_id, x.member_name, x.method, x.path, x.status) for x in reversed(rows)] == [
        (ids["amir"], None, "—", "POST", f"/admin/session/{sid}/zakljucaj", 303),
        (ids["amir"], None, "—", "POST", "/admin/otkljucaj", 303)]
    name(c, sid, ids["ana"])
    c.post(f"/dvoranski/trening/{tid}/blok/{bid}/odradeno", data=data, headers={**JSON, "X-QMT-Kao": str(ids["ana"])})
    rows, _ = db.acting_log()
    assert [(x.member_id, x.path) for x in rows[:2]] == [(ids["ana"], f"/dvoranski/trening/{tid}/blok/{bid}/odradeno"),
                                                         (ids["ana"], f"/admin/session/{sid}/clan/{ids['ana']}")]
    owner = make_user("trener@test.local", "Tvrtko Vlasnik", plans=())
    assert owner and "—" in client_for("trener@test.local").get("/kao/zapisi").text


def test_each_chip_says_how_its_training_stands():
    """Nothing while no set is saved (no training; blocks and no tick),
    "1/2" for one block done of two, "✓" when every block is done: on the
    window's strip and on the locked picker's buttons."""
    ids = cast()
    sid = ids["T"]
    plank = db.create_exercise("Plank")
    half = db.gym_training_for(ids["cedo"], sid, staff=True)
    first = station(half, ids["cedo"], plank)
    station(half, ids["cedo"], plank)
    db.save_gym_done(first, ids["cedo"], [{"reps": 10, "kg": 20.0}], staff=True)
    whole = db.gym_training_for(ids["cvita"], sid, staff=True)
    db.save_gym_done(station(whole, ids["cvita"], plank), ids["cvita"], [{"reps": 10, "kg": 20.0}], staff=True)
    station(db.gym_training_for(ids["ivan"], sid, staff=True), ids["ivan"], plank)
    c = client_for("amir@test.local")
    page = c.get(f"/admin/session/{sid}").text
    marks = dict(re.findall(r'action="/admin/session/\d+/clan/(\d+)">\s*<button[^>]*>(.*?)</button>', page, re.S))
    said = {int(k): re.findall(r'<span class="tw-mark[^"]*">([^<]+)</span>', v) for k, v in marks.items()}
    assert said == {ids["ana"]: [], ids["cedo"]: ["1/2"], ids["cvita"]: ["✓"], ids["ivan"]: []}
    assert '<span class="tw-mark ok">✓</span>' in page
    lock(c, sid)
    picker = c.get(f"/admin/session/{sid}").text
    assert '<span class="tw-mark">1/2</span>' in picker and '<span class="tw-mark ok">✓</span>' in picker
    assert f'data-rest-key="qmt-gym-rest-{half}"' in picker and "qmt-gym-rest-None" not in picker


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


def test_the_migration_adds_the_pins_column_and_takes_it_away():
    """c4e8a1f05b37 after b7d41c9e2a60, run on qmt_test as before it: the
    column as the model has it (nullable, no value); downgrade drops it, the
    accounts staying; upgraded again."""
    from alembic.autogenerate import compare_metadata

    mig = _migration("c4e8a1f05b37_users_tablet_pin.py")
    assert (mig.revision, mig.down_revision) == ("c4e8a1f05b37", "b7d41c9e2a60")
    uid = make_user("amir@test.local", "Amir Šoša", "admin", plans=())
    with db.engine.begin() as conn:
        conn.execute(sa_text("ALTER TABLE users DROP COLUMN tablet_pin"))
    _run(mig.upgrade)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if "tablet_pin" in repr(d)] == []
    col = {c["name"]: c for c in sa_inspect(db.engine).get_columns("users")}["tablet_pin"]
    assert col["nullable"] and db.get_user(uid).tablet_pin is None
    assert db.set_tablet_pin(uid, auth.hash_password(PIN)) and not db.set_tablet_pin(999_999_999, "x")
    _run(mig.downgrade)
    assert "tablet_pin" not in {c["name"] for c in sa_inspect(db.engine).get_columns("users")}
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT count(*) FROM users")).scalar() == 1
    _run(mig.upgrade)
    assert "tablet_pin" in {c["name"] for c in sa_inspect(db.engine).get_columns("users")}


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


LOCKED = r"""() => ({lock: document.body.hasAttribute('data-lock'), bar: !!document.querySelector('.topbar'),
                    path: location.pathname, admin: !!document.querySelector('#clanoviBtn, .adm-bar, #lockDlg')})"""
WIDE = "document.documentElement.scrollWidth - document.documentElement.clientWidth"


def swipe(cdp, x0: float, x1: float, y: float) -> None:
    """A finger's swipe across the screen, from x0 to x1 at height y, in a
    few moves (Chromium's own touch events, trusted)."""
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x0, "y": y}]})
    for k in range(1, 6):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x0 + (x1 - x0) * k / 5, "y": y}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def test_in_a_browser_lock_pick_tick_swipe_the_pause_on_its_chip_back_and_the_pin(server):
    """A tablet, 1024 × 768 with touch, as Amir: a page of before the lock
    whose lock state the session no longer has, restored (a pageshow from
    the cache), loads again, one that has, not; the window of today's
    termin, "Zaključaj za dvoranu" with the PIN twice: the name picker, no
    bar; a tap on "Ana Z.": her training, her name large; a tick of her
    first set starts its pause; a swipe to the left: the next name's, Čedo's
    training, where Ana's chip counts her pause down; the browser's Back,
    four times: each page locked, nothing of the admin's; "Otključaj" with
    the PIN: "Termin", the bar back. Locked again (no PIN asked), the picker
    at 390 and 360px: nothing sideways. No script error."""
    from playwright.sync_api import sync_playwright

    ids = cast()
    sid = ids["T"]
    tid = db.gym_training_for(ids["ana"], sid, staff=True)
    station(tid, ids["ana"], db.create_exercise("Plank"), sets=3, reps=10, rest=90)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1024, "height": 768}, has_touch=True, is_mobile=True)
        ctx.add_init_script("try { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())) } catch (e) {}")
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(server + "/login")
        form = pg.locator("main form").first
        form.locator("input[name=email]").fill("amir@test.local")
        form.locator("input[name=password]").fill("lozinka123")
        form.locator("button[type=submit]").click()
        pg.wait_for_load_state()
        pg.goto(server + "/raspored")
        restored = "window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))"
        pg.evaluate(restored)                                                # its state the session's: stays
        pg.wait_for_timeout(300)
        assert pg.evaluate("document.documentElement.style.visibility") == ""
        pg.evaluate("localStorage.setItem('qmt-lock', '1')")                 # the session locked since
        with pg.expect_navigation():
            pg.evaluate(restored)
        assert pg.evaluate("localStorage.getItem('qmt-lock')") == "0"
        pg.goto(server + f"/admin/session/{sid}")
        pg.click("a[data-dialog='lockDlg']")
        pg.wait_for_selector("#lockDlg[open]")
        pg.fill("#lockPin", PIN)
        pg.fill("#lockPin2", PIN)
        with pg.expect_navigation():
            pg.click("#lockDlg button[form=lockForm]")
        st = pg.evaluate(LOCKED)
        assert st["lock"] and not st["bar"] and not st["admin"] and st["path"] == f"/admin/session/{sid}", st
        assert pg.locator(".tw-picker .tw-pn").all_text_contents() == ["Ana Z.", "Čedo A.", "Cvita L.", "Ivan H."]
        with pg.expect_navigation():
            pg.click(".tw-picker .tw-pbtn:has-text('Ana Z.')")
        assert pg.locator(".tw-who").text_content() == "Ana Z." and pg.url.endswith(f"/dvoranski/trening/{tid}")
        pg.click("#gt-log tbody tr:first-child .pl-done")
        pg.wait_for_selector("#plRest:not([hidden])")
        head = pg.locator(".gt-head h1").bounding_box()
        cdp = ctx.new_cdp_session(pg)
        with pg.expect_navigation():
            swipe(cdp, 760, 360, head["y"] + head["height"] / 2)
        assert pg.locator(".tw-who").text_content() == "Čedo A."
        chip = pg.locator(".tw-strip form:has-text('Ana Z.') .tw-rest")
        chip.wait_for(state="visible")
        first = chip.text_content()
        pg.wait_for_timeout(1600)
        assert re.fullmatch(r"[0-9]+:[0-5][0-9]", first) and chip.text_content() != first, first
        for _ in range(4):
            pg.go_back()
            pg.wait_for_function("document.readyState === 'complete' && document.body.hasAttribute('data-lock') "
                                 "&& getComputedStyle(document.documentElement).visibility !== 'hidden'")
            pg.wait_for_timeout(300)                                         # a restored page's reload, if any, done
            st = pg.evaluate(LOCKED)
            assert st["lock"] and not st["bar"] and not st["admin"], st
        pg.click("a[data-dialog='pinDlg']")
        pg.wait_for_selector("#pinDlg[open]")
        pg.fill("#pinOne", PIN)
        with pg.expect_navigation():
            pg.click("#pinDlg button[form=pinForm]")
        st = pg.evaluate(LOCKED)
        assert not st["lock"] and st["bar"] and st["path"] == f"/admin/session/{sid}", st
        assert "Tablet je otključan." in pg.locator("main > .alert.ok").inner_text()
        pg.click("a[data-dialog='lockDlg']")
        pg.wait_for_selector("#lockDlg[open]")
        assert pg.locator("#lockPin").count() == 0
        with pg.expect_navigation():
            pg.click("#lockDlg button[form=lockForm]")
        for w in (390, 360):
            pg.set_viewport_size({"width": w, "height": 844})
            assert pg.evaluate(WIDE) == 0, w
            assert pg.evaluate("document.querySelector('.tw-pbtn').getBoundingClientRect().height") >= 44
        browser.close()
    assert errors == []


def test_in_a_browser_without_its_back_forward_cache_back_brings_nothing_of_before_the_lock(server):
    """The browser's Back with its back-forward cache off (Chromium's own
    switch): a page of before the lock comes back from the HTTP cache (a
    page is "private, no-cache", which a history navigation does not
    revalidate) or from the server, never as it was drawn: base.html asks
    it of the server again (a GET by its address) and the lock's guard
    answers, the name picker. Članarine, the window as it was before the
    lock, the start page: each Back lands locked, nothing of the admin's."""
    from playwright.sync_api import sync_playwright

    ids = cast()
    sid = ids["T"]
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--disable-features=BackForwardCache"])
        ctx = browser.new_context(viewport={"width": 1024, "height": 768}, has_touch=True, is_mobile=True)
        ctx.add_init_script("try { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())) } catch (e) {}")
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(server + "/login")
        form = pg.locator("main form").first
        form.locator("input[name=email]").fill("amir@test.local")
        form.locator("input[name=password]").fill("lozinka123")
        form.locator("button[type=submit]").click()
        pg.wait_for_load_state()
        pg.goto(server + "/clanarine")
        assert pg.evaluate(LOCKED)["bar"]
        pg.goto(server + f"/admin/session/{sid}")
        pg.click("a[data-dialog='lockDlg']")
        pg.wait_for_selector("#lockDlg[open]")
        pg.fill("#lockPin", PIN)
        pg.fill("#lockPin2", PIN)
        with pg.expect_navigation():
            pg.click("#lockDlg button[form=lockForm]")
        assert pg.evaluate(LOCKED)["lock"]
        for _ in range(3):
            pg.go_back()
            pg.wait_for_function("document.readyState === 'complete' && document.body.hasAttribute('data-lock') "
                                 "&& getComputedStyle(document.documentElement).visibility !== 'hidden'")
            pg.wait_for_timeout(300)
            st = pg.evaluate(LOCKED)
            assert st["lock"] and not st["bar"] and not st["admin"] and st["path"] == f"/admin/session/{sid}", st
        browser.close()
    assert errors == []
