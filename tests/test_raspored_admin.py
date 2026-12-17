"""The admin's raspored, one page (15.12.2026).

The owner: "When a trainer selects a certain timeslot in the "raspored" he
should see who is currently on this training time slot and then he should be
able to enter their profile from a click there into their profile i.e. "vidi
kao clan" opens up" and "When editing the "raspored", Amir can only change
the template which is then fixed for all weeks … We need to allow the change
of the fixed template week by week. For example, an option to remove certain
training slots only for that particular week. In the termini tab, we should
also have a dropdown which then selects which "tip termina" is shown. I'm
thinking if we could actually have all this in the raspored tab with the
weekly view by default of the Admin view instead of even having the Termini
tab". His answers: booked members get a notification when their termin is
removed ("Yes, notification"); removing one date and adding another is
enough; "Zatvori cijeli dan" for holidays; "Dodaj člana" for a termin still
ahead too.

Here: the admin view opens on the week (a member and the member view on the
month); "Tip termina" (the week, the month's day, the bars, kept in the
session, cleared, never a member's); a termin's window (its page since
17.12.2026, the owner: "We would replace the current popup we currently have
with that"; its panel, ?okvir=1, until then) behind its guard, "Kao član"
from it; "Dodaj člana" ahead (book()'s rules, each refusal in staff's words,
the notification) and begun (as before); a termin removed for its date and
back (who is told and with what, nobody for a begun one, what a booked
member, another member and staff see); a day closed and opened (one
notification and one email a member, a day past the booking window); "+
Termin" both ways and the weekly slot's form back to the raspored; the bar
without Termini; a Trener does all of it; two staff at once; and in a
browser a tap on a termin opening its window on a phone and from 861px, a
form of it back there, the filter, a day's question, 360px. Every termin is
placed relative to today (two days ahead and later: ahead at any hour), so
each test holds at any hour and on any weekday. The window's own tests (the
names, the lock): tests/test_tablet.py.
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

from qmt import auth, config, db, mailer, reminders
from qmt.models import WEEKDAYS_SHORT, Base, Booking, Membership, TrainingSession, User
from qmt.web.app import app

PORT = 8133    # test_copy's server is 8111, the others' 8112 to 8132
KEYS = ("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "BTBZMqHH6r4Tts7J_aSIgg")          # a browser's keys (RFC 8291's example)
WEEK, MONTH = 'data-selected="', '<div class="month card">'
WEEKDAYS = ("ponedjeljak", "utorak", "srijeda", "četvrtak", "petak", "subota", "nedjelja")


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


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def ahead(days: int = 2) -> date:
    """A day `days` Zagreb days on: every hour of it ahead from two days on."""
    return config.today() + timedelta(days=days)


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, dtime(hour, minute), tzinfo=config.TZ)


def termin(starts: datetime, kind: str = "grupni", places: int | None = None, title: str = "Grupni trening") -> int:
    return db.add_oneoff_session(title, starts, 60, places, None, kind=kind)


def booked(uid: int, sid: int) -> None:
    """His own booking, made directly."""
    with db.session_scope() as s:
        s.add(Booking(user_id=uid, session_id=sid))


def bookings(sid: int) -> list[tuple[int, int | None]]:
    with db.session_scope() as s:
        return [tuple(r) for r in s.execute(select(Booking.user_id, Booking.added_by)
                                            .where(Booking.session_id == sid).order_by(Booking.id))]


def removed(sid: int) -> bool:
    with db.session_scope() as s:
        return s.get(TrainingSession, sid).canceled


def running(uid: int, sessions: int | None = None, plan: str = "grupni") -> None:
    """His plan running whatever the date: Kraj 20 days on (dospijeće 27)."""
    with db.session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == uid, Membership.plan == plan))
        m.next_payment, m.sessions_per_cycle = config.today() + timedelta(days=20), sessions


def line(title: str, starts: datetime) -> str:
    """A termin as the notifications say it."""
    return f"{title}, {WEEKDAYS[starts.weekday()]} {starts:%-d.%-m.} u {starts:%H:%M}."


@pytest.fixture
def sent(monkeypatch):
    """What the app tells this test's members: each notification as (whose
    devices, its message), each email as (to, subject, its HTML). Nothing
    leaves the suite."""
    got = {"push": [], "mail": []}

    def notify(devices, message, ttl):
        got["push"].append(({d.user_id for d in devices}, message))
        return True

    monkeypatch.setattr(reminders, "notify", notify)
    monkeypatch.setattr(mailer, "_send", lambda to, subject, html, text=None: got["mail"].append((to, subject, html)) or True)
    return got


def device(uid: int, name: str) -> None:
    db.add_push_device(uid, f"https://fcm.googleapis.com/fcm/send/{name}", *KEYS)


def cast() -> dict[str, int]:
    """The owner (staff, OWNER_EMAIL), a Trener (staff alone), Ivan and Ana
    with grupni running, Sara with no plan."""
    ids = {"owner": make_user("trener@test.local", "Tvrtko", is_trainer=True, plans=()),
           "coach": make_user("coach@test.local", "Amir", is_trainer=True, plans=()),
           "ivan": make_user("ivan@test.local"), "ana": make_user("ana@test.local"),
           "sara": make_user("sara@test.local", plans=())}
    running(ids["ivan"])
    running(ids["ana"])
    return ids


def main(page: str) -> str:
    return page.split("<main", 1)[1].split("</main>", 1)[0]


def week(page: str) -> str:
    """The week's grid (its seven columns, to the page's end)."""
    return page[re.search(r'<div class="week(?: all-empty)?" data-selected=', page).start():page.index("</main>")]


def column(page: str, d: date) -> str:
    """Day `d`'s column of the week's grid."""
    m = re.search(rf'<div class="day-col[^"]*" data-day="{d}">', page)
    end = page.find('<div class="day-col', m.end())
    return page[m.start():end if end > 0 else len(page)]


def cell(page: str, d: date) -> str:
    """The month's cell of day `d`."""
    i = page.index(f'data-day="{d.isoformat()}"')
    return page[page.rindex('<a class="mday', 0, i):page.index("</a>", i)]


