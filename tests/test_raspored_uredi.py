"""The weekly timetable's edit mode on the admin's raspored (17.12.2026).

The owner: "why did we keep the "tjedni predlozak i postavke" button. Can't
he edit everything from the raspored tab now? That was the goal, to have
everything on the raspored tab." … "I would remove the "pauziraj" option
completely, this just makes things complicated. I would just rename the
"obriši stavku" … Can we make this editing of the raspored user friendly in
the sense that not every termin has to be entered manually but I choose
"tip termina" on the raspored, go to edit mode and then I can see every
hourly time slot which is not yet selected as open and then he can change
the template just by clicking to activate or not activate a certain
timeslot … If there is a special kind of training which is longer or
shorter than 60 minutes. He can still add it via the +Termin which we ill
rename to "Dodaj custom termin""; and the same day "Dont put the grid on
weekends please".

Here: who gets the edit mode (staff in the admin view, a Trener too; not a
member, not the member view, not a guest) and for which kinds; the grid
from the template (a plain slot an open cell, the rest listed, another
kind's nowhere, Monday to Friday); a save opens and closes exactly its
marks (the new slot's title and places by the rule, a group's none), skips
what another account answered first, runs a paused leftover again; closing
keeps the booked, the removed and the past termini and drops the unbooked
ones ahead; the flash's counts; a weekend's mark refused, nothing written;
two saves at once on two connections; "Pauziraj" gone and /admin a
redirect; "Veličina grupe" from the edit mode and back; the weekly slot's
form's words and its way back; the toolbar; and in a browser at 390 px
(taps mark, the bar counts, the question before closing booked hours, a
save writes, another kind asks first, 360 px). Every termin is placed
relative to today on a weekday two days ahead or later, so each test holds
at any hour and on any weekday.
"""

from __future__ import annotations

import os
import re
import threading
import time
from datetime import date, datetime, time as dtime, timedelta
from urllib.parse import quote, unquote

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from qmt import auth, config, db
from qmt.models import PLAN_LABELS, SESSION_KINDS, Base, Booking, SessionTemplate, TrainingSession, User
from qmt.web.app import app

PORT = 8136    # test_copy's server is 8111, the others' 8112 to 8133 (8134 and 8135 left free)
WEEK, MONTH, EDIT = 'data-selected="', '<div class="month card">', "<h1>Uređivanje tjednog rasporeda</h1>"


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


def make_user(email: str, first: str = "", is_trainer: bool = False, plans: tuple[str, ...] = ("grupni",)) -> int:
    first = first or email.split("@")[0].capitalize()
    u = db.create_user(email, first, auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, first, "Trener" if is_trainer else "Test", date(1990, 1, 1), "")
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def cast() -> dict[str, int]:
    """The owner (staff, OWNER_EMAIL), a Trener (staff alone), Ivan with grupni."""
    return {"owner": make_user("trener@test.local", "Tvrtko", is_trainer=True, plans=()),
            "coach": make_user("coach@test.local", "Amir", is_trainer=True, plans=()),
            "ivan": make_user("ivan@test.local")}


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303, "login failed"
    return c


def location(r) -> str:
    """A redirect's location as a person reads it."""
    return unquote(r.headers["location"]).replace("+", " ")


def weekday_ahead(days: int = 2) -> date:
    """The first Monday-to-Friday day `days` Zagreb days on or later: every
    hour of it ahead, and a cell of the grid."""
    d = config.today() + timedelta(days=days)
    while d.weekday() > 4:
        d += timedelta(days=1)
    return d


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, dtime(hour, minute), tzinfo=config.TZ)


def slot(weekday: int, hour: int, kind: str = "grupni", title: str = "Grupni trening", minutes: int = 60,
         places: int | None = None, start_min: int | None = None, note: str | None = None) -> int:
    return db.add_template(title, weekday, hour * 60 if start_min is None else start_min, minutes,
                           places, note, kind=kind)


def slots(kind: str = "grupni") -> list[tuple]:
    """A kind's weekly slots as stored: (weekday, start, minutes, places, title, note, running), by day and time."""
    with db.session_scope() as s:
        return [(t.weekday, t.start_min, t.duration_min, t.capacity, t.title, t.note, t.active) for t in s.scalars(
            select(SessionTemplate).where(SessionTemplate.kind == kind)
            .order_by(SessionTemplate.weekday, SessionTemplate.start_min, SessionTemplate.id))]


def save(c: TestClient, kind: str, opening=(), closing=(), natrag: str | None = None):
    return c.post("/raspored/predlozak", data={"kind": kind, "natrag": natrag or f"/raspored?uredi={kind}",
                                               "otvori": list(opening), "zatvori": list(closing)},
                  follow_redirects=False)


