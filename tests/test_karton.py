"""Karton: access control, the upitnik's gate on online treninzi, diary
ownership. The upitnik itself (its scoring, its route, its block on the
karton) is tests/test_upitnik.py.

Since 23.11.2026 (Amir: "da si on može sam upisati koji trening je radio …
izračun maksova, na primjer ako radi bench, napravi mi sa 90 kila 6
ponavljanja … da mu automatski kalkulira njegov maks u benchu"; the owner's
decisions the same day) a training's osvrt carried the exercises done
(TrainingLog.sets, migration f43e976906a1, run for real on qmt_test there and
back). That plain form went on 26.11.2026 (build 3: a termin's training is
a gym training, tests/test_gym.py), and its rows stay: these tests write
them as it left them (legacy_training, legacy_osvrt), listed as before with
their "Serije", their napor, osjećaj and komentar still edited in place
(their exercises read only), deleted, and read by the maxes and the
exercise's history. The karton estimates each exercise's max
(db.estimated_maxes: Epley's formula over the best set, gym and online
alike, a bodyweight exercise's most reps).

The karton's part 2, the same day (Amir: "tjelesna visina, tjelesna masa,
onda slika jednomjesečno … ograničenja koja će se on napisati, bolovi itd.";
the owner: "Height is one number, weight a dated history, limitations a free
text, the photo optional and shrunk like the landing's photos, visible to the
member and Amir only"; migration 0401f7fb9861, run for real on qmt_test there
and back): the height on /profil and in the karton's head line, the weight
card (one value a day, the history, its ✕), "Ograničenja i bolovi" (the
member's text, the trainer's amber chip), and "Napredak — fotografije" (one
photo a month, shrunk and bare as an announcement's, served by /media to the
member and staff only), in a test client, under racing writes and on a
phone.

Since 24.11.2026 staff (the trainer, the owner) have a karton of their own
at /karton (the owner: "Lets show the Karton tab in the Admin view as well
so that Amir can check out the changes we made there"): a member's, less
the upitnik card and the termini. And the maxes never count a set that
holds seconds: since the same day an online exercise may ask for reps and
seconds, its sets {"reps": 5, "seconds": 30}.

Since 25.11.2026 the karton is one column, the diary last (the owner:
"Everything should be one above the other and the 'dnevnik treninga'
should be last"; from 1000px its cards in two columns above the diary:
"if you have more room on the PC layout, you can use more columns"), read
in a browser on the three views; and its texts are copy slots, printed in
spans (bare() reads through them; tests/test_copy.py proves them).

The karton again, the same day (Amir: "U ograničenja i bolovi treba dodati
mogućnost da se doda slika ili pdf. … Tjelesna masa tu bi promijenio u
tjelesna kompozicija gdje opet mogu dodati pdf ili sliku ili samo upisati
ručno masu"; the owner: "We need a search bar for each user. Admins can
access everyone's karton and search a particular exercise."; migration
2b7e4c9a61d3, run for real on qmt_test there and back): documents under the
limitations (a PDF as it came, an image shrunk; ten at most, under the
member's row lock), "Tjelesna kompozicija" (an entry a mass, a document or
both), /media serving each kind to its member and staff only, and
"Povijest vježbe" (db.logged_exercises, db.exercise_history: every time
an exercise was done, gym and online alike), in a test client, under
racing writes and on a phone."""

from __future__ import annotations

import importlib.util
import json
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

import io
from decimal import Decimal

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import inspect as sa_inspect, text as sa_text
from sqlalchemy.exc import IntegrityError

from qmt import auth, config, copy, db, storage
from qmt.models import Base, Booking, TrainingLog, User
from qmt.web.app import _month_label, app

PORT = 8116    # test_copy's server is 8111, test_raspored_ui's and test_upitnik_ui's 8112, test_nav's 8113, test_programs' 8114, test_player's 8115


