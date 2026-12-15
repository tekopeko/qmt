"""One send per form (29.11.2026, base.html's one-send script), in a real
browser at a phone's width, touch.

No form guarded against a second submit: a double tap on "Evidentiraj
uplatu" recorded two uplate and two months (nothing undid an uplata then),
"Dodaj u raspored" made two identical weekly slots, staff's "Dodaj trening"
for a member two trainings that both count in his paket, and "Rezerviraj"
on the last place showed the second tap's refusal although the first
booking went in. Now a form that posts goes once from its page: the first
submit marks it and dims its submit buttons (disabled, aria-disabled,
data-sending) once the pressed button's name and value are in what it
sends; a later submit and a second .submit() go nowhere; all undone when
the page comes back from the browser's cache and 10 s after a send whose
answer never came.

Each double tap here is two taps 120 ms apart while the server is still on
the first (the route's db function made slow in the server thread, which
is this process's): the second must send nothing. Then: a form the server
refused (a redirect back with its error) is sent again from the new page;
Back to a page whose form was sent finds its button enabled (and a page
the browser's cache brings back, pageshow persisted, too); the confirm
dialog's flow ("Ukloni" on /clanarine) still works and its form goes once;
the pressed button's name still reaches the server (an empty Stanica's
"Spremi" and "Kreni", which do two different things).
"""

from __future__ import annotations

import os
import re
import threading
import time
from datetime import date, datetime, timedelta

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import httpx
import pytest
from sqlalchemy import func, select

from qmt import auth, config, db
from qmt.models import Base, Membership, Payment, User
from qmt.web.app import app

PORT = 8123    # test_copy's 8111, test_raspored_ui's / test_upitnik_ui's 8112, test_nav's 8113, test_programs' 8114,
               # test_player's 8115, test_karton's 8116, test_kao's 8117, test_gym's 8118, test_spol's 8119,
               # test_dvoranski's 8120, test_predlosci's 8121, test_status's 8122


@pytest.fixture(autouse=True)
def clean_db(tmp_path, monkeypatch):
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    # nothing here stores media, but the server thread shares this process's
    # config: never a developer's real R2 bucket (as tests/test_copy.py)
    monkeypatch.setattr(config, "MEDIA_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "R2_ACCOUNT_ID", "")
    yield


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


def make_user(email: str, first: str, is_trainer: bool = False, plans: tuple[str, ...] = ()) -> int:
    u = db.create_user(email, first, auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, first, "Test", date(1990, 1, 1), "091 111 2222")
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def phone(pw, server: str, email: str, **context):
    """A 390px touch browser logged in as `email` (no install banner, no
    phone reminder): (browser, page, errors). `context` goes to the browser
    context (service_workers="block": the page's requests reach a route,
    which the app's service worker would take)."""
    browser = pw.chromium.launch()
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, **context)
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(f"page error: {e}"))
    pg.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
    pg.goto(server + "/login")
    pg.evaluate("() => { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())); }")
    pg.fill("main input[name=email]", email)
    pg.fill("main input[name=password]", "lozinka123")
    with pg.expect_navigation():
        pg.click("main button[type=submit]")
    pg.wait_for_load_state("networkidle")
    return browser, pg, errors


def slow(monkeypatch, name: str, seconds: float = 0.6) -> None:
    """db.<name> answers `seconds` late (in the server's thread): a second
    tap lands while the first request is still on the server."""
    real = getattr(db, name)

    def late(*args, **kwargs):
        time.sleep(seconds)
        return real(*args, **kwargs)

    monkeypatch.setattr(db, name, late)


def double_tap(pg, target) -> None:
    """Two taps 120 ms apart on `target`, where it stood at the first (a
    finger's double tap: the second is no Playwright tap, which would wait
    for the button to be enabled again)."""
    target.scroll_into_view_if_needed()
    box = target.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    pg.touchscreen.tap(x, y)
    pg.wait_for_timeout(120)
    pg.touchscreen.tap(x, y)


def posts(pg, part: str) -> list[str]:
    """Every POST the page sends to a path holding `part`, as it goes."""
    sent: list[str] = []
    pg.on("request", lambda r: sent.append(r.url) if r.method == "POST" and part in r.url else None)
    return sent


def payments(uid: int) -> int:
    with db.session_scope() as s:
        return s.scalar(select(func.count()).select_from(Payment).where(Payment.user_id == uid))


