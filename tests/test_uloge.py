"""The roles (15.12.2026): the owner, an admin, a Trener, a member.

The owner: "We need a new role for a trainer who is not an admin. I (the
owner's address) am the owner and the highest in the hierarchy on the app.
Then comes Amir who is the admin, then a trainer i.e. a member of the staff
and then finally the users. The trainer is allowed to do everything Amir
can do except changing the subscriptions, shouldnt have a view in the
number of users, the revenue of the gym etc." Then: "Its okay if a Trener
sees cjenik and a bank account they pay to. Everything the user sees
should be seen by the trainer as well." · "Me and Amir appoint a Trainer" ·
"Statistika only me if its already like that" · and the same day "The
trainer shouldnt be allowed to change any text with the "uredi tekst"
button..".

users.is_trainer still says staff, users.is_admin the admin's rights (an
admin is always staff: ck_users_admin_staff); the owner is his email. An
admin's alone (app._ADMIN_ROUTES): memberships and uplate with the payment
details, Korisnici and the Trener's role, the messages to many, the in-place
editor whole (a text, a photo, the announcements, the gym's cards, the price
list's rows, the questionnaire's questions, Tekstovi). The owner's alone
(app._OWNER_ROUTES): Statistika, the acting record, the admin's role. A
Trener keeps every other staff route, sees a member's pages as a member
does (no editor's markup, no ✎), and on staff's pages no count of members
and no way to an admin's page. The roles on Korisnici: a ladder, each step
asking first; an admin's step on an admin, the owner or himself refused in
the write itself (two connections). The migration makes today's staff
admins."""

from __future__ import annotations

import ast
import importlib.util
import inspect
import io
import os
import pathlib
import re
import subprocess
import sys
import textwrap
import threading
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from html import unescape
from urllib.parse import unquote

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import inspect as sa_inspect, text as sa_text
from sqlalchemy.exc import IntegrityError

from qmt import auth, config, db, uplatnica
from qmt.models import Base, Booking
from qmt.web import app as web
from qmt.web.app import app

ROOT = pathlib.Path(__file__).resolve().parents[1]
IBAN = "HR1210010051863000160"                    # the specification's example (tests/test_uplata.py)


