"""The chat with the trainer (3.12.2026; its second build 5.12.2026).

The owner: "a chat in the app which will be a chat with the trainer Amir.
Amir will see messages in his inbox, the chat box for users will be a bubble
in the lower part of the screen … Users will have a limit of one message per
day sent to Amir via the app." Here: one a day, even sent at once (two
connections); the texts it takes; the inbox and its counts, read as it
opens; replies without a limit and their notification; who may do what
(guests, staff, staff acting as a member); where the bubble is; the window
in a browser on a phone; the migration.

5.12.2026, the owner: the owner reads without marking read; a member edits
his message until the trainer reads it (two connections: never an edit
after the reading); the chat's working hours, their automatic reply and
staff's notifications; messages to many (a group, chosen by hand, the
test to one's own phone); "Gledaj kao član" shows the bubble, nothing in it
sendable.
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import threading
import time
from datetime import date, timedelta
from urllib.parse import unquote_plus

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text as sa_text
from sqlalchemy.exc import IntegrityError

from qmt import auth, config, copy, db, push
from qmt.models import Base, Broadcast, Message, User
from qmt.web.app import app

CHAT_OPEN = db.chat_open    # the real one: the fixture below holds the chat in its hours

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8127    # test_copy's server is 8111, the others' 8112 to 8126


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


@pytest.fixture(autouse=True)
def in_hours(monkeypatch):
    """The chat in its working hours unless a test says otherwise: whatever
    the hour and the day the suite runs, a message gets no automatic reply."""
    monkeypatch.setattr(db, "chat_open", lambda now=None: True)


def make_user(email: str, is_trainer: bool = False, sex: str | None = None, plans: tuple[str, ...] = ()) -> int:
    u = db.create_user(email, email.split("@")[0].capitalize(), auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, email.split("@")[0].capitalize(), "Test", date(1990, 1, 1), "", sex=sex)
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
            s.get(User, u.id).is_admin = True      # the trainer here is Amir, an admin since 15.12.2026 (tests/test_uloge.py)
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303
    return c


def said(r) -> str:
    return unquote_plus(r.headers["location"])


def count() -> int:
    with db.session_scope() as s:
        return s.scalar(select(func.count()).select_from(Message))


# ---------- one a day ----------

def test_a_member_sends_one_message_a_day_and_the_next_day_another(monkeypatch):
    """The text as typed (line breaks kept, spaces tidied); a second that
    Zagreb day refused with the sentence in his form, and the window's
    answer JSON; the next day his again."""
    ivan = make_user("ivan@test.local", sex="m")
    ci = client_for("ivan@test.local")
    r = ci.post("/poruke", data={"tekst": "  Bok   treneru,\n\nimam pitanje.  "}, headers={"X-Chat": "1"})
    assert r.status_code == 200 and r.json() == {"ok": True, "error": None}
    assert [m.body for m in db.thread(ivan)] == ["Bok treneru,\n\nimam pitanje."]
    r = ci.post("/poruke", data={"tekst": "Još jedno"}, headers={"X-Chat": "1"})
    assert r.status_code == 400 and r.json()["error"] == "Danas si već poslao poruku treneru — sljedeću možeš poslati sutra."
    r = ci.post("/poruke", data={"tekst": "Još jedno"}, follow_redirects=False)              # the page's form
    assert said(r) == "/poruke?error=Danas si već poslao poruku treneru — sljedeću možeš poslati sutra."
    page = ci.get("/poruke").text
    assert 'id="chatText"' not in page and "Danas si već poslao poruku. Sljedeću možeš poslati sutra." in page
    tomorrow = config.today() + timedelta(days=1)
    monkeypatch.setattr(config, "today", lambda: tomorrow)
    assert 'id="chatText"' in ci.get("/poruke").text
    r = ci.post("/poruke", data={"tekst": "Sutrašnja"}, follow_redirects=False)
    assert said(r) == "/poruke?ok=Poruka je poslana." and count() == 2


def test_many_sends_at_once_leave_one_and_the_database_refuses_a_second():
    """Six sends at the same moment (each its own connection): one stands,
    five are told. The index holds it even past the function."""
    ivan = make_user("ivan@test.local")
    gate, got = threading.Barrier(6), []

    def send(n):
        gate.wait()
        try:
            db.send_member_message(ivan, f"poruka {n}")
            got.append("ok")
        except ValueError as e:
            got.append(str(e))

    threads = [threading.Thread(target=send, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join(timeout=10) for t in threads]
    assert got.count("ok") == 1 and set(got) - {"ok"} == {db.ONE_A_DAY} and count() == 1
    with pytest.raises(IntegrityError), db.session_scope() as s:
        s.add(Message(member_id=ivan, sender_id=ivan, from_staff=False, body="mimo", day=config.today()))
        s.flush()


def test_what_a_message_may_be():
    """Empty (or spaces) and past MESSAGE_MAX are refused, nothing stored;
    exactly MESSAGE_MAX goes; a member's text is printed as text."""
    ivan = make_user("ivan@test.local")
    ci = client_for("ivan@test.local")
    for text, error in (("", db.NO_MESSAGE), (" \n ", db.NO_MESSAGE), ("x" * (db.MESSAGE_MAX + 1), db.LONG_MESSAGE)):
        r = ci.post("/poruke", data={"tekst": text}, headers={"X-Chat": "1"})
        assert r.status_code == 400 and r.json()["error"] == error and count() == 0
    r = ci.post("/poruke", data={"tekst": "<b>" + "x" * (db.MESSAGE_MAX - 3)}, headers={"X-Chat": "1"})
    assert r.json()["ok"] and len(db.thread(ivan)[0].body) == db.MESSAGE_MAX
    assert "&lt;b&gt;xxx" in ci.get("/poruke").text and "<b>xxx" not in ci.get("/poruke").text


# ---------- the inbox, the replies ----------

def test_staff_see_every_thread_read_it_and_answer_without_a_limit(monkeypatch):
    """The inbox: the newest thread first, each its unread count, the bar's
    Članovi ▾ and Poruke the sum; opening a thread reads it. Replies: as
    many as staff like, each told to the member's devices; his bubble
    counts them until he opens the window, and his last message says
    "Pročitano" once staff have opened it."""
    sent = []
    monkeypatch.setattr(push, "_post", lambda url, body, headers: sent.append(url) or 201)
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    make_user("studio@test.local", is_trainer=True)
    db.add_push_device(ivan, "https://fcm.googleapis.com/fcm/send/ivan", *_keys())
    db.send_member_message(ivan, "Prva od Ivana")
    db.send_member_message(ana, "Ana pita")
    t, ci = client_for("studio@test.local"), client_for("ivan@test.local")
    inbox = t.get("/poruke/clanovi").text
    assert inbox.index("Ana pita") < inbox.index("Prva od Ivana")
    assert inbox.count('class="ib-new">1<') == 2 and re.search(r'Članovi <span class="nav-count"[^>]*>2</span>', inbox)
    assert "Pročitano" not in ci.get("/poruke/nit").text
    page = t.get(f"/poruke/clan/{ivan}").text
    assert "Prva od Ivana" in page and 'action="/poruke/clan/' in page
    assert t.get("/poruke/clanovi").text.count('class="ib-new">') == 1                     # Ana's alone
    assert "Pročitano" in ci.get("/poruke/nit").text
    for n in range(3):
        r = t.post(f"/poruke/clan/{ivan}", data={"tekst": f"Odgovor {n}"}, follow_redirects=False)
        assert said(r) == f"/poruke/clan/{ivan}?ok=Odgovor je poslan."
    assert len(sent) == 3 and all(u.endswith("/ivan") for u in sent)
    home = ci.get("/").text
    assert re.search(r'<span class="chat-dot" aria-hidden="true">3</span>', home) and ", 3 nepročitano" in home
    nit = ci.get("/poruke/nit").text
    assert nit.count('class="chat-row"') == 3 and nit.count('class="chat-row mine"') == 1
    assert nit.count('<p class="chat-meta">Studio · <time') == 3      # an admin's replies by his first name (15.12.2026)
    assert 'class="chat-dot"' not in ci.get("/").text
    assert "pročitano" in t.get(f"/poruke/clan/{ivan}").text                               # his reading, said to staff
    r = t.post(f"/poruke/clan/{ivan}", data={"tekst": " "}, follow_redirects=False)
    assert said(r) == f"/poruke/clan/{ivan}?error={db.NO_MESSAGE}"


