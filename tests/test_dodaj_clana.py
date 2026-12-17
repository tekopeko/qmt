"""Staff add a member to a termin that has begun: the roster's "Dodaj člana"
(10.12.2026).

The trainer, through the owner: "Dodati mogucnost da ja mogu prijaviti osobu
koja je dosla naknadno u termin. Samo admin. Npr netko dodje jer misli da je
prijavio ili zaboravi prijaviti da ga mogu prijaviti ja". The rules the owner
agreed that day (db.add_late, docs/booking.md "Dodaj člana"): only a termin
that has begun, LATE_DAYS back at most, not cancelled; what is waived (the
start, a closed termin, the window, the places) and what still holds (a
member's account, a plan of the termin's kind covering its day, by the month
as the calendar tints it, by termini one bought for that day, a place in the
paket, not on the roster already); an ordinary booking with `added_by`, the
roster's mark and "Ukloni" on it alone; nobody told. Here: each of those with
its sentence; the count up and back; who may reach the routes; the page; two
connections at once (an add against his own booking of the paket's last
place, two adds of one member); the migration; on a phone, a name searched
and tapped. Every termin is placed relative to now and config.today(), so it
holds at any hour and on any weekday.
"""

from __future__ import annotations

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
from fastapi.testclient import TestClient
from sqlalchemy import inspect as sa_inspect, select, text as sa_text

from qmt import auth, config, db, mailer, push, reminders
from qmt.models import Base, Booking, Membership, TrainingSession, User
from qmt.web.app import app

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8132    # test_copy's server is 8111, the others' 8112 to 8131
KEYS = ("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "BTBZMqHH6r4Tts7J_aSIgg")          # a browser's keys (RFC 8291's example)
NO_PLAN = ("Član nema članarinu „Grupni trening” koja pokriva taj dan — "
           "evidentiraj uplatu s početkom na taj dan ili ranije.")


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


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303, "login failed"
    return c


def location(r) -> str:
    """A redirect's location as a person reads it."""
    return unquote(r.headers["location"]).replace("+", " ")


def now() -> datetime:
    return datetime.now(config.TZ)


def at(days_back: int, hour: int = 18) -> datetime:
    """A start `days_back` Zagreb days before today at `hour` (one day back
    or more: in the past at any hour)."""
    return datetime.combine(config.today() - timedelta(days=days_back), dtime(hour), tzinfo=config.TZ)


def termin(starts: datetime, kind: str = "grupni", places: int | None = None, title: str = "Grupni trening") -> int:
    """A one-off termin at `starts` (a group's places the one size)."""
    return db.add_oneoff_session(title, starts, 60, places, None, kind=kind)


def booked(uid: int, sid: int) -> None:
    """His own booking, made directly, as if made before the termin began."""
    with db.session_scope() as s:
        s.add(Booking(user_id=uid, session_id=sid))


def plan_due(uid: int, plan: str, next_payment: date, sessions: int | None = None) -> None:
    """A plan by the month pinned: its Kraj (the cycle a month back from it)
    and its paket; dospijeće 7 days after Kraj."""
    with db.session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == uid, Membership.plan == plan))
        m.next_payment, m.sessions_per_cycle = next_payment, sessions


def running(uid: int, sessions: int | None = None) -> None:
    """His grupni running around today whatever the date: Kraj 20 days on,
    so its cycle began 8 to 11 days ago and holds every day of the week back."""
    plan_due(uid, "grupni", config.today() + timedelta(days=20), sessions)


def set_packs(uid: int, plan: str, n: int, since_days: int, until_days: int) -> None:
    """His one uplata of termini as if bought `since_days` from today (back
    with a negative number), its last day `until_days` from today."""
    today = config.today()
    with db.session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == uid, Membership.plan == plan))
        [row] = json.loads(m.packs)
        row.update(n=n, since=datetime.combine(today + timedelta(days=since_days), datetime.min.time(),
                                               tzinfo=config.TZ).isoformat(),
                   until=(today + timedelta(days=until_days)).isoformat())
        m.packs = json.dumps([row])


def add(c: TestClient, sid: int, uid: int):
    return c.post(f"/admin/session/{sid}/dodaj", data={"user_id": str(uid)}, follow_redirects=False)


