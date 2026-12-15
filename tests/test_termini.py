"""The plans sold by the number of termini (30.11.2026): individualni,
rehabilitacija, reformer (models.SLOT_PLANS).

The owner: "Individualni, rehabilitacija and reformer should be allowed to be
bought per slot not per subscription i.e. a fixed number of time slots
bought"; that evening, from the gym owner: they "should also have an expiry
date of one month, unless Amir prolongs them manually". So each uplata's
termini have a date of their own (models.Pack), which only "Produlji" moves.
What is used is read from the bookings themselves (db.fill_slots) and shared
out among the uplate (models.share_out), never stored, so it can never drift
from them: these tests book, drop, cancel, count, extend and undo, and ask
what is left and until when. The rest of
the uplata's rules (the ledger, the undo's order, the page) is
tests/test_clanarina.py's; the gym training staff add, tests/test_dvoranski.py's.
"""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import random
import re
import threading
import time
from datetime import date, datetime, timedelta
from html import unescape
from urllib.parse import unquote

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import inspect as sa_inspect, select, text as sa_text

from qmt import auth, config, db, mailer, payments, push, reminders
from qmt.models import (PLAN_TYPES, SLOT_PLANS, SLOTS_MAX, Base, Booking, Membership, Pack, Payment, SlotUse,
                        TrainingSession, User, add_month, covered_days, member_status, share_out)
from qmt.web.app import app

D = "%-d.%-m.%Y."


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


def make_user(email: str, is_trainer: bool = False) -> int:
    u = db.create_user(email, email.split("@")[0], auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, email.split("@")[0], "Test", date(1990, 1, 1), "")
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
    return u.id


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303, "login failed"
    return c


def termin(days: float = 1, kind: str = "reformer", capacity: int = 1, title: str = "REFORMER") -> int:
    """A one-off termin of `kind`, `days` from now."""
    return db.add_oneoff_session(title, datetime.now(config.TZ) + timedelta(days=days), 60, capacity, None, kind=kind)


def held(uid: int, plan: str = "reformer") -> Membership | None:
    return {m.plan: m for m in db.memberships_for(uid)}.get(plan)


def left(uid: int, plan: str = "reformer") -> int:
    return held(uid, plan).slots_left(config.today())


def until(uid: int, plan: str = "reformer") -> list[tuple[date, int]]:
    """What is left and until when, as the pages say it."""
    return db.slots_by_date(held(uid, plan), config.today())


def set_packs(uid: int, *packs: tuple[int, int, int], plan: str = "reformer") -> list[int]:
    """The plan's uplate as if bought days ago: (how many, bought so many
    days from today, last day so many days from today) for each, their
    order the ledger's. Returns their ids."""
    today = config.today()
    with db.session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == uid, Membership.plan == plan))
        rows = json.loads(m.packs)
        assert len(rows) == len(packs)
        for row, (n, since, end) in zip(rows, packs):
            row.update(n=n, since=datetime.combine(today + timedelta(days=since), datetime.min.time(),
                                                   tzinfo=config.TZ).isoformat(),
                       until=(today + timedelta(days=end)).isoformat())
        m.packs = json.dumps(rows)
        return [row["id"] for row in rows]


