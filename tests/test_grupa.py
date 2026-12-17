"""How many a group termin takes, kept in one place (1.12.2026).

The front page said a group takes 8 in one place and 10 in another, and the
number stood on each weekly slot and termin besides. The owner: "it should
be 8 everywhere. Lets store this number at only one place to avoid this
mistake in the future", changed in the app by him and the gym owner, with
no exceptions for a single termin ("7A"). Here: the one number and every
termin that takes it, what a change leaves alone (a started termin, a
booking), bookings and changes at once, Termini's form and who may use it,
{grupa} in the texts, that no number is written anywhere else, and the
migration.
"""
from __future__ import annotations

import importlib.util
import os
import pathlib
import re
import threading
import time
from datetime import date, datetime, timedelta
from urllib.parse import unquote_plus

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,sara@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text as sa_text
from sqlalchemy.exc import IntegrityError

from qmt import auth, config, copy, db
from qmt.models import (GROUP_MAX, GROUP_MIN, GROUP_SIZE, SESSION_KINDS, Base, Booking, GymSettings, SessionTemplate,
                        TrainingSession, User)
from qmt.web.app import app

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOUR = timedelta(hours=1)


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


def make_user(email: str, is_trainer: bool = False, plans: tuple[str, ...] = ("grupni",)) -> int:
    with db.session_scope() as s:
        u = User(email=email, name="Ime", last_name="Prezime", birth_date=date(1990, 1, 1),
                 password_hash=auth.hash_password("lozinka123"), email_verified=True, is_trainer=is_trainer)
        s.add(u)
        s.flush()
        uid = u.id
    for plan in plans:
        db.record_payment(uid, plan)
    return uid


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303 and "error" not in r.headers["location"]
    return c


def termin(hours: float = 24, kind: str = "grupni", capacity: int | None = None) -> int:
    return db.add_oneoff_session("Trening", datetime.now(config.TZ) + hours * HOUR, 60, capacity, None, kind=kind)


def own(sid: int) -> int | None:
    """What the termin's own row says of its places."""
    with db.session_scope() as s:
        return s.get(TrainingSession, sid).capacity


def takes(sid: int) -> int:
    with db.session_scope() as s:
        sess = s.get(TrainingSession, sid)
    return db.places(sess, db.group_size())


def held(sid: int) -> int:
    with db.session_scope() as s:
        return s.scalar(select(func.count()).select_from(Booking).where(Booking.session_id == sid))


def refused(uid: int, sid: int) -> str:
    with pytest.raises(db.BookingError) as e:
        db.book(uid, sid)
    return str(e.value)


# ---------- one number, and every termin that takes it ----------

def test_every_group_termin_takes_the_one_size_and_keeps_no_number_of_its_own():
    """A weekly slot, the termini made of it, a one-off and a whole series:
    whatever number they are given, a group's is the one size, and a change
    shows on all of them at once. Every other kind keeps its own."""
    assert db.group_size() == GROUP_SIZE == 8
    day = config.today() + timedelta(days=2)
    slot = db.add_template("Grupni trening", day.weekday(), 18 * 60, 60, 12, None)
    solo = db.add_template("REFORMER", day.weekday(), 18 * 60, 60, 1, None, kind="reformer")
    once, pair = termin(capacity=3), termin(capacity=4, kind="poluindividualni")
    db.materialize_week(day - timedelta(days=day.weekday()))
    with db.session_scope() as s:
        made = dict(s.execute(select(TrainingSession.template_id, TrainingSession.id)
                              .where(TrainingSession.template_id.isnot(None))).all())
    assert db.get_template(slot).capacity is None and db.get_template(solo).capacity == 1
    assert [own(x) for x in (once, made[slot], made[solo], pair)] == [None, None, 1, 4]
    assert [takes(x) for x in (once, made[slot], made[solo], pair)] == [8, 8, 1, 4]
    assert db.set_group_size(10, None) == (8, 0)
    assert [takes(x) for x in (once, made[slot], made[solo], pair)] == [10, 10, 1, 4]
    start = datetime.now(config.TZ)
    seen = {r["session"].id: r["places"] for r in db.sessions_between(start, start + timedelta(days=14))}
    assert seen[once] == seen[made[slot]] == 10 and seen[made[solo]] == 1 and seen[pair] == 4
    # a slot edited into a group gives its number up, and out of one takes one
    db.update_template(solo, "Grupni trening", day.weekday(), 18 * 60, 60, 1, None, kind="grupni")
    db.update_template(slot, "Par", day.weekday(), 18 * 60, 60, 2, None, kind="poluindividualni")
    assert db.get_template(solo).capacity is None and db.get_template(slot).capacity == 2