@pytest.fixture(autouse=True)
def clean_db(tmp_path, monkeypatch):
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    # a photo's upload lands in a throwaway dir, never data/uploads nor a
    # real R2 bucket (a developer's .env may carry live R2_* keys)
    monkeypatch.setattr(config, "MEDIA_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "R2_ACCOUNT_ID", "")
    yield


def make_user(email: str, name: str, role: str = "clan", plans: tuple[str, ...] = (), sex: str | None = "f") -> int:
    """An account of `role`: "clan", "trener" (staff) or "admin" (staff with
    the admin's rights), set as /korisnici sets them (db.set_trainer_id,
    db.set_admin_id)."""
    first, _, last = name.partition(" ")
    u = db.create_user(email, first, auth.hash_password("lozinka123"), sex=sex)
    db.mark_email_verified(email)
    db.update_profile(u.id, first, last, date(1990, 1, 1), "")
    if role in ("trener", "admin"):
        assert db.set_trainer_id(u.id, True)
    if role == "admin":
        assert db.set_admin_id(u.id, True)
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def cast() -> dict[str, int]:
    """The owner (OWNER_EMAIL, no flag of his own: every right is his by his
    email), Amir the admin, Mia a Trener, and three members: Ivan with
    grupni, Ana with grupni and online, Sara with no plan."""
    return {"owner": make_user("trener@test.local", "Tvrtko Vlasnik"),
            "admin": make_user("amir@test.local", "Amir Šoša", "admin"),
            "trener": make_user("mia@test.local", "Mia Trenerica", "trener"),
            "ivan": make_user("ivan@test.local", "Ivan Horvat", plans=("grupni",)),
            "ana": make_user("ana@test.local", "Ana Kovač", plans=("grupni", "online")),
            "sara": make_user("sara@test.local", "Sara Jurić")}


EMAILS = {"owner": "trener@test.local", "admin": "amir@test.local", "trener": "mia@test.local",
          "ivan": "ivan@test.local", "sara": "sara@test.local"}


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303, "login failed"
    return c


def flags(uid: int) -> tuple[bool, bool]:
    """(is_trainer, is_admin) as the row has them now."""
    with db.engine.connect() as conn:
        return tuple(conn.execute(sa_text("SELECT is_trainer, is_admin FROM users WHERE id = :u"), {"u": uid}).one())


def location(r) -> str:
    return unquote(r.headers["location"]).replace("+", " ")


def main(page: str) -> str:
    return page.split("<main", 1)[1].split("</main>", 1)[0]


# what the in-place editor leaves in a page it is drawn on: the ✎, an
# editable text, an element kept for the editor's empty box (an attribute of
# a tag: base.html's style speaks of data-opt in a comment)
EDITOR = {"copyToggle": r'id="copyToggle"', "data-copy": r"<[a-z][^>]*\sdata-copy=", "data-opt": r"<[a-z][^>]*\sdata-opt[\s>]",
          "ed": r'class="ed t"'}


def editor_marks(page: str) -> list[str]:
    return [mark for mark, pattern in EDITOR.items() if re.search(pattern, page)]


# ---------- who is what ----------

def test_four_levels_from_two_flags_and_the_owners_email():
    """The owner (OWNER_EMAIL) holds every right, his flags or not; an admin
    (is_trainer and is_admin) every right but the owner's; a Trener
    (is_trainer alone) staff's; a member none. The in-place editor is an
    admin's (_can_edit_texts); can_edit_copy still says staff."""
    ids = cast()
    want = {"owner": (True, True, True), "admin": (False, True, True), "trener": (False, False, True),
            "ivan": (False, False, False)}
    for who, (owner, admin, staff) in want.items():
        u = db.get_user(ids[who])
        assert (web._is_owner(u), web._is_admin(u), web._is_staff(u)) == (owner, admin, staff), who
        assert (web._can_edit_texts(u), web._can_edit_copy(u)) == (admin, staff), who
    assert flags(ids["owner"]) == (False, False)
    assert not web._is_admin(None) and not web._can_edit_texts(None)


def test_an_admin_is_always_staff():
    """The CHECK: no row is an admin without being staff, whatever writes
    it. The role's writes keep it, each one UPDATE: staff taken away takes
    the admin's rights with it, the admin's given gives staff, the admin's
    taken away leaves a Trener, staff given to a Trener gives no admin's
    rights, the admin's taken from a member leaves a member."""
    ids = cast()
    for sql, uid in (("UPDATE users SET is_trainer = false WHERE id = :u", ids["admin"]),
                     ("UPDATE users SET is_admin = true WHERE id = :u", ids["ivan"])):
        with pytest.raises(IntegrityError):
            with db.engine.begin() as conn:
                conn.execute(sa_text(sql), {"u": uid})
    with pytest.raises(IntegrityError):
        with db.engine.begin() as conn:
            conn.execute(sa_text("INSERT INTO users (email, is_trainer, is_admin) VALUES ('x@test.local', false, true)"))
    assert db.set_trainer_id(ids["admin"], False) and flags(ids["admin"]) == (False, False)
    assert db.set_admin_id(ids["ivan"], True) and flags(ids["ivan"]) == (True, True)
    assert db.set_admin_id(ids["ivan"], False) and flags(ids["ivan"]) == (True, False)
    assert db.set_trainer_id(ids["ivan"], True) and flags(ids["ivan"]) == (True, False)
    assert db.set_admin_id(ids["sara"], False) and flags(ids["sara"]) == (False, False)
    nobody = max(ids.values()) + 1000
    assert not db.set_trainer_id(nobody, True) and not db.set_admin_id(nobody, True)


# ---------- the routes: every one classed ----------

# every route any staff may use (_require_trainer), as the router names it:
# with app._ADMIN_ROUTES and app._OWNER_ROUTES, the three lists the walk below
# holds every guarded route to
STAFF_ROUTES = frozenset({
    ("POST", "/pogled"),
    ("GET", "/kao"), ("POST", "/kao/{user_id}"),
    ("GET", "/kartoni"), ("POST", "/karton/clan"), ("GET", "/karton/clan"), ("GET", "/karton/{user_id}"),
    ("GET", "/admin"), ("POST", "/admin/grupa"), ("POST", "/admin/templates"), ("GET", "/admin/templates/{template_id}"),
    ("POST", "/admin/templates/{template_id}/edit"), ("POST", "/admin/templates/{template_id}/delete"),
    ("POST", "/raspored/predlozak"),                 # the edit mode's save (17.12.2026; "Pauziraj"'s toggle went)
    ("GET", "/admin/session/{session_id}"),
    ("POST", "/admin/session/{session_id}/cancel"), ("POST", "/admin/session/{session_id}/dodaj"),
    ("POST", "/admin/session/{session_id}/ukloni"), ("POST", "/admin/oneoff"),
    ("POST", "/admin/dan/{day}/zatvori"), ("POST", "/admin/dan/{day}/otvori"),      # a day closed, opened (15.12.2026)
    # a termin's window (17.12.2026): a name, the lock and its PIN, the day's termini (the PIN's
    # door, POST /admin/otkljucaj, asks the lock's own account itself: no guard, no list)
    ("POST", "/admin/session/{session_id}/clan/{user_id}"), ("POST", "/admin/session/{session_id}/zakljucaj"),
    ("POST", "/admin/session/{session_id}/pin"), ("GET", "/admin/danas"),
    ("GET", "/poruke/clanovi"), ("GET", "/poruke/clan/{member_id}"), ("POST", "/poruke/clan/{member_id}"),
    ("GET", "/poruke/postavke"), ("POST", "/poruke/postavke"),
    ("GET", "/dvoranski/clanovi"), ("POST", "/dvoranski/clan"), ("GET", "/dvoranski/predlosci"),
    ("POST", "/dvoranski/predlosci"), ("GET", "/dvoranski/predlosci/{template_id}"),
    ("POST", "/dvoranski/predlosci/{template_id}/naziv"), ("POST", "/dvoranski/predlosci/{template_id}/pomak"),
    ("POST", "/dvoranski/predlosci/{template_id}/obrisi"), ("POST", "/dvoranski/predlosci/{template_id}/blok"),
    ("POST", "/dvoranski/predlosci/{template_id}/blok/{block_id}"),
    ("POST", "/dvoranski/predlosci/{template_id}/blok/{block_id}/pomak"),
    ("POST", "/dvoranski/predlosci/{template_id}/blok/{block_id}/obrisi"),
    ("GET", "/programi"), ("POST", "/treninzi"), ("GET", "/treninzi/vjezbe"), ("GET", "/treninzi/vjezbe/nova"),
    ("POST", "/treninzi/vjezbe/nova"), ("GET", "/treninzi/vjezbe/{exercise_id}"), ("POST", "/treninzi/vjezbe/{exercise_id}"),
    ("POST", "/treninzi/vjezbe/{exercise_id}/video"), ("POST", "/treninzi/vjezbe/{exercise_id}/video/ukloni"),
    ("POST", "/treninzi/vjezbe/{exercise_id}/obrisi"),
    ("GET", "/treninzi/{program_id}/uredi"), ("POST", "/treninzi/{program_id}/edit"),
    ("POST", "/treninzi/{program_id}/delete"), ("POST", "/treninzi/{program_id}/dani"),
    ("GET", "/treninzi/{program_id}/dan/{day_id}/uredi"), ("POST", "/treninzi/{program_id}/dan/{day_id}"),
    ("POST", "/treninzi/{program_id}/dan/{day_id}/video"), ("POST", "/treninzi/{program_id}/dan/{day_id}/video/ukloni"),
    ("POST", "/treninzi/{program_id}/dan/{day_id}/pomak"), ("POST", "/treninzi/{program_id}/dan/{day_id}/obrisi"),
    ("POST", "/treninzi/{program_id}/dan/{day_id}/stavke"), ("POST", "/treninzi/{program_id}/dan/{day_id}/mjesto"),
    ("POST", "/treninzi/{program_id}/dan/{day_id}/stavke/{item_id}"),
    ("POST", "/treninzi/{program_id}/dan/{day_id}/stavke/{item_id}/vjezba"),
    ("POST", "/treninzi/{program_id}/dan/{day_id}/dio/{section}/krug"),
    ("POST", "/treninzi/{program_id}/dan/{day_id}/dio/{section}/naziv"),
    ("POST", "/treninzi/{program_id}/dan/{day_id}/stavke/{item_id}/pomak"),
    ("POST", "/treninzi/{program_id}/dan/{day_id}/stavke/{item_id}/obrisi"),
})
# the guards, by the name a route (or a helper it hands its request to) calls
GUARDS = {"_require_trainer": "staff", "_require_admin": "admin", "_admin_fetch": "admin", "_require_owner": "owner"}


def _names(fn) -> set[str]:
    """Every name a function's code uses (its docstring and comments not)."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    return {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}


def guards_of(endpoint) -> set[str]:
    """Which guards a route calls: in its own code, or in a helper of the
    app's it names (a form read first, the rest in the thread pool:
    _details_save, _save_auto, _copy_save …)."""
    used = _names(endpoint)
    for name in list(used):
        helper = getattr(web, name, None)
        if name not in GUARDS and inspect.isfunction(helper) and helper.__module__ == web.__name__:
            used |= _names(helper)
    return {GUARDS[name] for name in used if name in GUARDS}


def test_every_route_that_calls_a_guard_is_in_its_list():
    """The walk (as tests/test_nav.py's for the pages' kinds): every route
    of the app, by method and path, calls at most one kind of guard, and
    one that calls a guard is in the list its guard says (staff's here, the
    admin's and the owner's in app.py), and one that calls none is in no
    list: a route added later fails here until it is classed. The lists
    hold no route the app does not have."""
    routes = {(method, r.path): guards_of(r.endpoint)
              for r in app.routes if isinstance(r, APIRoute) for method in r.methods}
    lists = {"staff": STAFF_ROUTES, "admin": web._ADMIN_ROUTES, "owner": web._OWNER_ROUTES}
    assert not (STAFF_ROUTES & web._ADMIN_ROUTES or STAFF_ROUTES & web._OWNER_ROUTES
                or web._ADMIN_ROUTES & web._OWNER_ROUTES)
    for route, found in routes.items():
        assert len(found) <= 1, (route, found)
        classed = [who for who, listed in lists.items() if route in listed]
        assert classed == sorted(found), (route, found, classed)
    for who, listed in lists.items():
        assert listed <= set(routes), (who, listed - set(routes))
    # the brief's named routes, by their side
    for route in (("GET", "/clanarine"), ("POST", "/clanarine/podaci"), ("GET", "/korisnici"),
                  ("POST", "/korisnici/{user_id}/obrisi"), ("POST", "/korisnici/{user_id}/trainer"),
                  ("GET", "/poruke/obavijesti"), ("POST", "/poruke/obavijesti/proba"), ("POST", "/copy/{key}"),
                  ("POST", "/dvorana/{card_id}/gumb"), ("POST", "/cjenik/stavka/nova"), ("GET", "/tekstovi"),
                  ("POST", "/upitnik/pitanje/{question_id}")):
        assert route in web._ADMIN_ROUTES, route
    assert {("GET", "/statistika"), ("GET", "/kao/zapisi"), ("POST", "/korisnici/{user_id}/admin")} == web._OWNER_ROUTES


# ---------- the admin's routes ----------

# every table an admin's route writes: none of them may change for a Trener
TABLES = ("users", "memberships", "payments", "plan_extensions", "payment_details", "site_copy", "announcements",
          "gym_cards", "price_items", "upitnik_questions", "messages", "broadcasts", "push_settings", "bookings")


def state() -> dict[str, str]:
    """Each table's rows, as one digest a table."""
    with db.engine.connect() as conn:
        return {t: conn.execute(sa_text(f"SELECT coalesce(md5(string_agg(x::text, '|' ORDER BY x::text)), '') FROM {t} x")).scalar()
                for t in TABLES}