CELL = re.compile(r'<label class="ud-cell( is-open)?" data-cell="([0-9]-[0-9]+)" data-say="([^"]*)"'
                  r'(?: data-booked="([0-9]+)")?>\s*<input type="checkbox" name="(otvori|zatvori)" value="([^"]+)">')


def grid(page: str) -> dict[str, dict]:
    """The grid's cells by their key: open, its booked termini ahead, what
    its checkbox sends, its words."""
    return {m[2]: {"open": bool(m[1]), "booked": int(m[4]) if m[4] else None, "name": m[5], "value": m[6], "say": m[3]}
            for m in CELL.finditer(page)}


def rows(page: str) -> list[str]:
    return re.findall(r'<span class="ud-h" aria-hidden="true">([0-9:]+)</span>', page)


def listed(page: str) -> list[tuple[str, str, str]]:
    """The list of the kind's slots that are no cell: (day and time, title, its link)."""
    return re.findall(r'<li><span class="ud-when">([^<]+)</span><span class="ud-what">([^<]+)</span>'
                      r'<a class="act" href="([^"]+)"', page)


def main(page: str) -> str:
    return page.split("<main", 1)[1].split("</main>", 1)[0]


# ---------- who gets it, for which kinds ----------

def test_staff_in_the_admin_view_get_the_edit_mode_of_each_kind_and_nobody_else():
    """?uredi=<kind>: the owner and a Trener in the admin view get the edit
    mode of each of SESSION_KINDS (its head names the kind, the select
    shows it, no week, no termin); any other value, a member, the member
    view: the raspored as it is (the week, the month); a guest logs in."""
    cast()
    for email in ("trener@test.local", "coach@test.local"):
        t = client_for(email)
        for kind in SESSION_KINDS:
            page = t.get(f"/raspored?uredi={kind}").text
            assert EDIT in page and f'<strong class="ud-head-kind">{PLAN_LABELS[kind]}</strong>' in page, (email, kind)
            assert f'<option value="{kind}" selected>{PLAN_LABELS[kind]}</option>' in page, (email, kind)
            assert WEEK not in page and MONTH not in page and 'id="terminDlg"' not in page, (email, kind)
            assert 'action="/raspored/predlozak" id="udForm"' in page and 'value="svi"' not in page, (email, kind)
        assert WEEK in t.get("/raspored?uredi=svi").text and EDIT not in t.get("/raspored?uredi=nesto").text
    t = client_for("trener@test.local")
    t.post("/pogled", data={"view": "member"})
    page = t.get("/raspored?uredi=grupni").text
    assert EDIT not in page and MONTH in page
    page = client_for("ivan@test.local").get("/raspored?uredi=grupni").text
    assert EDIT not in page and "udForm" not in page and MONTH in page
    r = TestClient(app).get("/raspored?uredi=grupni", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


# ---------- the grid ----------

def test_the_grid_is_the_kinds_plain_weekday_slots_and_the_rest_is_listed():
    """Five days, Monday to Friday; a row for every hour's start from 06:00
    to 21:00 and for another hour where a plain slot stands; a plain slot
    of the kind (60 minutes, on the hour, a weekday) an open cell, with its
    booked termini ahead; a slot of another length, of another minute or on
    a weekend no cell but a row of the list under the grid, to its form; a
    paused slot no open cell and in no list; another kind's nowhere. A kind
    with none such: no list."""
    ids = cast()
    slot(0, 7)
    slot(3, 22, title="Kasni grupni")
    half = slot(1, 7, start_min=7 * 60 + 30, title="Grupni u pola")
    long = slot(2, 18, minutes=90, title="Dugi grupni")
    weekend = slot(5, 9, title="Subotnji grupni")
    paused = slot(4, 10, title="Pauzirani")
    with db.session_scope() as s:
        s.get(SessionTemplate, paused).active = False
    slot(0, 8, kind="reformer", title="REFORMER", places=1)
    d = weekday_ahead()
    booked_slot = slot(d.weekday(), 19, title="Večernji")
    db.materialize_week(d - timedelta(days=d.weekday()))
    with db.session_scope() as s:
        sid = s.scalar(select(TrainingSession.id).where(TrainingSession.template_id == booked_slot))
        s.add(Booking(user_id=ids["ivan"], session_id=sid))
    page = client_for("coach@test.local").get("/raspored?uredi=grupni").text
    cells = grid(page)
    assert len(cells) == 5 * len(rows(page))
    assert rows(page) == [f"{h:02d}:00" for h in range(6, 22)] + ["22:00"]
    assert re.findall(r'<span class="ud-dh" aria-hidden="true">([^<]+)</span>', page) == ["pon", "uto", "sri", "čet", "pet"]
    assert {k for k, c in cells.items() if c["open"]} == {"0-7", "3-22", f"{d.weekday()}-19"}
    assert cells["0-7"] == {"open": True, "booked": 0, "name": "zatvori", "value": "0-7", "say": "ponedjeljak 07:00"}
    assert cells[f"{d.weekday()}-19"]["booked"] == 1 and cells["4-10"]["open"] is False
    assert cells["0-8"] == {"open": False, "booked": None, "name": "otvori", "value": "0-8", "say": "ponedjeljak 08:00"}
    back = quote("/raspored?uredi=grupni")
    assert listed(page) == [("Utorak 07:30–08:30", "Grupni u pola", f"/admin/templates/{half}?natrag={back}"),
                            ("Srijeda 18:00–19:30", "Dugi grupni", f"/admin/templates/{long}?natrag={back}"),
                            ("Subota 09:00–10:00", "Subotnji grupni", f"/admin/templates/{weekend}?natrag={back}")]
    assert '<h2 id="udCustomH">Posebni termini u tjednom rasporedu</h2>' in page
    assert "Pauzirani" not in main(page) and "REFORMER" not in main(page)
    reformer = client_for("coach@test.local").get("/raspored?uredi=reformer").text
    assert {k for k, c in grid(reformer).items() if c["open"]} == {"0-8"} and listed(reformer) == []
    assert 'id="udCustomH"' not in reformer and rows(reformer) == [f"{h:02d}:00" for h in range(6, 22)]


# ---------- a save ----------

def test_a_save_opens_and_closes_exactly_its_marks_by_the_rule():
    """Marks alone: the cells to open get a new weekly slot of 60 minutes,
    the title most of the kind's slots carry, a group's no places, no note;
    the cells to close lose theirs; every other slot stays as it was. The
    flash counts both."""
    cast()
    t = client_for("coach@test.local")
    for wd in (0, 1, 2):
        slot(wd, 7, title="Grupni trening")
    slot(3, 18, minutes=90, title="Večernji grupni", note="Donesi prostirku")
    r = save(t, "grupni", opening=["1-9", "4-20"], closing=["0-7"])
    assert location(r) == "/raspored?uredi=grupni&ok=Tjedni raspored je promijenjen: otvoreno 2, zatvoreno 1."
    assert slots() == [(1, 7 * 60, 60, None, "Grupni trening", None, True),
                       (1, 9 * 60, 60, None, "Grupni trening", None, True),
                       (2, 7 * 60, 60, None, "Grupni trening", None, True),
                       (3, 18 * 60, 90, None, "Večernji grupni", "Donesi prostirku", True),
                       (4, 20 * 60, 60, None, "Grupni trening", None, True)]
    r = save(t, "grupni", closing=["1-7"])
    assert location(r) == "/raspored?uredi=grupni&ok=Tjedni raspored je promijenjen: zatvoreno 1."


def test_a_new_slots_title_and_places_are_the_kinds_usual_ones():
    """Another kind keeps its number: the places most of its slots carry,
    and the title; a tie of titles the oldest slot's; a kind with no slot
    its name (PLAN_LABELS) and 1 place."""
    cast()
    t = client_for("trener@test.local")
    slot(0, 8, kind="reformer", title="REFORMER", places=2)
    slot(1, 8, kind="reformer", title="Reformer 1:1", places=1)
    slot(2, 8, kind="reformer", title="Reformer 1:1", places=1)
    slot(0, 9, kind="poluindividualni", title="Par", places=3)
    slot(1, 9, kind="poluindividualni", title="Trojka", places=3)
    for kind, cell in (("reformer", "4-8"), ("poluindividualni", "4-9"), ("rehabilitacija", "4-10")):
        assert "ok=Tjedni raspored je promijenjen: otvoreno 1." in location(save(t, kind, opening=[cell])), kind
    assert slots("reformer")[-1] == (4, 8 * 60, 60, 1, "Reformer 1:1", None, True)
    assert slots("poluindividualni")[-1] == (4, 9 * 60, 60, 3, "Par", None, True)          # the tie: the oldest's
    assert slots("rehabilitacija") == [(4, 10 * 60, 60, 1, PLAN_LABELS["rehabilitacija"], None, True)]


def test_a_mark_another_account_answered_first_is_skipped_and_a_paused_slot_runs_again():
    """A cell to open that is open, or to close that is closed, changes
    nothing and refuses nothing ("Ništa nije promijenjeno"); a cell to open
    that holds a paused slot ("Pauziraj"'s leftover) gets that slot running
    again, as it was, and no second one."""
    cast()
    t = client_for("coach@test.local")
    slot(0, 7)
    paused = slot(2, 17, title="Stari grupni", note="Bez opreme")
    with db.session_scope() as s:
        s.get(SessionTemplate, paused).active = False
    before = slots()
    r = save(t, "grupni", opening=["0-7"], closing=["1-7"])
    assert location(r) == "/raspored?uredi=grupni&ok=Ništa nije promijenjeno: tjedni raspored je već takav."
    assert slots() == before
    r = save(t, "grupni", opening=["2-17"])
    assert location(r) == "/raspored?uredi=grupni&ok=Tjedni raspored je promijenjen: otvoreno 1."
    assert slots() == [(0, 7 * 60, 60, None, "Grupni trening", None, True),
                       (2, 17 * 60, 60, None, "Stari grupni", "Bez opreme", True)]
    with db.session_scope() as s:
        assert s.scalar(select(SessionTemplate.id).where(SessionTemplate.weekday == 2)) == paused


def test_closing_keeps_the_booked_the_removed_and_the_past_and_drops_the_unbooked_ahead():
    """"Ukloni za svaki tjedan"'s rule, unchanged: of a closed hour's
    termini the ones ahead nobody booked go; the booked one, the removed one
    and the past one stay (no longer the slot's). The page said the booked
    one before (data-booked), the flash says it after."""
    ids = cast()
    t = client_for("trener@test.local")
    d = weekday_ahead()
    monday = d - timedelta(days=d.weekday())
    tid = slot(d.weekday(), 18)
    for week in (monday, monday + timedelta(days=7)):
        db.materialize_week(week)
    with db.session_scope() as s:
        ahead = list(s.scalars(select(TrainingSession.id).where(TrainingSession.template_id == tid)
                               .order_by(TrainingSession.starts_at)))
        past = TrainingSession(template_id=tid, title="Grupni trening", kind="grupni", starts_at=at(d, 18) - timedelta(days=28),
                               duration_min=60)
        s.add(past)
        s.flush()
        past = past.id
        s.add(Booking(user_id=ids["ivan"], session_id=ahead[0]))
    db.set_session_canceled(ahead[1], True)
    db.materialize_week(monday + timedelta(days=14))
    with db.session_scope() as s:
        unbooked = list(s.scalars(select(TrainingSession.id).where(TrainingSession.template_id == tid,
                                                                   TrainingSession.id.notin_([*ahead[:2], past]))))
    assert unbooked
    assert grid(t.get("/raspored?uredi=grupni").text)[f"{d.weekday()}-18"]["booked"] == 1
    r = save(t, "grupni", closing=[f"{d.weekday()}-18"])
    assert location(r) == ("/raspored?uredi=grupni&ok=Tjedni raspored je promijenjen: zatvoreno 1. "
                           "Rezervirani termini zatvorenih sati ostaju u rasporedu: 1.")
    with db.session_scope() as s:
        left = {x.id: (x.template_id, x.canceled) for x in s.scalars(select(TrainingSession))}
    assert left == {ahead[0]: (None, False), ahead[1]: (None, True), past: (None, False)}
    assert slots() == [] and db.roster(ahead[0])[0].id == ids["ivan"]


def test_a_weekend_mark_or_a_cell_that_is_none_is_refused_and_nothing_is_written():
    """Saturday and Sunday are no cells (the owner: "Dont put the grid on
    weekends please"): a save holding a mark of one writes nothing, its
    other marks neither, and says how a weekend's slot is made; a cell
    that is no hour, one marked both ways, a kind that is none: refused."""
    cast()
    t = client_for("coach@test.local")
    slot(0, 7)
    before = slots()
    for opening, closing in ((["1-9", "5-9"], []), (["1-9"], ["6-10"])):
        r = save(t, "grupni", opening=opening, closing=closing)
        assert location(r) == "/raspored?uredi=grupni&error=" + db.WEEKEND_REFUSAL, (opening, closing)
        assert slots() == before
    assert "„Dodaj custom termin”" in db.WEEKEND_REFUSAL
    for opening, closing in ((["1-24"], []), (["7-9"], []), (["x"], []), (["1-9"], ["1-9"]), (["01-9"], [])):
        r = save(t, "grupni", opening=opening, closing=closing)
        assert location(r) == "/raspored?uredi=grupni&error=" + db.CELL_REFUSAL, (opening, closing)
    r = save(t, "nesto", opening=["1-9"], natrag="/raspored?uredi=nesto")
    assert location(r).endswith("error=" + db.CELL_REFUSAL)
    assert slots() == before
    with pytest.raises(ValueError, match="Subota i nedjelja"):
        db.set_weekly_hours("grupni", {(6, 9)}, set())


def _race(calls: dict) -> dict[str, object]:
    """Every call at once (a barrier): each one's name → what it returned,
    or the error it raised."""
    barrier, results = threading.Barrier(len(calls)), {}

    def run(name, call):
        barrier.wait()
        try:
            results[name] = call()
        except Exception as e:                                               # a deadlock, anything else
            results[name] = f"error: {type(e).__name__}"

    threads = [threading.Thread(target=run, args=item) for item in calls.items()]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=30)
    return results