def test_a_double_tap_on_evidentiraj_uplatu_records_one_uplata(server, monkeypatch):
    """/clanarine at 390px. Since 29.11.2026 "Evidentiraj uplatu" asks first
    (since 7.12.2026 in its own dialog, #uplDlg: the plan, the member, its
    dates, what it buys), so a tap on a member's row sends nothing and opens
    the dialog; a double tap on its "Evidentiraj" while the server records
    the first sends one POST (the dialog's form goes through the one-send
    guard): one payment row more and one month (the next payment what one
    uplata buys, db.next_cycle: its dates left as the rule sets them), the
    page back with its ok flash."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    make_user("trener@test.local", "Amir", is_trainer=True)
    ivan = make_user("ivan@test.local", "Ivan", plans=("grupni",))
    with db.session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == ivan))
    want, until = db.next_cycle(m, config.today())
    before = payments(ivan)
    slow(monkeypatch, "record_payment")
    with sync_playwright() as pw:
        browser, pg, errors = phone(pw, server, "trener@test.local")
        pg.goto(server + "/clanarine")
        pg.wait_for_load_state("networkidle")
        sent = posts(pg, "/uplata")
        pg.locator(f'form.cl-pay[action="/clanarine/{ivan}/uplata"] button[type=submit]').tap()   # his plan's row: asks
        asked = (pg.locator("#uplDlg").get_attribute("open") is not None, pg.locator("#uplSays").inner_text(),
                 len(sent))
        double_tap(pg, pg.locator("#uplGo"))
        pg.wait_for_url(re.compile(r"/clanarine\?ok="), timeout=10000)
        pg.wait_for_load_state("networkidle")
        flash = pg.locator(".alert.ok").inner_text()
        browser.close()
    with db.session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == ivan))
    # (the member's words for the three dates since 15.12.2026: "(vrijedi do …)" until then)
    assert asked == (True, f"Uplata produljuje do {want:%-d.%-m.%Y.} (sljedeća uplata najkasnije do {until:%-d.%-m.%Y.})", 0), asked
    assert (len(sent), payments(ivan) - before, m.next_payment) == (1, 1, want)
    assert "uplata evidentirana" in flash and not errors, errors


def test_a_double_tap_on_rezerviraj_books_once_and_says_so(server, monkeypatch):
    """/raspored at 390px, a 1:1 termin (one place): its row opens the
    sheet, and a double tap on "Rezerviraj" while the server books the
    first sends one POST: one booking, the page back with "Rezervirano ✓",
    no refusal (the second tap's answer, "popunjen" or "već rezervirano",
    was what the member saw although the booking went in)."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    ivan = make_user("ivan@test.local", "Ivan", plans=("individualni",))
    at = datetime.now(config.TZ).replace(minute=0, second=0, microsecond=0) + timedelta(days=1)
    sid = db.add_oneoff_session("Individualni trening", at, 60, 1, None, kind="individualni")
    slow(monkeypatch, "book")
    with sync_playwright() as pw:
        browser, pg, errors = phone(pw, server, "ivan@test.local")
        monday = at.date() - timedelta(days=at.weekday())
        pg.goto(server + f"/raspored?week={monday}&day={at.date()}")
        pg.wait_for_load_state("networkidle")
        pg.locator(f'button.sess-row[data-id="{sid}"]').tap()
        sent = posts(pg, f"/book/{sid}")
        double_tap(pg, pg.locator("#sheetBook button[type=submit]"))
        pg.wait_for_url(re.compile(r"/raspored\?.*(ok|error)="), timeout=10000)
        pg.wait_for_load_state("networkidle")
        ok = pg.locator(".alert.ok").all_inner_texts()
        refused = pg.locator('.alert[role="alert"]').all_inner_texts()
        browser.close()
    assert len(sent) == 1, sent
    assert db.user_booking_ids(ivan, [sid]) == {sid} and len(db.roster(sid)) == 1
    assert ok and "Rezervirano ✓" in ok[0] and not refused, (ok, refused)
    assert not errors, errors