def test_the_database_itself_refuses_a_groups_own_number():
    """Not only db.own_places: a weekly group slot with a number, and any
    other kind's slot or termin without one, cannot be stored, nor a size
    past its bounds, nor a second row of settings."""
    at = datetime.now(config.TZ) + HOUR
    for row in (SessionTemplate(title="x", kind="grupni", weekday=0, start_min=0, capacity=8),
                SessionTemplate(title="x", kind="reformer", weekday=0, start_min=0),
                TrainingSession(title="x", kind="individualni", starts_at=at),
                GymSettings(id=1, group_size=GROUP_MIN - 1), GymSettings(id=1, group_size=GROUP_MAX + 1),
                GymSettings(id=2, group_size=8)):
        with pytest.raises(IntegrityError), db.session_scope() as s:
            s.add(row)
            s.flush()
    for bad in (GROUP_MIN - 1, GROUP_MAX + 1, 0, -3):
        with pytest.raises(ValueError):
            db.set_group_size(bad, None)
    assert db.group_size() == 8
    assert [db.own_places(kind, 5) for kind in SESSION_KINDS] == [None, 5, 5, 5, 5]


def test_a_started_termin_keeps_the_size_it_had_whatever_comes_after():
    """What was held never changes: each change writes the size before it
    on the group termini that have started since the last one."""
    before, running = termin(-48), termin(-.25)
    ahead = termin(5)
    assert db.set_group_size(12, None) == (8, 0)
    assert [own(x) for x in (before, running, ahead)] == [8, 8, None] and takes(ahead) == 12
    later = termin(-1)                               # held at 12, recorded after that change
    assert db.set_group_size(6, None) == (12, 0)
    assert [own(x) for x in (before, running, later, ahead)] == [8, 8, 12, None] and takes(ahead) == 6
    assert db.set_group_size(6, None) == (6, 0)      # the same size changes nothing
    assert [own(x) for x in (before, running, later, ahead)] == [8, 8, 12, None]


def test_lowering_takes_nobodys_booking_and_sells_none_until_there_is_room():
    """Four in a termin when the size goes to 2: all four stay, the change
    says one coming termin holds more (one the trainer cancelled and one
    that has started are not counted), and a place is sold again only under
    the new size."""
    uids = [make_user(f"m{i}@test.local") for i in range(6)]
    sid, off, small = termin(48), termin(50), termin(52)
    gone = termin(-2)
    for uid in uids[:4]:
        db.book(uid, sid)
        with db.session_scope() as s:
            s.add_all([Booking(user_id=uid, session_id=off), Booking(user_id=uid, session_id=gone)])
    db.book(uids[0], small)
    db.set_session_canceled(off, True)
    assert db.set_group_size(2, None) == (8, 1)
    assert held(sid) == 4 and refused(uids[4], sid) == "Termin je popunjen."
    db.cancel_booking(uids[0], sid)
    db.cancel_booking(uids[1], sid)
    assert held(sid) == 2 and refused(uids[4], sid) == "Termin je popunjen."
    db.cancel_booking(uids[2], sid)
    db.book(uids[4], sid)
    assert held(sid) == 2 and refused(uids[5], sid) == "Termin je popunjen."
    assert db.set_group_size(3, None) == (2, 0)
    db.book(uids[5], sid)
    assert held(sid) == 3


# ---------- at once ----------

def waiting() -> int:
    """How many sessions of this database wait on a lock."""
    with db.engine.connect() as conn:
        return conn.execute(sa_text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                                    "AND wait_event_type = 'Lock'")).scalar()


def until_waiting(n: int) -> None:
    for _ in range(100):
        if waiting() >= n:
            return
        time.sleep(0.05)
    pytest.fail(f"nothing waits on a lock: {waiting()}, not {n}")