def a_photo() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (180, 60, 40)).save(buf, "JPEG")
    return buf.getvalue()


def admin_requests(ids: dict[str, int]) -> list[tuple[str, str, dict]]:
    """A request for every admin's route (GET and POST, each with the form
    its route asks for, so the guard is what answers), the rows it names
    made first: an announcement, a gym card, a service of the price list, a
    question, the payment details."""
    by = ids["admin"]
    ann, card = db.add_announcement(by).id, db.add_gym_card(by).id
    item, question = db.add_price_item("dvorana", by).id, db.add_upitnik_question(by).id
    db.save_payment_details(by, recipient="Primjer obrt", street="Ulica 1", place="10000 Zagreb", iban=IBAN,
                            phone="+385 91 000 0000", prices={"reformer": (Decimal("40"), Decimal("40"))})
    ivan, plan = ids["ivan"], {"plan": "grupni"}
    day = (config.today() + timedelta(days=3)).isoformat()
    auto = {"expiring_on": "1", "expiring_days": "3", "slots_days": "7", "sunday_hour": "18",
            "sunday_title": "Rezerviraj termine", "sunday_body": "Novi tjedan"}
    return [
        ("GET", "/clanarine", {}),
        ("POST", f"/clanarine/{ivan}/uplata", plan), ("POST", f"/clanarine/{ivan}/ukloni", plan),
        ("POST", f"/clanarine/{ivan}/ponisti", plan), ("POST", f"/clanarine/{ivan}/produlji", {**plan, "days": "7"}),
        ("POST", f"/clanarine/{ivan}/ponisti-produljenje", plan), ("POST", f"/clanarine/{ivan}/odgodi", {**plan, "date": day}),
        ("POST", f"/clanarine/{ivan}/treninga", {**plan, "n": "10"}),
        ("POST", f"/clanarine/{ivan}/napomena", {**plan, "note": "gotovina"}),
        ("GET", "/clanarine/podaci", {}),
        ("POST", "/clanarine/podaci", {"recipient": "Drugi obrt", "iban": "", "street": "", "place": "", "phone": ""}),
        ("GET", "/korisnici", {}), ("POST", f"/korisnici/{ivan}/trainer", {"revoke": "1"}),
        ("POST", f"/korisnici/{ivan}/obrisi", {"potvrda": "OBRIŠI"}),
        ("GET", "/poruke/obavijesti", {}), ("POST", "/poruke/obavijesti", {"tekst": "Sutra zatvoreno.", "clan": [str(ivan)]}),
        ("POST", "/poruke/obavijesti/proba", {"tekst": "Proba"}), ("POST", "/poruke/automatske", auto),
        ("POST", "/poruke/automatske/proba", auto),
        ("POST", "/copy/hero.kicker", {"text": "Promijenjeno"}), ("POST", "/copy/hero.kicker", {"reset": "1"}),
        ("POST", "/copy/price.reformer.amount", {"text": "99"}), ("POST", f"/copy/aktualno.{ann}.title", {"text": "x"}),
        ("POST", f"/copy/dvorana.{card}.price", {"text": "1"}), ("POST", f"/copy/cjenik.{item}.name", {"text": "x"}),
        ("POST", f"/copy/upitnik.{question}.text", {"text": "x"}), ("POST", "/copy/vodic.1.h", {"text": "x"}),
        ("POST", f"/copy/aktualno.{ann}.image/slika", {"_file": a_photo()}),
        ("POST", "/aktualno/nova", {}), ("POST", f"/aktualno/{ann}/pomak", {"smjer": "gore"}),
        ("POST", f"/aktualno/{ann}/obrisi", {}),
        ("POST", "/dvorana/nova", {}), ("POST", f"/dvorana/{card}/gumb", {"plan": "reformer"}),
        ("POST", f"/dvorana/{card}/obrisi", {}),
        ("POST", "/cjenik/stavka/nova", {"section": "edukacija"}), ("POST", f"/cjenik/stavka/{item}/obrisi", {}),
        ("POST", "/upitnik/pitanje/nova", {}), ("POST", f"/upitnik/pitanje/{question}", {"shown": "off"}),
        ("POST", f"/upitnik/pitanje/{question}/pomak", {"smjer": "gore"}),
        ("POST", f"/upitnik/pitanje/{question}/obrisi", {}),
        ("GET", "/tekstovi", {}),
    ]


