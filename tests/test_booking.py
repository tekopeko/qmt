"""End-to-end booking tests against a throwaway Postgres DB (qmt_test).

Run:  createdb qmt_test  (once)
      .venv/bin/pytest -q
"""

from __future__ import annotations

import os
import re
import threading
from datetime import date, datetime, timedelta
from html import unescape
from urllib.parse import unquote

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local,treći@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest
from fastapi.testclient import TestClient

from qmt import auth, config, copy, db
from qmt.models import SESSION_KINDS, Base, Booking, SessionTemplate, TrainingSession, User
from qmt.web.app import app


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


def make_user(email: str, is_trainer: bool = False,
              plans: tuple[str, ...] = ("grupni",)) -> int:
    """Default users can book grupni sessions — booking is plan-gated.
    Pass plans=() for a user with no membership."""
    u = db.create_user(email, email.split("@")[0], auth.hash_password("lozinka123"))
    db.mark_email_verified(email)   # login refuses unverified accounts
    # complete profile — an incomplete one bounces login to /profil
    db.update_profile(u.id, email.split("@")[0], "Test", date(1990, 1, 1), "")
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/", "login failed"
    return c


def gym_examples() -> list[int]:
    """The landing's two gym cards (#dvorana), Dvorana and Individualno, as
    the migration leaves a database where nobody edited them (rows since
    20.10.2026, copy.GYM_CARD_EXAMPLES): their ids, in order."""
    return [db.add_gym_card(None, example).id for example in copy.GYM_CARD_EXAMPLES]


def future_session(hours_from_now: float = 24, capacity: int | None = None, **kw) -> int:
    """A termin ahead, a group's unless `kind` says otherwise. A group's
    `capacity` is the studio's one size, set to it (1.12.2026:
    tests/test_grupa.py); another kind's is the termin's own."""
    starts, kind = datetime.now(config.TZ) + timedelta(hours=hours_from_now), kw.get("kind", "grupni")
    if capacity and kind == "grupni":
        db.set_group_size(capacity, None)
    return db.add_oneoff_session(kw.get("title", "Test trening"), starts,
                                 kw.get("duration_min", 60), capacity, None, kind=kind)


def booked(uid: int, sid: int) -> None:
    """uid's booking of sid, made directly, as if made earlier: since
    25.11.2026 a termin inside the cancel cutoff (CANCEL_CUTOFF_HOURS, 4) is
    inside the hours an EMPTY one closes too (CLOSE_EMPTY_HOURS, 4), so
    book() refuses it now; once booked it stays open until it starts."""
    with db.session_scope() as s:
        s.add(Booking(user_id=uid, session_id=sid))


# ---------- auth ----------

def test_signup_allowlist_and_login():
    c = TestClient(app)
    r = c.post("/signup", data={"name": "X", "email": "stranac@test.local",
                                "password": "lozinka123", "sex": "f"}, follow_redirects=False)
    assert "samo+uz+poziv" in r.headers["location"]

    r = c.post("/signup", data={"name": "Ivan", "email": "ivan@test.local",
                                "password": "lozinka123", "sex": "f"}, follow_redirects=False)
    assert r.status_code == 200                   # verify page, NOT signed in
    assert "Provjeri email" in r.text or "Link (dev)" in r.text

    # SECURITY: signing up with the trainer's email must NOT grant admin —
    # sign-up proves nothing about ownership, so whoever registered first would
    # otherwise take over the studio. Admin comes only from scripts/make_trainer.
    c2 = TestClient(app)
    c2.post("/signup", data={"name": "T", "email": "trener@test.local",
                             "password": "lozinka123", "sex": "f"}, follow_redirects=False)
    u = db.get_user_by_email("trener@test.local")
    assert not u.email_verified
    assert not u.is_trainer
    assert db.set_trainer("trener@test.local")   # the out-of-band grant works
    assert db.get_user_by_email("trener@test.local").is_trainer


def test_signup_stays_closed_unless_explicitly_opened(monkeypatch):
    """Registration must fail CLOSED. An empty or missing ALLOWED_EMAILS is not
    an invitation to the whole internet — only SIGNUP_MODE=open is."""
    monkeypatch.setenv("SIGNUP_MODE", "invite")
    monkeypatch.setenv("ALLOWED_EMAILS", "")          # nothing configured at all
    assert not config.email_allowed("stranac@example.com")
    c = TestClient(app)
    r = c.post("/signup", data={"name": "X", "email": "stranac@example.com",
                                "password": "lozinka123", "sex": "f"}, follow_redirects=False)
    assert "samo+uz+poziv" in r.headers["location"]
    assert db.get_user_by_email("stranac@example.com") is None
    assert "samo pozvani" in c.get("/signup").text

    monkeypatch.setenv("SIGNUP_MODE", "open")         # the explicit switch
    assert config.email_allowed("stranac@example.com")
    r = c.post("/signup", data={"name": "X", "email": "stranac@example.com",
                                "password": "lozinka123", "sex": "f"}, follow_redirects=False)
    assert r.status_code == 200                       # verify-email page
    assert db.get_user_by_email("stranac@example.com") is not None
    assert "samo pozvani" not in c.get("/signup").text   # the copy follows the flag