def remove(c: TestClient, sid: int, uid: int):
    return c.post(f"/admin/session/{sid}/ukloni", data={"user_id": str(uid)}, follow_redirects=False)


def bookings(sid: int) -> list[tuple[int, int | None]]:
    """A termin's bookings, (whose, added by), in their order."""
    with db.session_scope() as s:
        return [tuple(r) for r in s.execute(select(Booking.user_id, Booking.added_by)
                                            .where(Booking.session_id == sid).order_by(Booking.id))]


def said(sid: int, sentence: str) -> str:
    return f"/admin/session/{sid}?error={sentence}"


def staff() -> tuple[int, TestClient]:
    """An admin, as the studio's account is: the refusals below are in an
    admin's words (a Trener's: test_a_trener_is_sent_to_an_admin)."""
    coach = make_user("coach@test.local", first="Amir", is_trainer=True, plans=())
    with db.session_scope() as s:
        s.get(User, coach).is_admin = True
    return coach, client_for("coach@test.local")


# ---------- which termini ----------

def test_a_termin_that_began_or_one_a_week_back_takes_him_and_the_rest_refuse():
    """Added to one that began an hour ago and to one 7 Zagreb days back,
    each an ordinary booking with the staff account in added_by and the
    flash naming him; refused, nothing written, 8 days back ("Termin je
    stariji od 7 dana."), cancelled ("Termin ne postoji ili je otkazan.");
    no such termin: 404. A termin ahead is add_late's no more ("Termin još
    nije počeo — …", its own refusal, unchanged): since 15.12.2026 the
    route books him there by book()'s rules (db.add_ahead,
    tests/test_raspored_admin.py)."""
    ivan = make_user("ivan@test.local")
    running(ivan)
    coach, t = staff()
    hour_ago, week_back = termin(now() - timedelta(hours=1)), termin(at(db.LATE_DAYS, 7))
    for sid in (hour_ago, week_back):
        assert location(add(t, sid, ivan)) == f"/admin/session/{sid}?ok=Dodano u termin: Ivan Test."
        assert bookings(sid) == [(ivan, coach)]
    old, ahead = termin(at(db.LATE_DAYS + 1, 21)), termin(now() + timedelta(hours=1))
    called_off = termin(at(1))
    db.set_session_canceled(called_off, True)
    for sid, sentence in ((old, "Termin je stariji od 7 dana."),
                          (called_off, "Termin ne postoji ili je otkazan.")):
        assert location(add(t, sid, ivan)) == said(sid, sentence) and bookings(sid) == []
    with pytest.raises(db.BookingError, match="^Termin još nije počeo — rezerviraj ga kao član"):
        db.add_late(coach, ivan, ahead)                                       # add_late's own rule stands
    assert bookings(ahead) == []
    assert add(t, 999_999_999, ivan).status_code == 404
    assert db.LATE_OLD == "Termin je stariji od 7 dana." and db.LATE_DAYS == 7


def test_the_places_and_a_closed_termin_are_waived():
    """He stood in the hall: a termin with every place taken takes him
    (the roster then reads one over its places), and so does an empty one
    that closed before it began (is_closed, CLOSE_EMPTY_HOURS)."""
    ivan, ana, sara = (make_user(f"{n}@test.local", plans=("poluindividualni",)) for n in ("ivan", "ana", "sara"))
    for uid in (ivan, ana, sara):
        plan_due(uid, "poluindividualni", config.today() + timedelta(days=20))
    _, t = staff()
    full = termin(at(2), kind="poluindividualni", places=2, title="Poluindividualni")
    booked(ana, full)
    booked(sara, full)
    assert location(add(t, full, ivan)).endswith("?ok=Dodano u termin: Ivan Test.") and len(bookings(full)) == 3
    head = t.get(f"/admin/session/{full}").text.split('<p class="tw-facts">', 1)[1]    # the window's head (17.12.2026)
    assert "min · 3/2 mjesta" in " ".join(head.split("</p>")[0].split())
    starts = now() - timedelta(minutes=30)
    empty = termin(starts, kind="poluindividualni", places=2, title="Poluindividualni")
    with db.session_scope() as s:
        sess = s.get(TrainingSession, empty)
    assert db.is_closed(sess, 0, starts - timedelta(minutes=1))                    # it was closed before it began
    assert location(add(t, empty, ivan)).endswith("?ok=Dodano u termin: Ivan Test.") and bookings(empty)[0][0] == ivan