# ---------- the admin view opens on the week ----------

def test_the_admin_view_opens_on_the_week_and_a_member_and_the_member_view_on_the_month():
    """Staff's admin view: /raspored is today's week (the month its icon's,
    ?view=month); the member view and a member: the month, as before. The
    admin view's bar above it: "Tip termina", "Uredi tjedni raspored" and
    "Dodaj custom termin" (since 17.12.2026: "+ Termin" and the weekly
    template's page until then; tests/test_raspored_uredi.py)."""
    ids = cast()
    t = client_for("trener@test.local")
    page = t.get("/raspored").text
    assert WEEK in page and MONTH not in page and f'data-week="{monday_of(config.today())}"' in page
    assert '<select id="tipSel" name="tip">' in page and 'href="#noviDlg" data-novi hidden>Dodaj custom termin</a>' in page
    assert ">Uredi tjedni raspored</button>" in page and "Tjedni predložak i postavke" not in page
    month = t.get("/raspored?view=month").text
    assert MONTH in month and '<select id="tipSel" name="tip">' in month and "data-novi hidden>Dodaj custom termin" not in month
    t.post("/pogled", data={"view": "member"})
    page = t.get("/raspored").text
    assert MONTH in page and 'id="tipSel"' not in page and 'id="terminDlg"' not in page
    page = client_for("ivan@test.local").get("/raspored").text
    assert MONTH in page and 'id="tipSel"' not in page and 'id="terminDlg"' not in page and ids


def test_the_bar_has_no_termini_and_its_page_lights_raspored():
    """Termini left the bar (Treninzi: Raspored, Dvoranski treninzi, Online
    treninzi, Vježbe); /admin, reached from the raspored until 17.12.2026,
    leads to the raspored's edit mode since, which lights its Raspored."""
    cast()
    t = client_for("coach@test.local")
    page = t.get("/raspored").text
    menu = page[page.index('id="treninziMenu"'):]
    menu = menu[:menu.index("</div>")]
    assert re.findall(r"<span>([^<]+)</span>", menu) == ["Raspored", "Dvoranski treninzi", "Online treninzi", "Vježbe"]
    assert 'href="/admin"' not in menu
    admin = t.get("/admin").text
    assert '<a href="/raspored" role="menuitem" aria-current="page">' in admin
    assert "<h1>Uređivanje tjednog rasporeda</h1>" in admin


# ---------- "Tip termina" ----------

def test_the_kind_narrows_the_admin_week_the_month_s_day_and_its_bars_kept_and_cleared_never_a_member_s():
    """?tip=reformer: the admin week shows the reformer termin alone and says
    so; kept in the session (the next week's page, the month's day, its
    zone alone, its busy bar); the member view and a member never narrowed;
    ?tip=svi clears it."""
    ids = cast()
    d = ahead(2)
    group = termin(at(d, 9), title="Grupni jutarnji")
    reformer = termin(at(d, 10), kind="reformer", places=1, title="Reformer jutarnji")
    booked(ids["ivan"], group)
    t = client_for("trener@test.local")
    url = f"/raspored?week={monday_of(d)}&day={d}"
    page = t.get(url + "&tip=reformer").text
    assert f"/admin/session/{reformer}" in week(page) and f"/admin/session/{group}" not in week(page)
    assert "Prikazani su samo termini tipa <strong>Reformer</strong>." in page
    assert '<option value="reformer" selected>Reformer</option>' in page
    page = t.get(url).text                                                  # kept: no ?tip= now
    assert f"/admin/session/{group}" not in week(page) and "Prikazani su samo termini tipa" in page
    month = f"/raspored?view=month&month={d:%Y-%m}&day={d}"
    page = t.get(month).text
    zone = page[page.index('id="dan"'):]
    assert "Reformer jutarnji" in zone and "Grupni jutarnji" not in zone
    assert 'style="width:0%"' in cell(page, d)                              # the reformer's 0 of 1
    alone = t.get(month + "&okvir=1").text
    assert "Reformer jutarnji" in alone and "Grupni jutarnji" not in alone
    t.post("/pogled", data={"view": "member"})                              # the member view: all of them
    page = t.get(url + "&tip=reformer").text
    assert "Grupni jutarnji" in page and "Reformer jutarnji" in page and 'id="tipSel"' not in page
    t.post("/pogled", data={"view": "admin"})
    page = t.get(url + "&tip=svi").text                                     # cleared
    assert f"/admin/session/{group}" in week(page) and f"/admin/session/{reformer}" in week(page)
    assert "Prikazani su samo" not in page and '<option value="svi">Svi tipovi</option>' in page
    page = t.get(month).text
    assert 'style="width:11%"' in cell(page, d)                             # 1 of 9 places, both again
    ci = client_for("ivan@test.local")                                      # a member's: never narrowed
    page = ci.get(url + "&tip=reformer").text
    assert "Grupni jutarnji" in page and "Prikazani su samo" not in page


# ---------- a termin's window (its panel until 17.12.2026) ----------