def test_signup_is_closed_by_default_and_members_still_log_in(monkeypatch):
    """Production runs with SIGNUP_MODE unset, i.e. closed (28.9.2026): nobody
    opens an account, not even an invited email, and no page offers to. Everyone
    who already has an account logs in exactly as before."""
    for unset_or_junk in (None, "", "true", "otvoreno"):   # anything unknown = closed
        if unset_or_junk is None:
            monkeypatch.delenv("SIGNUP_MODE", raising=False)
        else:
            monkeypatch.setenv("SIGNUP_MODE", unset_or_junk)
        assert config.signup_mode() == "closed"
        assert not config.email_allowed("ivan@test.local")   # invited, still no
    monkeypatch.delenv("SIGNUP_MODE", raising=False)

    c = TestClient(app)
    r = c.post("/signup", data={"name": "Ivan", "email": "ivan@test.local",
                                "password": "lozinka123", "sex": "f"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/signup"
    assert db.get_user_by_email("ivan@test.local") is None
    page = c.get("/signup").text
    assert "trenutno zatvorena" in page and 'action="/signup"' not in page

    for path in ("/", "/login", "/prehrana", "/forgot"):
        page = c.get(path).text
        assert 'href="/signup"' not in page and 'data-auth="signup"' not in page, path
        assert 'id="authSignup"' not in page and 'class="auth-tabs"' not in page, path
    # the login says whom to ask for an account (30.11.2026; that it is
    # closed, /signup says alone)
    assert "Nemaš račun? Javi nam se:" in c.get("/login").text
    page = c.get("/").text
    assert 'data-auth="login"' in page                  # Prijava stays
    assert 'href="/#kontakt" class="dark">Kontakt' in page and 'class="cta" data-auth="login">Prijava' in page   # the guest's bar

    make_user("ana@test.local")                         # an existing member...
    client_for("ana@test.local")                        # ...logs in as always


def test_logout_lands_on_the_landing_page_with_the_login_window_open():
    """(5.12.2026, the owner: "when I press "odjava" I would like the app to
    land on the same page as when I press "prijava"") The front page, its
    login window opened by ?prijava (base.html's script)."""
    make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    r = c.post("/logout", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/?prijava=1"
    page = c.get("/?prijava=1").text
    assert '<dialog id="authDlg"' in page and 'q.has("prijava")' in page
    # and the session really is gone
    assert c.get("/raspored", follow_redirects=False).headers["location"] == "/login?next=/raspored"


def test_wrong_password_rejected():
    make_user("ivan@test.local")
    c = TestClient(app)
    r = c.post("/login", data={"email": "ivan@test.local", "password": "kriva"},
               follow_redirects=False)
    assert "error" in r.headers["location"]


def test_admin_gated():
    make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    assert c.get("/admin").status_code == 403
    tid = make_user("trener@test.local", is_trainer=True)
    ct = client_for("trener@test.local")
    assert ct.get("/admin").status_code == 200


# ---------- booking rules ----------

def test_book_and_cancel_roundtrip():
    uid = make_user("ivan@test.local")
    sid = future_session(hours_from_now=48)
    c = client_for("ivan@test.local")

    r = c.post(f"/book/{sid}", data={}, follow_redirects=False)
    assert "error" not in r.headers["location"]
    assert db.user_booking_ids(uid, [sid]) == {sid}

    # double-book refused
    r = c.post(f"/book/{sid}", data={}, follow_redirects=False)
    assert "error" in r.headers["location"]

    r = c.post(f"/cancel/{sid}", data={}, follow_redirects=False)
    assert "error" not in r.headers["location"]
    assert db.user_booking_ids(uid, [sid]) == set()

    # the 4 h cutoff through the route the calendar's ✕ posts to
    from urllib.parse import unquote
    early, late = future_session(hours_from_now=5), future_session(hours_from_now=3)
    db.book(uid, early)
    booked(uid, late)
    r = c.post(f"/cancel/{early}", data={"week": ""}, follow_redirects=False)
    assert r.status_code == 303 and "ok=" in r.headers["location"]
    assert db.user_booking_ids(uid, [early]) == set()
    r = c.post(f"/cancel/{late}", data={"week": ""}, follow_redirects=False)
    assert r.status_code == 303 and "error=" in r.headers["location"]
    assert "Otkazivanje je moguće najkasnije 4 h prije termina." in unquote(r.headers["location"])
    assert db.user_booking_ids(uid, [late]) == {late}       # the booking stays


def test_cancel_cutoff_enforced():
    """A client cancels until 4 h before the termin (CANCEL_CUTOFF_HOURS, the
    owner's call of 25.11.2026: "Instead of 12 hours ahead of training for a
    cancellation, lets allow 4 hours"; 12 h from 17.10.2026); after that the
    place is the trainer's to plan. A booking 5 h ahead goes, one 3 h ahead
    stays (booked before: a booked termin stays open until it starts)."""
    uid = make_user("ivan@test.local")
    late = future_session(hours_from_now=3)     # inside the 4 h cutoff
    booked(uid, late)
    with pytest.raises(db.BookingError, match="^Otkazivanje je moguće najkasnije 4 h prije termina.$"):
        db.cancel_booking(uid, late)
    assert db.user_booking_ids(uid, [late]) == {late}
    early = future_session(hours_from_now=5)    # outside it
    db.book(uid, early)
    db.cancel_booking(uid, early)
    assert db.user_booking_ids(uid, [early]) == set()


def test_cancel_deadline_is_four_hours_before_the_termin(monkeypatch):
    """One rule, one place: cancel_booking(), the grid's Otkaži and the list's
    ✕ all ask db.cancel_deadline, so the button and the refusal agree. Four
    hours by default since 25.11.2026 (twelve until then). The day-before
    reminder's email says the same number (it said 3 h, a cutoff of
    before 17.10.2026, until then)."""
    from qmt import mailer
    assert config.CANCEL_CUTOFF_HOURS == 4
    sid = future_session(hours_from_now=30)
    with db.session_scope() as s:
        sess = s.get(TrainingSession, sid)
        assert db.cancel_deadline(sess) == sess.starts_at - timedelta(hours=4)
        assert db.cancel_deadline(sess).tzinfo is not None
    sent = []
    monkeypatch.setattr(mailer, "_send", lambda to, subject, html, text=None: sent.append(html) or True)
    assert mailer.send_termin_reminder("ivan@test.local", [("Grupni trening", "pon 8.9. 18:00")])
    assert "najkasnije 4 h prije termina." in " ".join(sent[0].split())


def test_past_and_canceled_sessions_refuse_booking():
    uid = make_user("ivan@test.local")
    past = future_session(hours_from_now=-2)
    with pytest.raises(db.BookingError, match="prošao"):
        db.book(uid, past)
    sid = future_session(hours_from_now=24)
    db.set_session_canceled(sid, True)
    with pytest.raises(db.BookingError, match="otkazan"):
        db.book(uid, sid)


def test_the_booking_window_is_this_week_and_three_more():
    """BOOKING_WEEKS (4): the running week and three more (the owner,
    29.10.2026), week-aligned: 28 days on a Monday, 22 on a Sunday, and each
    Monday a whole week more."""
    assert config.BOOKING_WEEKS == 4
    monday, sunday, last = date(2026, 11, 2), date(2026, 11, 8), date(2026, 11, 29)
    assert db.booking_window(monday) == (monday, last)
    assert db.booking_window(sunday) == (monday, last)
    assert (last - monday).days + 1 == 28 and (last - sunday).days + 1 == 22
    assert db.booking_window(date(2026, 11, 9)) == (date(2026, 11, 9), date(2026, 12, 6))
    assert db.weeks_text(4) == "4 tjedna" and db.weeks_text(4, words=True) == "četiri tjedna"
    assert [db.weeks_text(n) for n in (1, 2, 5, 11, 21, 22)] == [
        "1 tjedan", "2 tjedna", "5 tjedana", "11 tjedana", "21 tjedan", "22 tjedna"]


def test_a_termin_on_the_windows_sunday_books_and_the_monday_after_is_refused():
    uid = make_user("ivan@test.local")                 # paid a month from today: the window is the bound
    last = db.booking_window(config.today())[1]
    sunday = db.add_oneoff_session("Grupni trening", _at(last), 60, 8, None)
    after = db.add_oneoff_session("Grupni trening", _at(last + timedelta(days=1), 7), 60, 8, None)
    db.book(uid, sunday)
    with pytest.raises(db.BookingError) as refused:
        db.book(uid, after)
    assert str(refused.value) == f"Rezervacije su moguće do {last:%-d.%-m.}, četiri tjedna unaprijed."
    assert db.user_booking_ids(uid, [sunday, after]) == {sunday}


def test_a_termin_after_dospijece_is_refused_and_the_calendar_says_until_when():
    """The paid period bounds booking as the window does (the owner: paid on
    1.4., the latest date is 8.5., the grace week included). The calendar
    shows the bound instead of letting the client hit it: a row after
    dospijeće offers nothing (no Rezerviraj; on a phone no sheet) and the
    week gets one line under its termini. Since 15.12.2026 the line says
    the plan's two dates in the member's words, Kraj ("je vrijedila do"
    from its day on) and dospijeće, the last day to pay ("Uplata najkasnije
    do"), the renewal's words after them; the month's day after dospijeće
    says the same once, in the panel, and the month's own line not again."""
    uid = make_user("ivan@test.local")
    today = config.today()
    _due(uid, today)                                   # due today: dospijeće in a week
    until = today + timedelta(days=7)
    inside = db.add_oneoff_session("Grupni trening", _at(until), 60, 8, None)
    after_day = until + timedelta(days=1)
    after = db.add_oneoff_session("Grupni trening", _at(after_day, 7), 60, 8, None)
    db.book(uid, inside)                               # the grace week's last day: on trust
    with pytest.raises(db.BookingError) as refused:
        db.book(uid, after)
    assert str(refused.value) == f"Uplata najkasnije do {until:%-d.%-m.} — za kasnije termine treba nova uplata."

    c = client_for("ivan@test.local")
    page = c.get(f"/raspored?week={after_day - timedelta(days=after_day.weekday())}&day={after_day}").text
    line = (f'<p class="hint gate-line"><span><span class="t">Članarina je vrijedila do</span> {today:%-d.%-m.%Y.} '
            f'<span class="t">Uplata najkasnije do</span> {until:%-d.%-m.%Y.} '
            '<span class="t">— za kasnije termine produlji članarinu.</span></span> '
            '<a class="btn btn-sm" href="/moja-clanarina"><span class="t">Moja članarina →</span></a></p>')
    assert page.count(line) == 1 and "Nemaš aktivnu članarinu" not in page
    assert f'action="/book/{after}"' not in page and f'data-id="{after}"' not in page   # no Rezerviraj, no sheet
    i = page.index('<span class="rt">07:00–08:00</span>')    # its phone row: plain, its places still said
    row = page[page.rindex("<div", 0, i):page.index("</div>", i)]
    assert row.startswith('<div class="sess-row">') and '<b class="ok">0</b>/8' in row
    assert "za kasnije termine" not in c.get("/raspored?view=week").text   # this week holds no termin after it

    # the month's day after dospijeće: its row plain, the same line once, no month line beside it
    page = c.get(f"/raspored?view=month&day={after_day}").text
    zone = page[page.index('<div class="day-zone" id="dan"'):page.index("</section>", page.index('id="danNaslov"'))]
    assert zone.count(line) == 1 and page.count(line) == 1 and 'class="hint month-note"' not in page
    assert f'action="/book/{after}"' not in page and f'data-id="{after}"' not in page
    assert '<div class="sess-row">' in zone and '<b class="ok">0</b>/8' in zone
    # a day inside it: no line in the panel, the month's own line under it
    page = c.get(f"/raspored?view=month&day={until}").text
    assert "za kasnije termine" not in page
    assert (f'<p class="hint month-note"><span><span class="t">Članarina je vrijedila do</span> {today:%-d.%-m.%Y.} '
            f'<span class="t">Uplata najkasnije do</span> {until:%-d.%-m.%Y.}</span></p>') in page


def test_a_payment_day_after_kraj_books_through_its_own_dospijece_and_no_further():
    """9.12.2026 ("Sljedeća uplata" after Kraj: db.set_pay_day): a plan whose
    Kraj was 10 days ago is lapsed by its own dates (dospijeće 3 days ago)
    and books nothing; its payment day set 14 days after Kraj, it runs again
    and dospijeće is that day's 7th after it. book() takes a termin up to
    it and refuses one after it with its own sentence; the weekly series
    stops at it; a training staff add outside a termin (gym_after_due)
    follows the same day; the week says it."""
    uid = make_user("ivan@test.local")
    today = config.today()
    kraj = today - timedelta(days=10)
    _due(uid, kraj)
    pay = kraj + timedelta(days=14)                    # in 4 days
    due = pay + timedelta(days=7)                      # in 11 days
    inside = db.add_oneoff_session("Grupni trening", _at(due), 60, 8, None)
    after_day = due + timedelta(days=1)
    after = db.add_oneoff_session("Grupni trening", _at(after_day, 7), 60, 8, None)
    with pytest.raises(db.MembershipRequired):
        db.book(uid, inside)                           # lapsed: no running plan
    m = db.set_pay_day(uid, "grupni", pay)
    assert (m.next_payment, m.pay_day, m.dospijece) == (kraj, pay, due)
    db.book(uid, inside)                               # dospijeće's own day
    with pytest.raises(db.BookingError) as refused:
        db.book(uid, after)
    assert str(refused.value) == f"Uplata najkasnije do {due:%-d.%-m.} — za kasnije termine treba nova uplata."
    tid, sid, day = _weekly(days_ahead=1)              # tomorrow's slot: one week more fits before dospijeće
    db.book(uid, sid)
    assert db.series_preview(uid, sid) == {"n": 1, "last": day + timedelta(days=7), "until": due}
    res = db.book_series(uid, sid)
    assert res["booked"] == [day + timedelta(days=7)] and res["until"] == due
    db.add_gym_outside(uid, due, plan="grupni")        # staff's training on dospijeće's day: counted
    with pytest.raises(db.BookingError) as refused:
        db.add_gym_outside(uid, after_day, plan="grupni")
    assert str(refused.value) == db.gym_after_due(due)
    page = client_for("ivan@test.local").get(
        f"/raspored?week={after_day - timedelta(days=after_day.weekday())}&day={after_day}").text
    # the member's words (15.12.2026): Kraj, past, and the last day to pay, the payment day's dospijeće
    assert (f'<span class="t">Članarina je vrijedila do</span> {kraj:%-d.%-m.%Y.} '
            f'<span class="t">Uplata najkasnije do</span> {due:%-d.%-m.%Y.} ') in page


def test_an_empty_termin_closes_four_hours_before_it_starts():
    """The owner (29.10.2026): no booking 4 h before the start
    (CLOSE_EMPTY_HOURS) and the termin closes itself, every kind alike; one
    booking keeps it open to anyone until it starts. A canceled termin
    stays "otkazan" (canceled wins)."""
    assert config.CLOSE_EMPTY_HOURS == 4
    uid = make_user("ivan@test.local", plans=("grupni", "individualni"))
    ana = make_user("ana@test.local")
    empty = future_session(hours_from_now=3)
    with pytest.raises(db.BookingError, match="^Termin je zatvoren.$"):
        db.book(uid, empty)
    held = future_session(hours_from_now=3)
    with db.session_scope() as s:                      # ana booked it before it would have closed
        s.add(Booking(user_id=ana, session_id=held))
    db.book(uid, held)                                 # one booking: open, three hours before too
    later = future_session(hours_from_now=4 + 1 / 60)
    db.book(uid, later)                                # 4 h 1 min ahead, nobody in it: still open
    solo = db.add_oneoff_session("Individualni trening", datetime.now(config.TZ) + timedelta(hours=3),
                                 60, 1, None, kind="individualni")
    with pytest.raises(db.BookingError, match="zatvoren"):
        db.book(uid, solo)                             # an empty 1:1 termin closes too
    gone = future_session(hours_from_now=3)
    db.set_session_canceled(gone, True)
    with pytest.raises(db.BookingError, match="otkazan"):
        db.book(uid, gone)                             # canceled wins
    assert db.user_booking_ids(uid, [empty, held, later, solo, gone]) == {held, later}


def test_is_closed_is_exact_at_four_hours():
    sid = future_session(hours_from_now=30)
    with db.session_scope() as s:
        sess = s.get(TrainingSession, sid)
    at = sess.starts_at - timedelta(hours=4)
    assert db.is_closed(sess, 0, at)                                  # four hours before: closed
    assert not db.is_closed(sess, 0, at - timedelta(seconds=1))       # a second earlier: open
    assert not db.is_closed(sess, 1, at + timedelta(hours=3, minutes=59))   # one booking: open to the start
    assert not db.is_closed(sess, 0, sess.starts_at)                  # started: "prošao", not "zatvoren"
    sess.canceled = True
    assert not db.is_closed(sess, 0, at)                              # canceled: "otkazan"


def test_the_calendar_says_zatvoreno_for_a_closed_termin():
    """A closed termin says "zatvoreno" where "otkazano" would sit, dimmed
    as a past one (.closed), never crossed out: for a client (no
    Rezerviraj, no sheet) and on the trainer's grid (his row still leads to
    the roster). A termin with a booking in it never closes."""
    make_user("trener@test.local", is_trainer=True)
    make_user("ivan@test.local")
    ana = make_user("ana@test.local")
    closed = future_session(hours_from_now=2, title="Prazan trening")
    held = future_session(hours_from_now=2, title="Zauzet trening")      # the same hour, so the same day
    with db.session_scope() as s:
        s.add(Booking(user_id=ana, session_id=held))
        day = s.get(TrainingSession, closed).starts_at.astimezone(config.TZ).date()
    week = f"/raspored?week={day - timedelta(days=day.weekday())}&day={day}"

    page = client_for("ivan@test.local").get(week).text
    i = page.index('<div class="name">Prazan trening</div>')              # the grid's card
    card = page[page.rindex('<div class="sess', 0, i):page.index('<div class="sess-row', i)]
    assert re.match(r'<div class="sess\s[^"]*\bclosed\b', card) and "canceled" not in card
    assert re.search(r'<div class="cap">\s*<span class="t">zatvoreno</span>\s*</div>', card) and f"/book/{closed}" not in card
    i = page.index('<span class="rn">Prazan trening</span>')              # the phone's row
    row = page[page.rindex('<div class="sess-row', 0, i):page.index("</div>", i)]
    assert row.startswith('<div class="sess-row closed">') and '<span><span class="t">zatvoreno</span></span>' in row
    assert f'data-id="{closed}"' not in page                     # nothing to tap
    assert 'data-state="book"' in _row(page, held) and f'action="/book/{held}"' in page   # one booking: open

    page = client_for("trener@test.local").get(week).text
    assert f'<a class="sess-row closed" href="/admin/session/{closed}">' in page
    i = page.index(f'<a class="sess-row closed" href="/admin/session/{closed}">')
    assert re.search(r'<span data-opt><span class="ed t" data-copy="raspored\.state\.closed"[^>]*>zatvoreno</span></span>',
                     page[i:page.index("</a>", i)])                       # the trainer's: the editor's span
    card = page[page.index('<div class="name">Prazan trening</div>'):]
    assert re.match(r'<div class="name">Prazan trening</div>\s*<div class="cap" data-opt>\s*'
                    r'<span class="ed t" data-copy="raspored\.state\.closed"[^>]*>zatvoreno', card)   # his: the editor's span
    assert f'<form method="get" action="/admin/session/{closed}">' in page   # his Polaznici still there
    assert page.count('data-copy="raspored.state.closed"') == 2   # its card and its row, the held one neither
                                                                 # (his: the editor's spans, the label says it too)


def test_capacity_race_no_overbooking():
    """THE invariant: 12 users grabbing 3 spots concurrently -> exactly 3 win."""
    sid = future_session(hours_from_now=24, capacity=3)
    uids = [make_user(f"u{i}.race@test.local") for i in range(12)]
    # (emails not on the allowlist — irrelevant, we book via db directly)
    results = []

    def grab(uid):
        try:
            db.book(uid, sid)
            results.append("ok")
        except db.BookingError:
            results.append("full")

    threads = [threading.Thread(target=grab, args=(u,)) for u in uids]
    for t in threads: t.start()
    for t in threads: t.join()

    assert results.count("ok") == 3, f"overbooked: {results}"
    with db.session_scope() as s:
        from sqlalchemy import func, select
        n = s.scalar(select(func.count()).select_from(Booking).where(Booking.session_id == sid))
    assert n == 3


# ---------- timetable materialization ----------

def test_materialize_is_idempotent_and_concurrent_safe():
    with db.session_scope() as s:
        s.add(SessionTemplate(title="Grupni", weekday=0, start_min=18 * 60))
    monday = config.today() + timedelta(days=(7 - config.today().weekday()))

    threads = [threading.Thread(target=db.materialize_week, args=(monday,)) for _ in range(6)]
    for t in threads: t.start()
    for t in threads: t.join()
    db.materialize_week(monday)                 # and once more

    with db.session_scope() as s:
        from sqlalchemy import func, select
        n = s.scalar(select(func.count()).select_from(TrainingSession))
    assert n == 1, f"materialized {n} sessions for one template occurrence"


def test_calendar_renders_sessions():
    make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    with db.session_scope() as s:
        s.add(SessionTemplate(title="Grupni trening", weekday=0, start_min=18 * 60))
    monday = config.today() + timedelta(days=(7 - config.today().weekday()))
    page = c.get(f"/raspored?week={monday.isoformat()}").text
    assert "Grupni trening" in page
    assert "Rezerviraj" in page


def test_trainer_sees_roster():
    make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    sid = future_session(hours_from_now=24)
    db.book(uid, sid)
    ct = client_for("trener@test.local")
    page = ct.get(f"/admin/session/{sid}").text
    assert "ivan@test.local" in page


def test_booking_error_is_visible_even_without_week_param():
    """Regression: back='/' once produced '/&error=...' — a malformed query string,
    so the refusal message silently never displayed."""
    make_user("ivan@test.local", plans=("poluindividualni",))
    sid = future_session(hours_from_now=24, capacity=1, kind="poluindividualni")
    other = make_user("ana@test.local", plans=("poluindividualni",))
    db.book(other, sid)                          # fill the only spot
    c = client_for("ivan@test.local")
    r = c.post(f"/book/{sid}", data={}, follow_redirects=False)
    loc = r.headers["location"]
    assert loc.startswith("/raspored?error="), loc   # parseable query, message shown


def test_materialize_stops_at_the_windows_last_week():
    """Week views mint the booking window's weeks (this one and three more),
    no further: a termin past it could not be booked yet."""
    from sqlalchemy import func, select
    with db.session_scope() as s:
        s.add(SessionTemplate(title="Grupni", weekday=0, start_min=18 * 60))
    first, last = db.booking_window(config.today())
    for k in range(6):
        db.materialize_week(first + timedelta(days=7 * k))
    with db.session_scope() as s:
        starts = [x.astimezone(config.TZ).date() for x in s.scalars(
            select(TrainingSession.starts_at).order_by(TrainingSession.starts_at))]
    assert starts == [first + timedelta(days=7 * k) for k in range(4)]
    assert starts[-1] == last - timedelta(days=6)


def test_materialize_clamped_to_booking_window():
    """A client walking ?week= must not mint rows for arbitrary past/future weeks."""
    with db.session_scope() as s:
        s.add(SessionTemplate(title="Grupni", weekday=0, start_min=18 * 60))
    this_monday = config.today() - timedelta(days=config.today().weekday())
    from sqlalchemy import func, select
    for monday, allowed in [
        (this_monday, True),
        (this_monday - timedelta(days=7), False),           # past week
        (this_monday + timedelta(days=7 * 60), False),      # far future
    ]:
        db.materialize_week(monday)
    with db.session_scope() as s:
        n = s.scalar(select(func.count()).select_from(TrainingSession))
    assert n == 1, f"expected only the current week materialized, got {n}"


def test_canceled_session_booking_can_be_dropped_inside_cutoff():
    """The cutoff protects the trainer's planning — meaningless once THEY canceled."""
    uid = make_user("ivan@test.local")
    sid = future_session(hours_from_now=3)      # inside the 4 h cutoff (booked before: open, as a booked one stays)
    booked(uid, sid)
    db.set_session_canceled(sid, True)
    db.cancel_booking(uid, sid)                 # must NOT raise
    assert db.user_booking_ids(uid, [sid]) == set()


def test_moje_rezervacije_x_asks_first_and_only_while_cancelling_is_allowed():
    """Each card in "Moje rezervacije" carries a ✕ that asks before it cancels
    (data-confirm → base.html's #confirmDlg), only while cancelling is allowed;
    inside the 4 h (12 h until 25.11.2026) the card says so instead. A termin
    the trainer canceled can always be removed. The week grid's Otkaži asks
    the same way."""
    from qmt.web.app import WEEKDAYS, WEEKDAYS_SHORT
    uid = make_user("ivan@test.local")
    early = future_session(hours_from_now=5, title="Grupni trening")
    late = future_session(hours_from_now=3, title="Jutarnji trening")
    gone = future_session(hours_from_now=3, title="Večernji trening")
    db.book(uid, early)
    for sid in (late, gone):                     # booked before they came inside the cutoff
        booked(uid, sid)
    db.set_session_canceled(gone, True)          # the trainer called it off

    def local(sid):
        with db.session_scope() as s:
            sess = s.get(TrainingSession, sid)
            start = sess.starts_at.astimezone(config.TZ)
            return start, start + timedelta(minutes=sess.duration_min)

    start, end = local(early)
    monday = (start.date() - timedelta(days=start.weekday())).isoformat()
    page = client_for("ivan@test.local").get(f"/raspored?week={monday}").text
    assert 'id="confirmDlg"' in page             # the dialog the forms open
    grid, mine = page.split('<h2><span class="t">Moje rezervacije</span></h2>')
    cards = {card.split('<div class="name">')[1].split("<")[0]: card
             for card in mine.split('<div class="sess')[1:]}

    card = cards["Grupni trening"]               # 5 h ahead: the ✕
    assert f'<form method="post" action="/cancel/{early}" class="unbook"' in card
    assert 'data-confirm-title="Otkazati rezervaciju?"' in card
    assert (f'data-confirm="Grupni trening, {WEEKDAYS_SHORT[start.weekday()]} {start:%-d.%-m.} '
            f'u {start:%H:%M}–{end:%H:%M}. Mjesto se oslobađa za druge."') in card
    assert 'data-confirm-cta="Otkaži rezervaciju"' in card
    assert f'<input type="hidden" name="week" value="{monday}">' in card
    assert (f'<button type="submit" class="unbook-x" aria-label="Otkaži Grupni trening '
            f'{start:%-d.%-m.} u {start:%H:%M}">✕</button>') in card
    assert "Otkazivanje do" not in card

    card = cards["Jutarnji trening"]             # 3 h ahead: no ✕, the state instead
    assert 'class="unbook"' not in card and f"/cancel/{late}" not in card
    assert '<div class="cap"><span class="t">Otkazivanje do</span> 4 h prije termina</div>' in card

    card = cards["Večernji trening"]             # canceled by the trainer: always removable
    start, end = local(gone)
    assert f'action="/cancel/{gone}" class="unbook"' in card
    assert 'data-confirm-title="Maknuti otkazani termin?"' in card
    assert 'data-confirm-cta="Makni"' in card
    assert (f'data-confirm="Večernji trening, {WEEKDAYS_SHORT[start.weekday()]} {start:%-d.%-m.} '
            f'u {start:%H:%M}–{end:%H:%M}."') in card     # no place to free up
    assert f'aria-label="Makni Večernji trening {start:%-d.%-m.} u {start:%H:%M}">✕</button>' in card

    start, _ = local(early)                      # the grid's Otkaži asks too
    form = grid[grid.index(f'action="/cancel/{early}"'):]
    form = form[:form.index("</form>")]
    assert 'data-confirm-title="Otkazati rezervaciju?"' in form
    assert (f'data-confirm="Grupni trening, {WEEKDAYS[start.weekday()].lower()} {start:%-d.%-m.} '
            f'u {start:%H:%M}. Mjesto se oslobađa za druge."') in form
    assert 'data-confirm-cta="Otkaži rezervaciju"' in form and '><span class="t">Otkaži</span></button>' in form

    # a trainer's calendar has no list, so no ✕, even with a booking of their own
    tid = make_user("trener@test.local", is_trainer=True)
    db.book(tid, early)
    assert 'class="unbook"' not in client_for("trener@test.local").get(f"/raspored?week={monday}").text


def test_malformed_week_param_falls_back():
    make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    assert c.get("/raspored?week=not-a-date").status_code == 200
    assert c.get("/raspored?week=9999-99-99").status_code == 200


def test_a_week_far_out_and_a_paket_that_is_no_number_are_no_crash():
    """?week= outside 2020-01-01 … 2100-01-01 is today's week, as a garbage
    one is (29.11.2026: 0001-01-01 and 9999-12-31 were a 500, the week
    before or after them no date), for a client and the trainer alike; the
    two ends themselves are weeks. ?paket= that is no ASCII number names no
    paket ("²".isdigit() is true and int("²") raised: a 500)."""
    make_user("ivan@test.local")
    make_user("trener@test.local", is_trainer=True)
    this = config.today() - timedelta(days=config.today().weekday())
    for who in ("ivan@test.local", "trener@test.local"):
        c = client_for(who)
        for week in ("0001-01-01", "9999-12-31", "2019-12-31", "2100-01-02"):
            r = c.get(f"/raspored?week={week}")
            assert r.status_code == 200 and f'data-week="{this.isoformat()}"' in r.text, (who, week)
        for week, monday in (("2020-01-01", "2019-12-30"), ("2100-01-01", "2099-12-28")):
            assert f'data-week="{monday}"' in c.get(f"/raspored?week={week}").text, (who, week)
    c = client_for("ivan@test.local")
    day = (config.today() + timedelta(days=7)).isoformat()
    for paket in ("²", "３", "-1", "12a"):
        r = c.get(f"/raspored?paket={paket}&skipped={day}:popunjen&booked=")
        assert r.status_code == 200 and 'id="seriesDlg"' in r.text, paket          # the skipped date, no paket
        assert "Paket od" not in r.text.split('id="seriesDlg"')[1].split("</dialog>")[0], paket
    assert 'id="seriesDlg"' not in c.get("/raspored?paket=²").text                 # nothing left out: no dialog


def test_the_booking_gate_counts_only_the_plans_that_book_termini():
    """The booking gate's line under the termini ("Nemaš aktivnu članarinu —
    bez nje rezervacija nije moguća.") asks for a plan that books termini
    (SESSION_KINDS; 29.11.2026: any running plan until then, so a member
    with only the online plan, or only prehrana, was never told)."""
    gate = "Nemaš aktivnu članarinu — bez nje rezervacija nije moguća."
    for email, plans, told in (("ivan@test.local", ("online",), True), ("ana@test.local", ("prehrana",), True),
                               ("sara@test.local", (), True), ("luka@test.local", ("individualni",), False),
                               ("marko@test.local", ("online", "grupni"), False)):
        make_user(email, plans=plans)
        assert (gate in client_for(email).get("/raspored?view=week").text) is told, plans     # the week's line


# ---------- template editing (the trainer reshapes the schedule at will) ----------

def _materialized_next_week():
    monday = config.today() + timedelta(days=(7 - config.today().weekday()))
    db.materialize_week(monday)
    return monday


def test_template_edit_recalculates_future_unbooked_sessions():
    with db.session_scope() as s:
        s.add(SessionTemplate(title="Par", kind="poluindividualni", weekday=0, start_min=18 * 60, capacity=3))
        s.flush(); tid = s.scalar(__import__("sqlalchemy").select(SessionTemplate.id))
    _materialized_next_week()
    assert db.update_template(tid, "Par novi", 1, 17 * 60, 60, 4, None, kind="poluindividualni")
    monday = _materialized_next_week()          # re-view triggers re-materialization
    with db.session_scope() as s:
        from sqlalchemy import select
        rows = s.scalars(select(TrainingSession)).all()
        assert len(rows) == 1, [r.starts_at for r in rows]
        sess = rows[0]
    assert sess.title == "Par novi" and sess.capacity == 4
    assert sess.starts_at.astimezone(config.TZ).weekday() == 1
    assert sess.starts_at.astimezone(config.TZ).hour == 17


def test_template_edit_leaves_booked_sessions_alone():
    uid = make_user("ivan@test.local")
    with db.session_scope() as s:
        s.add(SessionTemplate(title="Grupni", weekday=0, start_min=18 * 60))
        s.flush()
        from sqlalchemy import select
        tid = s.scalar(select(SessionTemplate.id))
    _materialized_next_week()
    with db.session_scope() as s:
        from sqlalchemy import select
        sid = s.scalar(select(TrainingSession.id))
    db.book(uid, sid)
    db.update_template(tid, "Grupni", 0, 19 * 60, 60, 8, None)   # move by an hour
    _materialized_next_week()
    with db.session_scope() as s:
        from sqlalchemy import select
        rows = s.scalars(select(TrainingSession).order_by(TrainingSession.starts_at)).all()
    # booked 18:00 session survives untouched; new 19:00 one materializes beside it
    assert len(rows) == 2
    assert rows[0].id == sid and rows[0].starts_at.astimezone(config.TZ).hour == 18
    assert rows[1].starts_at.astimezone(config.TZ).hour == 19
    assert db.user_booking_ids(uid, [sid]) == {sid}


def test_template_delete_prunes_unbooked_keeps_booked():
    uid = make_user("ivan@test.local")
    with db.session_scope() as s:
        s.add(SessionTemplate(title="Grupni", weekday=0, start_min=18 * 60))
        s.add(SessionTemplate(title="Jutarnji", weekday=2, start_min=7 * 60))
        s.flush()
        from sqlalchemy import select
        tids = list(s.scalars(select(SessionTemplate.id).order_by(SessionTemplate.id)))
    _materialized_next_week()
    with db.session_scope() as s:
        from sqlalchemy import select
        sid_booked = s.scalar(select(TrainingSession.id)
                              .where(TrainingSession.template_id == tids[0]))
    db.book(uid, sid_booked)
    assert db.delete_template(tids[0])   # has a booked session -> session survives
    assert db.delete_template(tids[1])   # unbooked -> session pruned
    with db.session_scope() as s:
        from sqlalchemy import select
        rows = s.scalars(select(TrainingSession)).all()
    assert len(rows) == 1 and rows[0].id == sid_booked
    assert rows[0].template_id is None   # orphaned but alive, bookings intact


def _slot_sessions(tid: int) -> list[tuple[int, date, bool]]:
    """Template `tid`'s sessions as stored: (id, its Zagreb date, canceled), by date."""
    from sqlalchemy import select
    with db.session_scope() as s:
        rows = s.scalars(select(TrainingSession).where(TrainingSession.template_id == tid)
                         .order_by(TrainingSession.starts_at)).all()
    return [(r.id, r.starts_at.astimezone(config.TZ).date(), r.canceled) for r in rows]


def test_a_cancelled_termin_survives_an_edit_and_a_pause_still_cancelled():
    """The prune never takes a cancelled termin (29.11.2026): its row is what
    keeps that date cancelled (uq_session_template_start: a week view
    materializes nothing where one stands). An edit of its slot and a pause,
    which prune the unbooked rest, leave it cancelled, and its week, viewed
    again (activated again too), gets no second termin there; until then
    the edit pruned it and the next week view made the date a live termin."""
    tid = db.add_template("Grupni", 0, 18 * 60, 60, 8, None)
    monday = _materialized_next_week()
    [(sid, day, _)] = _slot_sessions(tid)
    db.set_session_canceled(sid, True)
    assert db.update_template(tid, "Grupni večernji", 0, 18 * 60, 90, None, None)     # an edit: its title, its length
    _materialized_next_week()
    assert _slot_sessions(tid) == [(sid, day, True)]
    assert db.set_template_active(tid, False)                                        # a pause
    assert _slot_sessions(tid) == [(sid, day, True)]
    assert db.set_template_active(tid, True)                                         # and running again
    db.materialize_week(monday)
    assert _slot_sessions(tid) == [(sid, day, True)]
    make_user("ivan@test.local")
    week = client_for("ivan@test.local").get(f"/raspored?week={monday}").text
    assert week.count(f'/book/{sid}"') == 0 and len(_slot_sessions(tid)) == 1        # still one, offered to nobody


def test_a_paused_slot_takes_its_unbooked_termini_and_keeps_the_booked():
    """Pauziraj (POST /admin/templates/<id>/toggle, db.set_template_active,
    29.11.2026; until then it only flipped the flag, so the weeks already
    opened stayed bookable): the slot's future termini nobody booked are
    gone at once, as on an edit, its booked one stays, and the week views
    make none new; Aktiviraj brings them back as the weeks are viewed. The
    toggle says which: "Stavka je pauzirana. Budući termini bez rezervacija
    su uklonjeni; rezervirani ostaju." / "Stavka je ponovno aktivna."; a
    slot that is gone, the page with no word."""
    from urllib.parse import unquote
    uid = make_user("ivan@test.local")
    make_user("trener@test.local", is_trainer=True)
    ct, ci = client_for("trener@test.local"), client_for("ivan@test.local")
    tid = db.add_template("Grupni", 0, 18 * 60, 60, 8, None)
    monday = _materialized_next_week()
    after = monday + timedelta(days=7)
    db.materialize_week(after)
    [(booked_sid, booked_day, _), (free_sid, free_day, _)] = _slot_sessions(tid)
    db.book(uid, booked_sid)

    r = ct.post(f"/admin/templates/{tid}/toggle", data={"active": "0"}, follow_redirects=False)
    assert unquote(r.headers["location"]) == ("/admin?ok=Stavka je pauzirana. Budući termini bez rezervacija su "
                                              "uklonjeni; rezervirani ostaju.")
    assert _slot_sessions(tid) == [(booked_sid, booked_day, False)]
    for week in (monday, after):                                  # a client's week views: none new
        assert ci.get(f"/raspored?week={week}").status_code == 200
    assert _slot_sessions(tid) == [(booked_sid, booked_day, False)]
    assert db.user_booking_ids(uid, [booked_sid]) == {booked_sid}

    r = ct.post(f"/admin/templates/{tid}/toggle", data={"active": "1"}, follow_redirects=False)
    assert unquote(r.headers["location"]) == "/admin?ok=Stavka je ponovno aktivna."
    ci.get(f"/raspored?week={after}")
    assert [(d, c) for _, d, c in _slot_sessions(tid)] == [(booked_day, False), (free_day, False)]
    r = ct.post("/admin/templates/987654/toggle", data={"active": "0"}, follow_redirects=False)
    assert r.headers["location"] == "/admin"


def _lock_waiters() -> int:
    """How many client connections to the test database wait on a lock now
    (tests/test_programs.py's), asked afresh."""
    from sqlalchemy import text as sa_text
    with db.engine.connect() as conn:
        return conn.execute(sa_text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                                    "AND backend_type = 'client backend' AND wait_event_type = 'Lock'")).scalar_one()


def test_a_booking_in_flight_survives_an_edit_of_its_slot():
    """book() holds the termin's row FOR UPDATE while its booking is not yet
    committed. An edit of the slot (its prune, 29.11.2026: the template's
    future rows FOR UPDATE first, then a DELETE of its own) waits for it and
    then sees the booking: the termin and its booking stay. Until then one
    DELETE … NOT IN (SELECT …) read the bookings as it began, waited for the
    row, deleted it, and the cascade took the fresh booking with it."""
    import time
    from sqlalchemy import text as sa_text
    uid = make_user("ivan@test.local")
    tid = db.add_template("Grupni", 0, 18 * 60, 60, 8, None)
    _materialized_next_week()
    [(sid, day, _)] = _slot_sessions(tid)
    errors = []

    def edit():
        try:
            db.update_template(tid, "Grupni", 0, 18 * 60, 90, None, None)
        except Exception as e:                                              # pragma: no cover - reported below
            errors.append(e)

    conn = db.engine.connect()
    tx = conn.begin()
    conn.execute(sa_text("SELECT id FROM training_sessions WHERE id = :sid FOR UPDATE"), {"sid": sid})   # book()'s lock
    conn.execute(sa_text("INSERT INTO bookings (user_id, session_id) VALUES (:uid, :sid)"), {"uid": uid, "sid": sid})
    editing = threading.Thread(target=edit)
    editing.start()
    try:
        for _ in range(100):                                                # the edit waits on the termin's row
            if _lock_waiters():
                break
            time.sleep(0.05)
        assert _lock_waiters() == 1
    finally:
        tx.commit()
        conn.close()
    editing.join(timeout=10)
    assert not editing.is_alive() and not errors, errors
    assert _slot_sessions(tid) == [(sid, day, False)] and db.user_booking_ids(uid, [sid]) == {sid}
    with db.session_scope() as s:
        assert s.get(TrainingSession, sid).duration_min == 60               # booked: untouched, as ever
    assert db.get_template(tid).duration_min == 90


def test_landing_offers_only_what_the_visitor_can_actually_do():
    """A guest cannot book without an account, so while registration is open
    (the suite runs SIGNUP_MODE=invite) the landing offers the account (the
    offer cards' login window, which has the way to one), never a booking
    they'd be refused and never a member's own plans. The hero itself carries no button for
    anyone (16.10.2026)."""
    c = TestClient(app)
    r = c.get("/")                               # no login required
    assert r.status_code == 200
    # the price list is everyone's, its link in the bar alone (the night of 30.11.2026)
    assert "Pogledaj cjenik" not in r.text and r.text.count('href="/cjenik') == 1
    assert 'href="/moja-clanarina' not in r.text
    assert "/signup" in r.text                   # the account they need first
    assert "Rezerviraj termin" not in r.text     # would dead-end at the plan gate

    # calendar itself still requires auth
    r = c.get("/raspored", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login?next=/raspored"


def test_landing_hero_follows_the_membership():
    """The hero has no button for anyone since 16.10.2026 (the owner's call:
    his announcements are the first thing on the page). A member's way in is
    the offer cards' buttons, which follow the membership: the card of a plan
    he can book with leads to /raspored, a card he does not own opens its
    plan's window in place (30.11.2026; its card on /moja-clanarina until
    then)."""
    make_user("ivan@test.local", plans=("grupni",))
    make_user("ana@test.local", plans=())
    make_user("sara@test.local", plans=("online",))      # not a bookable kind
    gym_examples()

    for c in (TestClient(app), *(client_for(e) for e in ("ivan@test.local", "ana@test.local", "sara@test.local"))):
        page = c.get("/").text
        assert "cta-row" not in page and "btn-hero" not in page    # no hero button, guest or member

    gym = client_for("ivan@test.local").get("/").text.split('id="dvorana"')[1]
    assert '<a class="btn btn-sm owned" href="/raspored"' in gym              # can book: his Dvorana card
    assert 'title="Aktivna članarina"><span>✓ <span class="t">Rezerviraj termin</span> →</span></a>' in gym   # leads to the timetable

    for email in ("ana@test.local", "sara@test.local"):
        page = client_for(email).get("/").text
        assert 'href="/uplata/grupni" data-window' in page, email   # the cards' "Odaberi plan"
        assert 'href="/moja-clanarina#plan-' not in page, email
        assert "Rezerviraj termin" not in page, email    # no bookable plan


def test_the_plans_page_is_reachable_without_hunting_for_it():
    """Every plan's price is on /cjenik, a tab of its own (the night of
    30.11.2026), which sells none of them since 1.12.2026; Moja članarina
    keeps a member's own. The timetable lists no plans (18.10.2026), so a
    client with a plan running finds no plan lines and no link of their own
    there. One with no plan running keeps the booking gate's one line and
    the way to where a plan is chosen: the gym's cards on the front page."""
    make_user("ana@test.local", plans=())
    ca = client_for("ana@test.local")
    page = ca.get("/raspored?view=week").text
    assert '<a href="/moja-clanarina" class="">Moja članarina</a>' in page   # the nav tab
    assert ('<p class="hint gate-line"><span class="t">Nemaš aktivnu članarinu — bez nje rezervacija nije moguća.</span> '
            '<a class="btn btn-sm" href="/#dvorana"><span class="t">Odaberi plan →</span></a></p>') in page
    assert '<a href="/cjenik" class="">Cjenik</a>' in page
    assert "Za upis se javi treneru" not in page and "<h2>Moja članarina" not in page
    assert 'href="/moja-clanarina' not in TestClient(app).get("/").text   # never for a guest: members only

    make_user("ivan@test.local")                                  # grupni, running
    page = client_for("ivan@test.local").get("/raspored?view=week").text
    assert '<a href="/moja-clanarina" class="">Moja članarina</a>' in page
    for gone in ("<h2>Moja članarina", "Grupni trening · aktivna", 'class="mlines"', "Moja članarina →",
                 'class="hint gate-line"', "Odaberi plan →</span></a>"):
        assert gone not in page, gone

    # the trainer does not buy plans, but edits the plans' texts there: the
    # tab is in staff's member row (since 28.11.2026 the member view's bar;
    # the admin view's has none), and the account menu has no item for it
    make_user("trener@test.local", is_trainer=True, plans=())
    t = client_for("trener@test.local")
    page = t.get("/raspored?view=week").text                     # the admin view: the rosters' week
    assert 'href="/moja-clanarina"' not in page.split("</header>")[0] and 'class="hint gate-line"' not in page
    t.post("/pogled", data={"view": "member"})
    page = t.get("/raspored?view=week").text                     # the member view
    assert '<a href="/moja-clanarina" class="">Moja članarina</a>' in page and "<span>Moja članarina</span>" not in page
    assert '<a class="btn btn-sm" href="/#dvorana">' not in page   # no booking gate for him: his own line in its place
    assert page.count('class="hint gate-line"') == 1 and '<p class="hint gate-line">Admin račun ne rezervira termine.</p>' in page


def test_staffs_raspored_is_the_rosters_week_or_the_members_calendar_by_the_view():
    """A staff account's /raspored follows its view (28.11.2026, build 2 of
    roadmap/2026-11-28-admin-view-plan.md, decision A4). In the admin view
    the week with its rosters, as staff's raspored always was: each
    termin's card a "Polaznici" form and its phone row a link to its roster
    (/admin/session/<id>), no places' line on a card, no booking, no gate,
    no "Tjedan | Mjesec". In the member view the member's calendar: each
    card says its places ("1/8 mjesta"), each phone row its count with
    nothing to tap (no data-state, no chevron), no Rezerviraj (no card's
    form, no sheet), no roster's link, and one muted line of staff's own in
    the booking gate's place, "Admin račun ne rezervira termine." (no
    link); no series' offer: staff book nothing, and walk every week in
    both views (no window), and since 30.11.2026 the months too (the
    switch; the test below). The trainer
    and the owner alike. A member's calendar beside them is his: his
    Rezerviraj, his sheet, no such line."""
    make_user("trener@test.local", is_trainer=True, plans=())           # the owner, a trainer too
    make_user("coach@test.local", is_trainer=True, plans=())
    ivan = make_user("ivan@test.local")
    sid = future_session(hours_from_now=48, title="Snaga utorkom")
    db.book(ivan, sid)
    with db.session_scope() as s:
        day = s.get(TrainingSession, sid).starts_at.astimezone(config.TZ).date()
    week = f"/raspored?week={day - timedelta(days=day.weekday())}&day={day}"
    far = f"/raspored?week={day - timedelta(days=day.weekday()) + timedelta(weeks=config.BOOKING_WEEKS + 2)}"
    for email in ("coach@test.local", "trener@test.local"):
        t = client_for(email)
        page = t.get(week).text
        assert f'<form method="get" action="/admin/session/{sid}">' in page and f'href="/admin/session/{sid}"' in page
        assert f'action="/book/{sid}"' not in page and 'data-state=' not in page and 'id="sheet"' not in page
        assert 'class="hint gate-line"' not in page, email
        t.post("/pogled", data={"view": "member"})
        page = t.get(week).text
        assert f'/admin/session/{sid}' not in page and 'id="clanoviBtn"' not in page, email
        assert f'action="/book/{sid}"' not in page and 'data-state=' not in page and 'id="sheet"' not in page, email
        card = page[page.index('<div class="name">Snaga utorkom</div>'):]
        card = card[:card.index('<div class="sess-row')]
        assert re.search(r'<div class="cap">\s*<span style="color:var\(--good\); font-weight:700;">1</span>/8 mjesta\s*</div>', card), email
        i = page.index('<span class="rn">Snaga utorkom</span>')
        row = page[page.rfind('<div class="sess-row', 0, i):page.index("</div>", i)]
        assert row.startswith('<div class="sess-row">') and '<b class="ok">1</b>/8' in row and "chev" not in row, email
        assert page.count('class="hint gate-line"') == 1 and '<p class="hint gate-line">Admin račun ne rezervira termine.</p>' in page
        assert '<a class="btn btn-sm" href="/cjenik">' not in page, email
        assert '<form class="series-offer"' not in page, email
        assert "Termini se objavljuju" not in t.get(far).text, email      # every week, in this view too
        t.post("/pogled", data={"view": "admin"})
    mine = client_for("ivan@test.local").get(week).text
    assert "Admin račun ne rezervira termine." not in mine and 'id="sheet"' in mine and 'data-state="mine"' in mine


def test_plan_gate_offers_the_price_instead_of_a_dead_end():
    make_user("ana@test.local", plans=())                # no membership at all
    sid = future_session()
    ca = client_for("ana@test.local")
    r = ca.post(f"/book/{sid}", data={"week": ""}, follow_redirects=False)
    loc = r.headers["location"]
    assert "error=" in loc
    assert "cta=grupni" in loc                          # straight at that plan
    assert "javi+se+treneru" not in loc                  # the old dead end is gone
    # and the alert renders it as a button, to that plan's card and price
    assert '<a class="act" href="/cjenik#plan-grupni"><span class="t">Pogledaj cjenik →</span></a>' in ca.get(loc).text
    assert 'id="plan-grupni"' in ca.get("/cjenik").text


def test_login_returns_to_the_page_that_bounced_you():
    make_user("ivan@test.local")
    c = TestClient(app)
    r = c.post("/login", data={"email": "ivan@test.local", "password": "lozinka123",
                               "next": "/raspored"}, follow_redirects=False)
    assert r.headers["location"] == "/raspored"


def test_login_next_cannot_be_an_open_redirect():
    make_user("ivan@test.local")
    for evil in ("https://evil.example", "//evil.example", "javascript:alert(1)"):
        c = TestClient(app)
        r = c.post("/login", data={"email": "ivan@test.local", "password": "lozinka123",
                                   "next": evil}, follow_redirects=False)
        assert r.headers["location"] == "/", evil


# ---------- korisnici (every account; roles the owner's, since 7.12.2026 the list staff's) ----------

def test_owner_roster_and_trainer_grants():
    """Owner (OWNER_EMAIL account) sees all users and grants/revokes trainer.
    A mere trainer is NOT the owner: since 7.12.2026 he sees the list (the
    owner: "Lets allow him to use the Korisnici tab"), never its role
    controls, and the role's post refuses him (403) — roles are the owner's
    alone. Since 15.12.2026 (the roles, tests/test_uloge.py) the role granted
    here makes a Trener, who has no Korisnici at all (403), the post refused."""
    make_user("trener@test.local")               # email matches OWNER_EMAIL -> owner
    ivan = make_user("ivan@test.local")
    co = client_for("trener@test.local")

    page = co.get("/korisnici").text
    assert "ivan@test.local" in page and "vlasnik" in page

    # promote ivan -> he gains trainer powers
    r = co.post(f"/korisnici/{ivan}/trainer", data={}, follow_redirects=False)
    assert "ok=" in r.headers["location"]
    ci = client_for("ivan@test.local")
    assert ci.get("/admin").status_code == 200   # trainer now
    # ...but a Trener, neither the owner nor an admin: no Korisnici, the role's post refused
    assert ci.get("/korisnici").status_code == 403
    assert ci.post(f"/korisnici/{ivan}/trainer", data={}).status_code == 403

    # revoke
    r = co.post(f"/korisnici/{ivan}/trainer", data={"revoke": "1"}, follow_redirects=False)
    assert "ok=" in r.headers["location"]
    ci2 = client_for("ivan@test.local")
    assert ci2.get("/admin").status_code == 403


def test_owner_cannot_be_revoked_and_passes_trainer_gates():
    uid = make_user("trener@test.local")         # owner WITHOUT is_trainer flag
    co = client_for("trener@test.local")
    assert co.get("/admin").status_code == 200   # owner passes trainer gates
    r = co.post(f"/korisnici/{uid}/trainer", data={"revoke": "1"}, follow_redirects=False)
    assert "error=" in r.headers["location"]     # refuses to strip the owner


# ---------- članarine (membership plans gate booking) ----------

def test_booking_requires_matching_active_plan():
    uid = make_user("ivan@test.local", plans=())
    sid = future_session(hours_from_now=24)                    # kind: grupni
    with pytest.raises(db.BookingError, match="članarina"):
        db.book(uid, sid)
    db.record_payment(uid, "individualni")                     # wrong plan
    with pytest.raises(db.BookingError, match="članarina"):
        db.book(uid, sid)
    db.record_payment(uid, "grupni")
    db.book(uid, sid)                                          # now allowed


def test_plan_kinds_are_separate():
    uid = make_user("ana@test.local", plans=("rehabilitacija",))
    sid = db.add_oneoff_session("Rehabilitacija",
                                datetime.now(config.TZ) + timedelta(hours=24),
                                60, 1, None, kind="rehabilitacija")
    db.book(uid, sid)
    grupni_sid = future_session(hours_from_now=25)
    with pytest.raises(db.BookingError, match="članarina"):
        db.book(uid, grupni_sid)


def test_expired_plan_blocks_after_grace_week():
    from qmt.models import Membership
    uid = make_user("ivan@test.local")
    sid = future_session(hours_from_now=24)
    today = config.today()

    def backdate(days: int):
        with db.session_scope() as s:
            m = s.scalar(db.select(Membership).where(Membership.user_id == uid))
            m.next_payment = today - timedelta(days=days)

    backdate(8)                                  # dospijeće (grace 7d) passed
    with pytest.raises(db.BookingError, match="članarina"):
        db.book(uid, sid)
    backdate(7)                                  # dospijeće is exactly today: the plan runs...
    assert db.active_plan_kinds(uid) == {"grupni"}
    with pytest.raises(db.BookingError, match="Uplata najkasnije do"):
        db.book(uid, sid)                        # ...but tomorrow's termin is past it (29.10.2026)
    backdate(6)                                  # dospijeće tomorrow, the termin's day: on trust
    db.book(uid, sid)


def test_record_payment_date_math():
    uid = make_user("ivan@test.local", plans=())
    today = config.today()

    m = db.record_payment(uid, "grupni")         # first payment: month from today
    assert m.paid_on == today
    assert m.next_payment == db._add_month(today)
    assert m.dospijece == m.next_payment + timedelta(days=7)

    first_due = m.next_payment                   # paying early extends from the
    m2 = db.record_payment(uid, "grupni")        # due date, never shortens
    assert m2.next_payment == db._add_month(first_due)

    from qmt.models import Membership
    with db.session_scope() as s:                # lapsed past its whole month: afresh from today
        row = s.scalar(db.select(Membership).where(Membership.user_id == uid))
        row.next_payment = today - timedelta(days=40)
    m3 = db.record_payment(uid, "grupni")
    assert m3.next_payment == db._add_month(today)


def test_add_month_clamps_to_month_length():
    from datetime import date
    assert db._add_month(date(2026, 1, 31)) == date(2026, 2, 28)
    assert db._add_month(date(2026, 12, 15)) == date(2027, 1, 15)
    assert db._add_month(date(2028, 1, 31)) == date(2028, 2, 29)   # leap year


def test_clanarine_page_trainer_only_and_records_payment():
    make_user("trener@test.local", is_trainer=True, plans=())
    uid = make_user("ivan@test.local", plans=())

    c = client_for("ivan@test.local")
    assert c.get("/clanarine").status_code == 403

    ct = client_for("trener@test.local")
    assert ct.get("/clanarine").status_code == 200
    r = ct.post(f"/clanarine/{uid}/uplata", data={"plan": "grupni"},
                follow_redirects=False)
    assert r.status_code == 303 and "ok=" in r.headers["location"]
    assert db.active_plan_kinds(uid) == {"grupni"}

    r = ct.post(f"/clanarine/{uid}/ukloni", data={"plan": "grupni"},
                follow_redirects=False)
    assert r.status_code == 303
    assert db.active_plan_kinds(uid) == set()


def test_calendar_shows_membership_gate():
    make_user("ana@test.local", plans=())        # no plan at all
    future_session(hours_from_now=1)             # today, this week
    c = client_for("ana@test.local")
    page = c.get("/raspored").text
    assert "Nemaš aktivnu članarinu" in page


def test_a_members_plans_are_his_alone_and_prices_are_on_two_public_pages():
    """A member's plans and uplate are on /moja-clanarina, his alone: a
    guest who opens it is sent to log in, and no public page links to it.
    The public pages with prices are the landing (since 5.10.2026) and,
    since the night of 30.11.2026 (the owner: "Visitors too"), Cjenik, in a
    guest's bar (not on the login pages, which keep the brand alone)."""
    gym_examples()
    guest = TestClient(app)
    r = guest.get("/cjenik", follow_redirects=False)
    assert r.status_code == 200 and "€" in r.text
    r = guest.get("/moja-clanarina", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/moja-clanarina"
    for path in ("/", "/login", "/signup", "/prehrana", "/forgot"):
        page = guest.get(path).text
        assert ('href="/cjenik"' in page) == (path in ("/", "/prehrana")) and 'href="/moja-clanarina' not in page, path
        assert ("€" in page) == (path == "/"), path     # prices: the landing, nowhere else
    # since 30.11.2026 a guest has the members' buttons, which ask him to
    # log in and lead back to the plan (the owner: "If a visitor who is not
    # logged in presses the same button, he should be redirected to sign in")
    page = guest.get("/").text
    assert 'id="kontakt"' in page and page.count('data-auth="login" data-next="/?plan=') == 5
    assert page.count('<span class="t">Odaberi plan →</span></a>') == 5 and "data-window" not in page

    make_user("ana@test.local", plans=())
    assert '<span class="t">Odaberi plan →</span></a>' in client_for("ana@test.local").get("/").text   # members pick plans

    make_user("ivan@test.local")                        # default plan: grupni
    ci = client_for("ivan@test.local")
    assert "Aktivna članarina" in ci.get("/").text      # owned state on landing
    assert '<span class="chip ok"><span class="t">aktivna</span></span>' in ci.get("/moja-clanarina").text
    assert "✓ Tvoj plan" in ci.get("/cjenik").text


def shown(html: str) -> str:
    """What a reader sees of some markup: tags dropped, entities read,
    whitespace (a non-breaking space too) collapsed."""
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def test_landing_offer_is_three_cards_with_public_prices(monkeypatch):
    """The homepage answers "what do you offer and what does it cost" by itself
    (5.10.2026): cards, each with its price, visible to guests; no card
    carries the MojiMakrosi add-on (the gym's since 20.10.2026, the online
    tiers' since 21.10.2026).
    The photo above them is a link to that section. Since 15.10.2026 the
    offer is three tiers of the online plan, and the gym's two cards sit in a
    section below it."""
    gym_examples()
    page = TestClient(app).get("/").text
    offer, gym = page.split('id="usluge"')[1].split('id="dvorana"')
    assert offer.count('class="card offer') == 3 and gym.count('class="card offer') == 2
    # a Mjesečno / Godišnje switch under each row, each its own section's
    # (20.10.2026, unlinked): the tiers open on Godišnje (yearly first),
    # every card showing its yearly price, the monthly one behind it; the
    # gym on Mjesečno, the other way round. The pills keep their order.
    for section, cards, shown_, behind in ((offer, 3, "year", "month"), (gym, 2, "month", "year")):
        assert section.count('class="period"') == 1
        assert section.count(f'data-period="{behind}" hidden>') == cards
        assert section.count(f'<div class="price" data-period="{shown_}">') == cards
        assert f'data-period="{shown_}" hidden' not in section
        tab = '<button type="button" role="tab" aria-selected="{}" data-period="{}">{}</button>'
        month = tab.format(str(shown_ == "month").lower(), "month", "Mjesečno")
        year = tab.format(str(shown_ == "year").lower(), "year", "Godišnje")
        assert section.index(month) < section.index(year)
    assert page.count('<span class="featured-tag"><span class="t">Najpopularnije</span></span>') == 1   # the chip, not the CSS comment naming it
    assert '<span class="featured-tag">' in offer       # on a tier, not in the gym
    # the shop's reference prices as typed (the price slots' defaults), each
    # with its unit: no range cut to its floor any more ("od 60 €")
    assert "50 € / mjesečno" in shown(offer.split('class="card offer featured"')[0])   # QMove START
    for price in ("60–80 € / paket", "35 € / trening"):
        assert price in shown(gym), price
    read = " ".join(unescape(re.sub(r"<[^>]+>", "", gym)).split())        # the tags dropped without a space
    assert ("u dvoje ili troje 25 € / trening (Bazna cijena na 10.9.2026.: 25 €) · kineziterapija 50 € / terapija "
            "(Bazna cijena na 10.9.2026.: 50 €)") in read                            # Individualno's line, each base in brackets
    assert "od 60" not in shown(offer + gym)
    for amount, unit in (("25", "/ trening"), ("50", "/ terapija")):   # a price and its unit are held together
        assert f'<span class="t">{amount}</span>&nbsp;€&nbsp;<span class="t">{unit}</span>' in gym, amount
    # MojiMakrosi: no add-on line on any card, the tiers' gone since
    # 21.10.2026 (the owner: "lets leave out the moji makrosi out of here
    # completely"), the gym's since 20.10.2026; its two amounts, 3 € and
    # 5 €, are the prehrana plan's hint on /moja-clanarina
    dvorana = gym.split("</section>")[0]
    for section in (offer, dvorana):
        assert 'class="addon"' not in section and "MojiMakrosi" not in section
    assert '+<span class="t">5</span>' not in page and '+<span class="t">3</span>' not in page
    assert "Zoom poziv" in page                         # what the online plan includes
    assert '<a class="stage" href="#usluge"' in page and 'id="usluge"' in page
    for chip in ("Grupni", "1:1", "Rehabilitacija"):    # the photo carries no service chips any more
        assert f'<span class="tag">{chip}</span>' not in page, chip
    # each card's button opens the login window and leads back to its plan
    # (30.11.2026; "Javi nam se →" until then, "Registriraj se →" with
    # registration open to anyone: the window has both ways in then)
    for mode in ("invite", "open"):
        monkeypatch.setenv("SIGNUP_MODE", mode)
        cards = TestClient(app).get("/").text
        assert re.findall(r'data-auth="login" data-next="/\?plan=([\w-]+)"', cards) == [
            "online-start", "online-pro", "online-elite", "grupni", "individualni"], mode
        assert 'id="authSignup"' in cards, mode
    monkeypatch.setenv("SIGNUP_MODE", "invite")

    make_user("ivan@test.local")                        # owns grupni: his card says so and leads into the app
    page = client_for("ivan@test.local").get("/").text
    assert 'class="card offer mine"' in page.split('id="dvorana"')[1] and "Aktivna članarina" in page
    assert page.count('<span class="t">Odaberi plan →</span></a>') == 4   # the four he does not have (three tiers, individualno)


def test_public_prices_switch_hides_them_from_guests_only(monkeypatch):
    """PUBLIC_PRICES=off is the one-variable way back to the 28.9. rule: guests
    see the offer without a single price, members see everything."""
    assert config.prices_public()                       # the default since 5.10.2026
    gym_examples()
    monkeypatch.setenv("PUBLIC_PRICES", "off")
    assert not config.prices_public()
    page = TestClient(app).get("/").text
    assert page.count('class="card offer') == 5 and "€" not in page
    assert page.count("Cijene nakon prijave") == 5
    # no Mjesečno / Godišnje switch under either row, and no yearly price behind one
    assert 'class="period"' not in page and 'data-period="' not in page

    make_user("ana@test.local", plans=())
    page = client_for("ana@test.local").get("/").text
    assert "50 € / mjesečno" in shown(page) and "60–80 € / paket" in shown(page)   # a tier's price, a gym card's
    assert "Cijene nakon prijave" not in page
    assert page.count('class="period"') == 2            # a member gets both switches


def gym_section(page: str) -> str:
    """The landing's gym section (#dvorana), from its tag to its end."""
    return page.split('id="dvorana"')[1].split("</section>")[0]


def test_landing_gym_cards_are_rows_the_editor_adds_hides_and_prices():
    """The gym's cards are rows since 20.10.2026 (the owner: his friend adds
    offers there "just like in the announcement part"). The two the
    migration leaves print their texts, in order, two columns from 900px. A
    card the editor adds stands for no plan: its own price, the longest
    note's room under it so the prices stay level, and "Javi nam se →" for
    everyone, a member too: there is nothing in the app to buy for it. The
    columns follow the cards a visitor sees. A hidden card is on the
    editor's page only, marked off; with none shown a visitor gets no gym
    section at all, its switch and dots with it, and the editor still gets
    it (his "+ Dodaj karticu" is in it)."""
    make_user("trener@test.local", is_trainer=True, plans=())
    make_user("ivan@test.local")                        # owns grupni
    dvorana, individualno = gym_examples()
    gym = gym_section(TestClient(app).get("/").text)
    texts = [text.replace(copy.GROUP_TOKEN, "8") for example in copy.GYM_CARD_EXAMPLES
             for text in (example["title"], example["lead"], *example["points"])]
    at = [gym.index(f'<span class="t">{text}</span>') for text in texts]   # every text, in order
    assert at == sorted(at) and gym.count('class="card offer') == 2
    assert '<div class="gym-grid swipe-row" style="--cols: 2">' in gym

    third = db.add_gym_card(None).id                    # the editor's new card, priced by its own text
    for column, text in (("title", "Pilates za cure"), ("price", "40"), ("unit", "/ mjesečno"),
                         ("year_price", "400"), ("year_unit", "/ godišnje")):
        db.set_gym_card_field(third, column, text, None)
    for c in (TestClient(app), client_for("ivan@test.local")):   # a guest and a member alike
        gym = gym_section(c.get("/").text)
        assert '<div class="gym-grid swipe-row" style="--cols: 3">' in gym
        card = gym.split('class="card offer')[3]
        assert card.startswith('">') and '<h3><span class="t">Pilates za cure</span></h3>' in card   # no plan: never mine
        assert ('<div class="price" data-period="month"><b><span class="t">40</span></b>'      # the gym opens on
                '<span><span class="t">/ mjesečno</span></span></div>') in card             # its monthly price
        assert ('<div class="price" data-period="year" hidden><b><span class="t">400</span></b>'
                '<span><span class="t">/ godišnje</span></span></div>') in card
        assert "€" not in card.split('class="price-note')[0]                # typed as it is: no plan's "€"
        assert ('<p class="price-note room" aria-hidden="true">'
                '<span class="t">u dvoje ili troje</span>') in card          # Individualno's line, unseen
        assert card.count('<a class="btn btn-sm cta" href="#kontakt"><span class="t">Javi nam se →</span></a>') == 1
        assert "Odaberi plan" not in card and "owned" not in card
    member = gym_section(client_for("ivan@test.local").get("/").text)
    assert 'class="card offer mine"' in member and '✓ <span class="t">Rezerviraj termin</span> →' in member.split('class="card offer')[1]

    db.set_gym_card_shown(third, False)                 # hidden: the editor's alone, marked off
    for c in (TestClient(app), client_for("ivan@test.local")):
        gym = gym_section(c.get("/").text)
        assert "Pilates za cure" not in gym and "is-off" not in gym and "data-flag" not in gym
        assert '<div class="gym-grid swipe-row" style="--cols: 2">' in gym and gym.count('class="card offer') == 2
    gym = gym_section(client_for("trener@test.local").get("/").text)
    assert "Pilates za cure" in gym and gym.count('class="card offer') == 3
    assert f'<div class="card offer is-off" data-flag="dvorana.{third}.show">' in gym
    assert '<div class="gym-grid swipe-row" style="--cols: 2; --cols-edit: 3">' in gym   # a visitor's columns, and edit mode's

    for card_id in (dvorana, individualno):             # none shown: no section for a visitor
        db.set_gym_card_shown(card_id, False)
    for c in (TestClient(app), client_for("ivan@test.local")):
        page = c.get("/").text
        assert 'id="dvorana"' not in page and "Pilates za cure" not in page and '<span class="t">Individualno</span>' not in page
        assert page.count('class="period"') == 1 and page.count('aria-label="Kartice ponude"') == 1   # the tiers' alone
    page = client_for("trener@test.local").get("/").text                # the editor keeps it, marked off
    assert '<section class="band is-off" id="dvorana" style="padding-top:0;" data-flag-group data-period-group>' in page
    gym = gym_section(page)
    assert gym.count('<div class="card offer is-off') == 3 and 'action="/dvorana/nova"' in gym


def test_payment_ledger_accumulates_and_stats():
    make_user("trener@test.local", is_trainer=True, plans=())
    ivan = make_user("ivan@test.local", plans=())
    ct = client_for("trener@test.local")

    ct.post(f"/clanarine/{ivan}/uplata", data={"plan": "grupni", "method": "kartica"},   # a page from before 30.11.2026
            follow_redirects=False)
    ct.post(f"/clanarine/{ivan}/uplata", data={"plan": "grupni"},   # a renewal
            follow_redirects=False)

    from qmt.models import Membership, Payment
    with db.session_scope() as s:
        from sqlalchemy import select
        payments = list(s.scalars(select(Payment).where(Payment.user_id == ivan)
                                  .order_by(Payment.id)))
        memberships = list(s.scalars(select(Membership).where(Membership.user_id == ivan)))
    # ledger accumulates; membership stays a single current-cycle row
    # (how it was paid is neither asked nor read since 30.11.2026)
    assert [(p.plan, p.method) for p in payments] == [("grupni", "dvorana")] * 2
    assert len(memberships) == 1

    stats = db.payment_stats()
    assert stats["months"][0]["per_plan"]["grupni"] == 2   # current month, newest first

    # a bogus plan refused, nothing written
    r = ct.post(f"/clanarine/{ivan}/uplata", data={"plan": "bitcoin"}, follow_redirects=False)
    assert r.status_code == 400

    # statistika is OWNER-only: trainer-owner passes, a client does not
    r = ct.get("/statistika")
    assert r.status_code == 200 and "Način plaćanja" not in r.text and "gotovin" not in r.text.lower()
    assert client_for("ivan@test.local").get("/statistika").status_code == 403


def test_moja_clanarina_shows_membership_overview_and_billing_history():
    """The overview and the history moved from /profil to /moja-clanarina
    (18.10.2026); the profile keeps a way there."""
    uid = make_user("ivan@test.local", plans=("grupni",))   # 1st uplata
    db.record_payment(uid, "grupni", "kartica")             # a renewal recorded before 30.11.2026
    from qmt.models import Membership
    with db.session_scope() as s:
        from sqlalchemy import select
        m = s.scalar(select(Membership).where(Membership.user_id == uid))
        due, expiry = m.next_payment, m.dospijece

    c = client_for("ivan@test.local")
    page = c.get("/moja-clanarina").text
    assert 'id="mcPlans"' in page and "Grupni trening" in page
    assert '<span class="chip ok"><span class="t">aktivna</span></span>' in page
    assert due.strftime("%-d.%-m.%Y.") in page              # sljedeća uplata
    assert expiry.strftime("%-d.%-m.%Y.") in page           # dospijeće
    # the ledger lists BOTH uplate, and how neither was paid
    assert "Računi" in page and page.count(f'<td class="num">{db.config.today():%-d.%-m.%Y.}</td>') == 2
    said = re.sub(r"<[^>]+>", " ", page[page.index("<main"):page.index("</main>")]).lower()
    assert "gotovin" not in said and "kartic" not in said
    # an active plan is a door to what it unlocks
    assert 'href="/raspored"><span><span class="t">Rezerviraj termin' in page

    db.record_payment(uid, "online")
    page = c.get("/moja-clanarina").text
    assert 'href="/treninzi"><span><span class="t">Otvori online treninge' in page

    profil = c.get("/profil").text
    assert "Povijest plaćanja" not in profil and 'href="/moja-clanarina"' in profil


def test_profil_without_plan_points_to_moja_clanarina():
    make_user("ana@test.local", plans=())
    c = client_for("ana@test.local")
    assert 'href="/moja-clanarina"' in c.get("/profil").text
    page = c.get("/moja-clanarina").text
    assert "Nemaš aktivnu članarinu" in page
    assert "Još nema zabilježenih uplata" in page


# ---------- session quota (8/12/16 treninga a month) ----------

def test_tiered_plan_caps_bookings_per_cycle():
    uid = make_user("ivan@test.local", plans=())
    db.record_payment(uid, "grupni", sessions_per_cycle=2)       # a 2-tier keeps the test small
    s1, s2, s3 = (future_session(hours_from_now=24 * d) for d in (1, 2, 3))
    db.book(uid, s1)
    db.book(uid, s2)
    with pytest.raises(db.BookingError, match="Iskoristio"):
        db.book(uid, s3)
    u = db.cycle_usage(uid, "grupni")
    assert (u["used"], u["quota"]) == (2, 2)

    db.cancel_booking(uid, s1)                                   # a cancelled booking frees the slot
    db.book(uid, s3)
    assert db.cycle_usage(uid, "grupni")["used"] == 2

    db.set_session_canceled(s2, True)                            # a termin the trainer cancels does not count
    assert db.cycle_usage(uid, "grupni")["used"] == 1

    # the next uplata restates the tier; unlimited is NULL
    db.record_payment(uid, "grupni")
    assert db.cycle_usage(uid, "grupni") is None
    db.book(uid, future_session(hours_from_now=24 * 4))         # no cap any more


def test_unlimited_plans_are_untouched_by_quota():
    uid = make_user("ivan@test.local")                           # plain grupni, no tier
    for d in range(1, 6):
        db.book(uid, future_session(hours_from_now=24 * d))
    assert db.cycle_usage(uid, "grupni") is None
    page = client_for("ivan@test.local").get("/raspored").text
    assert "u ovom ciklusu" not in page


def test_a_termin_he_holds_says_so_before_the_paket_and_the_places():
    """A second booking of a termin he holds (a second POST, a double tap)
    says "Već si rezervirao/la ovaj termin." (29.11.2026: _refusal asks it
    right after the paid period, before the paket and the places, which his
    own booking fills): on a termin's last place, where it said "Termin je
    popunjen.", and on his paket's last trening, where it said the paket was
    spent. Another member's is "popunjen" still, another termin "paket"."""
    from urllib.parse import unquote
    held = "Već si rezervirao/la ovaj termin."
    uid, ana = (make_user(f"{n}@test.local", plans=("grupni", "poluindividualni")) for n in ("ivan", "ana"))
    last = future_session(hours_from_now=48, capacity=1, kind="poluindividualni")      # one place: his
    db.book(uid, last)
    with pytest.raises(db.BookingError, match=f"^{held}$"):
        db.book(uid, last)
    with pytest.raises(db.BookingError, match="^Termin je popunjen.$"):
        db.book(ana, last)
    r = client_for("ivan@test.local").post(f"/book/{last}", data={"week": ""}, follow_redirects=False)
    assert held in unquote(r.headers["location"]) and "popunjen" not in unquote(r.headers["location"])

    db.record_payment(ana, "grupni", sessions_per_cycle=1)              # a paket of one
    mine = future_session(hours_from_now=50)
    db.book(ana, mine)
    with pytest.raises(db.BookingError, match=f"^{held}$"):
        db.book(ana, mine)
    with pytest.raises(db.BookingError, match="^Iskoristio/la si svih 1 treninga u ciklusu"):
        db.book(ana, future_session(hours_from_now=52))
    assert db.cycle_usage(ana, "grupni")["used"] == 1


def test_cycle_is_anchored_on_the_due_date_not_the_payment():
    from qmt.models import Membership, add_month, sub_month
    m = Membership(user_id=1, plan="grupni", paid_on=date(2026, 9, 26),   # paid 10 days early
                   next_payment=date(2026, 11, 6), sessions_per_cycle=8)
    assert m.cycle_bounds(date(2026, 9, 28)) == (date(2026, 9, 6), date(2026, 10, 6))   # still the old month
    assert m.cycle_bounds(date(2026, 10, 20)) == (date(2026, 10, 6), date(2026, 11, 6))  # the month just paid
    assert m.cycle_bounds(date(2026, 11, 6)) == (date(2026, 11, 6), date(2026, 12, 6))   # booking ahead
    assert add_month(date(2026, 1, 31)) == date(2026, 2, 28) and sub_month(date(2026, 3, 31)) == date(2026, 2, 28)


# ---------- weekly series: "isti termin svaki tjedan" ----------

def _weekly(days_ahead: int = 2, capacity: int = 8, kind: str = "grupni"):
    """A weekly template whose next termin is `days_ahead` days out at 18:00,
    with that week opened: (template id, the termin's session id, its date)."""
    day = config.today() + timedelta(days=days_ahead)
    tid = db.add_template("Tjedni trening", day.weekday(), 18 * 60, 60, capacity, None, kind=kind)
    return tid, _occurrence(tid, day), day


def _occurrence(tid: int, day: date, open_week: bool = True) -> int | None:
    """Template `tid`'s session on `day`. Its week is opened first, the way a
    client viewing it would; with open_week=False it is None until something
    else (a series) has created it."""
    from sqlalchemy import select
    if open_week:
        db.materialize_week(day - timedelta(days=day.weekday()))
    starts = datetime(day.year, day.month, day.day, 18, tzinfo=config.TZ)
    with db.session_scope() as s:
        return s.scalar(select(TrainingSession.id).where(
            TrainingSession.template_id == tid, TrainingSession.starts_at == starts))


def _due(uid: int, next_payment: date, plan: str = "grupni", sessions: int | None = None):
    """Pin a plan's next_payment, so the paid period is known in any month the
    suite runs: the cycle is [next_payment − 1 mj, next_payment)."""
    from qmt.models import Membership
    with db.session_scope() as s:
        m = s.scalar(db.select(Membership).where(Membership.user_id == uid,
                                                 Membership.plan == plan))
        m.next_payment, m.sessions_per_cycle = next_payment, sessions


def _weeks(day: date, *ks: int) -> list[date]:
    return [day + timedelta(days=7 * k) for k in ks]


def _ahead(week: int, weekday: int = 2) -> int:
    """Days from today to `weekday` (0 = Monday) of the week `week` weeks
    on (0 = this one). The series runs over the booking window's weeks
    (this one and three more), so a test that counts them places its termin
    by week: next week's, and the window holds two later weeks, on any day
    the suite runs."""
    return 7 * week + weekday - config.today().weekday()


def test_series_books_the_same_slot_on_every_later_week_of_the_window_and_no_further():
    """"Isti termin svaki tjedan" books the slot on every later week of the
    booking window (the owner, 29.10.2026: all four weeks, "that is the hard
    cap"), whatever the paid period holds beyond it: from next week's termin,
    the window's third and fourth weeks, the bound its last day."""
    from sqlalchemy import func, select
    uid = make_user("ivan@test.local")
    last = db.booking_window(config.today())[1]
    tid, sid, day = _weekly(days_ahead=_ahead(1))      # next week's Wednesday
    _due(uid, last + timedelta(days=30))               # paid far past the window: the window is the bound
    db.book(uid, sid)
    with db.session_scope() as s:
        rows = s.scalar(select(func.count()).select_from(TrainingSession))

    weeks = _weeks(day, 1, 2)
    assert db.series_preview(uid, sid) == {"n": 2, "last": weeks[-1], "until": last}
    with db.session_scope() as s:                     # read-only: unopened weeks count as free
        assert s.scalar(select(func.count()).select_from(TrainingSession)) == rows

    res = db.book_series(uid, sid)
    assert res == {"booked": weeks, "skipped": [], "stopped": None, "until": last, "quota": None}
    ids = [_occurrence(tid, d, open_week=False) for d in weeks]
    assert db.user_booking_ids(uid, ids) == set(ids)
    assert _occurrence(tid, day + timedelta(days=21), open_week=False) is None   # past the window: untouched

    again = db.book_series(uid, sid)                 # twice: nothing new, and each date says why
    assert again["booked"] == [] and again["skipped"] == [(d, "već rezervirano") for d in weeks]


def test_series_stops_at_dospijece_inside_the_window():
    """The other bound: a plan whose dospijeće falls inside the window cuts
    the series there (the grace week counts, as for book()), and the
    offer's "do …" is that day."""
    uid = make_user("ivan@test.local")
    tid, sid, day = _weekly(days_ahead=_ahead(1))      # next week's Wednesday
    db.book(uid, sid)
    _due(uid, day)                                     # due that day: dospijeće a week on, inside the window
    until = day + timedelta(days=7)
    assert until < db.booking_window(config.today())[1]
    assert db.series_preview(uid, sid) == {"n": 1, "last": until, "until": until}
    res = db.book_series(uid, sid)
    assert res["booked"] == [until] and res["until"] == until and res["skipped"] == []
    assert _occurrence(tid, day + timedelta(days=14), open_week=False) is None   # past dospijeće: untouched


def test_series_skips_a_closed_date_and_says_why():
    """An offer reopened a week after its termin: this week's date is empty
    and starts within four hours, so it has closed (db.is_closed); the run
    skips it with its reason and books the window's later weeks."""
    uid = make_user("ivan@test.local")
    soon = (datetime.now(config.TZ) + timedelta(hours=2)).replace(second=0, microsecond=0)
    tid = db.add_template("Tjedni trening", soon.weekday(), soon.hour * 60 + soon.minute, 60, 8, None)
    with db.session_scope() as s:                    # the termin they booked, a week ago
        sess = TrainingSession(template_id=tid, title="Tjedni trening", kind="grupni",
                               starts_at=datetime(soon.year, soon.month, soon.day, soon.hour, soon.minute,
                                                  tzinfo=config.TZ) - timedelta(days=7))
        s.add(sess)
        s.flush()
        s.add(Booking(user_id=uid, session_id=sess.id))
        sid = sess.id
    last = db.booking_window(config.today())[1]
    res = db.book_series(uid, sid)
    assert res["skipped"] == [(soon.date(), "zatvoren")]
    assert res["booked"] == [d for d in _weeks(soon.date(), 1, 2, 3) if d <= last] and res["booked"]


def test_series_skips_full_canceled_and_held_dates_and_says_why(monkeypatch):
    monkeypatch.setattr(config, "BOOKING_WEEKS", 5)  # three later weeks after next week's termin, any day
    uid = make_user("ivan@test.local", plans=("individualni",))
    ana = make_user("ana@test.local", plans=("individualni",))
    tid, sid, day = _weekly(days_ahead=_ahead(1), capacity=1, kind="individualni")    # a weekly 1:1 slot
    _due(uid, day + timedelta(days=24), plan="individualni")
    db.book(uid, sid)
    full, canceled, held = (_occurrence(tid, d) for d in _weeks(day, 1, 2, 3))
    db.book(ana, full)                               # the one spot is ana's
    db.set_session_canceled(canceled, True)          # the trainer called it off
    db.book(uid, held)                               # booked by hand already

    res = db.book_series(uid, sid)
    assert res["booked"] == [] and res["stopped"] is None
    assert res["skipped"] == [(day + timedelta(days=7), "popunjen"),
                              (day + timedelta(days=14), "otkazan"),
                              (day + timedelta(days=21), "već rezervirano")]   # full as well, but by them
    assert db.user_booking_ids(uid, [full, canceled]) == set()


def test_series_stops_where_the_paket_runs_out(monkeypatch):
    monkeypatch.setattr(config, "BOOKING_WEEKS", 5)  # three later weeks after next week's termin, any day
    uid = make_user("ivan@test.local", plans=())
    db.record_payment(uid, "grupni", sessions_per_cycle=12)
    tid, sid, day = _weekly(days_ahead=_ahead(1))
    _due(uid, day + timedelta(days=24), sessions=12)
    db.book(uid, sid)
    for h in range(9):                               # 10 of 12 used in this cycle
        db.book(uid, db.add_oneoff_session("Grupni trening", _at(day, 7 + h), 60, 8, None))
    assert db.cycle_usage(uid, "grupni", on=day)["used"] == 10

    res = db.book_series(uid, sid)
    assert res["booked"] == _weeks(day, 1, 2) and res["stopped"] == "paket" and res["quota"] == 12
    third = _occurrence(tid, day + timedelta(days=21), open_week=False)
    assert db.user_booking_ids(uid, [third]) == set()   # the rest stays unbooked
    assert db.cycle_usage(uid, "grupni", on=day)["used"] == 12

    again = db.book_series(uid, sid)                 # their own dates are "held", not the stop
    assert again["skipped"] == [(d, "već rezervirano") for d in _weeks(day, 1, 2)]
    assert again["booked"] == [] and again["stopped"] == "paket"


def test_series_refuses_one_off_termini_missing_plans_and_slots_off_the_timetable():
    uid = make_user("ivan@test.local")
    one_off = future_session(hours_from_now=48)
    db.book(uid, one_off)
    assert db.series_preview(uid, one_off) is None
    with pytest.raises(db.BookingError, match="nema tjedni raspored"):
        db.book_series(uid, one_off)

    tid, sid, day = _weekly()
    ana = make_user("ana@test.local", plans=())     # no plan at all
    assert db.series_preview(ana, sid) is None
    with pytest.raises(db.MembershipRequired, match="članarina"):
        db.book_series(ana, sid)

    db.book(uid, sid)
    db.set_template_active(tid, False)               # the trainer switched the slot off
    assert db.series_preview(uid, sid) is None
    with pytest.raises(db.BookingError, match="više nije u tjednom rasporedu"):
        db.book_series(uid, sid)

    db.set_template_active(tid, True)                # ...or moved it a day on: the booked
    db.update_template(tid, "Tjedni trening", (day.weekday() + 1) % 7, 18 * 60, 60, 8, None)
    assert db.series_preview(uid, sid) is None       # termin stays, its old weekday is not repeated
    with pytest.raises(db.BookingError, match="više nije u tjednom rasporedu"):
        db.book_series(uid, sid)
    assert _occurrence(tid, day + timedelta(days=7), open_week=False) is None


def test_series_in_the_grace_week_stops_at_dospijece():
    """A termin on or after next_payment sits in the grace week: the series
    repeats it at most up to dospijeće, never into the month nobody paid."""
    uid = make_user("ivan@test.local")
    tid, sid, day = _weekly()
    db.book(uid, sid)
    _due(uid, day - timedelta(days=1))               # due the day before: dospijeće is day+6
    assert db.series_preview(uid, sid) is None
    assert db.book_series(uid, sid)["booked"] == []

    _due(uid, day)                                   # due that day: dospijeće is day+7
    res = db.book_series(uid, sid)
    assert res["booked"] == [day + timedelta(days=7)] and res["until"] == day + timedelta(days=7)
    assert _occurrence(tid, day + timedelta(days=14), open_week=False) is None


def test_series_reopened_late_counts_only_the_weeks_still_ahead():
    """A ?series= link reopened long after its termin: the weeks already past
    neither count nor get a session created (week views never make history)."""
    uid = make_user("ivan@test.local")
    past = config.today() - timedelta(days=9)
    tid = db.add_template("Tjedni trening", past.weekday(), 18 * 60, 60, 8, None)
    with db.session_scope() as s:                    # the termin they booked, nine days ago
        sess = TrainingSession(template_id=tid, title="Tjedni trening", kind="grupni",
                               starts_at=datetime(past.year, past.month, past.day, 18, tzinfo=config.TZ))
        s.add(sess)
        s.flush()
        s.add(Booking(user_id=uid, session_id=sess.id))
        sid = sess.id
    _due(uid, past + timedelta(days=20))             # dospijeće past+27: weeks past+7 (gone), +14 and +21
    assert db.series_preview(uid, sid) == {"n": 2, "last": past + timedelta(days=21),
                                            "until": past + timedelta(days=27)}
    assert db.book_series(uid, sid)["booked"] == _weeks(past, 2, 3)
    assert _occurrence(tid, past + timedelta(days=7), open_week=False) is None


def test_series_offer_follows_a_booking_and_runs_from_the_calendar():
    from urllib.parse import unquote
    uid = make_user("ivan@test.local")
    tid, sid, day = _weekly(days_ahead=_ahead(1))
    _due(uid, day + timedelta(days=24))
    monday = (day - timedelta(days=day.weekday())).isoformat()
    weeks = _weeks(day, 1, 2)
    c = client_for("ivan@test.local")

    r = c.post(f"/book/{sid}", data={"week": monday}, follow_redirects=False)
    loc = r.headers["location"]
    assert "ok=" in loc and loc.endswith(f"&series={sid}")      # the usual ok, plus the offer
    page = c.get(loc).text.replace("&nbsp;", " ")
    until = db.booking_window(config.today())[1]               # the window's last day: dospijeće is later
    assert f'<span class="t">Isti termin svaki tjedan do</span> {until:%-d.%-m.} — još 2 termina →' in page
    assert f'action="/book/{sid}/series"' in page
    assert page.count('class="alert ok"') == 1      # the offer IS the confirmation

    r = c.post(f"/book/{sid}/series", data={"week": monday}, follow_redirects=False)
    assert unquote(r.headers["location"]) == (f"/raspored?week={monday}&ok=Rezervirano još 2 termina: "
                                              + ", ".join(f"{d:%-d.%-m.}" for d in weeks))
    assert 'id="seriesDlg"' not in c.get(r.headers["location"]).text   # every date booked: no dialog
    ids = [_occurrence(tid, d, open_week=False) for d in weeks]
    assert db.user_booking_ids(uid, ids) == set(ids)
    loc = unquote(c.post(f"/book/{sid}/series", data={"week": monday},
                         follow_redirects=False).headers["location"])
    assert "error=Nijedan termin nije rezerviran" in loc and "(već rezervirano)" in loc
    assert loc.endswith("&skipped=" + ",".join(f"{d}:rezervirano" for d in weeks))   # nothing booked: no booked=

    # someone else's booking: no offer, and running it anyway books nothing
    ana = make_user("ana@test.local")
    ca = client_for("ana@test.local")
    assert 'class="series-offer"' not in ca.get(f"/raspored?week={monday}&series={sid}").text
    r = ca.post(f"/book/{sid}/series", data={"week": monday}, follow_redirects=False)
    assert "error=" in r.headers["location"]
    assert db.user_booking_ids(ana, ids) == set()

    # a one-off termin: the plain confirmation, exactly as before
    one = future_session(hours_from_now=30)
    page = c.get(c.post(f"/book/{one}", data={}, follow_redirects=False).headers["location"]).text
    assert '<div class="alert ok" role="status">Rezervirano ✓</div>' in page
    assert 'class="series-offer"' not in page
    for junk in ("abc", "-1", "99999999999999999999"):   # a crafted id offers nothing, never a 500
        assert c.get(f"/raspored?series={junk}").status_code == 200


def test_series_message_names_the_dates_the_skips_and_a_spent_paket():
    from qmt.web.app import _series_feedback
    d = [date(2026, 10, 18), date(2026, 10, 25), date(2026, 11, 1), date(2026, 11, 8)]
    run = {"skipped": [], "stopped": None, "until": date(2026, 11, 14), "quota": None}
    assert _series_feedback({**run, "booked": d[:3]}) == (
        "Rezervirano još 3 termina: 18.10., 25.10., 1.11.", True)
    assert _series_feedback({**run, "booked": d[:3], "skipped": [(d[3], "popunjen")]}) == (
        "Rezervirano još 3 termina: 18.10., 25.10., 1.11. — preskočeno 8.11. (popunjen)", True)
    assert _series_feedback({**run, "booked": d[:1], "stopped": "paket", "quota": 12}) == (
        "Rezervirano još 1 termin: 18.10. — paket od 12 treninga je popunjen, "
        "ostatak nije rezerviran", True)
    assert _series_feedback({**run, "booked": [], "stopped": "paket", "quota": 12}) == (
        "Nijedan termin nije rezerviran — paket od 12 treninga je popunjen.", False)


def test_series_race_for_the_last_spot_no_overbooking():
    """Six clients run their series at the same moment while one date has a
    single spot left: exactly one gets it, and nobody deadlocks (each series
    locks its dates in order)."""
    from sqlalchemy import func, select
    tid, sid, day = _weekly(days_ahead=_ahead(1), capacity=8)
    first = _occurrence(tid, day + timedelta(days=7))
    for i in range(7):                               # 7 of 8 taken
        db.book(make_user(f"f{i}.race@test.local"), first)
    racers = [make_user(f"r{i}.race@test.local") for i in range(6)]
    for u in racers:
        _due(u, day + timedelta(days=24))
    results, gate = {}, threading.Barrier(len(racers))

    def run(uid):
        gate.wait()
        results[uid] = db.book_series(uid, sid)

    threads = [threading.Thread(target=run, args=(u,)) for u in racers]
    for t in threads: t.start()
    for t in threads: t.join()

    assert len(results) == len(racers), "a series raised (deadlock?)"
    won = [u for u, r in results.items() if day + timedelta(days=7) in r["booked"]]
    assert len(won) == 1, f"overbooked: {results}"
    for u, r in results.items():
        assert r["booked"] == (_weeks(day, 1, 2) if u in won else _weeks(day, 2))
        assert r["skipped"] == ([] if u in won else [(day + timedelta(days=7), "popunjen")])
    with db.session_scope() as s:
        n = s.scalar(select(func.count()).select_from(Booking).where(Booking.session_id == first))
        rows = s.scalar(select(func.count()).select_from(TrainingSession)
                        .where(TrainingSession.template_id == tid))
    assert n == 8 and rows == 3                      # full, and no week was created twice


# ---------- auth modal + install banner (patterns.md §2, §3) ----------

def test_guest_pages_carry_the_auth_modal_and_clients_the_install_banner():
    c = TestClient(app)
    page = c.get("/prehrana").text
    assert 'id="authDlg"' in page                          # one modal, two tabs
    assert 'id="authLogin"' in page and 'id="authSignup"' in page
    assert 'data-auth="login"' in page and 'data-auth="signup"' in page
    assert 'name="next" value="/prehrana"' in page         # login returns you where you were
    assert 'id="a2hs"' not in page                         # guests are never asked to install
    assert "samo pozvani" in page                          # invite-only note under SIGNUP_MODE=invite
    # auth pages themselves send you home, never back to /login
    assert 'name="next" value="/"' in c.get("/login").text

    make_user("ivan@test.local")
    ci = client_for("ivan@test.local")
    page = ci.get("/raspored").text
    assert 'id="authDlg"' not in page                      # logged in: no modal
    assert 'id="a2hs"' in page and 'id="a2hsIos"' in page and 'id="a2hsAndroid"' in page

    make_user("trener@test.local", is_trainer=True)
    assert 'id="a2hs"' not in client_for("trener@test.local").get("/raspored").text


# ---------- /raspored on a phone: one day at a time (17.10.2026) ----------
# The day strip, the rows and the sheet are the phone's; the route decides
# which day shows (?day=), carries it through every form and redirect, and
# answers "Tvoj sljedeći termin" at the top. The browser half (one column
# visible, the strip's taps, the sheet) is tests/test_raspored_ui.py.

def _at(day: date, hour: int = 18) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=config.TZ)


def _tag(page: str, start: str) -> str:
    """The opening tag that starts with `start` (attributes may wrap lines)."""
    i = page.index(start)
    return page[i:page.index(">", i) + 1]


def _row(page: str, sid: int) -> str:
    """The phone row (a <button>) that opens the sheet for session `sid`."""
    i = page.index(f'data-id="{sid}"')
    return page[page.rfind("<button", 0, i):page.index(">", i) + 1]


NEXT = '<section class="card next-termin"'


def test_day_param_picks_the_shown_day_else_today_else_the_first_day_with_termini():
    make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    today = config.today()
    monday = today - timedelta(days=today.weekday())
    other = monday + timedelta(days=(today.weekday() + 3) % 7)      # another day of this week
    db.add_oneoff_session("Grupni trening", _at(other), 60, 8, None)   # a week with termini has a strip

    page = c.get(f"/raspored?week={monday}&day={other}").text
    assert f'data-selected="{other}"' in page
    assert 'aria-pressed="true"' in _tag(page, f'<button type="button" data-day="{other}"')
    assert 'aria-pressed="false"' in _tag(page, f'<button type="button" data-day="{today}"')
    assert 'aria-current="date"' in _tag(page, f'<button type="button" data-day="{today}"')
    strip = page[page.index('<nav class="day-strip"'):]
    assert strip[:strip.index("</nav>")].count('aria-pressed="true"') == 1

    for junk in (monday + timedelta(days=7), "nije-datum", ""):     # outside the week, garbage: today
        page = c.get(f"/raspored?week={monday}&day={junk}").text
        assert f'data-selected="{today}"' in page, junk
        assert 'aria-pressed="true"' in _tag(page, f'<button type="button" data-day="{today}"')

    nxt = monday + timedelta(days=7)                    # a week without today: its first day with termini
    db.add_oneoff_session("Grupni trening", _at(nxt + timedelta(days=2)), 60, 8, None)
    assert f'data-selected="{nxt + timedelta(days=2)}"' in c.get(f"/raspored?week={nxt}").text
    empty = monday + timedelta(days=14)                 # ...and without termini: its Monday, and no strip
    page = c.get(f"/raspored?week={empty}").text
    assert f'data-selected="{empty}"' in page and 'class="day-strip"' not in page


def test_the_strip_has_seven_days_a_dot_on_booked_ones_and_the_grid_forms_carry_their_day():
    from qmt.web.app import WEEKDAYS_SHORT
    uid = make_user("ivan@test.local")
    monday = config.today() - timedelta(days=config.today().weekday()) + timedelta(days=7)   # next week
    wed, fri = monday + timedelta(days=2), monday + timedelta(days=4)
    mine = db.add_oneoff_session("Grupni trening", _at(wed), 60, 8, None)
    free = db.add_oneoff_session("Grupni trening", _at(fri), 60, 8, None)
    db.book(uid, mine)
    page = client_for("ivan@test.local").get(f"/raspored?week={monday}").text

    strip = page[page.index('<nav class="day-strip"'):]
    strip = strip[:strip.index("</nav>")]
    assert 'aria-label="Dani u tjednu" hidden' in strip     # shown by the script only
    days = [monday + timedelta(days=i) for i in range(7)]
    tags = {d: _tag(strip, f'<button type="button" data-day="{d}"') for d in days}
    assert strip.count("<button") == 7
    for d, tag in tags.items():
        assert f'aria-label="{WEEKDAYS_SHORT[d.weekday()]} {d:%-d.%-m.}' in tag      # then his plan on that day, if any
        assert ("has-mine" in tag) == (d == wed), d          # the dot: a booking of mine that day
        assert ("is-empty" in tag) == (d not in (wed, fri)), d
    assert f'data-selected="{wed}"' in page                 # next week: its first day with termini
    assert f'data-week="{monday}"' in page

    # each grid form posts its own day; the shown-day forms (the ✕) the selected one
    grid = page[page.index('<div class="week" data-selected'):page.index('<h2><span class="t">Moje rezervacije</span></h2>')]
    form = grid[grid.index(f'action="/book/{free}"'):]
    assert f'<input type="hidden" name="day" value="{fri}">' in form[:form.index("</form>")]
    form = grid[grid.index(f'action="/cancel/{mine}"'):]
    assert f'<input type="hidden" name="day" value="{wed}">' in form[:form.index("</form>")]
    unbook = page[page.index(f'<form method="post" action="/cancel/{mine}" class="unbook"'):]
    assert f'<input type="hidden" name="day" value="{wed}" data-shown-day>' in unbook[:unbook.index("</form>")]


def test_phone_rows_open_the_sheet_for_clients_and_link_the_trainer_to_the_roster():
    tr = make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local", plans=("grupni",))
    tid, weekly, day = _weekly(days_ahead=9)                 # next week or the one after: all ahead
    monday = day - timedelta(days=day.weekday())
    one_off = db.add_oneoff_session("Jutarnji trening", _at(day, 7), 60, 8, None)
    solo = db.add_oneoff_session("Individualni trening", _at(day, 20), 60, 1, None, kind="individualni")
    db.book(uid, one_off)
    db.book(tr, weekly)                                      # the trainer's own booking changes nothing

    page = client_for("ivan@test.local").get(f"/raspored?week={monday}").text
    assert page.count('<dialog id="sheet" class="fb-modal sheet"') == 1
    row = _row(page, weekly)
    assert row.startswith('<button type="button" class="sess-row" aria-haspopup="dialog"')
    assert 'data-state="book"' in row and 'data-weekly="1"' in row and 'data-title="Tjedni trening"' in row
    assert f'data-date="{day}"' in row and 'data-time="18:00" data-end="19:00"' in row
    assert 'data-booked="1" data-capacity="8"' in row and 'data-oneonone="0"' in row
    row = _row(page, one_off)
    assert row.startswith('<button type="button" class="sess-row mine"')
    assert 'data-state="mine"' in row and 'data-weekly="0"' in row
    # no plan for a 1:1: not on his calendar (30.11.2026); with no gym plan
    # at all every termin is, a plain row that says so, nothing to tap
    assert "Individualni trening" not in page
    make_user("sara@test.local", plans=())
    none = client_for("sara@test.local").get(f"/raspored?week={monday}").text
    i = none.index('<span class="rn">Individualni trening</span>')
    assert none.rfind('<div class="sess-row">', 0, i) > none.rfind("<button", 0, i)
    assert '<span class="need"><span class="t">potrebna članarina</span></span>' in none[i:i + 300]

    page = client_for("trener@test.local").get(f"/raspored?week={monday}").text
    for sid in (weekly, one_off, solo):
        assert f'<a class="sess-row" href="/admin/session/{sid}">' in page
    assert 'id="sheet"' not in page and "sess-row mine" not in page and 'data-state=' not in page


def test_book_with_series_books_the_following_weeks_at_once():
    """The sheet's checkbox: POST /book with series=1 books the termin and
    runs the weekly repeat in one go; the alert says both and offers nothing
    more. Without it the flow is the old one (the offer in the alert)."""
    from urllib.parse import unquote
    uid = make_user("ivan@test.local")
    tid, sid, day = _weekly(days_ahead=_ahead(1))
    _due(uid, day + timedelta(days=24))
    monday = (day - timedelta(days=day.weekday())).isoformat()
    weeks = _weeks(day, 1, 2)
    c = client_for("ivan@test.local")

    r = c.post(f"/book/{sid}", data={"week": monday, "day": day.isoformat(), "series": "1"},
               follow_redirects=False)
    loc = unquote(r.headers["location"])
    assert loc == (f"/raspored?week={monday}&day={day}&ok=Rezervirano ✓ — rezervirano još 2 termina: "
                   + ", ".join(f"{d:%-d.%-m.}" for d in weeks))
    assert "series=" not in loc
    ids = [_occurrence(tid, d, open_week=False) for d in weeks]
    assert db.user_booking_ids(uid, [sid, *ids]) == {sid, *ids}
    page = c.get(loc).text
    assert 'class="series-offer"' not in page and page.count('class="alert ok"') == 1
    assert 'id="seriesDlg"' not in page                       # every date booked: the line alone

    # a termin with no weekly slot: the booking stands, the alert says why the rest did not
    one = future_session(hours_from_now=30)
    loc = unquote(c.post(f"/book/{one}", data={"series": "1"}, follow_redirects=False).headers["location"])
    assert loc == "/raspored?error=Rezervirano ✓, ali ovaj termin nema tjedni raspored."
    assert db.user_booking_ids(uid, [one]) == {one}

    # without the box: exactly the flow before, one booking and the offer
    ana = make_user("ana@test.local")
    _due(ana, day + timedelta(days=24))
    r = client_for("ana@test.local").post(f"/book/{sid}", data={"week": monday, "series": ""},
                                          follow_redirects=False)
    assert r.headers["location"].endswith(f"&series={sid}")
    assert db.user_booking_ids(ana, [sid, *ids]) == {sid}


def _dialog(page: str) -> str:
    """#seriesDlg's markup, from its tag to its end."""
    i = page.index('<dialog id="seriesDlg"')
    return page[i:page.index("</dialog>", i)]


def test_a_series_that_left_dates_out_opens_the_dialog_saying_which_and_why():
    """The owner: "a popup warning … so that the client know not all slots
    were actually booked". A run that skipped a date or ran out of its paket
    comes back with its line AND #seriesDlg (an open <dialog>, the .fb-modal
    idiom, which the page's script makes the modal), by either way in: the
    sheet's checkbox and the offer after a booking. The redirect carries
    dates and reason keys; the words are the page's."""
    from urllib.parse import unquote
    uid = make_user("ivan@test.local", plans=("individualni",))
    ana = make_user("ana@test.local", plans=("individualni",))
    tid, sid, day = _weekly(days_ahead=_ahead(1), capacity=1, kind="individualni")
    _due(uid, day + timedelta(days=24), plan="individualni")
    full, booked = _weeks(day, 1, 2)
    db.book(ana, _occurrence(tid, full))                       # the week after is ana's
    monday = (day - timedelta(days=day.weekday())).isoformat()
    c = client_for("ivan@test.local")

    loc = c.post(f"/book/{sid}", data={"week": monday, "day": day.isoformat(), "series": "1"},
                 follow_redirects=False).headers["location"]   # the sheet's checkbox
    assert unquote(loc).endswith(f"&booked={booked}&skipped={full}:popunjen")
    page = c.get(loc).text
    assert page.count('class="alert ok"') == 1                 # the line stays
    assert '<dialog id="seriesDlg" class="fb-modal series-dlg" aria-labelledby="seriesDlgTitle" open>' in page
    assert page.index('<dialog id="seriesDlg"') < page.index('<div class="week-head">')   # under the alert
    dlg = _dialog(page)
    assert shown(dlg) == (f"Nisu rezervirani svi termini Rezervirano: {booked:%-d.%-m.} "
                          f"Nije rezervirano: {full:%-d.%-m.} — termin je popunjen U redu")
    assert '<form method="dialog"><button type="submit" class="btn btn-sm" autofocus><span class="t">U redu</span></button></form>' in dlg
    assert db.user_booking_ids(uid, [sid, _occurrence(tid, booked, open_week=False)]) == \
        {sid, _occurrence(tid, booked, open_week=False)}

    # the offer's way in, and a paket that runs out: what was booked, and the paket's sentence
    petra = make_user("petra@test.local", plans=())
    db.record_payment(petra, "grupni", sessions_per_cycle=2)
    tid2, sid2, day2 = _weekly(days_ahead=_ahead(1, 4))        # next week's Friday
    _due(petra, day2 + timedelta(days=20), sessions=2)         # one cycle holds the three Fridays
    week2 = (day2 - timedelta(days=day2.weekday())).isoformat()
    cp = client_for("petra@test.local")
    assert cp.post(f"/book/{sid2}", data={"week": week2}, follow_redirects=False).headers["location"] \
        .endswith(f"&series={sid2}")                           # 1 of 2, and the offer
    loc = cp.post(f"/book/{sid2}/series", data={"week": week2}, follow_redirects=False).headers["location"]
    assert unquote(loc).endswith(f"&booked={day2 + timedelta(days=7)}&paket=2")
    page = cp.get(loc).text
    assert shown(_dialog(page)) == (f"Nisu rezervirani svi termini Rezervirano: {day2 + timedelta(days=7):%-d.%-m.} "
                                    "Paket od 2 treninga je popunjen, ostatak nije rezerviran. U redu")
    assert "Nije rezervirano" not in page

    # read strictly: dates and reason keys only; nothing booked says so; junk opens nothing
    page = c.get(f"/raspored?week={monday}&booked=nije-datum&skipped={full}:rezervirano,nije-datum:popunjen,"
                 f"{booked}:%3Cb%3E&paket=x").text
    assert shown(_dialog(page)) == (f"Nisu rezervirani svi termini Rezervirano: ništa "
                                    f"Nije rezervirano: {full:%-d.%-m.} — već imaš rezervaciju U redu")
    for junk in (f"skipped={full}:nesto", "paket=0", f"booked={booked}", "skipped=&paket=", "paket=99999"):
        assert 'id="seriesDlg"' not in c.get(f"/raspored?week={monday}&{junk}").text, junk


def test_the_sheets_checkbox_names_the_repeats_bound_per_row():
    """The phone's sheet says "Isti termin svaki tjedan do …" with the row's
    own date (data-until: the earlier of the window's last day and the
    client's dospijeće for its kind); a row whose next week falls past that
    offers no checkbox (no data-until)."""
    uid = make_user("ivan@test.local", plans=("grupni", "individualni"))
    last = db.booking_window(config.today())[1]
    tid, sid, day = _weekly(days_ahead=_ahead(1))              # grupni, next week's Wednesday
    db.add_template("Individualni trening", day.weekday(), 20 * 60, 60, 1, None, kind="individualni")
    monday = day - timedelta(days=day.weekday())
    db.materialize_week(monday)
    solo = next(r["session"].id for r in db.sessions_between(_at(day, 20), _at(day, 21)))
    _due(uid, day + timedelta(days=24))                        # grupni: paid past the window
    _due(uid, day - timedelta(days=3), plan="individualni")    # individualni: dospijeće day + 4

    page = client_for("ivan@test.local").get(f"/raspored?week={monday}&day={day}").text
    assert ('<label class="sheet-series" id="sheetSeries"><input type="checkbox" name="series" value="1"> '
            '<span><span class="t">Isti termin svaki tjedan do</span> <span id="sheetUntil"></span></span></label>') in page
    row = _row(page, sid)
    assert 'data-state="book"' in row and f'data-until="{last:%-d.%-m.}"' in row
    row = _row(page, solo)
    assert 'data-state="book"' in row and 'data-weekly="1"' in row and "data-until" not in row


def test_a_clients_weeks_end_at_the_window_and_the_trainer_walks_on():
    """A client's week navigation stops at the booking window's last week
    (no "idući tjedan", no swipe past it: data-next is empty); a week past
    it (a day of the month view, a typed ?week=) shows him nothing, with one
    line. The trainer, who plans the timetable, walks on and sees what is
    there."""
    make_user("trener@test.local", is_trainer=True)
    make_user("ivan@test.local")
    last = db.booking_window(config.today())[1]
    last_monday = last - timedelta(days=6)
    beyond = last_monday + timedelta(days=7)
    db.add_oneoff_session("Daleki trening", _at(beyond + timedelta(days=2)), 60, 8, None)
    c = client_for("ivan@test.local")

    page = c.get(f"/raspored?week={last_monday - timedelta(days=7)}").text
    assert _span(page, "Tjedan")[3] == f"/raspored?week={last_monday}"   # the arrow on
    page = c.get(f"/raspored?week={last_monday}").text
    assert _span(page, "Tjedan")[3] is None and 'data-next=""' in page
    page = c.get(f"/raspored?week={beyond}").text
    assert '<p class="hint" style="padding: 30px 0 10px;"><span class="t">Termini se objavljuju</span> 4 tjedna unaprijed.</p>' in page
    for gone in ("Daleki trening", "Ovaj tjedan nema termina.", 'class="day-strip"'):
        assert gone not in page, gone
    assert (_span(page, "Tjedan")[0], _span(page, "Tjedan")[3]) == (f"/raspored?week={last_monday}", None)

    page = client_for("trener@test.local").get(f"/raspored?week={beyond}").text
    assert "Daleki trening" in page and "objavljuju" not in page
    assert _span(page, "Tjedan")[3] == f"/raspored?week={beyond + timedelta(days=7)}"    # his walks on


def test_the_shown_day_survives_book_cancel_and_refusals():
    uid = make_user("ivan@test.local")
    sid = future_session(hours_from_now=48)
    c = client_for("ivan@test.local")
    week, day = "2026-10-19", "2026-10-21"
    for path in (f"/book/{sid}", f"/cancel/{sid}"):         # done: ok, on the same day
        loc = c.post(path, data={"week": week, "day": day}, follow_redirects=False).headers["location"]
        assert loc.startswith(f"/raspored?week={week}&day={day}&ok="), loc
    loc = c.post(f"/cancel/{sid}", data={"week": week, "day": day},     # nothing to cancel: the error, same day
                 follow_redirects=False).headers["location"]
    assert loc.startswith(f"/raspored?week={week}&day={day}&error="), loc
    for junk in ("<script>", "2026-13-45", "21.10.2026"):  # not a date: dropped, never echoed
        loc = c.post(f"/book/{sid}", data={"week": week, "day": junk}, follow_redirects=False).headers["location"]
        assert "day=" not in loc and loc.startswith(f"/raspored?week={week}&ok="), loc
        c.post(f"/cancel/{sid}", data={"week": week})
    assert db.user_booking_ids(uid, [sid]) == set()


def test_relative_day_hint():
    from qmt.web.app import _relative_day
    d = date(2026, 10, 17)
    assert [_relative_day(d + timedelta(days=n), d) for n in (0, 1, 2, 3, 4, 5, 11, 21, 22)] == [
        "danas", "sutra", "za 2 dana", "za 3 dana", "za 4 dana", "za 5 dana", "za 11 dana",
        "za 21 dan", "za 22 dana"]


def test_next_termin_card_shows_the_soonest_booking_to_clients_only():
    from qmt.web.app import WEEKDAYS_SHORT
    uid = make_user("ivan@test.local", plans=("grupni", "individualni"))
    c = client_for("ivan@test.local")
    assert NEXT not in c.get("/raspored").text              # no booking: no card, no empty state

    today = config.today()
    tomorrow, later = today + timedelta(days=1), today + timedelta(days=3)
    first = db.add_oneoff_session("Grupni trening", _at(tomorrow), 60, 8, None)
    second = db.add_oneoff_session("Individualni trening", _at(later), 60, 1, None, kind="individualni")
    db.book(uid, first)
    db.book(uid, second)

    def card(page):
        i = page.index(NEXT)
        return page[i:page.index("</section>", i)]

    page = c.get("/raspored?view=week").text                # right under the week's head, above the days
    assert page.index('<div class="week-head">') < page.index(NEXT) < page.index("data-selected=")
    nt = card(page)
    assert "Tvoj sljedeći termin" in nt and "Grupni trening" in nt and "Individualni" not in nt
    assert f"{WEEKDAYS_SHORT[tomorrow.weekday()]} {tomorrow:%-d.%-m.} · 18:00–19:00" in nt
    assert '<span class="nt-rel">sutra</span>' in nt
    assert f'<form method="post" action="/cancel/{first}" class="unbook"' in nt     # the list's ✕, asking first
    assert 'data-confirm-title="Otkazati rezervaciju?"' in nt and 'data-confirm-cta="Otkaži rezervaciju"' in nt
    assert (f'data-confirm="Grupni trening, {WEEKDAYS_SHORT[tomorrow.weekday()]} {tomorrow:%-d.%-m.} '
            'u 18:00–19:00. Mjesto se oslobađa za druge."') in nt
    mine = page.split('<h2><span class="t">Moje rezervacije</span></h2>')[1]   # a shortcut, not a split: the list keeps it
    assert f'action="/cancel/{first}" class="unbook"' in mine and f'action="/cancel/{second}"' in mine

    db.cancel_booking(uid, first)                           # the next one: in three days, 1:1
    nt = card(c.get("/raspored").text)
    assert '<span class="nt-rel">za 3 dana</span>' in nt and '<span class="tag-11">1:1</span>' in nt

    db.set_session_canceled(second, True)                   # called off by the trainer: said, and removable
    nt = card(c.get("/raspored").text)
    assert '<span class="nt-off"><span class="t">OTKAZANO</span></span>' in nt and "nt-rel" not in nt
    assert 'data-confirm-title="Maknuti otkazani termin?"' in nt and 'data-confirm-cta="Makni"' in nt

    soon = future_session(hours_from_now=3, title="Kasni trening")   # inside the 4 h: no ✕, says until when
    booked(uid, soon)
    nt = card(c.get("/raspored").text)
    assert "Kasni trening" in nt and "unbook" not in nt
    assert '<div class="nt-late"><span class="t">Otkazivanje do</span> 4 h prije termina</div>' in nt

    tid = make_user("trener@test.local", is_trainer=True)   # a trainer with a booking: no card
    db.book(tid, soon)
    assert NEXT not in client_for("trener@test.local").get("/raspored").text


# ---------- /raspored's month view (18.10.2026) ----------
# The phone's "Mjesec": the month as a grid, the paid period tinted
# (db.covered_days), my bookings dotted, every day a link to its week on that
# day. The browser half (the switch, a tap on a day, the tint's contrast) is
# tests/test_raspored_ui.py.

MONTH = '<div class="month card">'
SWITCH = '<div class="view-switch"'
MONTHS_HR = ["siječanj", "veljača", "ožujak", "travanj", "svibanj", "lipanj",
             "srpanj", "kolovoz", "rujan", "listopad", "studeni", "prosinac"]


def _days(a: date, b: date) -> set[date]:
    """Every day from a to b, inclusive."""
    return {a + timedelta(days=i) for i in range((b - a).days + 1)}


def _attrs(tag: str) -> dict:
    return dict(re.findall(r'([\w-]+)="([^"]*)"', tag))


def _day_cell(page: str, d: date) -> str:
    """The month grid's cell of day `d`, its <a> to its </a>."""
    i = page.index(f"&day={d.isoformat()}")
    start = page.rindex('<a class="mday', 0, i)
    return page[start:page.index("</a>", i)]


def test_the_month_opens_the_page_and_its_days_carry_a_busy_bar_and_counts():
    """5.12.2026, the owner: "on raspored the monthly view like this is the
    default view opened" and, of its empty days, his choice "Busy bar":
    /raspored opens on the month (the week when a week, a day or ?view=week
    is asked); a day with termini carries a bar the share of its places
    taken, and lines (shown from 861px) of how many termini and how many
    still open, a past day none of the second; staff read the bookings. A
    member sees the termini of his own gym plans (and any he holds), one
    with none sees them all, as their week; a canceled termin counts
    nowhere; a day without one has no bar."""
    today = config.today()
    day = today + timedelta(days=2)
    month = f"?view=month&month={day:%Y-%m}"
    ivan = make_user("ivan@test.local", plans=("grupni",))
    make_user("sara@test.local", plans=())
    make_user("trener@test.local", is_trainer=True)
    db.set_group_size(8, None)
    group = db.add_oneoff_session("Grupni trening", _at(day, 9), 60, None, None)
    db.add_oneoff_session("Reformer", _at(day, 10), 60, 1, None, kind="reformer")
    gone = db.add_oneoff_session("Grupni trening", _at(day, 11), 60, None, None)
    db.set_session_canceled(gone, True)
    db.book(ivan, group)
    db.book(make_user("ana@test.local", plans=("grupni",)), group)
    ci = client_for("ivan@test.local")
    assert MONTH in ci.get("/raspored").text and MONTH not in ci.get(f"/raspored?week={today}").text
    assert MONTH not in ci.get("/raspored?view=week").text and MONTH not in ci.get(f"/raspored?day={today}").text
    cell = _day_cell(ci.get("/raspored" + month).text, day)
    assert 'style="width:25%"' in cell and "mline" not in cell and "slobod" not in cell     # the bar alone (5.12.2026)
    assert "mine" in cell and cell.split('aria-label="', 1)[1].split('"', 1)[0].endswith(", popunjeno 25 %")
    cell = _day_cell(client_for("sara@test.local").get("/raspored" + month).text, day)
    assert 'style="width:22%"' in cell and "mline" not in cell
    cell = _day_cell(client_for("trener@test.local").get("/raspored" + month).text, day)
    assert 'class="mbar"' in cell and "mline" not in cell and "prijav" not in cell
    empty = day + timedelta(days=1)                                   # no termin that day
    assert 'class="mbar"' not in _day_cell(ci.get(f"/raspored?view=month&month={empty:%Y-%m}").text, empty)


def test_the_month_makes_the_window_s_termini_in_one_statement_as_the_week_would():
    """db.materialize_weeks: every active template's termin in each week of
    the booking window among the Mondays given (none outside it), the same
    rows the week's view makes, again nothing new, in one INSERT."""
    from sqlalchemy import event, func, select

    with db.session_scope() as s:
        s.add(SessionTemplate(title="Grupni", weekday=0, start_min=18 * 60))
        s.add(SessionTemplate(title="Reformer", kind="reformer", weekday=3, start_min=9 * 60, capacity=1))
    first, last = db.booking_window(config.today())
    mondays = [first + timedelta(days=7 * w) for w in range(-1, config.BOOKING_WEEKS + 2)]
    seen = []
    listener = lambda *args: seen.append(args[2])
    event.listen(db.engine, "before_cursor_execute", listener)
    try:
        db.materialize_weeks(mondays)
    finally:
        event.remove(db.engine, "before_cursor_execute", listener)
    assert sum(sql.lstrip().upper().startswith("INSERT") for sql in seen) == 1

    def count():
        with db.session_scope() as s:
            return s.scalar(select(func.count()).select_from(TrainingSession))

    assert count() == 2 * config.BOOKING_WEEKS
    with db.session_scope() as s:
        starts = sorted(s.scalars(select(TrainingSession.starts_at)))
    assert first <= starts[0].astimezone(config.TZ).date() and starts[-1].astimezone(config.TZ).date() <= last
    for w in range(config.BOOKING_WEEKS):
        db.materialize_week(first + timedelta(days=7 * w))
    db.materialize_weeks(mondays)
    assert count() == 2 * config.BOOKING_WEEKS


def _month_cells(page: str) -> list[dict]:
    """The grid's cells in order: the <a>'s attributes, its classes as a set
    and its day (data-day; the day its link opens under the month since
    15.12.2026, its week until then)."""
    cells = []
    for tag in re.findall(r'<a class="mday[^>]*>', page):
        a = _attrs(tag)
        a["classes"], a["day"] = set(a["class"].split()), date.fromisoformat(a["data-day"])
        cells.append(a)
    return cells


def _day_href(d: date, shown: date) -> str:
    """A month's day's link (15.12.2026): the month with that day open, at
    the card's top (#mjesec); another month's day keeps the grid shown
    (`shown`, its 1st) with month=."""
    return f"/raspored?view=month{'' if d.month == shown.month else f'&month={shown:%Y-%m}'}&day={d}#mjesec"


def _span(page: str, what: str) -> tuple:
    """An interval between its two arrows (a phone's "Tjedan", the
    "Mjesec"): (the left one's address, its name, the interval, the right
    one's address, its name), None twice for an arrow with nowhere to go."""
    nav = page[page.index(f'aria-label="{what}">'):]
    nav = nav[:nav.index("</nav>")]
    said = re.search(r'<span class="span">([^<]+)</span>', nav)
    ends = []
    for part in (nav[:said.start()], nav[said.end():]):
        a = re.search(r'<a class="go" href="([^"]+)" aria-label="([^"]+)" title="([^"]+)"><svg', part)
        assert a or '<span class="go"></span>' in part, part
        assert not a or a[2] == a[3], part
        ends.append((unescape(a[1]), a[2]) if a else (None, None))
    return *ends[0], said[1], *ends[1]


def _switch(page: str) -> dict:
    """The two views' icons: {"week" | "month": (href, "true" when it is the current page)}."""
    i = page.index(SWITCH)
    links = [_attrs(t) for t in re.findall(r"<a [^>]*>", page[i:page.index("</div>", i)])]
    return {a["data-view"]: (a["href"], "true" if a.get("aria-current") == "page" else "false") for a in links}


def _covered(paid: tuple[date, date], grace: tuple[date, date]) -> dict[date, str]:
    """covered_days' answer for one plan: its paid days and its grace week."""
    return {**dict.fromkeys(_days(*paid), "active"), **dict.fromkeys(_days(*grace), "grace")}


def test_covered_days_are_the_paid_periods_and_the_grace_weeks_of_the_plans_that_book_termini(monkeypatch):
    """Paid days "active" (green), next_payment through dospijeće "grace"
    (amber, 30.11.2026); a day one plan pays for and another owes is
    "active": amber only where no plan has paid."""
    monkeypatch.setattr(config, "today", lambda: date(2026, 10, 18))
    autumn = (date(2026, 8, 1), date(2026, 12, 31))
    uid = make_user("ivan@test.local")                           # grupni
    _due(uid, date(2026, 10, 25))                                # cycle 25.9.–24.10., dospijeće 1.11.
    assert db.covered_days(uid, *autumn) == _covered((date(2026, 9, 25), date(2026, 10, 24)),
                                                     (date(2026, 10, 25), date(2026, 11, 1)))
    assert db.covered_days(uid, date(2026, 10, 20), date(2026, 10, 26)) == _covered(
        (date(2026, 10, 20), date(2026, 10, 24)), (date(2026, 10, 25), date(2026, 10, 26)))   # only the days asked for
    _due(uid, date(2026, 10, 15))                                # the grace week: the paid month stays in
    assert db.covered_days(uid, *autumn) == _covered((date(2026, 9, 15), date(2026, 10, 14)),
                                                     (date(2026, 10, 15), date(2026, 10, 22)))
    _due(uid, date(2026, 10, 1))                                 # lapsed on 8.10.: its last period, nothing after
    assert db.covered_days(uid, *autumn) == _covered((date(2026, 9, 1), date(2026, 9, 30)),
                                                     (date(2026, 10, 1), date(2026, 10, 8)))
    _due(uid, date(2026, 12, 20))                                # paid a month ahead: from the cycle today is in
    assert db.covered_days(uid, *autumn) == _covered((date(2026, 9, 20), date(2026, 12, 19)),
                                                     (date(2026, 12, 20), date(2026, 12, 27)))

    ana = make_user("ana@test.local", plans=("online", "prehrana"))   # no termin to hold a day
    assert db.covered_days(ana, *autumn) == {}

    both = make_user("petra@test.local", plans=("grupni", "individualni"))
    _due(both, date(2026, 9, 1))                                 # grupni: 1.8.–8.9., lapsed
    _due(both, date(2026, 11, 5), plan="individualni")           # individualni: 5.10.–12.11.
    assert db.covered_days(both, *autumn) == {
        **_covered((date(2026, 8, 1), date(2026, 8, 31)), (date(2026, 9, 1), date(2026, 9, 8))),
        **_covered((date(2026, 10, 5), date(2026, 11, 4)), (date(2026, 11, 5), date(2026, 11, 12)))}
    _due(both, date(2026, 11, 1))                                # grupni due inside individualni's paid days, until 5.11.
    assert db.covered_days(both, *autumn) == _covered((date(2026, 10, 1), date(2026, 11, 4)),
                                                      (date(2026, 11, 5), date(2026, 11, 12)))


def test_the_days_to_a_later_payment_day_are_green_and_its_grace_week_amber(monkeypatch):
    """9.12.2026: the days from Kraj to a payment day staff set after it are
    covered by arrangement, not paid: "active" (green) as the paid month
    before them; amber from the payment day through dospijeće, its 7th day
    after; nothing after it. Back on Kraj, the days as before."""
    monkeypatch.setattr(config, "today", lambda: date(2026, 10, 18))
    autumn = (date(2026, 8, 1), date(2026, 12, 31))
    uid = make_user("ivan@test.local")
    _due(uid, date(2026, 10, 15))                                # Kraj 15.10., the cycle 15.9.–14.10.
    db.set_pay_day(uid, "grupni", date(2026, 10, 29))            # the payment day 14 days after it
    assert db.covered_days(uid, *autumn) == _covered((date(2026, 9, 15), date(2026, 10, 28)),
                                                     (date(2026, 10, 29), date(2026, 11, 5)))
    db.set_pay_day(uid, "grupni", date(2026, 10, 15))
    assert db.covered_days(uid, *autumn) == _covered((date(2026, 9, 15), date(2026, 10, 14)),
                                                     (date(2026, 10, 15), date(2026, 10, 22)))


def test_month_view_tints_the_paid_period_dots_my_bookings_and_opens_every_day_under_it():
    """Since 15.12.2026 a day opens its termini under the month, its link
    the month with that day (a day's week until then): the day open is
    pressed (aria-pressed, a button's), today the date (aria-current)."""
    from qmt.models import add_month, sub_month
    from qmt.web.app import WEEKDAYS_SHORT
    uid = make_user("ivan@test.local", plans=("grupni", "online"))
    today = config.today()
    due = today + timedelta(days=10)
    _due(uid, due)                                               # grupni: sub_month(due) … due + 7 (dospijeće)
    paid, grace = _days(sub_month(due), due - timedelta(days=1)), _days(due, due + timedelta(days=7))
    booked = (today + timedelta(days=2), today + timedelta(days=9))
    for d in booked:
        db.book(uid, db.add_oneoff_session("Grupni trening", _at(d), 60, 8, None))
    c = client_for("ivan@test.local")

    def check(page: str, first: date):
        """The grid of `first`'s month: Monday-first weeks of seven, every
        cell's states and link, the label and the month links."""
        grid = page[page.index(MONTH):page.index('<div class="month-legend')]
        weeks = grid.split('<div class="mweek">')[1:]
        assert weeks and all(w.count('<a class="mday') == 7 for w in weeks)
        cells = _month_cells(page)
        days = [x["day"] for x in cells]
        last = add_month(first) - timedelta(days=1)
        assert len(days) == 7 * len(weeks) and all(b - a == timedelta(days=1) for a, b in zip(days, days[1:]))
        assert days[0].weekday() == 0 and first - timedelta(days=6) <= days[0] <= first
        assert days[-1].weekday() == 6 and last <= days[-1] <= last + timedelta(days=6)
        for x in cells:
            d, cls = x["day"], x["classes"]
            inside = d.month == first.month
            assert x["href"] == _day_href(d, first) and x["role"] == "button", x
            # today's month opens on today, another month on no day
            assert x["aria-pressed"] == ("true" if d == today and first == today.replace(day=1) else "false"), x
            # a past day's number reads as any of its month; since 5.12.2026
            # "past" fades only its bar and lines (calendar.html)
            assert ("other" in cls) != inside and ("past" in cls) == (d < today), x
            assert ("today" in cls) == (d == today) == (x.get("aria-current") == "date"), x
            assert ("covered" in cls) == (d in paid), x                  # another month's too (the night of 30.11.2026)
            assert ("grace" in cls) == (d in grace), x
            assert ("mine" in cls) == (inside and d in booked), x
            assert re.sub(r", popunjeno [0-9]+ %$", "", x["aria-label"]) == (f"{WEEKDAYS_SHORT[d.weekday()]} {d:%-d.%-m.}"
                                       + (", danas" if d == today else "")
                                       + (", članarina aktivna" if "covered" in cls else "")
                                       + (", uplata dospijeva" if "grace" in cls else "")
                                       + (", rezervacija" if "mine" in cls else "")), x
        # the month between its two arrows, no words (30.11.2026)
        assert _span(page, "Mjesec") == (f"/raspored?view=month&month={sub_month(first):%Y-%m}", "Prošli mjesec",
                                         f"{MONTHS_HR[first.month - 1].capitalize()} {first.year}.",
                                         f"/raspored?view=month&month={add_month(first):%Y-%m}", "Idući mjesec")
        assert 'href="/raspored?view=month"' not in page and 'class="week-nav"' not in page
        return cells

    first = today.replace(day=1)
    page = c.get("/raspored?view=month").text
    cells = check(page, first)
    assert sum("today" in x["classes"] for x in cells) == 1
    # grupni's two dates (online books nothing), Kraj ahead: "vrijedi do" it (15.12.2026)
    assert (f'<p class="hint month-note"><span><span class="t">Članarina vrijedi do</span> {due:%-d.%-m.%Y.} '
            f'<span class="t">Uplata najkasnije do</span> {due + timedelta(days=7):%-d.%-m.%Y.}</span></p>') in page
    legend = page[page.index('<div class="month-legend'):]
    legend = legend[:legend.index("</div>")]
    assert all(t in legend for t in ("članarina aktivna", "uplata dospijeva", "tvoja rezervacija", "danas"))
    assert legend.index("sw-covered") < legend.index("sw-grace") < legend.index("sw-mine")
    # the week's days carry the same colours (30.11.2026), and say so
    for day, cls, words in ((due - timedelta(days=1), "covered", ", članarina aktivna"), (due, "grace", ", uplata dospijeva"),
                            (due + timedelta(days=7), "grace", ", uplata dospijeva"), (due + timedelta(days=8), "", "")):
        db.add_oneoff_session("Grupni trening", _at(day, 7), 60, 8, None)       # a week with a termin has its strip
        week = c.get(f"/raspored?week={day}").text
        tag = _tag(week, f'<button type="button" data-day="{day}"')
        assert {"covered", "grace"} & set(_attrs(tag)["class"].split()) == ({cls} if cls else set()), (day, tag)
        assert _attrs(tag)["aria-label"] == f"{WEEKDAYS_SHORT[day.weekday()]} {day:%-d.%-m.}{words}", tag
        # the desktop's column heads too (that night), their words for a screen reader
        col = re.search(rf'<div class="day-col [^"]*" data-day="{day}">', week).group()
        assert {"covered", "grace"} & set(_attrs(col)["class"].split()) == ({cls} if cls else set()), (day, col)
        head = week[week.index(col):].split("</div>", 1)[0]
        assert head.endswith(f'{day:%-d.%-m.}' + (f'<span class="st-sr">{words}</span>' if words else "") + "</span>"), head
    # the page is the month: no week buttons, grid or strip; the switch in
    # the head, the next termin under it, the month, its day under it (and
    # since 15.12.2026 the sheet its rows open), "Moje rezervacije" below
    # (and no "Moja članarina" block between any more: /moja-clanarina
    # holds the plans)
    for gone in ('aria-label="Tjedan">', 'data-selected="', 'class="day-strip"',
                 "<h2>Moja članarina", 'class="hint gate-line"'):
        assert gone not in page, gone
    assert page.index(SWITCH) < page.index(NEXT) < page.index(MONTH) < page.index('<div class="day-zone" id="dan"') \
        < page.index('<h2><span class="t">Moje rezervacije</span></h2>') < page.index('<dialog id="sheet"')
    monday = today - timedelta(days=today.weekday())
    assert _switch(page) == {"week": (f"/raspored?week={monday}&day={today}", "false"),
                             "month": (f"/raspored?view=month&month={today:%Y-%m}", "true")}

    later = add_month(first)                                     # next month: the week's icon leads to its 1st
    page = c.get(f"/raspored?view=month&month={later:%Y-%m}").text
    dots = [x["day"] for x in cells + check(page, later) if "mine" in x["classes"]]
    assert dots and set(dots) <= set(booked)                     # each booking shows in its own month
    assert _switch(page)["week"] == (f"/raspored?week={later - timedelta(days=later.weekday())}&day={later}", "false")

    page = c.get("/raspored?view=month&month=2027-01").text      # over the year's edge
    assert _span(page, "Mjesec")[2] == "Siječanj 2027."
    assert "month=2026-12" in page and "month=2027-02" in page
    this = f"{MONTHS_HR[today.month - 1].capitalize()} {today.year}."
    for junk in ("", "nije-mjesec", "2026-13", "2026-1", "2026-10-05", "0001-01", "9999-12"):   # today's month
        page = c.get(f"/raspored?view=month&month={junk}").text
        assert _span(page, "Mjesec")[2] == this, junk


def test_month_view_without_a_plan_tints_nothing_and_points_to_the_plans():
    """Since 15.12.2026 with a day open (today's month) the day says it as
    the week does, under its termini, and the month's own line is not said
    twice; a month with no day open keeps the month's line."""
    from qmt.models import add_month
    make_user("ana@test.local", plans=())                        # no plan at all (sara in the demo)
    c = client_for("ana@test.local")
    page = c.get("/raspored?view=month").text
    cells = _month_cells(page)
    assert len(cells) >= 28 and not any("covered" in x["classes"] for x in cells)
    gate = ('<p class="hint gate-line"><span class="t">Nemaš aktivnu članarinu — bez nje rezervacija nije moguća.</span> '
            '<a class="btn btn-sm" href="/#dvorana"><span class="t">Odaberi plan →</span></a></p>')
    note = ('<p class="hint month-note"><span class="t">Nemaš aktivnu članarinu za treninge u dvorani.</span> '
            '<a class="act" href="/#dvorana"><span class="t">Odaberi plan →</span></a></p>')
    assert page.count(gate) == 1 and note not in page and page.index('id="danNaslov"') < page.index(gate)
    page = c.get(f"/raspored?view=month&month={add_month(config.today().replace(day=1)):%Y-%m}").text
    assert 'id="danNaslov"' not in page and gate not in page and page.count(note) == 1
    assert "Članarina vrijedi do" not in page


def test_the_two_views_are_icons_for_clients_and_staff_alike():
    """The week and the month, two icons with no word of their own
    (30.11.2026, the owner: "the [Mjesec] and [Tjedan] text should be
    removed with an appropriate button layout"; their names are aria-labels)
    in the head beside the title, for a member and, since that day, for
    staff in both their views: their month is the days alone, today's
    ringed, each opening its week; no tint, no dot, no note of a membership,
    whatever rows the account holds. The week's interval stands between its
    two arrows, above the days, at every width since that night (the
    desktop's three buttons went); a member's last week has no arrow on."""
    tr_id = make_user("trener@test.local", is_trainer=True)              # a grupni of its own: it means nothing
    uid = make_user("ivan@test.local")
    today = config.today()
    monday = today - timedelta(days=today.weekday())
    other = monday + timedelta(days=(today.weekday() + 3) % 7)   # another day of this week
    db.add_oneoff_session("Grupni trening", _at(other), 60, 8, None)
    db.book(uid, future_session(hours_from_now=30))              # the next-termin card

    page = client_for("ivan@test.local").get(f"/raspored?week={monday}&day={other}").text
    assert _switch(page) == {"week": (f"/raspored?week={monday}&day={other}", "true"),
                             "month": (f"/raspored?view=month&month={other:%Y-%m}", "false")}
    # in the head, the next-termin card under it, then the interval, the
    # days and the week
    assert page.index('<h1><span class="t">Raspored') < page.index(SWITCH) < page.index(NEXT) \
        < page.index('<nav class="span-nav week-span"') < page.index('<nav class="day-strip"') < page.index('data-selected="')
    assert MONTH not in page
    head = page[page.index(SWITCH):]
    head = head[:head.index("</div>")]
    assert re.sub(r"<[^>]+>", "", head).strip() == "" and head.count("<svg") == 2       # no word in them
    assert re.findall(r'aria-label="([^"]+)" title="([^"]+)"', head) == [("Tjedni prikaz",) * 2, ("Mjesečni prikaz",) * 2]
    sunday = monday + timedelta(days=6)
    assert _span(page, "Tjedan") == (f"/raspored?week={monday - timedelta(days=7)}", "Prošli tjedan",
                                     f"{monday:%-d.%-m.} – {sunday:%-d.%-m.%Y.}",
                                     f"/raspored?week={monday + timedelta(days=7)}", "Idući tjedan")
    last_monday = db.booking_window(today)[1] - timedelta(days=6)
    assert _span(client_for("ivan@test.local").get(f"/raspored?week={last_monday}").text, "Tjedan")[3:] == (None, None)

    db.book(tr_id, future_session(hours_from_now=30))                    # its own booking draws no dot
    tr = client_for("trener@test.local")
    for view in ("admin", "member"):
        tr.post("/pogled", data={"view": view})
        # 5.12.2026: the month opens it; since 15.12.2026 the admin view's opens on the week
        opened = tr.get("/raspored").text
        assert (MONTH in opened) == (view == "member") and ('data-selected="' in opened) == (view == "admin"), view
        page = tr.get("/raspored?view=week").text
        assert _switch(page)["week"][1] == "true" and MONTH not in page and 'data-selected="' in page, view
        assert _span(page, "Tjedan")[3] == f"/raspored?week={monday + timedelta(days=7)}", view
        assert _span(tr.get(f"/raspored?week={last_monday}").text, "Tjedan")[3] == \
            f"/raspored?week={last_monday + timedelta(days=7)}", view        # staff walk on
        page = tr.get(f"/raspored?view=month&month={today:%Y-%m}").text
        assert _switch(page) == {"week": (f"/raspored?week={monday}&day={today}", "false"),
                                 "month": (f"/raspored?view=month&month={today:%Y-%m}", "true")}, view
        cells = _month_cells(page)
        assert len(cells) % 7 == 0 and len(cells) >= 28 and 'data-selected="' not in page, view
        assert not [x for x in cells if {"covered", "grace", "mine"} & set(x["classes"])], view
        strip = [set(_attrs(tag)["class"].split()) for tag in re.findall(r'<button type="button" data-day="[^>]*>',
                                                                        tr.get("/raspored?view=week").text)]
        assert strip and not [s for s in strip if s & {"covered", "grace"}], view
        assert [x["day"] for x in cells if "today" in x["classes"]] == [today], view
        assert all(x["href"] == _day_href(x["day"], today.replace(day=1)) for x in cells), view   # 15.12.2026
        # every word of the legend, staff's too, though their own month has no tint and no dot
        # (7.12.2026, the owner, who saw their two words: "Can we add the same legend from this
        # image, even if the user does not have a subscription")
        legend = page[page.index('<div class="month-legend'):]
        legend = legend[:legend.index("</div>")]
        order = [legend.index(sw) for sw in ("sw-covered", "sw-grace", "sw-mine", "sw-busy", "sw-today")]
        assert order == sorted(order), view
        # and the week has its own (the same day: "Lets also add a legend under the week view"): in
        # the phone's strip and under the interval, the month's words without its bar
        legends = re.findall(r'<div class="month-legend[^"]*hint">(.*?)</div>', tr.get("/raspored?view=week").text, re.S)
        assert len(legends) == 2 and all("sw-busy" not in found for found in legends), view
        assert all(sw in found for found in legends for sw in ("sw-covered", "sw-grace", "sw-mine", "sw-today")), view
        # no membership's line; under today's termini (15.12.2026) the member view's line of staff's own
        assert "month-note" not in page[page.index("<main"):], view
        assert page.count('<p class="hint gate-line">Admin račun ne rezervira termine.</p>') == (view == "member"), view
        assert page.count('class="hint gate-line"') == (view == "member"), view


# ---------- the month's day (15.12.2026) ----------
# The owner: "In the raspored then on the monthly view, when pressing a
# certain day, I shouldnt be sent to the weekly layout, but I should be shown
# the slots only for that day … My first guess is to put the slots just below
# the calendar". A day opens its termini under the month's card (the zone,
# #dan: _raspored_dan.html), the week's phone rows at every width. The
# browser half (a tap swaps the zone with no reload, the address, the scroll,
# the sheet) is tests/test_raspored_ui.py's.

ZONE = '<div class="day-zone" id="dan"'


def _zone(page: str) -> str:
    """The zone under the month's card: from its tag to what follows it
    (the bought termini's line, "Moje rezervacije", the sheet, the page's end)."""
    i = page.index(ZONE)
    ends = [page.find(mark, i) for mark in ('<p class="hint gate-line"><span><span class="t">Preostali',
                                            '<div class="mine-list">', '<dialog id="sheet"', "</main>")]
    return page[i:min(j for j in ends if j > 0)]


def _pressed(page: str) -> list[date]:
    """The month's days pressed: the open one, none or one."""
    return [x["day"] for x in _month_cells(page) if x["aria-pressed"] == "true"]


def _column(week: str, d: date) -> str:
    """The week grid's column of day `d` (its cards and its phone rows)."""
    i = week.index(f'data-day="{d}">', week.index('<div class="week'))
    j = week.find('<div class="day-col', i)
    return week[i:j if j > 0 else len(week)]


def _rows_said(markup: str) -> list[tuple[str, str]]:
    """The phone rows in some markup: (time, title) each, in order."""
    return re.findall(r'<span class="rt">([^<]+)</span>\s*<span class="rn">([^<]+)</span>', markup)


def test_a_day_of_the_month_opens_under_it_today_by_default_and_pressed():
    """A day's link opens the month with that day under it (?view=month&day=;
    #mjesec, the page back at the card's top without the script): its
    heading the weekday and the date, its termini the week's phone rows (the
    same markup, the sheet's data), the day pressed, today the date. With no
    day named, today when the month shown is today's, else no day and one
    muted line that asks for one. Another month's day in the grid keeps the
    grid (month=), without it the day's own month; one that is no date is no
    day. ?okvir=1 is the zone alone, the page's own, a guest's a way to log
    in; the week's icon leads to the open day's week."""
    from qmt.models import add_month
    from qmt.web.app import WEEKDAYS
    uid = make_user("ivan@test.local")
    today = config.today()
    day = today + timedelta(days=2)                              # inside the window, perhaps next month
    first = db.add_oneoff_session("Grupni trening", _at(day, 9), 60, 8, None)
    second = db.add_oneoff_session("Grupni trening", _at(day, 18), 60, 8, None)
    db.book(uid, second)
    monday = day - timedelta(days=day.weekday())
    c = client_for("ivan@test.local")

    page = c.get(f"/raspored?view=month&day={day}").text
    assert MONTH in page and 'data-selected="' not in page                       # the month, no week grid
    assert _pressed(page) == [day]
    zone = _zone(page)
    assert zone.startswith(f'{ZONE} data-day="{day}" data-week="{monday}">')
    assert f'<h2 id="danNaslov">{WEEKDAYS[day.weekday()]} {day:%-d.%-m.%Y.}</h2>' in zone
    week = c.get(f"/raspored?week={monday}&day={day}").text
    for sid, state in ((first, "book"), (second, "mine")):                       # the week's own rows
        assert _row(zone, sid) == _row(week, sid) and f'data-state="{state}"' in _row(zone, sid), sid
    assert zone.index(f'data-id="{first}"') < zone.index(f'data-id="{second}"')
    assert _switch(page)["week"] == (f"/raspored?week={monday}&day={day}", "false")
    fragment = c.get(f"/raspored?view=month&day={day}&okvir=1")
    assert fragment.status_code == 200 and fragment.text.strip().startswith(ZONE)
    assert "<main" not in fragment.text and fragment.text.strip() in page          # the page's zone, alone
    r = TestClient(app).get(f"/raspored?view=month&day={day}&okvir=1", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")    # a guest: log in

    for path in ("/raspored", "/raspored?view=month", *(f"/raspored?view=month&day={junk}"
                                                        for junk in ("nije-datum", "2026-13-45", "0001-01-01"))):
        page = c.get(path).text                                                  # none named: today
        assert _pressed(page) == [today], path
        cell = next(x for x in _month_cells(page) if x["day"] == today)
        assert cell["aria-current"] == "date" and f'data-day="{today}"' in _zone(page), path

    later = add_month(today.replace(day=1))                                       # a month without today
    page = c.get(f"/raspored?view=month&month={later:%Y-%m}").text
    assert _pressed(page) == [] and 'id="danNaslov"' not in page
    assert ('<p class="hint dz-pick"><span class="t">Odaberi dan u kalendaru da vidiš njegove termine.</span></p>'
            in _zone(page))
    other = next(x for x in _month_cells(page) if "other" in x["classes"])        # another month's day in its grid
    assert other["href"] == _day_href(other["day"], later) and f"&month={later:%Y-%m}&" in other["href"]
    page = c.get(other["href"].split("#")[0]).text
    assert _span(page, "Mjesec")[2] == f"{MONTHS_HR[later.month - 1].capitalize()} {later.year}."
    assert _pressed(page) == [other["day"]]
    own = other["day"].replace(day=1)                                              # without month=: its own month
    page = c.get(f"/raspored?view=month&day={other['day']}").text
    assert _span(page, "Mjesec")[2] == f"{MONTHS_HR[own.month - 1].capitalize()} {own.year}."


def test_a_members_day_holds_the_termini_his_week_does():
    """The month's day is the week's rule (app._termini_days): a member sees
    the termini of his running gym plans and any he holds, no other kind;
    with no gym plan running every one, none to book; staff every one. Its
    rows, day by day, are the week's."""
    uid = make_user("ivan@test.local", plans=("grupni",))
    make_user("sara@test.local", plans=())
    make_user("trener@test.local", is_trainer=True)
    day = config.today() + timedelta(days=3)
    db.add_oneoff_session("Grupni trening", _at(day, 9), 60, 8, None)
    db.add_oneoff_session("Reformer", _at(day, 10), 60, 1, None, kind="reformer")
    held = db.add_oneoff_session("Individualni trening", _at(day, 11), 60, 1, None, kind="individualni")
    booked(uid, held)                                            # another kind he holds: his to drop
    monday = day - timedelta(days=day.weekday())
    every = ["Grupni trening", "Reformer", "Individualni trening"]
    for email, want in (("ivan@test.local", ["Grupni trening", "Individualni trening"]),
                        ("sara@test.local", every), ("trener@test.local", every)):
        c = client_for(email)
        zone = _zone(c.get(f"/raspored?view=month&day={day}").text)
        column = _column(c.get(f"/raspored?week={monday}&day={day}").text, day)
        assert _rows_said(zone) == _rows_said(column) and [t for _, t in _rows_said(zone)] == want, email


def test_the_month_s_day_says_what_the_week_says_of_it():
    """The week's sentences for a day, in the panel: none that day, "Nema
    termina"; past the booking window, "Termini se objavljuju 4 tjedna
    unaprijed." and no termin; a member with no plan running, his rows saying
    "potrebna članarina" with nothing to tap, and under them the gate with
    the way to the plans. (After a plan's dospijeće:
    test_a_termin_after_dospijece_is_refused_and_the_calendar_says_until_when.)"""
    make_user("ivan@test.local")
    make_user("sara@test.local", plans=())
    today = config.today()
    beyond = db.booking_window(today)[1] + timedelta(days=2)
    db.add_oneoff_session("Daleki trening", _at(beyond), 60, 8, None)            # there, not a member's yet
    busy, empty = today + timedelta(days=1), today + timedelta(days=2)
    sid = db.add_oneoff_session("Grupni trening", _at(busy, 19), 60, 8, None)
    c, s = client_for("ivan@test.local"), client_for("sara@test.local")
    zone = _zone(c.get(f"/raspored?view=month&day={empty}").text)
    assert '<p class="hint dz-line"><span class="t">Nema termina</span></p>' in zone and "sess-row" not in zone
    zone = _zone(c.get(f"/raspored?view=month&day={beyond}").text)
    assert '<p class="hint dz-line"><span class="t">Termini se objavljuju</span> 4 tjedna unaprijed.</p>' in zone
    assert "Daleki trening" not in zone and "sess-row" not in zone
    zone = _zone(s.get(f"/raspored?view=month&day={busy}").text)
    assert '<span class="need"><span class="t">potrebna članarina</span></span>' in zone and f'data-id="{sid}"' not in zone
    assert zone.index("potrebna članarina") < zone.index(
        '<p class="hint gate-line"><span class="t">Nemaš aktivnu članarinu — bez nje rezervacija nije moguća.</span> '
        '<a class="btn btn-sm" href="/#dvorana"><span class="t">Odaberi plan →</span></a></p>')


def test_staffs_day_is_their_weeks():
    """For staff the day's rows are their week's: in the admin view each the
    way to its termin's roster; in the member view a plain row, nothing to
    book, and staff's own line under them. No sheet, no membership's line."""
    make_user("trener@test.local", is_trainer=True)
    day = config.today() + timedelta(days=1)
    sid = db.add_oneoff_session("Grupni trening", _at(day, 19), 60, 8, None)
    tr = client_for("trener@test.local")
    for view in ("admin", "member"):
        tr.post("/pogled", data={"view": view})
        page = tr.get(f"/raspored?view=month&day={day}").text
        zone = _zone(page)
        assert (f'<a class="sess-row" href="/admin/session/{sid}">' in zone) == (view == "admin"), view
        assert ('<div class="sess-row">' in zone) == (view == "member"), view
        assert zone.count('<p class="hint gate-line">Admin račun ne rezervira termine.</p>') == (view == "member"), view
        assert 'id="sheet"' not in page and "data-state=" not in zone and "month-note" not in zone, view


def test_a_booking_and_a_cancellation_from_the_month_s_day_come_back_to_it():
    """The month's forms (its day's sheet, a booking's ✕, the repeat offered
    after a booking made there) send view=month, the grid's month and the
    day, and come back to the month with that day open, the flash as ever;
    the week's send none and come back to the week; a month that is no
    YYYY-MM is dropped."""
    uid = make_user("ivan@test.local")
    tid, sid, day = _weekly(days_ahead=_ahead(1))                 # next week: a weekly slot, its repeat offered
    _due(uid, day + timedelta(days=24))
    month = f"{day:%Y-%m}"
    c = client_for("ivan@test.local")
    page = c.get(f"/raspored?view=month&day={day}").text
    i = page.index('<dialog id="sheet"')
    sheet = page[i:page.index("</dialog>", i)]
    assert sheet.count('<input type="hidden" name="view" value="month">') == 2
    assert sheet.count(f'<input type="hidden" name="month" value="{month}">') == 2

    loc = c.post(f"/book/{sid}", data={"week": "", "day": day.isoformat(), "view": "month", "month": month},
                 follow_redirects=False).headers["location"]
    assert unquote(loc) == f"/raspored?view=month&month={month}&day={day}&ok=Rezervirano ✓&series={sid}"
    page = c.get(loc).text
    assert MONTH in page and _pressed(page) == [day] and page.count('class="alert ok"') == 1
    assert 'data-state="mine"' in _row(_zone(page), sid)
    i = page.index('<form class="series-offer"')
    offer = page[i:page.index("</form>", i)]
    assert f'<input type="hidden" name="day" value="{day}" data-shown-day>' in offer
    assert '<input type="hidden" name="view" value="month">' in offer and f'name="month" value="{month}"' in offer
    i = page.index(f'action="/cancel/{sid}" class="unbook"')                     # the next termin's ✕
    unbook = page[i:page.index("</form>", i)]
    assert f'<input type="hidden" name="day" value="{day}" data-shown-day>' in unbook and 'value="month"' in unbook
    loc = c.post(f"/book/{sid}/series", data={"week": "", "day": day.isoformat(), "view": "month", "month": month},
                 follow_redirects=False).headers["location"]
    assert unquote(loc).startswith(f"/raspored?view=month&month={month}&day={day}&ok=Rezervirano još ")
    loc = c.post(f"/cancel/{sid}", data={"week": "", "day": day.isoformat(), "view": "month", "month": month},
                 follow_redirects=False).headers["location"]
    assert unquote(loc) == f"/raspored?view=month&month={month}&day={day}&ok=Rezervacija je otkazana."
    loc = c.post(f"/cancel/{sid}", data={"day": day.isoformat(), "view": "month", "month": month},
                 follow_redirects=False).headers["location"]                     # nothing left to drop
    assert unquote(loc).startswith(f"/raspored?view=month&month={month}&day={day}&error=")

    monday = (day - timedelta(days=day.weekday())).isoformat()                    # the week's: to the week
    loc = c.post(f"/book/{sid}", data={"week": monday, "day": day.isoformat()}, follow_redirects=False).headers["location"]
    assert loc.startswith(f"/raspored?week={monday}&day={day}&ok=")
    loc = c.post(f"/cancel/{sid}", data={"week": monday, "day": day.isoformat()}, follow_redirects=False).headers["location"]
    assert loc.startswith(f"/raspored?week={monday}&day={day}&ok=")
    loc = c.post(f"/book/{sid}", data={"day": day.isoformat(), "view": "month", "month": "<b>"},
                 follow_redirects=False).headers["location"]
    assert loc.startswith(f"/raspored?view=month&day={day}&ok=")


# ---------- a member's own plans alone; the reformer (30.11.2026) ----------

def test_a_member_sees_the_termini_of_his_own_gym_plans_alone():
    """The owner: "Users should be shown time slots in the schedule only of
    gym programmes they have a subscription to, not every type of training
    in the gym. Admin view sees everrything obviously." A member sees the
    termini of every gym plan of his that runs (the grace week too), and any
    he holds already, whatever its plan; with no gym plan running (none, a
    lapsed one, online and prehrana alone) all of them, none to book (the
    owner's choice of that day). Staff see all in both their views, and as
    the member what the member sees. The list hides, it never admits: book()
    asks for the plan itself, so a hidden termin's id posted by hand is
    refused as before."""
    make_user("trener@test.local", is_trainer=True, plans=())
    day = config.today() + timedelta(days=2)
    week = f"/raspored?week={day - timedelta(days=day.weekday())}&day={day}"
    kinds = {"grupni": "Grupa", "individualni": "Jedan na jedan", "poluindividualni": "U paru",
             "rehabilitacija": "Oporavak", "reformer": "REFORMER"}
    assert tuple(kinds) == SESSION_KINDS
    ids = {k: db.add_oneoff_session(name, _at(day, 9), 60, 8, None, kind=k) for k, name in kinds.items()}

    def seen(client) -> list[str]:
        """The plans whose termin the page draws, card and phone row alike."""
        page = client.get(week).text
        cards = [k for k, name in kinds.items() if f'<div class="name">{name}<' in page]
        rows = [k for k, name in kinds.items() if f'<span class="rn">{name}</span>' in page]
        assert cards == rows
        return cards

    make_user("ivan@test.local", plans=("grupni",))
    make_user("ana@test.local", plans=("reformer", "individualni", "online"))
    ivan, ana = client_for("ivan@test.local"), client_for("ana@test.local")
    assert seen(ivan) == ["grupni"] and seen(ana) == ["individualni", "reformer"]
    uid = db.get_user_by_email("ivan@test.local").id
    _due(uid, config.today() - timedelta(days=3))                # his grace week: still his
    assert seen(ivan) == ["grupni"]
    r = ivan.post(f"/book/{ids['reformer']}", data={"week": ""}, follow_redirects=False)
    assert "Za termin \"Reformer\" treba ti aktivna članarina." in unquote(r.headers["location"])
    assert "cta=reformer" in r.headers["location"] and db.user_booking_ids(uid, list(ids.values())) == set()

    with db.session_scope() as s:                                 # one he holds of a plan that is not his any more
        s.add(Booking(user_id=uid, session_id=ids["rehabilitacija"]))
    assert seen(ivan) == ["grupni", "rehabilitacija"]
    page = ivan.get(week).text
    assert f'action="/cancel/{ids["rehabilitacija"]}"' in page and f'action="/book/{ids["rehabilitacija"]}"' not in page

    _due(uid, config.today() - timedelta(days=30))               # lapsed: all of them, none to book
    assert seen(ivan) == list(kinds)
    page = ivan.get(week).text
    assert 'action="/book/' not in page and "Nemaš aktivnu članarinu — bez nje rezervacija nije moguća." in page
    make_user("sara@test.local", plans=())
    make_user("luka@test.local", plans=("online", "prehrana"))
    for email in ("sara@test.local", "luka@test.local"):
        c = client_for(email)
        assert seen(c) == list(kinds) and 'action="/book/' not in c.get(week).text, email

    t = client_for("trener@test.local")
    for view in ("admin", "member"):
        t.post("/pogled", data={"view": view})
        assert seen(t) == list(kinds), view
    ana_id = db.get_user_by_email("ana@test.local").id
    t.post(f"/kao/{ana_id}", follow_redirects=False)              # as the member: the member's
    assert seen(t) == ["individualni", "reformer"]


def test_a_member_of_a_plan_with_no_termin_that_week_is_told_so():
    """The week's empty line and no strip when none of its termini is his:
    its own arrows lead on."""
    make_user("ana@test.local", plans=("rehabilitacija",))
    day = config.today() + timedelta(days=2)
    monday = day - timedelta(days=day.weekday())
    db.add_oneoff_session("Grupni trening", _at(day), 60, 8, None)
    page = client_for("ana@test.local").get(f"/raspored?week={monday}").text
    assert "Grupni trening" not in page and "Ovaj tjedan nema termina." in page and 'class="day-strip"' not in page
    assert _span(page, "Tjedan")[2] == f"{monday:%-d.%-m.} – {monday + timedelta(days=6):%-d.%-m.%Y.}"


def test_termini_of_one_hour_stand_in_one_order():
    """A group and a reformer run side by side all day (the owner's
    screenshot: the reformer first at 8, the group first at 9): at one hour
    they stand in SESSION_KINDS' order, whichever was made first, in the
    week (a member of both, staff) and in the admin's timetable."""
    make_user("trener@test.local", is_trainer=True, plans=())
    make_user("ana@test.local", plans=("grupni", "reformer"))
    day = config.today() + timedelta(days=2)
    monday = day - timedelta(days=day.weekday())
    for hour, order in ((8, ("reformer", "grupni")), (9, ("grupni", "reformer"))):
        for kind in order:
            db.add_oneoff_session(f"{kind} u {hour}", _at(day, hour), 60, 8, None, kind=kind)
            db.add_template(f"tjedni {kind} u {hour}", 6, hour * 60, 60, 8, None, kind=kind)
    want = ["grupni u 8", "reformer u 8", "grupni u 9", "reformer u 9"]
    for email in ("ana@test.local", "trener@test.local"):
        page = client_for(email).get(f"/raspored?week={monday}").text
        assert [n for n in re.findall(r'<span class="rn">([^<]+)</span>', page) if n in want] == want, email
    page = client_for("trener@test.local").get("/admin").text
    assert re.findall(r'<div class="name">tjedni ([^<]+)<', page) == want


def test_the_reformer_is_a_type_of_its_own():
    """"We need a new training type alongside group, individual etc called
    reformer": one of the plans that book termini, so staff make a termin of
    it (the weekly timetable, a one-off one) and record its plan; its member
    books its termini and no one else does; it is in the admin's lists by
    its name and its two letters, on /cjenik with its price (the
    gym owner's, 40, and its bazna cijena) and its text, and, held, a door
    to the raspored."""
    make_user("trener@test.local", is_trainer=True, plans=())
    ana = make_user("ana@test.local", plans=())
    t = client_for("trener@test.local")
    assert t.get("/admin").text.count('<option value="reformer"') == 2
    day = config.today() + timedelta(days=2)
    t.post("/admin/templates", data={"title": "REFORMER", "weekday": day.weekday(), "time": "18:00", "capacity": 1,
                                     "kind": "reformer"})
    template = [x for x in db.list_templates() if x.kind == "reformer"][0]
    sid = _occurrence(template.id, day)
    t.post("/admin/oneoff", data={"title": "REFORMER", "day": day.isoformat(), "time": "11:00", "kind": "reformer"})
    with pytest.raises(db.MembershipRequired):
        db.book(ana, sid)
    page = client_for("ana@test.local").get("/cjenik").text
    card = page[page.index('id="plan-reformer"'):].split('<div class="card plan', 1)[0]
    assert ">40</span> €" in card and ">/ trening</span>" in card and "Bazna cijena na 10.9.2026." in card
    assert "Trening na reformeru</span></h3>" in card and "1:1 s trenerom, po tvojoj mjeri." in card
    r = t.post(f"/clanarine/{ana}/uplata", data={"plan": "reformer", "slots": "5"}, follow_redirects=False)
    assert re.fullmatch(r"/clanarine\?ok=Reformer: uplata evidentirana — 5 termina do [\d.]+, ukupno preostalo 5\.",
                        unquote(r.headers["location"]))
    db.book(ana, sid)
    assert db.user_booking_ids(ana, [sid]) == {sid}
    page = client_for("ana@test.local").get("/moja-clanarina").text
    held = page[page.index('<section class="card plan-card is-active" id="plan-reformer"'):]
    assert '<a class="btn btn-sm" href="/raspored">' in held[:held.index("</section>")]
    assert "<strong" in t.get("/statistika").text and "RF</strong> = Reformer" in t.get("/statistika").text
    made = db.add_gym_outside(ana, day, plan="reformer")                  # a training counted against it (the CHECK)
    assert db.gym_training(made, ana).plan == "reformer"


# ---------- the error pages (29.11.2026) ----------

# what a browser sends for a page it navigates to, a form post's too (app._wants_page)
BROWSER = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document",
           "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}


def test_an_unknown_address_a_wrong_method_and_a_bad_value_answer_the_croatian_page():
    """A browser asking for a page gets error.html, never raw English JSON:
    an unknown address (Starlette's own 404, a guest's and a member's alike,
    a missing static file too), a GET on a route that only posts (405, "Ova
    radnja ovdje nije dostupna.", its Allow kept), a path or form value that
    fails its type (/karton/abc, a weekday that is no number: 422,
    "Neispravan zahtjev — vrati se i pokušaj ponovno.", nothing made). A
    fetch keeps the JSON it got (Accept application/json, or */* with no
    navigation), and a 403 or 404 a route raises is the page as before."""
    make_user("ivan@test.local")
    make_user("trener@test.local", is_trainer=True)
    guest, ci, ct = TestClient(app), client_for("ivan@test.local"), client_for("trener@test.local")
    for c in (guest, ci):
        for path in ("/nema-ove-stranice", "/static/nema.css"):
            r = c.get(path, headers=BROWSER)
            assert (r.status_code, r.headers["content-type"].split(";")[0]) == (404, "text/html"), path
            assert "<h1" in r.text and "Stranica ne postoji." in r.text and "← Na raspored" in r.text, path
    r = ci.get("/logout", headers=BROWSER)
    assert (r.status_code, r.headers["allow"]) == (405, "POST") and "Ova radnja ovdje nije dostupna." in r.text
    r = ct.get("/karton/abc", headers=BROWSER)
    assert r.status_code == 422 and "Neispravan zahtjev — vrati se i pokušaj ponovno." in r.text and "<h1" in r.text
    r = ct.post("/admin/templates", data={"title": "Grupni", "weekday": "pon", "time": "18:00"}, headers=BROWSER)
    assert r.status_code == 422 and "Neispravan zahtjev" in r.text and db.list_templates() == []

    r = guest.get("/nema-ove-stranice", headers={"Accept": "application/json"})
    assert (r.status_code, r.json()) == (404, {"detail": "Not Found"})
    r = ci.get("/nema-ove-stranice", headers={"Accept": "*/*", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"})
    assert (r.status_code, r.json()) == (404, {"detail": "Not Found"})
    r = ci.get("/logout")                                               # a client that names no page
    assert (r.status_code, r.json()) == (405, {"detail": "Method Not Allowed"})
    r = ct.get("/karton/abc", headers={"Accept": "application/json"})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["path", "user_id"]
    r = ci.get("/admin")                                                # a route's 403: the page for anyone, as before
    assert r.status_code == 403 and "Nemaš ovlasti za ovu stranicu." in r.text


def test_a_crash_answers_the_croatian_page_and_a_bare_one_when_even_that_fails(monkeypatch):
    """An unhandled exception (29.11.2026; Starlette's plain "Internal
    Server Error" until then): a page asked for gets error.html, 500, "Nešto
    je pošlo po zlu. Pokušaj ponovno; ako se ponovi, javi treneru."; when
    error.html cannot be drawn either (its _ctx reads the database: here
    copy_texts fails too) the bare page with the same sentence; a fetch the
    plain text, as before. Starlette raises the exception again once the
    answer is sent, so it reaches the server's log: a test client that
    raises the server's exceptions gets it, the answer sent."""
    sentence = "Nešto je pošlo po zlu. Pokušaj ponovno; ako se ponovi, javi treneru."

    def broken(*args, **kwargs):
        raise RuntimeError("the database is gone")

    monkeypatch.setattr(db, "announcements", broken)                    # the landing's cards: the route fails, _ctx not
    c = TestClient(app, raise_server_exceptions=False)
    r = c.get("/", headers=BROWSER)
    assert r.status_code == 500 and sentence in r.text and '<header class="topbar' in r.text   # error.html, the app's frame
    r = c.get("/")
    assert (r.status_code, r.text) == (500, "Internal Server Error")
    with pytest.raises(RuntimeError, match="^the database is gone$"):
        TestClient(app).get("/", headers=BROWSER)
    monkeypatch.setattr(db, "copy_texts", broken)                       # and the page's own frame fails as well
    r = c.get("/", headers=BROWSER)
    assert (r.status_code, r.headers["content-type"].split(";")[0]) == (500, "text/html")
    assert sentence in r.text and '<a href="/raspored">← Na raspored</a>' in r.text and "topbar" not in r.text


def test_a_programmes_title_past_its_column_is_refused_on_both_forms():
    """"Novi program" and "Uredi program" (29.11.2026): a title over 160
    characters, the column's (programs.title, a 500 until then), comes back
    to its form's page saying so, "Najviše 160 znakova.", nothing made or
    changed; both inputs carry the maxlength; at 160 it saves."""
    from urllib.parse import unquote
    make_user("trener@test.local", is_trainer=True)
    ct = client_for("trener@test.local")
    assert 'id="np-title" type="text" name="title" placeholder="npr. Gornji dio tijela — tjedan 2" maxlength="160" required' in (
        ct.get("/programi").text)
    form = {"intro": "", "level": "pocetna", "goal": "cijelo"}
    r = ct.post("/treninzi", data={**form, "title": " " + "P" * 161}, follow_redirects=False)
    assert unquote(r.headers["location"]).replace("+", " ") == "/programi?error=Najviše 160 znakova."
    assert db.all_programs() == []
    r = ct.post("/treninzi", data={**form, "title": "P" * 160}, follow_redirects=False)
    [(p, *_)] = db.all_programs()
    assert r.headers["location"] == f"/treninzi/{p.id}/uredi" and p.title == "P" * 160
    assert 'name="title" value="' + "P" * 160 + '" maxlength="160" required' in ct.get(f"/treninzi/{p.id}/uredi").text
    r = ct.post(f"/treninzi/{p.id}/edit", data={**form, "title": "Q" * 161}, follow_redirects=False)
    assert unquote(r.headers["location"]).replace("+", " ") == f"/treninzi/{p.id}/uredi?error=Najviše 160 znakova."
    assert db.get_program(p.id).title == "P" * 160
    r = ct.post(f"/treninzi/{p.id}/edit", data={**form, "title": "Q" * 160}, follow_redirects=False)
    assert r.headers["location"] == f"/treninzi/{p.id}/uredi?ok=Spremljeno." and db.get_program(p.id).title == "Q" * 160


def test_a_value_the_database_refuses_answers_the_croatian_page_or_json(monkeypatch, capsys):
    """The net under every form a route does not check itself (29.11.2026):
    a value the database refuses (sqlalchemy's DataError, here a slot's
    title longer than its column, the route's db call made to raise it)
    answers a page with error.html, 400, "Uneseni tekst je predug ili
    neispravan — vrati se i skrati ga.", a fetch JSON with the sentence; the
    server's log says which route and the database's words, never the
    values."""
    from sqlalchemy.exc import DataError
    make_user("trener@test.local", is_trainer=True)
    ct = client_for("trener@test.local")
    sentence = "Uneseni tekst je predug ili neispravan — vrati se i skrati ga."

    def too_long(*args, **kwargs):
        raise DataError("INSERT INTO session_templates …", {"title": "Tajni naslov"},
                        Exception("value too long for type character varying(120)"))

    monkeypatch.setattr(db, "add_template", too_long)
    form = {"title": "Tajni naslov", "weekday": "0", "time": "18:00"}
    r = ct.post("/admin/templates", data=form, headers=BROWSER)
    assert r.status_code == 400 and sentence in r.text and "<h1" in r.text and "← Na raspored" in r.text
    r = ct.post("/admin/templates", data=form, headers={"Accept": "application/json"})
    assert (r.status_code, r.json()) == (400, {"detail": sentence})
    log = capsys.readouterr().out
    assert "[db] POST /admin/templates: refused, value too long for type character varying(120)" in log
    assert "Tajni naslov" not in log


# ---------- small hardenings (29.11.2026) ----------

def test_korisnici_says_each_registration_on_its_zagreb_day():
    """/korisnici's date of each account is its Zagreb day, as /profil's
    Račun card says it: an account made at 23:30 UTC on 28.11.2026 was made
    on 29.11. in Zagreb. Read through a connection in UTC, as production's
    database runs (the dev and test databases run in Europe/Zagreb, where
    the column read right by chance)."""
    from datetime import timezone

    from sqlalchemy import event
    uid = make_user("ivan@test.local")
    make_user("trener@test.local")                                      # the owner (OWNER_EMAIL)
    with db.session_scope() as s:
        s.get(User, uid).created_at = datetime(2026, 11, 28, 23, 30, tzinfo=timezone.utc)

    def utc(dbapi_conn, record):
        cur = dbapi_conn.cursor()
        cur.execute("SET TIME ZONE 'UTC'")
        cur.close()
        dbapi_conn.commit()

    event.listen(db.engine, "connect", utc)
    db.engine.dispose()
    try:
        page = client_for("trener@test.local").get("/korisnici").text
        assert db.get_user(uid).created_at.utcoffset() == timedelta(0)  # read in UTC indeed
    finally:
        event.remove(db.engine, "connect", utc)
        db.engine.dispose()
    # a row of the list since 7.12.2026 (a table's until then)
    row = next(r for r in page.split('<div class="ko-row"')[1:] if "ivan@test.local" in r)
    assert "račun od 29.11.2026.</span>" in row and "28.11.2026." not in row


def test_profil_refuses_a_name_or_a_phone_past_its_column():
    """POST /profil: a name or a last name over 120 characters, a phone over
    40, the columns' lengths (29.11.2026: a 500 until then), come back to
    the page saying so, "Najviše 120 znakova." / "Najviše 40 znakova.",
    nothing saved; the fields carry the same maxlength; at the limit it
    saves."""
    from urllib.parse import unquote
    uid = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    page = c.get("/profil").text
    assert 'name="name" value="ivan" maxlength="120" required>' in page
    assert 'name="last_name" value="Test" maxlength="120" required>' in page
    assert 'name="phone" value="" maxlength="40"' in page
    form = {"name": "Ivan", "last_name": "Horvat", "birth_date": "1990-01-01", "phone": ""}
    for field, value, sentence in (("name", "x" * 121, "Najviše 120 znakova."),
                                   ("last_name", " " + "y" * 121, "Najviše 120 znakova."),
                                   ("phone", "1" * 41, "Najviše 40 znakova.")):
        r = c.post("/profil", data={**form, field: value}, follow_redirects=False)
        assert unquote(r.headers["location"]).replace("+", " ") == f"/profil?error={sentence}", field
    u = db.get_user(uid)
    assert (u.name, u.last_name, u.phone) == ("ivan", "Test", None)
    r = c.post("/profil", data={**form, "name": " " + "x" * 120 + " ", "phone": "1" * 40}, follow_redirects=False)
    assert r.headers["location"] == "/profil?ok=Podaci+su+spremljeni."
    u = db.get_user(uid)
    assert (u.name, u.last_name, u.phone) == ("x" * 120, "Horvat", "1" * 40)