def test_two_saves_at_once_never_make_two_slots_for_one_cell():
    """Saves of one cell at once, each on its own connection: one opens it,
    the others find it open (one slot, one "otvoreno"); then the same cell
    closed at once: one closes it. Six saves a round, five rounds, a
    deletion of the slot's form among the closings; nothing deadlocks."""
    cast()
    slot(0, 6)                                                               # a slot already there: the title's rule reads it
    for round_ in range(5):
        cell = (1 + round_ % 4, 8 + round_)
        res = _race({f"save {i}": (lambda: db.set_weekly_hours("grupni", {cell}, set())) for i in range(6)})
        assert not [r for r in res.values() if isinstance(r, str)], res
        assert sorted(r.opened for r in res.values()) == [0] * 5 + [1], res
        assert [s_[:2] for s_ in slots() if (s_[0], s_[1]) == (cell[0], cell[1] * 60)] == [(cell[0], cell[1] * 60)]
        with db.session_scope() as s:
            tid = s.scalar(select(SessionTemplate.id).where(SessionTemplate.weekday == cell[0],
                                                            SessionTemplate.start_min == cell[1] * 60))
        calls = {f"close {i}": (lambda: db.set_weekly_hours("grupni", set(), {cell})) for i in range(5)}
        calls["delete"] = lambda: db.delete_template(tid)
        res = _race(calls)
        assert not [r for r in res.values() if isinstance(r, str)], res
        assert sum(r.closed for name, r in res.items() if name != "delete") + (res["delete"] is True) == 1, res
        assert [s_ for s_ in slots() if (s_[0], s_[1]) == (cell[0], cell[1] * 60)] == []