def send(c: TestClient, method: str, path: str, data: dict):
    if method == "GET":
        return c.get(path, follow_redirects=False)
    if "_file" in data:
        return c.post(path, files={"slika": ("a.jpg", data["_file"], "image/jpeg")}, follow_redirects=False)
    return c.post(path, data=data, follow_redirects=False)


def test_a_trener_and_a_member_are_refused_every_admins_route_and_nothing_changes():
    """Each of the admin's routes, by its GET or POST with the form it asks
    for: a Trener and a member are refused (403; the editor's fetches their
    JSON 403, "Tekstove uređuje samo admin."), a guest goes to log in (the
    editor's fetches: 401), and none of it changes a row. While staff act
    as a member, the request is the member's: refused as he is. Every
    route of the list is named, the walk above holds the list whole."""
    ids = cast()
    asked = admin_requests(ids)

    def named(method: str, template: str) -> bool:
        pattern = re.sub(r"\\\{\w+\\\}", "[^/]+", re.escape(template))
        return any(m == method and re.fullmatch(pattern, p) for m, p, _ in asked)

    assert [route for route in sorted(web._ADMIN_ROUTES) if not named(*route)] == []
    before = state()
    trener, ivan = client_for(EMAILS["trener"]), client_for(EMAILS["ivan"])
    acting = client_for(EMAILS["admin"])
    assert acting.post(f"/kao/{ids['sara']}", follow_redirects=False).status_code == 303   # the admin in Sara's account
    marked = f"?kao={ids['sara']}"                                        # what her pages' forms and fetches carry
    for method, path, data in asked:
        fetch = path.startswith("/copy/")
        for who, c, where in (("trener", trener, path), ("ivan", ivan, path),
                              ("acting", acting, path + (marked if method == "POST" else ""))):
            r = send(c, method, where, data)
            assert r.status_code == 403, (who, method, path, r.status_code)
            if fetch:
                assert r.json() == {"ok": False, "error": "Tekstove uređuje samo admin."}, (who, path)
        r = send(TestClient(app), method, path, data)
        if fetch or path.endswith("/gumb"):                               # the editor's fetches answer JSON
            assert r.status_code == 401, path
        else:
            assert (r.status_code, r.headers.get("location")) == (303, "/login"), (method, path)
    assert state() == before


def test_an_admin_and_the_owner_pass_every_admins_route():
    """The same requests as an admin, then as the owner: none refused (each
    route does its work: the next test files hold what that is)."""
    ids = cast()
    for email in (EMAILS["admin"], EMAILS["owner"]):
        c = client_for(email)
        for method, path, data in admin_requests(ids):
            if path.endswith("/obrisi") and path.startswith("/korisnici/"):
                continue                                                     # Ivan stays for the owner's turn
            r = send(c, method, path, data)
            assert r.status_code != 403 and r.status_code < 500, (email, method, path, r.status_code)
    r = client_for(EMAILS["owner"]).post(f"/korisnici/{ids['sara']}/obrisi", data={"potvrda": "OBRIŠI"},
                                         follow_redirects=False)
    assert location(r) == "/korisnici?ok=Korisnik je obrisan." and db.get_user(ids["sara"]) is None


def test_the_owners_routes_are_his_alone():
    """Statistika, the acting record and the admin's role: the owner's; an
    admin and a Trener are refused (403), a guest goes to log in."""
    ids = cast()
    asked = (("GET", "/statistika", {}), ("GET", "/kao/zapisi", {}), ("POST", f"/korisnici/{ids['sara']}/admin", {}))
    for email in (EMAILS["admin"], EMAILS["trener"], EMAILS["ivan"]):
        c = client_for(email)
        for method, path, data in asked:
            assert send(c, method, path, data).status_code == 403, (email, path)
    for method, path, data in asked:
        assert send(TestClient(app), method, path, data).headers["location"] == "/login", path
    assert flags(ids["sara"]) == (False, False)
    owner = client_for(EMAILS["owner"])
    for method, path, data in asked[:2]:
        assert send(owner, method, path, data).status_code == 200, path
    assert send(owner, *asked[2]).status_code == 303 and flags(ids["sara"]) == (True, True)


# ---------- a Trener: staff's every other route ----------

def started_termin() -> int:
    """A group termin that began a quarter of an hour ago ("Dodaj člana")."""
    return db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) - timedelta(minutes=15), 60, None, None)


def test_a_trener_keeps_every_other_staff_route():
    """Opened for real as a Trener: the raspored's rosters, a termin's
    roster and "Dodaj člana", Termini and "Veličina grupe", a member's
    karton (its staff controls), the lists of members, a training's
    template, the programmes and the library, the chat's staff side (a
    reply), the chat's hours, and acting as a member."""
    ids = cast()
    t = client_for(EMAILS["trener"])
    sid = started_termin()
    ahead = db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) + timedelta(days=1), 60, None, None)
    day = (datetime.now(config.TZ) + timedelta(days=1)).date()
    week = t.get(f"/raspored?week={day - timedelta(days=day.weekday())}").text
    assert f'action="/admin/session/{ahead}"' in week                      # the rosters, staff's raspored
    roster = t.get(f"/admin/session/{sid}").text
    assert "Dodaj člana" in roster
    r = t.post(f"/admin/session/{sid}/dodaj", data={"user_id": ids["ivan"]}, follow_redirects=False)
    assert r.status_code == 303 and "error=" not in r.headers["location"]
    with db.session_scope() as s:
        added = s.query(Booking).filter_by(session_id=sid, user_id=ids["ivan"]).one()
        assert added.added_by == ids["trener"]
    assert "Veličina grupe" in t.get("/admin").text
    r = t.post("/admin/grupa", data={"size": "9"}, follow_redirects=False)
    assert r.status_code == 303 and db.group_size() == 9
    karton = t.get(f"/karton/{ids['ivan']}").text
    assert "Otvori kao član" in karton and "Ivan" in karton
    for path in ("/kartoni", "/kao", "/dvoranski/clanovi", "/programi", "/treninzi/vjezbe", "/dvoranski/predlosci",
                 "/poruke/clanovi", "/poruke/postavke"):
        assert t.get(path).status_code == 200, path
    r = t.post("/dvoranski/predlosci", data={"title": "Snaga"}, follow_redirects=False)
    template = re.search(r"/dvoranski/predlosci/([0-9]+)", r.headers["location"]).group(1)
    assert "Snaga" in t.get(f"/dvoranski/predlosci/{template}").text
    r = t.post(f"/poruke/clan/{ids['ivan']}", data={"tekst": "Vidimo se sutra."}, follow_redirects=False)
    assert location(r).endswith("ok=Odgovor je poslan.")
    assert [m.body for m in db.thread(ids["ivan"])][-1] == "Vidimo se sutra."
    r = t.post(f"/kao/{ids['ivan']}", follow_redirects=False)
    assert r.status_code == 303
    assert "Gledaš kao" in t.get("/").text


