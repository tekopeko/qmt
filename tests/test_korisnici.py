"""Korisnici (/korisnici) for staff, its search, and deleting an account
(7.12.2026).

The owner: "He should be able to delete a user from the app completely.
Lets allow him to use the Korisnici tab where he can delete a user and all
of its content completely" … "Lets implement a search bar as well on the
Korisnici tab" (him: the trainer). Until then the page was the owner's
alone, a wide table that scrolled sideways on a phone.

Staff see every account as the admin's lists of members show theirs (a
name in its status's colour, the email, its role, a member's plans, "čeka
potvrdu", the day it registered), searched as /clanarine is; the roles stay
the owner's (their controls on his page alone, their post _require_owner's).
A member's account is deleted with everything that hangs on it by ON DELETE
CASCADE and his stored files after the transaction (db.delete_account); the
ledger keeps its rows without his id; a staff account, one's own, and one a
card subscription renews are refused; the server asks for the word
"OBRIŠI" too. Staff acting as him then, and his own session, end cleanly. A
deletion racing a booking or an uplata for him leaves no orphan row and no
500. The browser half: the page and the dialog at 390 and 360px (touch) and
1280px, both themes, as the owner and as a trainer who is not the owner.

Since 11.12.2026 an account nobody confirmed goes by itself (the owner:
"yes, add the automatic clean-up"; db.delete_unverified, the app's hourly
loop): 7 days after its last sign-up or link, never staff, never one that
any row of the database names, never one whose row is being written at
that moment; the page's hint says so."""

from __future__ import annotations

import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from html import unescape
from urllib.parse import unquote

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text as sa_text

from qmt import auth, config, db, storage
from qmt.models import (ActingLog, Base, Booking, GymTrainingBlock, Membership, Payment, PushDevice, SiteCopy, TrainingLog, User)
from qmt.web.app import app

PORT = 8128    # test_copy's server is 8111, the others' 8112 to 8127


@pytest.fixture(autouse=True)
def clean_db(tmp_path, monkeypatch):
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    # the member's files land in a throwaway dir, never data/uploads nor a
    # real R2 bucket (a developer's .env may carry live R2_* keys)
    monkeypatch.setattr(config, "MEDIA_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "R2_ACCOUNT_ID", "")
    yield


def make_user(email: str, name: str = "", is_trainer: bool = False, plans: tuple[str, ...] = (),
              verified: bool = True) -> int:
    first, _, last = (name or f"{email.split('@')[0]} Test").partition(" ")
    u = db.create_user(email, first, auth.hash_password("lozinka123"))
    if verified:
        db.mark_email_verified(email)
    db.update_profile(u.id, first, last, date(1990, 1, 1), "")
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
            s.get(User, u.id).is_admin = True      # the trainer here is Amir, an admin since 15.12.2026 (tests/test_uloge.py)
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def people() -> tuple[int, int, int, int, int]:
    """(coach, the owner, ivan, ana, sara): a trainer who is not the owner,
    the owner (OWNER_EMAIL), ivan with grupni and online, ana with grupni,
    sara with no plan and not verified yet."""
    coach = make_user("coach@test.local", "Amir Trener", is_trainer=True)
    owner = make_user("trener@test.local", "Tvrtko Vlasnik")
    ivan = make_user("ivan@test.local", "Ivan Horvat", plans=("grupni", "online"))
    ana = make_user("ana@test.local", "Ana Kovač", plans=("grupni",))
    sara = make_user("sara@test.local", "Sara Jurić", verified=False)
    return coach, owner, ivan, ana, sara


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303, "login failed"
    return c


def location(r) -> str:
    return unquote(r.headers["location"]).replace("+", " ")


def rows(page: str) -> list[str]:
    """The list's rows, each its markup (the last up to the dialog)."""
    return page.split('<dialog id="delDlg"')[0].split('<div class="ko-row"')[1:]


def row_of(page: str, email: str) -> str:
    return next(r for r in rows(page) if f"{email}<" in r or f'data-mail="{email}"' in r)


def stored(name: str) -> str:
    """A file in the media dir as an upload would leave it; its name."""
    config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    (config.MEDIA_DIR / name).write_bytes(b"x")
    return name


def everything(uid: int, coach: int) -> dict:
    """A member with something of every kind that hangs on him: bookings
    (one ahead), two plans (one by termini) and an extension, uplate, a
    reminder's claim, a device, the questionnaire, an old diary row, two
    entries of his body (one with a document), a document and a photo, a
    gym training with a block, an online pass, messages both ways, a row of
    the acting record. Returns {"session": the termin ahead, "files": his
    stored files' names}."""
    today = config.today()
    sid = db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) + timedelta(days=1), 60, 8, None)
    past = db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) - timedelta(days=2), 60, 8, None)
    db.book(uid, sid)
    with db.session_scope() as s:
        s.add(Booking(user_id=uid, session_id=past))
        s.add(TrainingLog(user_id=uid, session_id=past, date=today - timedelta(days=2), note="", absent=True))
        s.add(PushDevice(user_id=uid, endpoint=f"https://fcm.googleapis.com/fcm/send/{uid}", p256dh="k", secret="s"))
    db.record_payment(uid, "individualni", slots=3)
    db.extend_membership(uid, "grupni", 5, by=coach)
    assert db.claim_reminder(uid, "clanarina", "x")
    db.save_onboarding(uid, "{}", 0, "srednja", "cijelo", version=2, pain_level=None, pain_high=False,
                       needs_review=False, consented_at=None)
    files = [stored(f"sastav-{uid}-20261201-aa.pdf"), stored(f"nalaz-{uid}-bb.pdf"), stored(f"napredak-{uid}-202612-cc.jpg")]
    db.set_weight(uid, today, Decimal("80"), file=files[0], file_name="nalaz.pdf")
    db.set_weight(uid, today - timedelta(days=1), Decimal("81"))
    db.add_limitation_file(uid, files[1], "Nalaz")
    db.set_photo(uid, today, files[2])
    tid = db.add_gym_outside(uid, today)
    assert db.add_gym_block(tid, uid, "stanica")
    pid = db.create_program("Cijelo tijelo", None, "srednja", "cijelo")
    did = db.add_day(pid)
    db.start_pass(uid, db.get_program(pid), db.get_day(did))
    db.send_member_message(uid, "Bok, treneru")
    db.send_staff_message(coach, uid, "Bok!")
    db.record_acting(db.get_user(coach), db.get_user(uid), "POST", "/karton/masa", 303)
    return {"session": sid, "files": files}