def test_a_week_opened_while_its_hour_is_closed_answers_and_makes_nothing_of_it():
    """A weekly slot removed between a materialization's reading of the
    slots and its insert of the slot's termin (17.12.2026: an hour is closed
    with a tap now, so the moment comes): the insert fails on the termin's
    link to the slot, and db._materialized runs it once more on the slots as
    they then are. Here the removal holds its transaction open on its own
    connection until the week's insert is waiting on it; both the week's and
    the month's way. Without the second run: an IntegrityError, a member's
    raspored answered with an error."""
    cast()
    monday = db.booking_window(config.today())[0] + timedelta(days=7)        # a week of the window, nothing made in it yet
    for make in (lambda: db.materialize_week(monday), lambda: db.materialize_weeks([monday])):
        gone, stays = slot(1, 9), slot(2, 9)
        failed = []

        def opened() -> None:
            try:
                make()
            except Exception as e:      # noqa: BLE001 — what the test is about
                failed.append(repr(e))

        with db.engine.connect() as other:
            tx = other.begin()
            other.execute(SessionTemplate.__table__.delete().where(SessionTemplate.id == gone))
            th = threading.Thread(target=opened)
            th.start()
            time.sleep(0.6)                                                  # the week's insert now waits on the slot's row
            assert th.is_alive(), "the materialization did not wait for the removal"
            tx.commit()
        th.join(timeout=20)
        assert not th.is_alive() and failed == [], failed
        with db.session_scope() as s:
            made = set(s.scalars(select(TrainingSession.template_id)
                                 .where(TrainingSession.starts_at >= at(monday, 0),
                                        TrainingSession.starts_at < at(monday + timedelta(days=7), 0))))
            assert made == {stays}, made
            s.execute(TrainingSession.__table__.delete())
            s.execute(SessionTemplate.__table__.delete())