def test_a_double_tap_on_staffs_dodaj_trening_makes_one_training(server, monkeypatch):
    """Staff in a member's Dvoranski treninzi (a tab's view, from the admin's
    list): a double tap on "Dodaj trening" (a training outside a termin,
    counted in his paket) while the server makes the first sends one POST:
    one training, the page its own."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    make_user("coach@test.local", "Amir", is_trainer=True)
    ivan = make_user("ivan@test.local", "Ivan", plans=("grupni",))
    slow(monkeypatch, "add_gym_outside")
    with sync_playwright() as pw:
        browser, pg, errors = phone(pw, server, "coach@test.local")
        pg.goto(server + "/dvoranski/clanovi")
        pg.wait_for_load_state("networkidle")
        with pg.expect_navigation():
            pg.locator(f'form[action="/dvoranski/clan"]:has(input[value="{ivan}"]) button').tap()
        pg.wait_for_load_state("networkidle")
        sent = posts(pg, "/dvoranski/trening")
        double_tap(pg, pg.locator("form.dv-form button[type=submit]"))
        pg.wait_for_url(re.compile(r"/dvoranski/trening/\d+"), timeout=10000)
        pg.wait_for_load_state("networkidle")
        browser.close()
    assert len(sent) == 1, sent
    assert len(db.gym_trainings(ivan)) == 1 and not errors, (db.gym_trainings(ivan), errors)


def test_a_refused_form_goes_again_and_back_finds_its_button_enabled(server):
    """/profil at 390px: a form the server refused (a birth date before
    1900: back with "Neispravan datum rođenja.") is sent again from the new
    page and saves; Back to a page whose form was sent finds its button as
    it was, enabled, and a page the browser's cache brings back (pageshow,
    persisted) lets a form that was sent go again: its buttons enabled, the
    form no longer marked. The dimmed look while a form waits: .45."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    ivan = make_user("ivan@test.local", "Ivan", plans=("grupni",))
    db.set_sex(ivan, "m")                       # "Spol" is required to save the profile (3.12.2026)
    SAVE = "form.p-form button[type=submit]"
    STATE = """s => { const b = document.querySelector(s);
                      return [b.disabled, b.getAttribute('aria-disabled'), b.hasAttribute('data-sending'),
                              b.form.hasAttribute('data-sent'), getComputedStyle(b).opacity]; }"""
    with sync_playwright() as pw:
        browser, pg, errors = phone(pw, server, "ivan@test.local", service_workers="block")
        pg.goto(server + "/profil")
        pg.wait_for_load_state("networkidle")
        pg.fill("#p-born", "1850-01-01")
        with pg.expect_navigation():
            pg.locator(SAVE).tap()
        pg.wait_for_load_state("networkidle")
        refused = pg.locator('.alert[role="alert"]').inner_text()
        pg.fill("#p-born", "1991-05-06")
        with pg.expect_navigation():
            pg.locator(SAVE).tap()
        pg.wait_for_load_state("networkidle")
        saved = pg.url
        pg.go_back()
        pg.wait_for_load_state("networkidle")
        back = pg.evaluate(STATE, SAVE)

        # a send whose answer never comes (the POST cut off in the browser: the page stays, its form sent)
        cut = []
        pg.route("**/profil", lambda route: (cut.append(1), route.abort("aborted")) if route.request.method == "POST"
                 else route.continue_())
        pg.evaluate("s => document.querySelector(s).click()", SAVE)
        pg.wait_for_timeout(300)
        waiting = pg.evaluate(STATE, SAVE)
        pg.evaluate("() => window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")
        again = pg.evaluate(STATE, SAVE)
        pg.unroute("**/profil")
        browser.close()
    assert refused == "Neispravan datum rođenja."
    assert "ok=" in saved and db.get_user(ivan).birth_date == date(1991, 5, 6)
    assert back == [False, None, False, False, "1"], back
    assert cut == [1] and waiting == [True, "true", True, True, "0.45"], (cut, waiting)
    assert again == [False, None, False, False, "1"], again
    assert not [e for e in errors if "ERR_ABORTED" not in e and "Failed to load" not in e], errors