def test_a_trener_keeps_what_staff_see_and_have():
    """What the templates ask can_edit_copy (staff) for stays his: no chat
    bubble (his inbox is /poruke/clanovi, where /poruke sends him), no
    install banner, no phone reminder, no link to a member's own
    Moja članarina on his profile; the admin bar in the admin view, the
    member view a member's with every plan."""
    cast()
    t = client_for(EMAILS["trener"])
    page = t.get("/").text
    for gone in ('id="chatFab"', 'id="a2hs"', 'id="phoneCard"', 'id="pushCard"'):
        assert gone not in page, gone
    assert t.get("/poruke", follow_redirects=False).headers["location"] == "/poruke/clanovi"
    assert 'href="/moja-clanarina"' not in main(t.get("/profil").text)
    assert 'id="clanoviBtn"' in page and 'id="treninziBtn"' in page
    t.post("/pogled", data={"view": "member"})
    page = t.get("/").text
    assert 'id="clanoviBtn"' not in page and '<a href="/treninzi"' in page and '<a href="/dvoranski"' in page


# ---------- a Trener sees a member's pages as a member does ----------

def test_a_treners_pages_carry_no_editor_and_an_admins_do():
    """No page of a Trener's has the ✎ (#copyToggle), an editable text
    (data-copy), an editor's empty box (data-opt) or an .ed span, in either
    view, staff's pages among them; an admin's and the owner's pages have
    the ✎ and their texts editable, as before."""
    ids = cast()
    sid = started_termin()
    pages = ("/", "/raspored", "/cjenik", "/moja-clanarina", "/prehrana", "/profil", "/karton", f"/karton/{ids['ivan']}",
             "/uplata/reformer", "/vodic", "/upitnik", "/dvoranski", "/treninzi", "/kao", "/kartoni", "/dvoranski/clanovi",
             "/admin", f"/admin/session/{sid}", "/poruke/clanovi", "/poruke/postavke", "/programi")
    t = client_for(EMAILS["trener"])
    for view in ("admin", "member"):
        t.post("/pogled", data={"view": view})
        for path in pages:
            r = t.get(path)
            assert r.status_code == 200 and editor_marks(r.text) == [], (view, path, editor_marks(r.text))
    for email in (EMAILS["admin"], EMAILS["owner"]):
        c = client_for(email)
        for path in pages:
            assert 'id="copyToggle"' in c.get(path).text, (email, path)
        assert 'data-copy="hero.kicker"' in c.get("/").text and 'data-copy="cjenik.title"' in c.get("/cjenik").text


def test_a_trener_sees_the_price_list_the_plan_cards_and_the_payment_page_as_a_member_does():
    """The owner: "Its okay if a Trener sees cjenik and a bank account they
    pay to. Everything the user sees should be seen by the trainer as
    well.": /cjenik's content is byte for byte a member's with no plan, so
    are the front page's two rows of plan cards (the QMove tiers, the gym's
    cards: a hidden card none of theirs); the payment page shows him the
    account, with no editor. An admin's /cjenik keeps its editor ("+ Dodaj
    uslugu", "Obriši uslugu"), his front page every card."""
    ids = cast()
    by = ids["admin"]
    db.add_price_item("dvorana", by)
    shown, hidden = db.add_gym_card(by).id, db.add_gym_card(by).id
    db.set_gym_card_shown(hidden, False, by)
    db.save_payment_details(by, recipient="Primjer obrt", street="Ulica 1", place="10000 Zagreb", iban=IBAN,
                            phone="+385 91 000 0000", prices={"reformer": (Decimal("40"), Decimal("40"))})
    t, sara = client_for(EMAILS["trener"]), client_for(EMAILS["sara"])
    assert main(t.get("/cjenik").text) == main(sara.get("/cjenik").text)

    def section(page: str, sid: str) -> str:
        start = page.index(f'id="{sid}"')
        return page[start:page.index("</section>", start)]

    front, theirs = t.get("/").text, sara.get("/").text
    for sid in ("usluge", "dvorana"):
        assert section(front, sid) == section(theirs, sid), sid
    assert f"/dvorana/{hidden}/" not in front and f'data-flag="dvorana.{hidden}.show"' not in front
    pay = t.get("/uplata/reformer").text
    assert uplatnica.spaced(IBAN) in pay and editor_marks(pay) == []
    admin = client_for(EMAILS["admin"])
    page = admin.get("/cjenik").text
    assert "+ Dodaj uslugu" in page and "Obriši uslugu" in page
    assert f'data-flag="dvorana.{hidden}.show"' in admin.get("/").text


def test_a_trener_reads_the_questionnaire_and_the_guide_as_a_member_and_never_sends_it():
    """/upitnik and /vodic are a member's pages to him: one task (the brand
    alone over them), no question's controls; one who never said his sex
    is asked it first, and his answer is kept (no circle back to the
    question); sent, the questionnaire is refused, "Upitnik ispunjavaju
    članovi." (an admin's refusal says where its texts are edited)."""
    ids = cast()
    q = db.add_upitnik_question(ids["admin"])
    db.set_upitnik_question(q.id, {"audience": "not_m"}, ids["admin"])
    new = make_user("novi@test.local", "Novi Trener", "trener", sex=None)
    t = client_for("novi@test.local")
    r = t.get("/upitnik")
    assert 'name="sex"' in r.text and editor_marks(r.text) == []
    r = t.post("/upitnik/spol", data={"sex": "f"}, follow_redirects=False)
    assert r.headers["location"] == "/upitnik" and db.get_user(new).sex == "f"
    page = t.get("/upitnik").text
    assert 'name="sex"' not in page and f'id="step-q{q.id}"' in page
    assert '<header class="topbar compact">' in page and 'action="/upitnik/pitanje/nova"' not in page
    assert editor_marks(page) == [] and 'class="q-add"' not in page
    assert '<header class="topbar compact">' in t.get("/vodic").text
    r = t.post("/upitnik", data={"consent": "1"}, follow_redirects=False)
    assert location(r) == "/upitnik?od=1&error=Upitnik ispunjavaju članovi."
    admin = client_for(EMAILS["admin"])
    assert 'action="/upitnik/pitanje/nova"' in admin.get("/upitnik").text
    r = admin.post("/upitnik", data={"consent": "1"}, follow_redirects=False)
    assert location(r) == "/upitnik?od=1&error=Upitnik ispunjavaju članovi — ovdje se uređuju samo tekstovi."


def view_of(c: TestClient) -> str | None:
    """The client's view, as its session keeps it (Starlette's signed cookie; tests/test_nav.py's)."""
    import base64
    import json

    from itsdangerous import TimestampSigner

    raw = c.cookies.get("session")
    if not raw:
        return None
    return json.loads(base64.b64decode(TimestampSigner(str(config.SECRET_KEY)).unsign(raw.encode()))).get("view")