def _keys() -> tuple[str, str]:
    """A browser's keys (RFC 8291's example)."""
    return ("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
            "BTBZMqHH6r4Tts7J_aSIgg")


def test_who_may_do_what():
    """A guest is sent to log in; staff's /poruke is their inbox; a member
    has no inbox; a thread is a member's (staff, none: 404); staff acting
    as a member read his thread and neither send in his name nor mark the
    trainer's replies read."""
    ivan = make_user("ivan@test.local")
    make_user("studio@test.local", is_trainer=True)
    trener = make_user("trener@test.local")                                       # the owner
    guest = TestClient(app)
    assert guest.get("/poruke", follow_redirects=False).headers["location"] == "/login?next=/poruke"
    assert guest.post("/poruke", data={"tekst": "x"}, follow_redirects=False).status_code == 303 and count() == 0
    for path in ("/poruke/clanovi", f"/poruke/clan/{ivan}"):
        assert guest.get(path, follow_redirects=False).headers["location"] == "/login"
        assert client_for("ivan@test.local").get(path).status_code == 403
    t = client_for("studio@test.local")
    assert t.get("/poruke", follow_redirects=False).headers["location"] == "/poruke/clanovi"
    assert t.get(f"/poruke/clan/{trener}").status_code == 404 and t.get("/poruke/clan/999999").status_code == 404
    assert t.post(f"/poruke/clan/{trener}", data={"tekst": "x"}).status_code == 404
    db.send_staff_message(db.get_user_by_email("studio@test.local").id, ivan, "Bok Ivane")
    assert t.post(f"/kao/{ivan}", follow_redirects=False).status_code == 303
    page = t.get(f"/poruke?kao={ivan}").text
    assert "Bok Ivane" in page and re.search(r'<textarea id="chatText" [^>]*disabled>', page)
    assert "Pregled: poruke piše član sam" in page
    home = t.get(f"/?kao={ivan}").text                                           # 5.12.2026: his bubble, his dot
    assert 'id="chatFab"' in home and '<span class="chat-dot" aria-hidden="true">1</span>' in home
    nit = t.get(f"/poruke/nit?kao={ivan}").text
    assert re.search(r'<button type="submit" class="btn btn-sm" disabled>', nit)
    r = t.post(f"/poruke?kao={ivan}", data={"tekst": "u njegovo ime"}, headers={"X-Chat": "1"})
    assert r.json() == {"ok": False, "error": "Poruku treneru piše član sam."} and count() == 1
    db.send_member_message(ivan, "Moja")
    nit = t.get(f"/poruke/nit?kao={ivan}").text
    assert re.search(r'<textarea id="chatEdit" [^>]*disabled>Moja</textarea>', nit)
    r = t.post(f"/poruke/uredi?kao={ivan}", data={"tekst": "tuđa"}, headers={"X-Chat": "1"})
    assert r.json() == {"ok": False, "error": "Poruku treneru piše član sam."} and db.thread(ivan)[-1].body == "Moja"
    assert db.member_unread(ivan) == 1                                            # still his to read


def test_the_bubble_is_on_a_members_pages_and_nowhere_else():
    """Every member page but a one-task page (the questionnaire, the
    player), the gym training (its foot is its own) and the chat's own; no
    guest's page, no staff page, in neither view."""
    make_user("ivan@test.local", plans=("grupni", "online"))
    make_user("studio@test.local", is_trainer=True)
    ci, t = client_for("ivan@test.local"), client_for("studio@test.local")
    for path in ("/", "/raspored", "/karton", "/moja-clanarina", "/cjenik", "/profil", "/prehrana", "/dvoranski"):
        assert ci.get(path).text.count('id="chatFab"') == 1, path
    for path in ("/upitnik", "/poruke"):
        assert 'id="chatFab"' not in ci.get(path).text, path
    for c, paths in ((TestClient(app), ("/", "/cjenik", "/login")), (t, ("/", "/raspored", "/poruke/clanovi", "/cjenik"))):
        for path in paths:
            assert 'id="chatFab"' not in c.get(path).text, path
    t.post("/pogled", data={"view": "member"})
    assert 'id="chatFab"' not in t.get("/").text


def test_a_thread_goes_with_its_member_and_a_reply_outlives_its_writer():
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    amir = make_user("studio@test.local", is_trainer=True)
    db.send_member_message(ivan, "Ivan")
    db.send_staff_message(amir, ivan, "Amir")
    db.send_member_message(ana, "Ana")
    with db.session_scope() as s:
        s.delete(s.get(User, amir))
    assert [(m.body, m.sender_id) for m in db.thread(ivan)] == [("Ivan", ivan), ("Amir", None)]
    with db.session_scope() as s:
        s.delete(s.get(User, ivan))
    assert [m.body for m in db.thread(ivan)] == [] and [r.member.id for r in db.inbox()] == [ana]


def test_the_inbox_reads_the_same_statements_for_many_threads():
    """Two statements for the inbox's rows whatever their number."""
    from sqlalchemy import event

    amir = make_user("studio@test.local", is_trainer=True)
    seen = []

    def counted(*args):
        seen.append(1)

    for n in range(2):
        uid = make_user(f"m{n}@test.local")
        db.send_member_message(uid, "a")
        db.send_staff_message(amir, uid, "b")
    event.listen(db.engine, "before_cursor_execute", counted)
    try:
        assert len(db.inbox()) == 2
        few = len(seen)
        for n in range(2, 8):
            db.send_member_message(make_user(f"m{n}@test.local"), "a")
        seen.clear()
        assert len(db.inbox()) == 8 and len(seen) == few
    finally:
        event.remove(db.engine, "before_cursor_execute", counted)


# ---------- the owner reads, the trainer marks (5.12.2026) ----------

def test_the_owner_reads_a_thread_without_marking_it_read():
    """The owner's opening (his: "can you mirror the inbox Amir sees … at
    least for this development phase"): the trainer's count, the member's
    "Pročitano" and his edit stay as they were; the trainer's marks it."""
    ivan = make_user("ivan@test.local")
    make_user("studio@test.local", is_trainer=True)
    make_user("trener@test.local", is_trainer=True)                    # the owner, his flag as on production
    db.send_member_message(ivan, "Pitanje")
    owner, amir, ci = client_for("trener@test.local"), client_for("studio@test.local"), client_for("ivan@test.local")
    inbox = owner.get("/poruke/clanovi").text
    assert 'class="ib-new">1<' in inbox and "Kao vlasnik čitaš razgovore bez oznake" in inbox
    page = owner.get(f"/poruke/clan/{ivan}").text
    assert "Pitanje" in page and "Kao vlasnik čitaš bez oznake" in page
    assert db.staff_unread() == 1 and db.editable_message(ivan) is not None and "Pročitano" not in ci.get("/poruke/nit").text
    page = amir.get(f"/poruke/clan/{ivan}").text
    assert "Kao vlasnik" not in page and "Kao vlasnik" not in amir.get("/poruke/clanovi").text
    assert db.staff_unread() == 0 and db.editable_message(ivan) is None and "Pročitano" in ci.get("/poruke/nit").text


# ---------- a member's edit (5.12.2026) ----------