# ---------- what still holds ----------

def test_only_a_members_account_and_one_there():
    """Staff's account and the owner's: "U termin se dodaje samo član.";
    an account that is gone: "Član više nema račun."; nothing written."""
    coach, t = staff()
    owner = make_user("trener@test.local", first="Tvrtko", plans=("grupni",))
    sid = termin(at(1))
    for uid in (coach, owner):
        assert location(add(t, sid, uid)) == said(sid, "U termin se dodaje samo član.")
    assert location(add(t, sid, 999_999_999)) == said(sid, "Član više nema račun.") and bookings(sid) == []


def test_a_plan_by_the_month_must_cover_the_day():
    """No plan of the termin's kind, a day after its dospijeće: refused,
    "Član nema članarinu „Grupni trening” za taj dan — prvo evidentiraj
    uplatu."; a day inside the 7 days of a plan that lapsed today (its
    dospijeće yesterday): in, whatever the plan's state is today; a day
    before the plan began: refused."""
    today = config.today()
    sara = make_user("sara@test.local", plans=())
    late = make_user("ana@test.local")
    lapsed = make_user("ivan@test.local")
    fresh = make_user("luka@test.local")                                     # his plan begins today, by the rule
    _, t = staff()
    plan_due(late, "grupni", today - timedelta(days=10))                     # dospijeće three days ago
    plan_due(lapsed, "grupni", today - timedelta(days=Membership.GRACE_DAYS + 1))   # dospijeće yesterday
    sid = termin(at(2))
    assert location(add(t, sid, sara)) == said(sid, NO_PLAN)
    assert location(add(t, sid, late)) == said(sid, NO_PLAN)
    assert location(add(t, sid, fresh)) == said(sid, NO_PLAN)
    assert bookings(sid) == []
    with db.session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == lapsed))
        assert not m.is_active(today) and m.next_payment <= today - timedelta(days=2) <= m.dospijece
    assert location(add(t, sid, lapsed)).endswith("?ok=Dodano u termin: Ivan Test.")
    assert [uid for uid, _ in bookings(sid)] == [lapsed]


def test_a_plan_by_termini_gives_one_of_his_and_with_none_refuses():
    """Held by termini: one bought for that day is taken by the add as his
    own booking would take it (one left: none after); none for that day
    (spent, or bought after it began): "Član nema termin za taj dan — prvo
    evidentiraj uplatu.", nothing written."""
    ivan = make_user("ivan@test.local", plans=())
    db.record_payment(ivan, "individualni", slots=1)
    set_packs(ivan, "individualni", 1, -3, 20)                               # bought three days ago
    _, t = staff()
    one = termin(at(1), kind="individualni", places=1, title="Individualni")
    two = termin(at(2), kind="individualni", places=1, title="Individualni")
    held = lambda: {m.plan: m for m in db.memberships_for(ivan)}["individualni"]   # noqa: E731
    assert held().slots_left(config.today()) == 1
    assert location(add(t, one, ivan)).endswith("?ok=Dodano u termin: Ivan Test.")
    assert held().slots_left(config.today()) == 0
    sentence = "Član nema termin za taj dan — evidentiraj uplatu s početkom na taj dan ili ranije."
    assert location(add(t, two, ivan)) == said(two, sentence) and bookings(two) == []
    set_packs(ivan, "individualni", 2, 0, 20)                                # bought today, after both began
    assert location(add(t, two, ivan)) == said(two, sentence)