def test_a_termins_window_is_its_page_behind_the_same_guard(sent):
    """The termin's page is its window: its head (the day, the time and the
    title, its facts, "← Raspored" to its week on its day), "Termin" (what
    the panel held), every form of it coming back to it: no way back to
    the raspored's week (no natrag), one a stale page sends coming back to
    the window all the same; ?okvir=1 answers no fragment any more. A
    member: 403; a guest: the login."""
    ids = cast()
    d = ahead(3)
    sid = termin(at(d, 18))
    booked(ids["ivan"], sid)
    t = client_for("trener@test.local")
    page = t.get(f"/admin/session/{sid}").text
    assert '<h1 class="tw-title">18:00–19:00 · Grupni trening</h1>' in page
    assert '<p class="tw-facts">Grupni trening · 60 min · 1/8 mjesta</p>' in page
    assert f'<a class="act act-quiet" href="/raspored?week={monday_of(d)}&amp;day={d}">← Raspored</a>' in page
    assert 'name="natrag" value="/raspored' not in page and f'name="natrag" value="/admin/session/{sid}"' in page
    assert f'action="/admin/session/{sid}/cancel"' in page and "Ukloni samo ovaj termin" in page
    assert "Na njemu je 1 član: dobiva obavijest i email da je otkazan." in page
    assert 'id="terminDlg"' not in t.get(f"/raspored?week={monday_of(d)}&day={d}").text
    whole = t.get(f"/admin/session/{sid}?okvir=1").text                            # the page, never a fragment
    assert whole.startswith("<!doctype html>") and whole.count('<main class="') == 1
    r = t.post(f"/admin/session/{sid}/cancel", data={"natrag": f"/raspored?week={monday_of(d)}&day={d}&termin={sid}"},
               follow_redirects=False)
    assert location(r) == f"/admin/session/{sid}?ok=Termin je uklonjen. 1 član dobiva obavijest i email."
    ci, guest = client_for("ivan@test.local"), TestClient(app)
    assert ci.get(f"/admin/session/{sid}").status_code == 403
    assert location(guest.get(f"/admin/session/{sid}", follow_redirects=False)) == "/login"
    assert t.get("/admin/session/999999999").status_code == 404


def test_kao_clan_from_the_window_comes_back_to_the_window():
    """"Kao član →" in the window's "Termin": into his whole account,
    landing on his training of the termin; "Izađi" back to the window."""
    ids = cast()
    d = ahead(2)
    sid = termin(at(d, 18))
    booked(ids["ivan"], sid)
    t = client_for("trener@test.local")
    page = t.get(f"/admin/session/{sid}").text
    form = page[page.index(f'action="/kao/{ids["ivan"]}"'):]
    natrag = re.search(r'name="natrag" value="([^"]+)"', form).group(1).replace("&amp;", "&")
    assert natrag == f"/admin/session/{sid}"
    r = t.post(f"/kao/{ids['ivan']}", data={"natrag": natrag, "kamo": f"/dvoranski/termin/{sid}"}, follow_redirects=False)
    assert location(r) == f"/dvoranski/termin/{sid}"
    r = t.post(f"/kao/izlaz?kao={ids['ivan']}", headers={"X-QMT-Kao": str(ids["ivan"])}, follow_redirects=False)
    assert location(r) == natrag


# ---------- "Dodaj člana" on a termin ahead ----------

def test_dodaj_clana_ahead_books_him_by_book_s_rules_and_tells_him(sent):
    """A termin still ahead: an ordinary booking (no added_by: no "dodano
    naknadno"), back to the termin's window with the flash, and his
    notification, "Novi termin u tvom rasporedu", the termin's line; no
    email."""
    ids = cast()
    device(ids["ivan"], "ivan")
    d = ahead(2)
    starts = at(d, 18)
    sid = termin(starts)
    t = client_for("trener@test.local")
    r = t.post(f"/admin/session/{sid}/dodaj", data={"user_id": ids["ivan"]}, follow_redirects=False)
    assert location(r) == f"/admin/session/{sid}?ok=Dodano u termin: Ivan Test."
    assert bookings(sid) == [(ids["ivan"], None)]
    assert sent["push"] == [({ids["ivan"]}, {"title": "Novi termin u tvom rasporedu", "body": line("Grupni trening", starts),
                                             "url": f"/raspored?view=month&day={d}", "tag": f"termin-{sid}"})]
    assert sent["mail"] == []
    rows = t.get(f"/admin/session/{sid}").text
    assert "dodano naknadno" not in rows and "/ukloni" not in rows      # his own booking: he drops it himself
    db.cancel_booking(ids["ivan"], sid)
    assert bookings(sid) == []


def test_dodaj_clana_ahead_refuses_by_book_s_rules_in_staff_s_words(sent):
    """Each refusal, nothing written, nobody told: on the roster, no plan,
    the paket spent, after his dospijeće, full, staff's and a gone account,
    a removed termin, a closed one, one past the booking window, a plan held
    by termini with none for that day (book()'s own words where staff have
    none); no such termin: 404."""
    ids = cast()
    for uid in (ids["ivan"], ids["ana"], ids["sara"]):
        device(uid, str(uid))
    late = make_user("luka@test.local")                                     # his dospijeće before the termin
    with db.session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == late))
        m.next_payment = config.today() + timedelta(days=2)                 # dospijeće 9 days on
        due = m.dospijece
    full_kind = make_user("mia@test.local", plans=("poluindividualni",))
    running(full_kind, plan="poluindividualni")
    running(ids["ana"], 8)
    t = client_for("trener@test.local")
    d = ahead(2)
    sid = termin(at(d, 18))
    booked(ids["ivan"], sid)
    for k in range(8):                                                       # Ana's 8 of 8 in this cycle
        booked(ids["ana"], termin(at(config.today() + timedelta(days=k % 4 + 1), 7 + k)))
    full = termin(at(d, 19), kind="poluindividualni", places=1, title="Poluindividualni")
    booked(ids["ivan"], full)
    gone = termin(at(d, 20))
    db.set_session_canceled(gone, True)
    after = termin(at(due + timedelta(days=1), 18))
    shut = termin(datetime.now(config.TZ) + timedelta(hours=1))
    last = db.booking_window(config.today())[1]
    far = termin(at(last + timedelta(days=2), 18))                          # past the booking window
    nika = make_user("nika@test.local", plans=())                           # one bought termin, used
    db.record_payment(nika, "individualni", slots=1)
    booked(nika, termin(at(d, 8), kind="individualni", places=1, title="Individualni"))
    solo = termin(at(d, 9), kind="individualni", places=1, title="Individualni")
    cases = [(sid, ids["ivan"], "Član je već na popisu."),
             (sid, ids["sara"], "Član nema članarinu „Grupni trening” koja pokriva taj dan — "
                                "evidentiraj uplatu s početkom na taj dan ili ranije."),
             (sid, ids["coach"], "U termin se dodaje samo član."),
             (sid, ids["owner"], "U termin se dodaje samo član."),
             (sid, 999_999_999, "Član više nema račun."),
             (after, late, f"Uplata člana najkasnije do {due:%-d.%-m.} — za kasniji dan članarinu treba produljiti."),
             (full, full_kind, "Termin je popunjen."),
             (gone, ids["ana"], "Termin ne postoji ili je otkazan."),
             (shut, ids["ivan"], "Termin je zatvoren."),
             (far, ids["ivan"], f"Rezervacije su moguće do {last:%-d.%-m.}, "
                                f"{db.weeks_text(config.BOOKING_WEEKS, words=True)} unaprijed."),
             (solo, nika, "Član nema termin za taj dan — evidentiraj uplatu s početkom na taj dan ili ranije.")]
    for termin_id, uid, sentence in cases:
        before = bookings(termin_id)
        r = t.post(f"/admin/session/{termin_id}/dodaj", data={"user_id": uid}, follow_redirects=False)
        assert location(r) == f"/admin/session/{termin_id}?error={sentence}", (termin_id, uid)
        assert bookings(termin_id) == before
    paket = db.cycle_usage(ids["ana"], "grupni", on=d)
    r = t.post(f"/admin/session/{sid}/dodaj", data={"user_id": ids["ana"]}, follow_redirects=False)
    assert location(r) == (f"/admin/session/{sid}?error=Paket je iskorišten ({paket['used']} od {paket['quota']}) — "
                           "povećaj „Treninga u razdoblju” na Članarinama pa ga dodaj.")
    assert paket["used"] >= paket["quota"] == 8 and ids["ana"] not in [u for u, _ in bookings(sid)]
    assert sent["push"] == [] and sent["mail"] == []
    assert t.post("/admin/session/999999999/dodaj", data={"user_id": ids["ivan"]}).status_code == 404