def said(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def member_card(page: str, email: str) -> str:
    """A member's card on /clanarine, up to the next one or the page's dialog."""
    cards = page.split('<dialog id="extDlg"')[0].split('<div class="card cl-card"')[1:]
    return next(m for m in cards if f'<span class="hint">{email}</span>' in m)


# ---------- what an uplata of termini is ----------

def test_each_uplata_buys_a_number_of_termini_for_a_month_of_their_own():
    """An uplata's termini last a month from it (the last day the same day
    next month); a later one adds its own and moves no earlier date: "unless
    Amir prolongs them manually". No next payment, no dospijeće, no cycle;
    the ledger keeps how many each bought. Only the three plans, 1 to
    SLOTS_MAX; a month's uplata of a plan held by termini is refused: none
    may turn them into a month."""
    assert SLOT_PLANS == ("individualni", "rehabilitacija", "reformer") and "poluindividualni" in PLAN_TYPES
    uid, today = make_user("ivan@test.local"), config.today()
    before = datetime.now(config.TZ)
    m = db.record_payment(uid, "reformer", slots=5)
    (pack,) = m.bought
    assert (pack.n, pack.until, pack.id) == (5, add_month(today), db.payments_for(uid)[0].id)
    assert before <= pack.since <= datetime.now(config.TZ)
    assert (m.slots_left(today), m.per_slot, m.next_payment, m.dospijece, m.paid_on) == (5, True, None, None, today)
    set_packs(uid, (5, -20, 10))
    db.record_payment(uid, "reformer", slots=10)
    assert until(uid) == [(today + timedelta(days=10), 5), (add_month(today), 10)] and left(uid) == 15
    assert [(p.plan, p.slots, p.method) for p in reversed(db.payments_for(uid))] == [
        ("reformer", 5, "dvorana"), ("reformer", 10, "dvorana")]
    for plan, n in (("grupni", 5), ("poluindividualni", 5), ("online", 5), ("reformer", 0), ("reformer", -1),
                    ("reformer", SLOTS_MAX + 1)):
        with pytest.raises(ValueError):
            db.record_payment(uid, plan, slots=n)
    with pytest.raises(ValueError):
        db.record_payment(uid, "reformer")
    assert left(uid) == 15 and len(db.payments_for(uid)) == 2
    assert db.trust_counts(db.memberships_for(uid)) == {} and db.memberships_expiring(400) == []


def test_a_month_is_clamped_as_every_month_here(monkeypatch):
    """Bought on 31.1.: until 28.2., that day included."""
    uid = make_user("ivan@test.local")
    monkeypatch.setattr(config, "today", lambda: date(2027, 1, 31))
    assert db.record_payment(uid, "reformer", slots=1).bought[0].until == date(2027, 2, 28)
    for day, n in ((date(2027, 2, 28), 1), (date(2027, 3, 1), 0)):
        assert held(uid).slots_left(day) == n, day


def test_a_row_is_held_one_way_and_an_uncounted_or_unreadable_one_sells_nothing():
    """The CHECK: by the month or by termini, never both nor neither. A row
    nobody counted raises instead of reading as all its termini left; text
    that is no such array is no termini."""
    from sqlalchemy.exc import IntegrityError
    uid, today = make_user("ivan@test.local"), config.today()
    for fields in ({}, {"packs": "[]", "next_payment": today}):
        with pytest.raises(IntegrityError), db.session_scope() as s:
            s.add(Membership(user_id=uid, plan="reformer", paid_on=today, **fields))
    for ask in (lambda m: m.slots_left(today), lambda m: m.is_active(today), lambda m: m.takes([]),
                lambda m: m.unpaid_uses):
        with pytest.raises(RuntimeError):
            ask(Membership(plan="reformer", packs="[]"))
    db.record_payment(uid, "reformer", slots=3)
    for bad in ("", "x", "{}", "[1]", "null", '[{"n": 5}]', '[{"id": 1, "n": "pet", "since": "x", "until": "y"}]'):
        with db.session_scope() as s:
            s.scalar(select(Membership)).packs = bad
        assert held(uid).bought == () and left(uid) == 0, bad
        with pytest.raises(db.MembershipRequired):
            db.book(uid, termin(1))


# ---------- which uplata's termini a booking uses ----------

def most_covered(packs, uses) -> int:
    """The most uses the packs can cover, by trying every way (augmenting
    paths): what share_out must reach."""
    units = [p for p in packs for _ in range(p.n)]
    taken: dict[int, int] = {}

    def place(u: int, seen: set) -> bool:
        for k, p in enumerate(units):
            if k not in seen and p.holds(uses[u]):
                seen.add(k)
                if k not in taken or place(taken[k], seen):
                    taken[k] = u
                    return True
        return False

    return sum(place(u, set()) for u in range(len(uses)))


def test_as_many_bookings_as_can_be_are_covered_whatever_the_dates():
    """share_out against every way there is, on 600 random sets of uplate
    and bookings: it covers as many as can be covered (else a member would
    be refused a termin he paid for), never more than an uplata bought, none
    outside its dates; and `takes` says yes exactly when one more can be
    covered beside all that is booked."""
    rnd = random.Random(30112026)
    day0 = date(2027, 1, 1)

    def use(day: int, hour: int) -> SlotUse:
        d = day0 + timedelta(days=day)
        return SlotUse(datetime(d.year, d.month, d.day, hour, tzinfo=config.TZ), d)

    for _ in range(600):
        packs = []
        for i in range(rnd.randint(1, 4)):
            first = rnd.randint(0, 20)
            packs.append(Pack(i + 1, rnd.randint(1, 3), use(first, rnd.randint(0, 23)).at,
                              day0 + timedelta(days=first + rnd.randint(0, 15))))
        uses = [use(rnd.randint(0, 36), rnd.randint(0, 23)) for _ in range(rnd.randint(0, 9))]
        shares, without = share_out(packs, uses)
        assert sum(map(len, shares)) == most_covered(packs, uses), (packs, uses)
        assert sum(map(len, shares)) + len(without) == len(uses)
        for pack, used in zip(packs, shares):
            assert len(used) <= pack.n and all(pack.holds(u) for u in used)
        m = Membership(plan="reformer", packs="[]")
        m.packs = json.dumps([{"id": k.id, "n": k.n, "since": k.since.isoformat(), "until": k.until.isoformat()}
                              for k in packs])
        m.slot_uses = uses
        one = use(rnd.randint(0, 36), 12)
        more = most_covered(packs, [*uses, one]) > most_covered(packs, uses)
        assert m.takes([one]) == int(more), (packs, uses, one)


def test_what_ends_first_is_used_first():
    uid, today = make_user("ivan@test.local"), config.today()
    db.record_payment(uid, "reformer", slots=2)
    db.record_payment(uid, "reformer", slots=3)
    set_packs(uid, (2, -25, 5), (3, -1, 29))
    db.book(uid, termin(2))
    assert until(uid) == [(today + timedelta(days=5), 1), (today + timedelta(days=29), 3)]
    late = termin(9)                                                  # after the first ones' last day: the second's
    db.book(uid, late)
    assert until(uid) == [(today + timedelta(days=5), 1), (today + timedelta(days=29), 2)]
    db.book(uid, termin(3))
    db.book(uid, termin(4))
    assert until(uid) == [(today + timedelta(days=29), 1)]
    db.cancel_booking(uid, late)                                      # each back where it was
    assert until(uid) == [(today + timedelta(days=29), 2)]


# ---------- booking ----------

def test_each_booking_uses_one_and_a_dropped_or_cancelled_one_comes_back():
    """Booked, one fewer; dropped in time or cancelled by the trainer, one
    more (and one fewer again if he puts it back); another kind's booking
    uses none. With none left, book() refuses with the way to more (the
    plan's key, as the membership's refusal has)."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "reformer", slots=2)
    db.record_payment(uid, "individualni", slots=1)
    one, two, three = (termin(k) for k in (1, 2, 3))
    db.book(uid, termin(1, kind="individualni", title="Individualni trening"))
    assert (left(uid), left(uid, "individualni")) == (2, 0)
    db.book(uid, one)
    db.book(uid, two)
    assert left(uid) == 0
    with pytest.raises(db.MembershipRequired, match="^Nemaš više termina za „Reformer” — dokupi ih.$") as e:
        db.book(uid, three)
    assert e.value.kind == "reformer" and db.user_booking_ids(uid, [one, two, three]) == {one, two}
    with pytest.raises(db.BookingError, match="Već si rezervirao/la"):                # his own already: said so first
        db.book(uid, one)
    db.cancel_booking(uid, one)                                                        # dropped in time
    assert left(uid) == 1
    db.set_session_canceled(two, True)                                                 # the trainer's
    assert left(uid) == 2
    db.book(uid, three)
    db.set_session_canceled(two, False)
    assert left(uid) == 0


def test_a_termin_after_their_last_day_is_not_booked():
    """Their last day included. What is left but ends before the termin
    cannot pay for it, and the refusal says until when; unused ones that
    have ended are gone, and it says that."""
    uid, today = make_user("ivan@test.local"), config.today()
    db.record_payment(uid, "reformer", slots=3)
    set_packs(uid, (3, -20, 6))
    end = today + timedelta(days=6)
    on = db.add_oneoff_session("REFORMER", datetime(end.year, end.month, end.day, 23, 30, tzinfo=config.TZ), 60, 1,
                               None, kind="reformer")
    after = end + timedelta(days=1)
    past = db.add_oneoff_session("REFORMER", datetime(after.year, after.month, after.day, 0, 5, tzinfo=config.TZ), 60,
                                 1, None, kind="reformer")
    db.book(uid, on)
    with pytest.raises(db.MembershipRequired) as e:
        db.book(uid, past)
    assert str(e.value) == f"Tvoji termini za „Reformer” vrijede do {end:%-d.%-m.} — za kasnije termine ih dokupi."
    assert e.value.kind == "reformer" and left(uid) == 2
    db.record_payment(uid, "reformer", slots=1)                       # a new uplata reaches it, the old ones do not
    db.book(uid, past)
    assert until(uid) == [(end, 2)]
    with pytest.raises(db.MembershipRequired, match="vrijede do"):
        db.book(uid, termin(8))
    db.cancel_booking(uid, on), db.cancel_booking(uid, past)
    set_packs(uid, (3, -40, -1), (1, -35, -4))
    assert left(uid) == 0 and db.active_plan_kinds(uid) == set()
    with pytest.raises(db.MembershipRequired) as e:
        db.book(uid, termin(1))
    gone = today - timedelta(days=1)
    assert str(e.value) == f"Tvoji termini za „Reformer” istekli su {gone:%-d.%-m.} — dokupi nove ili se javi treneru."


def test_termini_that_ended_long_ago_are_not_why_there_is_none_now():
    """Two ended unused, then one bought and used: he has used them up, on
    his card, on staff's and in the refusal, not "istekli su …"."""
    uid, today = make_user("ivan@test.local"), config.today()
    make_user("trener@test.local", is_trainer=True)
    db.record_payment(uid, "reformer", slots=2)
    db.record_payment(uid, "reformer", slots=1)
    set_packs(uid, (2, -60, -30), (1, -5, 25))
    db.book(uid, termin(2))
    assert held(uid).ended_unused(today) is None and left(uid) == 0
    with pytest.raises(db.MembershipRequired, match="^Nemaš više termina za „Reformer” — dokupi ih.$"):
        db.book(uid, termin(3))
    page = said(client_for("ivan@test.local").get("/moja-clanarina").text)
    assert "Nemaš više termina za rezervaciju." in page and "istekli su" not in page and "iskorišteno" in page
    card = said(member_card(client_for("trener@test.local").get("/clanarine").text, "ivan@test.local"))
    assert "Preostalo 0 od 1 termina" in card and "iskorišteno" in card and "istekli" not in card


def test_the_day_after_they_end_unused_his_card_says_so(monkeypatch):
    """One of two used on their last day, the other ended: the plan still
    runs the next day (that training is his to write), but his card is
    not green with nothing left."""
    uid, today = make_user("ivan@test.local"), config.today()
    db.record_payment(uid, "reformer", slots=2)
    set_packs(uid, (2, -25, 1))
    sid = termin(1)
    with db.session_scope() as s:
        x = s.get(TrainingSession, sid)
        x.starts_at = datetime.combine(today + timedelta(days=1), datetime.max.time(), tzinfo=config.TZ).replace(microsecond=0)
    db.book(uid, sid)
    end = today + timedelta(days=1)
    monkeypatch.setattr(config, "today", lambda: end + timedelta(days=1))
    m = held(uid)
    assert m.is_active(config.today()) and m.ended_unused(config.today()) == end and m.ended_unused(end) is None
    page = client_for("ivan@test.local").get("/moja-clanarina").text
    start = page.rindex("<section", 0, page.index('id="plan-reformer"'))
    card = page[start:page.index("</section>", start)]
    assert f"Neiskorišteni termini istekli su {end:{D}}" in said(card)
    assert 'class="chip ok"' not in card and '<span class="chip lapsed"><span class="t">istekla</span></span>' in card


def test_a_booked_termin_stays_when_the_unused_ones_end():
    """Nothing is taken back: a booking made in time keeps its termin."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "reformer", slots=2)
    set_packs(uid, (2, -10, 3))
    sid = termin(2)
    db.book(uid, sid)
    m, after = held(uid), config.today() + timedelta(days=4)
    assert db.user_booking_ids(uid, [sid]) == {sid} and m.slots_left(after) == 0 and m.unpaid_uses == []
    assert [(k.n, n) for k, n in m.unused_packs(after)] == [(2, 1)]


def test_the_window_bounds_a_booking_too():
    """A termin on the booking window's last day is booked as tomorrow's
    is, and one past it is refused for the window, whatever is left."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "rehabilitacija", slots=3)
    set_packs(uid, (3, 0, 60), plan="rehabilitacija")
    last = db.booking_window(config.today())[1]
    inside = db.add_oneoff_session("Rehabilitacija", datetime(last.year, last.month, last.day, 23, tzinfo=config.TZ),
                                   45, 1, None, kind="rehabilitacija")
    day = last + timedelta(days=1)
    outside = db.add_oneoff_session("Rehabilitacija", datetime(day.year, day.month, day.day, 9, tzinfo=config.TZ),
                                    45, 1, None, kind="rehabilitacija")
    db.book(uid, inside)
    with pytest.raises(db.BookingError, match="Rezervacije su moguće do"):
        db.book(uid, outside)
    assert left(uid, "rehabilitacija") == 2


def test_the_last_termin_is_booked_once():
    """Six bookings of six termini at once for a member with one left: one
    goes in (the membership's row FOR UPDATE, counted once it is held), the
    rest are refused, again and again. Two connections and more."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "reformer", slots=1)
    for round_ in range(3):
        sids = [termin(1 + round_ + k / 24) for k in range(6)]
        out: list = [None] * len(sids)
        start = threading.Barrier(len(sids))

        def go(i: int) -> None:
            start.wait()
            try:
                db.book(uid, sids[i])
                out[i] = "booked"
            except db.BookingError as e:
                out[i] = str(e)

        threads = [threading.Thread(target=go, args=(i,)) for i in range(len(sids))]
        for th in threads:
            th.start()
        for th in threads:
            th.join(20)
        assert out.count("booked") == 1 and len([o for o in out if o and "Nemaš više termina" in o]) == 5, out
        assert left(uid) == 0
        db.record_payment(uid, "reformer", slots=1)


def test_a_weekly_series_stops_when_the_termini_run_out():
    """The offer counts no more weeks than there are termini left, the run
    books that many and says why it stopped, on the page it comes back to
    too; with none left there is no offer."""
    uid = make_user("ivan@test.local")
    day = config.today() - timedelta(days=config.today().weekday()) + timedelta(days=8)      # next week's Tuesday
    tid = db.add_template("REFORMER", day.weekday(), 18 * 60, 60, 1, None, kind="reformer")
    db.materialize_week(day - timedelta(days=day.weekday()))
    with db.session_scope() as s:
        sid = s.scalar(select(TrainingSession.id).where(TrainingSession.template_id == tid))
    db.record_payment(uid, "reformer", slots=2)
    db.book(uid, sid)
    offer = db.series_preview(uid, sid)
    assert (offer["n"], offer["last"]) == (1, day + timedelta(days=7))
    assert offer["until"] == min(db.booking_window(config.today())[1], add_month(config.today()))
    c = client_for("ivan@test.local")
    r = c.post(f"/book/{sid}/series", data={"week": "", "day": ""}, follow_redirects=False)
    where = unquote(r.headers["location"])
    assert "Rezervirano još 1 termin" in where and "nemaš više kupljenih termina, ostatak nije rezerviran" in where
    assert "termini=0" in where and left(uid) == 0
    dialog = c.get(r.headers["location"]).text.split('<dialog id="seriesDlg"', 1)[1].split("</dialog>", 1)[0]
    assert "Nemaš više kupljenih termina, ostatak nije rezerviran." in dialog and "Paket od" not in dialog
    assert db.series_preview(uid, sid) is None


def test_a_weekly_series_never_passes_the_last_day():
    """Four termini left that end in the series' second week: two weeks
    offered, two booked."""
    uid = make_user("ivan@test.local")
    today = config.today()
    day = today - timedelta(days=today.weekday()) + timedelta(days=7)                        # next week's Monday
    tid = db.add_template("REFORMER", day.weekday(), 18 * 60, 60, 1, None, kind="reformer")
    db.materialize_week(day)
    with db.session_scope() as s:
        sid = s.scalar(select(TrainingSession.id).where(TrainingSession.template_id == tid))
    db.record_payment(uid, "reformer", slots=4)
    end = day + timedelta(days=8)                                                            # the week after, its Tuesday
    set_packs(uid, (4, -20, (end - today).days))
    db.book(uid, sid)
    assert db.series_preview(uid, sid) == {"n": 1, "last": day + timedelta(days=7), "until": end}
    report = db.book_series(uid, sid)
    assert report["booked"] == [day + timedelta(days=7)] and report["stopped"] is None and left(uid) == 2
    # one more that lasts longer: three are left, and one week can be booked
    # past the others' last day, not three
    db.record_payment(uid, "reformer", slots=1)
    set_packs(uid, (4, -20, (end - today).days), (1, -1, 60))
    offer = db.series_preview(uid, sid)
    assert left(uid) == 3 and offer["n"] == 2 and offer["last"] == day + timedelta(days=14)


# ---------- while the plan runs ----------

def test_the_plan_runs_while_one_is_left_and_until_the_day_after_the_last(monkeypatch):
    """Runs (active_plan_kinds, the member's status, the lists, the gym tab):
    while a termin is left, to its last day and no grace week after it; with
    none left until the end of the day after the last one booked, when that
    termin's training is still the member's to write. Never due (amber): it
    is paid before it is booked."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "reformer", slots=1)
    today = config.today()
    far, end = today + timedelta(days=900), add_month(today)
    assert db.active_plan_kinds(uid) == {"reformer"}
    for on, status in ((end, "active"), (end + timedelta(days=1), "lapsed"), (far, "lapsed")):
        assert db.member_statuses([uid], on) == {uid: status}, on
    sid = termin(2)
    db.book(uid, sid)
    with db.session_scope() as s:
        day = s.get(TrainingSession, sid).starts_at.astimezone(config.TZ).date()
    for on, status in ((today, "active"), (day, "active"), (day + timedelta(days=1), "active"),
                       (day + timedelta(days=2), "lapsed"), (far, "lapsed")):
        assert db.member_statuses([uid], on) == {uid: status}, on
        assert not held(uid).is_due(on) and member_status(db.memberships_for(uid), on) == status
    monkeypatch.setattr(config, "today", lambda: day + timedelta(days=1))
    assert db.active_plan_kinds(uid) == {"reformer"}
    monkeypatch.setattr(config, "today", lambda: day + timedelta(days=2))
    assert db.active_plan_kinds(uid) == set()
    assert [row["plans"][0].is_active(config.today()) for row in db.memberships_overview() if row["plans"]] == [False]


def test_a_training_staff_count_against_the_plan_uses_one():
    """A training staff add outside a termin against a plan held by termini
    uses one as a booking does, of the day it was held; held when there was
    none, one of the day it was recorded (he trained first and paid after).
    Not after their last day, and refused with none left; moved to another
    day it gives its own back first; deleted, it comes back. Their form
    says how many are left."""
    from qmt.web import app as web
    uid, today = make_user("ivan@test.local"), config.today()
    db.record_payment(uid, "reformer", slots=2)
    assert ("reformer", "Reformer · još 2 termina") in web._gym_plans(uid)
    yesterday = db.add_gym_outside(uid, today - timedelta(days=1), plan="reformer")       # before it was bought: chosen
    assert left(uid) == 1 and ("reformer", "Reformer · još 1 termin") in web._gym_plans(uid)
    end = add_month(today)
    with pytest.raises(db.BookingError) as e:
        db.add_gym_outside(uid, end + timedelta(days=1), plan="reformer")
    assert str(e.value) == f"Termini člana vrijede do {end:%-d.%-m.} — za kasniji dan ih treba produljiti."
    ahead = db.add_gym_outside(uid, end, plan="reformer")
    assert left(uid) == 0 and max(u.day for u in held(uid).slot_uses) == end
    with pytest.raises(db.BookingError, match="^Član nema više kupljenih termina za ovaj plan.$"):
        db.add_gym_outside(uid, today, plan="reformer")
    with pytest.raises(db.MembershipRequired):
        db.book(uid, termin(1))
    with db.session_scope() as s:
        g = s.get(db.GymTraining, ahead)
        m = db._membership(s, uid, "reformer", lock=True)
        db._gym_plan_room(s, m, today, skip=g)                                              # a move: its own place
        db._gym_plan_room(s, m, end, skip=g)
        for day, kw in ((today, {}), (end + timedelta(days=1), {"skip": g})):
            with pytest.raises(db.BookingError):
                db._gym_plan_room(s, m, day, **kw)
        s.delete(s.get(db.GymTraining, yesterday))
    assert left(uid) == 1


def test_a_training_is_paid_by_the_termini_of_the_day_it_was_held():
    """Recorded late, after a new uplata: the old ones' that still had one
    on its day, not the new ones'."""
    uid, today = make_user("ivan@test.local"), config.today()
    db.record_payment(uid, "reformer", slots=1)
    db.record_payment(uid, "reformer", slots=2)
    set_packs(uid, (1, -35, -5), (2, -3, 27))
    db.add_gym_outside(uid, today - timedelta(days=6), plan="reformer")
    assert until(uid) == [(today + timedelta(days=27), 2)] and held(uid).unpaid_uses == []
    db.add_gym_outside(uid, today - timedelta(days=4), plan="reformer")                    # between the two: today's
    assert left(uid) == 1


# ---------- "Produlji" ----------

def test_staff_prolong_one_uplata_s_termini_and_undo_it():
    """"unless Amir prolongs them manually": so many days after their last
    day, or after today once it has passed (they are his again), the
    uplata chosen alone. What is used stays used, no other date moves,
    nothing is paid. Nothing unused, or an uplata that is not his, is
    refused. Its undo puts the date back, in one order with the uplate's."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid, today = make_user("ivan@test.local"), config.today()
    with pytest.raises(db.BookingError, match="više nema ovu članarinu"):
        db.extend_membership(uid, "reformer", 5)
    for n in (2, 3, 1):
        db.record_payment(uid, "reformer", slots=n)
    ended, running, used_up = set_packs(uid, (2, -40, -10), (3, -20, 8), (1, -2, 28))
    db.book(uid, termin(10))                                          # the last one's, all of it
    assert [k.id for k, _ in held(uid).unused_packs(today)] == [running, ended]

    def ends() -> dict[int, int]:
        return {k.id: (k.until - today).days for k in held(uid).bought}

    m = db.extend_membership(uid, "reformer", 7, extra=3, by=coach, pack=running)
    assert ends() == {ended: -10, running: 15, used_up: 28} and m.slots_left(today) == 3     # extra: nothing here
    # (the booking of day 10 takes what ends first that holds it, now this one's)
    assert left(uid) == 3 and len(db.payments_for(uid)) == 3
    db.void_last_extension(uid, "reformer", coach)
    assert ends() == {ended: -10, running: 8, used_up: 28}
    db.extend_membership(uid, "reformer", 4, by=coach, pack=ended)
    assert ends() == {ended: 4, running: 8, used_up: 28} and left(uid) == 5
    db.book(uid, termin(3))
    assert until(uid)[0] == (today + timedelta(days=4), 1)
    for bad in (used_up, 999999, 0, -1):
        with pytest.raises(db.BookingError, match="^Nema neiskorištenih termina koji bi se produljili.$"):
            db.extend_membership(uid, "reformer", 5, pack=bad)
    for days in (0, -1, db.EXTEND_MAX_DAYS + 1):
        with pytest.raises(db.BookingError, match="Upiši od 1 do"):
            db.extend_membership(uid, "reformer", days, pack=running)
    db.extend_membership(uid, "reformer", 1)                          # none named: the first that ends
    assert ends()[ended] == 5
    with pytest.raises(db.BookingError, match="prvo poništi produljenje"):
        db.void_last_payment(uid, "reformer", coach)
    db.void_last_extension(uid, "reformer", coach), db.void_last_extension(uid, "reformer", coach)
    assert ends()[ended] == -10
    db.void_last_payment(uid, "reformer", coach)
    assert [k.id for k in held(uid).bought] == [ended, running]


def test_a_new_uplata_after_an_extension_keeps_its_date():
    coach = make_user("trener@test.local", is_trainer=True)
    uid, today = make_user("ivan@test.local"), config.today()
    db.record_payment(uid, "reformer", slots=2)
    set_packs(uid, (2, -20, 10))
    db.extend_membership(uid, "reformer", 10, by=coach)
    db.record_payment(uid, "reformer", slots=4)
    assert until(uid) == [(today + timedelta(days=20), 2), (add_month(today), 4)]
    with pytest.raises(db.BookingError, match="Nema produljenja"):     # the uplata is the newer: first undone
        db.void_last_extension(uid, "reformer", coach)
    db.void_last_payment(uid, "reformer", coach)
    assert until(uid) == [(today + timedelta(days=20), 2)]


def test_two_extensions_and_a_booking_at_once_lose_nothing():
    uid, today = make_user("ivan@test.local"), config.today()
    db.record_payment(uid, "reformer", slots=3)
    set_packs(uid, (3, -20, 5))
    sid, gate, failed = termin(2), threading.Barrier(5), []

    def go(step) -> None:
        gate.wait()
        try:
            step()
        except Exception as e:                           # noqa: BLE001
            failed.append(e)

    threads = [threading.Thread(target=go, args=(step,)) for step in
               [lambda: db.extend_membership(uid, "reformer", 3)] * 4 + [lambda: db.book(uid, sid)]]
    for th in threads:
        th.start()
    for th in threads:
        th.join(20)
    assert failed == [] and until(uid) == [(today + timedelta(days=17), 2)]


# ---------- the reminder ----------

def test_unused_termini_are_reminded_of_before_they_end_once_a_date(monkeypatch):
    """Staff's days before their last day (7 by default since 5.12.2026,
    the owner: "the 3 days … seems quite short since there wont be enough
    time to even use them up"), one way a member: a notification to one
    with a device, an email to one without; how many and until when, once;
    nothing for one with none unused or ended already, nor yet for one
    further off; moved on by staff, the new date is a new reminder."""
    uid, spent, gone, far = (make_user(f"{n}@test.local") for n in ("ivan", "ana", "gone", "far"))
    today = config.today()
    for who in (uid, spent, gone, far):
        db.record_payment(who, "reformer", slots=2)
    set_packs(uid, (2, -28, 3)); set_packs(spent, (2, -28, 3)); set_packs(gone, (2, -28, -1)); set_packs(far, (2, -20, 9))
    for k in (1, 2):
        db.book(spent, termin(k))
    end = today + timedelta(days=3)
    assert db.push_settings().slots_days == 7
    assert [(u.id, m.plan, day, n) for u, m, day, n in db.slots_expiring(7)] == [(uid, "reformer", end, 2)]

    db.add_push_device(uid, "https://fcm.googleapis.com/x", "p", "s")
    mails, notes = [], []
    monkeypatch.setattr(config, "email_enabled", lambda: True)
    monkeypatch.setattr(mailer, "_send", lambda to, subject, html, text=None: mails.append((to, subject, " ".join(html.split()))) or True)
    monkeypatch.setattr(push, "send", lambda device, message, *a: notes.append(message) or "sent")
    noon = datetime.now(config.TZ).replace(hour=12, minute=0)
    assert reminders.run_once(noon) == {"clanarina": 0, "termin": 0, "push": 1, "failed": 0}
    assert mails == [] and notes == [{"title": "Termini uskoro istječu", "body": f"Reformer: još 2 termina, do {end:{D}}",
                                      "url": "/raspored", "tag": "termini-reformer"}]
    assert not any(reminders.run_once(noon).values())
    db.drop_push_device(uid, "https://fcm.googleapis.com/x")
    db.extend_membership(uid, "reformer", 1)                            # a new date, and no device now: an email
    assert reminders.run_once(noon) == {"clanarina": 1, "termin": 0, "push": 0, "failed": 0}
    (to, subject, html), = mails
    assert (to, subject) == ("ivan@test.local", "Termini uskoro istječu — Reformer")
    assert f"<strong>2 termina</strong> (Reformer), do <strong>{end + timedelta(days=1):{D}}</strong>" in html
    assert "/raspored" in html and "Javi se treneru prije tog dana." in html
    monkeypatch.setattr(config, "today", lambda: today + timedelta(days=3))
    assert reminders.run_once(noon)["clanarina"] == 1 and mails[-1][0] == "far@test.local"     # six days: his
    for plan in SLOT_PLANS:
        assert len(f"{plan}:termini:2026-12-30") <= db.ReminderLog.__table__.c.ref.type.length


# ---------- the undo, the old monthly plans, the card payments ----------

def test_an_undone_uplata_takes_its_termini_back_bookings_staying():
    """Newest first, as every uplata: the second's ten go, the first's two
    stay with their date; a booking none of them covers stays too (staff see
    how many have no uplata, the member reads 0 and books none) and the next
    uplata covers it first, one already held as well; the first undone
    removes the plan. Bought again afterwards, the termini still ahead that
    he booked count."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "reformer", slots=2)
    first = held(uid).bought
    db.record_payment(uid, "reformer", slots=10)
    sids = [termin(k) for k in (1, 2, 3)]
    for sid in sids:
        db.book(uid, sid)
    assert left(uid) == 9
    p, m = db.void_last_payment(uid, "reformer", coach)
    assert (p.slots, m.bought, m.slots_left(config.today()), len(m.unpaid_uses)) == (10, first, 0, 1)
    assert db.user_booking_ids(uid, sids) == set(sids)
    t, c = client_for("trener@test.local"), client_for("ivan@test.local")
    card = said(member_card(t.get("/clanarine").text, "ivan@test.local"))
    assert "Preostalo 0 od 2 termina" in card and "1 termin bez uplate" in card
    assert "Preostalo termina 0 od 2" in said(c.get("/moja-clanarina").text)
    with pytest.raises(db.MembershipRequired):
        db.book(uid, termin(4))
    db.record_payment(uid, "reformer", slots=3)
    assert left(uid) == 2
    db.void_last_payment(uid, "reformer", coach)
    db.void_last_payment(uid, "reformer", coach)
    assert held(uid) is None and db.user_booking_ids(uid, sids) == set(sids)
    db.record_payment(uid, "reformer", slots=5)
    assert left(uid) == 2                                                             # the three still ahead are used


def test_a_new_uplata_covers_first_what_was_held_without_one():
    """A termin already held whose uplata was undone: the next one starts
    with it, and its last day is still a month from that uplata."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid, today = make_user("ivan@test.local"), config.today()
    db.record_payment(uid, "reformer", slots=1)
    set_packs(uid, (1, -10, 20))
    db.add_gym_outside(uid, today - timedelta(days=4), plan="reformer")
    db.record_payment(uid, "reformer", slots=2)
    db.add_gym_outside(uid, today, plan="reformer")
    db.void_last_payment(uid, "reformer", coach)
    owed = held(uid).unpaid_uses
    assert len(owed) == 1 and left(uid) == 0
    m = db.record_payment(uid, "reformer", slots=3)
    assert m.unpaid_uses == [] and left(uid) == 2 and m.bought[-1].until == add_month(today)
    assert m.bought[-1].since <= owed[0].at


def test_a_monthly_plan_from_before_stays_until_its_next_uplata():
    """A member who held one of the three by the month (a row from before
    30.11.2026) keeps its dates and books by them; his next uplata of it
    buys termini and the month ends there; undone, the month is back as it
    was, dates and all."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    m = db.record_payment(uid, "individualni")                                        # as it was recorded until then
    due = m.next_payment
    assert not m.per_slot and m.is_active(config.today()) and db.active_plan_kinds(uid) == {"individualni"}
    db.book(uid, termin(1, kind="individualni", title="Individualni trening"))
    t = client_for("trener@test.local")
    card = member_card(t.get("/clanarine").text, "ivan@test.local")
    # its uplata's dialog (#uplDlg, since 7.12.2026 in the confirm's place) says the month ends there
    assert f"{due:{D}}" in card and 'name="slots"' in card and 'data-by="slots"' in card and 'data-legacy="1"' in card
    r = t.post(f"/clanarine/{uid}/uplata", data={"plan": "individualni", "slots": "4"}, follow_redirects=False)
    assert (f"uplata evidentirana — 4 termina do {add_month(config.today()):{D}}, ukupno preostalo 3."
            in unquote(r.headers["location"]))                                         # the one ahead is used
    m = held(uid, "individualni")
    assert (m.per_slot, m.next_payment, m.bought[0].n, left(uid, "individualni")) == (True, None, 4, 3)
    db.void_last_payment(uid, "individualni", coach)
    m = held(uid, "individualni")
    assert (m.per_slot, m.next_payment, m.packs) == (False, due, None)


def test_no_card_subscription_for_a_plan_sold_by_termini(monkeypatch):
    """A Stripe Price for one of the three sells nothing: a monthly
    subscription would buy a month of what is bought by number."""
    monkeypatch.setattr(payments, "enabled", lambda: True)
    monkeypatch.setattr(payments, "price_ids", lambda plan: {None: "price_1"})
    assert payments.sellable_plans() == set(PLAN_TYPES) - set(SLOT_PLANS)


# ---------- the pages ----------

def test_the_raspored_says_what_is_left_and_until_when():
    """Under the week and the month, what is left of each plan held by
    termini and until when, with the way to more. With none left its
    termini say "nema više termina" and offer nothing (a card or a phone's
    row), while a termin he holds keeps its way out; one after their last
    day offers nothing either, as book() would refuse it; a repeat is
    bounded by that day. The month asks a member with only such plans for
    no membership."""
    uid, today = make_user("ivan@test.local"), config.today()
    db.record_payment(uid, "reformer", slots=1)
    db.record_payment(uid, "individualni", slots=4)
    end = f"{add_month(today):%-d.%-m.}"
    c = client_for("ivan@test.local")
    # two termini of one day (5.12.2026: "1 and 1.1 days from now" fell in two
    # weeks on a Saturday evening, the second off the page): 10:00 and 11:00
    # two days on, always in one week and inside the window
    d2 = today + timedelta(days=2)
    sid, other = (db.add_oneoff_session("REFORMER", datetime(d2.year, d2.month, d2.day, h, tzinfo=config.TZ), 60, 1,
                                        None, kind="reformer") for h in (10, 11))
    with db.session_scope() as s:
        day = s.get(TrainingSession, sid).starts_at.astimezone(config.TZ).date()
    week = f"/raspored?week={day}&day={day}"
    page = c.get(week).text
    assert f"Preostali termini: Individualni trening 4 do {end} · Reformer 1 do {end}" in said(page)
    assert page.count(f'action="/book/{sid}"') == 1 and "nema više termina" not in said(page)
    assert "potrebna članarina" not in page and "Nemaš aktivnu članarinu" not in said(page)
    month = said(c.get("/raspored?view=month").text)
    assert f"Individualni trening 4 do {end} · Reformer 1 do {end}" in month and "Nemaš aktivnu članarinu" not in month
    db.book(uid, sid)
    page = c.get(week).text
    assert f"Preostali termini: Individualni trening 4 do {end} · Reformer 0" in said(page)
    assert f'action="/book/{other}"' not in page and f'action="/cancel/{sid}"' in page
    assert page.count('<span class="need"><span class="t">nema više termina</span></span>') == 1   # the other's row
    r = c.post(f"/book/{other}", data={"week": ""}, follow_redirects=False)
    assert "Nemaš više termina za „Reformer”" in unquote(r.headers["location"]) and "cta=reformer" in r.headers["location"]

    # two dates, and a termin after the only ones left
    db.record_payment(uid, "individualni", slots=2)
    set_packs(uid, (4, -25, 2), (2, -1, 29), plan="individualni")
    a, b = today + timedelta(days=2), today + timedelta(days=29)
    assert f"Individualni trening 4 do {a:%-d.%-m.}, 2 do {b:%-d.%-m.}" in said(c.get(week).text)
    set_packs(uid, (4, -25, 2), (2, -28, 2), plan="individualni")
    for days, offered in ((2, 1), (3, 0)):
        d = today + timedelta(days=days)
        x = db.add_oneoff_session("Individualni trening", datetime(d.year, d.month, d.day, 20, tzinfo=config.TZ), 60,
                                  1, None, kind="individualni")
        page = c.get(f"/raspored?week={d}&day={d}").text
        assert (f'action="/book/{x}"' in page) == bool(offered), days
        assert "nema više termina" not in said(page).split("Moje rezervacije")[0] or days == 2


def test_the_days_they_last_are_green_and_no_day_amber():
    """The month's and the strip's tint (30.11.2026): each uplata's days,
    from it to their last one; all used, to the day of the last of them."""
    uid, today = make_user("ivan@test.local"), config.today()
    db.record_payment(uid, "reformer", slots=2)
    db.record_payment(uid, "reformer", slots=1)
    set_packs(uid, (2, -30, -8), (1, -3, 12))

    def tinted() -> list[int]:
        days = covered_days(db.memberships_for(uid), today - timedelta(days=60), today + timedelta(days=60), today)
        assert set(days.values()) <= {"active"}
        return sorted((d - today).days for d in days)

    assert tinted() == [*range(-30, -7), *range(-3, 13)]
    db.book(uid, termin(5))
    assert tinted() == [*range(-30, -7), *range(-3, (held(uid).slot_uses[-1].day - today).days + 1)]


def test_moja_clanarina_shows_the_termini_and_until_when():
    """A plan held by termini: what is left of what was bought, until when
    (each date its own), when it was last paid; no next payment. Used up,
    its chip says "iskorišteno"; ended unused, "istekla", with the day and
    whom to ask."""
    uid, today = make_user("ivan@test.local"), config.today()
    db.record_payment(uid, "reformer", slots=3)
    db.book(uid, termin(1))
    c = client_for("ivan@test.local")

    def card() -> str:
        page = c.get("/moja-clanarina").text
        start = page.rindex("<section", 0, page.index('id="plan-reformer"'))
        return page[start:page.index("</section>", start)]

    seen = said(card())
    assert f"Preostalo termina 2 od 3 Vrijede do {add_month(today):{D}}" in seen and f"Uplaćeno {today:{D}}" in seen
    assert "Neiskorišteni termini istječu na taj datum. Otkazan na vrijeme, termin ti se vraća." in seen
    assert "Sljedeća uplata" not in seen and 'class="chip ok"' in card()
    db.record_payment(uid, "reformer", slots=8)
    set_packs(uid, (3, -20, 9), (8, 0, 30))
    a, b = today + timedelta(days=9), today + timedelta(days=30)
    assert f"Preostalo termina 10 od 11 Vrijede do {a:{D}} (2 termina), {b:{D}} (8 termina)" in said(card())
    set_packs(uid, (3, -60, -12), (8, -32, -2))
    seen = said(card())
    gone = today - timedelta(days=2)
    assert f"Neiskorišteni termini istekli su {gone:{D}} Dokupi nove ili se javi treneru." in seen
    assert "Preostalo termina 0 od 8" in seen and "Vrijede do" not in seen
    other = make_user("ana@test.local")
    db.record_payment(other, "reformer", slots=1)
    db.book(other, termin(2))
    c = client_for("ana@test.local")
    seen = said(card())
    assert "Preostalo termina 0 od 1" in seen and "Nemaš više termina za rezervaciju." in seen
    assert '<span class="chip off"><span class="t">iskorišteno</span></span>' in card()


def test_staff_record_prolong_and_undo_termini():
    """/clanarine: a plan sold by termini takes their number (1 to 100), on
    its row and in the add form, which say until when they will last; its
    row says what is left and until when, its "Produlji" offers the uplate
    with unused termini, and each undo says what it takes back. A number
    out of range, none, or a month's fields record nothing."""
    make_user("trener@test.local", is_trainer=True)
    uid, today = make_user("ivan@test.local"), config.today()
    end = f"{add_month(today):{D}}"
    t = client_for("trener@test.local")
    card = member_card(t.get("/clanarine").text, "ivan@test.local")
    assert re.findall(r'<option value="(\w+)"( data-slots)?>', card)[:len(PLAN_TYPES)] == [
        (p, " data-slots" if p in SLOT_PLANS else "") for p in PLAN_TYPES]
    # the add form's uplata dialog (#uplDlg since 7.12.2026): a new plan's dates, by termini a month on
    fresh = f'data-dates="{today.isoformat()} {today.isoformat()} {add_month(today).isoformat()}"'
    assert f'data-upl="new" data-new="1" data-who="ivan Test"\n        {fresh}' in card

    def post(what: str, **data) -> str:
        r = t.post(f"/clanarine/{uid}/{what}", data={"plan": "reformer", **data}, follow_redirects=False)
        return unquote(r.headers["location"])

    for data in ({}, {"slots": ""}, {"slots": "0"}, {"slots": "101"}, {"slots": "-5"}, {"slots": "x"}, {"sessions": "8"}):
        assert post("uplata", **data) == "/clanarine?error=Upiši od 1 do 100 termina.", data
    assert held(uid) is None and db.payments_for(uid) == []
    said_ = "/clanarine?ok=Reformer: uplata evidentirana — "
    assert post("uplata", slots="5") == f"{said_}5 termina do {end}, ukupno preostalo 5."
    assert post("uplata", slots="1") == f"{said_}1 termin do {end}, ukupno preostalo 6."
    db.book(uid, termin(1))
    old, new = set_packs(uid, (5, -20, 10), (1, 0, 30))
    a, b = (f"{today + timedelta(days=n):{D}}" for n in (10, 30))
    card = member_card(t.get("/clanarine").text, "ivan@test.local")
    seen = said(card)
    assert f"Preostalo 5 od 6 termina vrijede do {a} (4 termina), {b} (1 termin)" in seen
    assert f"Uplata dodaje upisani broj termina; vrijede do {end}" in seen and "Dospijeće " not in card
    assert re.search(r'data-upl="row" data-who="ivan Test" data-label="Reformer"\s+data-by="slots"\s+' + fresh, card)
    offered = json.loads(unescape(re.search(r'data-plan="reformer"[^>]*data-packs="([^"]*)"', card).group(1)))
    assert offered == [{"id": old, "until": (today + timedelta(days=10)).isoformat(), "text": f"4 termina, do {a}"},
                       {"id": new, "until": (today + timedelta(days=30)).isoformat(), "text": f"1 termin, do {b}"}]
    assert (f'data-confirm="Reformer za ivan Test — uplata od {today:{D}} za 1 termin. Termini te uplate se brišu; '
            'rezervirani ostaju rezervirani."') in card

    longer = f"{today + timedelta(days=15):{D}}"
    assert post("produlji", days="5", pack=str(old)) == (
        f"/clanarine?ok=Reformer: produljeno za 5 dana — preostali termini vrijede: 4 do {longer}, 1 do {b}")
    for pack in ("0", "x", "-1", str(new + 999)):
        assert post("produlji", days="5", pack=pack) == "/clanarine?error=Nema neiskorištenih termina koji bi se produljili."
    card = member_card(t.get("/clanarine").text, "ivan@test.local")
    assert "produljenje za 5 dana, upisano " in card and "Termini se vraćaju na prijašnji datum." in card
    ext = re.search(r'name="extension" value="(\d+)"', card).group(1)
    assert post("ponisti-produljenje", extension=ext) == (
        f"/clanarine?ok=Reformer: produljenje za 5 dana je poništeno — preostali termini vrijede: 4 do {a}, 1 do {b}")
    newest = db.payments_for(uid)[0]
    assert post("ponisti", payment=str(newest.id)) == (
        f"/clanarine?ok=Reformer: uplata od {today:{D}} je poništena — preostalo termina: 4.")

    # ended unused: said, and still offered; all used: no "Produlji"
    set_packs(uid, (5, -40, -3))
    card = member_card(t.get("/clanarine").text, "ivan@test.local")
    gone = f"{today - timedelta(days=3):{D}}"
    assert f"neiskorišteni istekli {gone}" in said(card) and f"isteklo {gone}" in unescape(card)
    set_packs(uid, (1, -5, 25))
    assert "data-packs" not in member_card(t.get("/clanarine").text, "ivan@test.local")


def test_the_termini_are_counted_in_one_statement_for_any_number_of_members():
    """db.fill_slots: one statement for the list, none when no plan in it is
    held by termini."""
    from sqlalchemy import event
    ids = [make_user(f"c{n}@test.local") for n in range(6)]
    for uid in ids[:5]:
        db.record_payment(uid, "reformer", slots=3)
        db.record_payment(uid, "individualni", slots=2)
    db.record_payment(ids[5], "grupni")

    def statements(fn) -> int:
        n = [0]
        count = lambda *a, **k: n.__setitem__(0, n[0] + 1)                             # noqa: E731
        event.listen(db.engine, "before_cursor_execute", count)
        try:
            fn()
        finally:
            event.remove(db.engine, "before_cursor_execute", count)
        return n[0]

    assert statements(lambda: db.memberships_for(ids[5])) + 1 == statements(lambda: db.memberships_for(ids[0]))
    assert statements(lambda: db.member_statuses(ids[:1])) == statements(lambda: db.member_statuses(ids))


# ---------- "Produlji" in the browser ----------

@pytest.fixture(scope="module")
def server():
    import uvicorn
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8119, log_level="warning", lifespan="off"))
    th = threading.Thread(target=srv.run, daemon=True); th.start()
    for _ in range(100):
        try:
            if httpx.get("http://127.0.0.1:8119/healthz", timeout=1).status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    yield "http://127.0.0.1:8119"
    srv.should_exit = True; th.join(timeout=5)