def test_the_paket_holds_and_already_on_the_roster_is_said():
    """A tiered plan's cycle spent: "Paket je iskorišten (8 od 8) —
    povećaj „Treninga u razdoblju” na Članarinama pa ga dodaj."; his own
    booking of the termin: "Član je već na popisu."."""
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    running(ivan, 8)
    running(ana)
    _, t = staff()
    for k in range(1, 9):                                                    # 8 of 8 in his cycle
        booked(ivan, termin(datetime.combine(config.today() + timedelta(days=k), dtime(18), tzinfo=config.TZ)))
    assert db.cycle_usage(ivan, "grupni")["used"] == 8
    sid = termin(at(2))
    full = "Paket je iskorišten (8 od 8) — povećaj „Treninga u razdoblju” na Članarinama pa ga dodaj."
    assert location(add(t, sid, ivan)) == said(sid, full) and bookings(sid) == []
    booked(ana, sid)
    assert location(add(t, sid, ana)) == said(sid, "Član je već na popisu.") and bookings(sid) == [(ana, None)]


def test_a_trener_is_sent_to_an_admin():
    """A Trener (staff alone: neither Članarine nor uplate are his; the
    owner, 16.12.2026, of the paket's sentence that sent him to a page he
    cannot open: "Yes, reword it") reads the three refusals whose way out is
    an admin's as "javi adminu da …"; nothing written."""
    sara = make_user("sara@test.local", plans=())
    ivan = make_user("ivan@test.local")
    nika = make_user("nika@test.local", plans=())
    db.record_payment(nika, "individualni", slots=1)
    set_packs(nika, "individualni", 1, 0, 20)                                # bought today, after the termin began
    running(ivan, 8)
    mia = make_user("mia@test.local", first="Mia", is_trainer=True, plans=())
    with db.session_scope() as s:
        assert s.get(User, mia).is_trainer and not s.get(User, mia).is_admin
    t = client_for("mia@test.local")
    for k in range(1, 9):                                                    # 8 of 8 in his cycle
        booked(ivan, termin(datetime.combine(config.today() + timedelta(days=k), dtime(18), tzinfo=config.TZ)))
    sid = termin(at(2))
    solo = termin(at(2), kind="individualni", places=1, title="Individualni")
    cases = [(sid, sara, "Član nema članarinu „Grupni trening” koja pokriva taj dan — "
                         "javi adminu da evidentira uplatu s početkom na taj dan ili ranije."),
             (solo, nika, "Član nema termin za taj dan — "
                          "javi adminu da evidentira uplatu s početkom na taj dan ili ranije."),
             (sid, ivan, "Paket je iskorišten (8 od 8) — javi adminu da poveća „Treninga u razdoblju” pa ga dodaj.")]
    for termin_id, uid, sentence in cases:
        where = location(add(t, termin_id, uid))
        assert where == said(termin_id, sentence), uid
        assert "Članarinama" not in where and bookings(termin_id) == []


# ---------- the count, "Ukloni" ----------

def test_the_add_counts_in_his_paket_and_ukloni_gives_it_back():
    """cycle_usage one higher after the add (the cycle that holds the day),
    back after "Ukloni" ("Uklonjeno iz termina: …"), its empty gym training
    of that termin gone with it (rule 3); "Ukloni" refuses a booking he made
    himself ("Ukloniti se može samo član dodan naknadno.") and one that is
    not there ("Član nije na popisu.")."""
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    running(ivan, 8)
    running(ana)
    _, t = staff()
    sid = termin(at(3))
    day = config.today() - timedelta(days=3)
    before = db.cycle_usage(ivan, "grupni", on=day)["used"]
    assert location(add(t, sid, ivan)).endswith("?ok=Dodano u termin: Ivan Test.")
    assert db.cycle_usage(ivan, "grupni", on=day)["used"] == before + 1
    training = db.gym_training_for(ivan, sid, staff=True)                    # his training of it, nothing in it
    assert location(remove(t, sid, ivan)) == f"/admin/session/{sid}?ok=Uklonjeno iz termina: Ivan Test."
    assert db.cycle_usage(ivan, "grupni", on=day)["used"] == before and bookings(sid) == []
    assert db.gym_training(training, ivan) is None
    booked(ana, sid)
    assert location(remove(t, sid, ana)) == said(sid, "Ukloniti se može samo član dodan naknadno.")
    assert bookings(sid) == [(ana, None)]
    assert location(remove(t, sid, ivan)) == said(sid, "Član nije na popisu.")


# ---------- who ----------