def test_a_member_edits_his_message_until_the_trainer_reads_it(monkeypatch):
    """The owner: "lets allow them to edit the message so that the
    accidental sends have a remedy". Today's, until the trainer opens it,
    as often as he likes, both ways (the window's JSON, the page's form);
    "uređeno" on both sides; nobody is told of an edit; none to edit, an
    emptied one, a read one and yesterday's are refused with the sentence."""
    sent = []
    monkeypatch.setattr(push, "_post", lambda url, body, headers: sent.append(url) or 201)
    ivan = make_user("ivan@test.local", sex="m")
    amir = make_user("studio@test.local", is_trainer=True)
    db.add_push_device(amir, "https://fcm.googleapis.com/fcm/send/amir", *_keys())
    ci, t = client_for("ivan@test.local"), client_for("studio@test.local")
    r = ci.post("/poruke/uredi", data={"tekst": "x"}, headers={"X-Chat": "1"})
    assert r.status_code == 400 and r.json()["error"] == "Danas nisi poslao poruku treneru, pa nemaš što urediti."
    ci.post("/poruke", data={"tekst": "Dolazim u utorak"}, headers={"X-Chat": "1"})
    assert len(sent) == 1                                                       # in the hours: the trainer's phone
    nit = ci.get("/poruke/nit").text
    assert '<summary class="act">' in nit and ">Dolazim u utorak</textarea>" in nit and "uređeno" not in nit
    r = ci.post("/poruke/uredi", data={"tekst": "Dolazim u srijedu"}, headers={"X-Chat": "1"})
    assert r.json() == {"ok": True, "error": None}
    r = ci.post("/poruke/uredi", data={"tekst": "Dolazim  u četvrtak"}, follow_redirects=False)
    assert said(r) == "/poruke?ok=Poruka je uređena." and len(sent) == 1        # an edit tells nobody
    r = ci.post("/poruke/uredi", data={"tekst": " "}, headers={"X-Chat": "1"})
    assert r.json()["error"] == db.NO_MESSAGE
    [m] = db.thread(ivan)
    assert m.body == "Dolazim u četvrtak" and m.edited_at is not None and count() == 1
    assert "uređeno" in ci.get("/poruke/nit").text
    page = t.get(f"/poruke/clan/{ivan}").text
    assert "Dolazim u četvrtak" in page and "uređeno" in page
    r = ci.post("/poruke/uredi", data={"tekst": "Ipak petak"}, follow_redirects=False)
    assert said(r) == "/poruke?error=Trener je poruku već pročitao, pa je više ne možeš urediti."
    assert db.thread(ivan)[0].body == "Dolazim u četvrtak" and "<summary" not in ci.get("/poruke/nit").text
    db.send_member_message(make_user("ana@test.local"), "Jučerašnja")
    ana = client_for("ana@test.local")
    tomorrow = config.today() + timedelta(days=1)
    monkeypatch.setattr(config, "today", lambda: tomorrow)
    r = ana.post("/poruke/uredi", data={"tekst": "Nova"}, headers={"X-Chat": "1"})
    assert r.json()["error"] == "Danas nisi poslao/la poruku treneru, pa nemaš što urediti."


def test_an_edit_and_the_trainers_reading_at_once_never_edit_what_he_read():
    """The trainer's reading holds the row (another connection, its
    transaction open); the member's edit waits for it, and once the reading
    is in, changes nothing and says so. The other way round, the reading
    reads the edited text."""
    ivan = make_user("ivan@test.local", sex="f")
    db.send_member_message(ivan, "Prva")
    got = []
    with db.engine.connect() as conn:
        tx = conn.begin()
        conn.execute(sa_text("UPDATE messages SET read_at = now() WHERE member_id = :m AND NOT from_staff"), {"m": ivan})

        def edit():
            try:
                db.edit_member_message(ivan, "Druga")
                got.append("ok")
            except ValueError as e:
                got.append(str(e))

        th = threading.Thread(target=edit)
        th.start()
        time.sleep(0.4)
        assert th.is_alive() and got == []                                   # waiting on the reading's row
        tx.commit()
        th.join(timeout=10)
    assert got == [db.READ_ALREADY] and db.thread(ivan)[0].body == "Prva"
    ana = make_user("ana@test.local")
    db.send_member_message(ana, "Prva")
    with db.engine.connect() as conn:
        tx = conn.begin()
        conn.execute(sa_text("UPDATE messages SET body = 'Druga', edited_at = now() WHERE member_id = :m"), {"m": ana})
        th = threading.Thread(target=db.mark_read, args=(ana, True))
        th.start()
        time.sleep(0.3)
        tx.commit()
        th.join(timeout=10)
    [m] = db.thread(ana)
    assert m.body == "Druga" and m.read_at is not None


# ---------- the working hours (5.12.2026) ----------

def test_the_working_hours_say_when_the_chat_is_open(monkeypatch):
    """The studio's hours until staff save their own; from a day's "from"
    up to, not at, its "until", by the Zagreb clock; a day without any is
    closed all day. Saved: every weekday written, the days left out closed;
    an "until" not after its "from" refused, nothing changed."""
    from datetime import datetime, time as dtime, timezone

    def at(day: int, hour: int, minute: int = 0) -> datetime:          # day 0 = a Monday
        return datetime(2026, 12, 7 + day, hour, minute, tzinfo=config.TZ)

    assert db.chat_hours() == {d: [(dtime(7), dtime(20))] for d in (0, 2, 3, 4)}
    assert [CHAT_OPEN(at(0, 6, 59)), CHAT_OPEN(at(0, 7)), CHAT_OPEN(at(0, 19, 59)), CHAT_OPEN(at(0, 20))] == \
        [False, True, True, False]
    assert not CHAT_OPEN(at(1, 12)) and not CHAT_OPEN(at(5, 12)) and CHAT_OPEN(at(4, 12))
    utc = datetime(2026, 12, 7, 5, 59, tzinfo=timezone.utc)                    # 06:59 in Zagreb, then 07:00
    assert not CHAT_OPEN(utc) and CHAT_OPEN(utc + timedelta(minutes=1))
    db.set_chat_hours({1: [(dtime(9), dtime(12))], 5: [(dtime(8, 30), dtime(10))]})
    assert db.chat_hours() == {1: [(dtime(9), dtime(12))], 5: [(dtime(8, 30), dtime(10))]}
    assert not CHAT_OPEN(at(0, 12)) and CHAT_OPEN(at(1, 11, 59)) and CHAT_OPEN(at(5, 8, 30))
    with pytest.raises(ValueError, match="kraj mora biti nakon početka"):
        db.set_chat_hours({2: [(dtime(10), dtime(10))]})
    with pytest.raises(ValueError, match="^Srijeda: kraj"):
        db.set_chat_hours({2: [(dtime(11), dtime(10))]})
    assert db.chat_hours() == {1: [(dtime(9), dtime(12))], 5: [(dtime(8, 30), dtime(10))]}
    # two shifts (the owner: "like 7-11 and 15-20"): open in either, closed between them
    db.set_chat_hours({0: [(dtime(7), dtime(11)), (dtime(15), dtime(20))]})
    assert db.chat_hours() == {0: [(dtime(7), dtime(11)), (dtime(15), dtime(20))]}
    assert [CHAT_OPEN(at(0, h, m)) for h, m in ((6, 59), (7, 0), (10, 59), (11, 0), (14, 59), (15, 0), (19, 59), (20, 0))] == \
        [False, True, True, False, False, True, True, False]
    with pytest.raises(ValueError, match="^Ponedjeljak: druga smjena počinje kad prva završi ili kasnije."):
        db.set_chat_hours({0: [(dtime(7), dtime(11)), (dtime(10), dtime(20))]})
    db.set_chat_hours({0: [(dtime(7), dtime(11)), (dtime(11), dtime(12))]})            # back to back: one may follow the other
    db.set_chat_hours({})
    assert db.chat_hours() == {} and not any(CHAT_OPEN(at(d, 12)) for d in range(7))