def user_columns() -> list[tuple[str, str]]:
    """Every column of the database that names an account (a foreign key
    to users), as the schema has it now."""
    with db.engine.connect() as conn:
        return [tuple(r) for r in conn.execute(sa_text(
            "SELECT tc.table_name, kcu.column_name FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name "
            "JOIN information_schema.constraint_column_usage ccu ON ccu.constraint_name = tc.constraint_name "
            "WHERE tc.constraint_type = 'FOREIGN KEY' AND ccu.table_name = 'users' ORDER BY 1, 2"))]


def naming(uid: int) -> dict[str, int]:
    """Each column that names an account, and how many rows name `uid`."""
    found = {}
    with db.engine.connect() as conn:
        for table, column in user_columns():
            n = conn.execute(sa_text(f"SELECT count(*) FROM {table} WHERE {column} = :u"), {"u": uid}).scalar()
            if n:
                found[f"{table}.{column}"] = n
    return found


# ---------- who sees what ----------

def test_staff_see_every_account_the_owner_alone_the_roles():
    """GET /korisnici: staff (since 7.12.2026; the owner alone until then),
    the newest first, each account's name in its status's colour, its
    email, its role, a member's plans (a lapsed one said so), "čeka
    potvrdu" while not verified, the day it registered. A member's row: his
    karton and "Obriši" (shown by the script), never on a staff account.
    The owner's page alone has the admin's role buttons, his sentence about
    roles and the record's link; since 15.12.2026 (the roles,
    tests/test_uloge.py) the trainer here, Amir, is an admin, who appoints
    a Trener ("Promoviraj u trenera") and whose post of the admin's role is
    refused. A member is refused, a guest goes to log in."""
    coach, owner, ivan, ana, sara = people()
    with db.session_scope() as s:                                        # ana's grupni lapsed
        m = s.scalar(select(Membership).where(Membership.user_id == ana))
        m.next_payment = config.today() - timedelta(days=40)
    o, c = client_for("trener@test.local"), client_for("coach@test.local")
    for client, is_owner in ((o, True), (c, False)):
        page = client.get("/korisnici").text
        # the newest account first, as the page always was (who registered is what the owner opens it for)
        newest_first = [name for _, name in sorted(((coach, "Amir Trener"), (owner, "Tvrtko Vlasnik"), (ivan, "Ivan Horvat"),
                                                    (ana, "Ana Kovač"), (sara, "Sara Jurić")), reverse=True)]
        assert [re.search(r'<span class="st st-[a-z]+">([^<]+)', r).group(1) for r in rows(page)] == newest_first
        assert "style=" not in page.split("<main")[1].split("</main>")[0], "an inline style"
        mine = row_of(page, "ivan@test.local")
        assert "polaznik · Grupni trening · Online trening · <span class=\"ko-since\">račun od " in mine
        assert 'class="st st-active"' in mine
        assert f'<a class="act" href="/karton/{ivan}">Karton →</a>' in mine
        assert f'data-action="/korisnici/{ivan}/obrisi"' in mine and "data-delete hidden" in mine
        assert "polaznik · Grupni trening (istekla)" in row_of(page, "ana@test.local")
        assert '<span class="ko-wait">čeka potvrdu</span>' in row_of(page, "sara@test.local")
        for email, role in (("coach@test.local", "admin"), ("trener@test.local", "vlasnik")):
            staff = row_of(page, email)
            assert f'<span class="ko-facts">{role} · <span class="ko-since">račun od ' in staff
            assert "obrisi" not in staff and "/karton/" not in staff
        assert "/trainer" in page and "Promoviraj u trenera" in page
        assert (f'action="/korisnici/{coach}/admin"' in page) == is_owner
        assert ("admina postavlja samo vlasnik" in page) == is_owner and ('href="/kao/zapisi"' in page) == is_owner
        # both pages say when an account nobody confirmed goes by itself (11.12.2026, db.delete_unverified)
        assert "Račun koji 7 dana čeka potvrdu emaila, a na njemu nema ničega, briše se sam." in page
    assert 'action="/korisnici/' + str(coach) + '/admin"' in o.get("/korisnici").text        # the owner's: Ukini admina
    assert c.post(f"/korisnici/{ivan}/admin", data={}).status_code == 403
    assert db.get_user(ivan).is_trainer is False and db.get_user(ivan).is_admin is False
    assert client_for("ivan@test.local").get("/korisnici").status_code == 403
    assert TestClient(app).get("/korisnici", follow_redirects=False).headers["location"] == "/login"