def test_a_member_a_guest_and_staff_acting_as_a_member_reach_neither_route():
    """A member: 403; a guest: to the login; staff acting as a member (his
    page's marker sent, so the route itself answers): 403, as every staff
    route. Nothing written."""
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    running(ivan)
    _, t = staff()
    sid = termin(at(1))
    ci, guest = client_for("ivan@test.local"), TestClient(app)
    for path in (f"/admin/session/{sid}/dodaj", f"/admin/session/{sid}/ukloni"):
        assert ci.post(path, data={"user_id": str(ivan)}, follow_redirects=False).status_code == 403
        assert location(guest.post(path, data={"user_id": str(ivan)}, follow_redirects=False)) == "/login"
    assert t.post(f"/kao/{ana}", follow_redirects=False).status_code == 303
    for path in (f"/admin/session/{sid}/dodaj", f"/admin/session/{sid}/ukloni"):
        r = t.post(f"{path}?kao={ana}", data={"user_id": str(ivan)}, headers={"X-QMT-Kao": str(ana)},
                   follow_redirects=False)
        assert r.status_code == 403, path
    assert bookings(sid) == []


def test_nobody_is_told(monkeypatch):
    """No notification and no email leaves for the add or "Ukloni": the
    member has a device and email is on, and nothing is attempted."""
    posts, mails, notes = [], [], []
    monkeypatch.setattr(push, "_post", lambda url, body, headers: posts.append(url) or 201)
    monkeypatch.setattr(config, "email_enabled", lambda: True)
    monkeypatch.setattr(mailer, "_send", lambda *a, **k: mails.append(a) or True)
    real = reminders.notify
    monkeypatch.setattr(reminders, "notify", lambda *a, **k: notes.append(a) or real(*a, **k))
    ivan = make_user("ivan@test.local")
    running(ivan)
    db.add_push_device(ivan, "https://fcm.googleapis.com/fcm/send/ivan", *KEYS)
    _, t = staff()
    sid = termin(now() - timedelta(minutes=20))
    assert location(add(t, sid, ivan)).endswith("?ok=Dodano u termin: Ivan Test.")
    assert location(remove(t, sid, ivan)).endswith("?ok=Uklonjeno iz termina: Ivan Test.")
    assert posts == [] and mails == [] and notes == []


# ---------- the page ----------

def _rows(page: str) -> dict[str, str]:
    """The roster's rows, by the email they show."""
    main = page.split("<main", 1)[1]
    return {re.search(r'<span class="hint">([^<]+)</span>', row).group(1): row.split("</li>")[0]
            for row in main.split('<li class="roster-row">')[1:]}


def test_the_page_offers_the_add_where_it_may_be_and_marks_what_staff_added():
    """"Dodaj člana" on a termin that has begun (not 8 days back, not
    cancelled), and since 15.12.2026 on one ahead too, each saying which it
    is, offering every member who is not on the roster (no staff account,
    nobody booked); after the add his row says "dodano naknadno · Amir
    Trener" and has "Ukloni", which asks first; a member's own row has
    neither."""
    ivan, ana, sara = make_user("ivan@test.local"), make_user("ana@test.local"), make_user("sara@test.local", plans=())
    running(ivan)
    coach, t = staff()
    started = termin(now() - timedelta(minutes=10))
    booked(ana, started)
    page = t.get(f"/admin/session/{started}").text
    assert '<summary class="btn btn-sm">Dodaj člana</summary>' in page
    assert f'<form method="post" action="/admin/session/{started}/dodaj">' in page
    assert sorted(re.findall(r'<button type="submit" name="user_id" value="([0-9]+)">', page)) == sorted([str(ivan), str(sara)])
    assert "Za člana koji je došao, a nije rezervirao" in page
    old, ahead, called_off = termin(at(db.LATE_DAYS + 1)), termin(now() + timedelta(days=1)), termin(at(1))
    db.set_session_canceled(called_off, True)
    for sid in (old, called_off):
        other = t.get(f"/admin/session/{sid}").text
        assert 'class="rd"' not in other and f"/admin/session/{sid}/dodaj" not in other, sid
    other = t.get(f"/admin/session/{ahead}").text                            # ahead: book()'s rules (15.12.2026)
    assert f'<form method="post" action="/admin/session/{ahead}/dodaj">' in other
    assert "Rezervira termin u ime člana" in other and "Za člana koji je došao" not in other
    add(t, started, ivan)
    rows = _rows(t.get(f"/admin/session/{started}").text)
    assert '<p class="roster-late">dodano naknadno · Amir Trener</p>' in rows["ivan@test.local"]
    assert f'<form method="post" action="/admin/session/{started}/ukloni"' in rows["ivan@test.local"]
    assert 'data-confirm-title="Ukloniti iz termina?"' in rows["ivan@test.local"]
    assert '<button type="submit" class="act act-quiet">Ukloni</button>' in rows["ivan@test.local"]
    assert "roster-late" not in rows["ana@test.local"] and "/ukloni" not in rows["ana@test.local"]
    assert "Kao član →" in rows["ivan@test.local"] and "Kao član →" in rows["ana@test.local"]
    after = t.get(f"/admin/session/{started}").text                          # on the roster: no longer offered
    assert re.findall(r'<button type="submit" name="user_id" value="([0-9]+)">', after) == [str(sara)]
    assert db.added_late(started) == {ivan: "Amir Trener"} and bookings(started) == [(ana, None), (ivan, coach)]