@pytest.fixture(autouse=True)
def clean_db(tmp_path, monkeypatch):
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    # the karton's photos (23.11.2026) land in a throwaway dir, never the
    # real data/uploads, and never a real R2 bucket: a developer's .env may
    # carry live R2_* keys (as in tests/test_programs.py). The browser
    # test's server is a thread of this process, and storage reads config
    # at every call: it sees these too.
    monkeypatch.setattr(config, "MEDIA_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "R2_ACCOUNT_ID", "")
    yield


def make_user(email: str, is_trainer: bool = False,
              plans: tuple[str, ...] = ("online",), complete: bool = True) -> int:
    from datetime import date

    u = db.create_user(email, email.split("@")[0], auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    if complete:  # incomplete profiles bounce login to /profil
        db.update_profile(u.id, email.split("@")[0], "Test", date(1990, 1, 1), "")
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"},
               follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/", "login failed"
    return c


def bare(html: str) -> str:
    """A page with its texts' spans unwrapped: since 25.11.2026 every static
    text of the karton is a copy slot, printed in a span (a member's
    span.t, the editor's span.ed.t with its key and label); unwrapped, the
    markup around a text reads as it did, so an assertion about it keeps
    its meaning. tests/test_copy.py proves the spans themselves."""
    return re.sub(r'<span class="(?:ed )?t"[^>]*>(.*?)</span>', r"\1", html, flags=re.S)


def karton_only(page: str) -> str:
    """A staff member's own karton without the editor's panel "Svi tekstovi
    kartona" (25.11.2026: every karton text, those only a member or the
    trainer's view shows among them, at the bottom of his page, in edit mode
    only): what the page itself shows him."""
    return page.split('<section class="card k-texts"')[0]


def seed_questions() -> None:
    """The upitnik's questions: the gym owner's fifteen, as the migration
    makes them (copy.UPITNIK_DEFAULT_QUESTIONS)."""
    for question in copy.UPITNIK_DEFAULT_QUESTIONS:
        db.add_upitnik_question(None, question)


def filled_upitnik() -> dict[str, str]:
    """A whole upitnik (version 2) as the form posts it, to the fifteen
    (seed_questions): each choice's first option, every scale at 2 (the
    score 2.0: početna; no pain to ask about), no injuries, the consent
    ticked."""
    form = {f"q{q['id']}": q["options"][0] for q in copy.UPITNIK_DEFAULT_QUESTIONS if q["kind"] == "choice"}
    form.update({f"q{q['id']}": "2" for q in copy.UPITNIK_DEFAULT_QUESTIONS if q["kind"] == "scale"})
    form.update({"q15": "ne", "consent": "da"})
    return form


# ---------- karton access ----------

def test_karton_self_other_and_trainer():
    ivan = make_user("ivan@test.local")
    make_user("ana@test.local")
    make_user("trener@test.local", is_trainer=True)

    ci = client_for("ivan@test.local")
    assert ci.get("/karton").status_code == 200
    # the /karton/{id} route is trainer-only — even for one's own id
    assert ci.get(f"/karton/{ivan}").status_code == 403
    ca = client_for("ana@test.local")
    assert ca.get(f"/karton/{ivan}").status_code == 403

    ct = client_for("trener@test.local")
    assert ct.get(f"/karton/{ivan}").status_code == 200
    # since 24.11.2026 the trainer has a karton of his own (until then: bounced to članarine)
    r = ct.get("/karton", follow_redirects=False)
    assert r.status_code == 200 and "<h1>Moj karton</h1>" in bare(r.text)


def test_staff_have_a_karton_of_their_own():
    """Since 24.11.2026 (the owner: "Lets show the Karton tab in the Admin
    view as well so that Amir can check out the changes we made there")
    /karton is staff's own as a member's: the trainer's, and the owner's
    who does not train. Neither has the upitnik card (staff never fill it)
    nor "Nadolazeći termini" (they book none), and the empty diary says
    "Još nema treninga u dnevniku." with no way to book (and since
    27.11.2026 no form: "+ Dodaj trening izvan termina" went to the tab).
    The rest is a member's: his training outside a termin (a gym training
    since 26.11.2026, made on the tab "Dvoranski treninzi" since
    27.11.2026) is in his diary, the maxes count what he ticks in it, his
    weight and his limitations save, and his finished
    online pass (staff use the player) is in his diary. A client's karton,
    /karton/<id>, is staff's, the trainer's and the owner's alike (the
    owner's alone for some hours of 27.11.2026, until the Karton tab's
    search came to open it): its crumb leads back to the Karton tab, whose
    tab is on there, its upitnik block and its termini as they were; and a
    client's own keeps both."""
    ivan = make_user("ivan@test.local")                                       # an online plan, no upitnik yet
    amir = make_user("amir@test.local", is_trainer=True, plans=())
    make_user("trener@test.local", plans=())                                  # the owner (OWNER_EMAIL), not a trainer
    ex = library("Potisak s klupe", "Plank")
    ca, co = client_for("amir@test.local"), client_for("trener@test.local")
    for c in (ca, co):
        page = bare(karton_only(c.get("/karton").text))
        assert "<h1>Moj karton</h1>" in page
        for gone in ('<section class="upitnik', "Upitnik još nije ispunjen", "Ispuni upitnik",
                     "dio zasebne članarine", 'id="termini-h"', "Nadolazeći termini", "rezerviraj prvi"):
            assert gone not in page, gone
        assert '<p class="hint">Još nema treninga u dnevniku.</p>' in page
        assert 'id="trening-novi"' not in page and 'action="/karton/trening"' not in page   # the tab's since 27.11.2026
        assert 'id="masa"' in page and 'id="ogranicenja"' in page and 'id="napredak"' in page

    today = config.today()
    # his training outside a termin (since 26.11.2026 a gym training, its date
    # alone, then its page; since 27.11.2026 at /dvoranski, its blocks, made
    # on the tab): a Stanica added there, its exercise chosen and a set ticked
    r = ca.post("/dvoranski/trening", data={"day": today.isoformat()}, follow_redirects=False)
    [log] = db.gym_trainings(amir)
    assert location(r) == f"/dvoranski/trening/{log.id}" and ca.get(location(r)).status_code == 200
    ca.post(f"/dvoranski/trening/{log.id}/blok", data={"vrsta": "stanica"})
    [block] = db.gym_training(log.id, amir).blocks
    ca.post(f"/dvoranski/trening/{log.id}/blok/{block.id}/stanica", data={"exercise_id": str(ex["Potisak s klupe"])})
    ca.post(f"/dvoranski/trening/{log.id}/blok/{block.id}/odradeno", data={"polja": "reps,kg", "rows": "1",
                                                                           "reps_1": "6", "kg_1": "90"})
    assert location(ca.post("/karton/masa", data={"kg": "82,5", "day": today.isoformat()}, follow_redirects=False)) == \
        "/karton?ok=Masa je spremljena.#masa"
    ca.post("/karton/ogranicenja", data={"text": "Staro koljeno."})
    pid = db.create_program("Online", None, "pocetna", "cijelo")
    did = db.add_day(pid)
    it = db.add_day_item(did, ex["Plank"], "trening")
    db.update_day_item(it, "trening", 3, None, 40, None, None, "")
    ca.post(f"/treninzi/{pid}/dan/{did}/kreni")
    ca.post(f"/treninzi/{pid}/dan/{did}/vjezba/1", data={"rows": "1", "item": str(it), "sec_1": "40"})
    ca.post(f"/treninzi/{pid}/dan/{did}/kraj", data={"effort": "5"})
    [done] = db.passes(amir)
    page = ca.get("/karton").text
    assert f'id="gt-{log.id}"' in page and f'id="pass-{done.id}"' in page and "Još nema treninga" not in karton_only(page)
    assert sets_lines(page.split(f'id="pass-{done.id}"')[1].split('<div class="log-entry')[0]) == ["Plank: 40 s"]
    assert maxes_rows(page) == [("Potisak s klupe", "108 kg", f"90 kg × 6 {today.strftime('%-d.%-m.%Y.')}")]
    assert '<dd class="ms-val">82,5 kg</dd>' in page and "Staro koljeno." in page
    assert "Nadolazeći termini" not in karton_only(page) and '<section class="upitnik' not in page

    # a client's, /karton/<id>: the trainer opens it again (27.11.2026), as
    # the owner does; since 28.11.2026 an admin page, under the admin's
    # Članovi → Kartoni (lit there, its item current), its crumb leading both
    # there (the Karton tab, its search, on 27.11.2026)
    for c in (ca, co):
        r = c.get(f"/karton/{ivan}")
        assert r.status_code == 200
        seen = r.text
        assert '<nav class="crumbs" aria-label="Putanja"><a href="/kartoni">Kartoni</a><span class="sep">/</span>' in seen
        assert 'id="clanoviBtn" class="navbtn menu-btn on"' in seen
        assert re.findall(r'<a href="([^"]+)" role="menuitem" aria-current="page">', seen) == ["/kartoni"]
        assert '<a href="/karton" class="on">Karton</a>' not in seen
        assert 'id="termini-h"' in seen and "Upitnik još nije ispunjen." in seen and 'id="trening-novi"' not in seen
    own = client_for("ivan@test.local").get("/karton").text                  # and his own
    assert 'id="termini-h"' in own and "Ispuni upitnik" in own and "rezerviraj prvi" in own


# ---------- upitnik gates online treninzi ----------

def test_programs_hidden_until_upitnik_filled():
    make_user("trener@test.local", is_trainer=True)
    make_user("ivan@test.local")                # has the online plan, no upitnik
    seed_questions()
    pid = db.create_program("Online blok A", None, "pocetna", "cijelo")

    ci = client_for("ivan@test.local")
    page = ci.get("/treninzi").text
    assert "Online blok A" not in page          # programme exists, stays hidden
    assert "Ispuni upitnik" in page
    assert ci.get(f"/treninzi/{pid}").status_code == 403   # direct URL too

    # a low score -> pocetna: the programme of that razina opens automatically (by razina alone since 23.11.2026)
    ci.post("/upitnik", data=filled_upitnik(), follow_redirects=False)
    page = ci.get("/treninzi").text
    assert "Online blok A" in page
    assert ci.get(f"/treninzi/{pid}").status_code == 200


# ---------- online tab gated on the plan ----------

def test_online_tab_gated_without_plan():
    make_user("trener@test.local", is_trainer=True, plans=())
    ivan = make_user("ivan@test.local", plans=())      # no online plan
    pid = db.create_program("Online blok B", None, "pocetna", "cijelo")

    ci = client_for("ivan@test.local")
    page = ci.get("/raspored").text
    assert "Online treninzi" not in page               # tab gone from the nav
    page = ci.get("/treninzi").text                    # direct URL: gate card
    assert "dio zasebne članarine" in page and "Online blok B" not in page
    assert ci.get(f"/treninzi/{pid}").status_code == 403
    r = ci.get("/upitnik", follow_redirects=False)     # upitnik gated too
    assert r.status_code == 303 and "error" in r.headers["location"]

    db.record_payment(ivan, "online")                  # plan paid -> tab back
    assert "Online treninzi" in ci.get("/raspored").text
    assert "Ispuni upitnik" in ci.get("/treninzi").text


# ---------- profil ----------

def test_incomplete_profile_bounces_login_then_saves():
    make_user("ivan@test.local", plans=(), complete=False)
    c = TestClient(app)
    r = c.post("/login", data={"email": "ivan@test.local", "password": "lozinka123"},
               follow_redirects=False)
    assert r.headers["location"] == "/profil?dopuni=1"

    # a half-filled form is still incomplete -> stays on the form
    r = c.post("/profil", data={"name": "Ivan", "last_name": "Horvat"},
               follow_redirects=False)
    assert r.headers["location"].startswith("/profil?ok=")

    # finishing the entry form drops them on the landing page, not back here
    r = c.post("/profil", data={"name": "Ivan", "last_name": "Horvat",
                                "birth_date": "1992-04-01", "phone": "091 111 222"},
               follow_redirects=False)
    assert r.headers["location"].startswith("/?ok=")
    u = db.get_user_by_email("ivan@test.local")
    assert u.full_name == "Ivan Horvat" and u.profile_complete
    assert u.birth_date.isoformat() == "1992-04-01"

    # a LATER edit is not the entry pass — it stays on the profile page
    r = c.post("/profil", data={"name": "Ivan", "last_name": "Horvat",
                                "birth_date": "1992-04-01", "phone": "091 222 333"},
               follow_redirects=False)
    assert r.headers["location"].startswith("/profil?ok=")

    r = c.post("/login", data={"email": "ivan@test.local", "password": "lozinka123"},
               follow_redirects=False)
    assert r.headers["location"] == "/"                # complete -> normal login

    # garbage birth date refused
    r = c.post("/profil", data={"name": "Ivan", "last_name": "Horvat",
                                "birth_date": "3000-01-01"}, follow_redirects=False)
    assert "error" in r.headers["location"]


# ---------- a termin owed its training; the plain form's rows (26.11.2026) ----------

def attended_session(uid: int, hours_ago: float = 3, duration: int = 60) -> int:
    """A finished termin the user was booked into (booked directly — book()
    rightly refuses past sessions)."""
    sid = db.add_oneoff_session("Grupni trening",
                                datetime.now(config.TZ) - timedelta(hours=hours_ago),
                                duration, 8, None)
    with db.session_scope() as s:
        s.add(Booking(user_id=uid, session_id=sid))
    return sid


def _legacy(uid: int, day: date, effort: int | None, note: str, feeling: str | None, sets, session_id) -> int:
    with db.session_scope() as s:
        row = TrainingLog(user_id=uid, session_id=session_id, date=day, effort=effort, feeling=feeling, note=note,
                          sets=json.dumps(sets or [], ensure_ascii=False))
        s.add(row)
        s.flush()
        return row.id


def legacy_osvrt(uid: int, session_id: int, effort: int, feeling: str | None, note: str,
                 sets: list[dict] | None = None) -> int:
    """An osvrt of a termin as the plain form of 23.11.2026 wrote it (on the
    termin's Zagreb date, its exercises in `sets`): none is made since
    26.11.2026 (build 3), the rows already there stay; its id."""
    with db.session_scope() as s:
        day = s.get(db.TrainingSession, session_id).starts_at.astimezone(config.TZ).date()
    return _legacy(uid, day, effort, note, feeling, sets, session_id)


def legacy_training(uid: int, day: date, effort: int | None, note: str, feeling: str | None = None,
                    sets: list[dict] | None = None) -> int:
    """A training outside a termin as that form wrote it; its id."""
    return _legacy(uid, day, effort, note, feeling, sets, None)


def location(r) -> str:
    """A redirect's location as a person reads it ("+" a space)."""
    return unquote(r.headers["location"]).replace("+", " ")


def finish(uid: int, sid: int) -> int:
    """The member's training of a termin, its osvrt saved (the way a termin
    stops being owed): its id."""
    tid = db.gym_training_for(uid, sid, staff=True)
    db.finish_gym_training(tid, uid, 6, None, "", staff=True)
    return tid


def termin_on(uid: int, day: date, hour: int = 10, canceled: bool = False) -> int:
    """A termin of `day` at `hour` (Zagreb) the user is booked into, booked
    directly (book() refuses a past one); canceled if asked."""
    sid = db.add_oneoff_session("Grupni trening", datetime(day.year, day.month, day.day, hour, tzinfo=config.TZ),
                                60, 8, None)
    with db.session_scope() as s:
        s.add(Booking(user_id=uid, session_id=sid))
    if canceled:
        db.set_session_canceled(sid, True)
    return sid


def marks_of(page: str) -> dict[str, str]:
    from html import unescape
    return json.loads(unescape(re.search(r'<div class="card dcal" id="dcal" hidden data-marks="([^"]*)"', page).group(1)))


def test_the_diary_calendar_marks_each_day_and_each_row_says_its_day():
    """5.12.2026, the owner: "should we add a similar monthly view with
    marks when a training was done? If there is something missing then its
    a different color to when the training was completed and the training
    log was filled in". Each day's mark (app._diary_marks): a past termin
    with nothing written "todo", one whose training is finished or an old
    osvrt "done", "Nisam bio/la" "absent", a termin ahead "next"; a day of
    a written and an owed one shows the owed; a canceled termin marks
    nothing. Every diary row carries its day (the script's filter); the
    trainer's view of the karton has the calendar too; a member with no row
    and no termin none."""
    today = config.today()
    days = {n: today - timedelta(days=n) for n in (3, 5, 7, 9, 11)}
    ivan = make_user("ivan@test.local", plans=("grupni",))
    termin_on(ivan, days[3])
    finish(ivan, termin_on(ivan, days[5], 9))
    termin_on(ivan, days[5], 18)                                         # the same day, owed
    db.mark_session_absent(ivan, termin_on(ivan, days[7]))
    legacy_osvrt(ivan, termin_on(ivan, days[9]), 6, None, "Dobro.")
    termin_on(ivan, days[11], canceled=True)
    ahead = today + timedelta(days=2)
    db.book(ivan, db.add_oneoff_session("Grupni trening", datetime(ahead.year, ahead.month, ahead.day, 18,
                                                                    tzinfo=config.TZ), 60, 8, None))
    want = {days[3].isoformat(): "todo", days[5].isoformat(): "todo", days[7].isoformat(): "absent",
            days[9].isoformat(): "done", ahead.isoformat(): "next"}
    page = client_for("ivan@test.local").get("/karton").text
    assert marks_of(page) == want
    rows = re.findall(r'<div class="log-entry[^"]*"[^>]*data-day="([0-9-]+)"', page)
    assert sorted(rows) == sorted(d.isoformat() for d in (days[3], days[5], days[5], days[7], days[9], days[11]))
    assert "Cijeli mjesec" in page and "trening upisan" in page and "čeka upis" in page
    make_user("trener@test.local", is_trainer=True, plans=())
    assert marks_of(client_for("trener@test.local").get(f"/karton/{ivan}").text) == want
    make_user("ana@test.local", plans=())
    assert 'id="dcal"' not in client_for("ana@test.local").get("/karton").text


def test_the_diary_calendar_in_a_browser(server):
    """At 390px: the calendar opens on this month with the month's rows
    under it, its arrows walk back to the earliest month with a row and no
    further than this month; a tap on a marked day shows its rows alone and
    "Cijeli mjesec" the month again; an address naming a row opens its
    month; nothing wider than the screen, no script error. From 1000px
    the rows stand right of the calendar (the owner, 5.12.2026: "We can put
    the list of training to the right of the calendar"), narrower under it,
    the calendar centred."""
    from playwright.sync_api import sync_playwright

    today = config.today()
    ivan = make_user("ivan@test.local", plans=("grupni",))
    back = (today.replace(day=1) - timedelta(days=40)).replace(day=10)     # two months ago or so
    old = termin_on(ivan, back)
    recent = termin_on(ivan, today - timedelta(days=1) if today.day > 1 else today, 6)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx, pg, errors = _phone(browser, server, "ivan@test.local")
        pg.goto(server + "/karton"); pg.wait_for_load_state("networkidle")
        shown = lambda: pg.evaluate("[...document.querySelectorAll('.log-entry[data-day]')].filter(r => !r.hidden).map(r => r.dataset.day)")
        assert pg.locator("#dcal").is_visible() and pg.evaluate(OVERFLOW) <= 0
        title = pg.locator(".dcal-title").inner_text()
        assert title.endswith(f"{today.year}.") and all(d[:7] == today.isoformat()[:7] for d in shown())
        assert pg.locator('[data-step="1"]').is_disabled()
        while not pg.locator('[data-step="-1"]').is_disabled():
            pg.click('[data-step="-1"]')
        assert shown() == [back.isoformat()]
        pg.click(f'.dcal-grid button[data-day="{back.isoformat()}"]')
        assert shown() == [back.isoformat()] and pg.locator(".dcal-all").is_visible()
        pg.click(".dcal-all [data-all]")
        assert pg.locator(".dcal-all").is_hidden()
        pg.goto(server + "/profil")                                      # a new load, not a jump within the page
        pg.goto(server + f"/karton#s-{old}"); pg.wait_for_load_state("networkidle")
        assert shown() == [back.isoformat()]
        assert pg.evaluate(OVERFLOW) <= 0 and errors == []
        for width, beside in ((1280, True), (800, False)):
            pg.set_viewport_size({"width": width, "height": 900})
            pg.goto(server + "/karton"); pg.wait_for_load_state("networkidle")
            box = lambda sel: pg.locator(sel).bounding_box()                 # noqa: E731
            cal, rows, lay = box("#dcal"), box(".dlay-rows"), box(".dlay")
            if beside:
                assert rows["x"] >= cal["x"] + cal["width"] + 20 and abs(rows["y"] - cal["y"]) <= 1, (cal, rows)
            else:
                assert rows["y"] >= cal["y"] + cal["height"], (cal, rows)
                assert abs((cal["x"] - lay["x"]) - (lay["x"] + lay["width"] - cal["x"] - cal["width"])) <= 1, (cal, lay)
            assert pg.evaluate(OVERFLOW) <= 0, width
        assert errors == []
        browser.close()
    assert recent


def test_staff_walk_the_diary_to_a_termin_ahead_and_open_it(server):
    """7.12.2026, the owner: "The admin can open the training only through
    the karton calendar and change it there." At 390px, touch: staff acting
    as ivan (Kartoni's row: his karton under the strip) find his karton's
    calendar on this month; its arrows walk on to the month of his termin
    the month after next, his latest termin ahead (the arrow stops there),
    the month between saying it holds nothing; that day, marked with the
    dot, is a tap: its row alone, "Pripremi trening" and when the training
    opens for him; tapped, its training's page (the chooser) under the
    strip. Nothing wider than the screen at 390 or 360px, no script error.
    Ivan himself walks to the same month: the day keeps its dot and is no
    tap, and there is no row (his own diary as before)."""
    from playwright.sync_api import sync_playwright

    today = config.today()
    ivan = make_user("ivan@test.local", plans=("grupni",))
    make_user("coach@test.local", is_trainer=True, plans=())
    ahead = (today.replace(day=1) + timedelta(days=62)).replace(day=10)     # the month after next
    sid = termin_on(ivan, ahead, 18)
    termin_on(ivan, today - timedelta(days=1), 10)                          # a row of this month's
    month = _month_label(ahead).capitalize()
    opens = f"{ahead.day}.{ahead.month}. u 14:00."                         # 4 h before 18:00
    shown = "[...document.querySelectorAll('.log-entry[data-day]')].filter(r => !r.hidden).map(r => r.dataset.day)"
    cell = f"""() => {{ const c = [...document.querySelectorAll('.dcal-grid > *')].find(x => x.textContent === '{ahead.day}');
                        return c ? [c.tagName, c.className] : null; }}"""

    def walk(pg) -> None:
        nxt = pg.locator('#dcal [data-step="1"]')
        for _ in range(3):
            if pg.locator(".dcal-title").inner_text() == month or nxt.is_disabled():
                break
            nxt.tap()

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx, pg, errors = _phone(browser, server, "coach@test.local")
        pg.goto(server + "/kartoni"); pg.wait_for_load_state("networkidle")
        with pg.expect_navigation():
            pg.locator(".kao-row", has_text="ivan@test.local").locator("button").tap()
        pg.wait_for_load_state("networkidle")
        assert pg.url == server + "/karton" and pg.is_visible("div.kao-bar"), pg.url
        assert pg.locator(".dcal-title").inner_text().endswith(f"{today.year}.") and pg.locator('[data-step="1"]').is_enabled()
        pg.locator('#dcal [data-step="1"]').tap()                            # the month between: nothing
        assert pg.evaluate(shown) == [] and pg.locator(".dcal-none").is_visible()
        walk(pg)
        assert pg.locator(".dcal-title").inner_text() == month and pg.locator('[data-step="1"]').is_disabled()
        assert pg.evaluate(cell) == ["BUTTON", "dcal-day dc-next"]
        day = pg.locator(f'.dcal-grid button[data-day="{ahead.isoformat()}"]')
        assert day.get_attribute("aria-label").startswith(f"{ahead.day}. {month}")
        day.tap()
        row = pg.locator(f"#s-{sid}")
        assert pg.evaluate(shown) == [ahead.isoformat()] and row.is_visible() and pg.locator(".dcal-all").is_visible()
        assert row.locator(".le-actions .act").inner_text() == "Pripremi trening"
        assert row.locator(".le-state").inner_text().startswith("Članu se otvara u ") and opens in row.locator(".le-state").inner_text()
        for width, height in ((390, 844), (360, 780)):
            pg.set_viewport_size({"width": width, "height": height})
            assert pg.evaluate(OVERFLOW) <= 0, width
        pg.set_viewport_size({"width": 390, "height": 844})
        with pg.expect_navigation():
            row.locator(".le-actions .act").tap()
        pg.wait_for_load_state("networkidle")
        made = [t for t in db.gym_trainings(ivan) if t.session_id == sid]
        assert len(made) == 1 and pg.url == f"{server}/dvoranski/trening/{made[0].id}", pg.url
        assert pg.is_visible(".gt-chooser") and pg.is_visible("div.kao-bar") and pg.evaluate(OVERFLOW) <= 0
        assert errors == []
        ctx.close()
        ctx, pg, errors = _phone(browser, server, "ivan@test.local")         # the member: as before
        pg.goto(server + "/karton"); pg.wait_for_load_state("networkidle")
        walk(pg)
        assert pg.locator(".dcal-title").inner_text() == month and pg.evaluate(cell) == ["SPAN", "dcal-day dc-next"]
        assert pg.evaluate(shown) == [] and not pg.locator(f"#s-{sid}").count() and errors == []
        browser.close()


def test_a_finished_termin_is_owed_its_training():
    """A booked termin that ended, inside its training's window, is owed
    (db.pending_feedback): its diary row says "Trening još nije upisan."
    with "Upiši trening" (→ /dvoranski/termin/<id> since 27.11.2026, which makes the
    training and opens it) and "Nisam bio/la"; no osvrt form of its own any
    more ("Ispuni osvrt" went with the plain form). Its training's osvrt
    saved, it is owed no more and its row is the training's."""
    ivan = make_user("ivan@test.local")
    sid = attended_session(ivan)
    ci = client_for("ivan@test.local")
    assert [s.id for s in db.pending_feedback(ivan)] == [sid]
    row = bare(ci.get("/karton").text).split(f'id="s-{sid}"')[1].split('<div class="log-entry')[0]
    assert f'<a class="act" href="/dvoranski/termin/{sid}">Upiši trening</a>' in row
    assert f'action="/karton/absent/{sid}"' in row and '<div class="hint le-state">Trening još nije upisan.</div>' in row
    assert "/karton/feedback/" not in row and "Ispuni osvrt" not in row and 'class="le-edit"' not in row
    r = ci.get(f"/dvoranski/termin/{sid}", follow_redirects=False)
    [t] = db.gym_trainings(ivan)
    assert location(r) == f"/dvoranski/trening/{t.id}" and t.session_id == sid
    assert [s.id for s in db.pending_feedback(ivan)] == [sid]               # opened, not finished: still owed
    finish(ivan, sid)
    assert db.pending_feedback(ivan) == []
    page = ci.get("/karton").text
    assert f'id="gt-{t.id}"' in page and f'id="s-{sid}"' not in page


def test_login_prompts_for_an_owed_training_once():
    """The login's prompt (base.html's #fbPrompt) asks once, on the page
    the login lands on, names the termin, and its way leads to the
    termin's training (26.11.2026; since 27.11.2026 /dvoranski/termin/<id>, where
    "Završi trening" is the osvrt); nothing owed, the next login says
    nothing."""
    ivan = make_user("ivan@test.local")
    sid = attended_session(ivan)
    ci = client_for("ivan@test.local")           # logging in arms the prompt

    first = ci.get("/").text
    assert 'id="fbPrompt"' in first              # asked on the page the login landed on
    assert "Grupni trening" in first             # and it names the termin
    assert f'href="/dvoranski/termin/{sid}" autofocus' in first and "/karton#osvrti" not in first
    assert 'id="fbPrompt"' not in ci.get("/").text   # exactly once per login

    finish(ivan, sid)                            # nothing owed -> the next login says nothing
    assert 'id="fbPrompt"' not in client_for("ivan@test.local").get("/").text


def test_login_straight_to_karton_skips_the_prompt():
    ivan = make_user("ivan@test.local")
    attended_session(ivan)
    c = TestClient(app)
    r = c.post("/login", data={"email": "ivan@test.local", "password": "lozinka123",
                               "next": "/karton"}, follow_redirects=False)
    assert r.headers["location"] == "/karton"

    page = c.get("/karton").text
    assert 'id="fbPrompt"' not in page           # the row is already on screen
    assert "Trening još nije upisan." in page
    assert 'id="fbPrompt"' not in c.get("/").text    # and it doesn't ambush the next page


def test_only_a_finished_booked_live_termin_is_owed():
    """Not owed: a termin still running (started 10 minutes ago, an hour
    long), another member's, one the trainer canceled; owed: his own that
    ended."""
    ivan = make_user("ivan@test.local")
    ana = make_user("ana@test.local")
    running = attended_session(ivan, hours_ago=10 / 60)
    theirs = attended_session(ana)
    canceled = attended_session(ivan)
    db.set_session_canceled(canceled, True)
    assert db.pending_feedback(ivan) == [] and [s.id for s in db.pending_feedback(ana)] == [theirs]
    assert running not in {s.id for s in db.pending_feedback(ivan)}


def test_an_old_osvrt_is_editable_by_its_author_only():
    """An osvrt the plain form wrote (none is made since 26.11.2026) reads
    in the diary and carries its own editor: napor, osjećaj, komentar; the
    termin and its date stay put. Somebody else's, and nonsense values, are
    refused."""
    ivan = make_user("ivan@test.local")
    make_user("ana@test.local")
    sid = attended_session(ivan, hours_ago=30)
    log_id = legacy_osvrt(ivan, sid, 7, "dobro", "Prvi zapis")
    entry = db.training_logs(ivan)[0]
    ci = client_for("ivan@test.local")

    page = ci.get("/karton").text
    assert "Prvi zapis" in page and f'id="log-{log_id}"' in page and f"/karton/log/{log_id}/edit" in page

    r = ci.post(f"/karton/log/{log_id}/edit", data={"effort": "4", "feeling": "", "note": "Ipak lakše"},
                follow_redirects=False)
    assert location(r) == f"/karton?ok=Osvrt je spremljen.#log-{log_id}"
    edited = db.training_logs(ivan)[0]
    assert (edited.effort, edited.feeling, edited.note) == (4, None, "Ipak lakše")
    assert edited.session_id == sid and edited.date == entry.date   # facts stay put

    ca = client_for("ana@test.local")
    ca.post(f"/karton/log/{log_id}/edit", data={"effort": "9", "note": "tuđe"}, follow_redirects=False)
    r = ci.post(f"/karton/log/{log_id}/edit", data={"effort": "44"}, follow_redirects=False)
    assert "error" in r.headers["location"]
    still = db.training_logs(ivan)[0]
    assert (still.effort, still.note) == (4, "Ipak lakše")


def test_absence_is_logged_without_touching_the_shared_termin():
    ivan = make_user("ivan@test.local")
    ana = make_user("ana@test.local")
    sid = attended_session(ivan)
    with db.session_scope() as s:                     # ana was in the same termin
        s.add(Booking(user_id=ana, session_id=sid))
    ci = client_for("ivan@test.local")

    # every past termin is in the dnevnik, its training written or not
    page = ci.get("/karton").text
    assert f'action="/karton/absent/{sid}"' in page

    r = ci.post(f"/karton/absent/{sid}", follow_redirects=False)
    assert "ok=" in r.headers["location"]
    entry = db.training_logs(ivan)[0]
    assert entry.absent and entry.session_id == sid
    assert entry.effort is None and entry.feeling is None
    assert db.pending_feedback(ivan) == []            # it stops asking

    with db.session_scope() as s:                     # the termin itself is untouched
        assert not s.get(db.TrainingSession, sid).canceled
    assert [x.id for x in db.pending_feedback(ana)] == [sid]   # ana is still asked

    r = ci.post(f"/karton/absent/{sid}", follow_redirects=False)   # one row per termin
    assert "error" in r.headers["location"]
    # an absence has nothing to edit — undo it by deleting, then the training is owed again
    assert not db.update_training_log(entry.id, ivan, 5, None, "ipak sam bio")
    ci.post(f"/karton/log/{entry.id}/delete", follow_redirects=False)
    assert [x.id for x in db.pending_feedback(ivan)] == [sid]


def test_an_old_osvrt_is_deleted_own_only():
    ivan = make_user("ivan@test.local")
    make_user("ana@test.local")
    sid = attended_session(ivan)
    log_id = legacy_osvrt(ivan, sid, 6, None, "")
    assert db.pending_feedback(ivan) == []

    ca = client_for("ana@test.local")
    assert ca.post(f"/karton/log/{log_id}/delete").status_code == 404
    assert len(db.training_logs(ivan)) == 1

    r = client_for("ivan@test.local").post(f"/karton/log/{log_id}/delete", follow_redirects=False)
    assert r.status_code == 303
    assert db.training_logs(ivan) == []
    assert [s.id for s in db.pending_feedback(ivan)] == [sid]   # owed again: its window is open


# ---------- the plain form's rows, read only (23.11.2026; its form gone 26.11.2026) ----------

def library(*rows) -> dict[str, int]:
    """Exercises made in the library, each a name or (name, tags): name -> id."""
    out = {}
    for row in rows:
        name, tags = (row, "") if isinstance(row, str) else row
        out[name] = db.create_exercise(name, tags=tags)
    return out


def logged(exercise_id: int, name: str, *sets: tuple) -> dict:
    """An exercise log's entry as the plain form stored it: sets (reps, kg)."""
    return {"exercise_id": exercise_id, "name": name, "sets": [{"reps": r, "kg": float(k)} for r, k in sets],
            "at": datetime.now(config.TZ).isoformat(timespec="seconds")}


def entry(page: str, log_id: int) -> str:
    """A diary row of the page, a training's (log-<id>), to the next row."""
    return page.split(f'id="log-{log_id}"')[1].split('<div class="log-entry')[0]


def read_part(row: str) -> str:
    """A row's reading half (its edit form cut off)."""
    return row.split('<form class="le-edit"')[0]


def sets_lines(chunk: str) -> list[str]:
    """The "Serije" lines of a piece of a page: "Potisak s klupe: 6 × 90 kg · …"."""
    return [unescape(re.sub(r"<[^>]+>", "", li)) for li in re.findall(r"<li><strong>.*?</li>", chunk, re.S)]


def stored(user_id: int) -> list[tuple]:
    """A client's training logs: (session, date, effort, feeling, note, [(exercise, name, sets)])."""
    return [(x.session_id, x.date, x.effort, x.feeling, x.note,
             [(e["exercise_id"], e["name"], e["sets"]) for e in x.set_items]) for x in db.training_logs(user_id)]


def test_an_old_row_lists_its_exercises_and_edits_without_them():
    """A row of the plain form with its exercises (the rows on prod): its
    diary row says "2 vježbe" under the comment and folds their sets under
    "Serije", for the client and the trainer; a training outside a termin's
    its kicker over it. Its edit form is napor, osjećaj and komentar (a
    training outside a termin's its date too): no exercise block, no
    library on the page; saving changes those and keeps its exercises. A
    date refused stores nothing."""
    ivan = make_user("ivan@test.local")
    make_user("trener@test.local", is_trainer=True)
    ex = library("Potisak s klupe", "Zgibovi")
    bench, pull = ex["Potisak s klupe"], ex["Zgibovi"]
    sid = attended_session(ivan, hours_ago=50)
    osvrt = legacy_osvrt(ivan, sid, 7, "dobro", "Dobar dan.",
                         sets=[logged(bench, "Potisak s klupe", (6, 90), (5, 92.5)), logged(pull, "Zgibovi", (9, 0))])
    outside = legacy_training(ivan, date(2020, 1, 1), 6, "Sam u teretani.", "dobro",
                              sets=[logged(bench, "Potisak s klupe", (8, 80))])
    ci = client_for("ivan@test.local")
    for page in (ci.get("/karton").text, client_for("trener@test.local").get(f"/karton/{ivan}").text):
        row = bare(read_part(entry(page, osvrt)))
        assert "<p>Dobar dan.</p>" in row and '<div class="hint le-sub le-ex">2 vježbe</div>' in row
        assert sets_lines(row) == ["Potisak s klupe: 6 × 90 kg · 5 × 92,5 kg", "Zgibovi: 9"]
        row = bare(read_part(entry(page, outside)))
        assert row.index('<div class="le-kicker">Trening</div>') < row.index('<span class="when">')
        assert '<span class="when">sri 1.1.2020.</span>' in row and sets_lines(row) == ["Potisak s klupe: 8 × 80 kg"]
    page = ci.get("/karton").text
    for log_id in (osvrt, outside):
        form = entry(page, log_id).split('<form class="le-edit"')[1].split("</form>")[0]
        assert not re.search(r'name="(ex|reps|kg|log)_?', form) and "<fieldset" not in form
    assert 'id="library-json"' not in page and '<template id="ex-block">' not in page
    assert '<input id="ed-day-' in entry(page, outside) and 'name="day"' not in entry(page, osvrt)

    r = ci.post(f"/karton/log/{osvrt}/edit", data={"effort": "8", "note": "Drugi.", "day": "2024-01-01",
                                                   "ex_0": str(pull), "reps_0_1": "1", "kg_0_1": "200", "log": "1"},
                follow_redirects=False)
    assert location(r) == f"/karton?ok=Osvrt je spremljen.#log-{osvrt}"
    assert [x[2:5] + (x[5],) for x in stored(ivan) if x[0] == sid] == [
        (8, None, "Drugi.", [(bench, "Potisak s klupe", [{"reps": 6, "kg": 90.0}, {"reps": 5, "kg": 92.5}]),
                             (pull, "Zgibovi", [{"reps": 9, "kg": 0.0}])])]
    r = ci.post(f"/karton/log/{outside}/edit", data={"effort": "5", "day": "2030-01-01"}, follow_redirects=False)
    assert location(r) == "/karton?error=Neispravan datum." and db.training_logs(ivan)[-1].date == date(2020, 1, 1)
    earlier = config.today() - timedelta(days=22)
    ci.post(f"/karton/log/{outside}/edit", data={"effort": "5", "day": earlier.isoformat(), "note": "Pomaknut."})
    moved = next(x for x in db.training_logs(ivan) if x.id == outside)
    assert (moved.date, moved.effort, moved.note, moved.lines()) == (earlier, 5, "Pomaknut.",
                                                                     [("Potisak s klupe", ["8 × 80 kg"])])
    assert "/karton/feedback/" not in page                                  # no route writes a new osvrt row
    assert ci.post(f"/karton/feedback/{sid}", data={"effort": "7"}).status_code in (404, 405)


def test_the_karton_keeps_a_training_outside_a_termin_and_makes_none():
    """The karton keeps the record, the tab the forms (27.11.2026, build 2
    of the dvoranski treninzi; the owner: "Maybe it would make sense for the
    user to only input in the 'Dvoranski treninzi' tab but Amir and I can
    always check the user's Karton?"). "+ Dodaj trening izvan termina" and
    its form, a member's own karton's and a staff member's own since
    26.11.2026, are gone, and POST /karton/trening with them (405, nothing
    made: the tab's POST /dvoranski/trening makes one, tests/test_dvoranski.py).
    One made there is a row of the diary of its own ("Trening izvan
    termina", its date, "Otvori trening" → its page), a member's and a staff
    member's alike, and the trainer's view reads it with no button."""
    ivan = make_user("ivan@test.local", plans=("grupni",))
    trener = make_user("trener@test.local", is_trainer=True, plans=())
    ci, ct = client_for("ivan@test.local"), client_for("trener@test.local")
    for c in (ci, ct):
        page = bare(c.get("/karton").text).split("<main", 1)[1]               # the page, not its style's notes
        for gone in ('id="trening-novi"', 'class="log-new"', "+ Dodaj trening izvan termina", 'action="/karton/trening"',
                     'id="nt-day"'):
            assert gone not in page, gone
    r = ci.post("/karton/trening", data={"day": config.today().isoformat()}, follow_redirects=False)
    assert r.status_code == 405 and db.gym_trainings(ivan) == []
    r = ci.post("/dvoranski/trening", data={"day": "2020-01-01"}, follow_redirects=False)
    [t] = db.gym_trainings(ivan)
    assert location(r) == f"/dvoranski/trening/{t.id}"
    assert (t.session_id, t.title, t.starts_at, t.held_on) == (None, "", None, date(2020, 1, 1))
    db.add_gym_block(t.id, ivan, "stanica")
    db.set_gym_station(db.gym_training(t.id, ivan).blocks[0].id, ivan, db.create_exercise("Plank"), 2, seconds=30)
    row = bare(ci.get("/karton").text).split(f'id="gt-{t.id}"')[1].split('<div class="log-entry')[0]
    assert '<div class="le-kicker">Trening</div>' in row and '<span class="when">sri 1.1.2020.</span>' in row
    assert f'<a class="act" href="/dvoranski/trening/{t.id}">Otvori trening</a>' in row
    view = bare(ct.get(f"/karton/{ivan}").text).split(f'id="gt-{t.id}"')[1].split('<div class="log-entry')[0]
    assert '<div class="le-kicker">Trening</div>' in view and "/dvoranski/" not in view
    r = ct.post("/dvoranski/trening", data={"day": config.today().isoformat()}, follow_redirects=False)
    [mine] = db.gym_trainings(trener)
    assert location(r) == f"/dvoranski/trening/{mine.id}" and ct.get(location(r)).status_code == 200


# ---------- the estimated maxes (23.11.2026) ----------

def test_epley_and_the_half_kilo():
    """Epley's formula, kg × (1 + reps / 30), worked exactly: 90 × 6 = 108;
    a single is its weight, 100 × 1 = 100 (the formula is for two reps or
    more). The value shown is to the nearest 0.5 kg, a quarter rounded up:
    40 × 8 = 50,67 → 50,5; 22,5 × 9 = 29,25 → 29,5; 20 × 10 = 26,67 → 26,5;
    10 × 10 = 13,33 → 13,5."""
    for kg, reps, exact, shown in ((90, 6, 108, 108.0), (100, 1, 100, 100.0), (40, 8, 50.666, 50.5),
                                   (22.5, 9, 29.25, 29.5), (20, 10, 26.666, 26.5), (10, 10, 13.333, 13.5),
                                   (40, 12, 56, 56.0), (100, 2, 106.666, 106.5)):
        assert abs(float(db.epley(kg, reps)) - exact) < 0.001, (kg, reps)
        assert db._to_half(db.epley(kg, reps)) == shown, (kg, reps)


def online_pass(uid: int, exercises: dict[str, int], days_ago: int) -> int:
    """A finished online pass of uid's, `days_ago` days back: its day holds
    Goblet čučanj (swapped for Prednji čučanj, one of its swaps: 8 × 30 kg
    saved under the swap), Čučanj (15 reps, no weight) and Plank (60 s).
    Its id."""
    pid = db.create_program("Online", None, "pocetna", "cijelo")
    did = db.add_day(pid)
    goblet, squat, plank = (db.add_day_item(did, exercises[n], "trening") for n in ("Goblet čučanj", "Čučanj", "Plank"))
    db.update_exercise(exercises["Goblet čučanj"], "Goblet čučanj", "", "", "", {exercises["Prednji čučanj"]})
    log = db.start_pass(uid, db.get_program(pid), db.get_day(did))
    db.swap_exercise(log.id, uid, db.get_day_item(goblet), exercises["Prednji čučanj"])
    db.save_sets(log.id, uid, db.get_day_item(goblet), [{"reps": 8, "kg": 30.0}], db.exercise(exercises["Prednji čučanj"]))
    db.save_sets(log.id, uid, db.get_day_item(squat), [{"reps": 15, "kg": 0.0}], db.exercise(exercises["Čučanj"]))
    db.save_sets(log.id, uid, db.get_day_item(plank), [{"seconds": 60}], db.exercise(exercises["Plank"]))
    db.finish_pass(log.id, uid, 6, None, "")
    with db.engine.begin() as conn:
        conn.execute(sa_text("UPDATE workout_logs SET started_at = started_at - make_interval(days => :d), "
                             "finished_at = finished_at - make_interval(days => :d) WHERE id = :i"),
                     {"d": days_ago, "i": log.id})
    return log.id


def test_estimated_maxes_best_set_per_exercise_gym_and_online():
    """db.estimated_maxes over a client's gym logs and finished online
    passes, set by set: the best one-rep max per exercise (Epley; a single
    its weight), on a tie the later day; a weight with more than 12 reps is
    not counted (Potisak's 80 × 15 would be 120), nor a timed set (Plank),
    nor a pass in progress (Potisak's 200 × 5), nor another client's sets;
    an exercise with only such sets has no max (Veslanje). A set with no
    weight is a bodyweight record, the most reps (Zgibovi: 11), kept only
    for an exercise with no one-rep max (Sklek's 10 × 10 kg beats its 20
    bodyweight reps). An online entry counts under the exercise done: the
    swapped one (Prednji čučanj), never the planned one (Goblet čučanj keeps
    its gym max). Named as the library names the exercise now (renamed:
    the new name), or, deleted, as it was logged; in the alphabet's order
    (Čučanj between Biceps and Dizanje, not after Zgibovi)."""
    ivan = make_user("ivan@test.local")
    ana = make_user("ana@test.local")
    ex = library("Potisak s klupe", "Rameni potisak", "Zgibovi", "Sklek", "Veslanje", "Goblet čučanj", "Prednji čučanj",
                 "Plank", "Biceps pregib", "Čučanj", "Dizanje na prste", "Mrtvo dizanje")
    assert db.estimated_maxes(ivan) == []
    today = config.today()
    legacy_training(ivan, today - timedelta(days=10), 6, "", sets=[
        logged(ex["Potisak s klupe"], "Potisak s klupe", (6, 90), (1, 100), (15, 80)),
        logged(ex["Rameni potisak"], "Rameni potisak", (8, 40)),
        logged(ex["Zgibovi"], "Zgibovi", (9, 0)),
        logged(ex["Sklek"], "Sklek", (20, 0)),
        logged(ex["Veslanje"], "Veslanje", (15, 30)),
        logged(ex["Goblet čučanj"], "Goblet čučanj", (10, 20)),
        logged(ex["Mrtvo dizanje"], "Mrtvo dizanje", (1, 100), (0, 120))])
    sid = attended_session(ivan, hours_ago=3 * 24)
    legacy_osvrt(ivan, sid, 7, None, "", sets=[
        logged(ex["Rameni potisak"], "Rameni potisak", (8, 40)),                       # a tie: the later day wins
        logged(ex["Zgibovi"], "Zgibovi", (7, 0), (11, 0)),
        logged(ex["Sklek"], "Sklek", (10, 10)),
        logged(ex["Biceps pregib"], "Biceps pregib", (9, 22.5)),
        logged(ex["Dizanje na prste"], "Dizanje na prste", (12, 40))])
    termin_day = db.training_logs(ivan)[0].date
    pass_id = online_pass(ivan, ex, days_ago=5)
    pass_day = db.get_pass(pass_id, ivan).date
    pid = db.create_program("Snaga", None, "pocetna", "cijelo")                         # a pass in progress: not counted
    did = db.add_day(pid)
    it = db.add_day_item(did, ex["Potisak s klupe"], "trening")
    open_one = db.start_pass(ivan, db.get_program(pid), db.get_day(did))
    db.save_sets(open_one.id, ivan, db.get_day_item(it), [{"reps": 5, "kg": 200.0}], db.exercise(ex["Potisak s klupe"]))
    legacy_training(ana, today, 9, "", sets=[logged(ex["Potisak s klupe"], "Potisak s klupe", (5, 150))])
    db.update_exercise(ex["Rameni potisak"], "Rameni potisak s bučicama", "", "", "")
    db.delete_exercise(ex["Biceps pregib"])

    got = [(m.name, m.kind, m.value, m.reps, m.kg, m.on, m.source) for m in db.estimated_maxes(ivan)]
    assert got == [
        ("Biceps pregib", "1rm", 29.5, 9, 22.5, termin_day, "gym"),
        ("Čučanj", "reps", 15, 15, 0.0, pass_day, "online"),
        ("Dizanje na prste", "1rm", 56.0, 12, 40.0, termin_day, "gym"),
        ("Goblet čučanj", "1rm", 26.5, 10, 20.0, today - timedelta(days=10), "gym"),
        ("Mrtvo dizanje", "1rm", 100.0, 1, 100.0, today - timedelta(days=10), "gym"),
        ("Potisak s klupe", "1rm", 108.0, 6, 90.0, today - timedelta(days=10), "gym"),
        ("Prednji čučanj", "1rm", 38.0, 8, 30.0, pass_day, "online"),
        ("Rameni potisak s bučicama", "1rm", 50.5, 8, 40.0, termin_day, "gym"),
        ("Sklek", "1rm", 13.5, 10, 10.0, termin_day, "gym"),
        ("Zgibovi", "reps", 11, 11, 0.0, termin_day, "gym")]
    words = {m.name: (m.value_text, m.set_text, m.source_text) for m in db.estimated_maxes(ivan)}
    assert words["Potisak s klupe"] == ("108 kg", "90 kg × 6", "dvorana")
    assert words["Rameni potisak s bučicama"] == ("50,5 kg", "40 kg × 8", "dvorana")
    assert words["Biceps pregib"] == ("29,5 kg", "22,5 kg × 9", "dvorana")
    assert words["Zgibovi"] == ("11 reps", "11 reps", "dvorana")       # "reps" since 6.12.2026 (the owner)
    assert words["Čučanj"] == ("15 reps", "15 reps", "online")
    assert db._reps_text(1) == "1 rep" and db._reps_text(21) == "21 reps"
    assert [m.name for m in db.estimated_maxes(ana)] == ["Potisak s klupe"]


def test_the_maxes_never_count_a_set_that_holds_seconds():
    """Since 24.11.2026 an online exercise may ask for reps and seconds
    (the plank's "3 × 5 × 30 s"), its sets saved {"reps": 5, "seconds":
    30}: such a set is no bodyweight record of 5 reps (nor of 8), as a
    timed {"seconds": 60} never was; another exercise's reps with no weight
    in the same pass still are. The karton's table says only that."""
    ivan = make_user("ivan@test.local")
    ex = library("Bočni plank", "Sklek")
    pid = db.create_program("Online", None, "pocetna", "cijelo")
    did = db.add_day(pid)
    plank, push = (db.add_day_item(did, ex[n], "trening") for n in ("Bočni plank", "Sklek"))
    db.update_day_item(plank, "trening", 3, 5, 30, None, None, "")
    log = db.start_pass(ivan, db.get_program(pid), db.get_day(did))
    db.save_sets(log.id, ivan, db.get_day_item(plank), [{"reps": 5, "seconds": 30}, {"reps": 8, "seconds": 20}],
                 db.exercise(ex["Bočni plank"]))
    db.save_sets(log.id, ivan, db.get_day_item(push), [{"reps": 12, "kg": 0.0}], db.exercise(ex["Sklek"]))
    db.finish_pass(log.id, ivan, 6, None, "")
    assert [(m.name, m.kind, m.value) for m in db.estimated_maxes(ivan)] == [("Sklek", "reps", 12)]
    page = client_for("ivan@test.local").get("/karton").text
    assert maxes_rows(page) == [("Sklek", "12 reps", f"{config.today().strftime('%-d.%-m.%Y.')} online")]


def maxes_section(page: str) -> str:
    return page.split('<section class="card maxes" aria-labelledby="maxes-h">')[1].split("</section>")[0]


def maxes_rows(page: str) -> list[tuple[str, str, str]]:
    """The maxes table's rows as a reader reads them: (Vježba, Procjena, Iz)
    (since 25.11.2026 each name a link to its history, read through)."""
    rows = re.findall(r'<tr role="row">\s*<th scope="row" role="rowheader">(.*?)</th>\s*<td class="mx-val" role="cell">([^<]*)</td>'
                      r'\s*<td role="cell">(.*?)</td>\s*</tr>',
                      maxes_section(page), re.S)
    return [(unescape(re.sub(r"<[^>]+>", "", a)), unescape(b), unescape(re.sub(r"<[^>]+>", "", c))) for a, b, c in rows]


def test_the_karton_shows_the_maxes_to_the_client_and_the_trainer():
    """"Procijenjeni maksimumi", a card between the upitnik block and the
    diary, for the client and the trainer alike: Vježba · Procjena · Iz
    ("90 kg × 6 12.11.2026."; a bodyweight row's reps are its estimate, its
    Iz the date alone, "12.11.2026."). Since 6.12.2026 (the owner: "lets not
    use the dot in between 45kg x 6 and 4.12.2026. … and remove the
    "dvorana" explanation below the date") no dot between the set and the
    date, and the source said only for an online pass. Since 7.12.2026
    each element says its role (in a narrow card the designer's layer lays
    a row out as a grid, which takes a table's own meaning from some screen
    readers).
    With no set logged: "Još nema upisanih vježbi." (the client's and the
    trainer's; since 6.12.2026, the owner: "remove this text and just put
    "jos nema upisanih vjezbi"": the formula's line under the heading went,
    and the empty line's "Još nema serija — upiši vježbe u svoj trening."
    with it)."""
    ivan = make_user("ivan@test.local")
    make_user("trener@test.local", is_trainer=True)
    ex = library("Potisak s klupe", "Zgibovi")
    ci, ct = client_for("ivan@test.local"), client_for("trener@test.local")
    for page in (ci.get("/karton").text, ct.get(f"/karton/{ivan}").text):
        section, empty = bare(maxes_section(page)), "Još nema upisanih vježbi."
        assert '<h2 id="maxes-h">Procijenjeni maksimumi</h2>' in section and "mx-hint" not in section
        assert "Epley" not in section and "serija" not in section
        assert f'<p class="mx-empty">{empty}</p>' in section and "<table" not in section
        assert page.index('<section class="upitnik') < page.index('class="card maxes"') < page.index('<h2 id="osvrti">')
    day = date(2026, 11, 12)
    legacy_training(ivan, day, 7, "", sets=[logged(ex["Zgibovi"], "Zgibovi", (9, 0)),
                                                logged(ex["Potisak s klupe"], "Potisak s klupe", (6, 90), (8, 80))])
    expected = [("Potisak s klupe", "108 kg", "90 kg × 6 12.11.2026."),
                ("Zgibovi", "9 reps", "12.11.2026.")]
    for page in (ci.get("/karton").text, ct.get(f"/karton/{ivan}").text):
        assert maxes_rows(page) == expected
        section = bare(maxes_section(page))
        assert '<span class="mx-set">90 kg × 6</span> <span class="nw">12.11.2026.</span></td>' in section
        assert " · " not in section and "dvorana" not in section and "mx-src" not in section
        assert ('<thead role="rowgroup"><tr role="row"><th scope="col" role="columnheader">Vježba</th>'
                '<th scope="col" role="columnheader">Procjena</th><th scope="col" role="columnheader">Iz</th></tr></thead>'
                in section and "mx-empty" not in section)


# ---------- the karton, part 2: height, weight, limitations, photos (23.11.2026) ----------

def short(d: date) -> str:
    """A day as the head line says it: "12.11.", "12.11.2025." in another year."""
    return f"{d.day}.{d.month}." + (f"{d.year}." if d.year != config.today().year else "")


def full(d: date) -> str:
    """A day as the weight card says it: "12.11.2026."."""
    return d.strftime("%-d.%-m.%Y.")


def age_of(born: date) -> int:
    today = config.today()
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def text_of(chunk: str) -> str:
    """A piece of a page as a reader reads it: tags gone, spaces collapsed."""
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", chunk)).split())


def head_line(page: str) -> str:
    """The line under the karton's h1, as read; "" when there is none (a
    member's head with no body rows: the lead went 6.12.2026)."""
    after = page.split("</h1>")[1]
    return text_of(after.split("</p>")[0]) if after.lstrip().startswith('<p class="hint">') else ""


def card(page: str, cls: str) -> str:
    """One of part 2's cards, its texts' spans unwrapped (bare): "card masa"
    (the rail's, "masa", until 25.11.2026), "card limits", "card photos"."""
    return bare(page.split(f'<section class="{cls}"')[1].split("</section>")[0])


def weight_list(chunk: str) -> list[str]:
    """The weight rows of a piece of a page: "12.11.2026. · 82,5 kg"."""
    return [unescape(x) for x in re.findall(r"<li><span>([^<]*)</span>", chunk)]


def picture(w: int, h: int, fmt: str = "JPEG", orientation: int | None = None, mode: str = "RGB") -> bytes:
    """A real image, made here (Pillow has to open what is posted): a JPEG
    carries EXIF, a camera's make and, when given, the orientation a phone
    stores instead of turning the pixels (test_copy's)."""
    im, buf, extra = Image.new(mode, (w, h), (180, 60, 40, 128)[:len(mode)]), io.BytesIO(), {}
    if fmt == "JPEG":
        exif = Image.Exif()
        exif[0x010F] = "QMT testna kamera"                                 # Make
        if orientation:
            exif[0x0112] = orientation                                      # Orientation
        extra["exif"] = exif.tobytes()
    im.save(buf, fmt, **extra)
    return buf.getvalue()


def stored_files() -> list[str]:
    return sorted(p.name for p in config.MEDIA_DIR.iterdir()) if config.MEDIA_DIR.exists() else []


def test_the_height_is_the_kartons_and_heads_it():
    """The height on the karton's "Tjelesna kompozicija" since 26.11.2026
    (the owner's note: "visinu maknut iz profila u karton"; a /profil field
    from 23.11.2026), since 6.12.2026 a field of the card's one form (the
    owner: "height should be input on the press of the same button as
    weight"; its own toggle and POST /karton/visina until then): "Visina
    (cm)" first, filled with the stored height (whole centimetres, 100–250,
    a number input), the focus on Kilogrami, → POST /karton/masa. The height
    alone is saved ("Visina je spremljena.", back at #masa, no entry made);
    99, 251, "178,5", "178.5", "abc" and "-178" refused ("Neispravna
    visina."), nothing changed, not the mass beside it either; the field as
    stored and nothing else is nothing new ("Upiši masu ili dodaj
    dokument."); a form without the field (an old page) keeps it; emptied
    with a mass, it is cleared and the mass saved ("Visina i masa su
    spremljene."). The card shows it as big as the mass (the owner: "why is
    the height number so small"), under its label ("Još nije upisana." with
    none), the trainer's card too, no form. The head says it on a row of
    its own, the number bold (the owner: "bold the numbers here and put
    them in separate rows"): the member's under the lead, the trainer's
    under the email and the age; with no height neither has it. /profil has
    no height any more: its field is gone, and a save that still posts one
    (an old page) keeps the stored height as it is, as does every profile
    save. The trainer's own karton has his own field; a guest goes to log
    in."""
    ivan = make_user("ivan@test.local")
    trener = make_user("trener@test.local", is_trainer=True)
    ci, ct = client_for("ivan@test.local"), client_for("trener@test.local")
    today = config.today()

    def send(client=ci, **data):
        return client.post("/karton/masa", data={"kg": "", "day": today.isoformat(), "visina_polje": "1", **data},
                           follow_redirects=False)

    profil = ci.get("/profil").text
    assert 'name="height"' not in profil and "p-height" not in profil and "Visina" not in profil
    page = ci.get("/karton").text
    masa = card(page, "card masa")
    assert '<dt>Visina</dt>\n      <dd class="kc-empty">Još nije upisana.</dd>' in masa
    form = masa.split('<form class="le-edit" method="post" action="/karton/masa"')[1].split("</form>")[0]
    assert re.search(r'<label for="ms-height">Visina \(cm\)</label>\s*<input id="ms-height" type="number" name="visina" '
                     r'value=""\s+min="100" max="250" step="1" inputmode="numeric">', form)
    assert form.index('id="ms-height"') < form.index('id="ms-kg"') < form.index('id="ms-day"')
    assert 'inputmode="decimal" data-focus>' in form                                  # the focus on Kilogrami
    assert '<input type="hidden" name="visina_polje" value="1">' in form               # the field is on the page
    assert "qmtToggleForm('visina')" not in page and "/karton/visina" not in page and 'id="visina"' not in page
    r = send(visina=" 178 ")
    assert location(r) == "/karton?ok=Visina je spremljena.#masa" and db.get_user(ivan).height_cm == 178
    assert db.weights(ivan) == []                                                     # the height alone: no entry
    for bad in ("99", "251", "178,5", "178.5", "abc", "-178"):
        r = send(visina=bad, kg="80")
        assert location(r) == "/karton?error=Neispravna visina.#masa" and db.get_user(ivan).height_cm == 178, bad
    assert db.weights(ivan) == []                                                     # nor the mass beside it
    assert location(send(visina="178")) == "/karton?error=Upiši masu ili dodaj dokument.#masa"   # nothing new
    with pytest.raises(ValueError, match="Neispravna visina."):
        db.set_height(ivan, 300)
    page, seen = ci.get("/karton").text, ct.get(f"/karton/{ivan}").text
    assert head_line(page) == "Visina 178 cm" and "jednom mjestu" not in page             # no lead (6.12.2026)
    assert '<span class="k-body"><span class="k-row"><span class="t">Visina</span> <b>178 cm</b></span></span>' in page
    assert head_line(seen) == f"ivan@test.local · {age_of(date(1990, 1, 1))} god. Visina 178 cm"
    assert '</span><span class="k-body"><span class="k-row">' in seen                  # under the email and the age
    for p in (page, seen):
        assert '<dt>Visina</dt>\n      <dd class="ms-val">178 cm</dd>' in card(p, "card masa")
    assert 'value="178"' in card(page, "card masa").split('id="ms-height"')[1].split(">")[0]
    masa = card(seen, "card masa")                                                    # the trainer reads it
    assert "<form" not in masa and "visina" not in masa
    old = {"name": "ivan", "last_name": "Test", "birth_date": "1990-01-01", "phone": ""}
    for height in ("", "190", "abc"):                                                 # /profil keeps it
        r = ci.post("/profil", data={**old, "height": height}, follow_redirects=False)
        assert location(r) == "/profil?ok=Podaci su spremljeni." and db.get_user(ivan).height_cm == 178, height
    r = ci.post("/karton/masa", data={"kg": "81", "day": today.isoformat()}, follow_redirects=False)   # no field
    assert location(r) == "/karton?ok=Masa je spremljena.#masa" and db.get_user(ivan).height_cm == 178
    r = send(visina="", kg="80")                                                      # emptied, with a mass
    assert location(r) == "/karton?ok=Visina i masa su spremljene.#masa" and db.get_user(ivan).height_cm is None
    assert [(w.measured_on, w.kg) for w in db.weights(ivan)] == [(today, Decimal("80.0"))]
    page, seen = ci.get("/karton").text, ct.get(f"/karton/{ivan}").text
    assert head_line(page) == f"Masa 80 kg ({short(today)})"
    assert "Visina" not in head_line(seen)
    for p in (page, seen):
        assert '<dt>Visina</dt>\n      <dd class="kc-empty">Još nije upisana.</dd>' in card(p, "card masa")
    own = card(karton_only(ct.get("/karton").text), "card masa")                       # staff's own karton: his field
    assert 'name="visina"' in own
    r = send(ct, visina="185")
    assert location(r) == "/karton?ok=Visina je spremljena.#masa"
    assert db.get_user(trener).height_cm == 185 and db.get_user(ivan).height_cm is None
    r = TestClient(app).post("/karton/masa", data={"visina": "180", "visina_polje": "1", "day": today.isoformat()},
                             follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert ci.post("/karton/visina", data={"visina": "180"}, follow_redirects=False).status_code in (404, 405)   # gone
    assert "BMI" not in page and "ITM" not in page                                       # not asked


def test_the_body_forms_one_save_says_what_it_saved():
    """The flash of the body card's one form (app._saved_body): each of the
    height, the mass and the document it saved, in their order, the verb
    agreeing (feminine while the document is not among them)."""
    from qmt.web.app import _saved_body
    assert [_saved_body(h, m, d) for h, m, d in ((True, False, False), (False, True, False), (False, False, True),
                                                  (True, True, False), (True, False, True), (False, True, True),
                                                  (True, True, True))] == [
        "Visina je spremljena.", "Masa je spremljena.", "Dokument je spremljen.", "Visina i masa su spremljene.",
        "Visina i dokument su spremljeni.", "Masa i dokument su spremljeni.", "Visina, masa i dokument su spremljeni."]


def test_read_weight_takes_a_comma_or_a_point_in_tenths_from_20_to_300():
    """db.read_weight: "82,5" and "82.5" alike, whole kilos too, in steps of
    0.1 within 20–300 (an exact Decimal); anything else "Neispravna masa."."""
    for raw, kg in (("82,5", "82.5"), ("82.5", "82.5"), (" 82 ", "82.0"), ("20", "20.0"), ("300", "300.0"),
                    ("82,50", "82.5"), ("19,9", None), ("300.1", None), ("82,55", None), ("", None), ("abc", None),
                    ("-80", None), ("1e2", None), ("82,", None), (",5", None), ("８２", None), ("82.5.1", None)):
        if kg is None:
            with pytest.raises(ValueError, match="Neispravna masa."):
                db.read_weight(raw)
        else:
            assert db.read_weight(raw) == Decimal(kg), raw


def test_a_weight_a_day_upserted_shown_and_deleted_own_only():
    """POST /karton/masa (the weight card's form): a weight and its day; a
    refusal ("Neispravna masa.", "Neispravan datum." for a day in the future,
    before 2020 or none) stores nothing. A second save on a day replaces the
    first: one row a day. The card: the newest day's value big and its date,
    the history newest first ("12.11.2026. · 82,5 kg"), each row's ✕ asking
    first; the head's row "Masa 82,5 kg (12.11.)" (with the height a row
    "Visina 178 cm" over it); none yet: "Još nije upisana.". The ✕ deletes the
    member's own rows only: another member's id, and one gone, are 404."""
    ivan = make_user("ivan@test.local")
    ana = make_user("ana@test.local")
    make_user("trener@test.local", is_trainer=True)
    ci, ct = client_for("ivan@test.local"), client_for("trener@test.local")
    page = ci.get("/karton").text
    assert ('<dt>Masa</dt>\n      <dd class="kc-empty">Još nije upisana.</dd>' in card(page, "card masa")
            and "ms-list" not in card(page, "card masa"))
    assert head_line(page) == "" and "Masa" not in head_line(ct.get(f"/karton/{ivan}").text)   # no rows: the title alone
    today = config.today()
    older, newer = today - timedelta(days=9), today - timedelta(days=2)
    for kg, day, error in (("19,9", newer, "Neispravna masa."), ("abc", newer, "Neispravna masa."),
                           ("80", today + timedelta(days=1), "Neispravan datum."),
                           ("80", date(2019, 12, 31), "Neispravan datum."), ("80", None, "Neispravan datum.")):
        r = ci.post("/karton/masa", data={"kg": kg, "day": day.isoformat() if day else ""}, follow_redirects=False)
        assert location(r) == f"/karton?error={error}#masa", (kg, day)
    assert db.weights(ivan) == []
    for kg, day in (("84", older), ("83.0", newer), ("82,5", newer)):                       # the second save that day replaces
        r = ci.post("/karton/masa", data={"kg": kg, "day": day.isoformat()}, follow_redirects=False)
        assert location(r) == "/karton?ok=Masa je spremljena.#masa"
    db.set_weight(ana, newer, Decimal("61"))
    assert [(w.measured_on, w.kg) for w in db.weights(ivan)] == [(newer, Decimal("82.5")), (older, Decimal("84.0"))]
    page, seen = ci.get("/karton").text, ct.get(f"/karton/{ivan}").text
    for p in (page, seen):
        masa = card(p, "card masa")          # a card of the column since 25.11.2026: its lines two spaces in
        assert f'<dd class="ms-val">82,5 kg</dd>\n      <dd class="hint ms-date">{full(newer)}</dd>' in masa
        assert weight_list(masa) == [f"{full(newer)} · 82,5 kg", f"{full(older)} · 84 kg"]
        assert "prikaži sve" not in masa and "Povijest" not in masa
    assert head_line(page) == f"Masa 82,5 kg ({short(newer)})"
    assert head_line(seen) == f"ivan@test.local · {age_of(date(1990, 1, 1))} god. Masa 82,5 kg ({short(newer)})"
    assert '<span class="k-row"><span class="t">Masa</span> <b>82,5 kg</b> (' in page          # its number bold
    newest = db.weights(ivan)[0]
    assert (f'<form method="post" action="/karton/masa/{newest.id}/obrisi"\n          data-confirm-title="Obrisati unos?"\n'
            f'          data-confirm="Unos 82,5 kg od {full(newer)} bit će trajno obrisan."\n          data-confirm-cta="Obriši unos">\n'
            f'      <button type="submit" class="k-x" aria-label="Obriši unos {full(newer)}">✕</button>') in card(page, "card masa")
    masa = card(seen, "card masa")                                                              # the trainer reads
    assert "<form" not in masa and "k-x" not in masa and "Upiši" not in masa
    assert '<button type="button" class="act" onclick="qmtToggleForm(\'masa\')">Upiši</button>' in card(page, "card masa")
    db.update_profile(ivan, "ivan", "Test", date(1990, 1, 1), "", height_cm=178)
    assert head_line(ci.get("/karton").text) == f"Visina 178 cm Masa 82,5 kg ({short(newer)})"
    assert ci.get("/karton").text.count('<span class="k-row">') == 2                          # a row each
    theirs = db.weights(ana)[0].id
    assert ci.post(f"/karton/masa/{theirs}/obrisi", follow_redirects=False).status_code == 404   # not his
    assert [w.id for w in db.weights(ana)] == [theirs]
    r = ci.post(f"/karton/masa/{newest.id}/obrisi", follow_redirects=False)
    assert location(r) == "/karton?ok=Unos je obrisan.#masa"
    assert ci.post(f"/karton/masa/{newest.id}/obrisi", follow_redirects=False).status_code == 404   # gone
    assert [w.measured_on for w in db.weights(ivan)] == [older]
    assert head_line(ci.get("/karton").text).endswith(f"Masa 84 kg ({short(older)})")
    assert TestClient(app).post("/karton/masa", data={"kg": "80", "day": today.isoformat()},
                                follow_redirects=False).headers["location"] == "/login"


def test_the_weight_history_shows_twelve_then_folds_the_rest():
    """Fourteen days of weights: the member's card lists the newest twelve,
    each with its ✕, and the two oldest under "prikaži sve"; the trainer's
    view reads the same card with no form and no ✕, the whole history
    folded under "Povijest", fourteen rows. With twelve he gets the list."""
    ivan = make_user("ivan@test.local")
    make_user("trener@test.local", is_trainer=True)
    ci, ct = client_for("ivan@test.local"), client_for("trener@test.local")
    today = config.today()
    days = [today - timedelta(days=3 * k) for k in range(14)]                             # newest first
    for k, day in enumerate(days):
        db.set_weight(ivan, day, Decimal(80) + Decimal(k) / 10)
    rows = [f"{full(d)} · {str(Decimal(80) + Decimal(k) / 10).replace('.', ',')} kg" for k, d in enumerate(days)]
    masa = card(ci.get("/karton").text, "card masa")
    shown, folded = masa.split('<details class="sets"><summary>prikaži sve</summary>')
    assert weight_list(shown) == rows[:12] and weight_list(folded) == rows[12:]
    assert masa.count('class="k-x"') == 14
    masa = card(ct.get(f"/karton/{ivan}").text, "card masa")
    before, history = masa.split('<details class="sets"><summary>Povijest</summary>')
    assert weight_list(before) == [] and weight_list(history) == rows and "k-x" not in masa and "prikaži sve" not in masa
    for w in db.weights(ivan)[12:]:
        db.delete_weight(w.id, ivan)
    masa = card(ct.get(f"/karton/{ivan}").text, "card masa")
    assert weight_list(masa) == rows[:12] and "<details" not in masa


def test_two_weights_saved_on_one_day_at_once_leave_one_row():
    """Six saves for one day at once (two phones, a double tap): the upsert
    on the day's unique rule leaves one row, holding one of the six."""
    ivan = make_user("ivan@test.local")
    day, values = config.today(), [Decimal(80) + k for k in range(6)]
    threads = [threading.Thread(target=db.set_weight, args=(ivan, day, kg)) for kg in values]
    for th in threads: th.start()
    for th in threads: th.join()
    rows = db.weights(ivan)
    assert len(rows) == 1 and rows[0].measured_on == day and rows[0].kg in values


def test_the_limitations_are_the_members_text_and_the_trainers_flag():
    """POST /karton/ogranicenja: the member's text cleaned as copy is
    (spaces collapsed, three empty lines one, the ends trimmed), shown as
    saved under "Ograničenja i bolovi" (its line breaks, pre-line), a card
    between the upitnik block and the photos, which come before the maxes;
    2001 characters refused ("Najviše 2000 znakova."), nothing changed;
    emptied, "Nema upisanih ograničenja.". The member has Uredi and the
    textarea (the text in it); the trainer reads it, the amber "Ograničenja"
    chip in the card's head while it holds anything."""
    ivan = make_user("ivan@test.local")
    make_user("trener@test.local", is_trainer=True)
    ci, ct = client_for("ivan@test.local"), client_for("trener@test.local")
    empty = '<p class="kc-empty">Nema upisanih ograničenja.</p>'
    page, seen = ci.get("/karton").text, ct.get(f"/karton/{ivan}").text
    assert empty in card(page, "card limits") and empty in card(seen, "card limits")
    assert "u-flag" not in card(seen, "card limits")
    assert (page.index('<section class="upitnik') < page.index('<section class="card limits"')
            < page.index('<section class="card photos"') < page.index('<section class="card maxes"'))
    r = ci.post("/karton/ogranicenja", data={"text": "  Bol u   koljenu.\r\n\r\n\r\n\r\nOzljeda ramena 2023.  \n\n"},
                follow_redirects=False)
    assert location(r) == "/karton?ok=Ograničenja su spremljena.#ogranicenja"
    text = "Bol u koljenu.\n\nOzljeda ramena 2023."
    assert db.get_user(ivan).limitations == text
    page, seen = ci.get("/karton").text, ct.get(f"/karton/{ivan}").text
    assert f'<p class="lim-text">{text}</p>' in card(page, "card limits") and f'<p class="lim-text">{text}</p>' in card(seen, "card limits")
    assert ('<h2 id="lim-h">Ograničenja i bolovi</h2>\n    <span class="u-flag pain">Ograničenja</span>'
            in card(seen, "card limits"))
    assert "u-flag" not in card(page, "card limits")                                     # his own: no flag
    assert '<button type="button" class="act" onclick="qmtToggleForm(\'ogranicenja\')">Uredi</button>' in card(page, "card limits")
    assert (f'placeholder="npr. bol u koljenu pri čučnju, stara ozljeda ramena">{text}</textarea>' in card(page, "card limits")
            and 'maxlength="2000"' in card(page, "card limits"))
    assert "<form" not in card(seen, "card limits") and "Uredi" not in card(seen, "card limits")
    r = ci.post("/karton/ogranicenja", data={"text": "x" * 2001}, follow_redirects=False)
    assert location(r) == "/karton?error=Najviše 2000 znakova.#ogranicenja" and db.get_user(ivan).limitations == text
    assert ci.post("/karton/ogranicenja", data={"text": "y" * 2000}, follow_redirects=False).status_code == 303
    assert db.get_user(ivan).limitations == "y" * 2000
    ci.post("/karton/ogranicenja", data={"text": " \n \n "}, follow_redirects=False)        # emptied
    assert db.get_user(ivan).limitations == ""
    seen = ct.get(f"/karton/{ivan}").text
    assert empty in card(seen, "card limits") and "u-flag" not in card(seen, "card limits")
    assert TestClient(app).post("/karton/ogranicenja", data={"text": "x"}, follow_redirects=False).headers["location"] == "/login"


def test_a_monthly_photo_is_shrunk_bare_and_one_a_month():
    """POST /karton/slika: the month it is OF (the select's twelve options,
    this month first and selected, "studeni 2026.") and the file. A phone's
    JPEG (2400 × 1600, EXIF orientation 6) is stored upright, 1600 px on its
    long side, a progressive JPEG with no EXIF, as
    napredak-<id>-<YYYYMM>-<hex>.jpg; a small PNG with transparency is a
    JPEG of its size (never enlarged). One a month: a second photo for the
    month replaces the first and its file goes; another month is a photo of
    its own. Refused, nothing stored: a month outside the twelve, a file
    that is no photo or not named as one, one over 15 MB. The card: the
    thumbnails, the newest month first, each a link to /media and its month
    under it, the member's ✕ (asks first); its button "Dodaj fotografiju",
    "Zamijeni ovomjesečnu" once this month has one; empty, "Još nema
    fotografija." (the member's hint under it went 6.12.2026). The ✕ deletes his own (the row,
    then the file); another member's is 404."""
    ivan = make_user("ivan@test.local")
    ana = make_user("ana@test.local")
    make_user("trener@test.local", is_trainer=True)
    ci, ct = client_for("ivan@test.local"), client_for("trener@test.local")
    months = db.photo_months()
    this, last = months[0], months[1]
    assert this == config.today().replace(day=1) and len(months) == 12 and len(set(months)) == 12
    page = ci.get("/karton").text
    photos = card(page, "card photos")
    options = re.findall(r'<option value="([0-9-]+)"( selected)?>([^<]*)</option>', photos)
    assert options == [(m.strftime("%Y-%m"), " selected" if m == this else "", _month_label(m)) for m in months]
    assert _month_label(date(2026, 11, 1)) == "studeni 2026." and _month_label(date(2025, 12, 1)) == "prosinac 2025."
    assert ('<button type="button" class="act" onclick="qmtToggleForm(\'napredak\')">Dodaj fotografiju</button>' in photos
            and '<p class="kc-empty">Još nema fotografija.</p>' in photos
            and "za usporedbu" not in photos and "kc-hint" not in photos)   # its hint went 6.12.2026
    assert ('<input id="ph-file" type="file" name="slika" accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp" required data-focus>'
            in photos and 'enctype="multipart/form-data"' in photos)
    seen = card(ct.get(f"/karton/{ivan}").text, "card photos")
    assert "<form" not in seen and "Još nema fotografija." in seen and "za usporedbu" not in seen

    def send(month: date | str, name: str, data: bytes, kind: str = "image/jpeg"):
        value = month if isinstance(month, str) else month.strftime("%Y-%m")
        return ci.post("/karton/slika", data={"mjesec": value}, files={"slika": (name, data, kind)}, follow_redirects=False)

    unsupported = "Nepodržan format — dozvoljeno: jpg, png, webp."
    for month, name, data, error in ((this.replace(year=this.year - 1), "a.jpg", picture(30, 20), "Neispravan mjesec."),
                                     ("2026-13", "a.jpg", picture(30, 20), "Neispravan mjesec."),
                                     ("", "a.jpg", picture(30, 20), "Neispravan mjesec."),
                                     (this, "foto.txt", b"samo tekst", unsupported),
                                     (this, "foto.gif", picture(30, 20, "GIF"), unsupported),
                                     (this, "foto.jpg", picture(30, 20, "GIF"), unsupported),
                                     (this, "foto.jpg", b"ovo nije slika", unsupported),
                                     (this, "velika.jpg", b"\0" * (16 * 1024 * 1024), "Slika je veća od 15 MB.")):
        assert location(send(month, name, data)) == f"/karton?error={error}#napredak", (month, name)
    assert db.photos(ivan) == [] and stored_files() == []

    r = send(this, "IMG_0001.JPG", picture(2400, 1600, orientation=6))
    assert location(r) == "/karton?ok=Fotografija je spremljena.#napredak"
    first = db.photos(ivan)[0].image
    assert re.fullmatch(rf"napredak-{ivan}-{this:%Y%m}-[0-9a-f]{{16}}\.jpg", first) and stored_files() == [first]
    with Image.open(config.MEDIA_DIR / first) as im:
        assert im.format == "JPEG" and im.size == (1067, 1600)                          # upright, its long side 1600
        assert im.info.get("progressive") and not im.getexif() and "exif" not in im.info   # no camera, no place
    r = send(this, "druga.png", picture(300, 200, "PNG", mode="RGBA"), "image/png")    # this month again: replaces
    assert location(r) == "/karton?ok=Fotografija je spremljena.#napredak"
    second = db.photos(ivan)[0].image
    assert second != first and [p.image for p in db.photos(ivan)] == [second] and stored_files() == [second]
    with Image.open(config.MEDIA_DIR / second) as im:
        assert im.format == "JPEG" and im.mode == "RGB" and im.size == (300, 200)       # never enlarged
    r = send(last, "treca.webp", picture(800, 600, "WEBP"), "image/webp")               # another month: its own
    assert location(r) == "/karton?ok=Fotografija je spremljena.#napredak"
    assert [(p.month, p.image) for p in db.photos(ivan)] == [(this, second), (last, db.photos(ivan)[1].image)]
    third = db.photos(ivan)[1].image
    assert third.startswith(f"napredak-{ivan}-{last:%Y%m}-") and stored_files() == sorted([second, third])

    page, seen = ci.get("/karton").text, ct.get(f"/karton/{ivan}").text
    for p in (page, seen):
        rows = re.findall(r'<li class="ph">\s*<a class="ph-img" href="/media/([^"]+)" target="_blank" rel="noopener">'
                          r'<img src="/media/([^"]+)" alt="Fotografija napretka, ([^"]+)" loading="lazy" decoding="async"></a>\s*'
                          r'<p class="ph-cap">([^<]*)</p>', card(p, "card photos"))
        assert rows == [(second, second, _month_label(this), _month_label(this)),
                        (third, third, _month_label(last), _month_label(last))]
    photos = card(page, "card photos")
    assert "Zamijeni ovomjesečnu</button>" in photos and "Još nema fotografija." not in photos
    one = db.photos(ivan)[0].id
    assert (f'<form class="ph-x" method="post" action="/karton/slika/{one}/obrisi"\n'
            f'            data-confirm-title="Obrisati fotografiju?"\n'
            f'            data-confirm="Fotografija za {_month_label(this)} bit će trajno obrisana."\n'
            f'            data-confirm-cta="Obriši fotografiju">\n'
            f'        <button type="submit" class="k-x" aria-label="Obriši fotografiju za {_month_label(this)}">✕</button>') in photos
    assert "ph-x" not in card(seen, "card photos") and "<form" not in card(seen, "card photos")

    db.set_photo(ana, this, f"napredak-{ana}-{this:%Y%m}-0123456789abcdef.jpg")
    theirs = db.photos(ana)[0].id
    assert ci.post(f"/karton/slika/{theirs}/obrisi", follow_redirects=False).status_code == 404   # not his
    assert [p.id for p in db.photos(ana)] == [theirs]
    r = ci.post(f"/karton/slika/{one}/obrisi", follow_redirects=False)                # his: the row, then the file
    assert location(r) == "/karton?ok=Fotografija je obrisana.#napredak"
    assert [p.image for p in db.photos(ivan)] == [third] and stored_files() == [third]
    assert ci.post(f"/karton/slika/{one}/obrisi", follow_redirects=False).status_code == 404       # gone
    assert "Dodaj fotografiju</button>" in card(ci.get("/karton").text, "card photos")   # this month has none again
    assert TestClient(app).post("/karton/slika", data={"mjesec": this.strftime("%Y-%m")},
                                files={"slika": ("a.jpg", picture(30, 20), "image/jpeg")},
                                follow_redirects=False).headers["location"] == "/login"


def test_an_image_of_too_many_pixels_is_refused_before_it_decodes():
    """_shrink_image (29.11.2026): an image over IMAGE_MAX_PIXELS (40 MP)
    once its draft is set is refused, before anything decodes it: a
    one-colour PNG of 7000 × 7000 (49 MP), which Pillow writes in a few kB,
    far under the 15 MB cap, and which decoded whole would have taken
    hundreds of MB of the container's 512, comes back to its card with its
    own sentence (ImageTooBig: "Slika je prevelika — najviše 40
    megapiksela.", "Nepodržan format" until the second batch of the same
    day; since 6.12.2026 a PNG's own, "Slika je prevelika — PNG najviše
    16 megapiksela.": it decodes whole, held to 16 MP),
    nothing stored: the monthly photo, a document under the
    limitations, one of "Tjelesna kompozicija", and an announcement's photo
    (its JSON's error). One Pillow refuses as a bomb at open (past twice its
    own limit) says the same. A phone's photo still goes in: a JPEG decodes
    at the scale its draft sets, small; a file that is no image is still
    "Nepodržan format"."""
    from qmt.web import app as web
    ivan = make_user("ivan@test.local")
    make_user("trener@test.local", is_trainer=True)
    ci = client_for("ivan@test.local")
    this = db.photo_months()[0]
    assert web.IMAGE_MAX_PIXELS == 40_000_000
    big = "Slika je prevelika — PNG najviše 16 megapiksela."              # every image here is a PNG (6.12.2026)
    buf = io.BytesIO()
    Image.new("1", (7000, 7000), 1).save(buf, "PNG")
    assert len(buf.getvalue()) < 15 * 1024 * 1024
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    # a PNG's header alone for 14 000 × 14 000 (196 MP: past Pillow's 2 × 89 MP), never encoded whole
    bomb = io.BytesIO(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 14000, 14000, 1, 0, 0, 0, 0))
                      + chunk(b"IDAT", zlib.compress(b"\x00")) + chunk(b"IEND", b""))

    def send(name: str, data: bytes, kind: str):
        return ci.post("/karton/slika", data={"mjesec": this.strftime("%Y-%m")}, files={"slika": (name, data, kind)},
                       follow_redirects=False)

    r = send("velika.png", buf.getvalue(), "image/png")
    assert location(r) == f"/karton?error={big}#napredak"
    assert location(send("bomba.png", bomb.getvalue(), "image/png")) == f"/karton?error={big}#napredak"
    assert location(send("nije.png", b"no image at all", "image/png")) == (
        "/karton?error=Nepodržan format — dozvoljeno: jpg, png, webp.#napredak")
    r = ci.post("/karton/ogranicenja/dokument", data={"naziv": ""}, files={"dokument": ("nalaz.png", buf.getvalue(), "image/png")},
                follow_redirects=False)
    assert location(r) == f"/karton?error={big}#ogranicenja"
    r = ci.post("/karton/masa", data={"kg": "", "day": config.today().isoformat()},
                files={"dokument": ("sastav.png", buf.getvalue(), "image/png")}, follow_redirects=False)
    assert location(r) == f"/karton?error={big}#masa"
    ann = db.add_announcement(None)
    r = client_for("trener@test.local").post(f"/copy/aktualno.{ann.id}.image/slika",
                                             files={"slika": ("najava.png", buf.getvalue(), "image/png")})
    assert (r.status_code, r.json()) == (400, {"ok": False, "error": big})
    assert db.photos(ivan) == [] and db.limitation_files(ivan) == [] and db.weights(ivan) == [] and stored_files() == []
    r = send("IMG_0002.JPG", picture(4000, 3000), "image/jpeg")
    assert location(r) == "/karton?ok=Fotografija je spremljena.#napredak"
    [photo] = db.photos(ivan)
    with Image.open(config.MEDIA_DIR / photo.image) as im:
        assert im.size == (1600, 1200)


def test_media_shows_a_photo_to_its_member_and_staff_only(monkeypatch):
    """/media/<a progress photo>: the member whose photo it is (200, a JPEG,
    Cache-Control private), staff, the owner and a trainer alike (200),
    whatever their plans; another client is 403 (his online plan and the
    programmes it opens do not reach it), a guest goes to log in (303).
    Under R2 the member and staff get the 307 to the presigned link, private
    too, another client still 403. db.file_owner names the member (since
    25.11.2026; db.photo_owner until then); a name no karton file holds is
    none (a clip's stays a clip's: 404 when nothing holds it)."""
    # a plan of his to upload with (6.12.2026: a karton takes files from a member who has had one,
    # db.may_upload); the viewers below stay plan-less, whatever their plans
    ivan = make_user("ivan@test.local", plans=("grupni",))
    make_user("ana@test.local")
    make_user("trener@test.local", plans=())                                       # the owner (OWNER_EMAIL), not a trainer
    make_user("amir@test.local", is_trainer=True, plans=())
    month = config.today().replace(day=1)
    ci = client_for("ivan@test.local")
    ci.post("/karton/slika", data={"mjesec": month.strftime("%Y-%m")}, files={"slika": ("a.jpg", picture(400, 300), "image/jpeg")})
    name = db.photos(ivan)[0].image
    assert db.file_owner(name) == ivan and db.file_owner("vjezba-1-0000000000000000.mp4") is None
    body = (config.MEDIA_DIR / name).read_bytes()
    for who in ("ivan@test.local", "trener@test.local", "amir@test.local"):
        r = client_for(who).get(f"/media/{name}")
        assert r.status_code == 200 and r.content == body, who
        assert r.headers["content-type"] == "image/jpeg" and r.headers["cache-control"] == "private", who
    assert client_for("ana@test.local").get(f"/media/{name}").status_code == 403
    r = TestClient(app).get(f"/media/{name}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert ci.get("/media/napredak-0-000000-0000000000000000.jpg").status_code == 404   # held by no photo, no clip
    monkeypatch.setattr(storage, "r2_enabled", lambda: True)
    monkeypatch.setattr(storage, "presigned_url", lambda n, expires_s=600: f"https://r2.example/{n}?sig=1")
    for who in ("ivan@test.local", "amir@test.local"):
        r = client_for(who).get(f"/media/{name}", follow_redirects=False)
        assert r.status_code == 307 and r.headers["location"] == f"https://r2.example/{name}?sig=1", who
        assert r.headers["cache-control"] == "private", who
    assert client_for("ana@test.local").get(f"/media/{name}", follow_redirects=False).status_code == 403


def test_two_photos_for_one_month_at_once_leave_one_and_name_every_other():
    """Six photos filed to one month at once (db.set_photo, as six uploads
    landing together): under the member's row lock they take turns, so one
    row is left, holding one of them, and every other name comes back to
    exactly one caller as the photo it replaced, for its file to go: no
    file is left behind, none is named twice."""
    ivan = make_user("ivan@test.local")
    month = config.today().replace(day=1)
    names = [f"napredak-{ivan}-{month:%Y%m}-{k:016x}.jpg" for k in range(6)]
    replaced, errors = [], []

    def file(name: str) -> None:
        try:
            replaced.append(db.set_photo(ivan, month, name))
        except Exception as err:                       # an IntegrityError here would be the race lost
            errors.append(repr(err))

    threads = [threading.Thread(target=file, args=(n,)) for n in names]
    for th in threads: th.start()
    for th in threads: th.join()
    rows = db.photos(ivan)
    assert errors == [] and len(rows) == 1
    olds = [r for r in replaced if r is not None]
    assert replaced.count(None) == 1 and len(olds) == 5 and sorted(olds + [rows[0].image]) == sorted(names)


# ---------- who may upload (6.12.2026, the owner: "1) yes") ----------

def test_a_karton_takes_files_only_from_one_who_may_upload():
    """With sign-up open to anyone, anyone could keep files on the studio's
    storage: a karton takes a file only from one who may upload
    (app._may_upload): a member who has had a plan, running or lapsed
    (db.may_upload), staff on their own karton, and staff acting as a
    member, whatever his plans. Sara never had one: the three routes refuse
    her ("Dokumente i fotografije možeš dodavati kad imaš članarinu."),
    nothing stored, while a mass and the height still save; her karton
    offers no upload (no "Dodaj dokument" nor its block, no "Dodaj
    fotografiju" nor its form, no file field in the body card nor its
    hint) and says the line (karton.limits.no_plan) in the limitations card
    and in the photos card. Lea, lapsed, uploads as before, and so does
    Amir on his own karton and on Sara's while he acts as her."""
    sara = make_user("sara@test.local", plans=())
    lea = make_user("lea@test.local", plans=("grupni",))
    with db.engine.begin() as conn:                                          # her plan lapsed a month ago
        conn.execute(sa_text("UPDATE memberships SET next_payment = :d WHERE user_id = :u"),
                     {"d": config.today() - timedelta(days=30), "u": lea})
    amir = make_user("amir@test.local", is_trainer=True, plans=())
    need = "Dokumente i fotografije možeš dodavati kad imaš članarinu."
    assert db.UPLOADS_NEED_PLAN == need == copy.SLOTS["karton.limits.no_plan"].default
    assert (db.may_upload(sara), db.may_upload(lea), db.may_upload(amir)) == (False, True, False)   # staff: the app's
    today, this = config.today(), db.photo_months()[0]

    def uploads(c: TestClient, kao: str = "") -> list[str]:
        return [location(r) for r in (
            c.post(f"/karton/ogranicenja/dokument{kao}", data={"naziv": ""},
                   files={"dokument": ("nalaz.pdf", PDF, "application/pdf")}, follow_redirects=False),
            c.post(f"/karton/slika{kao}", data={"mjesec": this.strftime("%Y-%m")},
                   files={"slika": ("a.jpg", picture(400, 300), "image/jpeg")}, follow_redirects=False),
            c.post(f"/karton/masa{kao}", data={"kg": "", "day": today.isoformat()},
                   files={"dokument": ("InBody.pdf", PDF, "application/pdf")}, follow_redirects=False))]

    stored = ["/karton?ok=Dokument je spremljen.#ogranicenja", "/karton?ok=Fotografija je spremljena.#napredak",
              "/karton?ok=Dokument je spremljen.#masa"]
    cs = client_for("sara@test.local")
    assert uploads(cs) == [f"/karton?error={need}#ogranicenja", f"/karton?error={need}#napredak", f"/karton?error={need}#masa"]
    assert db.limitation_files(sara) == [] and db.photos(sara) == [] and db.weights(sara) == [] and stored_files() == []
    r = cs.post("/karton/masa", data={"kg": "61,5", "day": today.isoformat(), "visina": "170", "visina_polje": "1"},
                follow_redirects=False)
    assert location(r) == "/karton?ok=Visina i masa su spremljene.#masa"                 # anyone's
    page = cs.get("/karton").text
    lim, masa, photos = card(page, "card limits"), card(page, "card masa"), card(page, "card photos")
    line = f'<p class="k-noplan">{need}</p>'
    assert "Dodaj dokument" not in lim and 'id="lim-docs"' not in lim and line in lim
    assert "Dodaj fotografiju" not in photos and 'id="ph-file"' not in photos and 'action="/karton/slika"' not in photos
    assert photos.index("Još nema fotografija.") < photos.index(line)                      # under its empty line
    assert 'name="dokument"' not in masa and "ms-hint" not in masa and 'action="/karton/masa"' in masa
    assert page.count('class="k-noplan"') == 2

    cl = client_for("lea@test.local")
    assert uploads(cl) == stored and len(db.limitation_files(lea)) == len(db.photos(lea)) == len(db.weights(lea)) == 1
    page = cl.get("/karton").text
    assert "Dodaj dokument</button>" in bare(page) and 'id="ph-file"' in page and 'id="ms-doc"' in page
    assert 'class="k-noplan"' not in page
    ca = client_for("amir@test.local")
    assert uploads(ca) == stored and len(db.photos(amir)) == 1                             # staff's own karton
    assert ca.post(f"/kao/{sara}", follow_redirects=False).status_code == 303
    assert uploads(ca, f"?kao={sara}") == stored                                            # for Sara, as her
    assert len(db.limitation_files(sara)) == len(db.photos(sara)) == 1 and db.weights(sara)[0].file
    page = ca.get("/karton").text
    assert "Dodaj dokument</button>" in bare(page) and 'id="ms-doc"' in page and 'class="k-noplan"' not in page


# ---------- an image's memory (6.12.2026, the second security review) ----------

def test_a_png_past_16_or_a_webp_past_8_megapixels_is_refused_and_one_at_its_cap_goes_in(monkeypatch):
    """A PNG or a WebP decodes whole, no draft shrinks it: one of just under
    40 MP, a few hundred kB of one colour, decoded to 160 MB and the shrink
    made two more copies of it, about 480 MB of the container's 512. A PNG
    is held to IMAGE_MAX_PIXELS_PNG (16 MP), "Slika je prevelika — PNG
    najviše 16 megapiksela.", and since the same day's second batch a WebP
    to IMAGE_MAX_PIXELS_WEBP (8 MP: Pillow's WebP decoder holds full-size
    buffers of its own, 255 MB at 16 MP), "Slika je prevelika — WebP
    najviše 8 megapiksela."; on every route that shrinks one, nothing
    stored: one pixel row past its cap is refused; a 4000 × 4000 RGBA PNG
    and a 4000 × 2000 WebP (each its cap exactly) go in, 1600 on their long
    side. A JPEG keeps its 40 MP and its sentence (shown with the cap
    lowered: no JPEG Pillow opens comes near 40 MP once its draft is set)."""
    from qmt.web import app as web
    ivan = make_user("ivan@test.local")
    ci = client_for("ivan@test.local")
    this, last = db.photo_months()[:2]
    png_big, webp_big = "Slika je prevelika — PNG najviše 16 megapiksela.", "Slika je prevelika — WebP najviše 8 megapiksela."
    assert web.IMAGE_MAX_PIXELS_PNG == 16_000_000 == 4000 * 4000 and web.IMAGE_TOO_BIG_PNG == png_big
    assert web.IMAGE_MAX_PIXELS_WEBP == 8_000_000 == 4000 * 2000 and web.IMAGE_TOO_BIG_WEBP == webp_big

    def send(name: str, data: bytes, kind: str, month=this):
        return ci.post("/karton/slika", data={"mjesec": month.strftime("%Y-%m")}, files={"slika": (name, data, kind)},
                       follow_redirects=False)

    def encoded(mode: str, size: tuple[int, int], fmt: str, colour, **save) -> bytes:
        buf = io.BytesIO()
        Image.new(mode, size, colour).save(buf, fmt, **save)
        return buf.getvalue()

    png = encoded("1", (4000, 4001), "PNG", 1)
    webp = encoded("RGB", (4000, 2001), "WEBP", (180, 60, 40), lossless=True)
    assert location(send("velika.png", png, "image/png")) == f"/karton?error={png_big}#napredak"
    assert location(send("velika.webp", webp, "image/webp")) == f"/karton?error={webp_big}#napredak"
    r = ci.post("/karton/ogranicenja/dokument", data={"naziv": ""}, files={"dokument": ("nalaz.webp", webp, "image/webp")},
                follow_redirects=False)
    assert location(r) == f"/karton?error={webp_big}#ogranicenja"
    assert db.photos(ivan) == [] and db.limitation_files(ivan) == [] and stored_files() == []
    r = send("cijela.png", encoded("RGBA", (4000, 4000), "PNG", (180, 60, 40, 128)), "image/png")
    assert location(r) == "/karton?ok=Fotografija je spremljena.#napredak"
    r = send("cijela.webp", encoded("RGB", (4000, 2000), "WEBP", (180, 60, 40), lossless=True), "image/webp", last)
    assert location(r) == "/karton?ok=Fotografija je spremljena.#napredak"
    for photo, size in zip(db.photos(ivan), ((1600, 1600), (1600, 800))):
        with Image.open(config.MEDIA_DIR / photo.image) as im:
            assert im.format == "JPEG" and im.mode == "RGB" and im.size == size
    monkeypatch.setattr(web, "IMAGE_MAX_PIXELS", 1_000_000)
    r = send("velika.jpg", encoded("RGB", (2000, 1000), "JPEG", (180, 60, 40)), "image/jpeg")
    assert location(r) == "/karton?error=Slika je prevelika — najviše 40 megapiksela.#napredak"


def test_the_shrink_makes_no_second_full_size_copy_and_looks_as_it_did(monkeypatch, tmp_path):
    """The shrink turned the whole image upright, then converted it to RGB:
    two more copies of it (6.12.2026, the second security review). It is
    decoded once and made small first (app._small), then turned upright and
    converted, small: ImageOps.exif_transpose and Image.convert are never
    called on more than `px` for an RGB or RGBA source (a PNG, a WebP, a
    JPEG at its draft's size; a palette or 1-bit image is converted first,
    small or within the 16 MP cap). What is stored looks as it did: the
    pixels of the shrink before 6.12.2026 for an RGBA PNG whose transparent
    parts hide a colour, a palette PNG, a 1-bit one, a WebP with alpha, a
    rotated phone JPEG, at either size."""
    from PIL import ImageChops, ImageOps

    from qmt.web import app as web

    def before(raw, px: int) -> bytes:
        """The shrink as it was until 6.12.2026."""
        with Image.open(raw) as im:
            scale = min(1, px / max(im.size))
            im.draft("RGB", (max(1, round(im.width * scale)), max(1, round(im.height * scale))))
            photo = ImageOps.exif_transpose(im).convert("RGB")
        photo.thumbnail((px, px))
        out = io.BytesIO()
        photo.save(out, "JPEG", quality=82, progressive=True)
        return out.getvalue()

    def source(kind: str) -> bytes:
        buf = io.BytesIO()
        if kind == "rgba":
            im = Image.new("RGBA", (4000, 3000), (255, 255, 255, 0))            # white under the transparent parts
            for x in range(0, 4000, 50):
                im.paste((180, 60, 40, 128 if x % 100 else 255), (x, 0, x + 25, 3000))
            im.save(buf, "PNG")
        elif kind == "rgb":
            im = Image.new("RGB", (4000, 4000), (10, 200, 30))
            im.paste((200, 10, 30), (0, 0, 2000, 4000))
            im.save(buf, "PNG")
        elif kind == "webp":
            im = Image.new("RGBA", (2000, 1500), (0, 0, 0, 0))
            im.paste((30, 200, 90, 200), (0, 0, 1000, 1500))
            im.save(buf, "WEBP", lossless=True)
        elif kind == "jpeg":
            im = Image.new("RGB", (4000, 3000), (220, 20, 20))
            im.paste((20, 20, 220), (2000, 0, 4000, 3000))
            exif = Image.Exif()
            exif[0x0112] = 6                                                    # a phone's, on its side
            im.save(buf, "JPEG", exif=exif.tobytes(), quality=95)
        elif kind == "palette":
            im = Image.new("RGB", (3000, 2000), (20, 120, 220))
            im.paste((250, 200, 10), (0, 0, 1500, 1000))
            im.convert("P", palette=Image.Palette.ADAPTIVE, colors=4).save(buf, "PNG", transparency=0)
        else:                                                                   # "1": black and white
            im = Image.new("1", (3000, 2000), 0)
            im.paste(1, (0, 0, 1000, 2000))
            im.save(buf, "PNG")
        return buf.getvalue()

    seen = []
    real_convert, real_transpose = Image.Image.convert, ImageOps.exif_transpose

    def convert(self, *args, **kwargs):
        seen.append(self.size)
        return real_convert(self, *args, **kwargs)

    def transpose(image, **kwargs):
        seen.append(image.size)
        return real_transpose(image, **kwargs)

    monkeypatch.setattr(Image.Image, "convert", convert)
    monkeypatch.setattr(ImageOps, "exif_transpose", transpose)
    for kind in ("rgba", "rgb", "webp", "jpeg", "palette", "1"):
        raw = tmp_path / kind
        raw.write_bytes(source(kind))
        for px in (web.IMAGE_PX, web.DOC_PX):
            seen.clear()
            new = web._shrink_image(raw, px)
            sizes = list(seen)
            if kind in ("rgba", "rgb", "webp", "jpeg"):
                assert sizes and all(max(size) <= px for size in sizes), (kind, px, sizes)
            with Image.open(io.BytesIO(new)) as a, Image.open(io.BytesIO(before(raw, px))) as b:
                assert a.format == "JPEG" and a.mode == "RGB" and a.size == b.size, (kind, px)
                assert max(high for _, high in ImageChops.difference(a, b).getextrema()) <= 2, (kind, px)
                assert max(a.size) <= px and not a.getexif()


def test_the_exif_orientation_still_turns_a_photo_upright(tmp_path):
    """Made small before it is turned (6.12.2026), a photo still comes out
    upright, 1600 on its long side: a phone's JPEG stored on its side, red
    left and blue right, with EXIF orientation 6 (turn it clockwise) has
    the red on top, with 8 (anticlockwise) the blue; an RGBA PNG carrying
    the same EXIF (its colour shrunk band by band) too."""
    from qmt.web import app as web

    def sideways(fmt: str, mode: str, orientation: int) -> bytes:
        im = Image.new(mode, (2400, 1600), (220, 20, 20, 255)[:len(mode)])
        im.paste((20, 20, 220, 255)[:len(mode)], (1200, 0, 2400, 1600))
        exif, buf = Image.Exif(), io.BytesIO()
        exif[0x0112] = orientation
        im.save(buf, fmt, exif=exif.tobytes())
        return buf.getvalue()

    def colour(pixel) -> str:
        r, g, b = pixel
        return "red" if r > 150 > b else "blue" if b > 150 > r else f"{pixel}"

    for fmt, mode, orientation, top, bottom in (("JPEG", "RGB", 6, "red", "blue"), ("JPEG", "RGB", 8, "blue", "red"),
                                                ("PNG", "RGBA", 6, "red", "blue")):
        raw = tmp_path / f"{fmt}-{orientation}"
        raw.write_bytes(sideways(fmt, mode, orientation))
        with Image.open(io.BytesIO(web._shrink_image(raw))) as im:
            assert im.size == (1067, 1600), (fmt, orientation)
            assert (colour(im.getpixel((533, 60))), colour(im.getpixel((533, 1540)))) == (top, bottom), (fmt, orientation)


def test_one_image_is_shrunk_at_a_time(tmp_path, monkeypatch):
    """Uploads at once each held their own copies, which the caps count one
    at a time (6.12.2026, the second security review): the shrink holds a
    lock of the process's (app._IMAGE_LOCK) from the decode to the JPEG's
    bytes, so a second upload waits until the first is done."""
    from PIL import ImageOps

    from qmt.web import app as web

    raw = tmp_path / "a.png"
    raw.write_bytes(picture(300, 200, "PNG"))
    real = ImageOps.exif_transpose
    entered, inside, release = [], threading.Event(), threading.Event()

    def held(image, **kwargs):
        entered.append(threading.current_thread().name)
        if len(entered) == 1:
            inside.set()
            release.wait(10)
        return real(image, **kwargs)

    monkeypatch.setattr(ImageOps, "exif_transpose", held)
    results = []
    first = threading.Thread(target=lambda: results.append(web._shrink_image(raw)), name="first")
    second = threading.Thread(target=lambda: results.append(web._shrink_image(raw)), name="second")
    first.start()
    assert inside.wait(10) and web._IMAGE_LOCK.locked()
    second.start()
    second.join(0.5)
    assert second.is_alive() and entered == ["first"]                     # waiting for the lock
    release.set()
    first.join(10)
    second.join(10)
    assert entered == ["first", "second"] and len(results) == 2 and results[0] == results[1]
    assert not web._IMAGE_LOCK.locked()


# ---------- the karton again (25.11.2026): documents, "Tjelesna kompozicija", an exercise's history ----------

# a PDF as small as can be (what is stored must be these bytes, as they came)
PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\n"
       b"trailer<</Root 1 0 R>>\n%%EOF\n")
UNSUPPORTED_DOC = "Nepodržan format — dozvoljeno: pdf, jpg, png, webp."


def send_doc(c: TestClient, data: bytes, name: str, kind: str = "application/pdf", naziv: str | None = None):
    """A document under the limitations as the card's form posts it."""
    form = {} if naziv is None else {"naziv": naziv}
    return c.post("/karton/ogranicenja/dokument", data=form, files={"dokument": (name, data, kind)},
                  follow_redirects=False)


def doc_rows(chunk: str) -> list[tuple[str, str, str, str]]:
    """The documents' rows of a piece of a page (its spans unwrapped), as
    read: (the stored file it links to, its name, its chip, its date)."""
    return [(f, unescape(n), unescape(re.sub(r"<[^>]+>", "", chip)), day) for f, n, chip, day in re.findall(
        r'<li><div class="doc-main"><a class="tlink doc-name" href="/media/([^"]+)" target="_blank" rel="noopener">'
        r'([^<]*)</a>\s*<div class="doc-meta">(.*?)<span>([^<]*)</span></div></div>', chunk, re.S)]


def test_documents_under_the_limitations_for_the_member_and_the_trainer():
    """POST /karton/ogranicenja/dokument (25.11.2026, Amir: "U ograničenja i
    bolovi treba dodati mogućnost da se doda slika ili pdf"): the member's
    "Dodaj dokument" beside Uredi opens its own form (the file, data-focus,
    and "Naziv (neobavezno)", 80 characters) under the caption "Dokumenti",
    which his card carries before he has one. A PDF named by hand (cleaned)
    is stored as it came, nalaz-<id>-<hex>.pdf; a phone's photo with no name
    is named by its own file name (its path gone, cut to 80), turned upright
    and shrunk to 2400 px on its long side, a JPEG with no EXIF,
    nalaz-<id>-<hex>.jpg. The list, newest first, each its name a link to
    /media (a new tab), its chip ("PDF", "slika") and its date: the
    member's with his ✕ (asking first, naming it), the trainer's read only,
    whose amber "Ograničenja" shows with a document and no text. Refused,
    nothing stored: another format, a GIF named .jpg, a fake PDF (a .pdf
    that is no PDF, a JPEG named .pdf), no file, one over 15 MB. The ✕
    deletes his own (the row, then the file); another member's, or one
    gone, is 404; a guest is sent to log in."""
    ivan = make_user("ivan@test.local")
    ana = make_user("ana@test.local")
    make_user("trener@test.local", is_trainer=True)
    ci, ct = client_for("ivan@test.local"), client_for("trener@test.local")
    lim = card(ci.get("/karton").text, "card limits")
    assert ('<button type="button" class="act" onclick="qmtToggleForm(\'ogranicenja\')">Uredi</button>'
            '<button type="button" class="act" onclick="qmtToggleForm(\'lim-docs\')">Dodaj dokument</button>') in lim
    assert '<div class="lim-docs" id="lim-docs">\n    <h3>Dokumenti</h3>' in lim and 'class="doc-list"' not in lim
    assert ('<form class="le-edit" method="post" action="/karton/ogranicenja/dokument" enctype="multipart/form-data">' in lim
            and '<label for="doc-file">Dokument (pdf, jpg, png ili webp, do 15 MB)</label>' in lim
            and ('<input id="doc-file" type="file" name="dokument" accept="application/pdf,image/jpeg,image/png,'
                 'image/webp,.pdf,.jpg,.jpeg,.png,.webp" required data-focus>') in lim
            and '<label for="doc-name">Naziv (neobavezno)</label>' in lim
            and '<input id="doc-name" type="text" name="naziv" maxlength="80" autocomplete="off">' in lim)
    seen = card(ct.get(f"/karton/{ivan}").text, "card limits")
    assert "lim-docs" not in seen and "u-flag" not in seen and "<form" not in seen    # nothing to read, no flag

    for name, data, kind, error in (("nalaz.txt", b"samo tekst", "text/plain", UNSUPPORTED_DOC),
                                    ("nalaz.gif", picture(30, 20, "GIF"), "image/gif", UNSUPPORTED_DOC),
                                    ("nalaz.jpg", picture(30, 20, "GIF"), "image/jpeg", UNSUPPORTED_DOC),
                                    ("nalaz.pdf", b"ovo nije pdf", "application/pdf", UNSUPPORTED_DOC),
                                    ("nalaz.pdf", picture(30, 20), "application/pdf", UNSUPPORTED_DOC),
                                    ("", b"", "application/octet-stream", UNSUPPORTED_DOC),       # no file chosen
                                    ("velik.pdf", b"%PDF-" + b"\0" * (16 * 1024 * 1024), "application/pdf",
                                     "Dokument je veći od 15 MB.")):
        assert location(send_doc(ci, data, name, kind)) == f"/karton?error={error}#ogranicenja", name
    assert db.limitation_files(ivan) == [] and stored_files() == []

    r = send_doc(ci, PDF, "nalaz.pdf", naziv="  Nalaz   MR\tkoljena  ")
    assert location(r) == "/karton?ok=Dokument je spremljen.#ogranicenja"                  # the flash names no file
    long = "fizijatar_" * 10 + ".JPG"
    r = send_doc(ci, picture(3000, 4000, orientation=6), "C:\\Users\\ivan\\Slike\\" + long, "image/jpeg", naziv=" ")
    assert location(r) == "/karton?ok=Dokument je spremljen.#ogranicenja"
    img, pdf = db.limitation_files(ivan)                                                    # the newest first
    assert pdf.name == "Nalaz MR koljena" and re.fullmatch(rf"nalaz-{ivan}-[0-9a-f]{{16}}\.pdf", pdf.file)
    assert (config.MEDIA_DIR / pdf.file).read_bytes() == PDF                                # as it came
    assert img.name == long[:80] and re.fullmatch(rf"nalaz-{ivan}-[0-9a-f]{{16}}\.jpg", img.file)
    with Image.open(config.MEDIA_DIR / img.file) as im:
        assert im.format == "JPEG" and im.size == (2400, 1800)                              # upright, 2400 on its long side
        assert not im.getexif() and "exif" not in im.info
    assert stored_files() == sorted([pdf.file, img.file])
    assert db.doc_name("", "") == "Dokument" and db.doc_name(None, "/a/b/ ") == "Dokument"

    today = config.today().strftime("%-d.%-m.%Y.")
    rows = [(img.file, long[:80], "slika", today), (pdf.file, "Nalaz MR koljena", "PDF", today)]
    page, seen = card(ci.get("/karton").text, "card limits"), card(ct.get(f"/karton/{ivan}").text, "card limits")
    assert doc_rows(page) == rows and doc_rows(seen) == rows
    assert (f'action="/karton/ogranicenja/dokument/{pdf.id}/obrisi"' in page
            and 'data-confirm-title="Obrisati dokument?"' in page
            and 'data-confirm="Dokument „Nalaz MR koljena” bit će trajno obrisan."' in page
            and 'data-confirm-cta="Obriši dokument"' in page
            and '<button type="submit" class="k-x" aria-label="Obriši dokument Nalaz MR koljena">✕</button>' in page)
    assert "<form" not in seen and "k-x" not in seen and "Dodaj dokument" not in seen        # the trainer reads
    assert '<h2 id="lim-h">Ograničenja i bolovi</h2>\n    <span class="u-flag pain">Ograničenja</span>' in seen
    assert '<p class="kc-empty">Nema upisanih ograničenja.</p>' in seen                     # a document, no text: flagged

    db.add_limitation_file(ana, f"nalaz-{ana}-0123456789abcdef.pdf", "Njen nalaz")
    theirs = db.limitation_files(ana)[0].id
    assert ci.post(f"/karton/ogranicenja/dokument/{theirs}/obrisi", follow_redirects=False).status_code == 404
    assert [d.id for d in db.limitation_files(ana)] == [theirs]
    r = ci.post(f"/karton/ogranicenja/dokument/{pdf.id}/obrisi", follow_redirects=False)
    assert location(r) == "/karton?ok=Dokument je obrisan.#ogranicenja"
    assert [d.id for d in db.limitation_files(ivan)] == [img.id] and stored_files() == [img.file]
    assert ci.post(f"/karton/ogranicenja/dokument/{pdf.id}/obrisi", follow_redirects=False).status_code == 404   # gone
    assert TestClient(app).post("/karton/ogranicenja/dokument", files={"dokument": ("a.pdf", PDF, "application/pdf")},
                                follow_redirects=False).headers["location"] == "/login"


def test_ten_documents_at_most_even_when_they_come_at_once():
    """At most ten documents under a member's limitations
    (db.MAX_LIMITATION_FILES): filed at nine by eight uploads at once
    (three rounds, back to nine after each), they take turns under his row
    lock, one is the tenth and every other is refused ("Najviše 10
    dokumenata."), never eleven. At ten the route refuses before it stores
    a byte, and the card offers no "Dodaj dokument" (nor its form), its ten
    rows listed."""
    ivan = make_user("ivan@test.local")
    for k in range(9):
        db.add_limitation_file(ivan, f"nalaz-{ivan}-{k:016x}.pdf", f"Nalaz {k}")
    for round_ in range(3):
        added, refused_with, start = [], [], threading.Barrier(8)

        def file(k: int) -> None:
            start.wait()
            try:
                added.append(db.add_limitation_file(ivan, f"nalaz-{ivan}-{k:016x}.pdf", f"Nalaz {k}"))
            except ValueError as err:
                refused_with.append(str(err))

        threads = [threading.Thread(target=file, args=(100 * (round_ + 1) + k,)) for k in range(8)]
        for th in threads: th.start()
        for th in threads: th.join()
        assert len(added) == 1 and refused_with == ["Najviše 10 dokumenata."] * 7, (round_, added, refused_with)
        assert len(db.limitation_files(ivan)) == 10, round_
        if round_ < 2:
            db.delete_limitation_file(added[0], ivan)                              # nine again
    ci = client_for("ivan@test.local")
    r = send_doc(ci, PDF, "jedanaesti.pdf")
    assert location(r) == "/karton?error=Najviše 10 dokumenata.#ogranicenja" and stored_files() == []
    lim = card(ci.get("/karton").text, "card limits")
    assert "Dodaj dokument" not in lim and 'id="doc-file"' not in lim and len(doc_rows(lim)) == 10
    assert "<h3>Dokumenti</h3>" in lim


def body_rows(chunk: str) -> list[str]:
    """The entries of "Tjelesna kompozicija" in a piece of a page, as read:
    "12.11.2026. · 82,5 kg · InBody.pdf"."""
    return [text_of(x) for x in re.findall(r"<li><span>(.*?)</span>", chunk, re.S)]


def body_links(chunk: str) -> list[tuple[str, str]]:
    """The entries' documents in a piece of a page: (the stored file, the link's name)."""
    return [(f, unescape(n)) for f, n in re.findall(
        r'<a class="tlink" href="/media/([^"]+)" target="_blank" rel="noopener">([^<]*)</a>', chunk)]


def test_a_body_entry_is_a_mass_a_document_or_both():
    """POST /karton/masa, multipart since 25.11.2026 (Amir: "Tjelesna masa
    tu bi promijenio u tjelesna kompozicija gdje opet mogu dodati pdf ili
    sliku ili samo upisati ručno masu"): the card is "Tjelesna kompozicija",
    its form Kilogrami (no longer required), Datum, the document and the
    hint. An entry is a mass alone, a document alone (a PDF stored as it
    came, sastav-<id>-<YYYYMMDD>-<hex>.pdf, its link named by the upload's
    own name) or both (an image, shrunk to 2400 px); neither is refused
    ("Upiši masu ili dodaj dokument."), and so is a bad mass beside a good
    document and a fake PDF: nothing stored. A second save that day keeps
    what it does not give (a mass keeps the day's document) and replaces
    what it gives (a document: the old file goes). The big value and the
    head line are the newest entry that has a mass, past a newer document
    alone. The history: "12.11.2026. · 82,5 kg", "· 81 kg · vaga.jpg",
    with no mass the date and the link alone, the trainer's the same with
    no form; the ✕ deletes the entry and its file."""
    ivan = make_user("ivan@test.local")
    make_user("trener@test.local", is_trainer=True)
    ci, ct = client_for("ivan@test.local"), client_for("trener@test.local")
    today = config.today()
    d1, d2, d3 = today - timedelta(days=5), today - timedelta(days=3), today - timedelta(days=1)

    def send(day: date, kg: str = "", doc: tuple | None = None):
        return ci.post("/karton/masa", data={"kg": kg, "day": day.isoformat()},
                       files={"dokument": doc or ("", b"", "application/octet-stream")}, follow_redirects=False)

    masa = card(ci.get("/karton").text, "card masa")
    assert '<h2 id="masa-h">Tjelesna kompozicija</h2>' in masa
    assert ('<form class="le-edit" method="post" action="/karton/masa" enctype="multipart/form-data">' in masa
            and '<input id="ms-kg" type="number" name="kg" min="20" max="300" step="0.1" inputmode="decimal" data-focus></div>' in masa
            and '<label for="ms-doc">Dokument (pdf, jpg, png ili webp, do 15 MB)</label>' in masa
            and ('<input id="ms-doc" type="file" name="dokument" accept="application/pdf,image/jpeg,image/png,image/webp,'
                 '.pdf,.jpg,.jpeg,.png,.webp"></div>') in masa
            and ('<p class="hint ms-hint">Upiši masu, dodaj dokument (npr. ispis analize sastava tijela) ili oboje.</p>'
                 in masa))
    for kg, doc, error in (("", None, "Upiši masu ili dodaj dokument."),
                           ("19", ("InBody.pdf", PDF, "application/pdf"), "Neispravna masa."),
                           ("", ("InBody.pdf", b"nije pdf", "application/pdf"), UNSUPPORTED_DOC),
                           ("", ("InBody.docx", b"PK", "application/octet-stream"), UNSUPPORTED_DOC)):
        assert location(send(d1, kg, doc)) == f"/karton?error={error}#masa", (kg, doc and doc[0])
    assert db.weights(ivan) == [] and stored_files() == []

    assert location(send(d1, "82,5")) == "/karton?ok=Masa je spremljena.#masa"
    assert location(send(d2, "81", ("vaga.jpg", picture(3000, 2000), "image/jpeg"))) == \
        "/karton?ok=Masa i dokument su spremljeni.#masa"
    assert location(send(d3, doc=("InBody 24.11.pdf", PDF, "application/pdf"))) == "/karton?ok=Dokument je spremljen.#masa"
    rows = {w.measured_on: w for w in db.weights(ivan)}
    assert (rows[d1].kg, rows[d1].file, rows[d1].file_name) == (Decimal("82.5"), None, "")
    assert rows[d2].kg == Decimal("81.0") and rows[d2].file_name == "vaga.jpg"
    assert re.fullmatch(rf"sastav-{ivan}-{d2:%Y%m%d}-[0-9a-f]{{16}}\.jpg", rows[d2].file)
    with Image.open(config.MEDIA_DIR / rows[d2].file) as im:
        assert im.format == "JPEG" and im.size == (2400, 1600)
    assert rows[d3].kg is None and rows[d3].file_name == "InBody 24.11.pdf"
    assert re.fullmatch(rf"sastav-{ivan}-{d3:%Y%m%d}-[0-9a-f]{{16}}\.pdf", rows[d3].file)
    assert (config.MEDIA_DIR / rows[d3].file).read_bytes() == PDF
    assert stored_files() == sorted([rows[d2].file, rows[d3].file])

    for p in (ci.get("/karton").text, ct.get(f"/karton/{ivan}").text):
        masa = card(p, "card masa")
        assert f'<dd class="ms-val">81 kg</dd>\n      <dd class="hint ms-date">{full(d2)}</dd>' in masa   # past the newer document
        assert body_rows(masa) == [f"{full(d3)} · InBody 24.11.pdf", f"{full(d2)} · 81 kg · vaga.jpg", f"{full(d1)} · 82,5 kg"]
        assert body_links(masa) == [(rows[d3].file, "InBody 24.11.pdf"), (rows[d2].file, "vaga.jpg")]
    assert head_line(ci.get("/karton").text).endswith(f"Masa 81 kg ({short(d2)})")
    masa = card(ci.get("/karton").text, "card masa")
    assert f'data-confirm="Unos od {full(d3)} i njegov dokument bit će trajno obrisani."' in masa
    assert f'data-confirm="Unos 81 kg od {full(d2)} i njegov dokument bit će trajno obrisani."' in masa
    assert f'data-confirm="Unos 82,5 kg od {full(d1)} bit će trajno obrisan."' in masa
    assert "<form" not in card(ct.get(f"/karton/{ivan}").text, "card masa")

    old = rows[d2].file                                       # the same days again: what is given replaces,
    assert location(send(d3, "80,5")) == "/karton?ok=Masa je spremljena.#masa"            # the rest stays
    assert location(send(d2, doc=("InBody 22.11.pdf", PDF, "application/pdf"))) == "/karton?ok=Dokument je spremljen.#masa"
    rows = {w.measured_on: w for w in db.weights(ivan)}
    assert (rows[d3].kg, rows[d3].file_name) == (Decimal("80.5"), "InBody 24.11.pdf")
    assert (rows[d2].kg, rows[d2].file_name) == (Decimal("81.0"), "InBody 22.11.pdf") and rows[d2].file.endswith(".pdf")
    assert stored_files() == sorted([rows[d2].file, rows[d3].file]) and old not in stored_files()   # the old file gone
    assert len(db.weights(ivan)) == 3
    assert head_line(ci.get("/karton").text).endswith(f"Masa 80,5 kg ({short(d3)})")

    gone = rows[d3].file
    r = ci.post(f"/karton/masa/{rows[d3].id}/obrisi", follow_redirects=False)            # the entry, then its file
    assert location(r) == "/karton?ok=Unos je obrisan.#masa" and gone not in stored_files()
    r = ci.post(f"/karton/masa/{rows[d1].id}/obrisi", follow_redirects=False)            # a mass alone: no file to go
    assert location(r) == "/karton?ok=Unos je obrisan.#masa" and stored_files() == [rows[d2].file]
    assert [w.measured_on for w in db.weights(ivan)] == [d2]
    with pytest.raises(ValueError, match="Upiši masu ili dodaj dokument."):
        db.set_weight(ivan, today)
    with pytest.raises(ValueError, match="not a file name"):
        db.set_weight(ivan, today, None, file="../etc/passwd")


def test_documents_saved_for_one_day_at_once_leave_one_and_name_every_other():
    """Six documents filed to one day at once (db.set_weight, as six uploads
    landing together): under the member's row lock they take turns, so one
    entry is left, holding one of them, and every other name comes back to
    exactly one caller as the document it replaced, for its file to go: no
    file is left behind, none is named twice, no save fails."""
    ivan = make_user("ivan@test.local")
    day = config.today()
    names = [f"sastav-{ivan}-{day:%Y%m%d}-{k:016x}.pdf" for k in range(6)]
    replaced, errors, start = [], [], threading.Barrier(6)

    def file(name: str) -> None:
        start.wait()
        try:
            replaced.append(db.set_weight(ivan, day, None, file=name, file_name="InBody.pdf"))
        except Exception as err:                       # an IntegrityError here would be the race lost
            errors.append(repr(err))

    threads = [threading.Thread(target=file, args=(n,)) for n in names]
    for th in threads: th.start()
    for th in threads: th.join()
    rows = db.weights(ivan)
    assert errors == [] and len(rows) == 1 and rows[0].kg is None
    olds = [r for r in replaced if r is not None]
    assert replaced.count(None) == 1 and len(olds) == 5 and sorted(olds + [rows[0].file]) == sorted(names)


def test_sixty_body_documents_at_most_and_the_rest_of_the_card_still_saves():
    """POST /karton/masa took an entry a day back to 2020, each with a
    document of up to 15 MB: about 37 GB an account (6.12.2026, the second
    security review). At most db.MAX_WEIGHT_FILES (60) of a member's
    entries hold a document: a document for a day whose entry holds none,
    past them, is refused before a byte is stored ("Najviše 60 dokumenata —
    obriši neki stariji pa dodaj novi."), its mass and height with it; a
    day's document replaced, a mass alone and the height alone still save.
    One deleted, a new one goes."""
    ivan = make_user("ivan@test.local")
    ci = client_for("ivan@test.local")
    today = config.today()
    days = [today - timedelta(days=k + 1) for k in range(60)]
    for k, day in enumerate(days):
        db.set_weight(ivan, day, None, file=f"sastav-{ivan}-{day:%Y%m%d}-{k:016x}.pdf", file_name="InBody.pdf")
    full = "Najviše 60 dokumenata — obriši neki stariji pa dodaj novi."
    assert db.MAX_WEIGHT_FILES == 60 and db.TOO_MANY_WEIGHT_FILES == full
    pdf = ("InBody.pdf", PDF, "application/pdf")

    def send(day: date, kg: str = "", doc: tuple | None = None, **form):
        return ci.post("/karton/masa", data={"kg": kg, "day": day.isoformat(), **form},
                       files={"dokument": doc or ("", b"", "application/octet-stream")}, follow_redirects=False)

    def with_documents() -> int:
        return sum(w.file is not None for w in db.weights(ivan))

    assert location(send(today, doc=pdf)) == f"/karton?error={full}#masa"
    assert location(send(today, "80", doc=pdf, visina="180", visina_polje="1")) == f"/karton?error={full}#masa"
    assert len(db.weights(ivan)) == 60 and stored_files() == [] and db.get_user(ivan).height_cm is None
    assert location(send(days[0], doc=pdf)) == "/karton?ok=Dokument je spremljen.#masa"      # a day's replaced
    assert location(send(today, "80")) == "/karton?ok=Masa je spremljena.#masa"               # a mass alone
    assert location(send(today, doc=pdf)) == f"/karton?error={full}#masa"                      # its day holds none
    r = ci.post("/karton/masa", data={"visina": "180", "visina_polje": "1"}, follow_redirects=False)
    assert location(r) == "/karton?ok=Visina je spremljena.#masa" and db.get_user(ivan).height_cm == 180
    assert with_documents() == 60 and len(stored_files()) == 1
    with pytest.raises(ValueError, match=full):
        db.set_weight(ivan, today, None, file=f"sastav-{ivan}-{today:%Y%m%d}-{99:016x}.pdf")
    oldest = db.weights(ivan)[-1]
    assert location(ci.post(f"/karton/masa/{oldest.id}/obrisi", follow_redirects=False)) == "/karton?ok=Unos je obrisan.#masa"
    assert location(send(today, doc=pdf)) == "/karton?ok=Dokument je spremljen.#masa"
    entry = next(w for w in db.weights(ivan) if w.measured_on == today)
    assert entry.kg == Decimal("80.0") and entry.file is not None and with_documents() == 60


def test_sixty_body_documents_at_most_even_when_they_come_at_once():
    """Filed at 59 by six saves at once, each a document for a day of its
    own (db.set_weight, as six uploads landing together, each on a
    connection of its own): under the member's row lock they take turns,
    one is the sixtieth and every other is refused (TOO_MANY_WEIGHT_FILES),
    never sixty-one; three rounds, back to 59 after each."""
    ivan = make_user("ivan@test.local")
    today = config.today()
    for k in range(59):
        day = today - timedelta(days=k + 10)
        db.set_weight(ivan, day, None, file=f"sastav-{ivan}-{day:%Y%m%d}-{k:016x}.pdf")
    for round_ in range(3):
        added, refused_with, start = [], [], threading.Barrier(6)

        def file(k: int) -> None:
            day = today - timedelta(days=k)
            start.wait()
            try:
                db.set_weight(ivan, day, None, file=f"sastav-{ivan}-{day:%Y%m%d}-{100 * (round_ + 1) + k:016x}.pdf")
                added.append(day)
            except ValueError as err:
                refused_with.append(str(err))

        threads = [threading.Thread(target=file, args=(k,)) for k in range(6)]
        for th in threads: th.start()
        for th in threads: th.join()
        assert len(added) == 1 and refused_with == [db.TOO_MANY_WEIGHT_FILES] * 5, (round_, added, refused_with)
        assert sum(w.file is not None for w in db.weights(ivan)) == 60, round_
        if round_ < 2:
            db.delete_weight(next(w.id for w in db.weights(ivan) if w.measured_on == added[0]), ivan)   # 59 again


def test_media_serves_every_karton_file_to_its_member_and_staff_only(monkeypatch):
    """/media/<a karton file> since 25.11.2026 (db.file_owner: a progress
    photo, a document under the limitations, a PDF or an image, and a
    document of "Tjelesna kompozicija"): the member whose file it is and
    staff (a trainer, the owner) 200, another member 403, a guest 303 to
    log in; typed by the stored name (a PDF application/pdf, an image
    image/jpeg), Cache-Control private, X-Content-Type-Options nosniff, and
    a PDF inline under its stored name (no header carries the name he
    typed). Under R2 the member and staff get the 307 to the presigned
    link, private; another member is still 403."""
    ivan = make_user("ivan@test.local", plans=("grupni",))                    # to upload with (6.12.2026)
    make_user("ana@test.local")
    make_user("trener@test.local", plans=())                                       # the owner (OWNER_EMAIL)
    make_user("amir@test.local", is_trainer=True, plans=())
    ci = client_for("ivan@test.local")
    month = config.today().replace(day=1)
    ci.post("/karton/slika", data={"mjesec": month.strftime("%Y-%m")}, files={"slika": ("a.jpg", picture(400, 300), "image/jpeg")})
    send_doc(ci, PDF, "nalaz.pdf", naziv="Tajni nalaz")
    send_doc(ci, picture(500, 400), "sken.png", "image/png")
    ci.post("/karton/masa", data={"day": config.today().isoformat()}, files={"dokument": ("InBody.pdf", PDF, "application/pdf")})
    names = {"photo": db.photos(ivan)[0].image, "pdf": next(d.file for d in db.limitation_files(ivan) if d.is_pdf),
             "image": next(d.file for d in db.limitation_files(ivan) if not d.is_pdf), "body": db.weights(ivan)[0].file}
    assert all(db.file_owner(n) == ivan for n in names.values()) and db.file_owner("nalaz-0-0000000000000000.pdf") is None
    for kind, name in names.items():
        pdf = name.endswith(".pdf")
        body = (config.MEDIA_DIR / name).read_bytes()
        for who in ("ivan@test.local", "trener@test.local", "amir@test.local"):
            r = client_for(who).get(f"/media/{name}")
            assert r.status_code == 200 and r.content == body, (kind, who)
            assert r.headers["content-type"] == ("application/pdf" if pdf else "image/jpeg"), (kind, who)
            assert r.headers["cache-control"] == "private" and r.headers["x-content-type-options"] == "nosniff", (kind, who)
            if pdf:
                assert r.headers["content-disposition"] == f'inline; filename="{name}"', (kind, who)
                assert "Tajni" not in str(r.headers)
            else:
                assert "content-disposition" not in r.headers, (kind, who)
        assert client_for("ana@test.local").get(f"/media/{name}").status_code == 403, kind
        r = TestClient(app).get(f"/media/{name}", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login", kind
    monkeypatch.setattr(storage, "r2_enabled", lambda: True)
    monkeypatch.setattr(storage, "presigned_url", lambda n, expires_s=600: f"https://r2.example/{n}?sig=1")
    for name in names.values():
        for who in ("ivan@test.local", "amir@test.local"):
            r = client_for(who).get(f"/media/{name}", follow_redirects=False)
            assert r.status_code == 307 and r.headers["location"] == f"https://r2.example/{name}?sig=1", (name, who)
            assert r.headers["cache-control"] == "private", (name, who)
        assert client_for("ana@test.local").get(f"/media/{name}", follow_redirects=False).status_code == 403, name


def a_termin(uid: int, title: str, days_ago: int) -> int:
    """A finished termin of `title` uid was booked into, days ago; its id."""
    sid = db.add_oneoff_session(title, datetime.now(config.TZ) - timedelta(days=days_ago), 60, 8, None)
    with db.session_scope() as s:
        s.add(Booking(user_id=uid, session_id=sid))
    return sid


def a_pass(uid: int, pid: int, did: int, saves: list[tuple], days_ago: int) -> int:
    """A finished online pass of uid's through day did, started days ago:
    each save (the item, the sets, the similar exercise swapped in or
    None) as the player makes it. Its id."""
    log = db.start_pass(uid, db.get_program(pid), db.get_day(did))
    for item_id, sets, swap in saves:
        item = db.get_day_item(item_id)
        if swap:
            db.swap_exercise(log.id, uid, item, swap)
        db.save_sets(log.id, uid, item, sets, db.exercise(swap or item.exercise_id))
    db.finish_pass(log.id, uid, 6, None, "")
    with db.engine.begin() as conn:
        conn.execute(sa_text("UPDATE workout_logs SET started_at = started_at - make_interval(days => :d), "
                             "finished_at = finished_at - make_interval(days => :d) WHERE id = :i"),
                     {"d": days_ago, "i": log.id})
    return log.id


def history_world() -> tuple[int, int, dict[str, int]]:
    """ivan's trainings for the history's tests (ana's, a client's too): a
    termin "Snaga" 10 days ago (Potisak s klupe twice, 6 × 90 and 8 × 80,
    then 5 × 95; Iskorak 10 × 20), a training outside a termin 6 days ago
    (Zgibovi 9, Potisak s klupe 6 × 92,5), two online passes of "Trening 1"
    4 and 2 days ago (Goblet čučanj 10 × 20 and Plank 40 s; then Goblet
    swapped for Prednji čučanj 8 × 30 and Plank 45 s); ana's training
    (Potisak 5 × 150). Then Potisak is renamed and Iskorak deleted from the
    library. (ivan, ana, the exercises' ids)."""
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    ex = library("Potisak s klupe", "Iskorak", "Zgibovi", "Goblet čučanj", "Prednji čučanj", "Plank")
    legacy_osvrt(ivan, a_termin(ivan, "Snaga", 10), 7, None, "", sets=[
        logged(ex["Potisak s klupe"], "Potisak s klupe", (6, 90), (8, 80)), logged(ex["Iskorak"], "Iskorak", (10, 20)),
        logged(ex["Potisak s klupe"], "Potisak s klupe", (5, 95))])
    legacy_training(ivan, config.today() - timedelta(days=6), 6, "", sets=[
        logged(ex["Zgibovi"], "Zgibovi", (9, 0)), logged(ex["Potisak s klupe"], "Potisak s klupe", (6, 92.5))])
    pid = db.create_program("Online", None, "pocetna", "cijelo")
    did = db.add_day(pid)
    goblet, plank = db.add_day_item(did, ex["Goblet čučanj"], "trening"), db.add_day_item(did, ex["Plank"], "trening")
    db.update_day_item(plank, "trening", 2, None, 40, None, None, "")
    db.update_exercise(ex["Goblet čučanj"], "Goblet čučanj", "", "", "", {ex["Prednji čučanj"]})
    a_pass(ivan, pid, did, [(goblet, [{"reps": 10, "kg": 20.0}], None), (plank, [{"seconds": 40}], None)], 4)
    a_pass(ivan, pid, did, [(goblet, [{"reps": 8, "kg": 30.0}], ex["Prednji čučanj"]), (plank, [{"seconds": 45}], None)], 2)
    legacy_training(ana, config.today(), 9, "", sets=[logged(ex["Potisak s klupe"], "Potisak s klupe", (5, 150))])
    db.update_exercise(ex["Potisak s klupe"], "Potisak s klupe (šipka)", "", "", "")
    db.delete_exercise(ex["Iskorak"])
    return ivan, ana, ex


def test_logged_exercises_and_an_exercises_history():
    """db.logged_exercises and db.exercise_history (25.11.2026) read what
    the maxes read: a termin's osvrt (where: the termin's title), a training
    outside a termin ("Trening") and the finished online
    passes (where: the day's label as the pass keeps it; a swapped exercise
    under the swap, never the plan's), never another member's. Each
    exercise once, in the alphabet's order, named by the library now
    (renamed: the new name) or, deleted, by the name it was logged under;
    `times` the trainings that hold it (logged twice in one training: once,
    its sets in one row, in the order logged), `last_on` its newest day. A
    history newest first, each its day, source, where and sets as the
    history prints them ("6 × 92,5 kg", "9", "45 s"); none for an exercise
    he never logged."""
    ivan, ana, ex = history_world()
    today = config.today()
    ago = lambda n: today - timedelta(days=n)                                     # noqa: E731
    assert [(e.name, e.exercise_id, e.times, e.last_on) for e in db.logged_exercises(ivan)] == [
        ("Goblet čučanj", ex["Goblet čučanj"], 1, ago(4)), ("Iskorak", ex["Iskorak"], 1, ago(10)),
        ("Plank", ex["Plank"], 2, ago(2)), ("Potisak s klupe (šipka)", ex["Potisak s klupe"], 2, ago(6)),
        ("Prednji čučanj", ex["Prednji čučanj"], 1, ago(2)), ("Zgibovi", ex["Zgibovi"], 1, ago(6))]
    assert [(e.name, e.times) for e in db.logged_exercises(ana)] == [("Potisak s klupe (šipka)", 1)]

    def history(uid: int, name: str) -> list[tuple]:
        return [(d.on, d.source, d.source_text, d.where, list(d.sets)) for d in db.exercise_history(uid, ex[name])]

    assert history(ivan, "Potisak s klupe") == [
        (ago(6), "gym", "dvorana", "Trening", ["6 × 92,5 kg"]),
        (ago(10), "gym", "dvorana", "Snaga", ["6 × 90 kg", "8 × 80 kg", "5 × 95 kg"])]
    assert history(ivan, "Plank") == [(ago(2), "online", "online", "Trening 1", ["45 s"]),
                                      (ago(4), "online", "online", "Trening 1", ["40 s"])]
    assert history(ivan, "Goblet čučanj") == [(ago(4), "online", "online", "Trening 1", ["10 × 20 kg"])]   # not the swap's
    assert history(ivan, "Prednji čučanj") == [(ago(2), "online", "online", "Trening 1", ["8 × 30 kg"])]
    assert history(ivan, "Zgibovi") == [(ago(6), "gym", "dvorana", "Trening", ["9"])]
    assert history(ivan, "Iskorak") == [(ago(10), "gym", "dvorana", "Snaga", ["10 × 20 kg"])]       # deleted: still his
    assert history(ana, "Potisak s klupe") == [(today, "gym", "dvorana", "Trening", ["5 × 150 kg"])]
    assert db.exercise_history(ivan, 999999) == [] and db.exercise_history(ana, ex["Plank"]) == []
    assert [len(db.exercise_history(ivan, e.exercise_id)) for e in db.logged_exercises(ivan)] == \
        [e.times for e in db.logged_exercises(ivan)]                                    # times: the rows of its history


def hist_card(page: str) -> str:
    """"Povijest vježbe", its texts' spans unwrapped."""
    return bare(page.split('<section class="card hist" id="povijest-vjezbe"')[1].split("</section>")[0])


def test_the_history_card_on_the_three_views():
    """"Povijest vježbe" (25.11.2026), right after the maxes, on the
    member's own karton, a staff member's own and the trainer's view of a
    client: a GET form to that karton (back at the card), the exercises it
    holds as a native select's options (the script's combobox reads
    #hx-json: [id, name, "2× · zadnji put …"]), and "Prikaži". With
    ?vjezba=<id>: the exercise's name, "Zadnji put: … · dvorana" and that
    time's sets, its estimated max ("Procjena maksimuma: 111 kg", the maxes'
    own number), then every time, newest first, the newest ten and the rest
    under "prikaži sve". An id the karton does not hold (another member's
    exercise, a word): "Ta vježba nije u ovom kartonu."; nothing logged:
    "Još nema upisanih vježbi." and no form. A client never reaches another
    member's karton. Each maxes row's name links to its history. Since
    6.12.2026 the picker's ✕ (the owner: "There has to be an x here to
    remove the selected exercise and remove the current view"): a link to
    the karton with no ?vjezba, back at the card, hidden while nothing is
    picked."""
    ivan, ana, ex = history_world()
    amir = make_user("amir@test.local", is_trainer=True, plans=())
    make_user("trener@test.local", plans=())                    # the owner, staff: the trainer's view is his too
    ci, ct = client_for("ivan@test.local"), client_for("trener@test.local")
    today = config.today()
    ago = lambda n: (today - timedelta(days=n)).strftime("%-d.%-m.%Y.")          # noqa: E731
    for c, path in ((ci, "/karton"), (ct, f"/karton/{ivan}")):
        page = c.get(path).text
        assert page.index('class="card maxes"') < page.index('id="povijest-vjezbe"') < page.index('class="card termini"')
        hc = hist_card(page)
        assert '<h2 id="hist-h">Povijest vježbe</h2>' in hc
        assert f'<form class="hx-form" method="get" action="{path}#povijest-vjezbe">' in hc
        assert '<label for="hx-ex">Vježba</label>' in hc and '<select id="hx-ex" name="vjezba" data-chosen="">' in hc
        assert re.findall(r'<option value="(\d+)">([^<]*)</option>', hc) == [
            (str(e.exercise_id), e.name) for e in db.logged_exercises(ivan)]
        assert '<button type="submit" class="btn-sm btn-signal">Prikaži</button>' in hc and 'class="hx"' not in hc
        x = f'<a class="k-x hx-clear" href="{path}#povijest-vjezbe" aria-label="Makni odabranu vježbu"'
        assert f"{x} hidden>✕</a>" in hc                                            # nothing picked: no ✕
        rows = json.loads(hc.split('<script type="application/json" id="hx-json">')[1].split("</script>")[0])
        assert rows[2] == [ex["Plank"], "Plank", f"2× · zadnji put {ago(2)}"] and len(rows) == 6
        assert [(a, b) for a, b, _ in rows] == [(e.exercise_id, e.name) for e in db.logged_exercises(ivan)]
        for m in db.estimated_maxes(ivan):                                            # the maxes link here
            assert f'<a class="tlink" href="?vjezba={m.exercise_id}#povijest-vjezbe">' in maxes_section(page)

        hc = hist_card(c.get(f"{path}?vjezba={ex['Potisak s klupe']}").text)
        assert f'data-chosen="{ex["Potisak s klupe"]}"' in hc and f"{x}>✕</a>" in hc   # picked: its ✕
        assert f'<option value="{ex["Potisak s klupe"]}" selected>Potisak s klupe (šipka)</option>' in hc
        assert '<h3 class="hx-name">Potisak s klupe (šipka)</h3>' in hc
        assert f'<p class="hx-last">Zadnji put: {ago(6)} · dvorana</p>' in hc
        assert '<p class="hx-sets"><span class="set">6 × 92,5 kg</span></p>' in hc
        max_line = next(m.value_text for m in db.estimated_maxes(ivan) if m.exercise_id == ex["Potisak s klupe"])
        assert max_line == "111 kg"                                                     # 92,5 × 6, its best set
        assert '<p class="hx-max">Procjena maksimuma: <strong>111 kg</strong></p>' in hc
        assert [text_of(li) for li in re.findall(r"<li>(.*?)</li>", hc, re.S)] == [
            f"{ago(6)} dvorana · Trening 6 × 92,5 kg",
            f"{ago(10)} dvorana · Snaga 6 × 90 kg · 8 × 80 kg · 5 × 95 kg"]
        assert "<details" not in hc
        hc = hist_card(c.get(f"{path}?vjezba={ex['Plank']}").text)                    # timed: no max
        assert '<p class="hx-last">Zadnji put: ' + ago(2) + " · online</p>" in hc and "hx-max" not in hc
        for bad in ("999999", "abc", "0", "-1", "9" * 5000, str(ex["Iskorak"] + 1000)):
            hc = hist_card(c.get(f"{path}?vjezba={bad}").text)
            assert '<p class="kc-empty">Ta vježba nije u ovom kartonu.</p>' in hc and 'class="hx"' not in hc, bad
            assert f"{x}>✕</a>" in hc, bad
            assert '<form class="hx-form"' in hc
    hc = hist_card(client_for("ana@test.local").get(f"/karton?vjezba={ex['Plank']}").text)   # his exercise, her karton
    assert '<p class="kc-empty">Ta vježba nije u ovom kartonu.</p>' in hc
    assert ci.get(f"/karton/{ana}?vjezba={ex['Potisak s klupe']}").status_code == 403         # never another's karton

    for k in range(12):                                         # twelve trainings more: ten shown, the rest folded
        legacy_training(ivan, today - timedelta(days=20 + k), 5, "", sets=[logged(ex["Zgibovi"], "Zgibovi", (k + 1, 0))])
    hc = hist_card(ci.get(f"/karton?vjezba={ex['Zgibovi']}").text)
    shown, folded = hc.split('<details class="sets"><summary>prikaži sve</summary>')
    assert len(re.findall(r"<li>", shown)) == 10 and len(re.findall(r"<li>", folded)) == 3
    assert text_of(re.findall(r"<li>(.*?)</li>", folded, re.S)[-1]) == f"{(today - timedelta(days=31)).strftime('%-d.%-m.%Y.')} dvorana · Trening 12"

    hc = hist_card(client_for("amir@test.local").get("/karton").text)                 # a staff member's own: nothing yet
    assert '<p class="kc-empty">Još nema upisanih vježbi.</p>' in hc and "<form" not in hc and "hx-json" not in hc
    legacy_training(amir, today, 6, "", sets=[logged(ex["Plank"], "Plank", (3, 0))])
    hc = hist_card(client_for("amir@test.local").get(f"/karton?vjezba={ex['Plank']}").text)
    assert '<form class="hx-form" method="get" action="/karton#povijest-vjezbe">' in hc
    assert f'<p class="hx-last">Zadnji put: {today.strftime("%-d.%-m.%Y.")} · dvorana</p>' in hc


# ---------- the migration ----------

def _migration(file: str):
    path = pathlib.Path(__file__).parents[1] / "alembic" / "versions" / file
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def _run(step) -> None:
    """A revision's upgrade() or downgrade(), run for real on qmt_test."""
    with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        step()


def _schema_diffs(table: str) -> list:
    """What compare_metadata finds between qmt_test and the models about one table."""
    from alembic.autogenerate import compare_metadata

    def about(d):
        d = d[0] if isinstance(d, list) else d
        kind, obj = d[0], d[1]
        if kind.startswith("modify_") or kind in ("add_column", "remove_column"):
            return d[2]
        if kind in ("add_table", "remove_table"):
            return obj.name
        if kind in ("add_fk", "remove_fk"):
            return obj.parent.name
        return obj.table.name

    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    return [d for d in diffs if about(d) == table]


def _columns() -> dict[str, dict]:
    return {c["name"]: c for c in sa_inspect(db.engine).get_columns("training_logs")}


# the karton's documents (25.11.2026): limitation_files, a weight's document
DOCUMENTS = "2b7e4c9a61d3_karton_documents.py"


def test_the_sets_migration_adds_the_column_and_takes_it_away():
    """f43e976906a1, run on qmt_test as before it (training_logs without
    sets, an osvrt in it): the column as the model has it, Text, NOT NULL,
    '[]' by default; the osvrt already there has an empty log, a row
    inserted without one too, and a log is stored; downgrade drops the
    column, the osvrt staying, and a second upgrade adds it again, empty."""
    mig = _migration("f43e976906a1_training_logs_sets.py")
    assert (mig.revision, mig.down_revision) == ("f43e976906a1", "dc22ce1ed7e6")
    ivan = make_user("ivan@test.local")
    ex = library("Potisak s klupe")
    log_id = legacy_training(ivan, date(2026, 11, 20), 6, "Prije.")
    with db.engine.begin() as conn:                                          # the table as before the revision
        conn.execute(sa_text("ALTER TABLE training_logs DROP COLUMN sets"))
    assert "sets" not in _columns()
    _run(mig.upgrade)
    assert _schema_diffs("training_logs") == []
    col = _columns()["sets"]
    assert not col["nullable"] and col["default"] == "'[]'::text"
    assert stored(ivan) == [(None, date(2026, 11, 20), 6, None, "Prije.", [])]
    with db.engine.begin() as conn:                                          # its default, a row as bare as can be
        assert conn.execute(sa_text("INSERT INTO training_logs (user_id, date, note) VALUES (:u, '2026-11-21', '') "
                                    "RETURNING sets"), {"u": ivan}).scalar_one() == "[]"
    with db.engine.begin() as conn:                                          # a log stored (its form went 26.11.2026)
        conn.execute(sa_text("UPDATE training_logs SET sets = :s WHERE id = :i"),
                     {"s": json.dumps([logged(ex["Potisak s klupe"], "Potisak s klupe", (6, 90))]), "i": log_id})
    assert db.estimated_maxes(ivan)[0].value == 108.0
    _run(mig.downgrade)
    assert "sets" not in _columns()
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT effort, note FROM training_logs WHERE id = :i"), {"i": log_id}).one() == (6, "Prije.")
    _run(mig.upgrade)
    assert _schema_diffs("training_logs") == [] and [x[5] for x in stored(ivan)] == [[], []]


def test_the_body_migration_adds_the_columns_and_the_tables_and_takes_them_away():
    """0401f7fb9861, run on qmt_test as before it (users without height_cm
    and limitations, neither table, members in it): the columns and the
    tables as the models have them (users.height_cm SmallInteger NULL,
    users.limitations Text NOT NULL '' by default; weights and
    progress_photos), the members already there with no height and an empty
    text. In SQL: one value a day and one photo a month (a second row is
    refused), another day, month or member is a row of its own, and a
    member's rows go with him. Downgrade takes the tables and the columns
    away, the members staying; a second upgrade brings them back, empty.
    The documents' revision (2b7e4c9a61d3, 25.11.2026) runs on top each way:
    weights is the model's only with it."""
    mig = _migration("0401f7fb9861_karton_body_and_photos.py")
    assert (mig.revision, mig.down_revision) == ("0401f7fb9861", "f43e976906a1")
    docs = _migration(DOCUMENTS)
    ivan = make_user("ivan@test.local")
    ana = make_user("ana@test.local", plans=())
    with db.engine.begin() as conn:                                          # the schema as before the revision
        conn.execute(sa_text("DROP TABLE limitation_files"))                 # (2b7e4c9a61d3's: made again on top)
        conn.execute(sa_text("DROP TABLE progress_photos"))
        conn.execute(sa_text("DROP TABLE weights"))
        conn.execute(sa_text("ALTER TABLE users DROP COLUMN height_cm, DROP COLUMN limitations"))
    assert not {"weights", "progress_photos"} & set(sa_inspect(db.engine).get_table_names())
    _run(mig.upgrade)
    _run(docs.upgrade)
    for table in ("users", "weights", "progress_photos"):
        assert _schema_diffs(table) == [], table
    cols = {c["name"]: c for c in sa_inspect(db.engine).get_columns("users")}
    assert cols["height_cm"]["nullable"] and str(cols["height_cm"]["type"]) == "SMALLINT"
    assert not cols["limitations"]["nullable"] and cols["limitations"]["default"] == "''::text"
    assert {t: {(u["name"], tuple(u["column_names"])) for u in sa_inspect(db.engine).get_unique_constraints(t)}
            for t in ("weights", "progress_photos")} == {"weights": {("uq_weights_user_day", ("user_id", "measured_on"))},
                                                         "progress_photos": {("uq_progress_photos_user_month", ("user_id", "month"))}}
    with db.engine.begin() as conn:
        assert conn.execute(sa_text("SELECT height_cm, limitations FROM users WHERE id = :i"), {"i": ivan}).one() == (None, "")
        conn.execute(sa_text("INSERT INTO weights (user_id, measured_on, kg) VALUES (:i, '2026-11-12', 82.5), "
                             "(:i, '2026-11-13', 82.4), (:a, '2026-11-12', 61)"), {"i": ivan, "a": ana})
        conn.execute(sa_text("INSERT INTO progress_photos (user_id, month, image) VALUES (:i, '2026-11-01', 'a.jpg'), "
                             "(:i, '2026-10-01', 'b.jpg'), (:a, '2026-11-01', 'c.jpg')"), {"i": ivan, "a": ana})
    for sql in ("INSERT INTO weights (user_id, measured_on, kg) VALUES (:i, '2026-11-12', 80)",
                "INSERT INTO progress_photos (user_id, month, image) VALUES (:i, '2026-11-01', 'd.jpg')"):
        with pytest.raises(IntegrityError):
            with db.engine.begin() as conn:
                conn.execute(sa_text(sql), {"i": ivan})
    assert [(w.measured_on, w.kg, w.kg_text) for w in db.weights(ivan)] == [(date(2026, 11, 13), Decimal("82.4"), "82,4"),
                                                                            (date(2026, 11, 12), Decimal("82.5"), "82,5")]
    with db.engine.begin() as conn:                                          # a member's rows go with him
        conn.execute(sa_text("DELETE FROM users WHERE id = :a"), {"a": ana})
        assert conn.execute(sa_text("SELECT count(*) FROM weights WHERE user_id = :a"), {"a": ana}).scalar_one() == 0
        assert conn.execute(sa_text("SELECT count(*) FROM progress_photos WHERE user_id = :a"), {"a": ana}).scalar_one() == 0
    _run(docs.downgrade)
    _run(mig.downgrade)
    assert not {"weights", "progress_photos"} & set(sa_inspect(db.engine).get_table_names())
    assert not {"height_cm", "limitations"} & {c["name"] for c in sa_inspect(db.engine).get_columns("users")}
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT email FROM users WHERE id = :i"), {"i": ivan}).scalar_one() == "ivan@test.local"
    _run(mig.upgrade)
    _run(docs.upgrade)
    for table in ("users", "weights", "progress_photos"):
        assert _schema_diffs(table) == [], table
    assert db.weights(ivan) == [] and db.photos(ivan) == [] and db.get_user(ivan).limitations == ""


def test_the_documents_migration_makes_the_mass_optional_and_takes_it_back():
    """2b7e4c9a61d3 (25.11.2026), run on qmt_test as before it (weights
    with kg NOT NULL and no document, no limitation_files, a weight in it):
    the table and the weights' two columns and CHECK as the models have
    them; the weight already there keeps its mass, no document, file_name
    ''. In SQL an entry with neither a mass nor a document is refused
    (ck_weights_kg_or_file); a member's documents go with him. Downgrade
    deletes the entry with no mass (its file stays in storage: the
    migration touches no file), keeps the one with a mass (its document's
    name gone with the column), drops the table and the columns, kg NOT
    NULL again; a second upgrade brings them back, the masses as they
    were."""
    mig = _migration(DOCUMENTS)
    assert (mig.revision, mig.down_revision) == ("2b7e4c9a61d3", "fc1840b0a981")
    ivan = make_user("ivan@test.local")
    ana = make_user("ana@test.local", plans=())
    with db.engine.begin() as conn:                                          # the schema as before the revision
        conn.execute(sa_text("DROP TABLE limitation_files"))
        conn.execute(sa_text("ALTER TABLE weights DROP CONSTRAINT ck_weights_kg_or_file, DROP COLUMN file, "
                             "DROP COLUMN file_name, ALTER COLUMN kg SET NOT NULL"))
        conn.execute(sa_text("INSERT INTO weights (user_id, measured_on, kg) VALUES (:i, '2026-11-12', 82.5)"), {"i": ivan})
    assert "limitation_files" not in sa_inspect(db.engine).get_table_names()
    _run(mig.upgrade)
    for table in ("weights", "limitation_files"):
        assert _schema_diffs(table) == [], table
    cols = {c["name"]: c for c in sa_inspect(db.engine).get_columns("weights")}
    assert cols["kg"]["nullable"] and cols["file"]["nullable"] and not cols["file_name"]["nullable"]
    assert "ck_weights_kg_or_file" in {c["name"] for c in sa_inspect(db.engine).get_check_constraints("weights")}
    assert [i["column_names"] for i in sa_inspect(db.engine).get_indexes("limitation_files")] == [["user_id"]]
    assert [(w.measured_on, w.kg, w.file, w.file_name) for w in db.weights(ivan)] == [
        (date(2026, 11, 12), Decimal("82.5"), None, "")]
    with pytest.raises(IntegrityError, match="ck_weights_kg_or_file"):
        with db.engine.begin() as conn:
            conn.execute(sa_text("INSERT INTO weights (user_id, measured_on) VALUES (:i, '2026-11-13')"), {"i": ivan})
    db.set_weight(ivan, date(2026, 11, 14), None, file=f"sastav-{ivan}-20261114-0123456789abcdef.pdf", file_name="InBody.pdf")
    db.set_weight(ivan, date(2026, 11, 12), None, file=f"sastav-{ivan}-20261112-0123456789abcdef.pdf", file_name="Vaga.pdf")
    db.add_limitation_file(ivan, f"nalaz-{ivan}-0123456789abcdef.pdf", "Nalaz")
    db.add_limitation_file(ana, f"nalaz-{ana}-0123456789abcdef.pdf", "Njen")
    assert [(w.measured_on, w.kg, w.file_name) for w in db.weights(ivan)] == [
        (date(2026, 11, 14), None, "InBody.pdf"), (date(2026, 11, 12), Decimal("82.5"), "Vaga.pdf")]
    with db.engine.begin() as conn:                                          # a member's documents go with him
        conn.execute(sa_text("DELETE FROM users WHERE id = :a"), {"a": ana})
        assert conn.execute(sa_text("SELECT count(*) FROM limitation_files WHERE user_id = :a"), {"a": ana}).scalar_one() == 0
    _run(mig.downgrade)
    assert "limitation_files" not in sa_inspect(db.engine).get_table_names()
    cols = {c["name"]: c for c in sa_inspect(db.engine).get_columns("weights")}
    assert not {"file", "file_name"} & set(cols) and not cols["kg"]["nullable"]
    with db.engine.connect() as conn:                                        # the document alone is gone, the mass stays
        assert conn.execute(sa_text("SELECT measured_on, kg FROM weights WHERE user_id = :i"), {"i": ivan}).all() == [
            (date(2026, 11, 12), Decimal("82.5"))]
    _run(mig.upgrade)
    for table in ("weights", "limitation_files"):
        assert _schema_diffs(table) == [], table
    assert [(w.measured_on, w.kg, w.file, w.file_name) for w in db.weights(ivan)] == [
        (date(2026, 11, 12), Decimal("82.5"), None, "")]
    assert db.limitation_files(ivan) == []


# ---------- one read where one is enough (29.11.2026) ----------

def _counted(c: TestClient, path: str) -> tuple[int, str]:
    """(how many statements the database ran for one GET, the page): every
    cursor execute of the engine counted (SQLAlchemy's
    before_cursor_execute), the page asked for once."""
    from sqlalchemy import event

    n = [0]

    def count(conn, cursor, statement, parameters, context, executemany):
        n[0] += 1

    event.listen(db.engine, "before_cursor_execute", count)
    try:
        r = c.get(path)
    finally:
        event.remove(db.engine, "before_cursor_execute", count)
    assert r.status_code == 200, path
    return n[0], r.text


def _member_with_a_record() -> tuple[int, int]:
    """ivan with grupni and online, a termin booked next week, a gym
    training with a saved set and a finished online pass of the same
    exercise: (his id, the exercise's)."""
    ivan = make_user("ivan@test.local", plans=("grupni", "online"))
    sid = db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) + timedelta(days=3), 60, 8, None)
    db.book(ivan, sid)
    goblet = db.create_exercise("Goblet čučanj")
    tid = db.add_gym_outside(ivan, config.today())
    bid = db.add_gym_block(tid, ivan, "stanica")
    db.set_gym_station(bid, ivan, goblet, 3, 10)
    db.save_gym_done(bid, ivan, [{"reps": 10, "kg": 20.0}])
    return ivan, goblet