def test_dodaj_clana_ahead_sends_a_trener_to_an_admin(sent):
    """The refusals whose way out is uplate or Članarine, read by a Trener,
    who has neither (16.12.2026, the owner: "Yes, reword it"): "javi adminu
    da …"; the owner reads them as before (the test above). Nothing written,
    nobody told."""
    ids = cast()
    running(ids["ana"], 8)
    nika = make_user("nika@test.local", plans=())                           # one bought termin, used
    db.record_payment(nika, "individualni", slots=1)
    t = client_for("coach@test.local")                                      # staff alone: a Trener
    d = ahead(2)
    sid = termin(at(d, 18))
    for k in range(8):                                                       # Ana's 8 of 8 in this cycle
        booked(ids["ana"], termin(at(config.today() + timedelta(days=k % 4 + 1), 7 + k)))
    booked(nika, termin(at(d, 8), kind="individualni", places=1, title="Individualni"))
    solo = termin(at(d, 9), kind="individualni", places=1, title="Individualni")
    paket = db.cycle_usage(ids["ana"], "grupni", on=d)
    assert paket["used"] >= paket["quota"] == 8
    cases = [(sid, ids["sara"], "Član nema članarinu „Grupni trening” koja pokriva taj dan — "
                                "javi adminu da evidentira uplatu s početkom na taj dan ili ranije."),
             (solo, nika, "Član nema termin za taj dan — "
                          "javi adminu da evidentira uplatu s početkom na taj dan ili ranije."),
             (sid, ids["ana"], f"Paket je iskorišten ({paket['used']} od {paket['quota']}) — "
                               "javi adminu da poveća „Treninga u razdoblju” pa ga dodaj.")]
    for termin_id, uid, sentence in cases:
        before = bookings(termin_id)
        r = t.post(f"/admin/session/{termin_id}/dodaj", data={"user_id": uid}, follow_redirects=False)
        assert location(r) == f"/admin/session/{termin_id}?error={sentence}", uid
        assert "Članarinama" not in location(r) and bookings(termin_id) == before
    assert sent["push"] == [] and sent["mail"] == []


def test_dodaj_clana_on_a_begun_termin_is_as_before_and_comes_back_to_the_window(sent):
    """One that has begun: add_late's (added_by, "dodano naknadno"), nobody
    told, back to the termin's window."""
    ids = cast()
    device(ids["ivan"], "ivan")
    sid = termin(datetime.now(config.TZ) - timedelta(minutes=20))
    t = client_for("coach@test.local")
    page = t.get(f"/admin/session/{sid}").text
    assert "Za člana koji je došao, a nije rezervirao" in page
    r = t.post(f"/admin/session/{sid}/dodaj", data={"user_id": ids["ivan"]}, follow_redirects=False)
    assert location(r) == f"/admin/session/{sid}?ok=Dodano u termin: Ivan Test."
    assert bookings(sid) == [(ids["ivan"], ids["coach"])] and sent["push"] == [] and sent["mail"] == []
    r = t.post(f"/admin/session/{sid}/ukloni", data={"user_id": ids["ivan"]}, follow_redirects=False)
    assert location(r) == f"/admin/session/{sid}?ok=Uklonjeno iz termina: Ivan Test." and bookings(sid) == []


# ---------- a termin removed for its date ----------