# ---------- two connections at once ----------

def _race(calls: dict) -> dict[str, str]:
    """Every call at once (a barrier): each one's name → "ok", "no" (its
    refusal), or the error a failure raised."""
    barrier, results = threading.Barrier(len(calls)), {}

    def run(name, call):
        barrier.wait()
        try:
            call()
            results[name] = "ok"
        except db.BookingError:
            results[name] = "no"
        except Exception as e:                                               # a deadlock, anything else: a failure
            results[name] = f"error: {type(e).__name__}"

    threads = [threading.Thread(target=run, args=item) for item in calls.items()]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=30)
    return results


def test_an_add_and_his_own_booking_never_both_take_the_paket_s_last_place():
    """At 7 of 8 his paket has one place: two adds (of two termini that
    began) and two bookings of his own (of two termini ahead) at once,
    five rounds, each round's winner undone after it: one goes in each
    round, the paket never passes 8, nothing deadlocks. Both take his
    membership row FOR UPDATE after the session row before they count."""
    ivan = make_user("ivan@test.local")
    running(ivan, 8)
    coach = make_user("coach@test.local", first="Amir", is_trainer=True, plans=())
    today = config.today()
    for k in range(1, 8):                                                    # 7 of 8
        booked(ivan, termin(datetime.combine(today + timedelta(days=k), dtime(7), tzinfo=config.TZ)))
    late = [termin(at(k)) for k in (2, 3)]
    ahead = [termin(datetime.combine(today + timedelta(days=k), dtime(19), tzinfo=config.TZ)) for k in (8, 9)]
    for round_ in range(5):
        calls = {**{f"add {sid}": (lambda sid=sid: db.add_late(coach, ivan, sid)) for sid in late},
                 **{f"book {sid}": (lambda sid=sid: db.book(ivan, sid)) for sid in ahead}}
        results = _race(calls)
        assert sorted(results.values()) == ["no", "no", "no", "ok"], (round_, results)
        assert db.cycle_usage(ivan, "grupni")["used"] == 8, round_
        [winner] = [name for name, outcome in results.items() if outcome == "ok"]
        kind, sid = winner.split()
        (db.remove_late if kind == "add" else db.cancel_booking)(ivan, int(sid))
        assert db.cycle_usage(ivan, "grupni")["used"] == 7, round_


def test_two_adds_of_one_member_make_one_booking():
    """Four adds of the same member to the same termin at once: one goes
    in, the others say he is on the roster; one row (the session's lock,
    then uq_booking_user_session behind it)."""
    ivan = make_user("ivan@test.local")
    running(ivan)
    coach = make_user("coach@test.local", first="Amir", is_trainer=True, plans=())
    sid = termin(at(1))
    results = _race({f"add {n}": (lambda: db.add_late(coach, ivan, sid)) for n in range(4)})
    assert sorted(results.values()) == ["no", "no", "no", "ok"], results
    assert bookings(sid) == [(ivan, coach)]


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