# ---------- "Pauziraj", /admin, "Veličina grupe" ----------

def test_pauziraj_is_gone_and_admin_leads_to_the_edit_mode():
    """No route pauses a slot and no function does; GET /admin (Termini until
    17.12.2026) sends staff to the group's edit mode, a member gets the
    403 he always got; a guest logs in."""
    cast()
    tid = slot(0, 7)
    t = client_for("coach@test.local")
    assert t.post(f"/admin/templates/{tid}/toggle", data={"active": "0"}, follow_redirects=False).status_code in (404, 405)
    assert not hasattr(db, "set_template_active") and slots()[0][-1] is True
    r = t.get("/admin", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, "/raspored?uredi=grupni")
    assert EDIT in t.get("/admin").text
    t.post("/pogled", data={"view": "member"})                               # an old link from the member view:
    assert EDIT in t.get("/admin").text                                      # the admin's, as Termini took it
    assert client_for("ivan@test.local").get("/admin", follow_redirects=False).status_code == 403
    assert TestClient(app).get("/admin", follow_redirects=False).headers["location"] == "/login"


def test_velicina_grupe_stands_in_the_groups_edit_mode_and_comes_back_there():
    """The group's edit mode has "Veličina grupe" (#grupa: its number, its
    bounds, "Spremi"), no other kind's; its form carries the edit mode's
    address and comes back there with its flash, a refusal too. The
    places' way to it (the dialog's, the slot's form's) leads there."""
    cast()
    t = client_for("coach@test.local")
    tid = slot(0, 7, kind="reformer", title="REFORMER", places=1)
    d = weekday_ahead()
    page = t.get(f"/raspored?uredi=grupni&day={d}").text
    here = f"/raspored?uredi=grupni&day={d}"
    form = page[page.index('id="grupa"'):]
    form = form[:form.index("</section>")]
    assert '<form method="post" action="/admin/grupa">' in form and 'name="size" value="8" min="2" max="40"' in form
    assert f'<input type="hidden" name="natrag" value="{here.replace("&", "&amp;")}">' in form
    for kind in SESSION_KINDS[1:]:
        assert 'id="grupa"' not in t.get(f"/raspored?uredi={kind}").text, kind
    r = t.post("/admin/grupa", data={"size": "10", "natrag": here}, follow_redirects=False)
    assert location(r) == here + "&ok=Grupni termini sada imaju 10 mjesta." and db.group_size() == 10
    r = t.post("/admin/grupa", data={"size": "41", "natrag": here}, follow_redirects=False)
    assert location(r) == here + "&error=Veličina grupe je od 2 do 40 mjesta." and db.group_size() == 10
    for path in ("/raspored?uredi=reformer", f"/admin/templates/{tid}"):
        assert '<a class="tlink" href="/raspored?uredi=grupni#grupa">Veličina grupe</a>' in t.get(path).text, path