def test_staff_set_the_hours_on_postavke():
    """Poruke → Postavke: the seven days, the saved ones ticked with their
    times; a save as posted (a day not ticked closed whatever its times);
    a ticked day without its times, or with an end before its start, is
    refused and the form drawn again as typed; a member has no such page."""
    from datetime import time as dtime

    make_user("studio@test.local", is_trainer=True)
    make_user("ivan@test.local")
    t = client_for("studio@test.local")
    page = t.get("/poruke/postavke").text
    assert page.count('type="checkbox" name="dan"') == 7 and len(re.findall(r'name="dan" value="[0-6]" checked>', page)) == 4
    assert 'name="od0" value="07:00"' in page and 'name="do4" value="20:00"' in page and 'name="od1" value=""' in page
    assert 'aria-current="page">Postavke' in page and 'id="push"' in page and 'data-copy="poruke.away"' in page
    r = t.post("/poruke/postavke", data={"dan": ["1", "6"], "od1": "08:00", "do1": "16:30", "od6": "10:00",
                                          "do6": "12:00", "od3": "07:00", "do3": "20:00"}, follow_redirects=False)
    assert said(r) == "/poruke/postavke?ok=Radno vrijeme je spremljeno."
    assert db.chat_hours() == {1: [(dtime(8), dtime(16, 30))], 6: [(dtime(10), dtime(12))]}
    r = t.post("/poruke/postavke", data={"dan": ["2"], "od2": "09:00", "do2": ""})
    assert r.status_code == 200 and "Srijeda: upiši od kada i do kada." in r.text and 'name="od2" value="09:00"' in r.text
    r = t.post("/poruke/postavke", data={"dan": ["2"], "od2": "15:00", "do2": "09:00"})
    assert "Srijeda: kraj mora biti nakon početka." in r.text
    r = t.post("/poruke/postavke", data={"dan": ["2"], "od2": "07:00", "do2": "11:00", "od2_2": "15:00", "do2_2": ""})
    assert "Srijeda: za drugu smjenu upiši od kada i do kada." in r.text and 'name="od2_2" value="15:00"' in r.text
    r = t.post("/poruke/postavke", data={"dan": ["2"], "od2": "07:00", "do2": "11:00", "od2_2": "10:00", "do2_2": "20:00"})
    assert "Srijeda: druga smjena počinje kad prva završi ili kasnije." in r.text
    assert db.chat_hours() == {1: [(dtime(8), dtime(16, 30))], 6: [(dtime(10), dtime(12))]}
    r = t.post("/poruke/postavke", data={"dan": ["2"], "od2": "07:00", "do2": "11:00", "od2_2": "15:00", "do2_2": "20:00"},
               follow_redirects=False)
    assert said(r) == "/poruke/postavke?ok=Radno vrijeme je spremljeno."
    assert db.chat_hours() == {2: [(dtime(7), dtime(11)), (dtime(15), dtime(20))]}
    page = t.get("/poruke/postavke").text
    assert 'name="od2_2" value="15:00"' in page and 'name="do2_2" value="20:00"' in page and 'name="od2_0" value=""' in page
    ci = client_for("ivan@test.local")
    assert ci.get("/poruke/postavke").status_code == 403 and ci.post("/poruke/postavke", data={}).status_code == 403


def test_outside_the_hours_the_automatic_reply_and_no_notification(monkeypatch):
    """Outside them the message goes in, the member has the automatic reply
    at once (the slot as Amir left it, after his message, no writer's,
    "automatska poruka" beside it) and nobody's phone is told; the inbox
    shows his message, not the reply. In them, every staff device is told
    (the trainer's and the owner's), with who wrote and his first words. An
    emptied reply text sends none; a refused message gets none."""
    calls = []
    monkeypatch.setattr(push, "_post", lambda url, body, headers: calls.append(url) or 201)
    ivan, ana, sara = make_user("ivan@test.local", sex="m"), make_user("ana@test.local"), make_user("sara@test.local")
    amir = make_user("studio@test.local", is_trainer=True)
    owner = make_user("trener@test.local")
    db.add_push_device(amir, "https://fcm.googleapis.com/fcm/send/amir", *_keys())
    db.add_push_device(owner, "https://fcm.googleapis.com/fcm/send/vlasnik", *_keys())
    db.add_push_device(ana, "https://fcm.googleapis.com/fcm/send/ana", *_keys())
    monkeypatch.setattr(db, "chat_open", lambda now=None: False)
    ci = client_for("ivan@test.local")
    r = ci.post("/poruke", data={"tekst": "Navečer pitam"}, headers={"X-Chat": "1"})
    assert r.json() == {"ok": True, "error": None} and calls == []
    mine, reply = db.thread(ivan)
    assert (mine.body, mine.from_staff) == ("Navečer pitam", False)
    assert (reply.from_staff, reply.auto, reply.sender_id, reply.body) == (True, True, None, copy.SLOTS["poruke.away"].default)
    nit = ci.get("/poruke/nit").text
    assert "Čestitamo, otključali ste nagradu: 10 čučnjeva" in nit and '<span class="t">automatska poruka</span>' in nit
    assert ci.post("/poruke", data={"tekst": "Opet"}, headers={"X-Chat": "1"}).status_code == 400 and count() == 2
    t = client_for("studio@test.local")
    inbox = t.get("/poruke/clanovi").text
    assert "Navečer pitam" in inbox and "Čestitamo" not in inbox and 'class="ib-new">1<' in inbox
    assert "automatska poruka" in t.get(f"/poruke/clan/{ivan}").text
    db.set_copy("poruke.away", "", amir)                                         # Amir emptied it: none
    client_for("sara@test.local").post("/poruke", data={"tekst": "Bez odgovora"}, headers={"X-Chat": "1"})
    assert [m.body for m in db.thread(sara)] == ["Bez odgovora"]
    monkeypatch.setattr(db, "chat_open", lambda now=None: True)
    client_for("ana@test.local").post("/poruke", data={"tekst": "Danju pitam nešto dugo " + "riječ " * 40},
                                      headers={"X-Chat": "1"})
    assert sorted(u.rsplit("/", 1)[1] for u in calls) == ["amir", "vlasnik"]          # staff's, never a member's
    assert [m.body for m in db.thread(ana)] == ["Danju pitam nešto dugo " + " ".join(["riječ"] * 40)]


def test_staff_switch_their_own_notifications_on_and_their_test_says_what_they_get(monkeypatch):
    """Since 5.12.2026 a staff account switches its own on (Postavke; the
    profile's routes, and since 16.12.2026 its own profile's card too:
    tests/test_push.py); while acting as a member never. Its test
    notification speaks of a member's message."""
    make_user("studio@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local")
    t = client_for("studio@test.local")
    endpoint = "https://fcm.googleapis.com/fcm/send/amir"
    p256dh, secret = _keys()
    assert 'id="push"' in t.get("/profil").text and 'id="push"' in t.get("/poruke/postavke").text
    assert t.post("/profil/obavijesti", data={"endpoint": endpoint, "p256dh": p256dh, "auth_key": secret}).json() == \
        {"ok": True, "on": True}
    assert [d.endpoint for d in db.staff_push_devices()] == [endpoint]
    sent = []
    monkeypatch.setattr("qmt.reminders.notify", lambda devices, message, ttl: sent.append(message) or True)
    assert t.post("/profil/obavijesti/proba", data={"endpoint": endpoint}).json()["ok"] is True
    assert sent[-1]["body"] == "Ovako ćeš dobiti obavijest kad ti član napiše poruku." and sent[-1]["url"] == "/poruke/clanovi"
    assert t.post(f"/kao/{ivan}", follow_redirects=False).status_code == 303
    r = t.post(f"/profil/obavijesti?kao={ivan}", data={"endpoint": endpoint + "2", "p256dh": p256dh, "auth_key": secret,
                                                       "kao": str(ivan)}, headers={"X-QMT-Kao": str(ivan)})
    assert r.status_code == 403 and len(db.staff_push_devices()) == 1 and db.push_devices_of(ivan) == []


