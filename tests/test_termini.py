"""The plans sold by the number of termini (30.11.2026): individualni,
rehabilitacija, reformer (models.SLOT_PLANS).

The owner: "Individualni, rehabilitacija and reformer should be allowed to be
bought per slot not per subscription i.e. a fixed number of time slots
bought"; asked, they never expire. What is used is counted from the bookings
themselves (db.fill_slots), so the count can never drift from them: these
tests book, drop, cancel, count and undo, and ask what is left. The rest of
the uplata's rules (the ledger, the undo's order, the page) is
tests/test_clanarina.py's; the gym training staff add, tests/test_dvoranski.py's.
"""

from __future__ import annotations

import importlib.util
import os
import pathlib
import re
import threading
import time
from datetime import date, datetime, timedelta
from html import unescape
from urllib.parse import unquote

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import inspect as sa_inspect, select, text as sa_text

from qmt import auth, config, db, payments
from qmt.models import (PLAN_TYPES, SLOT_PLANS, SLOTS_MAX, Base, Booking, Membership, Payment, TrainingSession, User,
                        covered_days, member_status)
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
    return held(uid, plan).slots_left


def said(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def member_card(page: str, email: str) -> str:
    """A member's card on /clanarine, up to the next one or the page's dialog."""
    cards = page.split('<dialog id="extDlg"')[0].split('<div class="card cl-card"')[1:]
    return next(m for m in cards if f'<span class="hint">{email}</span>' in m)


# ---------- what an uplata of termini is ----------

def test_an_uplata_buys_a_number_of_termini_and_they_add_up():
    """A first uplata starts the count, a later one adds to it; no date of
    any kind (no next payment, no dospijeće, no cycle), the ledger keeps how
    many each bought. Only the three plans, 1 to SLOTS_MAX; a month's uplata
    of a plan held by termini is refused: none may turn them into a month."""
    assert SLOT_PLANS == ("individualni", "rehabilitacija", "reformer") and "poluindividualni" in PLAN_TYPES
    uid = make_user("ivan@test.local")
    before = datetime.now(config.TZ)
    m = db.record_payment(uid, "reformer", slots=5)
    assert (m.slots, m.slots_left, m.per_slot, m.next_payment, m.dospijece) == (5, 5, True, None, None)
    assert before <= m.slots_since <= datetime.now(config.TZ) and m.paid_on == config.today()
    since = m.slots_since
    m = db.record_payment(uid, "reformer", slots=10)
    assert (m.slots, m.slots_left, m.slots_since) == (15, 15, since)
    assert [(p.plan, p.slots, p.method) for p in reversed(db.payments_for(uid))] == [
        ("reformer", 5, "dvorana"), ("reformer", 10, "dvorana")]
    for plan, n in (("grupni", 5), ("poluindividualni", 5), ("online", 5), ("reformer", 0), ("reformer", -1),
                    ("reformer", SLOTS_MAX + 1)):
        with pytest.raises(ValueError):
            db.record_payment(uid, plan, slots=n)
    with pytest.raises(ValueError):
        db.record_payment(uid, "reformer")
    assert held(uid).slots == 15 and len(db.payments_for(uid)) == 2
    with pytest.raises(db.BookingError, match="Kupljeni termini ne istječu"):       # nothing to extend
        db.extend_membership(uid, "reformer", 10)
    assert db.trust_counts(db.memberships_for(uid)) == {} and db.memberships_expiring(400) == []
    assert covered_days(db.memberships_for(uid), date(2020, 1, 1), date(2030, 1, 1), config.today()) == {}


def test_a_row_is_held_one_way_and_an_uncounted_one_is_an_error():
    """The CHECK: by the month or by termini, never both nor neither. A row
    nobody counted raises instead of reading as all its termini left."""
    from sqlalchemy.exc import IntegrityError
    uid = make_user("ivan@test.local")
    now = datetime.now(config.TZ)
    for fields in ({}, {"slots": 5}, {"slots_since": now}, {"slots": 5, "slots_since": now, "next_payment": config.today()},
                   {"next_payment": config.today(), "slots": 5}):
        with pytest.raises(IntegrityError), db.session_scope() as s:
            s.add(Membership(user_id=uid, plan="reformer", paid_on=config.today(), **fields))
    with pytest.raises(RuntimeError):
        Membership(slots=5, slots_since=now).slots_left
    with pytest.raises(RuntimeError):
        Membership(slots=5, slots_since=now).is_active(config.today())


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


def test_there_is_no_last_day_to_book_until_but_the_window():
    """No dospijeće: a termin on the booking window's last day is booked as
    tomorrow's is, and one past it is refused for the window alone."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "rehabilitacija", slots=3)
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
    assert (offer["n"], offer["last"], offer["until"]) == (1, day + timedelta(days=7), db.booking_window(config.today())[1])
    c = client_for("ivan@test.local")
    r = c.post(f"/book/{sid}/series", data={"week": "", "day": ""}, follow_redirects=False)
    where = unquote(r.headers["location"])
    assert "Rezervirano još 1 termin" in where and "nemaš više kupljenih termina, ostatak nije rezerviran" in where
    assert "termini=0" in where and left(uid) == 0
    dialog = c.get(r.headers["location"]).text.split('<dialog id="seriesDlg"', 1)[1].split("</dialog>", 1)[0]
    assert "Nemaš više kupljenih termina, ostatak nije rezerviran." in dialog and "Paket od" not in dialog
    assert db.series_preview(uid, sid) is None


# ---------- while the plan runs ----------

def test_the_plan_runs_while_one_is_left_and_until_the_day_after_the_last(monkeypatch):
    """Runs (active_plan_kinds, the member's status, the lists, the gym tab):
    while a termin is left, however long ago it was bought; with none left
    until the end of the day after the last one booked, when that termin's
    training is still the member's to write. Never due (amber): it is paid
    before it is booked."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "reformer", slots=1)
    today = config.today()
    far = today + timedelta(days=900)
    assert db.active_plan_kinds(uid) == {"reformer"} and db.member_statuses([uid], far) == {uid: "active"}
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
    uses one as a booking does, any day of it (no dospijeće); with none left
    it is refused; moved to another day it keeps its own; deleted, it comes
    back. Their form says how many are left."""
    from qmt.web import app as web
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "reformer", slots=2)
    today = config.today()
    assert ("reformer", "Reformer · još 2 termina") in web._gym_plans(uid)
    yesterday = db.add_gym_outside(uid, today - timedelta(days=1), plan="reformer")       # before it was bought: chosen
    assert left(uid) == 1 and ("reformer", "Reformer · još 1 termin") in web._gym_plans(uid)
    ahead = db.add_gym_outside(uid, today + timedelta(days=40), plan="reformer")
    assert left(uid) == 0 and held(uid).slot_use.last == today + timedelta(days=40)
    with pytest.raises(db.BookingError, match="^Član nema više kupljenih termina za ovaj plan.$"):
        db.add_gym_outside(uid, today, plan="reformer")
    with pytest.raises(db.MembershipRequired):
        db.book(uid, termin(1))
    with db.session_scope() as s:
        t = s.get(db.GymTraining, ahead)
        m = db._membership(s, uid, "reformer", lock=True)
        db._gym_plan_room(s, m, today, skip=t)                                              # a move: its own place
        with pytest.raises(db.BookingError):
            db._gym_plan_room(s, m, today)
        s.delete(s.get(db.GymTraining, yesterday))
    assert left(uid) == 1


# ---------- the undo, the old monthly plans, the card payments ----------

def test_an_undone_uplata_takes_its_termini_back_bookings_staying():
    """Newest first, as every uplata: the second's ten go, the first's five
    and their count stay; used meanwhile, what is left goes below nothing
    (staff see how many have no uplata, the member reads 0 and books none)
    until the next uplata pays for them; the first undone removes the plan.
    Bought again afterwards, the termini still ahead that he booked count."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "reformer", slots=2)
    since = held(uid).slots_since
    db.record_payment(uid, "reformer", slots=10)
    sids = [termin(k) for k in (1, 2, 3)]
    for sid in sids:
        db.book(uid, sid)
    assert left(uid) == 9
    p, m = db.void_last_payment(uid, "reformer", coach)
    assert (p.slots, m.slots, m.slots_left, m.slots_since) == (10, 2, -1, since)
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
    assert f"{due:{D}}" in card and 'name="slots"' in card and "Mjesečna članarina ovog plana time prestaje." in card
    r = t.post(f"/clanarine/{uid}/uplata", data={"plan": "individualni", "slots": "4"}, follow_redirects=False)
    assert "uplata evidentirana — 4 termina, preostalo 3." in unquote(r.headers["location"])   # the one ahead is used
    m = held(uid, "individualni")
    assert (m.per_slot, m.next_payment, m.slots, m.slots_left) == (True, None, 4, 3)
    db.void_last_payment(uid, "individualni", coach)
    m = held(uid, "individualni")
    assert (m.per_slot, m.next_payment, m.slots, m.slots_since) == (False, due, None, None)


def test_no_card_subscription_for_a_plan_sold_by_termini(monkeypatch):
    """A Stripe Price for one of the three sells nothing: a monthly
    subscription would buy a month of what is bought by number."""
    monkeypatch.setattr(payments, "enabled", lambda: True)
    monkeypatch.setattr(payments, "price_ids", lambda plan: {None: "price_1"})
    assert payments.sellable_plans() == set(PLAN_TYPES) - set(SLOT_PLANS)


# ---------- the pages ----------

def test_the_raspored_says_what_is_left_and_offers_nothing_with_none():
    """Under the week and the month, what is left of each plan held by
    termini with the way to more; with none left its termini say "nema više
    termina" and offer nothing (a card or a phone's row), while a termin he
    holds keeps its way out; a repeat is bounded by the window alone. The
    month asks a member with only such plans for no membership."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "reformer", slots=1)
    db.record_payment(uid, "individualni", slots=4)
    c = client_for("ivan@test.local")
    sid, other = termin(1), termin(1.1)
    with db.session_scope() as s:
        day = s.get(TrainingSession, sid).starts_at.astimezone(config.TZ).date()
    week = f"/raspored?week={day}&day={day}"
    page = c.get(week).text
    assert "Preostali termini: Individualni trening 4 · Reformer 1" in said(page)
    assert page.count(f'action="/book/{sid}"') == 1 and "nema više termina" not in said(page)
    assert "potrebna članarina" not in page and "Nemaš aktivnu članarinu" not in said(page)
    month = said(c.get("/raspored?view=month").text)
    assert "Preostali termini: Individualni trening 4 · Reformer 1" in month and "Nemaš aktivnu članarinu" not in month
    db.book(uid, sid)
    page = c.get(week).text
    assert "Preostali termini: Individualni trening 4 · Reformer 0" in said(page)
    assert f'action="/book/{other}"' not in page and f'action="/cancel/{sid}"' in page
    assert page.count('<span class="need"><span class="t">nema više termina</span></span>') == 1   # the other's row
    r = c.post(f"/book/{other}", data={"week": ""}, follow_redirects=False)
    assert "Nemaš više termina za „Reformer”" in unquote(r.headers["location"]) and "cta=reformer" in r.headers["location"]


def test_moja_clanarina_shows_the_termini_and_no_date():
    """A plan held by termini: what is left of what was bought, when it was
    last paid, that they do not expire; no next payment, no "vrijedi do".
    Used up, its chip says "iskorišteno"."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "reformer", slots=3)
    db.book(uid, termin(1))
    c = client_for("ivan@test.local")

    def card() -> str:
        page = c.get("/moja-clanarina").text
        start = page.rindex("<section", 0, page.index('id="plan-reformer"'))
        return page[start:page.index("</section>", start)]

    seen = said(card())
    assert "Preostalo termina 2 od 3" in seen and f"Uplaćeno {config.today():{D}}" in seen
    assert "Kupljeni termini ne istječu. Otkazan na vrijeme, termin ti se vraća." in seen
    assert "Sljedeća uplata" not in seen and "Vrijedi do" not in seen and 'class="chip ok"' in card()
    db.book(uid, termin(2))
    db.book(uid, termin(3))
    seen = said(card())
    assert "Preostalo termina 0 od 3" in seen and "Nemaš više termina za rezervaciju." in seen
    assert '<span class="chip off"><span class="t">iskorišteno</span></span>' in card()


def test_staff_record_a_number_of_termini_and_undo_it():
    """/clanarine: a plan sold by termini takes their number (1 to 100), on
    its row and in the add form; its row says what is left and no date, has
    no "Produlji", and its undo says how many it takes back. A number out of
    range, none, or a month's fields record nothing."""
    make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    t = client_for("trener@test.local")
    card = member_card(t.get("/clanarine").text, "ivan@test.local")
    assert re.findall(r'<option value="(\w+)"( data-slots)?>', card)[:len(PLAN_TYPES)] == [
        (p, " data-slots" if p in SLOT_PLANS else "") for p in PLAN_TYPES]
    assert 'data-slots="ivan Test — novi plan s upisanim brojem termina; ne istječu."' in card

    def record(**data) -> str:
        r = t.post(f"/clanarine/{uid}/uplata", data=data, follow_redirects=False)
        return unquote(r.headers["location"])

    for data in ({}, {"slots": ""}, {"slots": "0"}, {"slots": "101"}, {"slots": "-5"}, {"slots": "x"}, {"sessions": "8"}):
        assert record(plan="reformer", **data) == "/clanarine?error=Upiši od 1 do 100 termina.", data
    assert held(uid) is None and db.payments_for(uid) == []
    assert record(plan="reformer", slots="5") == "/clanarine?ok=Reformer: uplata evidentirana — 5 termina, preostalo 5."
    assert record(plan="reformer", slots="1") == "/clanarine?ok=Reformer: uplata evidentirana — 1 termin, preostalo 6."
    db.book(uid, termin(1))
    card = member_card(t.get("/clanarine").text, "ivan@test.local")
    seen = said(card)
    assert "Preostalo 5 od 6 termina" in seen and "Uplata dodaje upisani broj termina; ne istječu." in seen
    assert "data-extend" not in card and "Dospijeće " not in card and 'data-plan="reformer"' not in card
    assert 'data-confirm="Reformer za ivan Test — dodaje upisani broj termina."' in card
    newest = db.payments_for(uid)[0]
    assert (f'data-confirm="Reformer za ivan Test — uplata od {config.today():{D}} za 1 termin. Kupljenih termina ostaje 5; '
            'rezervirani ostaju rezervirani."') in card
    r = t.post(f"/clanarine/{uid}/ponisti", data={"plan": "reformer", "payment": str(newest.id)}, follow_redirects=False)
    assert unquote(r.headers["location"]) == (f"/clanarine?ok=Reformer: uplata od {config.today():{D}} je poništena — "
                                              "preostalo termina: 4.")
    assert "Kupljeni termini ne istječu" in unquote(t.post(
        f"/clanarine/{uid}/produlji", data={"plan": "reformer", "days": "5"}, follow_redirects=False).headers["location"])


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
        conn.execute(sa_text("ALTER TABLE memberships DROP COLUMN slots, DROP COLUMN slots_since"))
        conn.execute(sa_text("ALTER TABLE memberships ALTER COLUMN next_payment SET NOT NULL"))
        conn.execute(sa_text("ALTER TABLE payments DROP COLUMN slots"))
    _run(mig.upgrade)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if re.search("slots|next_payment|month_or_slots", repr(d))] == []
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