def test_removing_one_date_tells_who_holds_it_and_hides_it_from_every_other_member(sent, capsys):
    """"Ukloni samo ovaj termin": Ivan (a device) and Ana (none) hold it:
    Ivan's one notification, "Termin je otkazan", and an email each; Sara,
    who does not, nothing. Ivan sees it crossed out and may drop it; Sara
    sees it nowhere (her week, her month's day, its bar); staff see it
    "uklonjen" with "Vrati termin". One log line, ids alone."""
    ids = cast()
    running_sara = make_user("petra@test.local")                            # a member with the plan, not booked
    running(running_sara)
    device(ids["ivan"], "ivan")
    d = ahead(3)
    starts = at(d, 19)
    sid = termin(starts, title="Večernji grupni")
    booked(ids["ivan"], sid)
    booked(ids["ana"], sid)
    t = client_for("trener@test.local")
    window = f"/admin/session/{sid}"
    r = t.post(f"/admin/session/{sid}/cancel", follow_redirects=False)
    assert location(r) == window + "?ok=Termin je uklonjen. 2 člana dobivaju obavijest i email."
    assert removed(sid)
    assert sent["push"] == [({ids["ivan"]}, {"title": "Termin je otkazan", "body": line("Večernji grupni", starts),
                                             "url": f"/raspored?view=month&day={d}", "tag": f"termin-{sid}"})]
    assert sorted(to for to, _, _ in sent["mail"]) == ["ana@test.local", "ivan@test.local"]
    to, subject, html = sent["mail"][0]
    assert subject == "Termin je otkazan — Večernji grupni" and "Otkazan je termin koji si rezervirao" in html
    assert f"<strong>{WEEKDAYS_SHORT[d.weekday()]} {d:%-d.%-m.} 19:00</strong>&nbsp;&nbsp;Večernji grupni" in html
    assert f"[raspored] termin {sid} removed by {ids['owner']}; members told: {sorted([ids['ivan'], ids['ana']])}" \
        in capsys.readouterr().out
    url = f"/raspored?week={monday_of(d)}&day={d}"
    mine = client_for("ivan@test.local").get(url).text
    assert "Večernji grupni" in week(mine) and re.search(r'<div class="sess\s[^"]*\bcanceled\b', week(mine))
    assert f'action="/cancel/{sid}"' in mine                                # his to drop
    other = client_for("petra@test.local")
    assert "Večernji grupni" not in other.get(url).text
    month = f"/raspored?view=month&month={d:%Y-%m}&day={d}"
    page = other.get(month).text
    assert "Večernji grupni" not in page and 'class="mbar"' not in cell(page, d)
    assert "Večernji grupni" not in other.get(month + "&okvir=1").text
    staff = t.get(url).text
    assert '<div class="cap"><span class="cl-off">uklonjen</span></div>' in week(staff)
    assert '<span class="no">uklonjen</span>' in week(staff)               # the phone's row
    page = t.get(window).text
    assert '<span class="cl-off tw-off">uklonjen</span>' in page and "Vrati termin" in page
    assert '<summary class="btn btn-sm">Dodaj člana</summary>' not in page   # nobody is added to a removed termin
    r = t.post(f"/admin/session/{sid}/cancel", follow_redirects=False)
    assert location(r) == window + "?ok=Termin je već uklonjen." and len(sent["push"]) == 1   # twice: told once


def test_restoring_tells_who_holds_it_and_a_begun_termin_tells_nobody(sent):
    """"Vrati termin": the members who hold it then (Ana dropped hers
    meanwhile), "Termin se ipak održava", a notification and an email; a
    termin that has begun is removed and restored, nobody told."""
    ids = cast()
    for name in ("ivan", "ana"):
        device(ids[name], name)
    d = ahead(2)
    starts = at(d, 17)
    sid = termin(starts)
    booked(ids["ivan"], sid)
    booked(ids["ana"], sid)
    t = client_for("trener@test.local")
    t.post(f"/admin/session/{sid}/cancel")
    db.cancel_booking(ids["ana"], sid)                                       # a removed termin: always droppable
    sent["push"].clear()
    sent["mail"].clear()
    r = t.post(f"/admin/session/{sid}/cancel", data={"undo": "1"}, follow_redirects=False)
    assert location(r) == f"/admin/session/{sid}?ok=Termin je vraćen. 1 član dobiva obavijest i email."
    assert not removed(sid)
    assert sent["push"] == [({ids["ivan"]}, {"title": "Termin se ipak održava", "body": line("Grupni trening", starts),
                                             "url": f"/raspored?view=month&day={d}", "tag": f"termin-{sid}"})]
    assert [(to, subject) for to, subject, _ in sent["mail"]] == [("ivan@test.local", "Termin se ipak održava — Grupni trening")]
    assert "ipak se održava, a tvoja rezervacija vrijedi" in sent["mail"][0][2]
    begun = termin(datetime.now(config.TZ) - timedelta(minutes=10))
    booked(ids["ivan"], begun)
    sent["push"].clear()
    sent["mail"].clear()
    page = t.get(f"/admin/session/{begun}").text
    assert "Termin je već počeo, pa nitko ne dobiva obavijest." in page
    r = t.post(f"/admin/session/{begun}/cancel", follow_redirects=False)
    assert location(r) == f"/admin/session/{begun}?ok=Termin je uklonjen." and removed(begun)
    r = t.post(f"/admin/session/{begun}/cancel", data={"undo": "1"}, follow_redirects=False)
    assert location(r) == f"/admin/session/{begun}?ok=Termin je vraćen." and not removed(begun)
    assert sent["push"] == [] and sent["mail"] == []


# ---------- a day closed and opened ----------