@pytest.mark.parametrize("width", [390, 360])
def test_phone_the_dialog_prolongs_the_chosen_uplata_and_says_until_when(server, width):
    """One dialog for every plan: of a plan held by termini it asks which
    uplata's when there are more, and says the new last day as the days are
    typed (from today for ended ones); opened for a monthly plan after that
    it is as it was, with no choice and none sent."""
    pw = pytest.importorskip("playwright.sync_api")
    make_user("trener@test.local", is_trainer=True)
    uid, ana, today = make_user("ivan@test.local"), make_user("ana@test.local"), config.today()
    for n in (2, 3):
        db.record_payment(uid, "reformer", slots=n)
    ended, running = set_packs(uid, (2, -40, -10), (3, -20, 8))
    db.record_payment(uid, "grupni")
    db.record_payment(ana, "individualni", slots=4)
    cookie = client_for("trener@test.local").cookies.get("session")

    def day(n: int) -> str:
        return f"{today + timedelta(days=n):{D}}"

    with pw.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": width, "height": 800}, has_touch=True, is_mobile=True,
                                  service_workers="block")
        ctx.add_cookies([{"name": "session", "value": cookie, "url": server}])
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(server + "/clanarine", wait_until="load")
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0

        def opened(who: str, plan: str) -> None:
            b = f'button[data-extend][data-who="{who} Test"][data-plan="{plan}"]'
            page.evaluate("s => document.querySelector(s).scrollIntoView({block: 'center', behavior: 'instant'})", b)
            page.wait_for_timeout(400)
            page.locator(b).tap()
            page.wait_for_selector("#extDlg[open]")

        def says() -> str:
            return page.locator("#extSays").inner_text()

        opened("ivan", "reformer")
        assert page.locator("#extPack option").all_inner_texts() == [
            f"3 termina, do {day(8)}", f"2 termina, isteklo {day(-10)}"]
        assert page.locator("#extPacks").is_visible() and page.locator("#extMore").is_hidden()
        assert says() == f"Vrijede do {day(15)}"                     # 7 days opened with
        page.fill("#extDays", "10")
        assert says() == f"Vrijede do {day(18)}"
        page.select_option("#extPack", str(ended))
        assert says() == f"Vrijede do {day(10)}"                     # from today, not from ten days ago
        box = page.locator("#extDlg").bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width and box["y"] >= 0
        page.locator("#extDlg [data-ext-close]").tap()

        opened("ivan", "grupni")                                      # a monthly plan: no choice, nothing of it
        assert page.locator("#extPacks").is_hidden() and page.locator("#extPack").is_disabled()
        assert says().startswith("Vrijedi do ") and ", sljedeća uplata najkasnije do " in says()   # 15.12.2026
        page.locator("#extDlg [data-ext-close]").tap()

        opened("ana", "individualni")                                 # one uplata: no question, still named
        assert page.locator("#extPacks").is_hidden() and not page.locator("#extPack").is_disabled()
        page.locator("#extDlg [data-ext-close]").tap()

        opened("ivan", "reformer")
        page.select_option("#extPack", str(ended))
        page.fill("#extDays", "5")
        page.locator("#extForm [type=submit]").tap()
        page.wait_for_url("**/clanarine?ok=*")
        assert f"2 do {day(5)}, 3 do {day(8)}" in page.content()
        assert errors == []
        browser.close()
    assert [(k.id, (k.until - today).days) for k in held(uid).bought] == [(ended, 5), (running, 8)]