# ---------- messages to many (5.12.2026) ----------

def test_a_message_to_many_goes_to_each_chosen_member_s_chat_and_phone(monkeypatch):
    """Sent to the chosen alone (a staff account or none among them passed
    over), one row and a copy in each thread, marked "obavijest"; each
    member's devices told, and on how many phones it landed kept; the
    inbox lists none of it; read counts as members open their chat; a
    member's reply is his day's one and lands in the inbox; the list of
    sent ones says to whom (a whole group's word, else "Odabrani")."""
    calls = []
    monkeypatch.setattr(push, "_post", lambda url, body, headers: calls.append(url) or 201)
    ivan = make_user("ivan@test.local", plans=("grupni",))
    ana = make_user("ana@test.local", plans=("online",))
    sara = make_user("sara@test.local")
    amir = make_user("studio@test.local", is_trainer=True)
    db.add_push_device(ivan, "https://fcm.googleapis.com/fcm/send/ivan", *_keys())
    db.add_push_device(amir, "https://fcm.googleapis.com/fcm/send/amir", *_keys())
    t = client_for("studio@test.local")
    page = t.get("/poruke/obavijesti").text
    ticked = lambda html: len(re.findall(r'name="clan" value="[0-9]+" checked>', html))   # the members', not the switches'
    assert page.count('name="clan"') == 3 and ticked(page) == 0 and 'aria-current="page">Obavijesti' in page
    assert re.search(r'data-ids="[0-9]+">Dvorana <span class="bc-gn">1</span>', page)
    assert page.count('type="checkbox" name="clan"') == 3
    grupa = t.get("/poruke/obavijesti?grupa=svi").text
    assert ticked(grupa) == 3 and re.search(r'aria-current="true">Svi', grupa)
    r = t.post("/poruke/obavijesti", data={"tekst": "Sutra zatvoreno.", "clan": [str(ivan), str(ana), str(sara), str(amir), "999"]},
               follow_redirects=False)
    assert said(r) == "/poruke/obavijesti?ok=Obavijest je poslana: 3 člana."
    assert calls == ["https://fcm.googleapis.com/fcm/send/ivan"]                 # members' devices, not staff's
    with db.session_scope() as s:
        [b] = s.scalars(select(Broadcast)).all()
        assert (b.recipients, b.pushed, b.audience, b.sender_id) == (3, 1, "Svi", amir)
    assert sorted(m.member_id for m in _all_messages()) == sorted([ivan, ana, sara])
    nit = client_for("ana@test.local").get("/poruke/nit").text
    assert "Sutra zatvoreno." in nit and '<span class="t">obavijest</span>' in nit
    assert db.inbox() == [] and "Još nema poruka." in t.get("/poruke/clanovi").text
    sent_list = t.get("/poruke/obavijesti").text
    assert "Sutra zatvoreno." in sent_list and "3 člana · na mobitel: 1 · pročitalo: 1" in sent_list
    ci = client_for("ivan@test.local")
    home = ci.get("/").text
    assert '<span class="chat-dot" aria-hidden="true">1</span>' in home
    ci.post("/poruke", data={"tekst": "Hvala!"}, headers={"X-Chat": "1"})
    assert [r.member.id for r in db.inbox()] == [ivan] and db.inbox()[0].last.body == "Hvala!"
    assert ci.post("/poruke", data={"tekst": "Još"}, headers={"X-Chat": "1"}).status_code == 400
    t.post("/poruke/obavijesti", data={"tekst": "Samo dvorana", "clan": [str(ivan)]})
    t.post("/poruke/obavijesti", data={"tekst": "Dvoje", "clan": [str(ivan), str(sara)]})
    words = re.findall(r'<p class="bc-facts"><time[^>]*>[^<]*</time> · [^<]* · ([^<]*)</p>', t.get("/poruke/obavijesti").text)
    assert words == ["Odabrani", "Dvorana", "Svi"]


def _all_messages() -> list[Message]:
    with db.session_scope() as s:
        return list(s.scalars(select(Message).order_by(Message.id)))


def test_a_message_to_many_refused_drawn_again_and_the_test_to_one_s_own_phone(monkeypatch):
    """No text or nobody chosen: refused, nothing stored, the form drawn
    again as filled. "Pošalji meni probno": to the sender's own devices
    alone, nothing stored (JSON for the script, the page without it); none
    switched on, it says where. A member may do none of it."""
    calls = []
    monkeypatch.setattr(push, "_post", lambda url, body, headers: calls.append(url) or 201)
    ivan = make_user("ivan@test.local")
    amir = make_user("studio@test.local", is_trainer=True)
    db.add_push_device(ivan, "https://fcm.googleapis.com/fcm/send/ivan", *_keys())
    t = client_for("studio@test.local")
    r = t.post("/poruke/obavijesti", data={"tekst": "Nitko", "clan": []})
    assert r.status_code == 200 and db.NO_RECIPIENTS in r.text and ">Nitko</textarea>" in r.text
    r = t.post("/poruke/obavijesti", data={"tekst": " ", "clan": [str(ivan)]})
    assert db.NO_MESSAGE in r.text and re.search(rf'value="{ivan}" checked>', r.text)
    r = t.post("/poruke/obavijesti/proba", data={"tekst": "Proba"}, headers={"X-Proba": "1"})
    assert r.json() == {"ok": False, "say": "Na tvom računu obavijesti nisu uključene: uključi ih pod Postavke, na ovom uređaju."}
    db.add_push_device(amir, "https://fcm.googleapis.com/fcm/send/amir", *_keys())
    r = t.post("/poruke/obavijesti/proba", data={"tekst": "Proba"}, headers={"X-Proba": "1"})
    assert r.json() == {"ok": True, "say": "Probna obavijest je poslana na tvoje uređaje."}
    r = t.post("/poruke/obavijesti/proba", data={"tekst": "Proba", "clan": [str(ivan)]})
    assert "Probna obavijest je poslana" in r.text and re.search(rf'value="{ivan}" checked>', r.text)
    assert calls == ["https://fcm.googleapis.com/fcm/send/amir"] * 2 and count() == 0
    with db.session_scope() as s:
        assert s.scalar(select(func.count()).select_from(Broadcast)) == 0
    ci = client_for("ivan@test.local")
    for path in ("/poruke/obavijesti", "/poruke/obavijesti/proba"):
        assert ci.post(path, data={"tekst": "x", "clan": [str(ivan)]}).status_code == 403
    assert ci.get("/poruke/obavijesti").status_code == 403


def test_the_sent_list_reads_the_same_statements_for_many():
    """Three statements for the list of sent ones whatever their number."""
    from sqlalchemy import event

    amir = make_user("studio@test.local", is_trainer=True)
    ids = [make_user(f"m{n}@test.local") for n in range(4)]
    seen = []

    def counted(*args):
        seen.append(1)

    db.send_broadcast(amir, "a", ids, "Svi")
    event.listen(db.engine, "before_cursor_execute", counted)
    try:
        assert len(db.sent_broadcasts()) == 1
        few = len(seen)
        for n in range(6):
            db.send_broadcast(amir, f"b{n}", ids[:2], "Odabrani")
        seen.clear()
        assert len(db.sent_broadcasts()) == 7 and len(seen) == few
    finally:
        event.remove(db.engine, "before_cursor_execute", counted)