def test_the_search_is_clanarines():
    """?q= keeps the rows whose name or email holds every word typed,
    folded ("kovac" finds Ana Kovač), the rest drawn hidden; "1 od 5 ·
    prikaži sve" and the none line as /clanarine's; the script is
    base.html's qmtFilter. A write comes back with the search it was sent
    from."""
    coach, owner, ivan, ana, sara = people()
    o = client_for("trener@test.local")
    page = o.get("/korisnici", params={"q": "kovac"}).text
    shown = [r for r in rows(page) if not r.split(">", 1)[0].endswith(" hidden")]
    assert len(shown) == 1 and "ana@test.local" in shown[0] and len(rows(page)) == 5
    assert '<p class="hint ko-found" aria-live="polite"><span class="ko-n">1</span> od 5 · ' in page
    assert '<p class="ko-none" hidden>' in page and 'value="kovac"' in page
    page = o.get("/korisnici", params={"q": "xyz"}).text
    assert '<p class="ko-none">Nijedan korisnik ne odgovara traženju „<span class="ko-q">xyz</span>”.</p>' in page
    page = o.get("/korisnici").text
    assert '<p class="hint ko-found" aria-live="polite" hidden>' in page
    assert 'qmtFilter({form: document.querySelector("form.ko-search")' in page
    r = o.post(f"/korisnici/{sara}/obrisi", data={"potvrda": "OBRIŠI"},
               headers={"referer": "http://testserver/korisnici?q=sara"}, follow_redirects=False)
    assert location(r) == "/korisnici?q=sara&ok=Korisnik je obrisan."
    r = o.post(f"/korisnici/{ana}/trainer", data={}, headers={"referer": "http://testserver/korisnici?q=ana"},
               follow_redirects=False)
    assert location(r) == "/korisnici?q=ana&ok=Ana je sada trener."


# ---------- deleting an account ----------

def test_a_deleted_member_leaves_nothing_that_names_him_but_the_ledgers_money(monkeypatch, capsys):
    """POST /korisnici/<id>/obrisi with the word: the account and every row
    that hangs on it (every column of the schema that names an account
    names him nowhere after it, the blocks of his trainings gone with
    them), his three stored files deleted after the commit; the ledger's
    rows stay, their user NULL (the statistics keep the money), and the
    acting record's row, its member NULL and his name gone from it too
    (db.DELETED_NAME: what staff did stays the owner's record, whose it
    was done as does not). His place frees itself. The log names only the
    two ids, no file."""
    coach, owner, ivan, ana, sara = people()
    made = everything(ivan, coach)
    paid = db.payment_stats()["plan_totals"]
    assert naming(ivan) and all((config.MEDIA_DIR / f).exists() for f in made["files"])
    gone: list[str] = []
    real = storage.delete
    monkeypatch.setattr(storage, "delete", lambda name: gone.append(name) or real(name))
    capsys.readouterr()
    r = client_for("coach@test.local").post(f"/korisnici/{ivan}/obrisi", data={"potvrda": "OBRIŠI"},
                                            follow_redirects=False)
    assert location(r) == "/korisnici?ok=Korisnik je obrisan."
    assert db.get_user(ivan) is None and naming(ivan) == {}
    assert sorted(gone) == sorted(made["files"]) and not any((config.MEDIA_DIR / f).exists() for f in made["files"])
    with db.session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GymTrainingBlock)) == 0
        assert s.scalar(select(func.count()).select_from(Booking).where(Booking.session_id == made["session"])) == 0
        assert s.scalar(select(func.count()).select_from(Payment).where(Payment.user_id.is_(None))) == 3
        (record,) = s.scalars(select(ActingLog)).all()
        assert (record.member_id, record.member_name, record.actor_id) == (None, db.DELETED_NAME, coach)
        assert db.DELETED_NAME == "obrisan račun"
    assert db.payment_stats()["plan_totals"] == paid                         # the money stays in the statistics
    out = capsys.readouterr().out
    assert f"[korisnici] account {ivan} deleted by {coach}" in out and "sastav-" not in out and "@" not in out
    assert naming(ana) and db.get_user(ana) is not None                     # nobody else's


def test_the_question_says_in_numbers_what_goes():
    """Each member's "Obriši" carries the dialog's lines, only the kinds he
    has, in Croatian's numbers; one with nothing says so (the script's
    line). The page reads them in one statement for the whole list."""
    coach, owner, ivan, ana, sara = people()
    everything(ivan, coach)
    page = client_for("trener@test.local").get("/korisnici").text
    goes = unescape(re.search(r'data-goes="([^"]*)"', row_of(page, "ivan@test.local")).group(1))
    assert goes == ('["2 rezervacije", "3 članarine", "Karton: 2 unosa mase, 1 dokument, 1 fotografija, upitnik, '
                    '1 zapis dnevnika", "1 dvoranski trening", "1 online trening", "2 poruke", "3 datoteke"]')
    assert unescape(re.search(r'data-goes="([^"]*)"', row_of(page, "sara@test.local")).group(1)) == "[]"
    assert unescape(re.search(r'data-goes="([^"]*)"', row_of(page, "ana@test.local")).group(1)) == '["1 članarina"]'
    for words in ("Uplate ostaju u statistici bez imena. Ovo se ne može poništiti.", "Za potvrdu upiši OBRIŠI",
                  '<button type="submit" class="btn btn-sm" id="delGo" disabled>Obriši račun</button>'):
        assert words in page, words