def test_the_questionnaire_and_the_guide_keep_a_treners_view():
    """Both pages are on the admin's side (staff edited them there), and a
    page asked for takes a staff account's view along to its side. A Trener
    only reads them: his view stays the one he was in (from his member view
    the guide no longer leaves him with the admin's bar); another page of
    the admin's side still takes it along, and an admin's goes with the
    guide as before."""
    cast()
    t = client_for(EMAILS["trener"])
    assert t.post("/pogled", data={"view": "member"}, follow_redirects=False).status_code == 303
    assert view_of(t) == "member"
    for page in ("/vodic", "/upitnik"):
        assert t.get(page).status_code == 200, page
        assert view_of(t) == "member", page
    assert t.get("/kartoni").status_code == 200
    assert view_of(t) == "admin"
    a = client_for(EMAILS["admin"])
    assert a.post("/pogled", data={"view": "member"}, follow_redirects=False).status_code == 303
    assert a.get("/vodic").status_code == 200
    assert view_of(a) == "admin"


# ---------- the bar ----------

def menus(page: str) -> dict[str, list[str]]:
    """The admin bar's menus, each its items' words in order."""
    start = page.index('id="mainNav"')
    nav = page[start:page.index("</nav>", start)]
    return {key: re.findall(r'role="menuitem"[^>]*>\s*<svg[^>]*>.*?</svg><span>([^<]+)</span>', body, re.S)
            for key, body in re.findall(r'id="(\w+)Menu" role="menu"[^>]*>(.*?)\n        </div>', nav, re.S)}


def poruke_chips(page: str) -> list[str]:
    bar = page.split('<nav class="tagbar pnav" aria-label="Poruke">', 1)[1].split("</nav>", 1)[0]
    return re.findall(r'class="tag-chip" href="([^"]+)"', bar)


def test_each_roles_bar():
    """The admin view's bar: the owner's Članovi (Kartoni, Trenutne
    članarine, Poruke, Gledaj kao član, Korisnici), Treninzi, Sadržaj and
    Statistika; an admin's the same but Statistika; a Trener's Članovi
    without Trenutne članarine and Korisnici, Treninzi whole, no Sadržaj
    (he reads its pages in his member view), no Statistika; Poruke's chips
    without Obavijesti for him. In a tab's view the bar is his own, the same."""
    ids = cast()
    clanovi = ["Kartoni", "Trenutne članarine", "Poruke", "Gledaj kao član", "Korisnici"]
    treninzi = ["Raspored", "Dvoranski treninzi", "Online treninzi", "Vježbe"]     # Termini left the bar on 15.12.2026
    sadrzaj = ["Tekstovi", "Cjenik", "Upitnik", "Vodič"]
    want = {"owner": ({"clanovi": clanovi, "treninzi": treninzi, "sadrzaj": sadrzaj}, True),
            "admin": ({"clanovi": clanovi, "treninzi": treninzi, "sadrzaj": sadrzaj}, False),
            "trener": ({"clanovi": ["Kartoni", "Poruke", "Gledaj kao član"], "treninzi": treninzi}, False)}
    for who, (bar, statistika) in want.items():
        c = client_for(EMAILS[who])
        page = c.get("/raspored").text
        assert menus(page) == bar, who
        assert ('href="/statistika"' in page) == statistika, who
        assert ('id="sadrzajBtn"' in page) == (who != "trener"), who
        chips = poruke_chips(c.get("/poruke/clanovi").text)
        assert chips == (["/poruke/clanovi", "/poruke/postavke"] if who == "trener"
                         else ["/poruke/clanovi", "/poruke/obavijesti", "/poruke/postavke"]), who
    t = client_for(EMAILS["trener"])
    t.post("/karton/clan", data={"clan": ids["ivan"], "natrag": "/kartoni"})   # a tab's view: his own bar
    page = t.get("/karton").text
    assert "Gledaš kao" in page and menus(page) == want["trener"][0]
    page = client_for(EMAILS["ivan"]).get("/raspored").text                 # a member's: his tabs, no menu
    assert menus(page) == {} and 'id="clanoviBtn"' not in page and '<a href="/moja-clanarina"' in page


# ---------- no count of members for a Trener ----------

def test_the_lists_of_members_count_for_an_admin_alone():
    """/kao, Kartoni and the admin's Dvoranski treninzi: an admin's chips
    say how many members each holds and the narrowed list "N od M"; a
    Trener's chips and line say no number (the owner: "shouldnt have a view
    in the number of users"), "prikaži sve" and every row his all the same."""
    cast()
    paths = ("/kao", "/kartoni", "/dvoranski/clanovi")
    for email, counts in ((EMAILS["admin"], True), (EMAILS["trener"], False)):
        c = client_for(email)
        for path in paths:
            page = c.get(path, params={"grupa": "online"}).text
            bar = page.split('<div class="tagbar kao-groups"', 1)[1].split(">", 1)[1].split("</div>", 1)[0]
            found = page.split('<p class="hint kao-found"', 1)[1].split("</p>", 1)[0]
            assert ('class="kao-gn"' in bar) == counts and ('class="kao-n"' in found) == counts, (email, path)
            assert (" od " in found) == counts and "prikaži sve</a>" in found, (email, path)
            assert re.sub(r"<[^>]+>", "", bar).split() == ["Svi", "Dvorana", "Online", "Bez", "članarine"] or counts
            assert len(re.findall(r'<div class="kao-row"', page)) == 3, (email, path)


# ---------- the roles on Korisnici ----------

def rows(page: str) -> list[str]:
    return page.split('<dialog id="delDlg"')[0].split('<div class="ko-row"')[1:]


def row_of(page: str, email: str) -> str:
    return next(r for r in rows(page) if f"{email}<" in r or f'data-mail="{email}"' in r)


def buttons(row: str) -> list[tuple[str, str]]:
    """A row's role buttons: (what its form posts to after the account's
    id, its words), in order; revoke said by a "-"."""
    found = []
    for form in re.findall(r'<form method="post" action="/korisnici/[0-9]+/(trainer|admin)"(.*?)</form>', row, re.S):
        what, body = form
        found.append((("-" if 'name="revoke" value="1"' in body else "+") + what,
                      re.search(r"<button[^>]*>([^<]+)</button>", body).group(1)))
    return found