# ---------- the migration ----------

def _migration(file: str):
    path = pathlib.Path(__file__).parents[1] / "alembic" / "versions" / file
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def _run(step) -> None:
    with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        step()


def test_the_migration_adds_the_termini_and_takes_them_away():
    """e7b3a9c15d42, run on qmt_test as before it (two plans by the month,
    one of them individualni): nothing about them changes; the schema is the
    models'. Downgrade gives a plan held by termini a month from its last
    uplata and drops the columns, the rest as they were; a second upgrade
    runs."""
    from alembic.autogenerate import compare_metadata
    mig = _migration("e7b3a9c15d42_slots.py")
    assert (mig.revision, mig.down_revision) == ("e7b3a9c15d42", "c4e8b1d7a290")
    uid = make_user("ivan@test.local")
    due = {p: db.record_payment(uid, p).next_payment for p in ("grupni", "individualni")}
    with db.engine.begin() as conn:
        conn.execute(sa_text("ALTER TABLE memberships DROP CONSTRAINT ck_memberships_month_or_slots"))
        conn.execute(sa_text("ALTER TABLE memberships DROP COLUMN packs"))
        conn.execute(sa_text("ALTER TABLE memberships ALTER COLUMN next_payment SET NOT NULL"))
        conn.execute(sa_text("ALTER TABLE payments DROP COLUMN slots"))
    _run(mig.upgrade)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if re.search("slots|packs|next_payment|month_or_slots", repr(d))] == []
    assert "ck_memberships_month_or_slots" in {c["name"] for c in sa_inspect(db.engine).get_check_constraints("memberships")}
    assert {m.plan: (m.next_payment, m.per_slot) for m in db.memberships_for(uid)} == {p: (d, False) for p, d in due.items()}
    db.record_payment(uid, "reformer", slots=3)
    _run(mig.downgrade)
    with db.engine.connect() as conn:
        rows = dict(conn.execute(sa_text("SELECT plan, next_payment FROM memberships")).all())
        assert conn.execute(sa_text("SELECT count(*) FROM payments")).scalar() == 3
    from qmt.models import add_month
    assert rows == {**due, "reformer": add_month(config.today())}
    assert "slots" not in {c["name"] for c in sa_inspect(db.engine).get_columns("payments")}
    _run(mig.upgrade)
    assert {m.plan for m in db.memberships_for(uid)} == {"grupni", "individualni", "reformer"}