def test_a_change_waits_for_a_booking_under_way_and_counts_it():
    """A booking holds the size it is counted against until it is in (two
    connections): a change to a lower size waits for it, then counts it, so
    nothing is ever sold past the new size behind its back."""
    uids = [make_user(f"m{i}@test.local") for i in range(4)]
    sid = termin(48)
    db.set_group_size(3, None)
    db.book(uids[0], sid)
    db.book(uids[1], sid)
    got = []
    changing = threading.Thread(target=lambda: got.append(db.set_group_size(2, None)))
    with db.session_scope() as s:                    # book(), its commit held back
        sess = s.execute(select(TrainingSession).where(TrainingSession.id == sid).with_for_update()).scalar_one()
        assert db._refusal(s, uids[2], sess, datetime.now(config.TZ)) is None
        s.add(Booking(user_id=uids[2], session_id=sid))
        s.flush()
        changing.start()
        until_waiting(1)
        assert got == [] and db.group_size() == 3
    changing.join(timeout=10)
    assert got == [(3, 1)] and held(sid) == 3        # the change saw three in a termin of two
    assert refused(uids[3], sid) == "Termin je popunjen."


def test_bookings_wait_for_a_change_and_never_for_each_other():
    """While a change is being made a booking waits and is counted against
    the new size; two bookings of two termini share the size's row."""
    ana, ivan = make_user("ana@test.local"), make_user("ivan@test.local")
    sara = make_user("sara@test.local")
    sid, other = termin(48), termin(50)
    db.set_group_size(2, None)
    db.book(ana, sid)
    with db.session_scope() as s:                    # one booking under way …
        assert db._group_size(s, share=True) == 2
        db.book(ivan, other)                         # … and another gone through beside it
    assert held(other) == 1
    said = []
    booking = threading.Thread(target=lambda: said.append(_try(sara, sid)))
    with db.session_scope() as s:                    # set_group_size(3), its commit held back
        s.scalar(select(GymSettings).where(GymSettings.id == 1).with_for_update()).group_size = 3
        s.flush()
        booking.start()
        until_waiting(1)
        assert said == []
    booking.join(timeout=10)
    assert said == ["ok"]
    assert _try(ivan, sid) == "ok" and held(sid) == 3 and _try(make_user("luka@test.local"), sid) == "Termin je popunjen."


def _try(uid: int, sid: int) -> str:
    try:
        db.book(uid, sid)
        return "ok"
    except db.BookingError as e:
        return str(e)


def test_a_crowd_booking_while_the_size_is_lowered_never_passes_what_the_change_saw():
    """Ten members take one termin while its size goes from 8 to 3, over
    and over. Either the change came late and saw more than three in it, or
    three is all it ever sells: more than three with the change having seen
    none over would be a place sold past the new size. Nobody waits in a
    circle, and nobody has two."""
    uids = [make_user(f"m{i}@test.local") for i in range(10)]
    for n in range(6):
        db.set_group_size(8, None)
        sid = termin(24 + n)
        gate, got, over = threading.Barrier(len(uids) + 1), [], []

        def grab(uid):
            gate.wait()
            got.append(_try(uid, sid))

        def lower():
            gate.wait()
            time.sleep(.004 * n)                     # sometimes first, sometimes last
            before, more = db.set_group_size(3, None)
            over.append(more)

        threads = [threading.Thread(target=grab, args=(u,)) for u in uids] + [threading.Thread(target=lower)]
        [t.start() for t in threads]
        [t.join(timeout=20) for t in threads]
        assert not any(t.is_alive() for t in threads) and len(got) == 10
        now = held(sid)
        assert got.count("ok") == now <= 8 and set(got) <= {"ok", "Termin je popunjen."}, got
        assert now == 3 if over == [0] else now > 3, (over, now)
        with db.session_scope() as s:
            s.execute(sa_text("DELETE FROM training_sessions"))


def test_a_termin_starting_as_the_size_changes_locks_nobody_out():
    """The one circle there could be: a booking holds a termin that starts
    that moment and then wants the size, while a change that counts the
    termin as started wants its row. The change asks for the rows first and
    the size last, as a booking does, so the booking goes through."""
    sid = termin(-.001)
    got = []
    changing = threading.Thread(target=lambda: got.append(db.set_group_size(5, None)))
    with db.session_scope() as s:
        s.execute(select(TrainingSession).where(TrainingSession.id == sid).with_for_update()).scalar_one()
        changing.start()
        until_waiting(1)
        assert db._group_size(s, share=True) == 8    # it does not hold the size yet
    changing.join(timeout=10)
    assert got == [(8, 0)] and own(sid) == 8 and db.group_size() == 5