def test_the_word_is_asked_by_the_server_too():
    """The word the dialog asks for, asked again by the server: wrong or
    missing, nothing is deleted and the page says so; "obrisi", "Obriši"
    and " OBRISI " are the same word (folded)."""
    coach, owner, ivan, ana, sara = people()
    c = client_for("coach@test.local")
    for word in ("", "obriši ga", "DELETE", "OBRIS"):
        r = c.post(f"/korisnici/{ivan}/obrisi", data={"potvrda": word}, follow_redirects=False)
        assert location(r) == "/korisnici?error=Za potvrdu upiši OBRIŠI — račun nije obrisan." and db.get_user(ivan)
    for uid, word in ((ivan, "obrisi"), (ana, "Obriši"), (sara, " OBRISI ")):
        r = c.post(f"/korisnici/{uid}/obrisi", data={"potvrda": word}, follow_redirects=False)
        assert location(r) == "/korisnici?ok=Korisnik je obrisan." and db.get_user(uid) is None, word


def test_what_is_never_deleted():
    """Refused, each with its sentence, nothing deleted: one's own account;
    the owner's; a trainer's (the owner takes the role away first, then
    staff may); an account whose plan a card subscription renews (one
    cancelling at its period's end may go). No such account: 404. A
    member's own post is refused (403), a guest's goes to log in."""
    coach, owner, ivan, ana, sara = people()
    other = make_user("drugi@test.local", "Drugi Trener", is_trainer=True)
    o, c = client_for("trener@test.local"), client_for("coach@test.local")
    word = {"potvrda": "OBRIŠI"}
    for client, uid, said in ((c, coach, db.DELETE_OWN), (o, owner, db.DELETE_OWN), (c, owner, db.DELETE_OWNER),
                              (o, coach, db.DELETE_TRAINER), (c, other, db.DELETE_TRAINER)):
        r = client.post(f"/korisnici/{uid}/obrisi", data=word, follow_redirects=False)
        assert location(r) == f"/korisnici?error={said}" and db.get_user(uid) is not None, (uid, said)
    assert db.DELETE_TRAINER == "Račun trenera ne može se obrisati — vlasnik mu prvo mora ukinuti ulogu trenera."
    with db.session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == ivan, Membership.plan == "grupni"))
        m.stripe_subscription_id = "sub_1"
    r = c.post(f"/korisnici/{ivan}/obrisi", data=word, follow_redirects=False)
    assert location(r) == "/korisnici?error=Članu se plan obnavlja pretplatom karticom — prvo otkaži pretplatu."
    assert db.get_user(ivan) is not None
    with db.session_scope() as s:
        s.scalar(select(Membership).where(Membership.user_id == ivan, Membership.plan == "grupni")).cancel_at_period_end = True
    assert location(c.post(f"/korisnici/{ivan}/obrisi", data=word, follow_redirects=False)) == \
        "/korisnici?ok=Korisnik je obrisan."
    o.post(f"/korisnici/{other}/trainer", data={"revoke": "1"})              # the role taken away: a member now
    assert location(c.post(f"/korisnici/{other}/obrisi", data=word, follow_redirects=False)) == \
        "/korisnici?ok=Korisnik je obrisan."
    assert c.post("/korisnici/99999/obrisi", data=word, follow_redirects=False).status_code == 404
    assert client_for("ana@test.local").post(f"/korisnici/{sara}/obrisi", data=word).status_code == 403
    assert TestClient(app).post(f"/korisnici/{sara}/obrisi", data=word, follow_redirects=False).headers["location"] == "/login"
    assert db.get_user(sara) is not None and db.get_user(ana) is not None


def test_staff_acting_as_him_and_his_own_session_end_cleanly():
    """Staff in his account when it goes, and his own browser: their next
    request, a page or a write, ends cleanly (no 500): staff back to the
    picker saying the view has ended, he a guest."""
    coach, owner, ivan, ana, sara = people()
    staff, his = client_for("coach@test.local"), client_for("ivan@test.local")
    assert staff.post(f"/kao/{ivan}", follow_redirects=False).status_code == 303
    assert staff.get("/karton").status_code == 200
    r = client_for("trener@test.local").post(f"/korisnici/{ivan}/obrisi", data={"potvrda": "OBRIŠI"},
                                             follow_redirects=False)
    assert location(r) == "/korisnici?ok=Korisnik je obrisan."
    r = staff.get("/karton", follow_redirects=False)
    assert r.status_code == 303 and location(r).startswith("/kao?error=")
    r = staff.post(f"/karton/ogranicenja?kao={ivan}", data={"tekst": "x"}, follow_redirects=False)
    assert r.status_code == 303 and r.status_code < 500
    for method, path in (("GET", "/karton"), ("GET", "/raspored"), ("GET", "/moja-clanarina"), ("GET", "/"),
                         ("POST", "/karton/ogranicenja")):
        r = his.request(method, path, data={"tekst": "x"} if method == "POST" else None, follow_redirects=False)
        assert r.status_code < 500, (method, path, r.status_code)
    front = his.get("/").text                                               # a guest's front page: no account's bar
    assert 'id="avatarBtn"' not in front and "ivan@test.local" not in front