# ---------- the weekly slot's form ----------

def test_the_weekly_slots_form_speaks_of_the_weekly_raspored_and_comes_back():
    """"Uredi za svaki tjedan": its crumb is "Raspored", to the edit mode it
    was opened from (the list's link) or /raspored; "Ukloni za svaki
    tjedan" asks what goes and what stays; no "stavka" anywhere; a save
    and a removal come back with the weekly raspored's words."""
    cast()
    t = client_for("trener@test.local")
    tid = slot(5, 9, title="Subotnji grupni")
    page = t.get("/raspored?uredi=grupni").text
    [(_, _, href)] = listed(page)
    form = t.get(href).text
    assert '<nav class="crumbs" aria-label="Putanja"><a href="/raspored?uredi=grupni">Raspored</a>' in form
    assert '<input type="hidden" name="natrag" value="/raspored?uredi=grupni">' in form
    bare = main(t.get(f"/admin/templates/{tid}").text)
    assert '<a href="/raspored">Raspored</a><span class="sep">/</span><span class="here">Subotnji grupni</span>' in bare
    assert "<h1>Uredi za svaki tjedan</h1>" in bare and "stavk" not in bare.lower()
    assert 'data-confirm-title="Ukloniti za svaki tjedan?"' in bare and ">Ukloni za svaki tjedan</button>" in bare
    assert ("„Subotnji grupni”, subota 09:00–10:00. Budući termini koje nitko nije rezervirao nestaju iz rasporeda; "
            "rezervirani ostaju na svojim datumima") in bare
    edit = {"title": "Subotnji", "kind": "grupni", "weekday": "5", "time": "10:00"}
    r = t.post(f"/admin/templates/{tid}/edit", data={**edit, "natrag": "/raspored?uredi=grupni"}, follow_redirects=False)
    assert location(r) == ("/raspored?uredi=grupni&ok=Promjena je spremljena u tjednom rasporedu. Budući termini bez "
                           "rezervacija su preračunati; rezervirani ostaju kakvi jesu.")
    r = t.post(f"/admin/templates/{tid}/edit", data=edit, follow_redirects=False)
    assert location(r).startswith("/raspored?ok=Promjena je spremljena u tjednom rasporedu.")
    r = t.post(f"/admin/templates/{tid}/delete", follow_redirects=False)
    assert location(r) == ("/raspored?ok=Termin je uklonjen iz tjednog rasporeda. Budući termini bez rezervacija su "
                           "uklonjeni; rezervirani ostaju na svojim datumima.")
    assert slots() == []