def test_two_changes_at_once_leave_one_size_and_the_past_as_it_was():
    """The one that comes second reads the first one's size as the one
    before; a started termin is written once, with the size it had. With no
    row yet too, the state of a new database."""
    for first_row in (False, True):
        past, ahead = termin(-30), termin(30)
        with db.session_scope() as s:
            s.execute(sa_text("DELETE FROM gym_settings"))
            if first_row:
                s.add(GymSettings(id=1, group_size=8))
        gate, got = threading.Barrier(2), {}

        def change(size):
            gate.wait()
            got[size] = db.set_group_size(size, None)[0]

        threads = [threading.Thread(target=change, args=(n,)) for n in (5, 12)]
        [t.start() for t in threads]
        [t.join(timeout=10) for t in threads]
        last = db.group_size()
        assert sorted(got.values()) == sorted((8, 17 - last)) and got[last] == 17 - last, (got, last)
        assert own(past) == 8 and own(ahead) is None and takes(ahead) == last


# ---------- Termini ----------

def test_staff_change_it_on_termini_and_every_page_follows():
    """"Veličina grupe", the owner's and the trainer's, since 17.12.2026 in
    the raspored's edit mode, the group's grid (on /admin, Termini, until
    then): the raspored, a termin's roster and the form say the new number,
    and so does what the flash says of a termin that holds more."""
    make_user("studio@test.local", is_trainer=True, plans=())
    make_user("trener@test.local", plans=())                        # the owner, no trainer's flag
    ana, ivan, sara = (make_user(f"{n}@test.local") for n in ("ana", "ivan", "sara"))
    day = config.today() + timedelta(days=2)
    db.add_template("Grupni trening", day.weekday(), 18 * 60, 60, None, None)
    sid = termin(26)
    for uid in (ana, ivan, sara):
        db.book(uid, sid)
    for c in (TestClient(app), client_for("ana@test.local")):
        assert c.post("/admin/grupa", data={"size": "5"}, follow_redirects=False).status_code in (303, 403)
        assert db.group_size() == 8
    t, owner = client_for("studio@test.local"), client_for("trener@test.local")
    assert 'name="size" value="8" min="2" max="40"' in t.get("/raspored?uredi=grupni").text
    r = t.post("/admin/grupa", data={"size": "12"}, follow_redirects=False)
    assert r.headers["location"].startswith("/raspored?uredi=grupni&ok=")
    assert unquote_plus(r.headers["location"]).endswith("Grupni termini sada imaju 12 mjesta.")
    page = t.get("/raspored?uredi=grupni").text
    assert 'value="12" min="2" max="40"' in page
    when = datetime.now(config.TZ) + 26 * HOUR
    week = f"/raspored?week={(when.date() - timedelta(days=when.weekday())).isoformat()}"
    assert "3/12 mjesta" in t.get(f"/admin/session/{sid}").text
    luka = make_user("luka@test.local")
    assert 'data-booked="3" data-capacity="12"' in client_for("luka@test.local").get(week).text
    r = owner.post("/admin/grupa", data={"size": "2"}, follow_redirects=False)
    said = unquote_plus(r.headers["location"])
    assert "Grupni termini sada imaju 2 mjesta. Više od toga već je rezervirano u 1 terminu: nitko ne gubi mjesto" in said
    assert held(sid) == 3 and _try(luka, sid) == "Termin je popunjen."
    with db.session_scope() as s:
        row = s.get(GymSettings, 1)
        assert (row.group_size, row.updated_by) == (2, db.get_user_by_email("trener@test.local").id)
    for bad in ("", "1", "41", "0", "-8", "osam", "8.5", "9" * 30):
        r = t.post("/admin/grupa", data={"size": bad}, follow_redirects=False)
        assert unquote_plus(r.headers["location"]) == "/raspored?uredi=grupni&error=Veličina grupe je od 2 do 40 mjesta.", bad
    assert db.group_size() == 2


