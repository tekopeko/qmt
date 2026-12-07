"""/raspored on a phone, in a real browser (17.10.2026): one day at a time.

The route half (which day shows, the forms and redirects that keep it, the
rows' data, the next-termin card) is in tests/test_booking.py. This file
starts the app in a thread, as tests/test_copy.py does, and walks the phone
layout at 390 and 360px as a client: nothing overflows, the day strip's
seven days fit the width, one day's column shows, a tap on another day (or
a sideways swipe) switches it and the URL keeps it, a row opens the sheet
with the right termin and action, Odustani and Escape close it, and the
next-termin card is the first thing under the week's head. It never submits
the sheet's forms: the route tests cover what they post. At 1280px the week
is the seven-column grid it always was, with no strip and no rows.

The head and the month view (18.10.2026; two icons and arrows since
30.11.2026): the title with the two views' icons at its right end, the
interval centred between its two arrows right above the days, none of the
desktop's three buttons; the icons follow the day the strip shows, the
month's opens the month (no strip, no sheet), every number on the paid
period's tint is AA in both themes, a tap on a day opens its week on that
day, and the week's leads back; staff alike. Since that night the desktop
has the same head, icons and arrows, and the month (the owner: "the same
thing for the desktop version").
"""

from __future__ import annotations

import os
import threading
import time
from datetime import date, datetime, timedelta

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import httpx
import pytest

from qmt import auth, config, db
from qmt.models import Base, Booking, User
from qmt.web.app import app

PORT = 8112                      # test_copy.py's server is on 8111


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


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


def make_user(email: str, is_trainer: bool = False, plans: tuple[str, ...] = ("grupni",)) -> int:
    u = db.create_user(email, email.split("@")[0], auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, email.split("@")[0], "Test", date(1990, 1, 1), "")
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def _session_at(day: date, hour: int) -> int:
    """The id of the materialized session starting on `day` at `hour`."""
    start = datetime(day.year, day.month, day.day, hour, tzinfo=config.TZ)
    for r in db.sessions_between(start, start + timedelta(minutes=1)):
        return r["session"].id
    raise AssertionError(f"no session on {day} at {hour}")


STATE = r"""() => {
  const shown = el => getComputedStyle(el).display !== 'none' && el.getBoundingClientRect().height > 0;
  const de = document.documentElement, strip = document.querySelector('.day-strip');
  const sr = strip.getBoundingClientRect();
  const btns = [...strip.querySelectorAll('button')].map(b => b.getBoundingClientRect());
  return {
    overflow: de.scrollWidth - de.clientWidth,
    strip: shown(strip), n: btns.length,
    fits: btns.every(b => b.left >= sr.left - 0.5 && b.right <= sr.right + 0.5 && b.top === btns[0].top
                          && b.left >= 0 && b.right <= innerWidth && b.width >= 32 && b.height >= 32),
    cols: [...document.querySelectorAll('.week .day-col')].filter(shown).map(c => c.dataset.day),
    rows: [...document.querySelectorAll('.week .sess-row')].filter(shown).length,
    cards: [...document.querySelectorAll('.week .sess')].filter(shown).length,
    pressed: [...strip.querySelectorAll('button[aria-pressed="true"]')].map(b => b.dataset.day),
    search: location.search,
    first: (document.querySelector('.week-head').nextElementSibling || {}).className || '',
    sheet: document.getElementById('sheet') ? document.getElementById('sheet').open : null,
  };
}"""

SHEET = r"""() => {
  const vis = el => !!el && !el.closest('[hidden]') && el.getBoundingClientRect().height > 0;
  const s = document.getElementById('sheet'), r = s.getBoundingClientRect();
  return {
    open: s.open, day: document.getElementById('sheetDay').textContent,
    what: document.getElementById('sheetWhat').textContent, chip: vis(document.getElementById('sheetChip')),
    lead: document.getElementById('sheetLead').textContent,
    buttons: [...s.querySelectorAll('button')].filter(vis).map(b => b.textContent.trim()),
    series: vis(document.getElementById('sheetSeries')),
    late: vis(document.getElementById('sheetLate')),
    focus: document.activeElement ? document.activeElement.textContent.trim() : '',
    bottom: Math.round(innerHeight - r.bottom), width: Math.round(r.width),
  };
}"""

SWIPE = r"""dx => {
  const w = document.querySelector('.week'), r = w.getBoundingClientRect();
  const x = r.left + r.width / 2, y = r.top + 40;
  const t = (cx) => new Touch({identifier: 1, target: w, clientX: cx, clientY: y});
  w.dispatchEvent(new TouchEvent('touchstart', {touches: [t(x)], changedTouches: [t(x)], bubbles: true}));
  w.dispatchEvent(new TouchEvent('touchend', {touches: [], changedTouches: [t(x + dx)], bubbles: true}));
}"""