def test_the_migration_adds_the_column_and_takes_it_away():
    """93ad451b36ea after 621e08e48502, run on qmt_test as before it: the
    column as the model has it (NULL on the booking there, its key to the
    users SET NULL: a staff account deleted leaves the booking); downgrade
    drops it, the bookings staying; upgraded again."""
    from alembic.autogenerate import compare_metadata

    mig = _migration("93ad451b36ea_booking_added_by.py")
    assert (mig.revision, mig.down_revision) == ("93ad451b36ea", "621e08e48502")
    ivan = make_user("ivan@test.local")
    sid = termin(at(1))
    booked(ivan, sid)
    with db.engine.begin() as conn:
        conn.execute(sa_text("ALTER TABLE bookings DROP COLUMN added_by"))
    _run(mig.upgrade)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if "added_by" in repr(d)] == []
    col = {c["name"]: c for c in sa_inspect(db.engine).get_columns("bookings")}["added_by"]
    assert col["nullable"] and bookings(sid) == [(ivan, None)]
    [fk] = [f for f in sa_inspect(db.engine).get_foreign_keys("bookings") if f["constrained_columns"] == ["added_by"]]
    assert (fk["referred_table"], fk["referred_columns"], fk["options"].get("ondelete")) == ("users", ["id"], "SET NULL")
    coach = make_user("coach@test.local", is_trainer=True, plans=())
    with db.engine.begin() as conn:
        conn.execute(sa_text("UPDATE bookings SET added_by = :c"), {"c": coach})
        conn.execute(sa_text("DELETE FROM users WHERE id = :c"), {"c": coach})
    assert bookings(sid) == [(ivan, None)]
    _run(mig.downgrade)
    assert "added_by" not in {c["name"] for c in sa_inspect(db.engine).get_columns("bookings")}
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT count(*) FROM bookings")).scalar() == 1
    _run(mig.upgrade)
    assert "added_by" in {c["name"] for c in sa_inspect(db.engine).get_columns("bookings")}


# ---------- in a browser, on a phone ----------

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


def test_on_a_phone_a_name_searched_and_tapped_lands_on_the_roster_marked(server):
    """At 390px with touch, as the trainer: a started termin's roster,
    "Dodaj člana" opens with the search in focus, "ivan" leaves his row
    alone, a tap on it adds him: back on the roster with the flash, his row
    marked "dodano naknadno" with "Ukloni"; nothing wider than the page at
    390 or 360px, the box open too; no script error."""
    from playwright.sync_api import sync_playwright

    ivan = make_user("ivan@test.local", first="Ivan")
    running(ivan)
    for n in range(6):
        make_user(f"clan{n}@test.local", first=f"Član{n}")
    make_user("coach@test.local", first="Amir", is_trainer=True, plans=())
    sid = termin(now() - timedelta(minutes=15))
    wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        ctx.add_init_script("try { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())) } catch (e) {}")
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(server + "/login")
        form = pg.locator("main form").first
        form.locator("input[name=email]").fill("coach@test.local")
        form.locator("input[name=password]").fill("lozinka123")
        form.locator("button[type=submit]").click()
        pg.wait_for_load_state()
        pg.goto(server + f"/admin/session/{sid}")
        pg.tap("details.rd > summary")
        pg.wait_for_function("document.activeElement && document.activeElement.type === 'search'")
        assert pg.locator(".rd-list li[data-find]:visible").count() == 7
        for w in (390, 360):
            pg.set_viewport_size({"width": w, "height": 800})
            assert pg.evaluate(wide) == 0, w
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.keyboard.type("ivan")
        assert pg.locator(".rd-list li[data-find]:visible").count() == 1
        with pg.expect_navigation():
            pg.tap(".rd-list li[data-find]:visible button")
        pg.wait_for_load_state()
        assert "Dodano u termin: Ivan Test." in pg.locator(".alert.ok").inner_text()
        row = pg.locator(".roster-row", has_text="ivan@test.local")
        assert row.locator(".roster-late").inner_text().startswith("dodano naknadno") and row.locator(".roster-late").is_visible()
        assert row.locator("button:has-text('Ukloni')").is_visible()
        for w in (390, 360):
            pg.set_viewport_size({"width": w, "height": 800})
            assert pg.evaluate(wide) == 0, w
        browser.close()
    assert errors == [] and bookings(sid)[0][0] == ivan