def test_the_forms_take_a_number_for_every_kind_but_a_group():
    """A new weekly slot, its edit and a one-off: a number sent for a group
    is left out, and one for another kind is kept. The field says which: for
    a group the size and the way to it stand in its place (the script's)."""
    make_user("studio@test.local", is_trainer=True, plans=())
    t = client_for("studio@test.local")
    db.set_group_size(9, None)
    day = (config.today() + timedelta(days=3)).isoformat()
    for kind, sent, kept in (("grupni", "3", None), ("poluindividualni", "3", 3), ("reformer", "", 1)):
        data = {"title": kind, "time": "18:00", "kind": kind, **({"capacity": sent} if sent else {})}
        t.post("/admin/templates", data={**data, "weekday": "2"})
        t.post("/admin/oneoff", data={**data, "day": day})
        with db.session_scope() as s:
            assert s.scalar(select(SessionTemplate.capacity).where(SessionTemplate.kind == kind)) == kept
            assert s.scalar(select(TrainingSession.capacity).where(TrainingSession.kind == kind,
                                                                   TrainingSession.title == kind)) == kept
    tid = next(x.id for x in db.list_templates() if x.kind == "poluindividualni")
    t.post(f"/admin/templates/{tid}/edit", data={"title": "x", "weekday": "2", "time": "18:00", "kind": "grupni", "capacity": "4"})
    assert db.get_template(tid).capacity is None
    # the edit mode's dialog ("Dodaj custom termin", Termini's two forms until 17.12.2026) and the slot's form
    for path, fields in (("/raspored?uredi=grupni", 1), (f"/admin/templates/{tid}", 1)):
        page = t.get(path).text
        assert page.count("data-places>") == fields and page.count("<strong>9</strong> · <a class=\"tlink\"") == fields


# ---------- the texts ----------

def test_a_text_says_the_size_as_grupa_and_every_page_prints_the_number():
    """The photo's chip and the group's card on the front page, and its card
    on Cjenik: one change on Termini, and all three say it. A member's card
    of the gym owner's own words too, wherever {grupa} stands in them."""
    for example in copy.GYM_CARD_EXAMPLES:
        db.add_gym_card(None, example)
    guest = TestClient(app)
    for size in (8, 11):
        db.set_group_size(size, None)
        home, prices = guest.get("/").text, guest.get("/cjenik").text
        assert f'<span class="t">do {size} polaznika</span>' in home
        assert f'<span class="t">Male grupe do {size} polaznika</span>' in home
        assert f"u malim grupama do {size} polaznika" in prices
        assert copy.GROUP_TOKEN not in home + prices
    db.set_copy("cjenik.lead", "Grupa: {grupa}. Dvije grupe: 2 x {grupa}.", None)
    assert '<span class="t">Grupa: 11. Dvije grupe: 2 x 11.</span>' in guest.get("/cjenik").text


def test_the_editor_types_the_word_and_sees_the_number_outside_edit_mode():
    """As the slash forms: the span shows the number and carries what is
    stored (data-raw), and a save answers with both, for an editor of either
    sex and one who has not said, for a text, a list's item and a row's."""
    make_user("trener@test.local", is_trainer=True, plans=())
    card = db.add_gym_card(None, copy.GYM_CARD_EXAMPLES[0]).id
    t = client_for("trener@test.local")
    home = t.get("/").text
    assert re.search(r'data-copy="stage.chip1"[^>]* data-raw="do \{grupa\} polaznika">do 8 polaznika</span>', home)
    assert re.search(rf'data-copy="dvorana.{card}.points"[^>]* data-raw="Male grupe do \{{grupa\}} polaznika">Male grupe do 8 ', home)
    db.set_group_size(6, None)
    r = t.post("/copy/stage.chip1", data={"text": "samo {grupa} po grupi"}).json()
    assert r == {"ok": True, "text": "samo {grupa} po grupi", "default": False, "shown": "samo 6 po grupi"}
    assert db.copy_texts()["stage.chip1"] == "samo {grupa} po grupi"
    r = t.post("/copy/stage.chip1", data={"text": "", "reset": "1", "rod": "f"}).json()
    assert (r["text"], r["shown"]) == ("do {grupa} polaznika", "do 6 polaznika")
    r = t.post(f"/copy/dvorana.{card}.points", data={"text": "Do {grupa} u grupi", "index": "1"}).json()
    assert r["items"][:2] == ["Male grupe do {grupa} polaznika", "Do {grupa} u grupi"]
    assert r["shown_items"][:2] == ["Male grupe do 6 polaznika", "Do 6 u grupi"] and "note" not in r
    r = t.post("/copy/info.hours.rows", data={"text": "grupe po {grupa}", "index": "0", "part": "1"}).json()
    assert r["rows"][0][1] == "grupe po {grupa}" and r["shown_rows"][0][1] == "grupe po 6"
    # a text without the word is answered as ever
    assert t.post("/copy/stage.chip2", data={"text": "07–21 h"}).json() == {"ok": True, "text": "07–21 h", "default": False}