def test_phone_shows_one_day_switches_it_and_opens_the_sheet(server):
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    uid = make_user("ivan@test.local", plans=("grupni", "individualni"))
    make_user("trener@test.local", is_trainer=True)
    today = config.today()
    mon = today - timedelta(days=today.weekday()) + timedelta(days=7)     # next week: every termin ahead
    wed, tue = mon + timedelta(days=2), mon + timedelta(days=1)
    for wd in (0, 2):
        db.add_template("Grupni trening", wd, 7 * 60, 60, 8, None)
        db.add_template("Grupni trening", wd, 18 * 60, 60, 8, None)
    db.add_template("Individualni trening", 0, 20 * 60, 60, 1, None, kind="individualni")
    db.materialize_week(mon)
    mine = _session_at(mon, 7)
    db.book(uid, mine)
    # inside the 4 h cutoff (12 h until 25.11.2026): the sheet only says until
    # when. Booked directly, as if earlier: an EMPTY termin closes 4 h before
    # it starts, a booked one stays open until it starts
    late_at = datetime.now(config.TZ) + timedelta(hours=3)
    late = db.add_oneoff_session("Kasni trening", late_at, 60, 8, None)
    with db.session_scope() as s:
        s.add(Booking(user_id=uid, session_id=late))
    late_day = late_at.date()
    late_mon = late_day - timedelta(days=late_day.weekday())

    problems = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w in (390, 360):
            ctx = browser.new_context(viewport={"width": w, "height": 800}, has_touch=True, is_mobile=True)
            pg = ctx.new_page(); errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(server + "/login")
            pg.evaluate("() => { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())); }")      # no install banner, no phone reminder in the way
            pg.fill("main input[name=email]", "ivan@test.local"); pg.fill("main input[name=password]", "lozinka123")
            pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
            pg.goto(f"{server}/raspored?week={mon}"); pg.wait_for_load_state("networkidle")
            where = f"[{w}px]"

            st = pg.evaluate(STATE)
            if st["overflow"]:
                problems.append(f"{where} the page overflows by {st['overflow']}px")
            if not (st["strip"] and st["n"] == 7 and st["fits"]):
                problems.append(f"{where} the strip's seven days do not fit the width: {st}")
            if st["cols"] != [str(mon)] or st["pressed"] != [str(mon)]:
                problems.append(f"{where} not one day (Monday, its first with termini) on load: {st}")
            if st["rows"] != 3 + (late_day == mon) or st["cards"] != 0:    # (+ the late one on a Sunday night)
                problems.append(f"{where} Monday is not its rows (no cards): {st}")
            if "next-termin" not in st["first"]:
                problems.append(f"{where} the next-termin card is not the first thing under the week head: {st['first']!r}")

            pg.click(f'.day-strip button[data-day="{wed}"]')                  # a tap on another day
            st = pg.evaluate(STATE)
            if st["cols"] != [str(wed)] or st["pressed"] != [str(wed)] or f"day={wed}" not in st["search"] \
                    or f"week={mon}" not in st["search"]:
                problems.append(f"{where} tapping Wednesday did not switch the day and the URL: {st}")

            pg.click(".week .day-col.is-on button.sess-row[data-state=book] >> nth=1")   # 18:00
            sh = pg.evaluate(SHEET)
            want = {"open": True, "what": "18:00–19:00 · Grupni trening", "chip": False, "series": True,
                    "late": False, "lead": "0 od 8 mjesta zauzeto", "focus": "Rezerviraj"}
            if any(sh[k] != v for k, v in want.items()) or sh["buttons"] != ["✕", "Odustani", "Rezerviraj"] \
                    or sh["day"] != f"sri {wed:%-d.%-m.}":
                problems.append(f"{where} the sheet on a bookable row: {sh}")
            if sh["bottom"] != 0 or sh["width"] != w:
                problems.append(f"{where} the sheet is not docked to the bottom edge: {sh}")
            pg.click("#sheet [data-sheet-close] >> visible=true")             # Odustani
            if pg.evaluate(STATE)["sheet"]:
                problems.append(f"{where} Odustani did not close the sheet")

            pg.click(f'.day-strip button[data-day="{mon}"]')
            pg.click(".week .day-col.is-on button.sess-row[data-state=mine]")
            sh = pg.evaluate(SHEET)
            if not sh["open"] or sh["buttons"] != ["✕", "Odustani", "Otkaži rezervaciju"] or sh["lead"] != "Rezervirano" \
                    or sh["what"] != "07:00–08:00 · Grupni trening" or sh["focus"] != "Otkaži rezervaciju":
                problems.append(f"{where} the sheet on my booking: {sh}")
            pg.keyboard.press("Escape")
            if pg.evaluate(STATE)["sheet"]:
                problems.append(f"{where} Escape did not close the sheet")

            pg.click(".week .day-col.is-on button.sess-row[data-oneonone='1']")   # the 1:1 slot: its chip
            sh = pg.evaluate(SHEET)
            if not sh["chip"] or sh["series"] is not True or sh["lead"] != "Termin je slobodan.":
                problems.append(f"{where} the sheet on a 1:1 row: {sh}")
            pg.mouse.click(5, 5)                                              # the backdrop
            if pg.evaluate(STATE)["sheet"]:
                problems.append(f"{where} the backdrop did not close the sheet")

            pg.evaluate(SWIPE, -120)                                          # a swipe to the left: the next day
            st = pg.evaluate(STATE)
            if st["cols"] != [str(tue)] or f"day={tue}" not in st["search"]:
                problems.append(f"{where} a swipe did not move to Tuesday: {st}")
            pg.evaluate(SWIPE, 40)                                            # too short: stays
            if pg.evaluate(STATE)["cols"] != [str(tue)]:
                problems.append(f"{where} a 40px nudge moved the day")
            pg.reload(); pg.wait_for_load_state("networkidle")                # the URL keeps the day
            if pg.evaluate(STATE)["cols"] != [str(tue)]:
                problems.append(f"{where} a reload lost the day")

            pg.goto(f"{server}/raspored?week={late_mon}&day={late_day}"); pg.wait_for_load_state("networkidle")
            pg.click(f".week .day-col.is-on button.sess-row[data-id='{late}']")
            sh = pg.evaluate(SHEET)
            if not sh["late"] or sh["buttons"] != ["✕", "U redu"] or sh["focus"] != "U redu":
                problems.append(f"{where} the sheet inside the 4 h: {sh}")
            if "Otkazivanje je moguće do 4 h prije termina." not in pg.inner_text("#sheetLate"):
                problems.append(f"{where} the sheet inside the 4 h does not say until when")
            pg.click("#sheet [data-sheet-close] >> visible=true")
            problems += [f"{where} js: {e}" for e in errs]
            ctx.close()

        # the desktop keeps the week grid: seven columns of cards, no strip, no rows
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        pg = ctx.new_page()
        pg.goto(server + "/login")
        pg.fill("main input[name=email]", "ivan@test.local"); pg.fill("main input[name=password]", "lozinka123")
        pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
        pg.goto(f"{server}/raspored?week={mon}"); pg.wait_for_load_state("networkidle")
        st = pg.evaluate(STATE)
        if st["strip"] or len(st["cols"]) != 7 or st["rows"] or st["cards"] != 5 + (late_mon == mon) \
                or st["overflow"]:                                          # 3 on Monday, 2 on Wednesday
            problems.append(f"[1280px] not the week grid: {st}")
        ctx.close()
        browser.close()
    print("\n".join(problems))
    assert not problems, f"{len(problems)} problems, listed above"