def test_staff_write_to_any_member_first_and_the_title_says_which_it_is(monkeypatch):
    """The owner: "Amir … should be able to send a message to anyone at any
    time": Razgovori's "Nova poruka" lists every member (none of staff),
    each a way into his thread, written or not; staff write first there.
    The member's notification: "Poruka od trenera" for a message he did
    not answer to, "Trener ti je odgovorio" for one after his own; since
    15.12.2026 with its writer's name, "Nova poruka: Studio" and "Odgovor:
    Studio" (the roles: tests/test_uloge.py)."""
    titles = []
    monkeypatch.setattr("qmt.reminders.notify", lambda devices, message, ttl: titles.append(message["title"]) or True)
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    amir = make_user("studio@test.local", is_trainer=True)
    make_user("trener@test.local")
    db.add_push_device(ivan, "https://fcm.googleapis.com/fcm/send/ivan", *_keys())
    t = client_for("studio@test.local")
    page = t.get("/poruke/clanovi").text
    assert re.findall(r'<li data-find="[^"]*"><a href="/poruke/clan/([0-9]+)">', page) == [str(ana), str(ivan)]
    assert "Još nema poruka." in page                                           # the inbox itself: no thread yet
    assert "Možeš mu pisati prvi" in t.get(f"/poruke/clan/{ivan}").text
    t.post(f"/poruke/clan/{ivan}", data={"tekst": "Bok Ivane, kako koljeno?"})
    db.send_member_message(ivan, "Bolje, hvala!")
    t.post(f"/poruke/clan/{ivan}", data={"tekst": "Super."})
    t.post(f"/poruke/clan/{ivan}", data={"tekst": "Vidimo se u srijedu."})
    db.send_broadcast(amir, "Svima", [ivan], "Svi")
    t.post(f"/poruke/clan/{ivan}", data={"tekst": "I ponesi uteg."})
    assert titles == ["Nova poruka: Studio", "Odgovor: Studio", "Nova poruka: Studio", "Nova poruka: Studio"]
    assert [r.member.id for r in db.inbox()] == [ivan]


def test_the_third_migration_a_second_shift_and_back():
    path = ROOT / "alembic" / "versions" / "c3f8e1a6b527_chat_hours_second_shift.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert mig.down_revision == "a7e2c5f9d318"
    with db.engine.connect() as conn:
        with conn.begin() as tx:
            def run(step):
                with Operations.context(MigrationContext.configure(conn)):
                    step()

            run(mig.downgrade)
            cols = conn.execute(sa_text("SELECT column_name FROM information_schema.columns WHERE table_name = 'chat_hours'")).scalars().all()
            assert "opens2" not in cols
            run(mig.upgrade)
            add = "INSERT INTO chat_hours VALUES (:d, CAST(:o AS time), CAST(:c AS time), CAST(:o2 AS time), CAST(:c2 AS time))"
            conn.execute(sa_text(add), {"d": 0, "o": "07:00", "c": "11:00", "o2": "15:00", "c2": "20:00"})
            for o, c, o2, c2 in (("07:00", "11:00", "10:00", "20:00"), ("07:00", "11:00", "15:00", None),
                                 (None, None, "15:00", "20:00"), ("07:00", "11:00", "16:00", "15:00")):
                with pytest.raises(IntegrityError, match="ck_chat_hours_second"), conn.begin_nested():
                    conn.execute(sa_text(add), {"d": 1, "o": o, "c": c, "o2": o2, "c2": c2})
            tx.rollback()


def test_the_second_migration_and_back():
    """Its columns, tables and CHECKs; back down, the automatic replies and
    the copies of messages to many go, the rest stays."""
    path = ROOT / "alembic" / "versions" / "a7e2c5f9d318_chat_edits_hours_broadcasts.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert mig.down_revision == "e8c4a2f6d913"
    ivan = make_user("ivan@test.local")
    amir = make_user("studio@test.local", is_trainer=True)
    db.send_member_message(ivan, "moja", away="auto")
    db.send_broadcast(amir, "svima", [ivan], "Svi")
    with db.engine.connect() as conn:
        with conn.begin() as tx:
            def run(step):
                with Operations.context(MigrationContext.configure(conn)):
                    step()

            run(mig.downgrade)
            assert conn.execute(sa_text("SELECT body FROM messages ORDER BY id")).scalars().all() == ["moja"]
            assert conn.execute(sa_text("SELECT to_regclass('broadcasts'), to_regclass('chat_hours')")).one() == (None, None)
            run(mig.upgrade)
            add = ("INSERT INTO messages (member_id, sender_id, from_staff, body, day, auto, edited_at) "
                   "VALUES (:m, :m, :s, 'b', current_date + :d, :a, :e)")
            for staff, auto, edited, name in ((False, True, None, "ck_messages_staff_kinds"),
                                              (True, False, "now", "ck_messages_edited")):
                with pytest.raises(IntegrityError, match=name), conn.begin_nested():
                    conn.execute(sa_text(add.replace(":e", "now()" if edited else "NULL")),
                                 {"m": ivan, "s": staff, "a": auto, "d": 1})
            for opens, closes in (("10:00", "10:00"), ("10:00", None)):
                with pytest.raises(IntegrityError, match="ck_chat_hours_span"), conn.begin_nested():
                    conn.execute(sa_text("INSERT INTO chat_hours VALUES (1, CAST(:o AS time), CAST(:c AS time))"),
                                 {"o": opens, "c": closes})
            tx.rollback()


def test_the_migration_makes_the_table_and_its_one_a_day_and_back():
    path = ROOT / "alembic" / "versions" / "e8c4a2f6d913_messages.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert mig.down_revision == "b5d1f3a7c902"
    ivan = make_user("ivan@test.local")
    with db.engine.connect() as conn:
        with conn.begin() as tx:
            def run(step):
                with Operations.context(MigrationContext.configure(conn)):
                    step()

            run(mig.downgrade)
            assert conn.execute(sa_text("SELECT to_regclass('messages')")).scalar() is None
            run(mig.upgrade)
            add = "INSERT INTO messages (member_id, sender_id, from_staff, body, day) VALUES (:m, :m, :s, :b, current_date)"
            conn.execute(sa_text(add), {"m": ivan, "s": False, "b": "a"})
            conn.execute(sa_text(add), {"m": ivan, "s": True, "b": "b"})          # staff: no limit
            conn.execute(sa_text(add), {"m": ivan, "s": True, "b": "c"})
            for body, staff, name in (("d", False, "uq_messages_member_day"), ("", True, "ck_messages_body"),
                                      ("x" * 1001, True, "ck_messages_body")):
                with pytest.raises(IntegrityError, match=name), conn.begin_nested():
                    conn.execute(sa_text(add), {"m": ivan, "s": staff, "b": body})
            tx.rollback()


# ---------- whose address a thread is (6.12.2026, the owner: "sure, lets add an email") ----------

def test_staff_see_whose_address_a_thread_is_and_the_member_does_not():
    """Staff's inbox and a thread's head say the member's email, muted and
    small under his name (Razgovori's row a line of its own, .ib-mail,
    between his name and his last message; the thread's .chat-mail,
    wrapping anywhere), on the owner's mirror of both too; a member with
    no name, titled by his email, gets no second one in the row. A
    member's own chat never says it."""
    ivan = make_user("ivan@test.local")
    db.send_member_message(ivan, "Pitanje")
    nameless = db.create_user("bez.imena@test.local", "", auth.hash_password("lozinka123")).id
    db.mark_email_verified("bez.imena@test.local")
    db.send_member_message(nameless, "I ja")
    make_user("studio@test.local", is_trainer=True)
    make_user("trener@test.local")                                       # the owner: his mirror
    for who in ("studio@test.local", "trener@test.local"):
        c = client_for(who)
        inbox = c.get("/poruke/clanovi").text
        rows = {re.search(r'href="/poruke/clan/(\d+)"', row).group(1): row
                for row in inbox.split('<li class="ib-row')[1:]}
        row = rows[str(ivan)].split("</li>")[0]
        assert '<span class="ib-mail">ivan@test.local</span>' in row, who
        assert row.index('class="ib-name"') < row.index('class="ib-mail"') < row.index('class="ib-last"'), who
        assert "ib-mail" not in rows[str(nameless)].split("</li>")[0], who
        thread = c.get(f"/poruke/clan/{ivan}").text
        assert f'<p class="hint chat-mail">ivan@test.local · <a class="tlink" href="/karton/{ivan}">' in thread, who
    ci = client_for("ivan@test.local")
    page = ci.get("/poruke").text
    assert "ivan@test.local" not in page.split('<div class="chat-page">')[1].split("</main>")[0]
    assert "ivan@test.local" not in ci.get("/poruke/nit").text