def test_a_typed_number_is_saved_with_a_reminder_of_the_word():
    """Another service may well be "do 6 osoba", so a number is never
    refused; the answer says how a group's is written. Never for a paket
    ("8 treninga"), an hour, or the word itself, nor beside a refusal."""
    make_user("trener@test.local", is_trainer=True, plans=())
    t = client_for("trener@test.local")
    card = db.add_gym_card(None, copy.GYM_CARD_EXAMPLES[0]).id
    for said in ("do 10 polaznika", "Grupe do 6 osoba", "najviše 8 u grupi", "12 mjesta"):
        r = t.post("/copy/stage.chip1", data={"text": said}).json()
        assert r["ok"] and r["text"] == said and "{grupa}" in r["note"], said
        assert db.copy_texts()["stage.chip1"] == said
    r = t.post(f"/copy/dvorana.{card}.points", data={"text": "Do 5 polaznika", "index": "0"}).json()
    assert r["items"][0] == "Do 5 polaznika" and "{grupa}" in r["note"]
    for said in ("8, 12 ili 16 treninga mjesečno", "do {grupa} polaznika", "Grupe od 16 do 20 h", "15 godina iskustva", "60 €"):
        assert not copy.typed_size(said) and "note" not in t.post("/copy/stage.chip1", data={"text": said}).json(), said
    r = t.post("/copy/stage.chip1", data={"text": "do 8 polaznika " + "x" * copy.CAP})
    assert r.status_code == 400 and "note" not in r.json()
    assert "note" not in t.post("/copy/stage.chip1", data={"text": "do 8 polaznika", "reset": "1"}).json()


# ---------- in a browser ----------

PORT = 8126    # test_copy's server is 8111, the others' 8112 to 8125


@pytest.fixture(scope="module")
def server():
    import httpx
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