def test_a_members_page_reads_his_plans_once(monkeypatch):
    """A member's page reads his membership rows once (29.11.2026): _ctx's
    two tabs (Dvoranski treninzi, Online treninzi) and his avatar's status
    from one read, /raspored's plans the same one (its bookable kinds
    derived from them, no read of their own), his karton's questionnaire
    card and its title's status too. Counted: his first /raspored after the
    login went from 12 statements to 8 (five reads of his plans to one; the
    week of his termin, so the same on every weekday: a week with none of
    it asks for no bookings, one statement fewer), /karton from 26 to 20
    (four to one, and his sets read once, the next test), with ?vjezba=
    from 29 to 20. Since 1.12.2026 the raspored's are 9: whether he filled
    the questionnaire. And 2 more, his uplate and extensions, in a week that
    starts before his running period, which is today's (db.paid_spans, the
    paid days' colours): from Tuesday to Thursday the week of his termin,
    three days on, does. Counted on a Monday alone, this failed on the
    Tuesday after (found 1.12.2026). And 1 more on each since 3.12.2026: the
    chat's bubble, how many of the trainer's replies he has not read."""
    ivan, goblet = _member_with_a_record()
    ci = client_for("ivan@test.local")
    termin = config.today() + timedelta(days=3)
    week = f"/raspored?week={termin}"
    past = 2 if termin - timedelta(days=termin.weekday()) < config.today() else 0
    paths = (week, "/karton", f"/karton?vjezba={goblet}")
    counts = {path: _counted(ci, path)[0] for path in paths}
    assert counts == dict(zip(paths, (10 + past, 21, 21))), counts
    reads = []
    real = db.memberships_for
    monkeypatch.setattr(db, "memberships_for", lambda uid: reads.append(uid) or real(uid))
    for path in paths:
        reads.clear()
        ci.get(path)
        assert reads == [ivan], (path, reads)