def test_closing_and_opening_a_day_tells_each_member_once(sent):
    """"Zatvori cijeli dan": asks first with the termini (every kind) and
    the members it tells; every termin of the day ahead removed, Ivan (two
    of them) one notification and one email listing both, Ana (one) hers;
    the day reads "zatvoreno" with "Otvori dan", in the week and the
    month's day. "Otvori dan" brings back every removed one of it, the one
    removed before too, and tells their members, once each."""
    ids = cast()
    mia = make_user("mia@test.local")
    running(mia)
    for uid in (ids["ivan"], ids["ana"], mia):
        device(uid, str(uid))
    d = ahead(3)
    a, b = termin(at(d, 9), title="Jutarnji"), termin(at(d, 18), title="Večernji")
    c = termin(at(d, 10), kind="reformer", places=1, title="Reformer")
    r_ = termin(at(d, 12), title="Podnevni")
    db.add_template("Tjedni", d.weekday(), 20 * 60, 60, None, None)           # the week's view makes it
    booked(ids["ivan"], a)
    booked(ids["ivan"], b)
    booked(ids["ana"], c)
    booked(mia, r_)
    db.set_session_canceled(r_, True)
    t = client_for("trener@test.local")
    url = f"/raspored?week={monday_of(d)}&day={d}"
    page = t.get(url).text
    tools = page[page.index(f'action="/admin/dan/{d}/zatvori"'):]
    assert "Termina koji se uklanjaju, svih tipova: 4. Članova koji dobivaju obavijest i email: 2." in tools[:600]
    with db.session_scope() as s:
        tjedni = s.scalar(select(TrainingSession.id).where(TrainingSession.title == "Tjedni"))
    r = t.post(f"/admin/dan/{d}/zatvori", data={"natrag": url}, follow_redirects=False)
    assert location(r) == url + "&ok=Dan je zatvoren: 4 termina su uklonjena. 2 člana dobivaju obavijest i email."
    assert all(removed(x) for x in (a, b, c, r_, tjedni))
    by = {frozenset(who): msg for who, msg in sent["push"]}
    assert len(sent["push"]) == 2
    assert by[frozenset({ids["ivan"]})] == {"title": "Termini su otkazani", "body": line("Jutarnji", at(d, 9)) + "\n"
                                            + line("Večernji", at(d, 18)), "url": f"/raspored?view=month&day={d}",
                                            "tag": f"dan-{d}"}
    assert by[frozenset({ids["ana"]})]["title"] == "Termin je otkazan"
    assert sorted((to, subject) for to, subject, _ in sent["mail"]) == [("ana@test.local", "Termin je otkazan — Reformer"),
                                                                       ("ivan@test.local", "Termini su otkazani")]
    page = t.get(url).text
    col = column(page, d)
    assert '<span class="cl-off day-shut">zatvoreno</span>' in col and f'action="/admin/dan/{d}/otvori"' in col
    assert "Termina koji se vraćaju: 5. Članova koji dobivaju obavijest i email: 3." in col
    zone = t.get(f"/raspored?view=month&month={d:%Y-%m}&day={d}&okvir=1").text
    assert "zatvoreno" in zone and f'action="/admin/dan/{d}/otvori"' in zone
    sent["push"].clear()
    sent["mail"].clear()
    r = t.post(f"/admin/dan/{d}/otvori", data={"natrag": url}, follow_redirects=False)
    assert location(r) == url + "&ok=Dan je otvoren: 5 termina je vraćeno. 3 člana dobivaju obavijest i email."
    assert not any(removed(x) for x in (a, b, c, r_, tjedni))
    assert sorted(msg["title"] for _, msg in sent["push"]) == ["Termin se ipak održava", "Termin se ipak održava",
                                                               "Termini se ipak održavaju"]
    assert len(sent["mail"]) == 3
    r = t.post(f"/admin/dan/{d}/otvori", data={"natrag": url}, follow_redirects=False)
    assert location(r).endswith("ok=Nijedan uklonjeni termin tog dana nije ostao za vraćanje.") and len(sent["mail"]) == 3
    assert t.post("/admin/dan/nije-datum/zatvori").status_code == 404


def test_a_day_past_the_booking_window_is_made_closed_and_stays_closed(monkeypatch, sent):
    """A day past the window holds no termin yet: its question counts the
    weekly slots it will have, the closing makes them removed, and when the
    window reaches it the week's materialization leaves them so."""
    cast()
    last = db.booking_window(config.today())[1]
    d = last + timedelta(days=3)
    db.add_template("Jutarnji", d.weekday(), 9 * 60, 60, None, None)
    db.add_template("Večernji", d.weekday(), 18 * 60, 60, None, None)
    paused = db.add_template("Pauzirani", d.weekday(), 12 * 60, 60, None, None)
    from qmt.models import SessionTemplate
    with db.session_scope() as s:                       # paused ("Pauziraj"'s leftover: no route pauses one since 17.12.2026)
        s.get(SessionTemplate, paused).active = False
    t = client_for("trener@test.local")
    url = f"/raspored?week={monday_of(d)}&day={d}"
    page = t.get(url).text
    assert "Termina koji se uklanjaju, svih tipova: 2. Nitko ih nije rezervirao." in page
    r = t.post(f"/admin/dan/{d}/zatvori", data={"natrag": url}, follow_redirects=False)
    assert location(r) == url + "&ok=Dan je zatvoren: 2 termina su uklonjena."
    start, end = db.day_bounds(d)
    with db.session_scope() as s:
        rows = s.execute(select(TrainingSession.title, TrainingSession.canceled).where(
            TrainingSession.starts_at >= start, TrainingSession.starts_at < end).order_by(TrainingSession.starts_at)).all()
    assert [tuple(x) for x in rows] == [("Jutarnji", True), ("Večernji", True)]
    assert sent["push"] == [] and sent["mail"] == []
    monkeypatch.setattr(config, "today", lambda: d - timedelta(days=1))     # the window has reached it
    db.materialize_week(monday_of(d))
    with db.session_scope() as s:
        rows = s.execute(select(TrainingSession.title, TrainingSession.canceled).where(
            TrainingSession.starts_at >= start, TrainingSession.starts_at < end).order_by(TrainingSession.starts_at)).all()
    assert [tuple(x) for x in rows] == [("Jutarnji", True), ("Večernji", True)]


# ---------- "+ Termin" ----------