# ---------- at the same moment ----------

def race(uid: int, first, second) -> list:
    """`first`, then `second`, each in a thread of its own, while a third
    connection holds the member's membership rows (FOR UPDATE): `first`
    starts and waits on them (a booking or an uplata after it has taken the
    member's own row; a deletion holding his row, in its cascade), then
    `second` starts and waits on `first` (on the member's row); then the
    rows go. So each order is met on purpose, not by chance. Each call's
    result or exception."""
    out: list = [None, None]
    waiting = ("SELECT count(DISTINCT l.pid) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
               "WHERE NOT l.granted AND a.datname = current_database()")

    def run(i, fn):
        try:
            out[i] = fn()
        except Exception as e:                                               # noqa: BLE001 — the result to assert on
            out[i] = e

    def until_waiting(n: int) -> None:
        with db.engine.connect() as probe:
            for _ in range(100):                                             # 5 s at most
                if probe.execute(sa_text(waiting)).scalar() >= n:
                    return
                time.sleep(0.05)
        raise AssertionError(f"{n} not waiting")

    holder = db.engine.connect()
    tx = holder.begin()
    holder.execute(sa_text("SELECT id FROM memberships WHERE user_id = :u FOR UPDATE"), {"u": uid})
    threads = []
    for i, fn in enumerate((first, second)):
        threads.append(threading.Thread(target=run, args=(i, fn)))
        threads[-1].start()
        until_waiting(i + 1)
    tx.commit()
    holder.close()
    for th in threads:
        th.join(15)
    return out


def test_a_deletion_racing_a_booking_or_an_uplata_leaves_no_orphan_and_no_error():
    """Two connections at once, in both orders (a third holds his
    membership rows until both wait): a deletion and book() for the same
    member, and a deletion and an uplata for him. book() takes his own row
    before his membership's (db._member_held), so it never holds the
    membership while the deletion holds his row and waits on it: until
    7.12.2026 that order was a deadlock, a 500 on one side. Booked first, the
    booking goes in and goes with him; deleted first, it finds no plan (a
    refusal, never a database error). Paid first, the uplata goes in, its
    ledger row stays with its user NULL; deleted first, it finds no one
    (ACCOUNT_GONE). The deletion always goes; after it no row names him and
    the termin's place is free."""
    coach = make_user("coach@test.local", "Amir Trener", is_trainer=True)
    sid = db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) + timedelta(days=1), 60, 8, None)

    def booked() -> int:
        with db.session_scope() as s:
            return s.scalar(select(func.count()).select_from(Booking).where(Booking.session_id == sid))

    def ledger_without_a_name() -> int:
        with db.session_scope() as s:
            return s.scalar(select(func.count()).select_from(Payment).where(Payment.user_id.is_(None)))

    for n, booking_first in enumerate((True, False, True, False)):
        uid = make_user(f"clan{n}@test.local", f"Član Broj{n}", plans=("grupni",))
        delete, book = (lambda: db.delete_account(uid, coach)), (lambda: db.book(uid, sid))
        out = race(uid, book, delete) if booking_first else race(uid, delete, book)
        done, deleted = (out[0], out[1]) if booking_first else (out[1], out[0])
        assert deleted == [], out
        if booking_first:
            assert done is None, out
        else:
            assert isinstance(done, db.MembershipRequired), out
        assert db.get_user(uid) is None and naming(uid) == {} and booked() == 0
    for n, paying_first in enumerate((True, False)):
        uid = make_user(f"uplata{n}@test.local", f"Uplata Broj{n}", plans=("grupni",))
        unnamed = ledger_without_a_name()
        delete, pay = (lambda: db.delete_account(uid, coach)), (lambda: db.record_payment(uid, "grupni"))
        out = race(uid, pay, delete) if paying_first else race(uid, delete, pay)
        paid, deleted = (out[0], out[1]) if paying_first else (out[1], out[0])
        assert deleted == [], out
        if paying_first:
            assert isinstance(paid, Membership) and ledger_without_a_name() == unnamed + 2, out   # his two uplate
        else:
            assert isinstance(paid, db.BookingError) and str(paid) == db.ACCOUNT_GONE, out
            assert ledger_without_a_name() == unnamed + 1, out
        assert db.get_user(uid) is None and naming(uid) == {}


# ---------- the accounts nobody confirmed go by themselves (11.12.2026) ----------

def waiting(email: str, days: float) -> int:
    """An account not verified whose sign-up was `days` ago."""
    return aged(db.create_user(email, "Ivan", auth.hash_password("lozinka123")).id, days)


def aged(uid: int, days: float) -> int:
    """The account as if it had registered (not verified: last signed up
    or asked for its link) `days` ago."""
    with db.engine.begin() as conn:
        conn.execute(sa_text("UPDATE users SET created_at = now() - make_interval(secs => :s) WHERE id = :u"),
                     {"s": days * 86400.0, "u": uid})
    return uid