def test_the_forms_and_the_editors_reminder_in_a_browser(server):
    """On a phone (360px, touch) and a desktop, as staff. The raspored's
    "Dodaj custom termin" (its edit mode's; Termini's two forms until
    17.12.2026) and a weekly slot's form: for a group each shows the size
    and the way to it in place of its number, as tall as the field, and
    sends none; any other kind has the number. The editor: a text with {grupa} reads as the number and
    opens as the word; a number typed is saved, and the bar says how to
    write the size as a note, its one button "U redu" (nothing is left to
    save or drop), never over a text that was opened since. Nothing
    overflows."""
    from playwright.sync_api import sync_playwright

    make_user("trener@test.local", is_trainer=True, plans=())
    tid = db.add_template("Par", 2, 18 * 60, 60, 3, None, kind="poluindividualni")
    db.set_group_size(9, None)
    shown = """() => [...document.querySelectorAll('[data-places]')].map(b => {
      const i = b.querySelector('input'), g = b.querySelector('.places-group'), vis = x => x.getClientRects().length > 0;
      return [b.closest('form').elements.kind.value, vis(i), i.disabled, vis(g) ? g.textContent.trim() : '',
              Math.abs((vis(g) ? g : i).offsetHeight - 44) <= 2] })"""     # a field's height (41 at the 16px text until 7.12.2026)
    size, problems = "9 · Veličina grupe", []
    buttons = "() => [...document.querySelectorAll('#copyBar button')].filter(x => x.getClientRects().length).map(x => x.textContent)"
    wide = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in (360, 1280):
            ctx = browser.new_context(viewport={"width": width, "height": 800}, has_touch=width < 600)
            ctx.add_init_script("try { localStorage.setItem('qmt-a2hs', 'installed') } catch (e) {}")
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: problems.append(f"{width}px js: {e}"))
            pg.goto(server + "/login")
            form = pg.locator("main form").first
            form.locator("input[name=email]").fill("trener@test.local")
            form.locator("input[name=password]").fill("lozinka123")
            form.locator("button[type=submit]").click()
            pg.wait_for_url(server + "/")

            pg.goto(server + "/raspored?uredi=grupni")
            pg.click("a[data-novi]")
            pg.wait_for_selector("#noviDlg[open]")
            got = [pg.evaluate(shown)]
            pg.select_option("#n-kind", "reformer")
            got.append(pg.evaluate(shown))
            assert got == [[["grupni", False, True, size, True]], [["reformer", True, False, "", True]]], (width, got)
            assert pg.evaluate(wide) == 0
            pg.click("#noviDlg [data-novi-close]")
            pg.goto(f"{server}/admin/templates/{tid}")
            got = [pg.evaluate(shown)]
            pg.select_option("#kind", "grupni")
            got.append(pg.evaluate(shown))
            assert got == [[["poluindividualni", True, False, "", True]], [["grupni", False, True, size, True]]], (width, got)

            pg.goto(server + "/cjenik")
            text, bar = pg.locator('[data-copy="cjenik.grupni.text"]'), pg.locator("#copyBar")
            assert "do 9 polaznika" in text.inner_text()
            pg.click("#copyToggle")
            was = text.inner_text()
            assert "do {grupa} polaznika" in was and "9" not in was.split("\n")[0]

            def save(words: str) -> None:
                text.click()
                assert pg.evaluate(buttons) == ["Spremi", "Zadano", "Odustani"], width
                text.fill(words)
                with pg.expect_response(lambda r: "/copy/" in r.url):
                    pg.click("#cbSave")

            save("Grupa do 10 polaznika.")
            pg.wait_for_function("document.querySelector('#copyBar').classList.contains('is-note')")
            assert pg.evaluate(buttons) == ["U redu"] and "{grupa}" in pg.locator(".cb-msg").inner_text()
            assert pg.evaluate(wide) == 0 and text.inner_text() == "Grupa do 10 polaznika."
            pg.click("#cbCancel")
            assert not bar.is_visible() and db.copy_texts()["cjenik.grupni.text"] == "Grupa do 10 polaznika."
            save("Do 6 osoba.")                                  # and a text opened from under the note is as ever
            pg.wait_for_function("document.querySelector('#copyBar').classList.contains('is-note')")
            save(was)
            pg.wait_for_function("document.querySelector('#copyBar').hidden")
            pg.click("#copyToggle")
            assert "do 9 polaznika" in text.inner_text() and db.copy_texts()["cjenik.grupni.text"] == was
            db.reset_copy("cjenik.grupni.text")
            ctx.close()
        browser.close()
    assert problems == []


# ---------- nowhere else ----------

def test_no_text_the_app_starts_with_and_no_code_holds_a_size_of_its_own():
    """The mistake cannot come back: no default text, example card or
    service types a number of people, no form or column starts at one, and
    the code says 8 of a group once (models.GROUP_SIZE; the migration has
    its own copy). "8 treninga" is a paket."""
    said = []
    for key, slot in copy.SLOTS.items():
        default = getattr(slot, "default", None)
        if isinstance(default, str):
            said.append((key, default))
        elif isinstance(default, tuple):
            said += [(key, part) for entry in default for part in ((entry,) if isinstance(entry, str) else entry)]
    for example in (*copy.GYM_CARD_EXAMPLES, copy.GYM_CARD_BLANK, *copy.ANNOUNCEMENT_EXAMPLES):
        for value in example.values():
            said += [("card", v) for v in ((value,) if isinstance(value, str) else value if isinstance(value, tuple) else ())]
    said += [("service", part) for row in copy.PRICE_ITEM_EXAMPLES for part in row]
    assert [x for x in said if copy.typed_size(x[1])] == []
    assert sum(copy.GROUP_TOKEN in text for _, text in said) == 3       # the chip, the card's bullet, Cjenik's card

    for path in sorted((ROOT / "src" / "qmt" / "web" / "templates").glob("*.html")):
        shown = re.sub(r"\{#.*?#\}|/\*.*?\*/|//[^\n]*", "", path.read_text(encoding="utf-8"), flags=re.S)
        assert not re.search(r'name="capacity" value="(?!1"|\{\{)', shown), path.name
        for text in re.findall(r">([^<>{}]+)<", shown):
            assert not copy.typed_size(text), (path.name, text.strip())
    code = {p: (ROOT / "src" / "qmt" / p).read_text(encoding="utf-8") for p in ("models.py", "db.py", "web/app.py")}
    assert [p for p, t in code.items() if re.search(r"capacity[^\n]{0,60}(?:Form\(|default=|==|=)\s*\(?[2-9]\b", t)] == []
    assert len(re.findall(r"^GROUP_SIZE = 8$", code["models.py"], flags=re.M)) == 1
    for table in ("session_templates", "training_sessions"):
        column = Base.metadata.tables[table].c.capacity
        assert column.nullable and column.default is None and column.server_default is None, table