def test_the_roles_control_each_viewer_its_own_steps():
    """Each row's role in words (vlasnik, admin, trener, polaznik) and, a
    ladder's step each, asking first, what its viewer may press: the owner
    a member's "Promoviraj u trenera", a Trener's "Promoviraj u admina" and
    "Ukini trenera", an admin's "Ukini admina", nothing on his own; an
    admin a member's "Promoviraj u trenera" and a Trener's "Ukini trenera",
    an admin's, the owner's and his own role as words alone. A Trener and a
    member never see the page."""
    ids = cast()
    want = {
        EMAILS["owner"]: {"trener@test.local": [], "amir@test.local": [("-admin", "Ukini admina")],
                          "mia@test.local": [("+admin", "Promoviraj u admina"), ("-trainer", "Ukini trenera")],
                          "sara@test.local": [("+trainer", "Promoviraj u trenera")]},
        EMAILS["admin"]: {"trener@test.local": [], "amir@test.local": [],
                          "mia@test.local": [("-trainer", "Ukini trenera")],
                          "sara@test.local": [("+trainer", "Promoviraj u trenera")]},
    }
    words = {"trener@test.local": "vlasnik", "amir@test.local": "admin", "mia@test.local": "trener",
             "sara@test.local": "polaznik"}
    for viewer, expected in want.items():
        page = client_for(viewer).get("/korisnici").text
        assert "style=" not in main(page), "an inline style"
        for email, steps in expected.items():
            row = row_of(page, email)
            assert f'<span class="ko-facts">{words[email]} · ' in row, (viewer, email)
            assert buttons(row) == steps, (viewer, email, buttons(row))
            assert row.count("data-confirm-title=") == len(steps), (viewer, email)
    owner_page = client_for(EMAILS["owner"]).get("/korisnici").text
    assert "admina postavlja samo vlasnik aplikacije" in owner_page and 'href="/kao/zapisi"' in owner_page
    admin_page = client_for(EMAILS["admin"]).get("/korisnici").text
    assert "Trenera postavljaš ti, admina samo vlasnik aplikacije." in admin_page and 'href="/kao/zapisi"' not in admin_page
    assert len(ids) == len(rows(owner_page)) == len(rows(admin_page))      # every account listed, to both


def test_who_may_set_which_role():
    """The owner walks an account up and down the ladder: Član → Trener →
    Admin → Trener → Član, each with its flash; making a member an admin
    makes him staff, taking staff from an admin takes the admin's rights;
    the owner's own role is never taken. An admin makes a member a Trener
    and takes it away; on an admin, the owner or himself he is refused,
    nothing changed; the admin's role is not his to give. A Trener and a
    member are refused both routes; an id with no account is a 404."""
    ids = cast()
    owner, admin = client_for(EMAILS["owner"]), client_for(EMAILS["admin"])
    sara = ids["sara"]

    def press(c, uid, what, revoke=False):
        return location(c.post(f"/korisnici/{uid}/{what}", data={"revoke": "1"} if revoke else {}, follow_redirects=False))

    for what, revoke, said, now in (("trainer", False, "Sara je sada trener.", (True, False)),
                                    ("admin", False, "Sara je sada admin.", (True, True)),
                                    ("admin", True, "Sara više nije admin.", (True, False)),
                                    ("trainer", True, "Sara više nije trener.", (False, False)),
                                    ("admin", False, "Sara je sada admin.", (True, True)),        # a member straight to admin
                                    ("trainer", True, "Sara više nije trener.", (False, False))):  # staff takes admin with it
        assert press(owner, sara, what, revoke) == f"/korisnici?ok={said}", (what, revoke)
        assert flags(sara) == now, (what, revoke)
    for what in ("trainer", "admin"):
        assert press(owner, ids["owner"], what, revoke=True) == "/korisnici?error=Vlasniku se uloga ne može ukinuti."
    assert press(admin, sara, "trainer") == "/korisnici?ok=Sara je sada trener." and flags(sara) == (True, False)
    assert press(admin, sara, "trainer", revoke=True) == "/korisnici?ok=Sara više nije trener." and flags(sara) == (False, False)
    assert press(admin, ids["trener"], "trainer", revoke=True) == "/korisnici?ok=Mia više nije trener."
    assert flags(ids["trener"]) == (False, False)
    other = make_user("drugi@test.local", "Drugi Admin", "admin")
    for uid, revoke in ((other, True), (other, False), (ids["admin"], True), (ids["owner"], False)):
        assert press(admin, uid, "trainer", revoke) == f"/korisnici?error={web.ROLE_NOT_YOURS}", (uid, revoke)
    assert flags(other) == flags(ids["admin"]) == (True, True) and flags(ids["owner"]) == (False, False)
    assert press(admin, ids["owner"], "trainer", revoke=True) == "/korisnici?error=Vlasniku se uloga ne može ukinuti."
    assert admin.post(f"/korisnici/{sara}/admin", follow_redirects=False).status_code == 403
    for email in (EMAILS["trener"], EMAILS["ivan"]):
        c = client_for(email)
        for what in ("trainer", "admin"):
            assert c.post(f"/korisnici/{sara}/{what}", follow_redirects=False).status_code == 403, (email, what)
    assert flags(sara) == (False, False)
    nobody = max(ids.values()) + 1000
    for c, what in ((owner, "trainer"), (owner, "admin"), (admin, "trainer")):
        assert c.post(f"/korisnici/{nobody}/{what}", follow_redirects=False).status_code == 404, what


def until_waiting(n: int) -> None:
    """Until `n` connections of this database wait on a lock (5 s at most)."""
    waiting = ("SELECT count(DISTINCT l.pid) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
               "WHERE NOT l.granted AND a.datname = current_database()")
    with db.engine.connect() as probe:
        for _ in range(100):
            if probe.execute(sa_text(waiting)).scalar() >= n:
                return
            time.sleep(0.05)
    raise AssertionError(f"{n} not waiting")


def both(uid: int, first, second) -> list:
    """`first`, then `second`, each in a thread of its own, while a third
    connection holds the account's row (FOR UPDATE): `first` waits on it,
    then `second` waits behind `first`; then the row goes. Each call's
    result or exception, in that order."""
    out: list = [None, None]

    def run(i, fn):
        try:
            out[i] = fn()
        except Exception as e:                                               # noqa: BLE001 — the result to assert on
            out[i] = e

    holder = db.engine.connect()
    tx = holder.begin()
    holder.execute(sa_text("SELECT id FROM users WHERE id = :u FOR UPDATE"), {"u": uid})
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


def test_an_admins_step_and_the_owners_at_once():
    """Two writes of one account's role at once, two connections: the later
    one's answer stands and the row never breaks the rule. The owner makes
    a Trener an admin while an admin takes his trainer role: when the
    owner's goes first, the admin's finds an admin and changes nothing
    (asked in its own statement, read anew after the wait); when the
    admin's goes first, the Trener is a member, then the owner's admin."""
    ids = cast()
    t = ids["trener"]
    first, second = both(t, lambda: db.set_admin_id(t, True), lambda: db.set_trainer_id(t, False, by_admin=ids["admin"]))
    assert (first, second) == (True, False) and flags(t) == (True, True)
    db.set_admin_id(t, False)
    first, second = both(t, lambda: db.set_trainer_id(t, False, by_admin=ids["admin"]), lambda: db.set_admin_id(t, True))
    assert (first, second) == (True, True) and flags(t) == (True, True)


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