# ---------- the toolbar, "Dodaj custom termin" ----------

def test_the_toolbar_leads_to_the_edit_mode_and_the_custom_termin_comes_back_there():
    """The admin's week and month: "Uredi tjedni raspored" (the edit mode of
    the kind shown, the group's for every kind, with the day shown), no
    "Tjedni predložak i postavke" nor a link to /admin; the week's "Dodaj
    custom termin" (drawn hidden: its dialog needs the script). The edit
    mode: "Dodaj custom termin", "Gotovo" back to the week of the day it
    came from, the dialog carrying its address; the dialog's two ways come
    back there, a refusal too."""
    cast()
    t = client_for("coach@test.local")
    d = weekday_ahead()
    monday = d - timedelta(days=d.weekday())
    week = t.get(f"/raspored?week={monday}&day={d}").text
    button = week[week.index('<form class="ud-go"'):]
    button = button[:button.index("</form>")]
    assert '<input type="hidden" name="uredi" value="grupni">' in button
    assert f'<input type="hidden" name="day" value="{d}" data-shown-day>' in button
    assert '<a class="act" href="#noviDlg" data-novi hidden>Dodaj custom termin</a>' in week
    assert "Tjedni predložak" not in week and 'href="/admin"' not in week and "/admin#" not in week
    week = t.get(f"/raspored?week={monday}&day={d}&tip=reformer").text
    assert '<input type="hidden" name="uredi" value="reformer">' in week
    month = t.get(f"/raspored?view=month&month={d:%Y-%m}&day={d}").text
    assert '<input type="hidden" name="uredi" value="reformer">' in month and ">Dodaj custom termin</a>" not in month
    page = t.get(f"/raspored?uredi=reformer&day={d}").text
    here = f"/raspored?uredi=reformer&day={d}"
    assert '<a class="act" href="#noviDlg" data-novi hidden>Dodaj custom termin</a>' in page
    assert f'<a class="act" href="/raspored?week={monday}&amp;day={d}">Gotovo</a>' in page
    assert '<a class="act" href="/raspored">Gotovo</a>' in t.get("/raspored?uredi=reformer").text
    dlg = page[page.index('<dialog id="noviDlg"'):]
    assert f'<input type="hidden" name="natrag" value="{here.replace("&", "&amp;")}">' in dlg[:dlg.index("</dialog>")]
    assert '<option value="reformer" selected>Reformer</option>' in dlg
    later = weekday_ahead(9)
    r = t.post("/admin/oneoff", data={"natrag": here, "week": str(monday), "title": "Radionica", "kind": "reformer",
                                      "day": str(later), "time": "11:00", "capacity": "1"}, follow_redirects=False)
    assert location(r) == here + "&ok=Termin je dodan."
    r = t.post("/admin/templates", data={"natrag": here, "week": str(monday), "title": "Reformer subotom",
                                         "kind": "reformer", "weekday": "5", "time": "09:00", "duration_min": "45",
                                         "capacity": "1"}, follow_redirects=False)
    assert location(r) == here + "&ok=Termin je dodan u tjedni raspored: ponavlja se svaki tjedan."
    assert [(x[0], x[1], x[2], x[4]) for x in slots("reformer")] == [(5, 9 * 60, 45, "Reformer subotom")]
    assert [x[1] for x in listed(t.get(here).text)] == ["Reformer subotom"]
    r = t.post("/admin/oneoff", data={"natrag": here, "title": "Prošli", "day": str(config.today() - timedelta(days=1)),
                                      "time": "09:00"}, follow_redirects=False)
    assert location(r) == here + "&error=Neispravan datum ili vrijeme."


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


WIDE = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
# the sign a cell shows (its span's ::before: no text of the page)
SIGN = "c => getComputedStyle(c.querySelector('.ud-sign'), '::before').content.replace(/[\"']/g, '')"
# each column's cells: their widths and the least height, and the grid's right edge against the card's
CELLS = r"""() => {
  const cells = [...document.querySelectorAll('#udForm .ud-cell')], r = c => c.getBoundingClientRect();
  const card = document.querySelector('.ud-card').getBoundingClientRect();
  return {n: cells.length, buttons: cells.filter(c => c.tagName === 'BUTTON').length,
          minH: Math.min(...cells.map(c => r(c).height)), widths: [...new Set(cells.map(c => Math.round(r(c).width)))],
          inside: cells.every(c => r(c).right <= card.right && r(c).left >= card.left)};
}"""