# ---------- a series that left a date out: the dialog (29.10.2026) ----------

SERIES = r"""() => {
  const d = document.getElementById('seriesDlg'), de = document.documentElement;
  const r = d ? d.getBoundingClientRect() : null;
  return {
    open: !!d && d.open, modal: !!d && d.matches(':modal'),
    text: d ? d.textContent.replace(/\s+/g, ' ').trim() : '',
    focus: document.activeElement ? document.activeElement.textContent.trim() : '',
    overflow: de.scrollWidth - de.clientWidth,
    inside: !!r && r.width > 0 && r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight,
  };
}"""


def test_phone_series_with_a_skipped_date_opens_the_dialog_and_u_redu_closes_it(server):
    """The sheet's "Isti termin svaki tjedan do …" (the row's own bound)
    ticked on a weekly 1:1 slot whose next week someone else holds: the page
    comes back with #seriesDlg open as the modal, the focus on U redu,
    saying what was booked and what was not and why, inside a 390px screen
    with nothing overflowing; U redu closes it."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    make_user("ivan@test.local", plans=("individualni",))
    ana = make_user("ana@test.local", plans=("individualni",))
    today = config.today()
    mon = today - timedelta(days=today.weekday()) + timedelta(days=7)     # next week
    wed = mon + timedelta(days=2)
    db.add_template("Individualni trening", 2, 20 * 60, 60, 1, None, kind="individualni")
    db.materialize_week(mon)
    db.materialize_week(mon + timedelta(days=7))
    db.book(ana, _session_at(wed + timedelta(days=7), 20))               # the week after is ana's
    last = db.booking_window(today)[1]                                   # ivan is paid past it: the bound

    problems = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 390, "height": 800}, has_touch=True, is_mobile=True)
        pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(server + "/login")
        pg.evaluate("() => { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())); }")
        pg.fill("main input[name=email]", "ivan@test.local"); pg.fill("main input[name=password]", "lozinka123")
        pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
        pg.goto(f"{server}/raspored?week={mon}&day={wed}"); pg.wait_for_load_state("networkidle")

        pg.click(".week .day-col.is-on button.sess-row[data-state=book]")
        label = " ".join(pg.inner_text("#sheetSeries").split())
        if label != f"Isti termin svaki tjedan do {last:%-d.%-m.}":
            problems.append(f"the sheet's checkbox says {label!r}")
        pg.check("#sheetSeries input")
        with pg.expect_navigation():
            pg.click("#sheetBook button[type=submit]")
        pg.wait_for_load_state("networkidle")
        st = pg.evaluate(SERIES)
        want = (f"Nisu rezervirani svi termini Rezervirano: {wed + timedelta(days=14):%-d.%-m.} "
                f"Nije rezervirano: {wed + timedelta(days=7):%-d.%-m.} — termin je popunjen U redu")
        if not (st["open"] and st["modal"]) or st["focus"] != "U redu" or st["text"] != want \
                or st["overflow"] or not st["inside"]:
            problems.append(f"the dialog after the series: {st}")
        pg.click("#seriesDlg button")                                    # U redu
        st = pg.evaluate(SERIES)
        if st["open"] or st["overflow"]:
            problems.append(f"U redu did not close the dialog: {st}")
        problems += [f"js: {e}" for e in errs]
        ctx.close()
        browser.close()
    print("\n".join(problems))
    assert not problems, f"{len(problems)} problems, listed above"


# ---------- the month view (18.10.2026) ----------

VIEW = r"""() => {
  const shown = el => !!el && getComputedStyle(el).display !== 'none' && el.getBoundingClientRect().height > 0;
  const de = document.documentElement, sw = document.querySelector('.view-switch');
  const cells = [...document.querySelectorAll('.month .mday')].map(c => c.getBoundingClientRect());
  const strip = document.querySelector('.day-strip');
  return {
    overflow: de.scrollWidth - de.clientWidth, search: location.search,
    switch: shown(sw),
    pressed: sw ? [...sw.querySelectorAll('a[aria-current="page"]')].map(a => a.getAttribute('aria-label')) : [],
    words: sw ? sw.textContent.trim() : '',
    links: sw ? Object.fromEntries([...sw.querySelectorAll('a')].map(a => [a.dataset.view, a.getAttribute('href')])) : {},
    month: shown(document.querySelector('.month')), grid: !!document.querySelector('.week[data-selected]'),
    strip: !!strip, sheet: !!document.getElementById('sheet'),
    day: strip ? ([...strip.querySelectorAll('button[aria-pressed="true"]')].map(b => b.dataset.day)[0] || null) : null,
    cells: cells.length, rows: new Set(cells.map(r => Math.round(r.top))).size,
    fit: cells.every(r => r.left >= 0 && r.right <= innerWidth && r.height >= 40 && r.width >= 32),
  };
}"""

# the audit's colour arithmetic (audit.py CHECKS): each background is
# alpha-composited down the ancestor chain, and a color-mix() computes to
# color(srgb r g b / a), channels 0-1
TINT = r"""() => {
  const parse = c => { const m = c.match(/[\d.]+/g); if (!m) return null;
    const k = c.startsWith('color(srgb') ? 255 : 1;
    return {r: +m[0]*k, g: +m[1]*k, b: +m[2]*k, a: m.length > 3 ? parseFloat(m[3]) : 1}; };
  const lum = ({r, g, b}) => { const f = x => { x = x/255; return x <= .03928 ? x/12.92 : Math.pow((x+.055)/1.055, 2.4); };
    return .2126*f(r) + .7152*f(g) + .0722*f(b); };
  const ground = el => { const chain = []; let n = el;
    while (n && n !== document.documentElement) { chain.push(getComputedStyle(n).backgroundColor); n = n.parentElement; }
    chain.push(getComputedStyle(document.body).backgroundColor);
    let acc = {r: 255, g: 255, b: 255};
    for (let i = chain.length - 1; i >= 0; i--) { const p = parse(chain[i]); if (!p || p.a === 0) continue;
      acc = {r: p.r*p.a + acc.r*(1-p.a), g: p.g*p.a + acc.g*(1-p.a), b: p.b*p.a + acc.b*(1-p.a)}; }
    return acc; };
  const ratio = el => { const a = lum(parse(getComputedStyle(el).color)), b = lum(ground(el));
    return (Math.max(a, b) + .05) / (Math.min(a, b) + .05); };
  const kind = c => (c.classList.contains('other') ? 'other ' : '')
    + (['covered', 'grace'].find(k => c.classList.contains(k)) || '');
  // a month's cells; or a week's chips, the chosen one (red) aside, the weekday's and the number's ratio
  return [...document.querySelectorAll('.month .mday, .day-strip button[aria-pressed="false"]')].map(c => {
    const words = c.matches('.mday') ? [c] : [...c.querySelectorAll('.wd, .dn')].filter(() => !c.classList.contains('is-empty'));
    return {n: c.textContent.trim(), kind: kind(c), ratio: Math.min(99, ...words.map(w => +ratio(w).toFixed(2))),
            color: getComputedStyle(c).color, weight: getComputedStyle(c).fontWeight, bg: getComputedStyle(c).backgroundColor,
            edge: getComputedStyle(c).borderTopStyle + ' ' + getComputedStyle(c).borderTopColor}; });
}"""


# the desktop's column heads (today's red one aside): their kind, the lowest
# contrast of their words, their colour (TINT's arithmetic)
HEADS = TINT.split("  // a month's cells;")[0] + r"""
  return [...document.querySelectorAll('.week .day-col:not(.today)')].map(c => {
    const h = c.querySelector('.day-head'), words = [...h.querySelectorAll('.short, .num')];
    return {kind: kind(c), ratio: Math.min(...words.map(w => +ratio(w).toFixed(2))), bg: getComputedStyle(h).backgroundColor}; });
}"""


def test_phone_switches_to_the_month_and_back(server):
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    from qmt.models import Membership, add_month, sub_month

    uid = make_user("ivan@test.local", plans=("grupni",))
    today = config.today()
    with db.session_scope() as s:            # paid until 3 days from now: the period began about a month
        m = s.scalar(db.select(Membership).where(Membership.user_id == uid))   # ago, so past days carry the tint too
        m.next_payment = today + timedelta(days=3)
    for wd in range(7):                       # a termin every day: every week opens with its strip
        db.add_template("Grupni trening", wd, 18 * 60, 60, 8, None)
    mon = today - timedelta(days=today.weekday())
    other = mon + timedelta(days=(today.weekday() + 3) % 7)                  # another day of this week
    first = today.replace(day=1)
    this_month, last_month = f"{first:%Y-%m}", f"{sub_month(first):%Y-%m}"

    def week_of(d: date) -> str:
        return f"?week={d - timedelta(days=d.weekday())}&day={d}"

    problems = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        def phone(w: int, theme: str = "dark"):
            ctx = browser.new_context(viewport={"width": w, "height": 800}, has_touch=True, is_mobile=True)
            pg = ctx.new_page(); errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(server + "/login")
            pg.evaluate("t => { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())); localStorage.setItem('qmt-theme', t); }",
                        theme)
            pg.fill("main input[name=email]", "ivan@test.local"); pg.fill("main input[name=password]", "lozinka123")
            pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
            return ctx, pg, errs

        def go(pg, path: str):
            pg.goto(server + path); pg.wait_for_load_state("networkidle")

        def tap(pg, selector: str):
            with pg.expect_navigation():
                pg.click(selector)
            pg.wait_for_load_state("networkidle")

        # 390px, dark: the round trip
        ctx, pg, errs = phone(390)
        where = "[390px]"
        go(pg, "/raspored?view=week")   # 5.12.2026: the month opens /raspored
        st = pg.evaluate(VIEW)
        if not st["switch"] or st["pressed"] != ["Tjedni prikaz"] or st["words"] or st["links"] != {
                "week": f"/raspored{week_of(today)}", "month": f"/raspored?view=month&month={this_month}"}:
            problems.append(f"{where} the week page's switch: {st}")
        pg.click(f'.day-strip button[data-day="{other}"]')                    # the switch follows the strip
        st = pg.evaluate(VIEW)
        if st["links"] != {"week": f"/raspored{week_of(other)}", "month": f"/raspored?view=month&month={other:%Y-%m}"}:
            problems.append(f"{where} the switch did not follow the strip to {other}: {st['links']}")
        pg.click(f'.day-strip button[data-day="{today}"]')

        tap(pg, '.view-switch a[data-view="month"]')                           # Mjesec
        st = pg.evaluate(VIEW)
        if st["search"] != f"?view=month&month={this_month}" or not st["month"] or st["strip"] or st["sheet"] \
                or st["grid"] or st["pressed"] != ["Mjesečni prikaz"] or not st["fit"] or st["cells"] != 7 * st["rows"] \
                or st["overflow"]:
            problems.append(f"{where} Mjesec did not open the month page: {st}")
        target = pg.evaluate("""() => { const c = [...document.querySelectorAll('.month .mday:not(.other):is(.covered, .grace)')];
                                        return c.length ? c[c.length - 1].getAttribute('href') : null; }""")
        day = date.fromisoformat(target.rsplit("day=", 1)[1]) if target else None
        if day is None or not today <= day <= today + timedelta(days=10):
            problems.append(f"{where} no paid day ahead in the month: {target}")
        else:
            tap(pg, f'.month a.mday[href="{target}"]')                         # a tap on a paid day: its week
            st = pg.evaluate(VIEW)
            if st["search"] != week_of(day) or st["day"] != str(day) or not st["grid"]:
                problems.append(f"{where} a tap on {day} did not open its week on it: {st}")
            tap(pg, '.view-switch a[data-view="month"]')
            tap(pg, '.view-switch a[data-view="week"]')                        # Tjedan: back to the week
            st = pg.evaluate(VIEW)
            if st["search"] != week_of(today) or st["day"] != str(today) or st["pressed"] != ["Tjedni prikaz"] \
                    or st["month"]:
                problems.append(f"{where} Tjedan did not lead back to the week: {st}")
        problems += [f"{where} js: {e}" for e in errs]
        ctx.close()

        # both themes, the month and the week: paid days and the grace week
        # each a colour of its own (30.11.2026), every word on them AA; the
        # month's own days in one ink at 700, another month's in a fainter
        # one at 400, its tints lighter (that night) and AA too. Since the
        # designer's layer (7.12.2026) the month's own: a paid day a deep
        # green fill, a due one a dashed gold ring and no fill, a plain one
        # neither (a look each: its fill and its edge), its numbers at 600;
        # another month's day its number alone, whatever it holds
        for theme in ("dark", "light"):
            ctx, pg, errs = phone(390, theme)
            days, chips = [], []
            for m in (last_month, this_month, f"{add_month(first):%Y-%m}"):   # the grace week may be the next month's
                go(pg, f"/raspored?view=month&month={m}")
                days += pg.evaluate(TINT)
            # paid, due, dospijeće, and a week after it: plain days (3.12.2026: on
            # a Thursday the dospijeće's week ends on it, and had none)
            for day in (today, today + timedelta(days=3), today + timedelta(days=10), today + timedelta(days=17)):
                go(pg, f"/raspored?week={day}&day={day - timedelta(days=day.weekday()) if day.weekday() else day + timedelta(days=6)}")
                chips += pg.evaluate(TINT)
            for what, seen in (("month", days), ("week", chips)):
                # (a month's own days and another month's, the lighter: the
                # night of 30.11.2026)
                # Another month's days hold the kinds the date gives them
                # (5.12.2026: the grace week, 8.–15.12., fell on no other
                # month's day of the three grids): each kind there one
                # colour of its own, the kinds absent asked of no one.
                for of in ("", "other ") if what == "month" else ("",):
                    by = {k: {d["bg"] + (" " + d["edge"] if what == "month" else "") for d in seen if d["kind"] == of + k}
                          for k in ("covered", "grace", "")}
                    if of:
                        by = {k: v for k, v in by.items() if v}
                    if not all(len(v) == 1 for v in by.values()) or len(set().union(*by.values())) != (1 if of else 3):
                        problems.append(f"[390px {theme} {what} {of}] paid, due and plain days are not three colours: {by}")
                if what == "month" and {d["bg"] for d in seen if d["kind"] == "covered"} & {
                        d["bg"] for d in seen if d["kind"] == "other covered"}:
                    problems.append(f"[390px {theme}] another month's paid day is as strong as the month's own")
                low = [d for d in seen if d["ratio"] < 4.5]
                if low:
                    problems.append(f"[390px {theme} {what}] under AA: {low}")
                print(f"[390px {theme} {what}] lowest on a tint: {min(d['ratio'] for d in seen if d['kind'].split(' ')[-1])}")
            own = {(d["color"], d["weight"]) for d in days if not d["kind"].startswith("other")}
            other = {(d["color"], d["weight"]) for d in days if d["kind"].startswith("other")}
            if len(own) != 1 or len(other) != 1 or own & other or {w for _, w in own} != {"600"} or {w for _, w in other} != {"400"}:
                problems.append(f"[390px {theme}] the month's days {own}, another month's {other}")
            problems += [f"[390px {theme}] js: {e}" for e in errs]
            ctx.close()

        # 360px: the grid fits the narrowest phone
        ctx, pg, errs = phone(360)
        go(pg, "/raspored?view=month")
        st = pg.evaluate(VIEW)
        if st["overflow"] or not st["fit"] or not st["switch"] or st["cells"] != 7 * st["rows"]:
            problems.append(f"[360px] the month page: {st}")
        ctx.close()

        # the desktop has the same icons and month (that night), its days
        # taller, and the week's column heads carry the tints, each AA
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        pg = ctx.new_page()
        pg.goto(server + "/login")
        pg.fill("main input[name=email]", "ivan@test.local"); pg.fill("main input[name=password]", "lozinka123")
        pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
        go(pg, "/raspored?view=week")   # 5.12.2026: the month opens /raspored
        st = pg.evaluate(VIEW)
        if not st["switch"] or not st["grid"] or st["pressed"] != ["Tjedni prikaz"]:
            problems.append(f"[1280px] the desktop's week: {st}")
        for theme in ("dark", "light"):
            pg.evaluate("t => localStorage.setItem('qmt-theme', t)", theme)
            by: dict[str, set] = {}
            for week in (mon, mon + timedelta(days=7), mon + timedelta(days=14)):      # paid, due and plain days
                go(pg, f"/raspored?week={week}")
                days = [week + timedelta(days=i) for i in range(7) if week + timedelta(days=i) != today]
                heads = pg.evaluate(HEADS)
                want = ["covered" if d < today + timedelta(days=3) else "grace" if d <= today + timedelta(days=10) else ""
                        for d in days]
                if [h["kind"] for h in heads] != want or any(h["ratio"] < 4.5 for h in heads):
                    problems.append(f"[1280px {theme} {week}] the column heads: {heads}, expected {want}")
                for h in heads:
                    by.setdefault(h["kind"], set()).add(h["bg"])
            if any(len(v) != 1 for v in by.values()) or len(set().union(*by.values())) != len(by):
                problems.append(f"[1280px {theme}] the heads' colours: {by}")
        tap(pg, '.view-switch a[data-view="month"]')
        st = pg.evaluate(VIEW)
        size = pg.evaluate("(r => [r.width, r.height])(document.querySelector('.month .mday').getBoundingClientRect())")
        if not st["month"] or st["grid"] or st["overflow"] or not st["fit"] or min(size) < 70:
            problems.append(f"[1280px] the desktop's month: {st} {size}")
        tap(pg, '.month a.mday:not(.other)')
        st = pg.evaluate(VIEW)
        if not st["grid"] or st["month"]:
            problems.append(f"[1280px] a day did not open its week: {st}")
        ctx.close()
        browser.close()
    print("\n".join(problems))
    assert not problems, f"{len(problems)} problems, listed above"


# the head's geometry (30.11.2026): every box in px, null for one not shown
HEAD = r"""() => {
  const box = s => { const el = document.querySelector(s); if (!el) return null;
    const r = el.getBoundingClientRect(), st = getComputedStyle(el);
    return r.height && st.display !== 'none' && st.visibility !== 'hidden'
      ? {l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height, x: (r.left + r.right) / 2,
         y: (r.top + r.bottom) / 2, text: el.textContent.trim(), href: el.getAttribute('href')} : null; };
  return {title: box('.week-head h1'), views: box('.view-switch'), week: box('.view-switch a[data-view="week"]'),
          month: box('.view-switch a[data-view="month"]'), range: box('.week-head .range'), buttons: box('.week-head .week-nav'),
          span: box('.span-nav .span'), prev: box('.span-nav .go:first-child'), next: box('.span-nav .go:last-child'),
          bar: box('.span-nav'),
          days: box('.day-strip'), first: box('.day-strip button:first-child'), last: box('.day-strip button:last-child'),
          grid: box('.month'), card: box('.next-termin'), main: innerWidth,
          overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth};
}"""


def test_the_phone_head_has_two_icons_and_the_interval_between_its_arrows(server):
    """The owner (30.11.2026): no "prošli tjedan", "danas" and "idući
    tjedan" buttons on a phone but an arrow on each side of the centred
    interval, above the days, and a button without words that turns the
    week into the month, where a tapped day opens its week. Measured at 390
    and 360px, in both themes, for a member (his next-termin card between
    the head and the interval) and for staff: the icons on the title's
    line at its right end, the interval in the middle of the screen, its
    arrows at the strip's two ends, every target 40px at least, the arrows
    44; the arrows walk the weeks and the months; a member's last week
    keeps the middle with no arrow on. At 1280px the same since that night,
    the interval and its arrows in one place in both views. Since the
    designer's layer (7.12.2026) the month's line is its card's top, as wide
    as the grid, the arrows inside it: in the month they stand at the card's
    inner edges, at 1280px where its card is (the icons still in one place)."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local", plans=("grupni",))
    for wd in range(7):
        db.add_template("Grupni trening", wd, 18 * 60, 60, 8, None)
    db.book(uid, db.add_oneoff_session("Snaga", datetime.now(config.TZ) + timedelta(days=1), 60, 8, None))
    today = config.today()
    mon = today - timedelta(days=today.weekday())
    last_mon = db.booking_window(today)[1] - timedelta(days=6)
    problems = []

    def said(d: date) -> str:
        return f"{d:%-d.%-m.} – {d + timedelta(days=6):%-d.%-m.%Y.}"

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for email, w, theme in (("ivan@test.local", 390, "dark"), ("ivan@test.local", 360, "light"),
                                ("trener@test.local", 390, "light"), ("trener@test.local", 360, "dark")):
            where, staff = f"[{email} {w}px {theme}]", email.startswith("trener")
            ctx = browser.new_context(viewport={"width": w, "height": 800}, has_touch=True, is_mobile=True)
            pg = ctx.new_page()
            pg.on("pageerror", lambda e, where=where: problems.append(f"{where} js: {e}"))
            pg.goto(server + "/login")
            pg.evaluate("t => { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())); "
                        "localStorage.setItem('qmt-theme', t); }", theme)
            pg.fill("main input[name=email]", email); pg.fill("main input[name=password]", "lozinka123")
            pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")

            def look(path: str | None = None, tap: str | None = None) -> dict:
                if path:
                    pg.goto(server + path)
                else:
                    with pg.expect_navigation():
                        pg.tap(tap)
                pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
                return pg.evaluate(HEAD)

            h = look("/raspored?view=week")
            check(not h["overflow"] and h["range"] is None and h["buttons"] is None, f"{where} the desktop's head: {h}")
            check(bool(h["views"]) and abs(h["views"]["y"] - h["title"]["y"]) <= 4 and h["views"]["l"] > h["title"]["r"]
                  and abs(h["views"]["r"] - h["last"]["r"]) <= 1 and h["views"]["text"] == "", f"{where} the icons: {h['views']}")
            check(min(h["week"]["w"], h["week"]["h"], h["month"]["w"], h["month"]["h"]) >= 40, f"{where} the icons' size: {h['week']}")
            check(h["span"]["text"] == said(mon) and abs(h["span"]["x"] - w / 2) <= 1, f"{where} the interval: {h['span']}")
            check(min(h[k][s] for k in ("prev", "next") for s in ("w", "h")) >= 44
                  and abs(h["prev"]["l"] - h["first"]["l"]) <= 1 and abs(h["next"]["r"] - h["last"]["r"]) <= 1
                  and h["prev"]["r"] <= h["span"]["l"] and h["span"]["r"] <= h["next"]["l"]
                  and abs(h["prev"]["y"] - h["span"]["y"]) <= 1, f"{where} the arrows: {h['prev']} {h['next']}")
            check(h["title"]["b"] < h["prev"]["t"] and h["prev"]["b"] < h["days"]["t"], f"{where} the order: {h}")
            check(staff == (h["card"] is None) and (staff or h["title"]["b"] < h["card"]["t"] < h["card"]["b"] < h["prev"]["t"]),
                  f"{where} the next-termin card: {h['card']}")
            h = look(tap=".span-nav .go:last-child")
            check(h["span"]["text"] == said(mon + timedelta(days=7)), f"{where} the arrow on: {h['span']}")
            h = look(tap=".span-nav .go:first-child")
            check(h["span"]["text"] == said(mon), f"{where} the arrow back: {h['span']}")
            h = look(f"/raspored?week={last_mon}")
            check(abs(h["span"]["x"] - w / 2) <= 1 and (h["next"]["href"] is None) == (not staff),
                  f"{where} the window's last week: {h['span']} {h['next']}")
            # the month: the same line over the grid, a day back to its week
            h = look(tap='.view-switch a[data-view="month"]')
            check(h["grid"] is not None and h["days"] is None and not h["overflow"] and abs(h["span"]["x"] - w / 2) <= 1
                  and abs(h["bar"]["l"] - h["grid"]["l"]) <= 1 and abs(h["bar"]["r"] - h["grid"]["r"]) <= 1
                  and abs(h["bar"]["b"] - h["grid"]["t"]) <= 1 and h["bar"]["l"] < h["prev"]["l"] and h["next"]["r"] < h["bar"]["r"]
                  and h["prev"]["b"] < h["grid"]["t"] and h["buttons"] is None, f"{where} the month: {h}")
            shown = h["span"]["text"]
            check(look(tap=".span-nav .go:last-child")["span"]["text"] != shown
                  and look(tap=".span-nav .go:first-child")["span"]["text"] == shown, f"{where} the months' arrows")
            target = pg.locator(".month a.mday:not(.other)").nth(9)
            day = date.fromisoformat(target.get_attribute("href").rsplit("day=", 1)[1])
            h = look(tap=f'.month a.mday[href$="day={day}"]')
            check(h["grid"] is None and h["span"]["text"] == said(day - timedelta(days=day.weekday())), f"{where} a day's week: {h['span']}")
            ctx.close()

        for email in ("trener@test.local", "ivan@test.local"):
            ctx = browser.new_context(viewport={"width": 1280, "height": 900})
            pg = ctx.new_page()
            pg.goto(server + "/login")
            pg.fill("main input[name=email]", email); pg.fill("main input[name=password]", "lozinka123")
            pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
            seen = {}
            for view, path in (("week", "/raspored?view=week"), ("month", "/raspored?view=month")):
                pg.goto(server + path); pg.wait_for_load_state("networkidle")
                h = seen[view] = pg.evaluate(HEAD)
                check(h["range"] is None and h["buttons"] is None and h["views"] is not None and h["prev"] is not None
                      and abs(h["views"]["y"] - h["title"]["y"]) <= 4 and h["views"]["l"] > h["title"]["r"]
                      and abs(h["span"]["x"] - 640) <= 1 and not h["overflow"], f"[{email} 1280px {view}] the head: {h}")
            check(seen["week"]["span"]["text"] == said(mon), f"[{email} 1280px] the interval: {seen['week']['span']}")
            check(all(abs(seen["week"][k]["l"] - seen["month"][k]["l"]) <= 1 and abs(seen["week"][k]["t"] - seen["month"][k]["t"]) <= 1
                      for k in ("views",)), f"[{email} 1280px] the icons jump between the views: {seen}")
            month = seen["month"]                                                # the designer's card top (7.12.2026)
            check(abs(month["bar"]["l"] - month["grid"]["l"]) <= 1 and abs(month["bar"]["r"] - month["grid"]["r"]) <= 1
                  and month["bar"]["l"] < month["prev"]["l"] and month["next"]["r"] < month["bar"]["r"],
                  f"[{email} 1280px] the month's arrows are not its card's top: {month}")
            check(seen["month"]["grid"]["w"] >= 700, f"[{email} 1280px] the month: {seen['month']['grid']}")
            ctx.close()
        browser.close()
    print("\n".join(problems))
    assert not problems, f"{len(problems)} problems, listed above"