def test_plus_termin_both_ways_comes_back_to_the_week_and_the_slot_s_form_to_the_raspored():
    """The dialog posts to Termini's routes with the week it showed:
    "Samo ovaj datum" (/admin/oneoff) back to its date's week on its day,
    "Svaki tjedan" (/admin/templates) back to the shown week on its
    weekday; a refusal back to the week. A form with no week (Termini's,
    which went on 17.12.2026) back to this week. A templated termin's panel
    offers "Uredi za svaki tjedan", whose form comes back to the raspored
    after a save or a delete."""
    cast()
    t = client_for("coach@test.local")
    monday = monday_of(config.today())
    page = t.get(f"/raspored?week={monday}").text
    dlg = page[page.index('<dialog id="noviDlg"'):]
    dlg = dlg[:dlg.index("</dialog>")]
    assert '<form method="post" action="/admin/oneoff" id="noviForm" class="novi-form">' in dlg
    assert f'<input type="hidden" name="week" value="{monday}">' in dlg
    assert 'value="jednom" checked>Samo ovaj datum' in dlg and 'value="tjedno">Svaki tjedan' in dlg
    d = ahead(9)
    r = t.post("/admin/oneoff", data={"week": str(monday), "title": "Radionica", "kind": "individualni", "day": str(d),
                                      "time": "11:00", "duration_min": "90", "capacity": "1", "note": "Donesi prostirku"},
               follow_redirects=False)
    assert location(r) == f"/raspored?week={monday_of(d)}&day={d}&ok=Termin je dodan."
    with db.session_scope() as s:
        one = s.scalar(select(TrainingSession).where(TrainingSession.title == "Radionica"))
    assert (one.starts_at, one.duration_min, one.capacity, one.template_id) == (at(d, 11), 90, 1, None)
    panel = t.get(f"/admin/session/{one.id}?okvir=1").text
    assert "Donesi prostirku" in panel and "Uredi za svaki tjedan" not in panel
    r = t.post("/admin/templates", data={"week": str(monday), "title": "Večernji", "kind": "grupni", "weekday": "3",
                                         "time": "19:30"}, follow_redirects=False)
    assert location(r) == (f"/raspored?week={monday}&day={monday + timedelta(days=3)}"
                           "&ok=Termin je dodan u tjedni raspored: ponavlja se svaki tjedan.")
    [slot] = [x for x in db.list_templates() if x.title == "Večernji"]
    assert (slot.weekday, slot.start_min, slot.capacity) == (3, 19 * 60 + 30, None)
    r = t.post("/admin/oneoff", data={"week": str(monday), "title": "Prošli", "day": str(config.today() - timedelta(days=1)),
                                      "time": "09:00"}, follow_redirects=False)
    assert location(r) == f"/raspored?week={monday}&error=Neispravan datum ili vrijeme."
    r = t.post("/admin/templates", data={"title": "Termini", "weekday": "1", "time": "09:00"}, follow_redirects=False)
    assert location(r) == (f"/raspored?week={monday}&day={monday + timedelta(days=1)}"   # no week: this one
                           "&ok=Termin je dodan u tjedni raspored: ponavlja se svaki tjedan.")
    later = ahead(15)
    t.get(f"/raspored?week={monday_of(later)}")                             # its weeks made
    with db.session_scope() as s:
        tid = s.scalar(select(TrainingSession.id).where(TrainingSession.template_id == slot.id)
                       .order_by(TrainingSession.starts_at.desc()))
        local = s.get(TrainingSession, tid).starts_at.astimezone(config.TZ).date()
    panel = t.get(f"/admin/session/{tid}?okvir=1").text
    back = f"/raspored?week={monday_of(local)}&day={local}"
    assert f'href="/admin/templates/{slot.id}?natrag={quote(back)}"' in panel
    form = t.get(f"/admin/templates/{slot.id}", params={"natrag": back}).text
    assert f'<input type="hidden" name="natrag" value="{back.replace("&", "&amp;")}">' in form
    r = t.post(f"/admin/templates/{slot.id}/edit", data={"natrag": back, "title": "Večernji", "kind": "grupni",
                                                       "weekday": "3", "time": "20:00"}, follow_redirects=False)
    assert location(r) == back + ("&ok=Promjena je spremljena u tjednom rasporedu. Budući termini bez rezervacija su "
                                  "preračunati; rezervirani ostaju kakvi jesu.")
    r = t.post(f"/admin/templates/{slot.id}/edit", data={"natrag": "https://example.com/raspored", "title": "Večernji",
                                                       "kind": "grupni", "weekday": "3", "time": "20:00"},
               follow_redirects=False)
    assert location(r).startswith("/raspored?ok=")                          # a way back that is not the raspored's
    r = t.post(f"/admin/templates/{slot.id}/delete", data={"natrag": back}, follow_redirects=False)
    assert location(r) == back + ("&ok=Termin je uklonjen iz tjednog rasporeda. Budući termini bez rezervacija su "
                                  "uklonjeni; rezervirani ostaju na svojim datumima.")


# ---------- a Trener, two staff at once ----------

def test_a_trener_does_all_of_it(sent):
    """A Trener (staff without the admin's rights): the week, the filter,
    a panel, "Dodaj člana" ahead, removing and bringing back, closing and
    opening a day, "+ Termin"."""
    ids = cast()
    t = client_for("coach@test.local")
    d = ahead(4)
    sid = termin(at(d, 18))
    url = f"/raspored?week={monday_of(d)}&day={d}"
    assert WEEK in t.get(url + "&tip=grupni").text and 'id="tipSel"' in t.get(url).text
    assert t.get(f"/admin/session/{sid}?okvir=1").status_code == 200
    r = t.post(f"/admin/session/{sid}/dodaj", data={"user_id": ids["ivan"]}, follow_redirects=False)
    assert location(r).endswith("?ok=Dodano u termin: Ivan Test.")
    for undo in ("", "1"):
        assert t.post(f"/admin/session/{sid}/cancel", data={"undo": undo}, follow_redirects=False).status_code == 303
    assert not removed(sid)
    for what in ("zatvori", "otvori"):
        r = t.post(f"/admin/dan/{d}/{what}", data={"natrag": url}, follow_redirects=False)
        assert "?" in location(r) and "ok=Dan je" in location(r), what
    r = t.post("/admin/oneoff", data={"week": str(monday_of(d)), "title": "X", "day": str(d), "time": "07:15"},
               follow_redirects=False)
    assert location(r).endswith("ok=Termin je dodan.")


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