def fresh(uid: int) -> bool:
    """Whether the account's days were counted from about now."""
    return abs(datetime.now(config.TZ) - db.get_user(uid).created_at) < timedelta(minutes=5)


def test_an_account_nobody_confirmed_in_seven_days_goes_and_its_address_signs_up_again(monkeypatch):
    """db.delete_unverified: an account not verified goes 7 days after its
    sign-up, a younger one stays until its own seventh day, a verified one
    stays however old; the ids that went come back, oldest first, and a
    second pass finds none. The old link then says what a dead link says,
    and the address signs up as a new one."""
    from qmt import mailer

    monkeypatch.setattr(config, "signup_mode", lambda: "open")
    sent = []
    monkeypatch.setattr(mailer, "send_verification_email", lambda to, link, name=None, sex=None: sent.append(to) or True)
    assert db.UNVERIFIED_DAYS == 7
    older, old = waiting("najstariji@test.local", 30), waiting("stari@test.local", 7.01)
    young = waiting("mladi@test.local", 6.9)
    member = aged(make_user("clan@test.local", "Ana Kovač"), 400)
    assert db.delete_unverified() == [older, old]
    assert db.get_user(old) is None and db.get_user(older) is None
    assert db.get_user(young).email_verified is False and db.get_user(member).email_verified is True
    assert db.delete_unverified() == []
    later = datetime.now(config.TZ) + timedelta(hours=3)                    # the young one's seventh day is over
    assert db.delete_unverified(later) == [young] and db.get_user(member) is not None
    c = TestClient(app)
    r = c.get(f"/auth/verify?token={auth.make_verify_token('stari@test.local')}", follow_redirects=False)
    assert location(r) == f"/login?error={db.VERIFY_LINK_BAD}"
    r = c.post("/signup", data={"name": "Ivan", "email": "stari@test.local", "password": "lozinka123", "sex": "m"})
    assert r.status_code == 200 and sent == ["stari@test.local"]
    again = db.get_user_by_email("stari@test.local")
    assert again.id not in (older, old, young) and again.email_verified is False and fresh(again.id)


def test_the_clean_up_never_takes_staff_nor_an_account_that_any_row_names():
    """Never deleted, however long not verified: a trainer, the owner's
    address (as db.delete_account refuses them), and an account that a row
    of the database names in any column that points at an account: his own
    rows (a plan and its uplata, a message), a row that only records him
    (staff acting as him), a row he only wrote. db._user_keys reads those
    columns off the models: they are the schema's foreign keys to users,
    all of them. An account with everything is kept too, and once nothing
    names an account any more, it goes."""
    coach = make_user("coach@test.local", "Amir Trener", is_trainer=True)
    trainer = aged(make_user("novi@test.local", "Novi Trener", is_trainer=True, verified=False), 30)
    assert config.OWNER_EMAIL == "trener@test.local"
    owner = waiting("trener@test.local", 30)
    paid = aged(make_user("platio@test.local", "Ivan Horvat", plans=("grupni",), verified=False), 30)
    full = aged(make_user("sve@test.local", "Ana Kovač", plans=("grupni",), verified=False), 30)
    everything(full, coach)
    written, acted, wrote = waiting("poruka@test.local", 30), waiting("kao@test.local", 30), waiting("pisao@test.local", 30)
    db.send_staff_message(coach, written, "Bok!")
    db.record_acting(db.get_user(coach), db.get_user(acted), "POST", "/karton/masa", 303)
    with db.session_scope() as s:
        s.add(SiteCopy(key="landing.title", text="Naslov", updated_by=wrote))
    kept = (trainer, owner, paid, full, written, acted, wrote)
    assert naming(written) == {"messages.member_id": 1} and naming(acted) == {"acting_log.member_id": 1}
    assert naming(wrote) == {"site_copy.updated_by": 1} and naming(trainer) == {} and naming(owner) == {}
    assert db.delete_unverified() == [] and all(db.get_user(uid) is not None for uid in kept)
    assert sorted((col.table.name, col.name) for col in db._user_keys()) == user_columns()
    assert ("payments", "user_id") in user_columns() and ("bookings", "added_by") in user_columns()
    with db.session_scope() as s:                                           # the text he wrote is another's now
        s.get(SiteCopy, "landing.title").updated_by = coach
    assert db.delete_unverified() == [wrote]
    assert all(db.get_user(uid) is not None for uid in kept if uid != wrote)