def test_a_karton_reads_the_members_sets_once(monkeypatch):
    """The karton's maxes, its history's picker and the history of the
    exercise picked each went over the member's sets (db._logged_sets),
    three reads of the same three tables; since 29.11.2026 one, read by
    _render_karton and handed to the three (their optional argument): the
    same results as each reading them itself."""
    ivan, goblet = _member_with_a_record()
    ci = client_for("ivan@test.local")
    calls = []
    real = db._logged_sets
    monkeypatch.setattr(db, "_logged_sets", lambda uid: calls.append(uid) or real(uid))
    page = ci.get(f"/karton?vjezba={goblet}").text
    assert calls == [ivan] and "Goblet čučanj" in page
    entries = real(ivan)
    assert db.estimated_maxes(ivan, entries) == db.estimated_maxes(ivan)
    assert db.logged_exercises(ivan, entries) == db.logged_exercises(ivan)
    assert db.exercise_history(ivan, goblet, entries) == db.exercise_history(ivan, goblet) != []


# ---------- in a browser, on a phone ----------

@pytest.fixture(scope="module")
def server():
    import uvicorn
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning", lifespan="off"))
    th = threading.Thread(target=srv.run, daemon=True); th.start()
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{PORT}/healthz", timeout=1).status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{PORT}"
    srv.should_exit = True; th.join(timeout=5)