# ---------- in a browser ----------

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


@pytest.mark.parametrize("width", [360, 390, 1280])
def test_the_bubble_opens_the_window_sends_and_says_the_limit(server, width):
    """A tap on the bubble opens the window (a sheet from the bottom on a
    phone, above the bubble on a computer), its thread scrolled to the
    newest and the trainer's reply read (the dot goes); a message sent
    lands in the thread and the box becomes the day's limit; a second
    try's refusal is the server's sentence. The bubble is a 56px target,
    16px from the window's foot; nothing is wider than the page; no
    script error."""
    from playwright.sync_api import sync_playwright

    ivan = make_user("ivan@test.local", sex="f")
    amir = make_user("studio@test.local", is_trainer=True)
    db.send_staff_message(amir, ivan, "Dobrodošla!")
    phone = width < 600
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": width, "height": 800}, has_touch=phone)
        ctx.add_init_script("try { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())) } catch (e) {}")
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(server + "/login")
        form = pg.locator("main form").first
        form.locator("input[name=email]").fill("ivan@test.local")
        form.locator("input[name=password]").fill("lozinka123")
        form.locator("button[type=submit]").click()
        pg.wait_for_url(server + "/")
        pg.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
        fab = pg.evaluate("(() => { const r = document.querySelector('#chatFab').getBoundingClientRect(); return [r.width, r.height, innerHeight - r.bottom, document.querySelector('.chat-dot').textContent] })()")
        assert fab == [56, 56, 16, "1"], fab
        pg.click("#chatFab")
        pg.wait_for_selector("#chatDlg[open] [data-chat-thread]")
        box = pg.evaluate("(() => { const r = document.querySelector('#chatDlg').getBoundingClientRect(); return [r.left, r.right, innerWidth, innerHeight - r.bottom] })()")
        if phone:
            assert box[0] == 0 and box[1] == box[2] and box[3] <= 1, box
        else:
            assert box[1] < box[2] and box[3] > 56, box
        assert pg.locator("#chatFab .chat-dot").count() == 0 and db.member_unread(ivan) == 0
        pg.fill("#chatText", "Imam pitanje o treningu.")
        pg.click("[data-chat-form] [type=submit]")
        pg.wait_for_selector("#chatDlg .chat-limit")
        rows = pg.evaluate("[...document.querySelectorAll('#chatDlg .chat-row')].map(r => [r.className, r.querySelector('.chat-msg').textContent])")
        assert rows == [["chat-row", "Dobrodošla!"], ["chat-row mine", "Imam pitanje o treningu."]]
        assert pg.locator("#chatDlg .chat-limit").inner_text() == "Danas si već poslala poruku. Sljedeću možeš poslati sutra."
        assert pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") == 0
        # 5.12.2026: "Uredi poruku" opens her text in a box with the focus, "Spremi" changes it in place
        pg.click("#chatDlg .chat-edit summary")
        pg.wait_for_function("document.activeElement && document.activeElement.id === 'chatEdit'")   # the toggle event comes after
        pg.fill("#chatEdit", "Imam pitanje o prehrani.")
        pg.click("#chatDlg .chat-edit [type=submit]")
        pg.wait_for_function("document.querySelector('#chatDlg .chat-row.mine .chat-msg').textContent === 'Imam pitanje o prehrani.'")
        assert "uređeno" in pg.locator("#chatDlg .chat-row.mine .chat-meta").inner_text()
        pg.click("#chatDlg .fb-x button")
        assert not pg.locator("#chatDlg").evaluate("d => d.open")
        browser.close()
    assert errors == [] and count() == 2 and db.thread(ivan)[-1].body == "Imam pitanje o prehrani."


@pytest.mark.parametrize("width", [360, 390, 1280])
def test_staff_pages_fit_and_a_chip_ticks_its_group(server, width):
    """Poruke's three pages, nothing wider than the page; on Obavijesti a
    chip ticks its group alone (the count, the chip pressed), a name
    unticked by hand presses none, the search narrows the rows, and the
    send asks first, naming how many; on Postavke a day not ticked dims
    its times. No script error."""
    from playwright.sync_api import sync_playwright

    make_user("ivan@test.local", plans=("grupni",))
    make_user("ana@test.local", plans=("online",))
    make_user("sara@test.local")
    make_user("studio@test.local", is_trainer=True)
    phone = width < 600
    wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": width, "height": 800}, has_touch=phone)
        ctx.add_init_script("try { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())) } catch (e) {}")
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(server + "/login")
        form = pg.locator("main form").first
        form.locator("input[name=email]").fill("studio@test.local")
        form.locator("input[name=password]").fill("lozinka123")
        form.locator("button[type=submit]").click()
        pg.wait_for_load_state()
        pg.goto(server + "/poruke/obavijesti")
        assert pg.evaluate(wide) == 0
        n = lambda: pg.locator("[data-bc-n]").inner_text()
        pressed = lambda: pg.evaluate("[...document.querySelectorAll('.bc-chips [aria-current]')].map(a => a.firstChild.textContent.trim())")
        pg.click(".bc-chips a:has-text('Dvorana')")
        assert n() == "1" and pressed() == ["Dvorana"] and pg.locator("input[name=clan]:checked").count() == 1
        pg.click(".bc-chips a:has-text('Svi')")
        assert n() == "3" and pressed() == ["Svi"]
        pg.click(".bc-list label:has-text('Sara')")
        assert n() == "2" and pressed() == []
        pg.fill(".bc-find input", "ana")
        assert pg.locator(".bc-list li[data-find]:visible").count() == 1
        pg.fill(".bc-find input", "")
        pg.fill("#bcText", "Sutra radimo od 9.")
        pg.click("form[data-bc] .btn")
        pg.wait_for_selector("#confirmDlg[open]")
        assert "2 člana" in pg.locator("#confirmText").inner_text()
        pg.click("#confirmGo")
        pg.wait_for_url("**/poruke/obavijesti?ok=*")
        assert "Obavijest je poslana: 2 člana." in pg.locator(".alert.ok").inner_text() and pg.evaluate(wide) == 0
        pg.goto(server + "/poruke/postavke")
        assert pg.evaluate(wide) == 0
        assert pg.locator("input[name=od1]").is_disabled() and not pg.locator("input[name=od0]").is_disabled()
        first = pg.locator(".hours li").first
        assert first.locator("[data-second]").is_hidden() and first.locator("[data-add]").is_visible()
        first.locator("[data-add]").click()                                          # a second shift
        assert first.locator("input[name=od2_0]").is_visible() and pg.evaluate("document.activeElement.name") == "od2_0"
        pg.fill("input[name=od2_0]", "15:00")
        pg.fill("input[name=do2_0]", "20:00")
        assert pg.evaluate(wide) == 0
        first.locator("[data-drop]").click()
        assert first.locator("[data-second]").is_hidden() and pg.locator("input[name=od2_0]").input_value() == ""
        pg.click(".hours li:first-child .day")
        assert pg.locator("input[name=od0]").is_disabled() and first.locator("[data-add]").is_hidden()
        pg.goto(server + "/poruke/clanovi")
        assert pg.evaluate(wide) == 0
        pg.click("details.nw > summary")                                            # "Nova poruka"
        pg.wait_for_function("document.activeElement && document.activeElement.type === 'search'")
        assert pg.locator(".nw-list li[data-find]:visible").count() == 3 and pg.evaluate(wide) == 0
        pg.keyboard.type("sara")
        assert pg.locator(".nw-list li[data-find]:visible").count() == 1
        pg.keyboard.press("Enter")
        pg.wait_for_url("**/poruke/clan/*")
        assert "Možeš mu pisati prvi" in pg.locator(".chat-card").inner_text() and pg.evaluate(wide) == 0
        browser.close()
    assert errors == []
    with db.session_scope() as s:
        assert [b.recipients for b in s.scalars(select(Broadcast))] == [2]