def test_a_sign_up_anew_and_a_login_with_its_password_start_the_days_over(monkeypatch):
    """The days count from the last sign-up or link: a sign-up anew for an
    address whose account is not verified (db.restart_signup) and a login
    with its password, which sends the link again (db.link_asked), each
    make the account's day today, so no account goes while its fresh link
    is in the inbox; seven days after that it goes. A verified account's
    day never moves, whoever logs in."""
    from qmt import mailer

    monkeypatch.setattr(config, "signup_mode", lambda: "open")
    sent = []
    monkeypatch.setattr(mailer, "send_verification_email", lambda to, link, name=None, sex=None: sent.append(to) or True)
    anew, asked, quiet = waiting("opet@test.local", 6.9), waiting("prijava@test.local", 6.9), waiting("tiho@test.local", 6.9)
    member = aged(make_user("clan@test.local", "Ana Kovač"), 400)
    since = db.get_user(member).created_at
    c = TestClient(app)
    r = c.post("/signup", data={"name": "Ivan", "email": "opet@test.local", "password": "nova-lozinka", "sex": "m"})
    assert r.status_code == 200 and fresh(anew) and not fresh(asked)
    r = c.post("/login", data={"email": "prijava@test.local", "password": "lozinka123"})
    assert r.status_code == 200 and fresh(asked) and sent == ["opet@test.local", "prijava@test.local"]
    client_for("clan@test.local")
    db.link_asked(member)
    assert db.get_user(member).created_at == since and not fresh(quiet)
    now = datetime.now(config.TZ)
    assert db.delete_unverified(now + timedelta(hours=3)) == [quiet]        # the two asked again: not theirs yet
    assert db.delete_unverified(now + timedelta(days=6, hours=23)) == []
    assert sorted(db.delete_unverified(now + timedelta(days=7, minutes=5))) == sorted([anew, asked])
    assert db.get_user(member) is not None


def test_an_account_being_written_is_left_to_the_next_pass():
    """Two connections. The pass never waits for an account whose row
    another transaction holds (FOR UPDATE SKIP LOCKED) and never deletes
    it on what it read before: a confirmation in flight is left alone and
    its account, verified once it commits, stays; a row that names the
    account written under its lock keeps it from the next pass on; a
    transaction that gave up leaves the account to the next pass, which
    takes it."""
    confirming, naming_it, giving_up = (waiting(f"{name}@test.local", 30) for name in ("potvrda", "zapis", "odustao"))
    coach = make_user("coach@test.local", "Amir Trener", is_trainer=True)

    def a_pass() -> list:
        out = []
        th = threading.Thread(target=lambda: out.append(db.delete_unverified()))
        th.start()
        th.join(15)
        assert not th.is_alive(), "the pass waited for a row another transaction holds"
        return out[0]

    held = [db.engine.connect() for _ in range(3)]
    try:
        for conn, uid in zip(held, (confirming, naming_it, giving_up)):
            conn.begin()
            conn.execute(sa_text("SELECT id FROM users WHERE id = :u FOR UPDATE"), {"u": uid})
        held[0].execute(sa_text("UPDATE users SET email_verified = true WHERE id = :u"), {"u": confirming})
        held[1].execute(sa_text("INSERT INTO site_copy (key, text, updated_by) VALUES ('landing.title', 'Naslov', :u)"),
                        {"u": naming_it})
        assert a_pass() == []                                               # all three held: none read, none taken
        held[0].commit()
        held[1].commit()
        held[2].rollback()
    finally:
        for conn in held:
            conn.close()
    assert a_pass() == [giving_up]
    assert db.get_user(confirming).email_verified is True and db.get_user(naming_it) is not None
    assert db.get_user(coach) is not None and a_pass() == []


def test_the_hourly_loop_cleans_up_and_its_log_names_no_address(monkeypatch, capsys):
    """The app's hourly loop calls _clean_up after the reminders' pass, at
    any hour. Its log line says how many went and their ids, never an
    address; a pass that deleted no one logs nothing; a failure is logged
    by its kind alone and raises nothing (the loop goes on)."""
    from pathlib import Path

    from qmt.web import app as web

    source = Path(web.__file__).read_text()
    turn = source.split("async def _tick():")[1].split("async def _gcal_tick():")[0]
    assert turn.index("reminders.run_once") < turn.index("await asyncio.to_thread(_clean_up)") \
        < turn.index("await asyncio.sleep(reminders.TICK_SECONDS)")
    web._clean_up()
    assert capsys.readouterr().out == ""
    uid = waiting("reklama-adresa@test.local", 8)
    web._clean_up()
    out = capsys.readouterr().out
    assert out == f"[signup] 1 account(s) not confirmed in 7 days deleted: ids [{uid}]\n"
    assert db.get_user(uid) is None

    def broken():
        raise RuntimeError("reklama-adresa@test.local")

    monkeypatch.setattr(db, "delete_unverified", broken)
    web._clean_up()
    assert capsys.readouterr().out == "[signup] the clean-up of unconfirmed accounts failed: RuntimeError\n"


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


# What a width must show of the page: no overflow, nothing in the list
# scrolling sideways, every button and link of a row `min` px tall at least
# and inside the window, no word cut in two (an email or a date may break at
# its own signs).
MEASURE = """(min) => {
  const vw = document.documentElement.clientWidth, out = {overflow: document.documentElement.scrollWidth - vw,
        scrollers: [], small: [], outside: [], broken: []};
  for (const el of document.querySelectorAll('main *')) {
    if (getComputedStyle(el).overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1) out.scrollers.push(el.className || el.tagName);
  }
  for (const el of document.querySelectorAll('main .ko-row:not([hidden]) :is(a, button), main .ko-search button')) {
    if (!el.getClientRects().length) continue;
    const r = el.getBoundingClientRect(), name = el.tagName + ' ' + el.textContent.trim().slice(0, 24);
    if (r.height < min) out.small.push([name, Math.round(r.height)]);
    if (r.left < 0 || r.right > vw) out.outside.push(name);
  }
  const walk = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const el = n.parentElement;
    if (!el.getClientRects().length || el.closest('dialog')) continue;
    const words = /\\S+/g;
    let m;
    while ((m = words.exec(n.data))) {
      if (/[@\\/.-]/.test(m[0])) continue;
      const r = document.createRange();
      r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
      if (new Set([...r.getClientRects()].filter(x => x.width > 0).map(x => Math.round(x.top))).size > 1) out.broken.push(m[0]);
    }
  }
  return out;
}"""