def test_the_migration_makes_todays_staff_admins():
    """b7d41c9e2a60 after f74b0a3dc5e6, run on qmt_test as before it:
    every account that is staff today becomes an admin (nobody loses a
    right at the deploy), a member and an owner with no flag stay as they
    are; the column and the rule as the model has them; downgrade drops
    both, upgraded again."""
    from alembic.autogenerate import compare_metadata

    mig = _migration("b7d41c9e2a60_users_is_admin.py")
    assert (mig.revision, mig.down_revision) == ("b7d41c9e2a60", "f74b0a3dc5e6")
    ids = cast()
    with db.engine.begin() as conn:
        conn.execute(sa_text("ALTER TABLE users DROP CONSTRAINT ck_users_admin_staff"))
        conn.execute(sa_text("ALTER TABLE users DROP COLUMN is_admin"))
    _run(mig.upgrade)
    for who, now in (("admin", (True, True)), ("trener", (True, True)), ("owner", (False, False)),
                     ("ivan", (False, False)), ("sara", (False, False))):
        assert flags(ids[who]) == now, who
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if "users" in repr(d)] == []
    checks = {c["name"]: c["sqltext"] for c in sa_inspect(db.engine).get_check_constraints("users")}
    assert "ck_users_admin_staff" in checks
    with pytest.raises(IntegrityError):
        with db.engine.begin() as conn:
            conn.execute(sa_text("UPDATE users SET is_trainer = false WHERE id = :u"), {"u": ids["trener"]})
    _run(mig.downgrade)
    assert "is_admin" not in {c["name"] for c in sa_inspect(db.engine).get_columns("users")}
    assert "ck_users_admin_staff" not in {c["name"] for c in sa_inspect(db.engine).get_check_constraints("users")}
    _run(mig.upgrade)
    assert flags(ids["trener"]) == (True, True) and flags(ids["ivan"]) == (False, False)


# ---------- the script ----------

def test_the_script_makes_a_trener_or_an_admin():
    """scripts/make_trainer.py as before makes a trainer, now a Trener;
    --admin an admin, --admin --revoke takes the admin's rights alone,
    --revoke staff with them; an address with no account is refused."""
    ids = cast()
    env = {**os.environ, "DATABASE_URL": "postgresql+psycopg:///qmt_test"}

    def run(*args):
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "make_trainer.py"), *args], env=env,
                              capture_output=True, text=True, timeout=120)

    for args, said, now in ((("sara@test.local",), "trainer: sara@test.local", (True, False)),
                            (("sara@test.local", "--admin"), "admin: sara@test.local", (True, True)),
                            (("sara@test.local", "--admin", "--revoke"), "admin revoked: sara@test.local", (True, False)),
                            (("amir@test.local", "--revoke"), "revoked: amir@test.local", (False, False))):
        r = run(*args)
        assert (r.returncode, r.stdout.strip()) == (0, said), (args, r.stderr)
    assert flags(ids["sara"]) == (True, False) and flags(ids["admin"]) == (False, False)
    r = run("nema@test.local", "--admin")
    assert r.returncode != 0 and "they must sign up first" in r.stderr


# ---------- who of the staff wrote to a member (15.12.2026) ----------

def writers(page: str) -> list[str]:
    """Each message's line under it up to its time, as a reader reads it:
    who wrote it and what it is."""
    found = []
    for line in re.findall(r'<p class="chat-meta">(.*?)<time', page, re.S):
        said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", line))).strip()
        found.append(said[:-1].strip() if said.endswith("·") else said)
    return found


def test_a_member_reads_who_of_the_staff_wrote_to_him(monkeypatch):
    """The owner: "The trainer can have access to the same chat, but when a
    message is sent to a user, it should be said if its Amir sending the
    message or the Trainer and which Trainer": in the member's thread (the
    page and the window) an admin's message by his first name ("Amir"), a
    Trener's by the word and his ("Trener Mia"), the owner's by his
    ("Tvrtko"); one whose writer has no name, or whose account went, and
    the automatic reply by the word alone; a message to many by its
    writer's. The notification's title the same, "Nova poruka: …", and
    "Odgovor: …" after his own message; with no name the titles of before.
    No staff member's last name nor address reaches him; staff's side
    names each writer in full, as before."""
    titles = []
    monkeypatch.setattr("qmt.reminders.notify", lambda devices, message, ttl: titles.append(message["title"]) or True)
    ids = cast()
    ivan = ids["ivan"]
    from qmt.models import Message, PushDevice

    with db.session_scope() as s:
        s.add(PushDevice(user_id=ivan, endpoint="https://fcm.googleapis.com/fcm/send/ivan", p256dh="k", secret="s"))
    nameless = db.create_user("bez@test.local", "", auth.hash_password("lozinka123"), sex="f").id
    db.mark_email_verified("bez@test.local")
    assert db.set_trainer_id(nameless, True)
    gone = make_user("luka@test.local", "Luka Prolazni", "trener")

    def write(email: str, text: str) -> None:
        r = client_for(email).post(f"/poruke/clan/{ivan}", data={"tekst": text}, follow_redirects=False)
        assert location(r).endswith("ok=Odgovor je poslan."), email

    write(EMAILS["admin"], "Prvo od admina.")
    db.send_member_message(ivan, "Hvala!")
    write(EMAILS["trener"], "Od trenerice.")
    write(EMAILS["owner"], "Od vlasnika.")
    write("bez@test.local", "Bez imena.")
    write("luka@test.local", "Od Luke.")
    with db.engine.begin() as conn:                                       # his account gone: his message stays
        conn.execute(sa_text("DELETE FROM users WHERE id = :u"), {"u": gone})
    with db.session_scope() as s:                                         # the automatic reply: no writer
        s.add(Message(member_id=ivan, sender_id=None, from_staff=True, auto=True, body="Javit ćemo se.",
                      day=config.today()))
    db.send_broadcast(ids["admin"], "Sutra zatvoreno.", [ivan], "Svi")
    want = ["Amir", "Ti", "Trener Mia", "Tvrtko", "Trener", "Trener", "Trener · automatska poruka", "Amir · obavijest"]
    ci = client_for(EMAILS["ivan"])
    page, nit = ci.get("/poruke").text, ci.get("/poruke/nit").text
    assert writers(page) == writers(nit) == want
    assert titles == ["Nova poruka: Amir", "Odgovor: Trener Mia", "Nova poruka: Tvrtko", "Poruka od trenera",
                      "Nova poruka: Trener Luka"]
    for hidden in ("Šoša", "Trenerica", "Vlasnik", "Prolazni", "amir@test.local", "mia@test.local", "trener@test.local",
                   "bez@test.local", "luka@test.local"):
        assert hidden not in page and hidden not in nit and not any(hidden in t for t in titles), hidden
    staff = writers(client_for(EMAILS["trener"]).get(f"/poruke/clan/{ivan}").text)
    assert staff[:4] == ["Amir Šoša", "Ivan Horvat", "Mia Trenerica", "Tvrtko Vlasnik"]
    # a Trener made an admin is named as one from then on: his role now
    assert db.set_admin_id(ids["trener"], True)
    assert writers(ci.get("/poruke/nit").text)[2] == "Mia"