@pytest.mark.parametrize("width", [360])
def test_a_long_email_fits_a_phone_on_staffs_two_pages(server, width):
    """A member's email can be long and break nowhere: under his name in
    Razgovori and in his thread's head it wraps, and so does a thread's
    title that is his email (no name yet): nothing wider than a phone of
    360 px (6.12.2026, the owner: "sure, lets add an email")."""
    from playwright.sync_api import sync_playwright

    named = make_user("vrlo.dugacka.adresa.clana.koja.se.nigdje.ne.lomi@primjer-domene-teretane.test.local")
    nameless = db.create_user("bez.imena.ali.s.vrlo.dugackom.adresom.koja.se.ne.lomi@primjer-domene.test.local", "",
                              auth.hash_password("lozinka123")).id
    db.mark_email_verified("bez.imena.ali.s.vrlo.dugackom.adresom.koja.se.ne.lomi@primjer-domene.test.local")
    for uid in (named, nameless):
        db.send_member_message(uid, "Pitanje")
    make_user("studio@test.local", is_trainer=True)
    wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": width, "height": 800}, has_touch=True)
        ctx.add_init_script("try { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())) } catch (e) {}")
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(server + "/login")
        form = pg.locator("main form").first
        form.locator("input[name=email]").fill("studio@test.local")
        form.locator("input[name=password]").fill("lozinka123")
        form.locator("button[type=submit]").click()
        pg.wait_for_load_state()
        for path in ("/poruke/clanovi", f"/poruke/clan/{named}", f"/poruke/clan/{nameless}"):
            pg.goto(server + path)
            assert pg.evaluate(wide) == 0, path
        pg.goto(server + "/poruke/clanovi")
        assert pg.locator(".ib-mail").count() == 1 and pg.locator(".ib-mail").first.is_visible()
        browser.close()
    assert errors == []


# ---------- the number on the installed app's icon (10.12.2026) ----------
#
# The owner: "can we have a notification on the app when downloaded to show
# the number of notifications which were not read. The number of messages
# that are unread for now". A browser's badge calls and this app's waiting
# notifications, stubbed before any script of a page runs: what the page
# asks of them is kept in window.__badge and window.__closed.

BADGE_STUB = """
window.__badge = []; window.__closed = [];
navigator.setAppBadge = n => { window.__badge.push(["set", n]); return Promise.resolve(); };
navigator.clearAppBadge = () => { window.__badge.push(["clear"]); return Promise.resolve(); };
const __notes = TAGS.map(tag => ({ tag, close() { window.__closed.push(tag); } }));
if (navigator.serviceWorker) {
  navigator.serviceWorker.getRegistration = () => Promise.resolve({ getNotifications: () => Promise.resolve(__notes) });
}
try {
  localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now()));
  localStorage.setItem('qmt-push-ask', String(Date.now()));
} catch (e) {}
"""


def _badge_page(p, tags: list[str]):
    """A phone's page whose badge calls and notifications are the stub's."""
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 390, "height": 800}, has_touch=True)
    ctx.add_init_script(BADGE_STUB.replace("TAGS", json.dumps(tags)))
    return browser, ctx.new_page()


def _log_in(pg, server: str, email: str) -> None:
    pg.goto(server + "/login")
    form = pg.locator("main form").first
    form.locator("input[name=email]").fill(email)
    form.locator("input[name=password]").fill("lozinka123")
    form.locator("button[type=submit]").click()
    pg.wait_for_load_state()


def test_a_members_pages_set_his_number_and_reading_clears_it(server):
    """A member with two unread messages from the trainer: every page sets
    the app's number to them as it loads; the bubble's window reads them,
    closes his waiting message notifications (poruka-…, no other kind) and
    clears the number; /poruke the same; a guest's page (after Odjava)
    clears it. No script error."""
    from playwright.sync_api import sync_playwright

    ivan = make_user("ivan@test.local")
    amir = make_user("studio@test.local", is_trainer=True)
    for text in ("Prvo", "Drugo"):
        db.send_staff_message(amir, ivan, text)
    tags = ["poruka-41", "poruka-42", "termin", "istekla-grupni"]
    with sync_playwright() as p:
        browser, pg = _badge_page(p, tags)
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        _log_in(pg, server, "ivan@test.local")
        pg.goto(server + "/raspored")
        pg.wait_for_function("window.__badge.length > 0")
        assert pg.evaluate("window.__badge") == [["set", 2]] and pg.evaluate("window.__closed") == []
        pg.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
        pg.click("#chatFab")
        pg.wait_for_function("window.__closed.length === 2 && window.__badge.length === 2")
        assert sorted(pg.evaluate("window.__closed")) == ["poruka-41", "poruka-42"]
        assert pg.evaluate("window.__badge") == [["set", 2], ["clear"]] and db.member_unread(ivan) == 0
        db.send_staff_message(amir, ivan, "Treće")
        pg.goto(server + "/poruke")
        pg.wait_for_function("window.__closed.length === 2")
        assert pg.evaluate("window.__badge") == [["clear"]] and db.member_unread(ivan) == 0
        pg.goto(server + "/")
        pg.wait_for_function("window.__badge.length > 0")
        assert pg.evaluate("window.__badge") == [["clear"]]
        with pg.expect_navigation():
            pg.evaluate("document.querySelector('form[action=\"/logout\"]').submit()")
        pg.wait_for_load_state()
        pg.wait_for_function("window.__badge.length > 0")
        assert pg.evaluate("window.__badge") == [["clear"]] and "/login" not in pg.url
        browser.close()
    assert errors == []


def test_staffs_pages_set_the_members_number_and_a_thread_clears_its_own(server):
    """Staff with two members' unread messages: a page sets the number to
    them, in the member view too; opening one member's thread closes his
    waiting notifications alone (poruka-<his id>-…) and sets what is left;
    while staff act as a member the number is left alone (no call). No
    script error."""
    from playwright.sync_api import sync_playwright

    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    make_user("studio@test.local", is_trainer=True)
    db.send_member_message(ivan, "Pitanje")
    db.send_member_message(ana, "I ja")
    tags = [f"poruka-{ivan}-1", f"poruka-{ivan}-2", f"poruka-{ana}-3", "proba"]
    with sync_playwright() as p:
        browser, pg = _badge_page(p, tags)
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        _log_in(pg, server, "studio@test.local")
        pg.goto(server + "/poruke/clanovi")
        pg.wait_for_function("window.__badge.length > 0")
        assert pg.evaluate("window.__badge") == [["set", 2]]
        pg.goto(server + f"/poruke/clan/{ivan}")
        pg.wait_for_function("window.__closed.length === 2")
        assert sorted(pg.evaluate("window.__closed")) == [f"poruka-{ivan}-1", f"poruka-{ivan}-2"]
        assert pg.evaluate("window.__badge") == [["set", 1]] and db.staff_unread() == 1
        with pg.expect_navigation():
            pg.evaluate("document.querySelector('form[action=\"/pogled\"]').submit()")   # the member view
        pg.wait_for_load_state()
        pg.wait_for_function("window.__badge.length > 0")
        assert pg.evaluate("window.__badge") == [["set", 1]]
        pg.goto(server + "/kao")
        with pg.expect_navigation():
            pg.evaluate(f"document.querySelector('form[action=\"/kao/{ana}\"]').submit()")   # into Ana's account
        pg.wait_for_load_state()
        assert pg.evaluate("document.body.dataset.kao") == str(ana)
        pg.goto(server + "/raspored")
        pg.wait_for_load_state()
        pg.wait_for_timeout(300)
        assert pg.evaluate("document.body.dataset.kao") == str(ana)
        assert pg.evaluate("window.__badge") == [] and pg.evaluate("window.__closed") == []
        browser.close()
    assert errors == []