DIALOG = """() => {
  const d = document.getElementById('delDlg'), r = d.getBoundingClientRect(), vw = document.documentElement.clientWidth;
  return {open: d.open, who: document.getElementById('delWho').textContent, focus: document.activeElement.id,
          go: document.getElementById('delGo').disabled, lines: [...document.querySelectorAll('#delGoes li')].map(li => li.textContent),
          inside: r.left >= 0 && r.right <= vw, scroll: d.scrollWidth - d.clientWidth};
}"""


def test_korisnici_in_a_browser(server):
    """At 390px (dark) and 360px (light), touch, and 1280px, as the owner
    and as a trainer who is not the owner: no overflow, nothing scrolling
    sideways, every action of a row inside the window and on a touch screen
    32px tall at least, no word cut in two; the trainer, an admin since
    15.12.2026, sees no control of the admin's role. The search narrows the rows as it is typed. "Obriši"
    opens the dialog for its member, the field focused and the delete
    button waiting for the word, any case, with or without its diacritic;
    sent, the member is gone and the page says so, the search kept. No page
    errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    coach, owner, ivan, ana, sara = people()
    long = make_user("aleksandra.magdalena.vukovicevic@test.local", "Aleksandra Magdalena Vukovićević-Horvatović",
                     plans=("grupni", "individualni", "online"))
    problems, errors = [], []

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for email, w, theme in (("trener@test.local", 390, "dark"), ("coach@test.local", 360, "light"),
                                ("trener@test.local", 1280, "light"), ("coach@test.local", 1280, "dark")):
            phone, where = w < 600, f"[{email.split('@')[0]} {w}px {theme}]"
            ctx = browser.new_context(viewport={"width": w, "height": 844 if phone else 900}, has_touch=phone, is_mobile=phone)
            pg = ctx.new_page()
            pg.on("pageerror", lambda e, where=where: errors.append(f"{where}: {e}"))
            pg.goto(server + "/login")
            pg.evaluate(f"() => {{ localStorage.setItem('qmt-theme', '{theme}'); localStorage.setItem('qmt-a2hs', 'installed'); }}")
            pg.fill("main input[name=email]", email); pg.fill("main input[name=password]", "lozinka123")
            with pg.expect_navigation():
                pg.click("main button[type=submit]")
            pg.goto(server + "/korisnici"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
            seen = pg.evaluate(MEASURE, 32 if phone else 0)                  # a touch target; the mouse's pills are the app's
            check(seen["overflow"] == 0, f"{where} the page overflows by {seen['overflow']}px")
            for key in ("scrollers", "small", "outside", "broken"):
                check(not seen[key], f"{where} {key}: {seen[key]}")
            owners = pg.locator("form[action$='/admin']").count()
            check((owners > 0) == (email == "trener@test.local"), f"{where} role forms: {owners}")
            box = pg.locator("form.ko-search input")
            check(box.is_visible() and not pg.locator("form.ko-search button").is_visible(), f"{where} the box, Traži hidden")
            box.fill("vuko")
            pg.wait_for_function("() => location.search === '?q=vuko'", timeout=3000)   # the address follows the box
            check(pg.locator(".ko-row:visible").count() == 1 and pg.locator(".ko-found").inner_text() == "1 od 6 · prikaži sve",
                  f"{where} 'vuko': {pg.locator('.ko-row:visible').count()}")
            press = (lambda loc: loc.tap()) if phone else (lambda loc: loc.click())
            press(pg.locator(f'button[data-action="/korisnici/{long}/obrisi"]'))
            d = pg.evaluate(DIALOG)
            check(d["open"] and d["who"] == "Aleksandra Magdalena Vukovićević-Horvatović" and d["focus"] == "delWord"
                  and d["go"] and d["inside"] and d["scroll"] <= 0 and d["lines"] == ["3 članarine"],
                  f"{where} the dialog: {d}")
            pg.fill("#delWord", "obris")
            check(pg.evaluate(DIALOG)["go"], f"{where} a word short")
            pg.fill("#delWord", "obrisi")
            check(not pg.evaluate(DIALOG)["go"], f"{where} 'obrisi' enables it")
            if email == "coach@test.local" and w == 1280:                 # the last: the member goes
                with pg.expect_navigation():
                    press(pg.locator("#delGo"))
                pg.wait_for_load_state("networkidle")
                check(pg.locator(".alert.ok").inner_text().strip() == "Korisnik je obrisan."
                      and pg.evaluate("location.search").startswith("?q=vuko") and db.get_user(long) is None,
                      f"{where} deleted: {pg.evaluate('location.search')}")
            else:
                pg.keyboard.press("Escape")
                check(not pg.evaluate(DIALOG)["open"], f"{where} Escape")
            ctx.close()
        browser.close()
    print("\n".join(problems + errors))
    assert not problems and not errors, f"{len(problems + errors)} problems, listed above"