def test_the_migration_takes_the_number_off_what_is_ahead_and_keeps_the_past():
    """a3f7c1e9d584 on tables as they were before it: the size, 8, in its
    one row; every weekly group slot and group termin ahead gives its number
    up, one that has started and every other kind keep theirs. Its downgrade
    writes the size back where there was none, and it runs again."""
    path = ROOT / "alembic" / "versions" / "a3f7c1e9d584_group_size.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "d4b7e2c9a610"
    rows = "SELECT title, capacity FROM {} ORDER BY title"
    with db.engine.connect() as conn:
        with conn.begin() as tx:
            def run(step):
                with Operations.context(MigrationContext.configure(conn)):
                    step()

            run(migration.downgrade)
            assert conn.execute(sa_text("SELECT to_regclass('gym_settings')")).scalar() is None
            conn.execute(sa_text("INSERT INTO session_templates (title, kind, weekday, start_min, capacity) VALUES "
                                 "('a', 'grupni', 0, 0, 8), ('b', 'grupni', 1, 0, 10), ('c', 'reformer', 0, 0, 1)"))
            conn.execute(sa_text("INSERT INTO session_templates (title, kind, weekday, start_min) VALUES ('d', 'grupni', 2, 0)"))
            conn.execute(sa_text(
                "INSERT INTO training_sessions (title, kind, starts_at, capacity) VALUES "
                "('ahead', 'grupni', now() + interval '1 day', 8), ('ahead10', 'grupni', now() + interval '2 days', 10), "
                "('past', 'grupni', now() - interval '1 hour', 10), ('past1', 'grupni', now() - interval '9 days', 1), "
                "('solo', 'individualni', now() + interval '1 day', 1)"))
            run(migration.upgrade)
            assert conn.execute(sa_text("SELECT id, group_size FROM gym_settings")).all() == [(1, 8)]
            assert conn.execute(sa_text(rows.format("session_templates"))).all() == [
                ("a", None), ("b", None), ("c", 1), ("d", None)]
            assert conn.execute(sa_text(rows.format("training_sessions"))).all() == [
                ("ahead", None), ("ahead10", None), ("past", 10), ("past1", 1), ("solo", 1)]
            for bad in ("INSERT INTO session_templates (title, kind, weekday, start_min, capacity) VALUES ('x', 'grupni', 0, 0, 8)",
                        "INSERT INTO training_sessions (title, kind, starts_at) VALUES ('x', 'reformer', now())"):
                with pytest.raises(IntegrityError, match="_capacity"), conn.begin_nested():
                    conn.execute(sa_text(bad))
            conn.execute(sa_text("UPDATE gym_settings SET group_size = 6"))
            run(migration.downgrade)
            assert conn.execute(sa_text(rows.format("session_templates"))).all() == [("a", 6), ("b", 6), ("c", 1), ("d", 6)]
            assert conn.execute(sa_text(rows.format("training_sessions"))).all() == [
                ("ahead", 6), ("ahead10", 6), ("past", 10), ("past1", 1), ("solo", 1)]
            run(migration.upgrade)
            assert conn.execute(sa_text("SELECT group_size FROM gym_settings")).scalar() == 8
            tx.rollback()