def test_two_staff_removing_or_closing_at_once_leave_one_state_and_tell_each_member_once():
    """Two removals of one termin at once: one turns it and names its
    members, the other nothing. Two closings of a day with a removal of one
    of its termini, at once: every termin removed, each member named once
    across the three; then two openings: the same. Five rounds; nothing
    deadlocks."""
    ids = cast()
    d = ahead(2)
    for round_ in range(5):
        one = termin(at(d, 6 + round_))
        booked(ids["ivan"], one)
        res = _race({"a": lambda: db.set_session_canceled(one, True), "b": lambda: db.set_session_canceled(one, True)})
        assert sorted((r.changed, sorted(r.told)) for r in res.values()) == [([], []), ([one], [ids["ivan"]])], res
        day = d + timedelta(days=round_ + 1)
        x, y = termin(at(day, 8)), termin(at(day, 9))
        booked(ids["ivan"], x)
        booked(ids["ivan"], y)
        booked(ids["ana"], y)
        res = _race({"close 1": lambda: db.set_day_removed(day, True), "close 2": lambda: db.set_day_removed(day, True),
                     "one": lambda: db.set_session_canceled(y, True)})
        assert not [r for r in res.values() if isinstance(r, str)], res
        assert sorted(sid for r in res.values() for sid in r.changed) == sorted([x, y]) and removed(x) and removed(y)
        named = [(uid, sid) for r in res.values() for uid, termini in r.told.items() for sid, _, _ in termini]
        assert sorted(named) == sorted([(ids["ivan"], x), (ids["ivan"], y), (ids["ana"], y)]), res
        res = _race({"open 1": lambda: db.set_day_removed(day, False), "open 2": lambda: db.set_day_removed(day, False)})
        assert sorted(len(r.changed) for r in res.values()) == [0, 2] and not removed(x) and not removed(y), res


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
WINDOW = r"""() => ({title: (document.querySelector('main h1.tw-title') || {}).textContent || '',
                     alert: (document.querySelector('main > .alert.ok') || {}).textContent || '',
                     path: location.pathname, search: location.search,
                     wide: document.documentElement.scrollWidth - document.documentElement.clientWidth})"""


def test_in_a_browser_a_termin_opens_its_window_its_form_the_filter_and_a_day_s_question(server):
    """As the owner: on a phone (390 × 844, touch) a tap on a termin's row
    opens its window, a page (17.12.2026: its panel at the bottom until
    then); "Ukloni samo ovaj termin" asks, then comes back to the window
    with the flash; nothing scrolls sideways at 360px there; "← Raspored"
    leads back to the week on its day, where nothing scrolls sideways at
    360px with "+ Termin" open; "Zatvori cijeli dan" asks with the day's
    counts. From 861px the "Polaznici" card opens the window too. The
    filter's choice shows its kind alone at once, "Svi tipovi" all again.
    No script error."""
    from playwright.sync_api import sync_playwright

    ids = cast()
    d = ahead(2)
    sid = termin(at(d, 18), title="Večernji grupni")
    other = termin(at(d, 10), kind="reformer", places=1, title="Reformer jutarnji")
    booked(ids["ivan"], sid)
    url = f"{server}/raspored?week={monday_of(d)}&day={d}"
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
        pg.goto(url)
        with pg.expect_navigation():
            pg.tap(f'.week .day-col.is-on a.sess-row[href="/admin/session/{sid}"]')
        st = pg.evaluate(WINDOW)
        assert st["path"] == f"/admin/session/{sid}" and "18:00–19:00 · Večernji grupni" in st["title"], st
        for w in (390, 360):
            pg.set_viewport_size({"width": w, "height": 800})
            assert pg.evaluate(WIDE) == 0, w
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.click("main button:has-text('Ukloni samo ovaj termin')")
        pg.wait_for_selector("#confirmDlg[open]")
        assert "Na njemu je 1 član" in pg.locator("#confirmText").inner_text()
        with pg.expect_navigation():
            pg.click("#confirmGo")
        st = pg.evaluate(WINDOW)
        assert "Termin je uklonjen." in st["alert"] and st["path"] == f"/admin/session/{sid}", st
        assert removed(sid)
        with pg.expect_navigation():
            pg.click("main a:has-text('← Raspored')")
        assert pg.url.endswith(f"/raspored?week={monday_of(d)}&day={d}")
        pg.click('a[data-novi]')
        pg.wait_for_selector("#noviDlg[open]")
        pg.set_viewport_size({"width": 360, "height": 800})
        assert pg.evaluate(WIDE) == 0
        pg.click("#noviDlg label:has-text('Svaki tjedan')")
        assert pg.evaluate("document.getElementById('noviForm').getAttribute('action')") == "/admin/templates"
        pg.click("#noviDlg [data-novi-close]")
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.click(".week .day-col.is-on .day-act button")
        pg.wait_for_selector("#confirmDlg[open]")
        assert "Termina koji se uklanjaju, svih tipova: 1." in pg.locator("#confirmText").inner_text()
        pg.click("#confirmDlg .btn-ghost")
        with pg.expect_navigation():
            pg.select_option("#tipSel", "reformer")
        rows = pg.locator(".week .day-col.is-on .sess-row")
        assert rows.count() == 1 and "Reformer jutarnji" in rows.first.inner_text()
        with pg.expect_navigation():
            pg.select_option("#tipSel", "svi")
        assert pg.locator(".week .day-col.is-on .sess-row").count() == 2
        ctx.close()
        desk = browser.new_context(viewport={"width": 861, "height": 800})
        pg = desk.new_page()
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(server + "/login")
        form = pg.locator("main form").first
        form.locator("input[name=email]").fill("trener@test.local")
        form.locator("input[name=password]").fill("lozinka123")
        form.locator("button[type=submit]").click()
        pg.wait_for_load_state()
        pg.goto(url)
        with pg.expect_navigation():
            pg.click(f'.week form[action="/admin/session/{other}"] button')
        st = pg.evaluate(WINDOW)
        assert st["path"] == f"/admin/session/{other}" and "Reformer jutarnji" in st["title"] and st["wide"] == 0, st
        browser.close()
    assert errors == []