def test_the_confirm_dialogs_form_goes_once(server, monkeypatch):
    """/clanarine's "Ukloni" (data-confirm) at 390px: the dialog asks, its
    "Ukloni plan" sends the form (base.html's .submit(), which fires no
    submit event); a second press of it, and a second .submit() of the form
    from the page, send nothing more: one POST, the plan gone."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    make_user("trener@test.local", "Amir", is_trainer=True)
    ivan = make_user("ivan@test.local", "Ivan", plans=("grupni",))
    slow(monkeypatch, "remove_membership")
    with sync_playwright() as pw:
        browser, pg, errors = phone(pw, server, "trener@test.local")
        pg.goto(server + "/clanarine")
        pg.wait_for_load_state("networkidle")
        sent = posts(pg, "/ukloni")
        form = f'form[action="/clanarine/{ivan}/ukloni"]'
        pg.locator(f"{form} button[type=submit]").tap()
        asked = pg.locator("#confirmDlg").get_attribute("open") is not None
        # "Ukloni plan" pressed, then 120 ms on (the first POST on the server by then) pressed again and
        # the form .submit()ted from the page: all in the page's own time, nothing waits on a navigation
        pg.evaluate("""f => { const go = document.getElementById('confirmGo'); go.click();
                              setTimeout(() => { go.click(); document.querySelector(f).submit(); }, 120); }""", form)
        pg.wait_for_url(re.compile(r"/clanarine\?ok="), timeout=10000)
        pg.wait_for_load_state("networkidle")
        browser.close()
    assert asked and len(sent) == 1, (asked, sent)
    assert db.active_plan_kinds(ivan) == set() and not errors, errors


def test_a_confirm_answered_asks_again_after_back(server):
    """The confirm dialog marks a form it let through (data-confirmed, so
    its .submit() goes past the question); that mark went with the page
    into the browser's back/forward cache, and after Back the same form went
    with no question. Since 29.11.2026 a page the cache brings back
    (pageshow, persisted) forgets it, where the one-send guard releases its
    forms: /clanarine's "Ukloni" asks, is confirmed, its POST cut off (the
    page stays, as after Back), the page comes back from the cache, and a
    tap on "Ukloni" asks again; nothing was removed."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    make_user("trener@test.local", "Amir", is_trainer=True)
    ivan = make_user("ivan@test.local", "Ivan", plans=("grupni",))
    form = f'form[action="/clanarine/{ivan}/ukloni"]'
    STATE = """f => { const x = document.querySelector(f);
                      return [x.hasAttribute('data-confirmed'), x.hasAttribute('data-sent'),
                              document.getElementById('confirmDlg').open]; }"""
    with sync_playwright() as pw:
        browser, pg, errors = phone(pw, server, "trener@test.local", service_workers="block")
        pg.goto(server + "/clanarine")
        pg.wait_for_load_state("networkidle")
        cut = []
        pg.route("**/ukloni", lambda route: (cut.append(1), route.abort("aborted")) if route.request.method == "POST"
                 else route.continue_())
        pg.locator(f"{form} button[type=submit]").tap()
        asked = pg.evaluate(STATE, form)
        pg.locator("#confirmGo").tap()
        pg.wait_for_timeout(300)
        answered = pg.evaluate(STATE, form)
        pg.evaluate("() => window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")
        back = pg.evaluate(STATE, form)
        pg.locator(f"{form} button[type=submit]").tap()
        again = pg.evaluate(STATE, form)
        pg.unroute("**/ukloni")
        browser.close()
    assert asked == [False, False, True], asked
    assert cut == [1] and answered == [True, True, False], (cut, answered)
    assert back == [False, False, False], back
    assert again == [False, False, True], again                        # asked again, not sent
    assert db.active_plan_kinds(ivan) == {"grupni"}
    assert not [e for e in errors if "ERR_ABORTED" not in e and "Failed to load" not in e], errors


def test_the_pressed_buttons_name_still_reaches_the_server(server):
    """An empty Stanica's form has two buttons that do two things (28.11.2026):
    "Spremi" (spremi=1: saved, the next empty block opens, "Spremljeno.") and
    "Kreni" (kreni=1: saved, the block opens to be done, ?kreni=1). The
    one-send script dims the buttons after the browser has taken the pressed
    one's name and value: each still does its own."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    ivan = make_user("ivan@test.local", "Ivan", plans=("grupni",))
    db.create_exercise("Goblet čučanj", "Upute", tags="girja")
    tid = db.add_gym_outside(ivan, config.today())
    first, second = db.add_gym_block(tid, ivan, "stanica"), db.add_gym_block(tid, ivan, "stanica")
    with sync_playwright() as pw:
        browser, pg, errors = phone(pw, server, "ivan@test.local")

        def pick(bid: int) -> None:
            box = pg.locator(f"#gt-s{bid}-ex-q")
            box.tap()
            box.fill("gob")
            pg.locator(f"#gt-s{bid}-ex-list [role=option]", has_text="Goblet čučanj").first.tap()

        pg.goto(server + f"/dvoranski/trening/{tid}?blok={first}")
        pg.wait_for_load_state("networkidle")
        pick(first)
        with pg.expect_navigation():
            pg.locator('form.gt-sform button[name="spremi"]').tap()
        pg.wait_for_load_state("networkidle")
        after_spremi = pg.url
        pick(second)
        with pg.expect_navigation():
            pg.locator('form.gt-sform button[name="kreni"]').tap()
        pg.wait_for_load_state("networkidle")
        after_kreni = pg.url
        browser.close()
    assert f"blok={second}" in after_spremi and "ok=Spreml" in after_spremi and "kreni" not in after_spremi, after_spremi
    assert f"blok={second}" in after_kreni and "kreni=1" in after_kreni, after_kreni
    blocks = db.gym_training(tid, ivan).blocks
    assert [b.item.exercise_name for b in blocks] == ["Goblet čučanj", "Goblet čučanj"] and not errors, errors