OVERFLOW = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
def _phone(browser, server: str, email: str):
    """A 390px touch phone logged in as `email`: (context, page, errors)."""
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    pg = ctx.new_page(); errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(f"page error: {e}"))
    pg.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
    pg.goto(server + "/login")
    pg.evaluate("() => { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())); }")
    pg.fill("main input[name=email]", email); pg.fill("main input[name=password]", "lozinka123")
    pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
    return ctx, pg, errors


# the cards' places on the page: [top, left, width] of each (the diary's
# heading for the diary)
PLACES = """() => Object.fromEntries(['.upitnik', '#ogranicenja', '#masa', '#napredak', '.maxes', '.termini', '#osvrti'].map(s => {
  const r = document.querySelector(s).getBoundingClientRect(); return [s, [Math.round(r.top + scrollY), Math.round(r.left), Math.round(r.width)]]; }))"""


def test_the_body_cards_on_a_phone(server):
    """At 390px, touch, on ivan's karton: the cards one under the other in
    their order (25.11.2026), the upitnik block, the limitations, the
    weight, the photos, the maxes, the termini, the diary last; every card
    fits the screen. "Upiši"
    opens the weight form, the focus in Kilogrami, Datum today: 82.5 and
    Spremi, and the card says 82,5 kg and today, its history one row, the
    head line "Masa 82,5 kg (…)". "Uredi" opens the textarea, focused: two
    lines and Spremi, shown on two lines. "Dodaj fotografiju" opens the
    photo form, the focus on the file: a photo chosen and Spremi, one
    thumbnail of this month that loads through /media, the button now
    "Zamijeni ovomjesečnu". The page never scrolls sideways; no page
    errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    ivan = make_user("ivan@test.local")
    today = config.today()
    problems: list[str] = []

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx, pg, errors = _phone(browser, server, "ivan@test.local")
        pg.goto(server + "/karton"); pg.wait_for_load_state("networkidle")
        check(pg.evaluate(OVERFLOW) == 0, f"the karton overflows by {pg.evaluate(OVERFLOW)}px")
        at = pg.evaluate(PLACES)
        check(at[".upitnik"][0] < at["#ogranicenja"][0] < at["#masa"][0] < at["#napredak"][0] < at[".maxes"][0]
              < at[".termini"][0] < at["#osvrti"][0]
              and all(left >= 0 and left + width <= 390 for _, left, width in at.values()), f"the cards' places: {at}")
        # the weight
        pg.tap("#masa .kc-head .act")
        check(pg.is_visible("#masa > form.le-edit") and pg.evaluate("() => document.activeElement.id") == "ms-kg"
              and pg.input_value("#ms-day") == today.isoformat(), "Upiši: the form, its focus or its day")
        pg.fill("#ms-kg", "82.5")
        check(pg.evaluate(OVERFLOW) == 0, f"the weight form overflows by {pg.evaluate(OVERFLOW)}px")
        with pg.expect_navigation():
            pg.tap("#masa > form.le-edit button[type=submit]")
        pg.wait_for_load_state("networkidle")
        check([(w.measured_on, w.kg) for w in db.weights(ivan)] == [(today, Decimal("82.5"))], f"stored: {db.weights(ivan)}")
        check(pg.text_content("#masa .ms-val") == "82,5 kg" and pg.text_content("#masa .ms-date") == full(today)
              and pg.locator("#masa .ms-list li > span").all_text_contents() == [f"{full(today)} · 82,5 kg"],
              "the card after Spremi")
        check(pg.text_content(".k-body") == f"Masa 82,5 kg ({short(today)})", f"the head line: {pg.text_content('.k-body')}")
        check(pg.evaluate(OVERFLOW) == 0, f"the weight card overflows by {pg.evaluate(OVERFLOW)}px")
        # the limitations
        pg.tap("#ogranicenja .kc-head .act")
        check(pg.is_visible("#lim-input") and pg.evaluate("() => document.activeElement.id") == "lim-input"
              and not pg.is_visible("#ogranicenja .kc-empty"), "Uredi: the textarea, its focus, the empty line gone")
        pg.fill("#lim-input", "Bol u desnom koljenu.\nBez skokova.")
        check(pg.evaluate(OVERFLOW) == 0, f"the limitations' form overflows by {pg.evaluate(OVERFLOW)}px")
        with pg.expect_navigation():
            pg.tap("#ogranicenja button[type=submit]")
        pg.wait_for_load_state("networkidle")
        check(db.get_user(ivan).limitations == "Bol u desnom koljenu.\nBez skokova.", "the limitations stored")
        check(pg.evaluate("() => document.querySelector('#ogranicenja .lim-text').innerText") == "Bol u desnom koljenu.\nBez skokova.",
              "the limitations shown on two lines")
        # the photo
        pg.tap("#napredak .kc-head .act")
        check(pg.is_visible("#ph-file") and pg.evaluate("() => document.activeElement.id") == "ph-file"
              and pg.input_value("#ph-month") == today.strftime("%Y-%m"), "Dodaj fotografiju: the form, its focus or its month")
        check(pg.evaluate(OVERFLOW) == 0, f"the photo form overflows by {pg.evaluate(OVERFLOW)}px")
        pg.set_input_files("#ph-file", files=[{"name": "foto.jpg", "mimeType": "image/jpeg", "buffer": picture(900, 1200)}])
        with pg.expect_navigation():
            pg.tap("#napredak button[type=submit]")
        pg.wait_for_load_state("networkidle")
        pg.locator("#napredak").scroll_into_view_if_needed()
        pg.wait_for_function("() => [...document.querySelectorAll('#napredak .ph img')].every(i => i.complete)")
        thumbs = pg.evaluate("""() => [...document.querySelectorAll('#napredak .ph')].map(li => {
          const img = li.querySelector('img'), r = li.querySelector('.ph-img').getBoundingClientRect();
          return [li.querySelector('.ph-cap').textContent, img.naturalWidth > 0, Math.round(r.width), Math.round(r.height)]; })""")
        check(thumbs == [[_month_label(today.replace(day=1)), True, 120, 160]], f"the thumbnails: {thumbs}")
        check((pg.text_content("#napredak .kc-head .act") or "").strip() == "Zamijeni ovomjesečnu", "the photo button")
        check(pg.evaluate(OVERFLOW) == 0, f"the photos overflow by {pg.evaluate(OVERFLOW)}px")
        problems += errors
        ctx.close()
        browser.close()
    print("\n".join(problems))
    assert not problems, f"{len(problems)} problems, listed above"


# how much each card's content is wider than the card (0 for none), by its id
WIDER = """() => Object.fromEntries(['ogranicenja', 'masa', 'povijest-vjezbe'].map(id => {
  const el = document.getElementById(id); return [id, el.scrollWidth - el.clientWidth]; }))"""


def test_the_documents_and_the_history_on_a_phone(server):
    """At 390px, touch, on ivan's karton (25.11.2026): "Dodaj dokument"
    opens the documents' own form (the text's stays shut), the focus on the
    file: a PDF whose name is one long word and Spremi, back at the card,
    its row there (cut to 80, "PDF", today), the name wrapping inside the
    card. "Upiši" on "Tjelesna kompozicija", the focus in Kilogrami: no
    mass, yesterday, a document and Spremi: a row of the date and the link,
    the big value still the mass of before. "Povijest vježbe": "Prikaži"
    with nothing picked stays, "Odaberi vježbu s popisa." under the box; a
    tap in the picker opens its list (a row its name over "1× · zadnji put
    …"), "pot" and Enter pick, "Prikaži" goes to ?vjezba= at the card,
    which shows the exercise, its time and its max; its ✕ (6.12.2026) at
    the box's right end, a tap emptying the box and taking the view and
    ?vjezba away with no reload, typing showing it again. At 360px the same page
    with both forms open. Nothing is wider than its card, the page never
    scrolls sideways; no page errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    ivan = make_user("ivan@test.local")
    ex = library("Potisak s klupe", "Zgibovi")
    today, yday = config.today(), config.today() - timedelta(days=1)
    db.set_weight(ivan, today - timedelta(days=3), Decimal("82"))
    legacy_training(ivan, today - timedelta(days=2), 7, "", sets=[logged(ex["Potisak s klupe"], "Potisak s klupe", (6, 90))])
    long = "Nalaz_magnetske_rezonance_desnog_koljena_s_misljenjem_specijalista_ortopedije_i_preporukama.pdf"
    problems: list[str] = []

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx, pg, errors = _phone(browser, server, "ivan@test.local")
        pg.goto(server + "/karton"); pg.wait_for_load_state("networkidle")
        check(pg.evaluate(OVERFLOW) == 0, f"the karton overflows by {pg.evaluate(OVERFLOW)}px")
        # a document under the limitations
        pg.tap("#ogranicenja .kc-head button:has-text('Dodaj dokument')")
        check(pg.is_visible("#lim-docs form.le-edit") and not pg.is_visible("#lim-input")
              and pg.evaluate("() => document.activeElement.id") == "doc-file",
              "Dodaj dokument: its form, the text's shut, the focus on the file")
        pg.set_input_files("#doc-file", files=[{"name": long, "mimeType": "application/pdf", "buffer": PDF}])
        check(pg.evaluate(OVERFLOW) == 0, f"the documents' form overflows by {pg.evaluate(OVERFLOW)}px")
        with pg.expect_navigation():
            pg.tap("#lim-docs button[type=submit]")
        pg.wait_for_load_state("networkidle")
        check(pg.url.endswith("/karton?ok=Dokument%20je%20spremljen.#ogranicenja"), f"after the document: {pg.url}")
        rows = pg.locator("#lim-docs .doc-list li").all_inner_texts()
        check([r.split("\n")[:3] for r in rows] == [[long[:80], "PDF", today.strftime("%-d.%-m.%Y.")]], f"the documents: {rows}")
        name = pg.locator("#lim-docs .doc-name").bounding_box()
        box = pg.locator("#ogranicenja").bounding_box()
        check(name["x"] + name["width"] <= box["x"] + box["width"] and name["height"] > 30,
              f"the long name does not wrap inside the card: {name}, {box}")
        # a document alone in "Tjelesna kompozicija"
        pg.tap("#masa .kc-head .act")
        check(pg.evaluate("() => document.activeElement.id") == "ms-kg", "Upiši: the focus is not in Kilogrami")
        pg.fill("#ms-day", yday.isoformat())
        pg.set_input_files("#ms-doc", files=[{"name": "InBody.pdf", "mimeType": "application/pdf", "buffer": PDF}])
        check(pg.evaluate(OVERFLOW) == 0, f"the body form overflows by {pg.evaluate(OVERFLOW)}px")
        with pg.expect_navigation():
            pg.tap("#masa > form.le-edit button[type=submit]")
        pg.wait_for_load_state("networkidle")
        check(pg.locator("#masa .ms-list li > span").all_text_contents()
              == [f"{full(yday)} · InBody.pdf", f"{full(today - timedelta(days=3))} · 82 kg"]
              and pg.text_content("#masa .ms-val") == "82 kg", "the body card after the document")
        check(pg.get_attribute("#masa .ms-list a", "href") == "/media/" + db.weights(ivan)[0].file
              and pg.get_attribute("#masa .ms-list a", "target") == "_blank", "the document's link")
        # the history: nothing picked, then a pick
        pg.locator("#povijest-vjezbe").scroll_into_view_if_needed()
        url = pg.url
        pg.tap("#povijest-vjezbe button[type=submit]")
        pg.wait_for_timeout(300)
        check(pg.url == url and pg.text_content("#hx-ex-err") == "Odaberi vježbu s popisa.",
              f"Prikaži with nothing picked: {pg.url}, {pg.text_content('#hx-ex-err')!r}")
        pg.tap("#hx-ex-q")
        listed = pg.locator("#hx-ex-list [role=option]").all_inner_texts()
        check(pg.is_visible("#hx-ex-list") and [x.split("\n") for x in listed] == [
            ["Potisak s klupe", f"1× · zadnji put {(today - timedelta(days=2)).strftime('%-d.%-m.%Y.')}"]],
              f"the picker's list: {listed}")
        pg.keyboard.type("pot")
        pg.keyboard.press("Enter")
        check(pg.input_value("#hx-ex") == str(ex["Potisak s klupe"]), "pot and Enter did not pick")
        with pg.expect_navigation():
            pg.tap("#povijest-vjezbe button[type=submit]")
        pg.wait_for_load_state("networkidle")
        check(pg.url.endswith(f"/karton?vjezba={ex['Potisak s klupe']}#povijest-vjezbe"), f"Prikaži went to {pg.url}")
        check(pg.text_content("#povijest-vjezbe .hx-name") == "Potisak s klupe"
              and pg.text_content("#povijest-vjezbe .hx-max") == "Procjena maksimuma: 108 kg"
              and pg.input_value("#hx-ex-q") == "Potisak s klupe", "the history after Prikaži")
        box, x = pg.locator("#hx-ex-q").bounding_box(), pg.locator("#povijest-vjezbe .hx-clear").bounding_box()
        check(x is not None and x["width"] >= 32 and x["height"] >= 32
              and box["x"] + box["width"] - 12 <= x["x"] + x["width"] <= box["x"] + box["width"]
              and box["y"] <= x["y"] and x["y"] + x["height"] <= box["y"] + box["height"],
              f"the ✕ is not at the box's right end: {x}, {box}")
        pg.evaluate("() => { window.qmtSame = 1; }")
        pg.tap("#povijest-vjezbe .hx-clear")
        pg.wait_for_timeout(200)
        check(pg.evaluate("() => window.qmtSame") == 1 and pg.url.endswith("/karton#povijest-vjezbe")
              and pg.input_value("#hx-ex-q") == "" and pg.input_value("#hx-ex") == ""
              and pg.locator("#povijest-vjezbe .hx").count() == 0 and not pg.is_visible("#povijest-vjezbe .hx-clear"),
              f"the ✕: {pg.url}, {pg.input_value('#hx-ex-q')!r}, {pg.locator('#povijest-vjezbe .hx').count()}")
        pg.tap("#hx-ex-q"); pg.keyboard.type("pot")
        check(pg.is_visible("#povijest-vjezbe .hx-clear"), "typing does not show the ✕")
        pg.keyboard.press("Escape")
        check(pg.evaluate(OVERFLOW) == 0 and set(pg.evaluate(WIDER).values()) == {0},
              f"390px: overflow {pg.evaluate(OVERFLOW)}, wider {pg.evaluate(WIDER)}")
        problems += [f"390px {e}" for e in errors]
        ctx.close()

        ctx = browser.new_context(viewport={"width": 360, "height": 780}, has_touch=True, is_mobile=True)
        pg = ctx.new_page(); errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(server + "/login"); pg.evaluate("() => { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())); }")
        pg.fill("main input[name=email]", "ivan@test.local"); pg.fill("main input[name=password]", "lozinka123")
        pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
        pg.goto(f"{server}/karton?vjezba={ex['Potisak s klupe']}"); pg.wait_for_load_state("networkidle")
        pg.evaluate("() => { qmtToggleForm('lim-docs'); qmtToggleForm('masa'); document.activeElement.blur(); }")
        check(pg.is_visible("#lim-docs form.le-edit") and pg.is_visible("#masa > form.le-edit"), "360px: the forms shut")
        check(pg.evaluate(OVERFLOW) == 0 and set(pg.evaluate(WIDER).values()) == {0},
              f"360px: overflow {pg.evaluate(OVERFLOW)}, wider {pg.evaluate(WIDER)}")
        problems += [f"360px {e}" for e in errors]
        ctx.close()
        browser.close()
    print("\n".join(problems))
    assert not problems, f"{len(problems)} problems, listed above"


# ---------- the page's order and columns (25.11.2026) ----------

# The karton as it lies: the visible h2s' words in the page's order, each
# card's box (top and bottom on the page) and how much its content is wider
# than it, the diary's box (its .k-sec), the page's overflow.
LAYOUT = """() => {
  const vis = el => !!el && el.getClientRects().length > 0;
  const box = el => { const r = el.getBoundingClientRect();
    return {top: r.top + scrollY, bottom: r.bottom + scrollY, left: r.left, right: r.right, width: r.width}; };
  const cards = ['.upitnik', '#ogranicenja', '#masa', '#napredak', '.maxes', '#povijest-vjezbe', '.termini']
    .map(s => [s, document.querySelector(s)]).filter(([, el]) => vis(el));
  return {heads: [...document.querySelectorAll('main h2')].filter(vis).map(h => h.textContent.replace(/\\s+/g, ' ').trim()),
          cards: cards.map(([s, el]) => ({name: s, ...box(el), wide: el.scrollWidth - el.clientWidth})),
          diary: box(document.getElementById('osvrti').parentElement),
          overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth};
}"""


def _lies_wrong(at: dict, heads: list[str], w: int) -> list[str]:
    """What is wrong with a karton as LAYOUT read it at w px (nothing: []):
    its headings not `heads`, an overflow, a card whose content is wider than
    it, the diary not under every card. Below 1000px a card whose left edge
    is not the diary's, or that is not under the one before; from 1000px
    the limitations and the weight, and the photos and the maxes, not each
    a row of two equal columns (one top, one bottom, one width, 20px
    apart), the upitnik block, the exercise's history (since 25.11.2026)
    or the termini not across both, a row not under the one before, the
    diary not as wide as the two columns."""
    out, got, diary = [], at["cards"], at["diary"]
    if at["heads"] != heads:
        out.append(f"the headings {at['heads']}")
    if at["overflow"]:
        out.append(f"the page overflows by {at['overflow']}px")
    out += [f"{c['name']}'s content is {c['wide']}px wider than it" for c in got if c["wide"] > 0]
    if any(diary["top"] < c["bottom"] - 1 for c in got):
        out.append(f"the diary ({diary['top']:.0f}) is not under every card")
    if w < 1000:                                         # one column: one left edge, each under the one before
        if any(abs(c["left"] - diary["left"]) > 1 for c in got):
            out.append(f"the left edges {[round(c['left']) for c in got]}, the diary's {diary['left']:.0f}")
        if any(b["top"] < a["bottom"] - 1 for a, b in zip(got, got[1:])):
            out.append(f"a card beside another: {[(c['name'], round(c['top'])) for c in got]}")
        return out
    named = {c["name"]: c for c in got}
    left, right = named["#ogranicenja"]["left"], named["#masa"]["right"]
    for a, b in ((named["#ogranicenja"], named["#masa"]), (named["#napredak"], named[".maxes"])):
        if (abs(a["top"] - b["top"]) > 1 or abs(a["bottom"] - b["bottom"]) > 1 or abs(a["width"] - b["width"]) > 1
                or abs(b["left"] - a["right"] - 20) > 1 or abs(a["left"] - left) > 1 or abs(b["right"] - right) > 1):
            out.append(f"{a['name']} and {b['name']} are not one row of two equal columns: {a}, {b}")
    for span in (".upitnik", "#povijest-vjezbe", ".termini"):
        if span in named and (abs(named[span]["left"] - left) > 1 or abs(named[span]["right"] - right) > 1):
            out.append(f"{span} does not span both columns: {named[span]}")
    rows = [[named[n] for n in row if n in named]
            for row in ((".upitnik",), ("#ogranicenja", "#masa"), ("#napredak", ".maxes"), ("#povijest-vjezbe",), (".termini",))]
    rows = [row for row in rows if row]
    if any(min(c["top"] for c in b) < max(c["bottom"] for c in a) - 1 for a, b in zip(rows, rows[1:])):
        out.append(f"a row is not under the one before: {[(c['name'], round(c['top'])) for c in got]}")
    if abs(diary["left"] - left) > 1 or abs(diary["right"] - right) > 1:
        out.append(f"the diary ({diary['left']:.0f}–{diary['right']:.0f}) is not the columns' width")
    return out



# the date field's calendar (base.html's qmtDatePicker): the field, its
# popover and the real input, as a reader and a test see them
DP_STATE = """id => {
  const input = document.getElementById(id), field = document.getElementById(id + '-dp'),
        pop = document.getElementById(id + '-dp-pop');
  const r = pop.getBoundingClientRect();
  return {value: input.value, type: input.type, name: input.name, required: input.required, tab: input.tabIndex,
          text: field.querySelector('.dp-text').textContent, expanded: field.getAttribute('aria-expanded'),
          open: !pop.hidden, title: pop.querySelector('.dp-title').textContent,
          prev: pop.querySelector('[data-dp-step="-1"]').disabled, next: pop.querySelector('[data-dp-step="1"]').disabled,
          chosen: [...pop.querySelectorAll('.dp-day[aria-pressed="true"]')].map(b => b.dataset.day),
          today: [...pop.querySelectorAll('.dp-day.is-today')].map(b => b.dataset.day),
          off: [...pop.querySelectorAll('.dp-day:disabled')].map(b => b.dataset.day),
          focus: document.activeElement === field ? 'field' : (document.activeElement.dataset || {}).day || document.activeElement.tagName,
          box: [r.left, r.right], overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          labelFor: (document.querySelector('label#' + id + '-lbl') || {}).htmlFor || null};
}"""


def test_a_date_field_is_the_apps_calendar(server):
    """The owner, 7.12.2026: "Wherever the calendar is used on the page like
    on some dropdowns, sync the design with the on on raspored and karton".
    The karton's weight form on a 390px phone: its Datum is the app's field,
    "d.m.yyyy." (today), the real input still in the form (type date, its
    name, required, out of the tab order) and the label naming the field. A
    tap opens the calendar on this month (today ringed and chosen, the next
    month's arrow off and every day after today off: the field's max); the
    previous month's arrow, its 15th tapped: the field says it, the input
    holds it, the calendar is shut and the focus back on the field; Spremi
    posts it (the weight's day). The keyboard: ↓ opens it on the chosen
    day, → a day, PageDown a month (kept at today, the max), Enter picks;
    Escape shuts it, the focus on the field. A min set on the input (the
    10th of last month) holds: the days before it off, the arrow back off
    on its month. At 360px the calendar opens inside the window, the page
    no wider. The profile's birth date stays the browser's own. No page
    errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    ivan = make_user("ivan@test.local")
    today = config.today()
    first = today.replace(day=1)
    last_month = (first - timedelta(days=1)).replace(day=15)
    from qmt.web.app import MONTHS
    months = [m.capitalize() for m in MONTHS]
    problems: list[str] = []

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    def words(d: date) -> str:
        return f"{d.day}.{d.month}.{d.year}."

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx, pg, errors = _phone(browser, server, "ivan@test.local")
        pg.goto(server + "/karton"); pg.wait_for_load_state("networkidle")
        pg.tap("#masa .kc-head .act")
        s = pg.evaluate(DP_STATE, "ms-day")
        check(s["text"] == words(today) and s["value"] == today.isoformat() and s["type"] == "date"
              and s["name"] == "day" and s["required"] and s["tab"] == -1 and not s["open"]
              and s["labelFor"] == "ms-day-dp", f"the field as it loads: {s}")
        # a tap: this month, today ringed and chosen, nothing after today
        pg.tap("#ms-day-dp")
        s = pg.evaluate(DP_STATE, "ms-day")
        after = [(today + timedelta(days=n)).isoformat() for n in range(1, 40)
                 if (today + timedelta(days=n)).month == today.month]
        check(s["open"] and s["expanded"] == "true" and s["title"] == f"{months[today.month - 1]} {today.year}."
              and s["today"] == s["chosen"] == [today.isoformat()] and s["next"] and not s["prev"]
              and s["off"] == after and s["focus"] == today.isoformat(), f"the calendar opened: {s}")
        check(s["overflow"] == 0 and s["box"][0] >= 0 and s["box"][1] <= 390, f"the calendar leaves the screen: {s}")
        # the month before, its 15th
        pg.tap("#ms-day-dp-pop [data-dp-step='-1']")
        s = pg.evaluate(DP_STATE, "ms-day")
        check(s["title"] == f"{months[last_month.month - 1]} {last_month.year}." and not s["next"] and s["off"] == [],
              f"the month before: {s}")
        pg.tap(f"#ms-day-dp-pop [data-day='{last_month.isoformat()}']")
        s = pg.evaluate(DP_STATE, "ms-day")
        check(not s["open"] and s["expanded"] == "false" and s["text"] == words(last_month)
              and s["value"] == last_month.isoformat() and s["focus"] == "field", f"after the pick: {s}")
        # the keyboard: ↓ opens on the chosen day, → a day, PageDown a month, Enter picks
        pg.keyboard.press("ArrowDown")
        s = pg.evaluate(DP_STATE, "ms-day")
        check(s["open"] and s["focus"] == last_month.isoformat(), f"↓ did not open on the chosen day: {s}")
        pg.keyboard.press("ArrowRight")
        check(pg.evaluate(DP_STATE, "ms-day")["focus"] == (last_month + timedelta(days=1)).isoformat(), "→ did not move a day")
        pg.keyboard.press("PageDown")
        ahead = min(last_month.replace(day=16, month=today.month, year=today.year), today)
        s = pg.evaluate(DP_STATE, "ms-day")
        check(s["focus"] == ahead.isoformat() and s["title"] == f"{months[today.month - 1]} {today.year}.",
              f"PageDown: {s}")
        pg.keyboard.press("Enter")
        s = pg.evaluate(DP_STATE, "ms-day")
        check(not s["open"] and s["value"] == ahead.isoformat() and s["text"] == words(ahead) and s["focus"] == "field",
              f"Enter did not pick: {s}")
        pg.keyboard.press("Enter")                                       # the field's own Enter opens it
        check(pg.evaluate(DP_STATE, "ms-day")["open"], "Enter on the field did not open it")
        pg.keyboard.press("Escape")
        s = pg.evaluate(DP_STATE, "ms-day")
        check(not s["open"] and s["focus"] == "field" and s["value"] == ahead.isoformat(), f"Escape: {s}")
        # posted: the weight's day is the one picked
        pg.fill("#ms-kg", "81")
        with pg.expect_navigation():
            pg.tap("#masa > form.le-edit button[type=submit]")
        pg.wait_for_load_state("networkidle")
        check([(w.measured_on, w.kg) for w in db.weights(ivan)] == [(ahead, Decimal("81"))], f"stored: {db.weights(ivan)}")
        # a min the input is given: the days before it off, the arrow back off on its month
        pg.tap("#masa .kc-head .act")
        low = (first - timedelta(days=1)).replace(day=10)
        pg.evaluate("d => document.getElementById('ms-day').min = d", low.isoformat())
        pg.tap("#ms-day-dp")
        pg.tap("#ms-day-dp-pop [data-dp-step='-1']")
        s = pg.evaluate(DP_STATE, "ms-day")
        check(s["prev"] and s["off"] == [low.replace(day=d).isoformat() for d in range(1, 10)], f"the min: {s}")
        pg.tap(f"#ms-day-dp-pop [data-day='{low.replace(day=5).isoformat()}']", force=True)
        check(pg.evaluate(DP_STATE, "ms-day")["value"] == today.isoformat(), "a day before the min was picked")
        # a tap outside shuts it
        pg.tap("h1")
        check(not pg.evaluate(DP_STATE, "ms-day")["open"], "a tap outside left it open")
        # 360px: inside the window
        pg.set_viewport_size({"width": 360, "height": 780})
        pg.tap("#ms-day-dp")
        s = pg.evaluate(DP_STATE, "ms-day")
        check(s["open"] and s["overflow"] == 0 and s["box"][0] >= 0 and s["box"][1] <= 360, f"at 360px: {s}")
        # the profile's birth date: the browser's own
        pg.goto(server + "/profil"); pg.wait_for_load_state("networkidle")
        check(pg.get_attribute("#p-born", "data-native") is not None and pg.locator("#p-born-dp").count() == 0
              and pg.evaluate("() => document.getElementById('p-born').type") == "date", "the birth date is not native")
        problems += errors
        ctx.close()
        browser.close()
    print("\n".join(problems))
    assert not problems, f"{len(problems)} problems, listed above"


def test_the_karton_is_one_column_then_two_in_its_order(server):
    """The karton's order (25.11.2026, the owner: "Everything should be one
    above the other and the 'dnevnik treninga' should be last"): the
    upitnik block, "Ograničenja i bolovi", "Tjelesna kompozicija"
    ("Tjelesna masa" until the same day's later build), "Napredak —
    fotografije", "Procijenjeni maksimumi", "Povijest vježbe" (the same
    later build), "Nadolazeći termini" (not on a staff member's own),
    "Dnevnik treninga" last, read from the headings on the member's own
    karton, a staff member's own and the trainer's view of the member, at
    390 (touch), 999, 1000 and 1280px. Below 1000px one column: every
    card's left edge the diary's, each under the one before, none beside
    another. From 1000px (the owner: "if you have more room on the PC
    layout, you can use more columns") two equal columns: the upitnik
    block across both, the limitations beside the weight and the photos
    beside the maxes (a top edge shared, one width, one height, 20px
    apart), the history across both under them, and the termini across
    both, as they were before it; the diary under every card, as wide as
    the two columns. No card's content is wider than
    the card (fourteen weights, a document, a photo, the maxes, an
    exercise's history, a booking); the page never scrolls sideways."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    from qmt import upitnik
    seed_questions()
    ivan = make_user("ivan@test.local")
    trener = make_user("trener@test.local", is_trainer=True, plans=())
    client_for("ivan@test.local").post("/upitnik", data=filled_upitnik(), follow_redirects=False)
    ex = library("Potisak s klupe", "Zgibovi s vlastitom težinom tijela")
    today = config.today()
    for uid in (ivan, trener):
        for k in range(14):
            db.set_weight(uid, today - timedelta(days=3 * k), Decimal(80) + Decimal(k) / 10)
        legacy_training(uid, today - timedelta(days=2), 7, "", sets=[
            logged(ex["Potisak s klupe"], "Potisak s klupe", (6, 90)),
            logged(ex["Zgibovi s vlastitom težinom tijela"], "Zgibovi s vlastitom težinom tijela", (9, 0))])
        config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        name = f"napredak-{uid}-{today:%Y%m}-0123456789abcdef.jpg"
        Image.new("RGB", (600, 800), (70, 92, 112)).save(config.MEDIA_DIR / name, "JPEG")
        db.set_photo(uid, today.replace(day=1), name)
        db.add_limitation_file(uid, f"nalaz-{uid}-0123456789abcdef.pdf", "Nalaz MR koljena")
    sid = db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) + timedelta(days=1), 60, 8, None)
    with db.session_scope() as s:
        s.add(Booking(user_id=ivan, session_id=sid))
    level = upitnik.LEVELS[db.get_onboarding(ivan).level]
    cards = ["Ograničenja i bolovi", "Tjelesna kompozicija", "Napredak — fotografije", "Procijenjeni maksimumi",
             "Povijest vježbe"]
    bench = f"?vjezba={ex['Potisak s klupe']}"                                  # the history shown, the card at its tallest
    views = (("ivan@test.local", "/karton" + bench, [level, *cards, "Nadolazeći termini", "Dnevnik treninga"]),
             ("trener@test.local", "/karton" + bench, [*cards, "Dnevnik treninga"]),
             ("trener@test.local", f"/karton/{ivan}", [level, *cards, "Nadolazeći termini", "Dnevnik treninga"]))
    problems: list[str] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for email, path, heads in views:
            for w in (390, 999, 1000, 1280):
                phone = w < 600
                ctx = browser.new_context(viewport={"width": w, "height": 900}, has_touch=phone, is_mobile=phone)
                pg = ctx.new_page()
                pg.goto(server + "/login")
                pg.evaluate("() => { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())); }")
                pg.fill("main input[name=email]", email); pg.fill("main input[name=password]", "lozinka123")
                pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
                pg.goto(server + path); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
                at = pg.evaluate(LAYOUT)
                problems += [f"{email} {path} {w}px: {p}" for p in _lies_wrong(at, heads, w)]
                ctx.close()
        browser.close()
    print("\n".join(problems))
    assert not problems, f"{len(problems)} problems, listed above"
