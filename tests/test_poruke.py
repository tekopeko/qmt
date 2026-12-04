"""The chat with the trainer (3.12.2026).

The owner: "a chat in the app which will be a chat with the trainer Amir.
Amir will see messages in his inbox, the chat box for users will be a bubble
in the lower part of the screen … Users will have a limit of one message per
day sent to Amir via the app." Here: one a day, even sent at once (two
connections); the texts it takes; the inbox and its counts, read as it
opens; replies without a limit and their notification; who may do what
(guests, staff, staff acting as a member); where the bubble is; the window
in a browser on a phone; the migration.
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

from qmt import auth, config, db, push
from qmt.models import Base, Message, User
from qmt.web.app import app

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8127    # test_copy's server is 8111, the others' 8112 to 8126


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


def make_user(email: str, is_trainer: bool = False, sex: str | None = None, plans: tuple[str, ...] = ()) -> int:
    u = db.create_user(email, email.split("@")[0].capitalize(), auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, email.split("@")[0].capitalize(), "Test", date(1990, 1, 1), "", sex=sex)
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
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
    assert 'name="tekst"' not in page and "Danas si već poslao poruku. Sljedeću možeš poslati sutra." in page
    tomorrow = config.today() + timedelta(days=1)
    monkeypatch.setattr(config, "today", lambda: tomorrow)
    assert 'name="tekst"' in ci.get("/poruke").text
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
    assert nit.count('class="chat-row"') == 3 and nit.count('class="chat-row mine"') == 1 and "Trener" in nit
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
    assert "Bok Ivane" in page and 'name="tekst"' not in page and 'id="chatFab"' not in t.get(f"/?kao={ivan}").text
    r = t.post(f"/poruke?kao={ivan}", data={"tekst": "u njegovo ime"}, headers={"X-Chat": "1"})
    assert r.json() == {"ok": False, "error": "Poruku treneru piše član sam."} and count() == 1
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
        pg.click("#chatDlg .fb-x button")
        assert not pg.locator("#chatDlg").evaluate("d => d.open")
        browser.close()
    assert errors == [] and count() == 2