def test_in_a_browser_taps_mark_the_bar_counts_and_a_save_writes(server):
    """As the owner on a phone (390 × 844, touch): five columns fit, no
    sideways scroll, each cell a button at least 40 px tall; a tap marks a
    cell (aria-pressed, its words), a second takes the mark back; the bar
    shows with the marks alone and says them in words; another kind with
    marks asks first (the styled confirm; "Odustani" keeps the page and its
    marks); a save that closes an hour with a booked termin asks first with
    their number, then writes and comes back with the flash. 360 px too.
    No script error."""
    from playwright.sync_api import sync_playwright

    ids = cast()
    d = weekday_ahead()
    booked_slot = slot(d.weekday(), 18)
    slot(0, 7)
    db.materialize_week(d - timedelta(days=d.weekday()))
    with db.session_scope() as s:
        sid = s.scalar(select(TrainingSession.id).where(TrainingSession.template_id == booked_slot))
        s.add(Booking(user_id=ids["ivan"], session_id=sid))
    closing, opening = f"{d.weekday()}-18", "1-9"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        ctx.add_init_script("try { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())) } catch (e) {}")
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(server + "/login")
        form = pg.locator("main form").first
        form.locator("input[name=email]").fill("trener@test.local")
        form.locator("input[name=password]").fill("lozinka123")
        form.locator("button[type=submit]").click()
        pg.wait_for_load_state()
        pg.goto(server + "/raspored?uredi=grupni")
        st = pg.evaluate(CELLS)
        assert st["n"] == st["buttons"] == 5 * 16 and st["minH"] >= 40 and len(st["widths"]) <= 2 and st["inside"], st
        assert pg.evaluate(WIDE) == 0 and not pg.locator(".ud-bar").is_visible()

        def tap(key: str):
            """A cell tapped where nothing lies over it (the bar at the foot)."""
            cell = pg.locator(f'#udForm [data-cell="{key}"]')
            cell.evaluate("c => c.scrollIntoView({block: 'center'})")
            cell.tap()
            return cell

        cell = tap(opening)
        assert cell.get_attribute("aria-pressed") == "true" and pg.locator(".ud-bar").is_visible()
        assert cell.evaluate(SIGN) == "+" and "utorak 09:00, zatvoren, otvara se" in cell.text_content()
        assert pg.locator("#udCount").inner_text() == "1 termin se otvara"
        tap(opening)
        assert cell.get_attribute("aria-pressed") == "false" and not pg.locator(".ud-bar").is_visible()
        assert cell.evaluate(SIGN) in ("none", "normal", "")
        tap(opening)
        shut = tap(closing)
        assert pg.locator("#udCount").inner_text() == "1 termin se otvara, 1 se zatvara"
        assert shut.evaluate(SIGN) == "−" and shut.get_attribute("aria-pressed") == "true"
        pg.select_option("#udSel", "reformer")                               # another kind: asks first
        pg.wait_for_selector("#confirmDlg[open]")
        assert pg.locator("#confirmTitle").text_content() == "Odbaciti označene promjene?"
        pg.click("#confirmDlg .btn-ghost")
        assert pg.url.endswith("/raspored?uredi=grupni") and pg.locator("#udSel").input_value() == "grupni"
        assert cell.get_attribute("aria-pressed") == "true"
        pg.set_viewport_size({"width": 360, "height": 740})
        assert pg.evaluate(WIDE) == 0 and pg.evaluate(CELLS)["minH"] >= 40
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.click(".ud-bar button[type=submit]")
        pg.wait_for_selector("#confirmDlg[open]")
        assert pg.locator("#confirmTitle").text_content() == "Zatvoriti sate s rezervacijama?"
        assert "Rezervirani termini zatvorenih sati ostaju u rasporedu: 1." in pg.locator("#confirmText").inner_text()
        assert "„Ukloni samo ovaj termin”" in pg.locator("#confirmText").inner_text()
        with pg.expect_navigation():
            pg.click("#confirmGo")
        assert "Tjedni raspored je promijenjen: otvoreno 1, zatvoreno 1." in pg.locator("main > .alert.ok").inner_text()
        assert pg.locator(f'#udForm [data-cell="{opening}"]').get_attribute("class") == "ud-cell is-open"
        assert not pg.locator(".ud-bar").is_visible()
        browser.close()
    assert [(x[0], x[1]) for x in slots()] == [(0, 7 * 60), (1, 9 * 60)]
    assert errors == []
