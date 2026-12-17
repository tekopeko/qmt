"""FastAPI routes: login/signup, the week calendar, booking, trainer admin.

Small enough that auth is a helper called at the top of each route rather than
middleware — if this grows routes the way mojimakrosi did, promote it.
"""

from __future__ import annotations

import json
import re
import threading
from decimal import Decimal
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse,
                               Response, StreamingResponse)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from contextlib import asynccontextmanager
from jinja2 import pass_context
from markupsafe import Markup

from sqlalchemy.exc import DataError, IntegrityError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from .. import (auth, config, copy, db, gcal_sync, google, grammar, mailer, payments, push, reminders, storage, upitnik,
                uplatnica)
from ..models import (FEELING_LABELS, GROUP_MAX, GROUP_MIN, GYM_BLOCK_KINDS, ONLINE_TIER_SLOTS, ONLINE_TIERS, PLAN_ABBR,
                      PAKETI, PAY_PLANS, PLAN_LABELS, PLAN_TYPES, PRICE_KEYS, SECTIONS, SESSION_KINDS, SEX_UNSAID, SEXES, SLOT_PLANS,
                      SLOTS_MAX, price_key,
                      WEEKDAYS as DAY_WEEKDAYS, WEEKDAYS_SHORT,
                      add_month, alpha_key, covered_days, duration_text, effort_of, fold, matches, member_status, plural, sub_month)

@asynccontextmanager
async def _lifespan(app: FastAPI):
    """A daily job without cron infra: a background loop ticks every hour
    (reminders.TICK_SECONDS; every 6 hours until 29.11.2026, counted from the
    start, so the mails went at hours that moved with each deploy), and the
    pass decides by the Zagreb clock what may go (reminders.run_once: none
    from 21:00 to 08:00). run_once() is claim-idempotent, so extra ticks and
    restarts are free, and a second replica racing this one is harmless.

    Beside it since 8.12.2026, while the Google Calendar connection is on
    (config.google_calendar): its pass every gcal_sync.PASS_SECONDS (10
    minutes), every connected member's sync from gcal_sync's own pool, which
    heals whatever a write's sync missed (a timeout, Google down, a
    restart). Off, no such loop is started.

    Since 11.12.2026 every turn of the hourly loop also deletes the accounts
    nobody confirmed (_clean_up), at any hour: it sends nothing."""
    import asyncio

    async def _tick():
        await asyncio.sleep(30)                    # let migrations/boot settle
        while True:
            try:
                sent = await asyncio.to_thread(reminders.run_once)
                if any(sent.values()):
                    print(f"[reminders] {sent}")
            except Exception as e:                 # never kill the app over email
                print(f"[reminders] failed: {e}")
            await asyncio.to_thread(_clean_up)
            await asyncio.sleep(reminders.TICK_SECONDS)

    async def _gcal_tick():
        await asyncio.sleep(gcal_sync.FIRST_PASS_SECONDS)
        while True:
            try:
                await asyncio.to_thread(gcal_sync.run_pass)
            except Exception as e:                 # never kill the app over Google
                print(f"[gcal] the pass failed: {type(e).__name__}")
            await asyncio.sleep(gcal_sync.PASS_SECONDS)

    task = asyncio.create_task(_tick())
    gcal_task = asyncio.create_task(_gcal_tick()) if config.google_calendar() else None
    yield
    task.cancel()
    if gcal_task is not None:
        gcal_task.cancel()


def _clean_up() -> None:
    """The hourly loop's second part (11.12.2026, the owner: "yes, add the
    automatic clean-up"): the accounts nobody confirmed in
    db.UNVERIFIED_DAYS go (db.delete_unverified, where the rule is). The
    log says how many and their ids, never an address; a failure is logged
    by its kind and stops neither the loop nor the app."""
    try:
        gone = db.delete_unverified()
        if gone:
            print(f"[signup] {len(gone)} account(s) not confirmed in {db.UNVERIFIED_DAYS} days deleted: ids {gone}")
    except Exception as e:
        print(f"[signup] the clean-up of unconfirmed accounts failed: {type(e).__name__}")


class _ActingGuard:
    """Staff acting as a member (26.11.2026): the check before every route,
    _acting_guard (the section "staff act as a member" below). Pure ASGI:
    it reads the session, the query and the headers, never the body."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        await _acting_guard(self.app, scope, receive, send)


# The security headers (29.11.2026): every response the app sends carries
# them, set only where the response has not set the header itself.
SECURITY_HEADERS = (("x-content-type-options", "nosniff"), ("referrer-policy", "strict-origin-when-cross-origin"),
                    ("x-frame-options", "DENY"),
                    # 5.12.2026 (the security review): no <base> elsewhere, no plugin, no frame
                    ("content-security-policy", "base-uri 'self'; object-src 'none'; frame-ancestors 'none'"))
HSTS = "max-age=31536000"            # production only (config.IS_PROD): it is served over https alone


def _secure(scope, headers) -> None:
    """The security headers onto a response's `headers` (a MutableHeaders),
    each where the response has none of its own: SECURITY_HEADERS, HSTS in
    production, and on a page (text/html) for a request whose session holds
    a user `Cache-Control: private, no-cache`, so no shared cache and no
    "cache everything" rule at the proxy ever keeps one member's page (a
    response that says its own, /slika's year, /media's private, /sw.js's,
    keeps it)."""
    for name, value in SECURITY_HEADERS:
        if name not in headers:
            headers[name] = value
    if config.IS_PROD and "strict-transport-security" not in headers:
        headers["strict-transport-security"] = HSTS
    if ("cache-control" not in headers and headers.get("content-type", "").startswith("text/html")
            and (scope.get("session") or {}).get("user_id") is not None):
        headers["cache-control"] = "private, no-cache"


# --- the request guard (5.12.2026, the security review before sign-up opens) ---
#
# Two checks before any route, in pure ASGI middlewares inside the security
# headers (their answers carry them): a POST (any method that changes
# something) from another site is refused, 403 (a page elsewhere posting a
# form here: the login into an attacker's account, any other forgery), by
# the browser's Sec-Fetch-Site, else its Origin, which must be this host's
# (a request with neither, a script's or a server's, passes: no browser
# sends a cross-site form without them: _RequestGuard); and a body is held
# to a size, 413: 2 MB for a form, more for the routes that take a file
# (UPLOAD_LIMITS), so nobody fills the memory or the disk with one request
# before a route's own cap has its say (Starlette parses a whole form,
# its files spooled to disk, before the route runs: _BodyGuard).
#
# Since 6.12.2026 (the second security review) the room depends on who
# sends the body: anyone, logged in or not, could make the container's disk
# take 30 MB a karton upload and VIDEO_MAX_MB + 25 a video, as many at once
# as he liked. A request with no logged-in session gets BODY_MAX_BYTES
# whatever its path; the karton's and the copy image's room is an account's
# that may upload (staff, a member who has had a plan: db.may_upload, since
# the same day's second batch; any logged-in account's that morning); the
# videos' a staff session's alone (_body_room).

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
BODY_MAX_BYTES = 2 * 1024 * 1024
UPLOAD_LIMITS = (
    # an image or a PDF (IMAGE_MB, 15, each): room over the cap, so a file a
    # little too big still gets the route's own sentence; the room of an
    # account that may upload (the third: whose it is, _sends_files)
    (re.compile(r"/copy/[^/]+/slika|/karton/(masa|slika|ogranicenja/dokument)"), 2 * 15 * 1024 * 1024, "upload"),
    # an exercise's or a day's video (config.VIDEO_MAX_MB): a staff session's alone
    (re.compile(r"/treninzi/vjezbe/\d+/video|/treninzi/\d+/dan/\d+/video"),
     (config.VIDEO_MAX_MB + 25) * 1024 * 1024, "staff"),
)
REQUEST_BARE = ('<!doctype html><html lang="hr"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1"><title>{code} — QMT</title>'
                "<style>:root{{color-scheme:light dark}}body{{margin:0;padding:10vh 16px 0;font-family:system-ui,"
                "sans-serif;text-align:center;background:Canvas;color:CanvasText}}main{{max-width:420px;margin:0 auto}}"
                "p{{line-height:1.5}}a{{color:inherit}}</style></head><body><main><h1>{code}</h1><p>{text}</p>"
                '<p><a href="/raspored">{back}</a></p></main></body></html>')


def _upload_row(path: str):
    """The UPLOAD_LIMITS row of a path that takes a file, else None."""
    return next((row for row in UPLOAD_LIMITS if row[0].fullmatch(path)), None)


def _body_limit(path: str) -> int:
    """A path's room for those it is for: its UPLOAD_LIMITS row's, else
    BODY_MAX_BYTES (who sends the body: _body_room)."""
    row = _upload_row(path)
    return row[1] if row else BODY_MAX_BYTES


async def _body_room(scope) -> int:
    """The room this request's body has (6.12.2026, the second security
    review; the section's comment): BODY_MAX_BYTES for a session with no
    `user_id` whatever the path; an upload path's own room for the account
    its row names (_sends_files: one trip to the thread pool, and only for
    those paths), anyone else BODY_MAX_BYTES."""
    row = _upload_row(scope["path"])
    session = scope.get("session") or {}
    if row is None or session.get("user_id") is None:
        return BODY_MAX_BYTES
    _pattern, limit, who = row
    if not await run_in_threadpool(_sends_files, dict(session), who):
        return BODY_MAX_BYTES
    return limit


def _sends_files(session: dict, who: str) -> bool:
    """Whether a session's own account gets an upload path's room
    (_body_room): a staff account always (acting as a member or not: the
    session's account is the staff member's, and he uploads for the member
    whatever his plans); for the karton's and the copy image's paths
    ("upload"), since the same day's second batch, a member who may upload
    (db.may_upload: one who has had a plan); the videos' ("staff") staff
    alone. The account read once (_session_user, on the copy given: a
    session from before a password change is none)."""
    user = _session_user(session)
    if user is None:
        return False
    return _is_staff(user) or (who == "upload" and db.may_upload(user.id))


def _cross_site(headers: dict[str, str]) -> bool:
    """Whether a request comes from another site: Sec-Fetch-Site says so,
    or its Origin is "null" or another host than this one's (the Host the
    browser asked, or PUBLIC_BASE_URL's)."""
    from urllib.parse import urlsplit

    site = headers.get("sec-fetch-site")
    if site == "cross-site":
        return True
    if site in ("same-origin", "none"):
        return False
    origin = headers.get("origin")
    if origin is None:
        return False
    if origin == "null":
        return True
    host = urlsplit(origin).netloc.lower()
    return host not in {headers.get("host", "").lower(), urlsplit(config.PUBLIC_BASE_URL).netloc.lower()}


class _RequestGuard:
    """The request guard's cross-site check (the section's comment): pure
    ASGI, the headers only, outside the session (it needs none, and its
    refusal makes none)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in UNSAFE_METHODS:
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        if _cross_site(headers):
            print(f"[guard] {scope['method']} {scope['path']}: refused, from another site")
            await _bare(send, 403)
            return
        await self.app(scope, receive, send)


class _BodyGuard:
    """The request guard's size check (the section's comment; in
    _RequestGuard until 6.12.2026): pure ASGI, inside the session, which
    says whose the body is (_body_room); the body's bytes counted as they
    come."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in UNSAFE_METHODS:
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        limit = await _body_room(scope)
        try:
            declared = int(headers.get("content-length", "0"))
        except ValueError:
            declared = 0
        if declared > limit:
            await _bare(send, 413)
            return
        seen = 0

        async def counted():
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    raise HTTPException(status_code=413)    # croatian_http_errors: the page
            return message

        await self.app(scope, counted, send)


async def _bare(send, code: int) -> None:
    """The request guard's answer, before any route: a page of its own
    (no template, no database), its sentence ERROR_PAGES'."""
    body = REQUEST_BARE.format(code=code, text=ERROR_PAGES[code], back=copy.SLOTS["app.error.back"].default).encode()
    await send({"type": "http.response.start", "status": code,
                "headers": [(b"content-type", b"text/html; charset=utf-8"), (b"content-length", str(len(body)).encode()),
                            (b"cache-control", b"no-store")]})
    await send({"type": "http.response.body", "body": body})


class _SecurityHeaders:
    """_secure on every response (29.11.2026): a pure ASGI middleware, the
    outermost of the app's own, so the static files, the redirects, the
    acting guard's answers and the error pages pass through it (the 500
    page is Starlette's ServerErrorMiddleware's, outside every middleware:
    its handler calls _secure itself). The session it reads is the one the
    request ends with (SessionMiddleware, inside it, keeps it in the
    scope)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        from starlette.datastructures import MutableHeaders

        async def headed(message) -> None:
            if message["type"] == "http.response.start":
                _secure(scope, MutableHeaders(scope=message))
            await send(message)

        await self.app(scope, receive, headed)


# no /docs, /redoc nor /openapi.json (5.12.2026, the security review: a map
# of every route, the staff's and the owner's too, for anyone)
app = FastAPI(title="QMT", lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)
# The guard is added FIRST: a middleware added later wraps the ones before
# it, so SessionMiddleware is outside the guard and the session (its
# scope["session"]) is there when the guard runs; the security headers last,
# around both (29.11.2026). The body's size check (6.12.2026) is inside the
# session too, for the same reason: whose the body is decides its room
# (_body_room), and the session says it; outside the acting guard, so a
# body past its room is refused before anything else is asked. The
# cross-site check stays outside the session: it needs none, and its
# refusal makes no session.
app.add_middleware(_ActingGuard)
app.add_middleware(_BodyGuard)               # 6.12.2026: inside the session, which it reads
app.add_middleware(SessionMiddleware, secret_key=config.SECRET_KEY, https_only=config.IS_PROD)
app.add_middleware(_RequestGuard)            # 5.12.2026: inside the headers, outside the session
app.add_middleware(_SecurityHeaders)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.globals["COPY"] = copy.SLOTS      # the editable texts and their limits (_copy.html)
templates.env.globals["copy_items"] = copy.items_for   # a list slot's items (_copy.html, points)
templates.env.globals["copy_rows"] = copy.rows_for     # a rows slot's rows (_copy.html, rows)
templates.env.globals["copy_flag"] = copy.flag_on      # a flag slot: on or off
templates.env.globals["copy_image"] = copy.image_name  # an image slot: its file's name, or None
templates.env.globals["CAP"] = copy.CAP                # a text's cap, where no slot says it (_copy.html, field)
templates.env.globals["ANNOUNCEMENT"] = copy.ANNOUNCEMENT_SLOTS   # an announcement's fields (landing.html, #aktualno)
templates.env.globals["GYM"] = copy.GYM_CARD_SLOTS     # a gym card's fields (landing.html, #dvorana)
templates.env.globals["QUESTION"] = copy.UPITNIK_QUESTION_SLOTS   # a question's texts (upitnik.html)
# the guide's sections by number, 1 … 11: its slots are vodic.<n>.* (_vodic.html)
templates.env.globals["VODIC_SECTIONS"] = range(1, len(copy.VODIC_SECTIONS) + 1)
# the karton's texts by area, (caption, keys), for the panel "Svi tekstovi
# kartona" on a staff member's own karton in edit mode (karton.html, 25.11.2026)
templates.env.globals["KARTON_PANEL"] = copy.KARTON_PANEL
# an online tier's QMove card, whose title slot is the tier's name (moja_clanarina.html, Paket)
templates.env.globals["ONLINE_TIER_SLOTS"] = ONLINE_TIER_SLOTS
# an online programme's day (30.10.2026): its sections in their order, the
# weekday it suggests ("ponedjeljak"), and a noun after its count, "7 vježbi"
templates.env.globals["SECTIONS"] = SECTIONS
templates.env.globals["WEEKDAYS"] = DAY_WEEKDAYS
templates.env.globals["plural"] = plural
# the plans with a payment window (30.11.2026), and their names for the editor's "Gumb otvara"
templates.env.globals["pay_plans"] = PAY_PLANS
templates.env.globals["pay_names"] = {p: PLAN_LABELS[p] for p in PAY_PLANS}
templates.env.globals["studio_phone"] = config.STUDIO_PHONE
# "Spol"'s answers (_sex_field.html: the profile, the sign-up page and its window)
templates.env.globals["SEXES"] = SEXES
templates.env.globals["SEX_UNSAID"] = SEX_UNSAID
# whether a guest may read prices (PUBLIC_PRICES): his Cjenik link in the bar (base.html)
templates.env.globals["prices_public"] = config.prices_public
# a programme as the library's pages name it, "Booty build (napredna razina)"
# (vjezba.html: the programmes that hold an exercise)
templates.env.filters["program_name"] = db.program_name
# the designer's layer as a page carries it (7.12.2026, base.html's <style
# id="dizajn">, the end of the head): its rules without their comments, which
# are her notes in Croatian for her next round (the file keeps them), never
# a page's words: a member's page says nothing of "Ispuni osvrt" in its
# source that it does not show
templates.env.filters["css_bare"] = lambda css: Markup(re.sub(r"\n\s*\n", "\n", re.sub(r"/\*.*?\*/", "", css, flags=re.S)))


def _with_group(text, request: Request | None = None):
    """A text with the group's size in place of each {grupa}
    (copy.GROUP_TOKEN, 1.12.2026). The size is read only for a text that
    says it, and once a page (kept on the request)."""
    if not isinstance(text, str) or copy.GROUP_TOKEN not in text:
        return text
    size = getattr(request.state, "group_size", None) if request is not None else None
    if size is None:
        size = db.group_size()
        if request is not None:
            request.state.group_size = size
    return text.replace(copy.GROUP_TOKEN, str(size))


@pass_context
def _gendered(ctx, text):
    """A text as this page's reader reads it (27.11.2026, the slash forms:
    grammar.gendered by the context's `rod`, _ctx): the filter `gendered`,
    which _copy.html's macros print every text through, and every flash
    and refusal a template prints. For a reader who has not said his sex
    (rod None, every guest) the text itself. Since 1.12.2026 with the
    group's size where the text says {grupa} (_with_group), for everyone."""
    return grammar.gendered(_with_group(text, ctx.get("request")), ctx.get("rod"))


templates.env.filters["gendered"] = _gendered


@pass_context
def _copy_text(ctx, key: str, texts: dict[str, str]):
    """A slot's text where no span can hold it: an attribute (a confirm's
    words, a placeholder), a script's word, a select's option, and the
    templates' conditions on a text being there. As the page's reader reads
    it (the slash forms and the group's size, as _gendered), which no
    condition minds: a text resolved is never emptied."""
    return grammar.gendered(_with_group(texts.get(key, copy.SLOTS[key].default), ctx.get("request")), ctx.get("rod"))


# a price slot's text as the page prints it, and whether it is a number at
# all: "€" follows "50" and "60–80", not "na upit" (landing.html,
# _plan_price.html), nor an amount that carries its own (21.10.2026: a gym
# card's yearly price, typed with its sign where the landing added none,
# is its plan's price.<plan>.year_amount slot since migration 6e2b9d41c7a3)
templates.env.globals["copy_text"] = _copy_text
templates.env.tests["priced"] = lambda text: any(ch.isdigit() for ch in str(text)) and "€" not in str(text)


@pass_context
def _copy_on(ctx, key: str) -> bool:
    """Whether the element around slot `key` prints at all (25.11.2026, the
    member-facing pages' optional texts): always for an editor (an emptied
    text is his empty box, which edit mode shows: _copy.html's opt), else
    while the slot holds a text, so an emptied lead, hint, kicker, chip or
    empty line is no element for a reader, nor its gap. The editor is an
    admin since 15.12.2026 (can_edit_texts): a Trener reads as a member."""
    return bool(ctx.get("can_edit_texts")) or bool((ctx.get("copy_texts") or {}).get(key, copy.SLOTS[key].default))


templates.env.globals["copy_on"] = _copy_on


def _numeric(text) -> bool:
    """A text that holds a number at all, any digit ("50", "od 30", "60–80";
    not "na upit"): a price whose bazna cijena prints, a base that is one
    (23.11.2026: the Jinja test `numeric`, and copy_save's first price)."""
    return any(ch.isdigit() for ch in str(text))


templates.env.tests["numeric"] = _numeric
# every price's bazna cijena (23.11.2026): a price slot's base slot, a gym
# card's price column's base column (_plan_price.html's base, landing.html)
templates.env.globals["BASE_OF"] = copy.BASE_OF
templates.env.globals["base_label"] = copy.base_label       # the words before a price's base (QMove's name their own day)
templates.env.globals["GYM_BASE_OF"] = copy.GYM_CARD_BASE_OF
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")

WEEKDAYS = ["Ponedjeljak", "Utorak", "Srijeda", "Četvrtak", "Petak", "Subota", "Nedjelja"]
# the month view's label, "Listopad 2026." (the nominative: it stands alone)
MONTHS = ["siječanj", "veljača", "ožujak", "travanj", "svibanj", "lipanj",
          "srpanj", "kolovoz", "rujan", "listopad", "studeni", "prosinac"]
# the words of base.html's calendar of a date field (qmtDatePicker,
# 7.12.2026): the calendars' own, the diary's month names ("Prosinac
# 2026.") and the weekdays every calendar heads its days with
templates.env.globals["DATE_PICKER"] = {"months": [m.capitalize() for m in MONTHS], "days": WEEKDAYS_SHORT}

# Where an ACTIVE plan takes you — every "aktivna članarina" state is a door,
# not a label. (path, the copy slot of the button's words: app.door.*, the
# gym owner's text since 25.11.2026, "Rezerviraj termin" …)
PLAN_LINKS = {
    "grupni": ("/raspored", "app.door.raspored"),
    "individualni": ("/raspored", "app.door.raspored"),
    "poluindividualni": ("/raspored", "app.door.raspored"),
    "rehabilitacija": ("/raspored", "app.door.raspored"),
    "reformer": ("/raspored", "app.door.raspored"),
    "online": ("/treninzi", "app.door.online"),
    "prehrana": ("/prehrana", "app.door.prehrana"),
}

# The prices (what the site says a plan costs) and the MojiMakrosi add-on's
# amounts are copy slots since 18.10.2026, price.<plan>.* and addon.*, which
# the gym owner edits in place; their defaults are copy.REFERENCE_PRICES and
# copy.MOJIMAKROSI_ADDON, the shop's numbers. They are every price a page
# shows: no Stripe Price overrides them (the owner's call, 18.10.2026: his
# friend's numbers are the truth, and Stripe's Prices are to be aligned to
# them). The templates print them with c.t() (the landing, /moja-clanarina),
# so an editor can open them; no code reads them besides (its two readers,
# never called by a page, went on 29.11.2026).


def _safe_next(nxt: str | None) -> str:
    """Only same-app paths — a `next` from the query string must never become
    an open redirect to another site ("//evil.com", "https://..."). Nor a
    backslash or a control character anywhere in it (Fable's review,
    27.11.2026, when the exit of a member's view got a GET with `kamo`):
    browsers read "/\\evil.com" as "//evil.com", and a tab or a newline
    inside a Location is dropped by some."""
    if (nxt and nxt.startswith("/") and not nxt.startswith("//") and ":" not in nxt.split("?")[0]
            and "\\" not in nxt and not any(ord(ch) < 32 or ord(ch) == 127 for ch in nxt)):
        return nxt
    return "/"


def _session_user(session: dict):
    """The session's own account (its user_id: the one who logged in, the
    staff member while he acts as a member), the one place it is loaded
    (current_user and the acting guard's _acting_check). Since 29.11.2026 a
    login's session carries its password's marker (`pw`, auth.pw_marker of
    the hash it logged in with): once the password has changed (a reset, on
    any browser) a session whose marker is not the account's now is no
    session, cleared, the request a guest's, so a stolen or forgotten cookie
    dies with the password. A session with no marker (every one alive when
    this came) is taken and stamped with the account's now: nobody is logged
    out by it. While staff act as a member the marker is the staff
    account's, this one, never the member's."""
    uid = session.get("user_id")
    user = db.get_user(uid) if isinstance(uid, int) and uid else None
    if user is None:
        return None
    mark = auth.pw_marker(user.password_hash)
    held = session.get("pw")
    if held is None:
        session["pw"] = mark
    elif held != mark:
        session.clear()
        return None
    return user


def current_user(request: Request):
    """Who the request is for. While a staff member acts as a member (since
    26.11.2026, "Gledaj kao član": the session's as_user_id) it is that
    MEMBER, so every page and route behaves exactly as for him; the staff
    member is the actor, kept beside him (request.state.actor, and the pair
    as request.state.acting: _acting / _actor). Only a staff member acts, only as a member:
    _acting_guard drops a session that holds anything else before any route
    runs, and should one change under a request (an account made staff
    meanwhile) the answer is nobody, never the staff member himself. The
    session's own account is _session_user's (its password's marker,
    29.11.2026)."""
    user = _session_user(request.session)
    member_id = request.session.get("as_user_id")
    acting = None
    if user is not None and member_id is not None:
        member = db.get_user(member_id) if _can_edit_copy(user) else None
        if member is None or _can_edit_copy(member):
            request.state.acting = request.state.actor = None
            return None
        acting = (user, member)
    request.state.acting = acting
    request.state.actor = acting[0] if acting else None
    return acting[1] if acting else user


def _acting(request: Request):
    """(the staff member, the member) while the session acts as a member,
    else None (current_user's, read once a request)."""
    if "as_user_id" not in request.session:
        return None
    if not hasattr(request.state, "acting"):
        current_user(request)
    return request.state.acting


def _actor(request: Request):
    """The staff member acting as the member current_user returns, while he
    does; else None."""
    acting = _acting(request)
    return acting[0] if acting else None


def _is_owner(user) -> bool:
    """The app owner = the OWNER_EMAIL account (mojimakrosi's owner-by-email
    pattern). Only the owner manages roles; trainers run the gym. Ownership
    stays with the env var — it is deliberately NOT hand-over-able in-app."""
    return bool(user and config.OWNER_EMAIL
                and (user.email or "").strip().lower() == config.OWNER_EMAIL)


def _is_staff(user) -> bool:
    """Staff: a trainer or the owner, by rule (26.11.2026, the owner: "can
    we add everything the trainer sees the admin (me) sees"). The owner sees
    and may do everything a trainer does whatever his trainer flag (on prod
    his account carries it; this takes the dependence away), and keeps what
    is his alone (_require_owner: roles, /statistika, the acting record).
    Every decision about what a viewer sees or may do as staff asks this,
    never `is_trainer` alone; the flag itself is the datum /korisnici reads
    and grants (db.set_trainer*)."""
    return bool(user and (user.is_trainer or _is_owner(user)))


def _can_edit_copy(user) -> bool:
    """Staff (_is_staff), the templates' can_edit_copy. The name says what
    it meant until 15.12.2026, editing the copy in place, staff's then;
    since the roles it says staff alone, and the editor is an admin's
    (_can_edit_texts, can_edit_texts)."""
    return _is_staff(user)


# ---------- the roles (15.12.2026) ----------
#
# The owner: "We need a new role for a trainer who is not an admin. I … am
# the owner and the highest in the hierarchy on the app. Then comes Amir who
# is the admin, then a trainer i.e. a member of the staff and then finally
# the users. The trainer is allowed to do everything Amir can do except
# changing the subscriptions, shouldnt have a view in the number of users,
# the revenue of the gym etc." Then: "Its okay if a Trener sees cjenik and a
# bank account they pay to. Everything the user sees should be seen by the
# trainer as well." · "Me and Amir appoint a Trainer" · "Statistika only me
# if its already like that" · "The trainer shouldnt be allowed to change any
# text with the "uredi tekst" button..". Four levels: the owner
# (_is_owner), an admin (_is_admin), a Trener (staff, _is_staff, who is no
# admin), a member. An admin's alone (_require_admin, _ADMIN_ROUTES):
# memberships and uplate with the payment details, the accounts (Korisnici,
# the Trener's role), the messages to many, and the in-place editor whole
# (every text, the announcements, the gym's cards, the price list's rows,
# the questionnaire's questions, Tekstovi: _can_edit_texts). The owner's
# alone (_require_owner, _OWNER_ROUTES): Statistika, the acting record, the
# admin's role. A Trener keeps everything else staff has (_is_staff, the
# templates' can_edit_copy), sees a member's pages as a member does, and on
# staff's pages no count of members and no way to an admin's page.
# docs/staff.md.

def _is_admin(user) -> bool:
    """An admin: the owner (every right of an admin is his, as _is_staff
    gives him every right of staff), or an account with is_admin, which is
    always staff (models.User, ck_users_admin_staff)."""
    return bool(user and (user.is_admin or _is_owner(user)))


def _can_edit_texts(user) -> bool:
    """May this viewer use the in-place editor (15.12.2026, the owner: "The
    trainer shouldnt be allowed to change any text with the "uredi tekst"
    button.."): an admin. The templates' can_edit_texts, beside
    can_edit_copy, which still says the viewer is staff."""
    return _is_admin(user)


def _status_of(user, statuses: dict[int, str], admin: bool = True) -> str:
    """An account's status, the class of its avatar and of its name
    (28.11.2026, build 3 of roadmap/2026-11-28-admin-view-plan.md): a
    member's from `statuses` (db.member_statuses, read once for the whole
    list; models.member_status: grace, active, lapsed, none), "none" when
    the list holds none of his; a staff account (_is_staff) is "admin", its
    own colour, and "active" in its member view (`admin` False), where it
    counts as holding every plan."""
    if _is_staff(user):
        return "admin" if admin else "active"
    return statuses.get(user.id, "none")


def _member_groups(running) -> tuple[str, ...]:
    """A member's groups (28.11.2026, build 4 of
    roadmap/2026-11-28-admin-view-plan.md; the owner: "We should also
    somehow separate users which are for gym and for online trainings …
    Amir just wants to somehow group this many users he will have."), from
    the kinds of the plans he runs now (`running`: active until dospijeće,
    as db.active_plan_kinds and Membership.is_active have it), derived,
    never stored: "dvorana" while a plan that books termini runs
    (SESSION_KINDS), "online" while the online plan runs, both when both
    (in that order), and "bez" when neither does (lapsed, never subscribed,
    prehrana alone). ONE rule: the two tabs ask it (_has_gym: "dvorana",
    _has_online: "online"), and the staff lists of members chip by it
    (_kao_members, _members_list)."""
    kinds = set(running)
    groups = (("dvorana",) if kinds & set(SESSION_KINDS) else ()) + (("online",) if "online" in kinds else ())
    return groups or ("bez",)


def _has_online(user) -> bool:
    """May this user see Online treninzi at all? Staff always (the trainer
    and, since 26.11.2026 whatever his flag, the owner); clients only with
    an active `online` plan (the tab is a paid product, not a teaser): the
    group "online" (_member_groups, since 28.11.2026: the lists' rule)."""
    return bool(user) and (_is_staff(user) or "online" in _member_groups(db.active_plan_kinds(user.id)))


def _has_gym(user) -> bool:
    """May this user see Dvoranski treninzi (27.11.2026, build 2 of
    roadmap/2026-11-27-dvoranski-treninzi-plan.md; the owner: "I would show
    the tab only to members with a gym plan. Similarly how a online training
    tab shows only to members with an online plan.")? _has_online's twin:
    staff always; a member while a plan that books termini runs
    (SESSION_KINDS; active as active_plan_kinds has it, until dospijeće):
    the group "dvorana" (_member_groups, since 28.11.2026: the lists' rule).
    While staff act as a member it is asked of the member (current_user):
    his plans decide, as for every tab."""
    return bool(user) and (_is_staff(user) or "dvorana" in _member_groups(db.active_plan_kinds(user.id)))


def _has_upitnik(user) -> bool:
    """May this user fill the questionnaire: a member with an online plan
    or, since 1.12.2026, a gym plan running (the owner: the gym's members
    are asked to fill it before they book), and staff, who edit it."""
    return bool(user) and (_is_staff(user)
                           or bool({"online", "dvorana"} & set(_member_groups(db.active_plan_kinds(user.id)))))


def _pop_feedback_prompt(request: Request, user):
    """One-shot after login: the termini he still owes his training
    (db.pending_feedback: ended, inside the training's window, neither a
    finished gym training nor an osvrt or absence of before). The flag is
    popped on the FIRST page rendered, so the prompt asks once per login and
    never follows the client around the app. Already being on the karton,
    on the Dvoranski treninzi tab (27.11.2026: its open trainings listed)
    or on a training's page counts as answered — the ways in are right
    there. Since 26.11.2026 (build 3) its way leads to the newest owed
    termin's training (since 27.11.2026 /dvoranski/termin/<id>), where
    "Završi trening" is the osvrt."""
    if user is None or not request.session.pop("fb_prompt", False):
        return None
    if request.url.path.startswith(("/karton", "/dvoranski")):
        return None
    pending = db.pending_feedback(user.id)
    if not pending:
        return None
    latest = pending[0].starts_at.astimezone(config.TZ)
    # formatted here: the prompt renders on whatever page the login landed on,
    # and those contexts carry no tz
    return {"count": len(pending), "title": pending[0].title, "session_id": pending[0].id,
            "when": f"{WEEKDAYS_SHORT[latest.weekday()]} {latest:%-d.%-m. %H:%M}"}


# ---------- the two views of a staff account (28.11.2026) ----------
#
# Build 2 of roadmap/2026-11-28-admin-view-plan.md; the owner: "What do you
# think of an option where we have a button which switches from his admin
# and his member view? Then he doesnt need to have 2 different accounts?" A
# staff account (_is_staff) has a view, "admin" or "member", kept in its
# session ("view"); a member's account has none. After a login it is the
# admin view; the avatar's menu switches it (POST /pogled); and the bar
# follows the page: a page of either side asked for by a GET (a link, a
# typed address, a bookmark) takes the view along, a shared page keeps it
# (_ctx). Never a write, a fetch or an asset, and never while staff act as
# a member: in the whole app the bar is the member's, in a tab's view the
# admin's. The view decides which bar base.html draws and how /raspored
# renders for staff (calendar.html); nothing else: every route keeps who
# may open it.
VIEWS = ("admin", "member")

# Every GET route of the app by its path, the first pattern that matches
# the whole of it (_page_kind): "admin", staff's side (the admin bar's
# pages; /upitnik and /vodic are a staff account's to edit, and a member has
# no view); "member", a member's tabs (his Karton and its addresses, his
# Dvoranski treninzi and a training's pages, the online list, a programme's,
# a day's and the player's pages, Moja članarina); "shared", both views'
# (the front page, Prehrana, the profile, the raspored, the login pages,
# since 30.11.2026 the payment windows and the confirmations, which the front
# page opens, and the two legal texts; and what is no page at all: an image,
# a clip, the service worker, the healthcheck; a member's calendar link,
# which his calendar app read, from 7.12.2026 until it went on 8.12.2026).
# tests/test_nav.py holds every GET route to one of them.
_PAGE_KINDS = (
    ("admin", r"/(admin|clanarine|kao)(/.*)?"),
    ("admin", r"/(korisnici|statistika|tekstovi|kartoni|programi|upitnik|vodic)"),
    ("admin", r"/dvoranski/(clanovi|predlosci(/.*)?)"),
    ("admin", r"/treninzi/vjezbe(/.*)?"),
    ("admin", r"/treninzi/[0-9]+(/dan/[0-9]+)?/uredi"),           # the programme's and a day's editors
    ("admin", r"/karton/[0-9]+"),                                  # the read-only karton
    ("member", r"/(karton|dvoranski|treninzi)(/.*)?"),
    ("admin", r"/poruke/(clanovi|clan/[0-9]+|obavijesti|postavke)"),  # the trainer's inbox, a thread, to many, the hours
    ("member", r"/moja-clanarina|/poruke(/nit)?"),
    ("shared", r"/|/raspored|/cjenik|/prehrana|/nutricionizam|/profil"),
    ("shared", r"/profil/kalendar/google"),                         # 8.12.2026: to Google's consent, no page of its own
    ("shared", r"/(login|signup|forgot|reset|auth/verify)"),
    ("shared", r"/prijava/google(/povratak|/dovrsi)?"),             # logging in with Google (7.12.2026)
    ("shared", r"/uplata/[^/]+(/podaci|/kod\.png)?|/pretplata/[^/]+|/uvjeti-koristenja|/ugovor-o-pretplati|/privatnost"),
    ("shared", r"/(slika|media)/[^/]+|/sw\.js|/healthz"),         # no page: the view stays
)


def _page_kind(path: str) -> str | None:
    """Which side a page is on, by its path ("admin", "member", "shared";
    _PAGE_KINDS), read without its trailing slash; None for a path the app
    has no GET route for."""
    p = path.rstrip("/") or "/"
    return next((kind for kind, pattern in _PAGE_KINDS if re.fullmatch(pattern, p)), None)


def _sec_fetch(request: Request) -> bool | None:
    """What a browser's Sec-Fetch-* headers say of a request (29.11.2026,
    the one reading _page_asked and _asks_for_page share): True for a page,
    a navigation (Sec-Fetch-Mode "navigate", which a navigation the service
    worker hands on keeps: Chromium sends that one with Sec-Fetch-Dest
    "empty") or a document (Sec-Fetch-Dest "document"); False for any other
    Sec-Fetch-Dest (an image, a script, a fetch()); None when they say
    neither (no Sec-Fetch-* at all: a test client, an older browser; or a
    Mode with no Dest, which only Chrome 76-79 sent), each caller deciding
    that its own way."""
    if request.headers.get("sec-fetch-mode") == "navigate":
        return True
    dest = request.headers.get("sec-fetch-dest")
    if dest:
        return dest == "document"
    return None


def _prefetch(request: Request) -> bool:
    """A request the browser makes on its own, ahead of a tap (Chrome's and
    Safari's address-bar preloading, a speculation rule): Sec-Purpose
    "prefetch" (a prerender's is "prefetch;prerender") or the older
    Purpose: prefetch."""
    return "prefetch" in (request.headers.get("sec-purpose", "") + request.headers.get("purpose", "")).lower()


def _page_asked(request: Request) -> bool:
    """Whether the page _ctx is drawing was asked for as a page: a GET that
    is no fetch and no prefetch. A browser's navigation says so, a script's
    fetch says it is none (_sec_fetch); a client that sends no Sec-Fetch-*
    is asking for the page it is drawn (a test client, an older browser),
    and one that sends a Mode with no Dest is not."""
    if request.method != "GET" or _prefetch(request):
        return False
    said = _sec_fetch(request)
    return said if said is not None else not request.headers.get("sec-fetch-mode")


# The admin's pages a Trener opens as a member does (15.12.2026): the
# questionnaire and the guide are "admin" above because staff edited them
# there, and the in-place editor is an admin's alone now. A Trener reads them
# (a one-task page, the brand alone over it), so his view stays where it was:
# before this, opening the guide from his member view left him in the admin's.
_EDITOR_PAGES = r"/(upitnik|vodic)"


def _staff_view(request: Request, staff: bool, acting, tab: bool, admin: bool = True) -> str | None:
    """The view a bar is drawn in: None for a member's or a guest's (and,
    while staff act as a member in the whole app, the member's); a tab's
    view's bar is always the admin's (staff's own, over the member's page);
    else the session's view, after a page asked for (_page_asked) has taken
    it along to its side (_page_kind: a shared page keeps it; so does one of
    _EDITOR_PAGES for staff without the admin's rights, `admin` false). A
    session with no view of its own (logged in before the views) is the
    admin's, a login's."""
    if not staff:
        return None
    if tab:
        return "admin"
    if acting is None and _page_asked(request):
        kind = _page_kind(request.url.path)
        if not admin and re.fullmatch(_EDITOR_PAGES, request.url.path.rstrip("/") or "/"):
            kind = "shared"
        if kind in VIEWS:
            request.session["view"] = kind
    view = request.session.get("view")
    return view if view in VIEWS else "admin"


def _admin_view(request: Request, user) -> bool:
    """Whether a page is drawn for staff in their admin view (15.12.2026:
    the raspored's week, its kind's filter, a termin's panel, its day's
    tools; calendar.html's `roster`): the session's view, a session with
    none the admin's (_staff_view). Never a member's, nor while staff act
    as one (the request is then the member's: current_user)."""
    return _is_staff(user) and request.session.get("view") != "member"


def _member_plans(request: Request, user) -> list:
    """An account's membership rows (db.memberships_for), read once per
    request (29.11.2026): _ctx's two tabs and its avatar's status, /raspored's
    plans and the karton's questionnaire card and title derive from them
    (each read them on its own until then: a member's /raspored five times).
    Kept on the request by the account's id."""
    held = getattr(request.state, "member_plans", None)
    if held is None:
        held = request.state.member_plans = {}
    if user.id not in held:
        held[user.id] = db.memberships_for(user.id)
    return held[user.id]


def _running(rows, today: date) -> list[str]:
    """The kinds of the plans among `rows` that run on `today` (until
    dospijeće, as db.active_plan_kinds and Membership.is_active have it)."""
    return [m.plan for m in rows if m.is_active(today)]


def _rod(user) -> str | None:
    """Whose sex a page's slash forms read as: "f" or "m"; one who would
    rather not say ("x", 3.12.2026), one never asked and a guest read both
    forms, the page as it always was (grammar.SEX_CODES)."""
    sex = getattr(user, "sex", None)
    return sex if sex in grammar.SEX_CODES else None


def _ctx(request: Request, user, copy_texts: dict[str, str] | None = None, **extra):
    # while a staff member acts as a member: the bar over every page names
    # the member (kao) and its pages carry his id (base.html: body data-kao)
    acting = _acting(request)
    # a member's plans read once (29.11.2026, _member_plans): his two tabs
    # (_has_online's and _has_gym's rule, _member_groups) and his avatar's
    # status from the same rows; staff see both tabs and have no status of a
    # member's
    today = config.today()
    member = user is not None and not _can_edit_copy(user)
    rows = _member_plans(request, user) if member else []
    groups = _member_groups(_running(rows, today))
    show_online = user is not None and (not member or "online" in groups)
    show_gym = user is not None and (not member or "dvorana" in groups)
    # a tab's view (27.11.2026, the session's as_scope): the page is the
    # member's, its top bar the staff member's own (since 28.11.2026 the
    # admin view's: its three menus, his avatar), every link of it the exit
    # (base.html's bar_href); elsewhere the bar is the page's user's, as it
    # always was, a staff account's in its view (bar_view: admin or member)
    tab = acting is not None and "as_scope" in request.session
    bar = acting[0] if tab else user
    bar_staff = _can_edit_copy(bar)
    view = _staff_view(request, bar_staff, acting, tab, _is_admin(bar))
    # whose status the bar's avatar and its menu's name wear (28.11.2026,
    # build 3 of the admin view): the bar's account's, a member's own (the
    # member's while staff act as him in the whole app), a staff account's
    # the admin's in the admin view (a tab's view's too) and "active" in its
    # member view; and the strip's member's, read once (the bar's when the
    # bar is his). The member among them is always the page's user (the one
    # staff act as, either way in): his status from his rows above
    kao = acting[1] if acting else None
    statuses = {user.id: member_status(rows, today)} if member else {}
    bar_status = _status_of(bar, statuses, admin=view == "admin") if bar is not None else None
    # the chat's unread counts, each read once (below: what reads them); the
    # members' for the admin bar, and since 10.12.2026 for a staff account's
    # own badge in its member view too
    chat_unread = db.member_unread(user.id) if member else 0
    staff_self = user is not None and not member and acting is None
    inbox_unread = db.staff_unread() if view == "admin" or staff_self else 0
    # the number on the installed app's icon (10.12.2026; base.html's
    # script, navigator.setAppBadge): this account's unread messages, a
    # member's or the members' for staff; 0 for a guest (cleared: logged
    # out). While staff act as a member it is his, as his page is, and the
    # script leaves the icon alone (body data-kao: the browser is theirs)
    app_badge = chat_unread if member else inbox_unread if user else 0
    # the tablet's lock (17.12.2026): base.html draws no bar, no bubble, no
    # card, no editor; and there the member writes himself, so no page drawn
    # in it names an actor (the training page's buttons are his own). A
    # termin's window's view: the member's page under the window's head and
    # names strip (_window_of; a window's own page passes its own `tablet`)
    locked = _locked(request)
    window = _window_of(request, acting) if tab and request.session.get("as_scope") == "termin" else None
    return {"request": request, "user": user, "weekdays_short": WEEKDAYS_SHORT,
            "locked": locked, "tablet": window,
            "actor": acting[0] if acting and not locked else None, "kao": kao,
            "kao_tab": tab, "bar_user": bar, "bar_staff": bar_staff, "bar_owner": _is_owner(bar),
            "bar_view": view, "bar_admin": view == "admin",
            "bar_status": bar_status, "kao_status": _status_of(kao, statuses) if kao is not None else None,
            "bar_online": _has_online(bar) if tab else show_online,
            "bar_gym": _has_gym(bar) if tab else show_gym,
            "mojimakrosi_url": config.MOJIMAKROSI_URL,
            "show_online": show_online,
            "show_gym": show_gym,
            "plan_links": PLAN_LINKS,
            "signup_open": config.signup_open(),
            "signup_mode": config.signup_mode(),
            # "Nastavi s Googleom" on the login and the sign-up (7.12.2026):
            # while Google's two values are set (config.google_login)
            "google_login": config.google_login(),
            # in-place editable copy: the edited texts (a route that has read
            # them already passes its dict), and whether this viewer is staff
            # (can_edit_copy: its editor since 15.12.2026 can_edit_texts, below)
            "copy_texts": db.copy_texts() if copy_texts is None else copy_texts,
            "can_edit_copy": _can_edit_copy(user),
            # the roles (15.12.2026): whether this viewer uses the in-place
            # editor (an admin's; can_edit_copy above says staff), has the
            # admin's rights, and whether the bar's account has them (its menus)
            "can_edit_texts": _can_edit_texts(user), "is_admin": _is_admin(user), "bar_admin_rights": _is_admin(bar),
            # whose sex the page's slash forms read as (27.11.2026, the
            # filter gendered and copy_text): the user the page is for, the
            # member while staff act as him, None for a guest and for one
            # who has not said; the trainer's view of a karton passes the
            # member's (_render_karton)
            "rod": _rod(user),
            "feedback_prompt": _pop_feedback_prompt(request, user),
            # the chat (3.12.2026): a member's unread replies (his bubble's
            # dot), and for the admin bar the members' unread messages
            # (5.12.2026: while staff act as him too, as he sees it)
            "chat_unread": chat_unread,
            "inbox_unread": inbox_unread if view == "admin" else 0,
            "app_badge": app_badge,
            "is_owner": _is_owner(user), **extra}


# ---------- auth ----------

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str | None = None):
    return templates.TemplateResponse(request, "login.html",
                                      _ctx(request, None, next=_safe_next(next)))


def _client_addr(request: Request) -> str:
    """The address a request comes from, as the login's throttle counts it
    (29.11.2026): Cloudflare's CF-Connecting-IP when the request carries it
    (production sits behind Cloudflare, and Caddy and uvicorn see its
    address), else the connection's own. An IPv6 address counts by its /64
    (5.12.2026, the security review: one home or one server holds a whole
    /64, an address of it for every try). A CF-Connecting-IP that is no
    address is not used, the connection's own counts (6.12.2026, the second
    security review: whoever reaches the server past Cloudflare names
    himself any text up to a header's size, each one a key of the
    throttle's that stays for its window)."""
    import ipaddress

    def address(text: str):
        try:
            return ipaddress.ip_address(text)
        except ValueError:
            return None

    addr = request.headers.get("cf-connecting-ip", "").strip()
    ip = address(addr)
    if ip is None:
        addr = request.client.host if request.client else ""
        ip = address(addr)
        if ip is None:
            return addr                                  # the server's own name for it ("testclient")
    return str(ipaddress.ip_network(f"{ip}/64", strict=False)) if ip.version == 6 else addr


# past a limit of the login's throttle (auth.login_limits): the login refused
# before its password is checked
LOGIN_THROTTLED = "Previše neuspjelih pokušaja. Pokušaj ponovno za 15 minuta ili postavi novu lozinku."
# past the new passwords' throttle (auth.reset_post_limits, 6.12.2026): POST
# /reset refused before anything is hashed
RESET_THROTTLED = "Previše pokušaja. Pokušaj ponovno za 15 minuta."


@app.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...),
          next: str = Form("/")):
    """A login. Since 29.11.2026 throttled (auth.THROTTLE, auth.login_limits:
    5 failures for one email from one address in a sliding 15 minutes, 20
    for one email from anywhere, 50 from one address; the address
    _client_addr's): past a limit refused before the password is checked,
    LOGIN_THROTTLED, the `next` kept, and a refused attempt counts nothing.
    Each attempt is counted as a failure as it starts (so attempts sent at
    once cannot pass a limit together) and taken back when the password is
    right; a login forgets that email's failures from that address. An
    email with no account has its password checked against a dummy hash
    (auth.dummy_hash), so its answer takes as long as one for an account.
    The session carries the password's marker (`pw`, _session_user). An
    email past auth.EMAIL_MAX (320) characters, which no account's is, is
    never looked up (6.12.2026, the second security review): it is an
    email with no account, the rest of its way as any (the throttle's keys
    hold it as auth.email_key does)."""
    from urllib.parse import quote

    dest = _safe_next(next)
    addr = _client_addr(request)
    limits = auth.login_limits(email, addr, known=auth.is_known(request.cookies.get(auth.KNOWN_COOKIE), email))
    attempt = auth.THROTTLE.take(limits)
    if attempt is None:
        return RedirectResponse(f"/login?error={quote(LOGIN_THROTTLED)}&next={quote(dest)}", status_code=303)
    u = db.get_user_by_email(email) if len(email.strip()) <= auth.EMAIL_MAX else None
    stored = u.password_hash if u is not None else None
    right = auth.verify_password(password, stored or auth.dummy_hash()) and bool(stored)
    if not right:
        return RedirectResponse(f"/login?error=Pogrešan+email+ili+lozinka.&next={quote(dest)}",
                                status_code=303)
    auth.THROTTLE.drop(limits, attempt)              # the right password: no failure
    if not u.email_verified:
        # correct password but unproven inbox: re-issue the link instead of a dead end;
        # the days until an unconfirmed account goes start over with it (db.link_asked)
        db.link_asked(u.id)
        return _send_verification(request, u.email, u.name, u.sex)
    return _sign_in(request, u, dest)


def _sign_in(request: Request, u, dest: str):
    """A sign-in's success (POST /login's right password; since 7.12.2026
    a sign-in with Google too, one helper for both): this email's failed
    logins from this address forgotten (auth.login_pair), the session and
    where it lands (_logged_in), the known device's cookie (_known)."""
    auth.THROTTLE.forget(auth.login_pair(u.email, _client_addr(request)))
    return _known(_logged_in(request, u, dest), u.email)


def _known(response, email: str):
    """The known device's cookie on a login's answer (auth.KNOWN_COOKIE)."""
    response.set_cookie(auth.KNOWN_COOKIE, auth.make_known(email), max_age=auth.KNOWN_MAX_AGE_SECONDS,
                        httponly=True, secure=config.IS_PROD, samesite="lax")
    return response


def _logged_in(request: Request, u, dest: str):
    """A right password's session and where it lands (login's)."""
    # a new login is a new identity: whatever view as a member the session
    # held (26.11.2026) ends with the old one, and so does a tablet's lock
    # (17.12.2026; its guard lets no login through, so this is the rule, not a way)
    for key in _ACTING_KEYS + _LOCK_KEYS:
        request.session.pop(key, None)
    request.session["user_id"] = u.id
    # its password's marker (29.11.2026, _session_user): a reset elsewhere ends this session
    request.session["pw"] = auth.pw_marker(u.password_hash)
    # a staff account starts in the admin view (28.11.2026, the owner: "By
    # default when logging and opening the Admin's account I would put it in
    # the admin view mode"), landing where every login lands; a member's
    # account has no view
    if _is_staff(u):
        request.session["view"] = "admin"
    else:
        request.session.pop("view", None)
    # Owed osvrti are asked for once, on the first page this login renders —
    # the flag only arms the prompt, _pop_feedback_prompt decides if there is
    # anything to ask about. Staff (the trainer, the owner) book no termini.
    if not _is_staff(u):
        request.session["fb_prompt"] = True
    # New clients first complete their basic info (ime, prezime, datum) —
    # the profil page explains itself; staff are exempt.
    if not _is_staff(u) and not u.profile_complete:
        return RedirectResponse("/profil?dopuni=1", status_code=303)
    # Homepage by default; back to the page that bounced them here otherwise —
    # someone who clicked "Rezerviraj termin" must land in the calendar, not
    # back on the landing page mid-task.
    return RedirectResponse(dest, status_code=303)


@app.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request):
    return templates.TemplateResponse(request, "signup.html", _ctx(request, None))


@app.post("/signup")
def signup(request: Request, background: BackgroundTasks, name: str = Form(""), email: str = Form(...),
           password: str = Form(...), sex: str = Form(""), comment: str = Form("")):
    """A new account. Since 3.12.2026 "Spol" is asked (the owner: "lets make
    the "Spol" mandatory on signup with a third option for users which dont
    want to give that info"): f, m or x, refused without one (db.NO_SEX),
    asked after the email and the password are known good. Since 6.12.2026
    (the second security review) the password is hashed before the app
    looks whether the address has an account, so the answer for one with
    an account costs what one without does; and a sign-up for an address
    whose account is not verified is that account's sign-up anew
    (_account_exists).

    Since 10.12.2026 (a bot's account on production, its name an advert
    with a link; the owner: "yes, add both guards") two more refusals. The
    forms' trap: `comment`, a field both sign-up forms carry clipped to
    nothing (base.html's .hp-field: no person sees it, reaches it by Tab or
    hears it; no browser or password manager fills it), comes filled only from a
    program that fills every field. Such a form makes no account and sends
    no email, and is answered with the page a sign-up gets, so the program
    learns nothing; one line in the log, no address in it. And a name that
    holds markup or a web address is refused and says so (auth.name_ok)."""
    from urllib.parse import quote

    if config.signup_mode() == "closed":
        # the page itself says registration is closed; nothing is created
        return RedirectResponse(SIGNUP_CLOSED, status_code=303)
    email = email.strip().lower()
    if not auth.email_ok(email):                      # its column's 320 characters too
        return RedirectResponse(SIGNUP_BAD_EMAIL, status_code=303)
    if comment.strip():                               # the trap: nothing made, nothing sent, the page as for one sent
        print("[signup] the hidden field came filled: no account, no email")
        return _verify_page(request, email)
    # the name's column, as /profil (29.11.2026: past it the broad except below said "Račun već postoji")
    if len(name.strip()) > PROFILE_NAME_MAX:
        return RedirectResponse(f"/signup?error=Najviše+{PROFILE_NAME_MAX}+znakova.", status_code=303)
    if not auth.name_ok(name):
        return RedirectResponse("/signup?error=" + quote(NAME_REFUSED), status_code=303)
    if not config.email_allowed(email):
        return RedirectResponse(SIGNUP_NOT_INVITED, status_code=303)
    if not auth.password_ok(password):
        return RedirectResponse("/signup?error=Lozinka+mora+imati+barem+8+znakova.", status_code=303)
    try:
        chosen = db.read_sex(sex)
        if chosen is None:
            raise ValueError(db.NO_SEX)
    except ValueError as e:
        from urllib.parse import quote
        return RedirectResponse("/signup?error=" + quote(str(e)), status_code=303)
    if auth.THROTTLE.take(auth.signup_limits(_client_addr(request))) is None:
        from urllib.parse import quote
        return RedirectResponse("/signup?error=" + quote(SIGNUP_THROTTLED), status_code=303)
    password_hash = auth.hash_password(password)     # before the lookup: both answers cost the same
    existing = db.get_user_by_email(email)
    if existing is not None:
        return _account_exists(request, existing, background, password_hash, name, chosen)
    try:
        db.create_user(email, name, password_hash, sex=chosen)
    except Exception:
        # check-then-insert race: two simultaneous signups for the same email —
        # the unique constraint wins, the loser is answered as above
        existing = db.get_user_by_email(email)
        if existing is None:
            raise
        return _account_exists(request, existing, background, password_hash, name, chosen)
    return _send_verification(request, email, name.strip() or None, chosen, background)


# past the sign-ups' throttle (auth.signup_limits)
SIGNUP_THROTTLED = "Previše pokušaja registracije. Pokušaj ponovno za 15 minuta."
# a name with markup or a web address in it (auth.name_ok, 10.12.2026): the
# sign-up's, the profile's and the Google sign-up's completion page's
NAME_REFUSED = "Ime i prezime ne mogu sadržavati poveznicu ni znakove < i >."
# a sign-up's refusals of the address, each its way back (7.12.2026: a new
# address from Google meets the same ones, _google_signup_refusal): closed,
# the page says so; an address that is none; one not invited
SIGNUP_CLOSED = "/signup"
SIGNUP_BAD_EMAIL = "/signup?error=Neispravna+email+adresa."
SIGNUP_NOT_INVITED = "/signup?error=Registracija+je+samo+uz+poziv+trenera."


def _verify_page(request: Request, email: str, dev_link: str | None = None):
    return templates.TemplateResponse(request, "verify_sent.html", _ctx(
        request, None, email=email, dev_link=dev_link))


def _account_exists(request: Request, u, background: BackgroundTasks, password_hash: str, name: str,
                    sex: str | None):
    """A sign-up with an address that has an account (5.12.2026, the
    security review: "Račun već postoji" told anyone whether an address is
    a member): the page every sign-up gets; a verified account an email
    saying it exists, with the ways in (mailer.send_account_exists), the
    password typed not used (`password_hash`, its hash, made all the same:
    the sign-up's docstring). An unverified account is this sign-up's
    since 6.12.2026 (the second security review): its password, name and
    sex replaced by these (db.restart_signup), then its link sent as a
    new account's. The link's page verifies with the account's password
    (auth_verify_post), so the owner of an address who signs up after a
    stranger verifies with her own; until then the first sign-up's
    password stayed. Nobody has proven the inbox yet, so the last
    sign-up's values stand. One verified meanwhile is answered as a
    verified one."""
    if not u.email_verified:
        again = db.restart_signup(u.id, password_hash, name, sex)
        if again is not None:
            return _send_verification(request, again.email, again.name, again.sex, background)
    if (auth.THROTTLE.take(auth.verify_limits(u.email, _client_addr(request))) is not None
            and auth.take_auth_email()):
        base = config.PUBLIC_BASE_URL
        background.add_task(mailer.send_account_exists, u.email, f"{base}/login", f"{base}/forgot", u.name, u.sex)
    return _verify_page(request, u.email)


def _send_verification(request: Request, email: str, name: str | None = None, sex: str | None = None,
                       background: BackgroundTasks | None = None):
    """Email the verify link, or in dev show it on-page. Never on-page in prod —
    there the link would be world-readable. The email greets the member by
    his first name and says its welcome as his sex reads it (5.12.2026).
    Since the same day at most auth.VERIFY_EMAIL (2) to one address in 15
    minutes and auth.VERIFY_ADDR (30 since 7.12.2026, above the sign-ups'
    20 an address) asked from one (auth.verify_limits):
    past either none goes, the page as for one sent; since 6.12.2026 past
    the cap over every such email either (auth.take_auth_email). A
    sign-up's goes after the answer in production (`background`), so its
    page is the one an address with an account gets, as soon
    (_account_exists). The link's page asks for the account's password
    before it verifies anything (auth_verify_post, 6.12.2026)."""
    if (auth.THROTTLE.take(auth.verify_limits(email, _client_addr(request))) is None
            or not auth.take_auth_email()):
        return _verify_page(request, email)
    link = f"{config.PUBLIC_BASE_URL}/auth/verify?token={auth.make_verify_token(email)}"
    if background is not None and config.IS_PROD:
        background.add_task(mailer.send_verification_email, email, link, name, sex)
        return _verify_page(request, email)
    sent = mailer.send_verification_email(email, link, name, sex)
    if not sent and config.IS_PROD:
        # /login, not /signup: an unverified member logging in lands here too,
        # and with registration closed the signup page would only confuse them
        return RedirectResponse(
            "/login?error=Slanje+emaila+nije+uspjelo+—+javi+se+treneru.", status_code=303)
    return templates.TemplateResponse(request, "verify_sent.html", _ctx(
        request, None, email=email, dev_link=None if sent else link))


@app.post("/logout")
def logout(request: Request, uredaj: str = Form("")):
    """The way out. `uredaj` (30.11.2026, base.html's script): this
    browser's address for notifications, where they are switched on: whoever
    logs out gets none here any more (a shared phone), those of his other
    devices stay. Its own account's alone, the session's, never the
    member's while staff act as him."""
    uid = request.session.get("user_id")
    if uredaj and isinstance(uid, int):
        db.drop_push_device(uid, uredaj[:push.ENDPOINT_MAX + 1])
    request.session.clear()
    # the front page with the login window open over it (5.12.2026, the
    # owner: "when I press "odjava" I would like the app to land on the same
    # page as when I press "prijava" … they might not notice they logged out
    # otherwise"; until then the front page alone): base.html's script opens
    # it for ?prijava and takes the word out of the address
    return RedirectResponse("/?prijava=1", status_code=303)


@app.post("/pogled")
def pogled(request: Request, view: str = Form("")):
    """The switch between a staff account's two views (28.11.2026, the
    avatar's menu: "Pogled člana" in the admin view, "Admin pogled" in the
    member view): `view` the one to be in, landing on the front page, which
    both share (the owner: "The landing home page should exist in both
    modes"); a view that is none changes nothing. A staff route (a member
    403, a guest to the login; while staff act as a member, refused as he
    is)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    if view in VIEWS:
        request.session["view"] = view
    return RedirectResponse("/", status_code=303)


# ---------- editable copy ----------

@app.post("/copy/{key}")
def copy_save(request: Request, key: str, text: str = Form(""), index: str = Form(""),
              reset: str = Form(""), part: str = Form(""), remove: str = Form(""), add: str = Form(""),
              rod: str = Form("")):
    """Save one edited text (_copy_save), what is stored always the text as
    typed, its slash forms and all. Since 27.11.2026 (the slash forms) the
    editor's script posts the sex its page's reader reads as (`rod`: the
    editor's own, the member's on the trainer's view of a karton; nothing
    for none), and the answer then carries the text to show beside each it
    stores (_shown); with none, the answer as it was. A number typed where
    it may be the group's size is saved, and the answer's "note" says how a
    text names it (GROUP_NOTE, 1.12.2026)."""
    answer = _shown(_copy_save(request, key, text, index, reset, part, remove, add), rod if rod in grammar.SEX_CODES else None,
                    request)
    if reset == "1" or not copy.typed_size(text):
        return answer
    data = json.loads(answer.body)
    return JSONResponse({**data, "note": GROUP_NOTE}) if data.get("ok") else answer


# after a save that typed a number with people after it: said, never refused
# (another service may well be "do 6 osoba")
GROUP_NOTE = f"Spremljeno. Ako je to veličina grupe, napiši {copy.GROUP_TOKEN} umjesto broja, pa će uvijek biti točna."


def _shown(answer: JSONResponse, sex: str | None, request: Request) -> JSONResponse:
    """POST /copy/{key}'s answer for a page whose reader is of `sex` (the
    slash forms, 27.11.2026): beside each text it carries, the text that
    page shows (grammar.gendered, and the group's size for {grupa}), so the
    editor shows it once edit mode ends, no reload: "shown" beside a text
    ("text", and each of "also"), "shown_items" beside a list's "items",
    "shown_rows" beside a table's "rows". A refusal, a switch's or a photo's
    answer, and every answer for no sex with no {grupa} in it, stay as they
    were."""
    if sex is None and copy.GROUP_TOKEN.encode() not in answer.body:
        return answer
    data = json.loads(answer.body)
    if not data.get("ok"):
        return answer

    def read(text: str) -> str:
        return grammar.gendered(_with_group(text, request), sex)

    if isinstance(data.get("text"), str):
        data["shown"] = read(data["text"])
    for extra in data.get("also", ()):
        extra["shown"] = read(extra["text"])
    if "items" in data:
        data["shown_items"] = [read(t) for t in data["items"]]
    if "rows" in data:
        data["shown_rows"] = [[read(t) for t in row] for row in data["rows"]]
    return JSONResponse(data, status_code=answer.status_code)


def _copy_save(request: Request, key: str, text: str, index: str, reset: str, part: str, remove: str,
               add: str) -> JSONResponse:
    """Save one edited text (the in-place editor in base.html posts here).
    JSON in both directions: this is called by fetch, never by a form. The
    limit is the slot's, enforced here as well as in the browser; reset=1
    puts the template's default back. An emptied text is stored empty
    since 20.10.2026 (a visitor then gets nothing for it), except a
    required slot's, a number (copy.Slot.required), whose default comes
    back, as every text's did before. A list slot is edited
    one item at a time (see _copy_save_list); a flag slot is switched, its
    text "on" or "off" and nothing else. An image slot takes only reset=1,
    which removes its photo; a photo goes up through POST /copy/{key}/slika,
    so no text can ever land in an image slot. An announcement's field (a
    row, not a slot: aktualno.<id>.<field>) is edited the same way, by the
    type its field has (see _copy_save_announcement), and so is a gym
    card's (dvorana.<id>.<field>, see _copy_save_gym_card), a price list
    line's (cjenik.<id>.<field>, see _copy_save_price_item) and an upitnik
    question's (upitnik.<id>.<field>, see _copy_save_question). A rows slot
    (the opening hours) is edited a cell or a row at a time, and an
    emptied cell stays empty (see _copy_save_rows). An admin's alone since
    15.12.2026 (_admin_fetch)."""
    user, refused = _admin_fetch(request)
    if refused:
        return refused
    slot = copy.SLOTS.get(key)
    if slot is None:
        found = _announcement_field(key)
        if found is not None:
            return _copy_save_announcement(key, *found, text, reset, user.id)
        found = _gym_card_field(key)
        if found is not None:
            return _copy_save_gym_card(*found, text, index, reset, user.id)
        found = _price_item_field(key)
        if found is not None:
            return _copy_save_price_item(*found, text, reset, user.id)
        found = _upitnik_field(key)
        if found is not None:
            return _copy_save_question(*found, text, index, reset, user.id)
        return JSONResponse({"ok": False, "error": "Nepoznat tekst."}, status_code=404)
    if isinstance(slot, copy.ListSlot):
        return _copy_save_list(key, slot, text, index, reset, user.id)
    if isinstance(slot, copy.RowsSlot):
        return _copy_save_rows(key, slot, text, index, part, remove, add, reset, user.id)
    if isinstance(slot, copy.FlagSlot):
        if reset == "1":
            db.reset_copy(key)
            return JSONResponse({"ok": True, "on": slot.default, "default": True})
        if text not in ("on", "off"):
            return JSONResponse({"ok": False, "error": "Nepoznata vrijednost."}, status_code=400)
        db.set_copy(key, text, user.id)
        return JSONResponse({"ok": True, "on": text == "on", "default": False})
    if isinstance(slot, copy.ImageSlot):
        if reset != "1":
            return JSONResponse({"ok": False, "error": f"Sliku šalje /copy/{key}/slika."}, status_code=400)
        # the row first, so no page names a file that is gone; then the file
        old = copy.image_name(key, db.copy_texts())
        db.reset_copy(key)
        if old:
            storage.delete(old)
        return JSONResponse({"ok": True, "url": None, "default": True})
    cleaned = "" if reset == "1" else copy.clean(text)
    if len(cleaned) > slot.max:
        return JSONResponse({"ok": False, "error": f"Najviše {slot.max} znakova — ovo ih ima {len(cleaned)}."},
                            status_code=400)
    if reset == "1" or (not cleaned and slot.required):
        db.reset_copy(key)
        return JSONResponse({"ok": True, "text": slot.default, "default": True})
    # an emptied optional text is stored as "", a bazna cijena without its "od"
    answer = {"ok": True, "text": db.set_copy(key, cleaned, user.id), "default": False}
    # A price's first number is its bazna cijena too (23.11.2026): the base
    # of a price that held none ("na upit", a new card's) starts at the price
    # the gym owner types, the price applied on the day it is first offered.
    # Only from a text with no number to one: after that the base is his to
    # retype, and Zadano (above) never touches it. `also` names what changed
    # beside the saved text, for the editor to redraw (base.html).
    base = copy.BASE_OF.get(key)
    if base and _numeric(cleaned) and not _numeric(db.copy_texts().get(base, copy.SLOTS[base].default)):
        answer["also"] = [{"key": base, "text": db.set_copy(base, cleaned, user.id)}]
    return JSONResponse(answer)


# A row's field as the editor names it: an announcement's
# aktualno.<id>.<field>, a gym card's dvorana.<id>.<field> (year_price: an
# underscore), an upitnik question's upitnik.<id>.<field> (the upitnik's
# slots, upitnik.title or upitnik.part1.h, have no number there, and the
# old upitnik.q<n>.* keys are no key at all now, nor a follow-up's
# upitnik.<id>.followup_text since 27.10.2026). At most nine digits, so no
# id is past what the column can hold.
_ANNOUNCEMENT_KEY = re.compile(r"aktualno\.([1-9][0-9]{0,8})\.([a-z]+)")
_GYM_CARD_KEY = re.compile(r"dvorana\.([1-9][0-9]{0,8})\.([a-z_]+)")
_UPITNIK_KEY = re.compile(r"upitnik\.([1-9][0-9]{0,8})\.([a-z_]+)")
# a service of the price list, cjenik.<id>.<field> (1.12.2026; its slots,
# cjenik.title or cjenik.grupni8.price, have no number there)
_PRICE_ITEM_KEY = re.compile(r"cjenik\.([1-9][0-9]{0,8})\.([a-z_]+)")


def _row_field(pattern: re.Pattern, slots: dict, get, key: str) -> tuple[int, str, object] | None:
    """A virtual key's row, field and slot (`slots`: how each field is
    edited), or None: not such a key (`pattern`), a field such a row does
    not have, or a row that is not there (`get`, by id)."""
    m = pattern.fullmatch(key)
    if m is None or m.group(2) not in slots or get(int(m.group(1))) is None:
        return None
    return int(m.group(1)), m.group(2), slots[m.group(2)]


def _announcement_field(key: str) -> tuple[int, str, copy.Slot | copy.FlagSlot | copy.ImageSlot] | None:
    """A virtual key's card, field and slot (copy.ANNOUNCEMENT_SLOTS: how
    the field is edited), or None: not such a key, a field a card does not
    have, or a card that is not there."""
    return _row_field(_ANNOUNCEMENT_KEY, copy.ANNOUNCEMENT_SLOTS, db.announcement, key)


def _gym_card_field(key: str) -> tuple[int, str, copy.Slot | copy.ListSlot | copy.FlagSlot] | None:
    """The same for a gym card (dvorana.<id>.<field>, copy.GYM_CARD_SLOTS)."""
    return _row_field(_GYM_CARD_KEY, copy.GYM_CARD_SLOTS, db.gym_card, key)


def _price_item_field(key: str) -> tuple[int, str, copy.Slot] | None:
    """The same for a line of the price list (cjenik.<id>.<field>,
    copy.PRICE_ITEM_SLOTS)."""
    return _row_field(_PRICE_ITEM_KEY, copy.PRICE_ITEM_SLOTS, db.price_item, key)


def _upitnik_field(key: str) -> tuple[int, str, copy.Slot | copy.ListSlot] | None:
    """The same for an upitnik question (upitnik.<id>.<field>,
    copy.UPITNIK_QUESTION_SLOTS)."""
    return _row_field(_UPITNIK_KEY, copy.UPITNIK_QUESTION_SLOTS, db.upitnik_question, key)


def _copy_save_row(slot, text: str, reset: str, set_shown, set_text, also=None) -> JSONResponse:
    """A row's switch or text (an announcement's, a gym card's; an upitnik
    question's text, set_shown None: its switch is POST
    /upitnik/pitanje/{id}), answered as
    copy_save answers for a slot of its type: the switch takes "on" or
    "off" (reset=1: its default, on) and hands it to set_shown(on); a text
    is cleaned and capped and handed to set_text(cleaned), which stores it
    and returns what it stored: an emptied one stays empty (no row's text
    is required), and reset=1 hands it the row's placeholder, the slot's
    default, "default": true. `also` (a gym card's price, 23.11.2026)
    takes what a text save (never reset=1) stored and returns the other
    texts it changed with it, [{"key", "text"}], the answer's "also" when
    there are any. A setter's LookupError (the row deleted meanwhile) is
    the caller's to answer."""
    if isinstance(slot, copy.FlagSlot):
        if reset == "1":
            on = slot.default
        elif text in ("on", "off"):
            on = text == "on"
        else:
            return JSONResponse({"ok": False, "error": "Nepoznata vrijednost."}, status_code=400)
        set_shown(on)
        return JSONResponse({"ok": True, "on": on, "default": reset == "1"})
    if reset == "1":
        return JSONResponse({"ok": True, "text": set_text(slot.default), "default": True})
    cleaned = copy.clean(text)
    if len(cleaned) > slot.max:
        return JSONResponse({"ok": False, "error": f"Najviše {slot.max} znakova — ovo ih ima {len(cleaned)}."},
                            status_code=400)
    answer = {"ok": True, "text": set_text(cleaned), "default": False}
    more = also(answer["text"]) if also is not None else []
    if more:
        answer["also"] = more
    return JSONResponse(answer)


def _copy_save_announcement(key: str, ann_id: int, field: str, slot, text: str, reset: str,
                            user_id: int) -> JSONResponse:
    """One change to an announcement's field, answered as copy_save answers
    for a slot of its type: the switch and a text as _copy_save_row does
    (an emptied text stays empty, reset=1 is the new card's placeholder
    again, copy.ANNOUNCEMENT_BLANK); the photo only reset=1, which removes
    the row's name and the file. A card deleted meanwhile answers 404, as an
    unknown key does."""
    try:
        if isinstance(slot, copy.ImageSlot):
            if reset != "1":
                return JSONResponse({"ok": False, "error": f"Sliku šalje /copy/{key}/slika."}, status_code=400)
            old = db.set_announcement_image(ann_id, None, user_id)    # the row first, then the file
            if old:
                storage.delete(old)
            return JSONResponse({"ok": True, "url": None, "default": True})
        return _copy_save_row(
            slot, text, reset, lambda on: db.set_announcement_shown(ann_id, on, user_id),
            lambda cleaned: db.set_announcement_field(ann_id, copy.ANNOUNCEMENT_COLUMNS[field], cleaned, user_id))
    except LookupError:
        return JSONResponse({"ok": False, "error": "Nepoznat tekst."}, status_code=404)


def _copy_save_gym_card(card_id: int, field: str, slot, text: str, index: str, reset: str,
                        user_id: int) -> JSONResponse:
    """One change to a gym card's field (dvorana.<id>.<field>), answered as
    copy_save answers for a slot of its type: the switch and a text as an
    announcement's (_copy_save_row; an emptied text stays empty, reset=1 is
    the new card's placeholder again, copy.GYM_CARD_BLANK); a list, the
    bullets or the extra lines (20.10.2026), as a list slot's, one item at
    a time by `index` (_edit_list), kept in the column its field names, and
    reset=1 puts the new card's back: its two bullets, no extra lines. A
    card deleted meanwhile answers 404, as an unknown key does."""
    try:
        if isinstance(slot, copy.ListSlot):
            if reset == "1":
                items = db.set_gym_card_list(card_id, field, list(slot.default), user_id)
                return JSONResponse({"ok": True, "items": items, "default": True})
            card = db.gym_card(card_id)
            if card is None:
                raise LookupError(f"no gym card {card_id}")
            items = card.list_items(field)
            return _edit_list(items, items == list(slot.default), slot, text, index,
                              lambda changed: db.set_gym_card_list(card_id, field, changed, user_id))
        base = copy.GYM_CARD_BASE_OF.get(field)

        def first_price(stored: str) -> list[dict]:
            """The card's own price's first number is its bazna cijena too
            (23.11.2026), as a price slot's is (copy_save): when the price
            now holds a number and its base column none."""
            card = db.gym_card(card_id)
            if card is None or not _numeric(stored) or _numeric(getattr(card, base)):
                return []
            return [{"key": f"dvorana.{card_id}.{base}",
                     "text": db.set_gym_card_field(card_id, copy.GYM_CARD_COLUMNS[base], stored, user_id)}]

        return _copy_save_row(
            slot, text, reset, lambda on: db.set_gym_card_shown(card_id, on, user_id),
            lambda cleaned: db.set_gym_card_field(card_id, copy.GYM_CARD_COLUMNS[field], cleaned, user_id),
            also=first_price if base else None)
    except LookupError:
        return JSONResponse({"ok": False, "error": "Nepoznat tekst."}, status_code=404)


def _copy_save_price_item(item_id: int, field: str, slot, text: str, reset: str, user_id: int) -> JSONResponse:
    """One change to a line of the price list (cjenik.<id>.<field>,
    1.12.2026), answered as a gym card's text (_copy_save_row): the first
    number typed into its price is its bazna cijena too, while that holds
    none. A line deleted meanwhile answers 404, as an unknown key does."""
    def first_price(stored: str) -> list[dict]:
        item = db.price_item(item_id)
        if item is None or not _numeric(stored) or _numeric(item.base_price):
            return []
        return [{"key": f"cjenik.{item_id}.base_price",
                 "text": db.set_price_item_field(item_id, "base_price", stored, user_id)}]

    try:
        return _copy_save_row(slot, text, reset, None,
                              lambda cleaned: db.set_price_item_field(item_id, field, cleaned, user_id),
                              also=first_price if field == "price" else None)
    except LookupError:
        return JSONResponse({"ok": False, "error": "Nepoznat tekst."}, status_code=404)


def _copy_save_question(question_id: int, field: str, slot, text: str, index: str, reset: str,
                        user_id: int) -> JSONResponse:
    """One change to an upitnik question's text (upitnik.<id>.<field>),
    answered as copy_save answers for a slot of its type: a text as a gym
    card's (_copy_save_row; an emptied text stays empty, reset=1 is a new
    question's placeholder again, copy.UPITNIK_BLANK); the options as a
    list slot's, one item at a time by `index` (_edit_list), and reset=1
    puts the two placeholders back. The options keep at least
    upitnik.MIN_OPTIONS: removing one past that is refused, or a choice
    has nothing to choose (a client's answer is an option's text, so an
    option re-worded or removed never garbles one already stored). An
    option re-worded in place (27.10.2026) carries into the conditions
    that named it (db.set_upitnik_question_options: renamed). A question
    deleted meanwhile answers 404, as an unknown key does."""
    try:
        if isinstance(slot, copy.ListSlot):
            if reset == "1":
                items = db.set_upitnik_question_options(question_id, list(slot.default), user_id)
                return JSONResponse({"ok": True, "items": items, "default": True})
            question = db.upitnik_question(question_id)
            if question is None:
                raise LookupError(f"no upitnik question {question_id}")
            items = question.option_items
            if len(items) <= upitnik.MIN_OPTIONS and not copy.clean(text):
                try:
                    removes = 0 <= int(index) < len(items)   # an emptied item at an index removes it (_edit_list)
                except ValueError:
                    removes = False
                if removes:
                    return JSONResponse({"ok": False, "error": "Pitanje treba bar dva odgovora."}, status_code=400)
            before = list(items)                        # _edit_list changes items in place
            return _edit_list(items, items == list(slot.default), slot, text, index,
                              lambda changed: db.set_upitnik_question_options(
                                  question_id, changed, user_id, renamed=_renamed(before, changed, index)))
        return _copy_save_row(
            slot, text, reset, None,
            lambda cleaned: db.set_upitnik_question_field(question_id, copy.UPITNIK_QUESTION_COLUMNS[field],
                                                          cleaned, user_id))
    except LookupError:
        return JSONResponse({"ok": False, "error": "Nepoznat tekst."}, status_code=404)


def _renamed(before: list[str], after: list[str], index: str) -> tuple[str, str] | None:
    """The option an edit re-worded, (old text, new text): one replaced in
    place, at an index within the list, the list as long as it was. None
    for an option added, removed, or saved as it was."""
    try:
        i = int(index)
    except ValueError:
        return None
    if 0 <= i < len(before) == len(after) and before[i] != after[i]:
        return before[i], after[i]
    return None


def _copy_save_list(key: str, slot: copy.ListSlot, text: str, index: str, reset: str,
                    user_id: int) -> JSONResponse:
    """One change to a list slot. reset=1 puts the default list back; any
    other change is _edit_list's, made to the stored list (no row: the
    default list) and stored as the slot's one row. (An upitnik question's
    options were list slots until 26.10.2026: a row's since,
    _copy_save_question.)"""
    if reset == "1":
        db.reset_copy(key)
        return JSONResponse({"ok": True, "items": list(slot.default), "default": True})
    stored = db.copy_texts().get(key)
    items = copy.load_items(stored, slot)
    return _edit_list(items, stored is None, slot, text, index,
                      lambda items: db.set_copy(key, copy.dump_items(items), user_id))


def _copy_save_rows(key: str, slot: copy.RowsSlot, text: str, index: str, part: str, remove: str, add: str,
                    reset: str, user_id: int) -> JSONResponse:
    """One change to a rows slot (the landing's opening hours), made to the
    stored rows (no row: the default rows) and stored as the slot's one
    row: reset=1 puts the default rows back; add=1 appends a row of
    placeholders (copy.ROW_BLANK), at most max_rows; index=i with remove=1
    removes row i; index=i with part ("0" or "1") sets that cell to `text`,
    cleaned and capped as every text is. An emptied cell stays empty, the
    one text with no default to come back (a row has none per cell), and a
    row left with two empty cells goes. The answer is always the whole
    table, so the editor redraws it with fresh indexes."""
    def ok(rows: list[list[str]], default: bool) -> JSONResponse:
        return JSONResponse({"ok": True, "rows": rows, "default": default})

    def bad(error: str) -> JSONResponse:
        return JSONResponse({"ok": False, "error": error}, status_code=400)

    if reset == "1":
        db.reset_copy(key)
        return ok([list(row) for row in slot.default], True)
    rows = copy.load_rows(db.copy_texts().get(key), slot)
    if add == "1":
        if len(rows) >= slot.max_rows:
            return bad(f"Najviše {slot.max_rows} redova.")
        rows.append(list(copy.ROW_BLANK))
    else:
        try:
            i = int(index)
        except ValueError:
            return bad("Nepoznat red.")
        if not 0 <= i < len(rows):
            return bad("Nepoznat red.")
        if remove == "1":
            del rows[i]
        elif part in ("0", "1"):
            cleaned = copy.clean(text)
            if len(cleaned) > slot.max_chars:
                return bad(f"Najviše {slot.max_chars} znakova — ovo ih ima {len(cleaned)}.")
            rows[i][int(part)] = cleaned
            if not any(rows[i]):
                del rows[i]
        else:
            return bad("Nepoznato polje.")
    db.set_copy(key, copy.dump_rows(rows), user_id)
    return ok(rows, False)


def _edit_list(items: list[str], untouched: bool, slot: copy.ListSlot, text: str, index: str,
               write) -> JSONResponse:
    """One change to a list (a list slot's, a gym card's lists): `index`
    says which item: 0..n-1 replaces that item with `text`, n appends `text`
    as a new one, and an empty text removes the item at `index` (with no
    index, or at n, there is nothing to remove and nothing changes: the
    answer's "default" is then `untouched`). The slot's limits hold. A
    changed list goes to write(items). The answer is always the whole list,
    so the editor can redraw it with fresh indexes."""
    def ok(items: list[str], default: bool) -> JSONResponse:
        return JSONResponse({"ok": True, "items": items, "default": default})

    def bad(error: str) -> JSONResponse:
        return JSONResponse({"ok": False, "error": error}, status_code=400)

    cleaned = copy.clean(text)
    try:
        i = int(index) if index.strip() else None
    except ValueError:
        return bad("Nepoznata stavka.")
    if i is None:
        return bad("Nepoznata stavka.") if cleaned else ok(items, untouched)
    if not 0 <= i <= len(items):
        return bad("Nepoznata stavka.")
    if not cleaned:
        if i == len(items):
            return ok(items, untouched)
        del items[i]
    else:
        if len(cleaned) > slot.max_chars:
            return bad(f"Najviše {slot.max_chars} znakova — ovo ih ima {len(cleaned)}.")
        if i == len(items):
            if len(items) >= slot.max_items:
                return bad(f"Najviše {slot.max_items} stavki.")
            items.append(cleaned)
        else:
            items[i] = cleaned
    write(items)
    return ok(items, False)


# An announcement's photo (copy.ImageSlot) arrives as a phone took it: a
# camera's JPEG is a few MB, 15 leaves room for the biggest. What is kept is
# the shrunk JPEG, a few hundred kB.
IMAGE_MB = 15
IMAGE_PX = 1600      # its long side once stored, at most: a card on a wide screen, twice over
_IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")
# what Pillow must find inside, whatever the name says; MPO is a phone's JPEG
# that carries a second picture (a depth map), Pillow's name for it
_IMAGE_FORMATS = ("JPEG", "MPO", "PNG", "WEBP")
# the decoders that may look at an upload at all (6.12.2026, Image.open's
# formats): MPO has none of its own in Pillow, JPEG's opens it (a KeyError
# for "MPO" there refused every PNG and WebP)
_IMAGE_DECODERS = ("JPEG", "PNG", "WEBP")
_IMAGE_UNSUPPORTED = "Nepodržan format — dozvoljeno: jpg, png, webp."
# the most pixels an image may decode to (29.11.2026): the container has
# 512 MB, and a one-colour PNG or WebP of 13 000 × 13 000, a few hundred kB
# under the 15 MB cap, decodes whole to hundreds of MB (draft shrinks a
# JPEG alone: a phone's 48 MP photo decodes at a quarter or less, far under
# this; one past twice Pillow's own 89 MP, a 200 MP photo among them, is
# refused at open by Pillow itself, ImageTooBig: until 6.12.2026 this said
# such a photo decoded at a quarter)
IMAGE_MAX_PIXELS = 40_000_000
IMAGE_TOO_BIG = "Slika je prevelika — najviše 40 megapiksela."
# a PNG's (6.12.2026, the second security review): no draft shrinks it, so
# one of just under 40 MP, a few hundred kB of one colour, decoded whole to
# 160 MB and the shrink made two more copies of it, about 480 MB of the
# container's 512. At 16 MP it is 64 MB, made once.
IMAGE_MAX_PIXELS_PNG = 16_000_000
IMAGE_TOO_BIG_PNG = "Slika je prevelika — PNG najviše 16 megapiksela."
# a WebP's (the same day's second batch): no draft either, and Pillow's
# WebP decoder holds its own full-size buffers beside the image (two
# canvases and a copy of the bytes): at 16 MP the decode peaked at about
# 255 MB, measured; at 8 MP half of it
IMAGE_MAX_PIXELS_WEBP = 8_000_000
IMAGE_TOO_BIG_WEBP = "Slika je prevelika — WebP najviše 8 megapiksela."
# one image decoded at a time in the process (6.12.2026, the same review):
# uploads at once each held their own copies, which the caps above count
# one at a time
_IMAGE_LOCK = threading.Lock()


class ImageTooBig(ValueError):
    """_shrink_image's refusal of an image of too many pixels (29.11.2026),
    told apart from one it cannot read ("Nepodržan format"): its sentence
    is the one to show (_image_cap's, of its kind), which every route that
    shrinks an image prints as it is."""


def _image_cap(kind: str | None) -> tuple[int, str]:
    """The most pixels an image of `kind` (Pillow's format) may decode to,
    and its refusal: a PNG IMAGE_MAX_PIXELS_PNG, a WebP
    IMAGE_MAX_PIXELS_WEBP (6.12.2026), anything else (a JPEG, an MPO)
    IMAGE_MAX_PIXELS. Read at the call, so a test may lower one."""
    if kind == "PNG":
        return IMAGE_MAX_PIXELS_PNG, IMAGE_TOO_BIG_PNG
    if kind == "WEBP":
        return IMAGE_MAX_PIXELS_WEBP, IMAGE_TOO_BIG_WEBP
    return IMAGE_MAX_PIXELS, IMAGE_TOO_BIG


def _kind_by_bytes(raw: Path) -> str | None:
    """"PNG" or "WEBP" by a file's first bytes, else None: a header Pillow
    refuses as a bomb at open has no format yet, and its refusal says the
    sentence of its kind (_image_cap)."""
    with raw.open("rb") as f:
        head = f.read(12)
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    return "WEBP" if head[:4] == b"RIFF" and head[8:12] == b"WEBP" else None


def _small(im, px: int):
    """A decoded image at `px` on its long side at most (never enlarged),
    in as little memory as it can (6.12.2026, the second security review:
    the shrink turned and converted the full-size image first, two copies
    more of it). RGB and grey shrink as they are, the decoded image
    itself made the small one. RGBA and grey with alpha lose the alpha in
    the JPEG anyway, as the conversion to RGB always dropped it, and
    Pillow resizes them through a premultiplied copy of the whole: their
    colour bands are shrunk one at a time instead, so the most held at
    once is the image and one band of it, and the look is the one the
    conversion first gave. Any other mode (a palette, 1-bit, 16-bit grey,
    CMYK) is converted to RGB first, as before: a palette or 1-bit image
    resized in its palette would lose its smoothness, and such a copy is
    small or within the caps (a PNG's 16 MP, a JPEG at its draft's size)."""
    from PIL import Image

    if im.mode in ("RGB", "L"):
        im.thumbnail((px, px))
        return im
    if im.mode in ("RGBA", "LA"):
        bands = []
        for band in im.mode[:-1]:
            one = im.getchannel(band)
            one.thumbnail((px, px))
            bands.append(one)
        return Image.merge(im.mode[:-1], bands)
    photo = im.convert("RGB")
    photo.thumbnail((px, px))
    return photo


def _shrink_image(raw: Path, px: int = IMAGE_PX) -> bytes:
    """A photo as the app keeps it, from the file an upload was spooled to
    (`raw`, already under IMAGE_MB): turned upright (a phone keeps the
    rotation in EXIF), shrunk to `px` on its long side (IMAGE_PX, 1600, by
    default; never enlarged) and saved as a progressive JPEG with no EXIF
    at all (the camera, the place and the time stay out of it); its bytes.
    ValueError: no image Pillow can read, a broken one, one of a kind not
    in _IMAGE_FORMATS, whatever its name says; ImageTooBig (a ValueError
    too, 29.11.2026) for one of too many pixels once its draft is set,
    refused before anything decodes it, Pillow's own decompression-bomb
    refusal of a header past twice its limit among them. An announcement's photo
    (copy_image_upload) and, since 23.11.2026, a member's monthly photo on
    the karton (karton_photo); since 25.11.2026 a karton document that is an
    image, at DOC_PX (_store_document).

    Since 6.12.2026 (the second security review): only the decoders of
    _IMAGE_FORMATS ever look at an upload (_IMAGE_DECODERS); a JPEG
    (MPO too) is held to IMAGE_MAX_PIXELS as before, a PNG, which decodes
    whole, to IMAGE_MAX_PIXELS_PNG (16 MP), a WebP to IMAGE_MAX_PIXELS_WEBP
    (8 MP, the second batch), each with its sentence (_image_cap,
    ImageTooBig's); the image is decoded once and made small first
    (_small), then turned upright and converted to RGB, small, so no
    second full-size copy is made; and one image is decoded at a time in
    the process (_IMAGE_LOCK, held to the JPEG's bytes)."""
    import io

    from PIL import Image, ImageOps

    with _IMAGE_LOCK:
        try:
            with Image.open(raw, formats=_IMAGE_DECODERS) as im:
                if im.format not in _IMAGE_FORMATS:
                    raise ValueError(f"not a photo: {im.format}")
                # a JPEG decodes straight at the smallest scale the shrink
                # still has room in: a 48 MP photo at a quarter, in a
                # sixteenth of the memory
                scale = min(1, px / max(im.size))
                im.draft("RGB", (max(1, round(im.width * scale)), max(1, round(im.height * scale))))
                cap, too_big = _image_cap(im.format)
                if im.width * im.height > cap:                   # the header's size, nothing decoded yet
                    raise ImageTooBig(too_big)
                photo = ImageOps.exif_transpose(_small(im, px)).convert("RGB")
        except ImageTooBig:
            raise
        except Image.DecompressionBombError as e:            # Pillow's own, at open: past twice its 89 MP
            raise ImageTooBig(_image_cap(_kind_by_bytes(raw))[1]) from e
        except Exception as e:                               # not an image Pillow can read, or a broken one
            raise ValueError("not a photo") from e
        out = io.BytesIO()
        photo.save(out, "JPEG", quality=82, progressive=True)        # no exif= given: none is written
        return out.getvalue()


@app.post("/copy/{key}/slika")
def copy_image_upload(request: Request, key: str, slika: UploadFile | None = File(None)):
    """Put a photo behind an announcement: the editor's file picker posts it
    here (multipart, the file as `slika`), JSON back as from POST /copy/{key}.
    Turned upright (a phone keeps the rotation in EXIF), shrunk to IMAGE_PX
    on its long side (never enlarged) and kept as a progressive JPEG with no
    EXIF at all: the camera, the place and the time stay off a public page.
    Each upload gets a new name, which is what lets /slika have browsers keep
    a photo for good; the slot's previous photo is deleted once the new one
    is recorded. Removing it is reset=1 on POST /copy/{key}. An
    announcement's photo (aktualno.<id>.image, a row's) goes the same way.
    An admin's alone since 15.12.2026 (_admin_fetch)."""
    user, refused = _admin_fetch(request)
    if refused:
        return refused
    slot, ann_id = copy.SLOTS.get(key), None
    if slot is None:
        found = _announcement_field(key)
        if found is None:
            return JSONResponse({"ok": False, "error": "Nepoznat tekst."}, status_code=404)
        ann_id, _, slot = found
    if not isinstance(slot, copy.ImageSlot):
        return JSONResponse({"ok": False, "error": "Ovdje ne ide slika."}, status_code=400)

    def bad(error: str) -> JSONResponse:
        return JSONResponse({"ok": False, "error": error}, status_code=400)

    if slika is None or Path(slika.filename or "").suffix.lower() not in _IMAGE_SUFFIXES:
        return bad(_IMAGE_UNSUPPORTED)
    import secrets
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:       # whatever is left in it goes, a refusal's bytes too
        raw, out = Path(tmp) / "upload", Path(tmp) / "slika.jpg"
        # spooled first in 1 MB chunks, as _save_video does: the cap trips
        # before Pillow reads a byte, let alone storage
        total = 0
        with raw.open("wb") as f:
            while chunk := slika.file.read(1 << 20):
                total += len(chunk)
                if total > IMAGE_MB * 1024 * 1024:
                    return bad(f"Slika je veća od {IMAGE_MB} MB.")
                f.write(chunk)
        try:
            out.write_bytes(_shrink_image(raw))          # upright, small, bare (above)
        except ImageTooBig as e:
            return bad(str(e))
        except ValueError:
            return bad(_IMAGE_UNSUPPORTED)
        # a new name at every upload: an announcement's carries its card's id
        # (aktualno-3-…), a slot's its key
        stem = f"aktualno-{ann_id}" if ann_id is not None else key.replace(".", "-")
        name = f"{stem}-{secrets.token_hex(8)}.jpg"
        storage.save(name, out, "image/jpeg")
    if ann_id is not None:
        try:
            old = db.set_announcement_image(ann_id, name, user.id)
        except LookupError:                              # the card was deleted while its photo went up
            storage.delete(name)
            return JSONResponse({"ok": False, "error": "Nepoznat tekst."}, status_code=404)
    else:
        old = copy.image_name(key, db.copy_texts())
        db.set_copy(key, name, user.id)
    if old:
        storage.delete(old)
    return JSONResponse({"ok": True, "url": f"/slika/{name}"})


@app.get("/slika/{name}")
def slika(name: str):
    """An announcement's photo, for anyone: the landing is public, and so is
    what is on it. The one exception to "media only through the auth-gated
    /media": it serves a name only while an announcement (or an ImageSlot
    row) holds it, a hidden card's too (its editor sees it), so no
    programme's media (a client's content) can be reached through it, nor a
    photo once it is replaced or removed. A name is new with every upload, so
    the file may be cached for a year, immutable. On R2 the bytes are proxied,
    not redirected: /media's presigned link is for private access, a new URL
    on every request that no cache can keep; a public page wants one stable
    address the browser can keep."""
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(status_code=404)
    texts = db.copy_texts()
    held = {copy.image_name(k, texts) for k, s in copy.SLOTS.items() if isinstance(s, copy.ImageSlot)}
    held |= {a.image for a in db.announcements(all=True) if a.image}
    if name not in held:
        raise HTTPException(status_code=404)
    cache = {"Cache-Control": "public, max-age=31536000, immutable"}
    if storage.r2_enabled():
        try:
            body, _ = storage.stream(name)
        except FileNotFoundError:
            raise HTTPException(status_code=404)

        def chunks():
            try:
                while chunk := body.read(64 * 1024):
                    yield chunk
            finally:
                body.close()
        return StreamingResponse(chunks(), media_type="image/jpeg", headers=cache)
    path = storage.local_path(name)
    if not path.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(path, media_type="image/jpeg", headers=cache)


# ---------- calendar ----------

def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    """Public landing — the shop window. Booking lives at /raspored (auth).

    The gallery is whatever images sit in static/gallery/ (sorted by name) —
    adding a photo is a file drop, not a code change.
    """
    gallery_dir = Path(__file__).parent / "static" / "gallery"
    gallery = sorted(
        f.name for f in gallery_dir.glob("*")
        if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
    ) if gallery_dir.is_dir() else []
    user = current_user(request)
    plans = db.active_plan_kinds(user.id) if user else set()
    # the online plan's tier: of the three QMove cards, the one that is his
    my_tier = db.online_tier(user.id) if user else None
    # members always see prices; guests see them unless PUBLIC_PRICES=off
    show_prices = bool(user) or config.prices_public()
    texts = db.copy_texts()
    # the announcements (#aktualno): a visitor's are the shown ones; an
    # editor's every one, a hidden one marked off, and "+ Dodaj najavu"
    # while there is room for another
    editor = _can_edit_texts(user)
    news = db.announcements(all=editor)
    # the gym's cards (#dvorana) the same way, and "+ Dodaj karticu"; a
    # card's note names its other plans (plan_labels)
    gym = db.gym_cards(all=editor)
    return templates.TemplateResponse(request, "landing.html", _ctx(
        request, user, copy_texts=texts, gallery=gallery, my_plans=plans, my_tier=my_tier,
        show_prices=show_prices, announcements=news,
        can_add=editor and len(news) < db.MAX_ANNOUNCEMENTS,
        gym_cards=gym, can_add_gym=editor and len(gym) < db.MAX_GYM_CARDS, plan_labels=PLAN_LABELS))


# ---------- the announcements: add, delete and move (their fields: POST /copy/{key}) ----------

@app.post("/aktualno/nova")
def aktualno_nova(request: Request):
    """The editor's "+ Dodaj najavu" (edit mode, a plain form): a new card
    after the last one, with placeholder texts to retype in place, shown, no
    photo. Back to the landing's announcements; at the cap with a sentence
    why."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    if db.add_announcement(user.id) is None:
        return RedirectResponse(f"/?error=Najviše+{db.MAX_ANNOUNCEMENTS}+najava.#aktualno", status_code=303)
    return RedirectResponse("/#aktualno", status_code=303)


@app.post("/aktualno/{ann_id}/obrisi")
def aktualno_obrisi(request: Request, ann_id: int):
    """The editor's "Obriši najavu" (edit mode, a plain form the pill sends
    at its second tap): the card goes, then its photo's file. A card already
    gone is nothing to do."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    image = db.delete_announcement(ann_id)
    if image:
        storage.delete(image)
    return RedirectResponse("/#aktualno", status_code=303)


@app.post("/dvorana/{card_id}/gumb")
def dvorana_gumb(request: Request, card_id: int, plan: str = Form("")):
    """The editor's "Gumb otvara" on a gym card that stands for no plan (a
    fetch, 30.11.2026): the plan whose payment window its button opens, ""
    for the contact (db.set_gym_card_buys)."""
    user, redirect = _require_admin(request)
    if redirect:
        return JSONResponse({"ok": False}, status_code=401)
    try:
        db.set_gym_card_buys(card_id, plan, user.id)
    except LookupError:
        return JSONResponse({"ok": False}, status_code=404)
    except ValueError:
        return JSONResponse({"ok": False}, status_code=400)
    return JSONResponse({"ok": True})


@app.post("/aktualno/{ann_id}/pomak")
def aktualno_pomak(request: Request, ann_id: int, smjer: str = Form("")):
    """The editor's ↑ / ↓ (edit mode, a plain form, 29.10.2026): the card
    trades places with the one before it (smjer=gore) or after it (dolje),
    in the order of every card, the hidden too. Back to it on the landing
    (#najava-<id>, the editor's article; the page comes back in edit mode,
    the one-shot flag base.html sets). At either end, for a card gone or a
    direction that is neither, nothing moves and it comes back the same
    way."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    db.move_announcement(ann_id, smjer, user.id)
    return RedirectResponse(f"/#najava-{ann_id}", status_code=303)


# ---------- the gym's cards: add and delete (their fields: POST /copy/{key}) ----------

@app.post("/dvorana/nova")
def dvorana_nova(request: Request):
    """The editor's "+ Dodaj karticu" (edit mode, a plain form): a new card
    after the last of the gym's, with placeholder texts to retype in place,
    shown, standing for no plan (its own price, the contact for a button).
    Back to the gym's section; at the cap with a sentence why."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    if db.add_gym_card(user.id) is None:
        return RedirectResponse(f"/?error=Najviše+{db.MAX_GYM_CARDS}+kartica.#dvorana", status_code=303)
    return RedirectResponse("/#dvorana", status_code=303)


@app.post("/dvorana/{card_id}/obrisi")
def dvorana_obrisi(request: Request, card_id: int):
    """The editor's "Obriši karticu" (edit mode, a plain form the pill sends
    at its second tap). A card already gone is nothing to do."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    db.delete_gym_card(card_id)
    return RedirectResponse("/#dvorana", status_code=303)


@app.get("/cjenik", response_class=HTMLResponse)
def cjenik(request: Request):
    """The price list, a tab of its own (the night of 30.11.2026), a card a
    service: the app's plans at their own price slots, then since 1.12.2026
    the gym owner's other services (db.price_items), by section. **It sells
    nothing**: no button pays, books or opens a window (the gym owner's
    decision, the owner: "lets remove the payment buttons from the cjenik
    tab completely"); one line says where a plan is chosen and who to ask
    for the rest, and a member's running plans say they are his. For
    everyone (the owner's answer: "Visitors too"), as the landing's prices
    are, so while PUBLIC_PRICES=off hides prices from guests one is sent to
    log in and has no link to it (base.html). Staff have it in both views
    (Sadržaj → Cjenik in the admin's), so it is a shared page."""
    user = current_user(request)
    if user is None and not config.prices_public():
        from urllib.parse import quote
        return RedirectResponse(f"/login?next={quote('/cjenik')}", status_code=303)
    today = config.today()
    running = [m for m in db.memberships_for(user.id) if m.is_active(today)] if user is not None else []
    online = next((m for m in running if m.plan == "online"), None)
    services = db.price_items()
    return templates.TemplateResponse(request, "cjenik.html", _ctx(
        request, user, copy_texts=db.copy_texts(), tiers=ONLINE_TIERS, pakets=PAKETI, services=services,
        my_tier=(online.tier if online.tier in ONLINE_TIERS else ONLINE_TIERS[0]) if online is not None else None,
        mine={m.plan for m in running}, SERVICE=copy.PRICE_ITEM_SLOTS,
        can_add_service=_can_edit_texts(user) and sum(map(len, services.values())) < db.MAX_PRICE_ITEMS))


# ---------- the price list's own services: add and delete (their fields: POST /copy/{key}) ----------

@app.post("/cjenik/stavka/nova")
def cjenik_nova(request: Request, section: str = Form("")):
    """The editor's "+ Dodaj uslugu" under a section (edit mode, a plain
    form): a new card at its end, with placeholder texts to retype in place.
    Back to that section; a section that is none, or the cap, says why."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    try:
        item = db.add_price_item(section, user.id)
    except ValueError:
        return RedirectResponse("/cjenik?error=Nepoznat+dio+cjenika.", status_code=303)
    if item is None:
        return RedirectResponse(f"/cjenik?error=Najviše+{db.MAX_PRICE_ITEMS}+usluga.#cj-{section}", status_code=303)
    return RedirectResponse(f"/cjenik#cj-{section}", status_code=303)


@app.post("/cjenik/stavka/{item_id}/obrisi")
def cjenik_obrisi(request: Request, item_id: int):
    """The editor's "Obriši uslugu" (edit mode, a plain form the pill sends
    at its second tap). A service already gone is nothing to do."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    section = db.delete_price_item(item_id)
    return RedirectResponse("/cjenik" + (f"#cj-{section}" if section else ""), status_code=303)


def _subscribed_tier(m, table: dict) -> dict | None:
    """The tier ({"sessions", "amount"}) a card subscription of a tiered plan
    pays for, from Stripe's prices; None with no subscription, a flat plan, or no prices.
    The tier switch offers the others. The card's Cijena is the price slots
    like every price since 18.10.2026; its Paket fact says the tier."""
    pr = table.get(m.plan)
    if not (m.stripe_subscription_id and pr and pr.get("tiers")):
        return None
    return next((t for t in pr["tiers"] if t["sessions"] == m.sessions_per_cycle), None)


def _extension_text(days: int, extra: int) -> str:
    """What an extension gave, in words: "10 dana", with trainings added
    "10 dana i 2 treninga" (the member's card, staff's page, its flashes)."""
    said = f"{days} {plural(days, 'dan', 'dana', 'dana')}"
    return said + (f" i {extra} {plural(extra, 'trening', 'treninga', 'treninga')}" if extra else "")


def _slots_view(m, today: date) -> dict:
    """A plan held by termini as its pages show it: "left" of "of" (those of
    the uplate that still have some; with none, of the newest uplata),
    "dates", what follows "vrijede do": "28.12.2026.", and for more than one
    "5.12.2026. (2 termina), 28.12.2026. (8 termina)", and "ended", the day the newest ones ended unused
    (Membership.ended_unused)."""
    open_ = m.open_packs(today)
    dates = db.slots_by_date(m, today)
    said = [f"{until:%-d.%-m.%Y.}" + (f" ({n} {_termin(n)})" if len(dates) > 1 else "") for until, n in dates]
    return {"left": sum(n for _, n in dates), "of": sum(p.n for p, _ in open_) or (m.bought[-1].n if m.bought else 0),
            "dates": ", ".join(said), "ended": m.ended_unused(today)}


@app.get("/moja-clanarina", response_class=HTMLResponse)
def moja_clanarina(request: Request):
    """The member's plans and money in one place (18.10.2026, Shape Club's
    billing page in QMT's look; it took over /profil's članarina and
    payment history). "Tvoji planovi": a card per
    plan held, active or lapsed, that says its state in words and offers
    what fits how it is paid; "Računi": the ledger. The plans not held are
    on /cjenik (the night of 30.11.2026; "Dodaj plan" here until then).
    Card actions render only while Stripe is
    configured. The trainer and the owner (who manage members on /clanarine)
    see it with no plans of their own: the page's texts are edited here."""
    user = current_user(request)
    if user is None:
        from urllib.parse import quote
        return RedirectResponse(f"/login?next={quote('/moja-clanarina')}", status_code=303)
    # the trainer and the owner see it too, with no plans of their own: it is
    # where they edit its texts in place (copy slots clanarina.*; the plans'
    # names, prices and texts are /cjenik's)
    today = config.today()
    # Stripe's Prices, for the forms that charge them only: the tier picker
    # in a checkout form and a subscriber's tier switch. Every price line
    # prints the slots (_plan_price.html).
    table = payments.price_table()
    texts = db.copy_texts()
    memberships = db.memberships_for(user.id)
    order = {p: i for i, p in enumerate(PLAN_TYPES)}
    plans = []
    # active plans first, lapsed after, each in PLAN_TYPES order
    # with card payments off nothing renews by card, whatever subscription a
    # row still names: the plan reads as any other (30.11.2026, no word of a
    # card while they are off)
    cards = payments.enabled()
    for m in sorted(memberships, key=lambda m: (not m.is_active(today), order.get(m.plan, len(order)))):
        active = m.is_active(today)
        cancelling = cards and bool(m.stripe_subscription_id) and m.cancel_at_period_end
        # staff's "Produlji" (30.11.2026), while the cycle it lengthened is his
        ext = m.extended_on(m.last_paid_day(today))
        # the state in words; the colour only reinforces it. (its words' slot,
        # clanarina.chip.<kind>, since 25.11.2026 the gym owner's text; its
        # class; the relative day after "dospijeva", code: "sutra", "za 3 dana").
        # "dospijeva" is Membership.is_due since 28.11.2026, the test a
        # member's status asks too (amber): until then `dospijeće − today ≤ 7`
        # here, the same days (dospijeće is the payment day + GRACE_DAYS)
        slots = _slots_view(m, today) if m.per_slot else None
        if slots and slots["ended"]:
            chip = ("lapsed", "lapsed", "")      # at once, though the plan runs the day after his last training
        elif slots and not slots["left"]:
            chip = ("spent", "off" if active else "lapsed", "")      # "off": the last one is still ahead
        elif not active:
            chip = ("lapsed", "lapsed", "")
        elif cancelling:
            chip = ("cancelling", "off", "")
        elif m.is_due(today):
            chip = ("due", "due", _relative_day(m.dospijece, today))
        else:
            chip = ("active", "ok", "")
        # the card's heading is the plan.<plan>.name slot (the template)
        plans.append({"key": m.plan, "active": active, "chip": chip,
                      # the grace week: from the payment day (Kraj, or the day
                      # staff set after it: 9.12.2026) through dospijeće. Since
                      # 15.12.2026 from the payment day itself, the chip's
                      # "dospijeva" (Membership.is_due), so the two never
                      # disagree: the day after it until then
                      "overdue": m.is_due(today),
                      # the paid period is over (Kraj's day or later: [Početak,
                      # Kraj)), said "je vrijedila do" (15.12.2026); before the
                      # grace week only with a payment day after Kraj
                      "ended": not m.per_slot and today >= m.next_payment,
                      # lapsed while the month that began at the due date (Kraj)
                      # still runs: an uplata buys that month (db.next_cycle), not one from today
                      "continues": not m.per_slot and not active and today < add_month(m.next_payment),
                      # held by termini (30.11.2026): what is left and until when
                      "slots": slots,
                      # next_payment is Kraj, where the paid period ends (where a
                      # new uplata starts, a card's renewal); pay_day "Sljedeća
                      # uplata", the day the payment is expected (9.12.2026)
                      "paid_on": m.paid_on, "next_payment": m.next_payment, "pay_day": m.pay_day,
                      "dospijece": m.dospijece,
                      "sessions": m.sessions_per_cycle,
                      # the online plan's QMove tier, its Paket fact (NULL: the base tier);
                      # "tier" below is Stripe's, a card subscription's
                      "tier_key": ((m.tier if m.tier in ONLINE_TIERS else "start")
                                   if m.plan == "online" else None),
                      # "n od N u ovom ciklusu" means something only while the plan runs
                      "usage": db.cycle_usage(user.id, m.plan) if active else None,
                      "extended": _extension_text(ext.days, ext.extra) if ext is not None else "",
                      "subscribed": cards and bool(m.stripe_subscription_id),
                      "auto_renew": cards and m.auto_renew, "cancelling": cancelling,
                      "tier": _subscribed_tier(m, table)})
    ledger = [{"paid_on": p.paid_on, "label": PLAN_LABELS.get(p.plan, p.plan), "amount": p.amount_eur}
              for p in db.payments_for(user.id)]
    return templates.TemplateResponse(request, "moja_clanarina.html", _ctx(
        request, user, copy_texts=texts, plans=plans,
        prices=table, sellable=payments.sellable_plans(),
        ledger=ledger, show_amounts=any(r["amount"] is not None for r in ledger),
        # the portal manages a subscription — a customer record alone (a
        # checkout that was abandoned) has nothing to show there
        has_portal=payments.enabled() and bool(user.stripe_customer_id)
                   and any(p["auto_renew"] or p["cancelling"] for p in plans)))


# ---------- paying to the account (30.11.2026) ----------
#
# The owner: "a popup contact window which will disply Amir's contact number
# and the account info with the IBAN etc … a user can select a number of slots
# he wants to book and the payement details will update for him". Members
# alone see the account (his answer): a visitor is sent to log in first. The
# amounts are the server's: a page asks for them, never adds them up itself.

def _pay_n(plan: str, value: str | None, user) -> int | None:
    """How many the window is for: the group's paket, one of PAKETI, or the
    number of termini, 1 to SLOTS_MAX. With none asked for, what it opens
    with: the member's own paket (else the smallest), one termin. None for a
    number it does not take."""
    if value is None or value == "":
        if plan != "grupni":
            return 1
        own = next((m.sessions_per_cycle for m in db.memberships_for(user.id) if m.plan == plan), None)
        return own if own in PAKETI else PAKETI[0]
    n = _whole(value)
    return n if (n in PAKETI if plan == "grupni" else 1 <= n <= SLOTS_MAX) else None


def _pay_view(user, plan: str, n: int) -> dict:
    """The payment window of `n` of `plan` for `user`. "transfer" is None
    without an account or without this price ("ready" False: the contact
    alone); else it is what the window shows and its code carries
    (uplatnica.Transfer), the rest its parts as text."""
    d = db.payment_details()
    price = d.price_table.get(price_key(plan, n)) if d is not None else None
    view = {"plan": plan, "label": PLAN_LABELS[plan], "n": n, "pakets": PAKETI if plan == "grupni" else (),
            "slots_max": SLOTS_MAX, "phone": (d.phone if d is not None else "") or config.STUDIO_PHONE,
            "email": config.STUDIO_EMAIL, "ready": False, "transfer": None}
    if price is None or not d.iban or not d.recipient:
        return view
    unit, base = price
    what = f"{n} treninga" if plan == "grupni" else f"{n} {_termin(n)}"
    t = uplatnica.Transfer(
        payer=user.full_name or user.email, recipient=d.recipient, street=d.street, place=d.place, iban=d.iban,
        amount=unit if plan == "grupni" else unit * n, reference=uplatnica.reference(user.id, plan, n),
        description=uplatnica.clean(f"{PLAN_LABELS[plan]} {what}", uplatnica.DESCRIPTION_MAX))
    return {**view, "ready": True, "transfer": t, "total": uplatnica.euros(t.amount),
            "sum": "" if plan == "grupni" or n == 1 else f"{n} × {uplatnica.euros(unit)} €",
            "base": uplatnica.euros(base), "iban": uplatnica.spaced(t.iban),
            "amount": f"{t.amount:.2f}".replace(".", ","), "reference": f"{uplatnica.MODEL} {t.reference}",
            "address": ", ".join(x for x in (t.street, t.place) if x)}


def _private(response):
    """An answer that names the member or the account: never stored."""
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.get("/uplata/{plan}", response_class=HTMLResponse)
def uplata(request: Request, plan: str, n: str | None = None, okvir: str | None = None):
    """A plan's payment window (PAY_PLANS), for a member logged in: a page of
    its own, and with ?okvir=1 its inside alone, which the landing and
    /moja-clanarina open in a dialog. `n` (a paket's trainings, or how many
    termini; one it does not take is what it opens with) decides the total:
    without the script the page's form sends it."""
    if plan not in PAY_PLANS:
        raise HTTPException(status_code=404)
    user = current_user(request)
    if user is None:
        from urllib.parse import quote
        return RedirectResponse(f"/login?next={quote(f'/uplata/{plan}')}", status_code=303)
    how_many = _pay_n(plan, n, user) or _pay_n(plan, None, user)
    return _private(templates.TemplateResponse(request, "uplata.html" if not okvir else "_uplata.html", _ctx(
        request, user, pay=_pay_view(user, plan, how_many), framed=bool(okvir))))


@app.get("/uplata/{plan}/podaci")
def uplata_podaci(request: Request, plan: str, n: str = ""):
    """The window's amounts for another `n`, as the script asks for them
    (JSON: the texts as the page prints them)."""
    user = current_user(request)
    if user is None:
        return _private(JSONResponse({"error": "Prijavi se ponovno."}, status_code=401))
    how_many = _pay_n(plan, n or "0", user) if plan in PAY_PLANS else None
    if how_many is None:
        return _private(JSONResponse({"error": "Neispravan broj."}, status_code=400))
    view = _pay_view(user, plan, how_many)
    keys = ("total", "sum", "base", "amount", "reference")
    return _private(JSONResponse({"ready": view["ready"], "n": how_many, **({k: view[k] for k in keys} if view["ready"] else {}),
                                  **({"description": view["transfer"].description} if view["ready"] else {})}))


@app.get("/uplata/{plan}/kod.png")
def uplata_kod(request: Request, plan: str, n: str = "", spremi: str = ""):
    """The scan-to-pay code of `n` of `plan` (uplatnica.code_png), for the
    member logged in: his name and the reference that is his are in it.
    With ?spremi=1 a file to save, for the bank apps that read a picture."""
    user = current_user(request)
    how_many = _pay_n(plan, n or "0", user) if user is not None and plan in PAY_PLANS else None
    view = _pay_view(user, plan, how_many) if how_many is not None else None
    if view is None or not view["ready"]:
        raise HTTPException(status_code=404)
    out = Response(uplatnica.code_png(view["transfer"].text()), media_type="image/png")
    if spremi:
        out.headers["Content-Disposition"] = f'attachment; filename="uplata-{plan}-{how_many}.png"'
    return _private(out)


def _sub_view(user, tier: str, period: str) -> dict:
    """An online tier's confirmation (/pretplata/<tier>) for `user`: what he
    holds now, the tier's price slots for the period (the landing's own:
    START's monthly is the plan's, price.online.amount, " €" after a
    number; every other price is typed whole), whether they hold a number
    (without one there is nothing to pay: the contact), the period's two
    days, and whether online payments are on."""
    texts = db.copy_texts()
    slot = ONLINE_TIER_SLOTS[tier]
    if period == "year":
        amount, unit, euro = f"{slot}.year_price", f"{slot}.year_unit", False
    elif tier == ONLINE_TIERS[0]:
        amount, unit, euro = "price.online.amount", "price.online.unit", True
    else:
        amount, unit, euro = f"{slot}.price", f"{slot}.unit", False
    today = config.today()
    # a year straight on, not twelve months one after another: each clamps
    # to its month, so the 31st would end on the 28th
    end = add_month(today)
    if period == "year":
        end = today.replace(year=today.year + 1, day=28 if (today.month, today.day) == (2, 29) else today.day)
    held = next((m for m in db.memberships_for(user.id) if m.plan == "online" and m.is_active(today)), None)
    mine = (held.tier if held.tier in ONLINE_TIERS else ONLINE_TIERS[0]) if held is not None else None
    d = db.payment_details()
    return {"tier": tier, "slot": slot, "period": period, "amount_key": amount, "unit_key": unit, "euro": euro,
            "priced": _numeric(texts.get(amount, copy.SLOTS[amount].default)), "start": today, "end": end,
            # "Vrijedi do" the held plan's Kraj (15.12.2026: where its paid
            # period ends, as /moja-clanarina's fact; its dospijeće until then)
            "held": copy.online_tier_names(texts)[mine] if mine else "", "until": held.next_payment if held is not None else None,
            "same": mine == tier, "open": "online" in payments.sellable_plans(),
            "phone": (d.phone if d is not None else "") or config.STUDIO_PHONE, "email": config.STUDIO_EMAIL}


@app.get("/pretplata/{tier}", response_class=HTMLResponse)
def pretplata(request: Request, tier: str, razdoblje: str = "", okvir: str | None = None):
    """An online tier's confirmation before its payment (30.11.2026), for a
    member logged in: a page of its own, and with ?okvir=1 its inside alone,
    which the landing and /moja-clanarina open in a window. `razdoblje` is
    "year" (the landing's online cards open on it) or "month"."""
    if tier not in ONLINE_TIERS:
        raise HTTPException(status_code=404)
    user = current_user(request)
    if user is None:
        from urllib.parse import quote
        return RedirectResponse(f"/login?next={quote(f'/pretplata/{tier}')}", status_code=303)
    period = "month" if razdoblje == "month" else "year"
    return _private(templates.TemplateResponse(request, "_pretplata.html" if okvir else "pretplata.html", _ctx(
        request, user, sub=_sub_view(user, tier, period), framed=bool(okvir), said_soon=False)))


@app.post("/pretplata/{tier}", response_class=HTMLResponse)
def pretplata_go(request: Request, tier: str, razdoblje: str = Form(""), uvjeti: str = Form(""),
                 odmah: str = Form("")):
    """"Nastavi na plaćanje": both boxes ticked (asked here too: a page can
    send anything), then Stripe's checkout once online payments are on.
    Until then the page says they are coming, nothing is charged and nothing
    is kept (docs/booking.md says what is owed first: the consent's record,
    a Price per tier and period). The member's alone: closed while staff act
    as him, as every card payment."""
    if tier not in ONLINE_TIERS:
        raise HTTPException(status_code=404)
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if _actor(request):
        return _card_by_member()
    period = "month" if razdoblje == "month" else "year"
    from urllib.parse import quote
    if uvjeti != "1" or odmah != "1":
        return RedirectResponse(f"/pretplata/{tier}?razdoblje={period}&error=" + quote("Za nastavak označi obje kvačice."),
                                status_code=303)
    view = _sub_view(user, tier, period)
    if view["open"] and view["priced"] and not view["same"]:
        return placanje(request, "online", sessions=None, tier=tier)
    return _private(templates.TemplateResponse(request, "pretplata.html", _ctx(
        request, user, sub=view, framed=False, said_soon=not view["open"])))


def _legal(request: Request, doc: str):
    return templates.TemplateResponse(request, "pravno.html", _ctx(request, current_user(request), doc=doc))


@app.get("/uvjeti-koristenja", response_class=HTMLResponse)
def uvjeti_koristenja(request: Request):
    """"Uvjeti korištenja", for everyone (30.11.2026, pravno.uvjeti.*): since
    6.12.2026 Amir's Opći uvjeti and gym rules as the app works
    (copy.PRAVNO_UVJETI), "Tekst je u pripremi." until then."""
    return _legal(request, "pravno.uvjeti")


@app.get("/ugovor-o-pretplati", response_class=HTMLResponse)
def ugovor_o_pretplati(request: Request):
    """"Ugovor o pretplati", as /uvjeti-koristenja (pravno.ugovor.*)."""
    return _legal(request, "pravno.ugovor")


@app.get("/privatnost", response_class=HTMLResponse)
def privatnost(request: Request):
    """"Zaštita osobnih podataka", for everyone (6.12.2026, before sign-up
    opens to anyone; pravno.privatnost.*): what the app keeps, why, with
    whom, how long, and the member's rights. Linked from the sign-up, the
    landing's foot and the questionnaire's consent."""
    return _legal(request, "pravno.privatnost")


def _card_by_member() -> RedirectResponse:
    """A card payment started while a staff member acts as the member
    (26.11.2026): closed, nothing sent to Stripe. The member starts it
    himself: the card and the contract are his."""
    from urllib.parse import quote
    return RedirectResponse("/moja-clanarina?error=" + quote("Plaćanje karticom pokreće član sam."), status_code=303)


@app.post("/placanje/portal")
def placanje_portal(request: Request):
    """Stripe's hosted portal: change card, cancel, download invoices."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if _actor(request):
        return _card_by_member()
    if not payments.enabled() or not user.stripe_customer_id:
        return RedirectResponse("/moja-clanarina?error=Nemaš+aktivnu+pretplatu+karticom.", status_code=303)
    try:
        return RedirectResponse(payments.portal_url(user), status_code=303)
    except Exception as e:
        print(f"[stripe] portal failed for user {user.id}: {e}")
        return RedirectResponse("/moja-clanarina?error=Portal+trenutno+nije+dostupan.", status_code=303)


@app.post("/placanje/{plan}/promjena")
def placanje_promjena(request: Request, plan: str, sessions: int = Form(...)):
    """Switch an existing subscription to another tier of the same plan."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if _actor(request):
        return _card_by_member()
    from urllib.parse import quote
    try:
        payments.change_tier(user, plan, sessions)
    except ValueError as e:
        return RedirectResponse(f"/moja-clanarina?error={quote(str(e))}#plan-{plan}", status_code=303)
    except Exception as e:
        print(f"[stripe] tier change failed for user {user.id}/{plan}: {e}")
        return RedirectResponse("/moja-clanarina?error=Promjena+trenutno+nije+moguća+—+pokušaj+kasnije.",
                                status_code=303)
    return RedirectResponse(
        f"/moja-clanarina?ok={quote(f'Paket promijenjen na {sessions} treninga mjesečno.')}#plan-{plan}",
        status_code=303)


@app.post("/placanje/{plan}")
def placanje(request: Request, plan: str, sessions: int | None = Form(None), tier: str = Form("")):
    """Start a monthly card subscription for one plan — hands off to Stripe
    Checkout. Access is NOT granted here; the signed webhook does that.
    `tier`: the QMove tier a /moja-clanarina online card names (21.10.2026),
    accepted and ignored for now: Stripe has one flat online Price until
    go-live (DEPLOY.md: online needs three, one per tier, and the code that
    maps them), so a card subscription records START."""
    user = current_user(request)
    if user is None:
        from urllib.parse import quote
        return RedirectResponse(f"/login?next={quote('/moja-clanarina')}", status_code=303)
    if _actor(request):
        return _card_by_member()
    if plan not in PLAN_TYPES or plan not in payments.sellable_plans():
        return RedirectResponse("/moja-clanarina?error=Ovaj+plan+se+ne+može+platiti+karticom.",
                                status_code=303)
    if any(m.plan == plan and m.stripe_subscription_id for m in db.memberships_for(user.id)):
        return RedirectResponse("/moja-clanarina?error=Pretplata+za+ovaj+plan+već+postoji.",
                                status_code=303)
    try:
        return RedirectResponse(payments.checkout_url(user, plan, sessions), status_code=303)
    except ValueError as e:                      # no tier picked on a tiered plan
        from urllib.parse import quote
        return RedirectResponse(f"/moja-clanarina?error={quote(str(e))}#plan-{plan}", status_code=303)
    except Exception as e:
        print(f"[stripe] checkout failed for user {user.id}/{plan}: {e}")   # never silent again
        return RedirectResponse("/moja-clanarina?error=Plaćanje+trenutno+nije+dostupno+—+pokušaj+kasnije.",
                                status_code=303)


@app.post("/stripe/webhook")
async def stripe_webhook(request: Request):
    """Stripe → us. The signature is the entire auth; a bad one is a 400 and a
    good one is applied idempotently (invoice ids are unique in the ledger).
    The body is read here, on the event loop, and the rest in the thread
    pool (29.11.2026: _stripe_event, its ledger writes)."""
    from fastapi.responses import PlainTextResponse

    if not payments.enabled():
        return PlainTextResponse("stripe not configured", status_code=503)
    payload = await request.body()
    return await run_in_threadpool(_stripe_event, request, payload)


def _stripe_event(request: Request, payload: bytes):
    """POST /stripe/webhook after its body is read (stripe_webhook)."""
    from fastapi.responses import PlainTextResponse

    try:
        event = payments.parse_event(payload, request.headers.get("stripe-signature", ""))
    except Exception:
        return PlainTextResponse("bad signature", status_code=400)
    try:
        outcome = payments.handle_event(event)
    except Exception as e:                       # a 5xx makes Stripe retry later
        print(f"[stripe] {e}")
        return PlainTextResponse("error", status_code=500)
    return PlainTextResponse(outcome, status_code=200)


def _relative_day(d: date, today: date) -> str:
    """The next-termin card's hint: "danas", "sutra", "za 3 dana" (21, 31:
    "za 21 dan", like _termin's count)."""
    n = (d - today).days
    if n <= 0:
        return "danas"
    if n == 1:
        return "sutra"
    return f"za {n} {'dan' if n % 10 == 1 and n % 100 != 11 else 'dana'}"


def _iso_day(value: str | None) -> date | None:
    """A ?day= / form `day` as a date; anything else is None (dropped)."""
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


# the weeks /raspored's ?week= may name (29.11.2026): one outside them is
# today's week, as a garbage value is (0001-01-01, 9999-12-31: the week
# before or after it is no date, an OverflowError)
WEEKS_FROM, WEEKS_UNTIL = date(2020, 1, 1), date(2100, 1, 1)


def _month_start(value: str | None, today: date) -> date:
    """?month=YYYY-MM as that month's 1st. Missing or garbage is today's
    month; so is a year the grid could not step past (1, 9999)."""
    try:
        first = date.fromisoformat(f"{value}-01") if value else None
    except ValueError:
        first = None
    if first is None or not 1 < first.year < 9999:
        return today.replace(day=1)
    return first.replace(day=1)


def _month_grid(first: date) -> tuple[date, date]:
    """The month view's first and last day: the Monday on or before the 1st,
    the Sunday on or after the last day."""
    stop = add_month(first) - timedelta(days=1)
    return _monday_of(first), stop + timedelta(days=6 - stop.weekday())


def _month_load(user, staff: bool, plans, first: date, today: date, now: datetime,
                kind: str | None = None) -> dict[date, dict]:
    """Each day's termini for the month view's bar (5.12.2026, the owner:
    "it looks kind of empty on these numbers"; his choice: "Busy bar"):
    {day: {"n": termini, "booked": the places taken, "places": the places
    there are}}, the canceled left out. The termini a viewer's week shows: a member's of his own gym plans
    (and any he holds), all of them with none (the studio's, as his week);
    a member's none past the booking window, as his week's (they exist only
    in it: db.materialize_weeks makes the window's at once). Staff: all, or
    in the admin view since 15.12.2026 the kind their filter shows (`kind`,
    "Tip termina")."""
    start, stop = _month_grid(first)
    if not staff:
        stop = min(stop, db.booking_window(today)[1])
    if stop < start:
        return {}
    db.materialize_weeks([start + timedelta(days=7 * w) for w in range((stop - start).days // 7 + 1)])
    rows = db.sessions_between(datetime(start.year, start.month, start.day, tzinfo=config.TZ),
                               datetime(stop.year, stop.month, stop.day, tzinfo=config.TZ) + timedelta(days=1), now)
    rows = [r for r in rows if not r["session"].canceled]
    own = set(_running(plans, today)) & set(SESSION_KINDS)
    if own and not staff:
        mine = db.user_booking_ids(user.id, [r["session"].id for r in rows])
        rows = [r for r in rows if r["session"].kind in own or r["session"].id in mine]
    if kind:
        rows = [r for r in rows if r["session"].kind == kind]
    load: dict[date, dict] = {}
    for r in rows:
        d = r["session"].starts_at.astimezone(config.TZ).date()
        day = load.setdefault(d, {"n": 0, "booked": 0, "places": 0})
        day["n"] += 1
        day["booked"] += r["booked"]
        day["places"] += r["places"] or 0
    return load


def _month_overview(plans, first: date, today: date, booked: set[date], load: dict[date, dict] | None = None) -> dict:
    """The month view (phones): Monday-first weeks of seven days, from the
    Monday on or before the 1st to the Sunday on or after the last day. Each
    day carries what its cell says (a member's tint from `plans`, his
    membership rows: models.covered_days, green for paid, amber for the
    grace week; the dot of a booking of his; today's ring); a tap on it
    opened its week until 15.12.2026, since then its termini under the
    month (_month_zone). Staff (30.11.2026, no rows) hold no plan and book
    nothing: their month is the days alone, today's ringed. Since 5.12.2026
    each day's termini too (`load`, _month_load): how many and the share of
    the day's places taken (its bar, 0–100), and whether the day is past."""
    start, stop = _month_grid(first)
    covered = covered_days(plans, start, stop, today, db.paid_spans(plans, start))
    load = load or {}
    weeks = []
    for w in range((stop - start).days // 7 + 1):
        monday = start + timedelta(days=7 * w)
        days = []
        for d in (monday + timedelta(days=i) for i in range(7)):
            got = load.get(d)
            days.append({"date": d, "in_month": d.month == first.month, "is_today": d == today,
                         "covered": covered.get(d, ""), "has_mine": d in booked,
                         "past": d < today, "n": got["n"] if got else 0,
                         "busy": (min(100, round(100 * got["booked"] / got["places"])) if got and got["places"] else 0)})
        weeks.append(days)
    nxt = add_month(first)
    return {"month": first, "month_label": f"{MONTHS[first.month - 1].capitalize()} {first.year}.",
            "prev_month": sub_month(first).isoformat()[:7], "next_month": nxt.isoformat()[:7],
            "month_weeks": weeks}


# A series run that left dates out comes back with them in the query
# (#seriesDlg, calendar.html): the dates as ISO days and each skipped one's
# reason as a key, _refusal's reason made ASCII; the template says them in
# words. "prozor" and "razdoblje" cannot happen in a run (its dates are the
# window's and the period's), "prošao" only on an offer reopened late.
SKIP_KEYS = {"popunjen": "popunjen", "otkazan": "otkazan", "već rezervirano": "rezervirano",
             "zatvoren": "zatvoren", "prošao": "prosao", "prozor": "prozor", "razdoblje": "razdoblje"}


def _series_report(res: dict) -> dict:
    """The query a series run's page comes back with when the run left
    dates out (a skipped date, a spent paket, the last bought termin used),
    for the dialog; {} when it booked every date it had."""
    if not res["skipped"] and not res["stopped"]:
        return {}
    return {"booked": ",".join(d.isoformat() for d in res["booked"]),
            "skipped": ",".join(f"{d.isoformat()}:{SKIP_KEYS.get(why, why)}" for d, why in res["skipped"]),
            "paket": res["quota"] if res["stopped"] == "paket" else None,
            "termini": "0" if res["stopped"] == "termini" else None}


def _read_series_report(booked: str | None, skipped: str | None, paket: str | None,
                        termini: str | None = None) -> dict | None:
    """_series_report's query back: {"booked": [dates], "skipped": [(date,
    key)], "quota": the paket size or None, "spent": the bought termini were
    used up}, or None when nothing was left out (no dialog). A date that is not one, a key that is no reason, a
    paket that is no number: dropped."""
    dates = [d for d in (_iso_day(x) for x in (booked or "").split(",")[:10]) if d]
    misses = []
    for part in (skipped or "").split(",")[:10]:
        when, _, key = part.partition(":")
        when = _iso_day(when)
        if when and key in SKIP_KEYS.values():
            misses.append((when, key))
    # ASCII digits alone: "²".isdigit() is true and int("²") raises
    quota = int(paket) if paket and paket.isascii() and paket.isdigit() and 0 < int(paket) < 1000 else None
    spent = termini == "0"
    return ({"booked": dates, "skipped": misses, "quota": quota, "spent": spent}
            if misses or quota or spent else None)


def _day_tools(rows: list[dict], first: date, count: int, now: datetime, window_last: date) -> dict[date, dict]:
    """Each day's "Zatvori cijeli dan" and "Otvori dan" for the admin view
    (15.12.2026, the owner's yes to "Zatvori cijeli dan" for holidays),
    from every termin of the day, whatever kind the filter shows: `close`,
    how many a closing removes (not begun, not removed; on a day past the
    booking window also the weekly slots it does not hold yet, which the
    closing makes: db.set_day_removed), `open` how many an opening brings
    back (removed, not begun), each with how many members it tells (those
    who hold one: db.holders, one statement for the days); `closed`, the
    day reads "zatvoreno": nothing of it ahead is left to remove and
    something is removed."""
    days: dict[date, tuple[list, list]] = {}
    for r in rows:
        sess = r["session"]
        if sess.starts_at > now:
            days.setdefault(sess.starts_at.astimezone(config.TZ).date(), ([], []))[sess.canceled].append(sess)
    held = db.holders(sess.id for live, gone in days.values() for sess in live + gone)
    slots = None
    tools = {}
    for i in range(count):
        d = first + timedelta(days=i)
        live, gone = days.get(d, ([], []))
        pending = 0
        if d > window_last:                       # its week is not made yet: the slots the closing makes
            if slots is None:
                slots = [t for t in db.list_templates() if t.active]
            have = {sess.template_id for sess in live + gone}
            pending = sum(1 for t in slots if t.weekday == d.weekday() and t.id not in have)
        told = lambda termini: len(set().union(*(held.get(sess.id, set()) for sess in termini)))   # noqa: E731
        close = len(live) + pending
        tools[d] = {"close": close, "close_told": told(live), "open": len(gone), "open_told": told(gone),
                    "closed": not close and bool(gone)}
    return tools


def _termini_days(user, staff: bool, plans, first: date, count: int, today: date, now: datetime,
                  window_last: date, beyond: bool = False, kind: str | None = None,
                  admin: bool = False) -> tuple[list[dict], object]:
    """The days [first, first + count) as the raspored draws them: the
    week's seven, and since 15.12.2026 the month's open day (count 1, its
    panel under the month): each day's termini with what each offers this
    viewer, precomputed so the templates stay logic-free; and the plan whose
    dospijeće the earliest termin after it passes (the line under the
    termini says the plan's dates), else None. `beyond`: a member's days
    past the booking window, which hold nothing (the caller says why). One
    rule for the week and the month's day, so a member's day never shows
    another kind's termini than his week does. Since 15.12.2026 a termin
    removed for its date is a member's only while he holds it; and for
    staff's admin view (`admin`) each day's tools (_day_tools) and, with
    `kind` ("Tip termina"), that kind's termini alone."""
    start = datetime(first.year, first.month, first.day, tzinfo=config.TZ)
    rows = [] if beyond else db.sessions_between(start, start + timedelta(days=count), now)
    mine = db.user_booking_ids(user.id, [r["session"].id for r in rows])
    # a termin removed for its date (15.12.2026, the brief's rule 4): a
    # member who holds it sees it crossed out, as ever, and may drop it; no
    # other member sees it at all. Staff see every one ("uklonjen")
    if not staff:
        rows = [r for r in rows if not r["session"].canceled or r["session"].id in mine]
    tools = _day_tools(rows, first, count, now, window_last) if admin else {}
    if kind:
        rows = [r for r in rows if r["session"].kind == kind]
    my_plans = set(_running(plans, today))       # the kinds he may book: db.active_plan_kinds', from his rows
    # A member sees the termini of his own gym plans (30.11.2026, the
    # owner: "Users should be shown time slots in the schedule only of
    # gym programmes they have a subscription to, not every type of
    # training in the gym. Admin view sees everrything obviously"), and
    # any he holds already, so he can always drop it. With no gym plan
    # running he sees them all, none to book (the owner's choice that
    # day: what the studio has). What he may book is book()'s rule
    # (db._refusal), not this list's: it hides, it never admits.
    own = my_plans & set(SESSION_KINDS)
    if own and not staff:
        rows = [r for r in rows if r["session"].kind in own or r["session"].id in mine]
    # a client's running plans and their dospijeće: a termin after it
    # cannot be booked (db._refusal's "razdoblje"), so its row offers
    # nothing and the day says the plan's dates; a weekly repeat stops at
    # the earlier of it and the window's last day (db._series_dates).
    # Never the trainer's: he does not book.
    paid_until = {} if staff else {m.plan: m for m in plans if m.is_active(today) and not m.per_slot}
    # held by termini (30.11.2026): no dospijeće; the last day of the
    # last of them bounds a repeat, none left offers nothing, and
    # whether there is one for a termin's own day is book()'s rule
    # (Membership.takes)
    by_slot = {} if staff else {m.plan: m for m in plans if m.is_active(today) and m.per_slot}
    slots_end = {plan: max(p.until for p, _ in m.open_packs(today)) for plan, m in by_slot.items()
                 if m.open_packs(today)}

    # Group into day columns; precompute everything the template needs so it
    # stays logic-free.
    days, period_plan = [], None
    for i in range(count):
        d = first + timedelta(days=i)
        sessions = []
        for r in rows:
            sess = r["session"]
            local = sess.starts_at.astimezone(config.TZ)
            if local.date() != d:
                continue
            held = paid_until.get(sess.kind)
            until = held.dospijece if held is not None else None
            last_day = until or slots_end.get(sess.kind)
            bound = min(last_day, window_last) if last_day else None
            after_period = bool(until) and d > until
            if after_period and (period_plan is None or until < period_plan.dospijece):
                period_plan = held
            spent = sess.kind in by_slot and sess.kind not in slots_end
            # the ones left end before it: no offer here either, and the
            # line under the termini says until when each lasts
            if (sess.kind in slots_end and sess.starts_at > now and sess.id not in mine
                    and not by_slot[sess.kind].takes([db.slot_use(sess.starts_at)])):
                after_period = True
            sessions.append({
                "id": sess.id, "title": sess.title,
                "time": local.strftime("%H:%M"),
                "end": (local + timedelta(minutes=sess.duration_min)).strftime("%H:%M"),
                "booked": r["booked"], "capacity": r["places"],
                "full": r["booked"] >= r["places"],
                "canceled": sess.canceled,
                "past": sess.starts_at <= now,
                # empty, and CLOSE_EMPTY_HOURS or less to go (db.is_closed)
                "closed": r["closed"],
                "mine": sess.id in mine,
                "can_cancel": sess.id in mine and now < db.cancel_deadline(sess),
                "one_on_one": r["places"] == 1,
                # may this client book this kind? (trainer never books via UI)
                "allowed": staff or sess.kind in my_plans,
                # his, but the bought termini are used up
                "spent": spent,
                # after his plan's dospijeće: nothing to book here yet
                "after_period": after_period,
                # from the weekly timetable: the phone's sheet offers the
                # "isti termin svaki tjedan do …" checkbox on these, with
                # the series' bound, while a later week falls inside it
                "weekly": sess.template_id is not None,
                "repeat_until": (bound if sess.template_id is not None and bound
                                 and d + timedelta(days=7) <= bound else None),
            })
        # key is "sessions", NOT "items" — Jinja resolves dict.items to the builtin method
        days.append({"date": d, "name": WEEKDAYS[d.weekday()], "is_today": d == today, "sessions": sessions,
                     # the day strip's dot: a booking of the client's own that day
                     "has_mine": any(s["mine"] for s in sessions),
                     # the admin view's "Zatvori cijeli dan" / "Otvori dan" (15.12.2026)
                     "tools": tools.get(d)})
    return days, period_plan


def _month_day(month: str | None, day: str | None, today: date) -> tuple[date, date | None]:
    """The month view's month and its open day (15.12.2026: a tap on a day
    shows that day's termini under the month, no longer its week): the day
    ?day= names, in the month ?month= names when that month's grid holds it
    (another month's day tapped in it keeps the grid), else in the day's
    own month; with no day named (or none that is a date of 2020–2100, as
    ?week='s) the month ?month= names (_month_start) and today when that is
    today's month, else no day."""
    picked = _iso_day(day)
    if picked is not None and WEEKS_FROM <= picked <= WEEKS_UNTIL:
        if month:
            shown = _month_start(month, today)
            start, stop = _month_grid(shown)
            if start <= picked <= stop:
                return shown, picked
        return picked.replace(day=1), picked
    shown = _month_start(month, today)
    return shown, (today if shown == today.replace(day=1) else None)


def _month_zone(user, staff: bool, plans, shown: date, open_day: date | None, today: date, now: datetime,
                window_last: date, kind: str | None = None, admin: bool = False) -> dict:
    """What the month says under its card (_raspored_dan.html's zone): the
    open day's panel, its termini by the week's rule (_termini_days), past
    the booking window none for a member (`beyond`), the plan whose
    dospijeće a termin of it passes, its week (the week's icon leads there);
    and the plan of the furthest dospijeće among those that book termini by
    the month, whose two dates the line under the month says. The caller
    has made the day's termini (the page with the month's, the zone alone
    with its week's). Staff's admin view (15.12.2026): the day's tools and
    the kind its filter shows (`admin`, `kind`)."""
    panel = None
    if open_day is not None:
        beyond = not staff and open_day > window_last
        got, period = _termini_days(user, staff, plans, open_day, 1, today, now, window_last, beyond=beyond,
                                    kind=kind, admin=admin)
        panel = dict(got[0], beyond=beyond, period_plan=period, week=_monday_of(open_day).isoformat())
    held = [m for m in plans if m.plan in SESSION_KINDS and m.is_active(today) and not m.per_slot]
    return {"panel": panel, "open_day": open_day, "month_key": f"{shown:%Y-%m}",
            "valid_plan": max(held, key=lambda m: m.dospijece) if held else None}


# The edit mode's rows (17.12.2026): an hour's start from 06:00 to 21:00,
# and any other hour at which an open cell stands (db.weekly_hours)
GRID_HOURS = range(6, 22)


def _weekly_edit(request: Request, user, kind: str, day: str | None):
    """The admin's raspored in its edit mode (?uredi=<kind>, 17.12.2026; the
    owner: "I choose "tip termina" on the raspored, go to edit mode and then
    I can see every hourly time slot which is not yet selected as open and
    then he can change the template just by clicking to activate or not
    activate a certain timeslot"; "Dont put the grid on weekends please"):
    the kind's grid, Monday to Friday, a row an hour, each cell open or
    closed (db.weekly_hours: an open one with its booked termini ahead,
    which a closing keeps, so the page asks first with their number); the
    kind's slots that are no cell listed under it, each to its form; the
    group's "Veličina grupe"; "Dodaj custom termin". No week: the weekly
    timetable is no week's. `day`, the day the raspored showed: "Gotovo"
    leads back to its week, and every form of the page carries the edit
    mode's address with it (`here`)."""
    from urllib.parse import quote

    picked = _iso_day(day)
    if picked is not None and not WEEKS_FROM <= picked <= WEEKS_UNTIL:
        picked = None
    here = f"/raspored?uredi={kind}" + (f"&day={picked.isoformat()}" if picked else "")
    hours = db.weekly_hours(kind)
    grid = [{"label": f"{hour:02d}:00", "cells": [
        {"key": f"{wd}-{hour}", "open": (wd, hour) in hours.open, "booked": hours.open.get((wd, hour), 0),
         "say": f"{DAY_WEEKDAYS[wd]} {hour:02d}:00"} for wd in range(db.GRID_DAYS)]}
        for hour in sorted(set(GRID_HOURS) | {hour for _, hour in hours.open})]
    custom = []
    for t in hours.custom:
        end = (t.start_min + t.duration_min) % (24 * 60)
        custom.append({"day": WEEKDAYS[t.weekday], "title": t.title,
                       "time": f"{t.start_min // 60:02d}:{t.start_min % 60:02d}–{end // 60:02d}:{end % 60:02d}",
                       "href": f"/admin/templates/{t.id}?natrag={quote(here)}"})
    shown = picked or config.today()
    return templates.TemplateResponse(request, "raspored_uredi.html", _ctx(
        request, user, kind=kind, kinds=SESSION_KINDS, kind_labels=PLAN_LABELS, grid=grid, custom=custom,
        days_short=WEEKDAYS_SHORT[:db.GRID_DAYS], here=here, day=picked.isoformat() if picked else "",
        done=f"/raspored?week={_monday_of(picked).isoformat()}&day={picked.isoformat()}" if picked else "/raspored",
        # "Dodaj custom termin"'s dialog opens on the day the raspored showed (its date, its weekday)
        weekdays=WEEKDAYS, monday=_monday_of(shown), selected_day=shown,
        group_size=db.group_size(), group_min=GROUP_MIN, group_max=GROUP_MAX))


@app.get("/raspored", response_class=HTMLResponse)
def calendar(request: Request, week: str | None = None, series: str | None = None,
             day: str | None = None, view: str | None = None, month: str | None = None,
             booked: str | None = None, skipped: str | None = None, paket: str | None = None,
             termini: str | None = None, okvir: str | None = None, tip: str | None = None,
             uredi: str | None = None):
    user = current_user(request)
    if user is None:
        from urllib.parse import quote
        return RedirectResponse(f"/login?next={quote('/raspored')}", status_code=303)
    # the trainer's week, by rule staff's (_is_staff, 26.11.2026: the owner's
    # too, whatever his trainer flag): every termin, no booking window, no
    # gate, the rosters, no series
    staff = _is_staff(user)
    # the admin view (15.12.2026, the owner: "I'm thinking if we could
    # actually have all this in the raspored tab with the weekly view by
    # default of the Admin view instead of even having the Termini tab"):
    # it opens on the week; a tap on a termin opens its panel; each day has
    # its tools; "+ Termin"
    admin = _admin_view(request, user)
    # "Tip termina" (the owner the same day: "we should also have a dropdown
    # which then selects which "tip termina" is shown"): staff's choice,
    # kept in their session, so it holds across the week's arrows, the two
    # views, a day's tap, a form's way back and with no script; set by
    # ?tip=<kind>, ?tip=svi (or anything that is no kind) clears it. It
    # narrows the admin view alone: never a member's raspored, nor staff's
    # member view (the choice stays kept for the next admin view)
    if staff and tip is not None:
        if tip in SESSION_KINDS:
            request.session["tip"] = tip
        else:
            request.session.pop("tip", None)
    kind = request.session.get("tip") if admin else None
    kind = kind if kind in SESSION_KINDS else None
    # the weekly timetable's edit mode (?uredi=<kind>, 17.12.2026): the
    # admin view's alone; any other value, a member, the member view: the
    # raspored as it is
    if admin and uredi in SESSION_KINDS:
        return _weekly_edit(request, user, uredi, day)

    today = config.today()
    now = datetime.now(config.TZ)
    # the booking window (db.booking_window): this week and BOOKING_WEEKS - 1
    # more. A client's week navigation ends at its last week, and a week past
    # it shows him nothing, which nobody could book yet; the trainer, who
    # plans the timetable, walks every week
    window_last = db.booking_window(today)[1]
    last_monday = window_last - timedelta(days=6)
    plans = _member_plans(request, user)              # _ctx's read too (29.11.2026): one a page
    beyond_window, period_plan, shown_month, open_day = False, None, None, None
    gym_plan = any(m.plan in SESSION_KINDS and m.is_active(today) for m in plans)
    # what is left of the plans held by termini and until when
    # (30.11.2026), said under the week and the month: (the plan's key,
    # its name, [(how many, "30.12.")], a 0 with no date for none)
    slots_left = [] if staff else [
        (m.plan, PLAN_LABELS[m.plan],
         [(n, f"{until:%-d.%-m.}") for until, n in db.slots_by_date(m, today)] or [(0, "")])
        for m in sorted(plans, key=lambda m: PLAN_TYPES.index(m.plan)) if m.per_slot and m.is_active(today)]
    # ?view=month: the month overview (the phone's month icon) in the week
    # grid's place, for staff too since 30.11.2026. Since 5.12.2026 the page
    # opens on it (the owner: "on raspored the monthly view like this is the
    # default view opened"): the week when one is asked for (?view=week, a
    # week, a day, or what a booking comes back with)
    asked_week = any(x is not None for x in (week, day, series, booked, skipped, paket, termini))
    # the admin view opens on the week (15.12.2026), today's; the month is
    # its icon's
    month_view = view == "month" or (view != "week" and not asked_week and not admin)
    if month_view:
        # its open day (15.12.2026, _month_day): the week is only where
        # "Tjedan" leads, that day's, else the month's 1st's
        shown_month, open_day = _month_day(month, day, today)
        selected_day = open_day or shown_month
        monday, days = _monday_of(selected_day), []
        if okvir:
            # the zone alone (?okvir=1, a tap on a day: the script swaps it
            # in), the page's own guards above: the day's week's termini
            # made (the page makes its month's), the panel, the line
            if open_day is not None:
                db.materialize_weeks([_monday_of(open_day)])
            return templates.TemplateResponse(request, "_raspored_dan.html", _ctx(
                request, user, okvir=True, today=today, has_active_plan=gym_plan, slots_left=slots_left,
                weeks_ahead=db.weeks_text(config.BOOKING_WEEKS),
                **_month_zone(user, staff, plans, shown_month, open_day, today, now, window_last, kind, admin)))
    else:
        try:
            asked = date.fromisoformat(week) if week else today
        except ValueError:
            asked = today                            # garbage ?week= falls back to now
        if not WEEKS_FROM <= asked <= WEEKS_UNTIL:   # so does a week whose neighbours overflow (0001, 9999)
            asked = today
        monday = _monday_of(asked)
        db.materialize_week(monday)

        beyond_window = not staff and monday > last_monday
        days, period_plan = _termini_days(user, staff, plans, monday, 7, today, now, window_last, beyond=beyond_window,
                                          kind=kind, admin=admin)
        # the strip's tint, the month's (30.11.2026): paid days green, the
        # grace week's amber; staff hold no plan
        covered = {} if staff else covered_days(plans, monday, monday + timedelta(days=6), today,
                                                db.paid_spans(plans, monday))
        for d in days:
            d["covered"] = covered.get(d["date"], "")

        # The day a phone shows (one day at a time, chosen on the day strip):
        # ?day= when it falls in this week, else today when the week holds it,
        # else the week's first day with termini, else its Monday.
        picked = _iso_day(day)
        if any(d["date"] == picked for d in days):
            selected_day = picked
        elif any(d["is_today"] for d in days):
            selected_day = today
        else:
            selected_day = next((d["date"] for d in days if d["sessions"]), monday)

    # "Moje rezervacije" as day columns mirroring the week grid. my_upcoming()
    # is chronological, so grouping consecutive rows by local date suffices —
    # and it may span two weeks, hence dates (not weekdays) as the group key.
    mine_days = []
    mine = db.my_upcoming(user.id)
    for sess in mine:
        local = sess.starts_at.astimezone(config.TZ)
        if not mine_days or mine_days[-1]["date"] != local.date():
            mine_days.append({"date": local.date(), "name": WEEKDAYS[local.weekday()],
                              "is_today": local.date() == today, "sessions": []})
        mine_days[-1]["sessions"].append({
            "id": sess.id, "date": local.date(),
            "time": local.strftime("%H:%M"),
            "end": (local + timedelta(minutes=sess.duration_min)).strftime("%H:%M"),
            "title": sess.title,
            "canceled": sess.canceled,
            "one_on_one": sess.capacity == 1,
            # the card's ✕: cancel_booking()'s own rule (a termin the trainer
            # canceled can always be dropped), so the two never disagree
            "can_cancel": sess.canceled or now < db.cancel_deadline(sess),
        })

    # "Tvoj sljedeći termin": the soonest booking (a trainer-canceled one
    # included, it says so), answered at the top of the page. Clients only.
    next_booking = None
    if mine_days and not staff:
        first = mine_days[0]
        next_booking = dict(first["sessions"][0], name=first["name"],
                            relative=_relative_day(first["date"], today))
        # its gym training's way in while the training is open (26.11.2026,
        # build 3: from its cancel deadline, since 27.11.2026 the window's
        # start, until the end of the next day)
        next_booking["gym_open"] = not mine[0].canceled and db.gym_window_open(mine[0].starts_at, now)

    # Right after a booking (POST /book adds ?series=<id>): offer the same slot
    # on every following week of the paid period. Only on the client's own
    # booking; trainers do not book. A garbage id simply offers nothing (and
    # one past Postgres' integer range never reaches a query, where it 500s).
    series_offer = None
    try:
        series_id = int(series) if series else None
    except ValueError:
        series_id = None
    if series_id and 0 < series_id < 2**31 and not staff \
            and db.user_booking_ids(user.id, [series_id]):
        preview = db.series_preview(user.id, series_id)
        if preview:
            series_offer = dict(preview, session_id=series_id, noun=_termin(preview["n"]))

    overview = {}
    if month_view:
        overview = _month_overview([] if staff else plans, shown_month, today,
                                   set() if staff else {d["date"] for d in mine_days},
                                   _month_load(user, staff, plans, shown_month, today, now, kind))
        # under the card, its open day's panel and the plan's two dates
        # (15.12.2026); _month_load made the termini of its window's weeks
        overview.update(_month_zone(user, staff, plans, shown_month, open_day, today, now, window_last, kind, admin))

    # the admin view's own (15.12.2026): the kind its filter shows and what
    # "+ Termin"'s dialog offers (a termin's panel that a form of it came
    # back with, ?termin=<id>, is the script's to open at load)
    admin_view = {}
    if admin:
        admin_view = {"tip": kind, "kinds": SESSION_KINDS, "kind_labels": PLAN_LABELS,
                      "weekdays": WEEKDAYS, "group_size": db.group_size()}

    return templates.TemplateResponse(request, "calendar.html", _ctx(
        request, user,
        # the card that asks a member of the gym for the questionnaire
        # (1.12.2026): it never stops a booking, and only filling it ends it
        ask_upitnik=not staff and gym_plan and db.upitnik_due(user, today),
        days=days, monday=monday, series_offer=series_offer, selected_day=selected_day,
        # the day a form comes back on (its `day`): the week's shown day, the
        # month's open one, none with none open (15.12.2026)
        shown_day=(open_day.isoformat() if open_day else "") if month_view else selected_day.isoformat(),
        prev_week=(monday - timedelta(days=7)).isoformat(),
        # none past the window's last week for a client (the phone's swipe too)
        next_week=(None if not staff and monday >= last_monday
                   else (monday + timedelta(days=7)).isoformat()),
        beyond_window=beyond_window, weeks_ahead=db.weeks_text(config.BOOKING_WEEKS),
        # the week's termini after a running plan's dospijeće: the plan of
        # the earliest such dospijeće, its two dates said once under the
        # termini (15.12.2026: Kraj and dospijeće, the tense by `today`)
        period_plan=period_plan, today=today,
        series_report=None if staff else _read_series_report(booked, skipped, paket, termini),
        mine_days=mine_days, next_booking=next_booking, cutoff_hours=config.CANCEL_CUTOFF_HOURS,
        # his Google Calendar's card under the next termin (#gkal, 8.12.2026,
        # the owner: "put the google sync option for people who are eligible
        # for that on the raspored tab"): the profile's state of it
        # (_google_block), drawn while it is "off" (offered, not connected:
        # its ✕ hides it on this device) or "broken"; connected, nothing (his
        # calendar is the proof). A member's own raspored alone: never
        # staff's (they book no termini) nor while staff act as him (the
        # consent is his)
        gkal=None if staff or _actor(request) is not None else _google_block(user),
        # with no plan running a client is told booking needs one (the plans
        # themselves are on /moja-clanarina since 18.10.2026): a plan that
        # books termini (SESSION_KINDS; 29.11.2026: online or prehrana alone
        # never said so)
        has_active_plan=gym_plan,
        slots_left=slots_left,
        view="month" if month_view else "week", **overview, **admin_view,
    ))


def _redirect_back(week: str, error: str | None = None, ok: str | None = None,
                   cta: str | None = None, series: int | None = None,
                   day: str = "", report: dict | None = None, view: str = "",
                   month: str = "") -> RedirectResponse:
    """Back to the calendar, on the right week, with feedback visible.
    The separator depends on whether `back` already has a query string —
    "/&error=..." is not a query string and the message silently vanishes.
    `cta` turns a refusal into an offer: it carries a PLAN KIND, never a URL —
    the alert builds the link itself, so a crafted ?cta= cannot become an
    off-site href. `series` (a session id) asks the calendar to offer that
    booking's weekly repeat. `day` is the day a phone was showing (ISO; any
    other value is dropped), so the page comes back on it. `report` is a
    series run's dates left out (_series_report), for the dialog. Since
    15.12.2026 `view` "month" (a form of the month's page: its day panel's
    sheet, the ✕ of its next termin and its bookings, the repeat offered
    after a booking made there) comes back to the month, `month` the grid it
    showed (YYYY-MM; anything else is dropped) and `day` its open day; the
    week's forms send no view and come back to the week."""
    from urllib.parse import quote

    if view == "month":
        back = "/raspored?view=month" + (f"&month={month}" if re.fullmatch(r"\d{4}-\d{2}", month) else "")
    else:
        back = f"/raspored?week={week}" if week else "/raspored"
    shown = _iso_day(day)
    for key, val in (("day", shown and shown.isoformat()), ("error", error), ("ok", ok),
                     ("cta", cta), ("series", series), *(report or {}).items()):
        if val:
            back += ("&" if "?" in back else "?") + f"{key}=" + quote(str(val))
    return RedirectResponse(back, status_code=303)


@app.post("/book/{session_id}")
def book(request: Request, session_id: int, background: BackgroundTasks, week: str = Form(""), series: str = Form(""),
         day: str = Form(""), view: str = Form(""), month: str = Form("")):
    """A booking (db.book), and with `series` "1" its weekly repeat. Since
    8.12.2026, once it is in, his Google calendar's sync after the response
    (gcal_sync.soon, a background task: the booking never waits on Google;
    every answer below carries it, the series' refusal's too). Since
    15.12.2026 one made from the month's day comes back to it (`view`,
    `month`: _redirect_back)."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    def back(error: str | None = None, **said) -> RedirectResponse:
        return _redirect_back(week, error, day=day, view=view, month=month, **said)

    try:
        db.book(user.id, session_id)
    except db.MembershipRequired as e:
        # the one refusal with a fix: send the price of the plan they just tried
        return back(str(e), cta=e.kind)
    except db.BookingError as e:
        return back(str(e))
    background.add_task(gcal_sync.soon, [user.id])
    if series == "1":
        # the phone's sheet: "Isti termin svaki tjedan" ticked, so the repeat
        # runs now (db.book_series' rules) and there is nothing left to offer.
        # The booking above stands whatever the series says.
        try:
            res = db.book_series(user.id, session_id)
        except db.BookingError as e:
            return back("Rezervirano ✓, ali " + _lower_first(str(e)))
        text, any_more = _series_feedback(res)
        # a date left out: the dialog says which and why (#seriesDlg)
        report = _series_report(res)
        if not any_more:
            # the booking stands, the repeat found nothing to add: say so
            # without contradicting the ✓ ("nijedan termin nije rezerviran")
            why = text.split(" — ", 1)[1] if " — " in text else ""
            return back(ok="Rezervirano ✓ — samo ovaj termin" + (", " + why if why else "."), report=report)
        return back(ok="Rezervirano ✓ — " + _lower_first(text), report=report)
    return back(ok="Rezervirano ✓", series=session_id)


def _lower_first(text: str) -> str:
    """A message continued after "Rezervirano ✓ — " / ", ali ": the
    _series_feedback style, lower case after the dash."""
    return text[:1].lower() + text[1:]


def _termin(n: int) -> str:
    """The noun after a count: 1 termin, 3 termina, 21 termin."""
    return "termin" if n % 10 == 1 and n % 100 != 11 else "termina"


def _series_feedback(res: dict) -> tuple[str, bool]:
    """(alert text, ok?) after a series run: the dates booked, the dates
    skipped and why, a spent paket or the bought termini used up. Nothing
    booked at all is an error."""
    def days(ds):
        return ", ".join(f"{d:%-d.%-m.}" for d in ds)

    tail = []
    if res["skipped"]:
        tail.append("preskočeno " + ", ".join(f"{d:%-d.%-m.} ({why})" for d, why in res["skipped"]))
    n = len(res["booked"])
    if n:
        if res["stopped"] == "paket":
            tail.append(f"paket od {res['quota']} treninga je popunjen, ostatak nije rezerviran")
        elif res["stopped"] == "termini":
            tail.append("nemaš više kupljenih termina, ostatak nije rezerviran")
        return " — ".join([f"Rezervirano još {n} {_termin(n)}: {days(res['booked'])}", *tail]), True
    if res["stopped"] == "paket":
        tail.append(f"paket od {res['quota']} treninga je popunjen")
    elif res["stopped"] == "termini":
        tail.append("nemaš više kupljenih termina")
    elif not tail:
        tail.append(f"do {res['until']:%-d.%-m.} nema više termina")
    return " — ".join(["Nijedan termin nije rezerviran", *tail]) + ".", False


@app.post("/book/{session_id}/series")
def book_series(request: Request, session_id: int, background: BackgroundTasks, week: str = Form(""),
                day: str = Form(""), view: str = Form(""), month: str = Form("")):
    """"Isti termin svaki tjedan": the slot just booked, on every later week
    of the booking window up to the plan's dospijeće (the rules are
    db.book_series'). A date left out opens the dialog (#seriesDlg). Since
    8.12.2026 his Google calendar's sync after the response; since
    15.12.2026 back to the month when offered there (`view`, `month`)."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    def back(error: str | None = None, **said) -> RedirectResponse:
        return _redirect_back(week, error, day=day, view=view, month=month, **said)

    if not db.user_booking_ids(user.id, [session_id]):
        # the offer only ever follows the client's own booking
        return back("Nemaš rezervaciju za ovaj termin.")
    try:
        res = db.book_series(user.id, session_id)
    except db.MembershipRequired as e:
        return back(str(e), cta=e.kind)
    except db.BookingError as e:
        return back(str(e))
    background.add_task(gcal_sync.soon, [user.id])
    text, ok = _series_feedback(res)
    report = _series_report(res)
    return back(ok=text, report=report) if ok else back(text, report=report)


@app.post("/cancel/{session_id}")
def cancel(request: Request, session_id: int, background: BackgroundTasks, week: str = Form(""), day: str = Form(""),
           view: str = Form(""), month: str = Form("")):
    """A booking dropped (db.cancel_booking); since 8.12.2026 his Google
    calendar's sync after the response; since 15.12.2026 back to the month
    when dropped there (`view`, `month`: _redirect_back)."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    try:
        db.cancel_booking(user.id, session_id)
    except db.BookingError as e:
        return _redirect_back(week, str(e), day=day, view=view, month=month)
    background.add_task(gcal_sync.soon, [user.id])
    return _redirect_back(week, ok="Rezervacija je otkazana.", day=day, view=view, month=month)


# a verification link (6.12.2026, the second security review, its second
# batch): someone signs up a member's address, she gets "potvrdi email" from
# her own gym and clicks it, and the account was verified with the
# stranger's password; a mail scanner that opens links did the same with
# nobody clicking. Verifying asks for both now, the link (the inbox) and the
# account's password (whoever set it), together: the link's GET changes
# nothing, its page posts the password.
VERIFY_WRONG = "Pogrešna lozinka."
VERIFIED_BEFORE = "/login?ok=Email+je+već+potvrđen+—+prijavi+se."


def _verify_account(token: str):
    """(the account a verification link names, None) or (None, the
    redirect to answer with): a bad or expired token and an account that is
    not there VERIFY_LINK_BAD on /login; one already verified says so
    there."""
    from urllib.parse import quote

    email = auth.read_verify_token(token)
    u = db.get_user_by_email(email) if email else None
    if u is None:
        return None, RedirectResponse("/login?error=" + quote(db.VERIFY_LINK_BAD), status_code=303)
    if u.email_verified:
        return None, RedirectResponse(VERIFIED_BEFORE, status_code=303)
    return u, None


@app.get("/auth/verify", response_class=HTMLResponse)
def auth_verify(request: Request, token: str = ""):
    """A verification link: the page that asks for the account's password
    (verify.html; the section's comment), its email as plain text, the
    token in the form. It changes nothing: opening it verifies no one."""
    u, answer = _verify_account(token)
    if answer is not None:
        return answer
    return templates.TemplateResponse(request, "verify.html", _ctx(request, None, email=u.email, token=token))


@app.post("/auth/verify")
def auth_verify_post(request: Request, token: str = Form(""), password: str = Form("")):
    """The link's page posted: the token read again, then the account's
    password checked as a login checks it (auth.dummy_hash when it has
    none), under the login's own throttle (auth.login_limits for that email
    and this address: a wrong password here is a failed login; past a
    limit LOGIN_THROTTLED on /login before the password is checked). Wrong:
    back to the page, "Pogrešna lozinka.". Right: the account verified while
    its password is still the one just checked (db.verify_email, under the
    row lock a sign-up takes: one landing during the check verifies
    nothing, and the answer is the wrong password's), the owner told of a
    first verification (never a second, never his own), the attempt taken
    back and this email's failures from here forgotten as a login's are,
    and the member logged in at once (_logged_in, the known device's
    cookie), landing where a login lands. Verified meanwhile by another
    post of the page: as an account verified before."""
    from urllib.parse import quote

    u, answer = _verify_account(token)
    if answer is not None:
        return answer
    addr = _client_addr(request)
    limits = auth.login_limits(u.email, addr, known=auth.is_known(request.cookies.get(auth.KNOWN_COOKIE), u.email))
    attempt = auth.THROTTLE.take(limits)
    if attempt is None:
        return RedirectResponse(f"/login?error={quote(LOGIN_THROTTLED)}", status_code=303)
    stored = u.password_hash
    right = auth.verify_password(password, stored or auth.dummy_hash()) and bool(stored)
    newly = db.verify_email(u.email, stored) if right else None
    if newly is None:
        return RedirectResponse(f"/auth/verify?token={quote(token)}&error={quote(VERIFY_WRONG)}", status_code=303)
    auth.THROTTLE.drop(limits, attempt)              # the right password: no failure
    auth.THROTTLE.forget(auth.login_pair(u.email, addr))
    if not newly:
        return RedirectResponse(VERIFIED_BEFORE, status_code=303)
    # Owner hears about REAL arrivals only: first verification, never a
    # repeated one, never the owner verifying their own account.
    if config.OWNER_EMAIL and u.email.strip().lower() != config.OWNER_EMAIL:
        try:
            mailer.send_new_user_notice(config.OWNER_EMAIL, u.email, u.full_name)
        except Exception:
            pass   # never block a verification on the courtesy mail
    return _known(_logged_in(request, u, "/"), u.email)


@app.get("/forgot", response_class=HTMLResponse)
def forgot_page(request: Request):
    return templates.TemplateResponse(request, "forgot.html", _ctx(request, None))


@app.post("/forgot")
def forgot(request: Request, background: BackgroundTasks, email: str = Form(...)):
    """The reset link by email. Same response whether or not the account
    exists — no enumeration. Since 29.11.2026 at most auth.RESETS_EMAIL (3)
    reset emails for one email in 15 minutes and auth.RESETS_ADDR (10) from
    one address (auth.reset_limits, the login's throttle): past either no
    email goes, and the page answers exactly as for one sent (never which).
    Since 6.12.2026 (the second security review) past the cap over every
    such email too (auth.take_auth_email); and an email past
    auth.EMAIL_MAX (320) characters, which no account's is, gets the page
    at once, never looked up, and the page never says more than 320
    characters of what was typed."""
    email = email.strip().lower()

    def page(dev_link: str | None = None):
        return templates.TemplateResponse(request, "verify_sent.html", _ctx(
            request, None, email=email[:auth.EMAIL_MAX], dev_link=dev_link, reset_mode=True))

    if len(email) > auth.EMAIL_MAX:
        return page()
    u = db.get_user_by_email(email)
    if u is None:
        return page()
    known = auth.is_known(request.cookies.get(auth.KNOWN_COOKIE), u.email)
    if (auth.THROTTLE.take(auth.reset_limits(u.email, _client_addr(request), known=known)) is None
            or not auth.take_auth_email()):
        return page()                                    # as for one sent: nothing says it was not
    link = f"{config.PUBLIC_BASE_URL}/reset?token={auth.make_reset_token(u.email, u.password_hash)}"
    # its slash form as the account's (27.11.2026), its greeting his first name (5.12.2026)
    if config.IS_PROD:
        # after the answer (5.12.2026, the security review: a failed send's
        # error page, and the send's own time, told an address with an
        # account from one without)
        background.add_task(mailer.send_password_reset_email, u.email, link, u.sex, u.name)
        return page()
    sent = mailer.send_password_reset_email(u.email, link, u.sex, u.name)
    return page(None if sent else link)


@app.get("/reset", response_class=HTMLResponse)
def reset_page(request: Request, token: str = ""):
    if auth.read_reset_token(token) is None:
        return RedirectResponse("/forgot?error=Link+nije+valjan+ili+je+istekao.", status_code=303)
    return templates.TemplateResponse(request, "reset.html", _ctx(request, None, token=token))


@app.post("/reset")
def reset(request: Request, token: str = Form(...), password: str = Form(...)):
    """A new password from a reset link. Since 29.11.2026 it ends every
    session of the account (their marker is the old password's:
    _session_user) but this browser's: one logged in as that account here
    stays so, its marker the new password's, as before the markers. Since
    6.12.2026 (the second security review: a used link's signature stays
    good for its hour, and each post of it cost a password's hash, a
    quarter of a second of the CPU, with no limit) at most
    auth.RESET_POSTS_ADDR (10) posts from one address in 15 minutes
    (RESET_THROTTLED, back on /forgot), and nothing is hashed before a
    plain read has found the link still good (db.reset_link_live);
    db.reset_password asks again under the row lock."""
    from urllib.parse import quote

    if auth.THROTTLE.take(auth.reset_post_limits(_client_addr(request))) is None:
        return RedirectResponse("/forgot?error=" + quote(RESET_THROTTLED), status_code=303)
    data = auth.read_reset_token(token)
    if data is None:
        return RedirectResponse("/forgot?error=Link+nije+valjan+ili+je+istekao.", status_code=303)
    if not auth.password_ok(password):
        return RedirectResponse(f"/reset?token={quote(token)}&error=Lozinka+mora+imati+barem+8+znakova.",
                                status_code=303)
    email, marker = data
    if not db.reset_link_live(email, marker):
        return RedirectResponse("/forgot?error=Link+je+već+iskorišten+—+zatraži+novi.", status_code=303)
    new_hash = auth.hash_password(password)
    if not db.reset_password(email, new_hash, marker):
        return RedirectResponse("/forgot?error=Link+je+već+iskorišten+—+zatraži+novi.", status_code=303)
    # whoever filled the account's count of failures from everywhere no
    # longer keeps its owner out (5.12.2026, the security review)
    auth.THROTTLE.forget(("login-email", auth.email_key(email)))
    uid = request.session.get("user_id")
    me = db.get_user(uid) if isinstance(uid, int) and uid else None
    if me is not None and me.email.strip().lower() == email.strip().lower():
        request.session["pw"] = auth.pw_marker(new_hash)
    return RedirectResponse("/login?ok=Lozinka+je+promijenjena+—+prijavi+se.", status_code=303)


# ---------- logging in with Google (7.12.2026) ----------
#
# The owner: "I would implement google prijava now as well, yes". The Google
# Cloud project is his; its client's id and secret are config's, and without
# both the feature is dormant (config.google_login): no button, and these
# routes answer 404. OpenID Connect's authorization-code flow (google.py, the
# only file that talks to Google): GET /prijava/google keeps a state and a
# nonce in the session for GOOGLE_FLOW_SECONDS and sends the browser to
# Google; Google sends it back to /prijava/google/povratak, the one address
# registered at Google, where the state is checked (once) and the code traded
# for the id_token, whose claims are checked. Whose account it is:
# db.google_account (the subject's account, else the address's, linked now;
# docs/shell.md says why one never verified loses its password), else a new
# address, which /signup's own rules let in or not; let in, the Google
# identity waits in the session for GOOGLE_PENDING_SECONDS while the
# completion page (/prijava/google/dovrsi) asks what a sign-up asks but the
# email and the password. A sign-in is POST /login's success (_sign_in).
# Every failure is one sentence on /login (auth.google.failed), and the log
# says the failure's kind, never a value (no code, token, address or id).

GOOGLE_FLOW_SECONDS = 10 * 60           # a sign-in's state and nonce, kept in the session
GOOGLE_PENDING_SECONDS = 15 * 60        # a new address's Google identity, until its completion page is sent


def _google_on() -> None:
    """The feature's routes answer 404 while it is dormant (config.google_login)."""
    if not config.google_login():
        raise HTTPException(status_code=404)


def _google_failed(reason: str):
    """Back to /login with the one sentence of every failure
    (auth.google.failed, as edited), the log saying its kind alone
    (`reason`: a fixed word or an exception's type, never a value)."""
    from urllib.parse import quote

    print(f"[google] sign-in failed: {reason}")
    sentence = db.copy_texts().get("auth.google.failed") or copy.SLOTS["auth.google.failed"].default
    return RedirectResponse("/login?error=" + quote(sentence), status_code=303)


def _google_flow_ok(flow, state: str) -> bool:
    """Whether the session's sign-in (`g_flow`) is this answer's: there, not
    older than GOOGLE_FLOW_SECONDS, its state the one Google sent back
    (compared in constant time)."""
    if not isinstance(flow, dict) or not isinstance(state, str) or not state or not state.isascii():
        return False
    kept, at = flow.get("state"), flow.get("at")
    if not isinstance(kept, str) or not isinstance(flow.get("nonce"), str) or not isinstance(flow.get("next"), str):
        return False
    if isinstance(at, bool) or not isinstance(at, (int, float)) or not 0 <= _clock() - at <= GOOGLE_FLOW_SECONDS:
        return False
    import secrets

    return secrets.compare_digest(state.encode(), kept.encode())


def _google_pending(request: Request) -> dict | None:
    """A new address's Google identity waiting in the session for its
    completion page (`g_pending`: sub, email, given, family, at), else None:
    none, or older than GOOGLE_PENDING_SECONDS (then it goes)."""
    p = request.session.get("g_pending")
    if (isinstance(p, dict) and all(isinstance(p.get(k), str) for k in ("sub", "email", "given", "family"))
            and not isinstance(p.get("at"), bool) and isinstance(p.get("at"), (int, float))
            and 0 <= _clock() - p["at"] <= GOOGLE_PENDING_SECONDS):
        return p
    request.session.pop("g_pending", None)
    return None


def _google_signup_refusal(email: str):
    """/signup's own rules for a new address (config.signup_mode: closed,
    invite with ALLOWED_EMAILS, open; and an address that is none), each
    refusal answered as /signup answers it, on /signup; None when it may
    sign up."""
    if config.signup_mode() == "closed":
        return RedirectResponse(SIGNUP_CLOSED, status_code=303)
    if not auth.email_ok(email):
        return RedirectResponse(SIGNUP_BAD_EMAIL, status_code=303)
    if not config.email_allowed(email):
        return RedirectResponse(SIGNUP_NOT_INVITED, status_code=303)
    return None


def _tell_owner(u) -> None:
    """The owner told of a new member, as a verification link's first use
    tells him (auth_verify_post): never of his own account, and a failed
    send never stops the sign-in."""
    if config.OWNER_EMAIL and u.email.strip().lower() != config.OWNER_EMAIL:
        try:
            mailer.send_new_user_notice(config.OWNER_EMAIL, u.email, u.full_name)
        except Exception:
            pass


@app.get("/prijava/google")
def google_start(request: Request, next: str | None = None):
    """"Nastavi s Googleom": a state and a nonce (secrets.token_urlsafe)
    kept in the session (`g_flow`) with `next` (a path of this site alone:
    _safe_next, the login's rule) and the time, then Google's page
    (google.auth_url). At most auth.GOOGLE_STARTS_ADDR (60) from one
    address in 15 minutes (auth.google_limits): past it the one failure
    sentence, nothing kept."""
    _google_on()
    if auth.THROTTLE.take(auth.google_limits(_client_addr(request))) is None:
        return _google_failed("throttled")
    import secrets

    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    request.session["g_flow"] = {"state": state, "nonce": nonce, "next": _safe_next(next), "at": int(_clock())}
    return RedirectResponse(google.auth_url(state, nonce), status_code=303)


@app.get("/prijava/google/povratak")
def google_back(request: Request, background: BackgroundTasks, code: str = "", state: str = "", error: str = ""):
    """Google's answer, at the one address registered for the client. The
    session's sign-in is taken out at once (used once: a second answer for
    it finds none); Google's `error` (the user said no) or no code, a state
    not the session's or one too old, a code the token endpoint does not
    trade (google.exchange), an id_token whose claims fail (google.claims):
    each the one failure sentence on /login, nobody signed in. Then whose
    account it is (_google_sign_in).
    Since 8.12.2026 the calendar's consent comes back here too (the one
    address registered at Google): the flow the session holds says which,
    by its kind (CALENDAR_FLOW: _calendar_back), never the request, so a
    sign-in's answer never finishes as the calendar's, nor the reverse."""
    _google_on()
    flow = request.session.pop("g_flow", None)
    if isinstance(flow, dict) and flow.get("kind") == CALENDAR_FLOW:
        return _calendar_back(request, background, flow, code, state, error)
    if error or not code:
        return _google_failed("google")
    if not _google_flow_ok(flow, state):
        return _google_failed("state")
    try:
        who = google.claims(google.exchange(code), flow["nonce"], datetime.now(config.TZ))
    except google.GoogleError as e:
        return _google_failed(type(e).__name__)
    return _google_sign_in(request, who, flow["next"])


def _google_sign_in(request: Request, who: dict[str, str], dest: str):
    """A Google identity whose claims passed: its account signed in
    (db.google_account: the subject's, else the address's, linked now; one
    it verified tells the owner, as a first verification does), landing at
    `dest`; an account linked to another Google account refused (the one
    sentence). A new address: /signup's rules (_google_signup_refusal), then
    its identity kept for the completion page."""
    try:
        u, newly = db.google_account(who["sub"], who["email"])
    except (db.GoogleConflict, IntegrityError) as e:
        return _google_failed(type(e).__name__)
    if u is not None:
        request.session.pop("g_pending", None)
        if newly:
            _tell_owner(u)
        return _sign_in(request, u, dest)
    refusal = _google_signup_refusal(who["email"])
    if refusal is not None:
        return refusal
    request.session["g_pending"] = {"sub": who["sub"], "email": who["email"],
                                    "given": who["given_name"][:PROFILE_NAME_MAX],
                                    "family": who["family_name"][:PROFILE_NAME_MAX], "at": int(_clock())}
    return RedirectResponse("/prijava/google/dovrsi", status_code=303)


@app.get("/prijava/google/dovrsi", response_class=HTMLResponse)
def google_finish_page(request: Request):
    """The sign-up's completion for a new address from Google, in the
    sign-up's look: "Prijavljuješ se Google računom <email>.", then what the
    sign-up asks but the email and the password (the first name, the last
    name, both as Google gave them, and "Spol"), the sign-up's button and its
    line on the legal pages. No identity waiting (or an old one): the one
    failure sentence."""
    _google_on()
    pending = _google_pending(request)
    if pending is None:
        return _google_failed("pending")
    return templates.TemplateResponse(request, "google_dovrsi.html", _ctx(
        request, None, email=pending["email"], given=pending["given"], family=pending["family"],
        name_max=PROFILE_NAME_MAX))


@app.post("/prijava/google/dovrsi")
def google_finish(request: Request, name: str = Form(""), last_name: str = Form(""), sex: str = Form("")):
    """The completion page sent: /signup's rules again (its mode may have
    changed), each refusal as /signup says it (the address's on /signup,
    the identity dropped; the names' length, "Spol" and the sign-ups'
    throttle back on this page); then the account (db.create_google_user:
    verified, linked, no password), the owner told as of a confirmed
    sign-up (no verification email: Google has verified the address), and
    the member signed in where a confirmed sign-up lands (_sign_in to "/",
    so a profile without its date of birth goes to its first-login step).
    Two posts at once make one account: the second meets the unique rules
    and signs in to the one the first made (db.google_account)."""
    from urllib.parse import quote

    _google_on()
    pending = _google_pending(request)
    if pending is None:
        return _google_failed("pending")
    email = pending["email"]
    refusal = _google_signup_refusal(email)
    if refusal is not None:
        request.session.pop("g_pending", None)
        return refusal
    back = "/prijava/google/dovrsi?error="
    if len(name.strip()) > PROFILE_NAME_MAX or len(last_name.strip()) > PROFILE_NAME_MAX:
        return RedirectResponse(back + quote(f"Najviše {PROFILE_NAME_MAX} znakova."), status_code=303)
    if not (auth.name_ok(name) and auth.name_ok(last_name)):       # 10.12.2026, as /signup
        return RedirectResponse(back + quote(NAME_REFUSED), status_code=303)
    try:
        chosen = db.read_sex(sex)
        if chosen is None:
            raise ValueError(db.NO_SEX)
    except ValueError as e:
        return RedirectResponse(back + quote(str(e)), status_code=303)
    if auth.THROTTLE.take(auth.signup_limits(_client_addr(request))) is None:
        return RedirectResponse(back + quote(SIGNUP_THROTTLED), status_code=303)
    try:
        u, newly = db.create_google_user(email, pending["sub"], name, last_name, chosen), True
    except IntegrityError:
        try:
            u, newly = db.google_account(pending["sub"], email)
        except (db.GoogleConflict, IntegrityError) as e:
            request.session.pop("g_pending", None)
            return _google_failed(type(e).__name__)
        if u is None:
            request.session.pop("g_pending", None)
            return _google_failed("taken")
    request.session.pop("g_pending", None)
    if newly:
        _tell_owner(u)
    return _sign_in(request, u, "/")


# ---------- trainer admin ----------

def _require_trainer(request: Request):
    """A staff route (_is_staff: the trainer and the owner)."""
    user = current_user(request)
    if user is None:
        return None, RedirectResponse("/login", status_code=303)
    if not _is_staff(user):
        raise HTTPException(status_code=403, detail="Samo trener")
    return user, None


def _require_owner(request: Request):
    user = current_user(request)
    if user is None:
        return None, RedirectResponse("/login", status_code=303)
    if not _is_owner(user):
        raise HTTPException(status_code=403, detail="Samo vlasnik aplikacije")
    return user, None


# ---------- the admin's routes (15.12.2026, the roles) ----------

def _require_admin(request: Request):
    """An admin's route (_is_admin: an admin, the owner): nobody logged in
    to the login; anyone else, a Trener or a member, the 403 a member gets
    from _require_trainer. While staff act as a member the request is the
    member's (current_user), refused as he is."""
    user = current_user(request)
    if user is None:
        return None, RedirectResponse("/login", status_code=303)
    if not _is_admin(user):
        raise HTTPException(status_code=403, detail="Samo admin")
    return user, None


def _admin_fetch(request: Request):
    """_require_admin for the in-place editor's fetches (POST /copy/{key},
    /copy/{key}/slika), answered in JSON as they always were: (the admin,
    None), or (None, the refusal): 401 for nobody logged in, 403 for anyone
    else (a Trener, a member, staff acting as one)."""
    user = current_user(request)
    if user is None:
        return None, JSONResponse({"ok": False, "error": "Prijava je istekla — prijavi se ponovno."}, status_code=401)
    if not _can_edit_texts(user):
        return None, JSONResponse({"ok": False, "error": "Tekstove uređuje samo admin."}, status_code=403)
    return user, None


# Which staff routes are an admin's (_require_admin, _admin_fetch) and which
# the owner's (_require_owner), by method and path as the router has them;
# every other staff route is any staff's (_require_trainer).
# tests/test_uloge.py walks every route of the app: a route that calls one
# of the guards is in the list its guard says, so a route added later is
# classed here or there.
_ADMIN_ROUTES = frozenset({
    # memberships and uplate, the payment details ("except changing the subscriptions")
    ("GET", "/clanarine"), ("GET", "/clanarine/podaci"), ("POST", "/clanarine/podaci"),
    *(("POST", f"/clanarine/{{user_id}}/{what}") for what in (
        "uplata", "ukloni", "ponisti", "produlji", "ponisti-produljenje", "odgodi", "treninga", "napomena")),
    # the accounts ("the number of users"), the Trener's role ("Me and Amir appoint a Trainer")
    ("GET", "/korisnici"), ("POST", "/korisnici/{user_id}/obrisi"), ("POST", "/korisnici/{user_id}/trainer"),
    # the messages to many (the page counts the members a message reaches) and
    # the automatic notifications' card, which is drawn on that page
    ("GET", "/poruke/obavijesti"), ("POST", "/poruke/obavijesti"), ("POST", "/poruke/obavijesti/proba"),
    ("POST", "/poruke/automatske"), ("POST", "/poruke/automatske/proba"),
    # the in-place editor ("The trainer shouldnt be allowed to change any text
    # with the "uredi tekst" button.."): a text, a photo, the announcements,
    # the gym's cards, the price list's rows, the questionnaire's questions,
    # every text on one page
    ("POST", "/copy/{key}"), ("POST", "/copy/{key}/slika"),
    ("POST", "/aktualno/nova"), ("POST", "/aktualno/{ann_id}/obrisi"), ("POST", "/aktualno/{ann_id}/pomak"),
    ("POST", "/dvorana/nova"), ("POST", "/dvorana/{card_id}/obrisi"), ("POST", "/dvorana/{card_id}/gumb"),
    ("POST", "/cjenik/stavka/nova"), ("POST", "/cjenik/stavka/{item_id}/obrisi"),
    ("POST", "/upitnik/pitanje/nova"), ("POST", "/upitnik/pitanje/{question_id}"),
    ("POST", "/upitnik/pitanje/{question_id}/pomak"), ("POST", "/upitnik/pitanje/{question_id}/obrisi"),
    ("GET", "/tekstovi"),
})
_OWNER_ROUTES = frozenset({
    ("GET", "/statistika"), ("GET", "/kao/zapisi"),
    ("POST", "/korisnici/{user_id}/admin"),             # the admin's role
})


# ---------- staff act as a member ("Gledaj kao član", 26.11.2026) ----------
#
# The owner: "What if we have a user selection somewhere in the app for the
# admins much higher in the hierarchy and then Amir can look at the app just
# like the user sees the app and he can do everything the user does in the
# same way?" … "so that nothing is lost in the communication or display
# between him and the user". While a staff member (the trainer, the owner)
# is "in" a member's account, current_user IS the member: every page and
# every route behaves as for him (his plans, his gates; a staff route
# refuses as it refuses any member), the staff member the actor beside him.
# The session holds it: as_user_id (the member), as_seen (the last request's
# time, for the idle limit), as_back (where "Izađi" goes), and since
# 27.11.2026 as_scope for a tab's view (below). Closed while acting: a card
# payment (_card_by_member) and sending the upitnik (its consent is the
# member's). Every write done so is recorded (ActingLog), for the owner
# alone.
#
# Two ways in (27.11.2026). The whole app, as since 26.11.2026: Admin ▾ →
# Gledaj kao član, a roster's "Kao član →", the read-only karton's "Otvori
# kao član". And a tab's view, the two searches' (the Karton tab's, POST
# /karton/clan, and Dvoranski treninzi's, POST /dvoranski/clan; the owner:
# "When entered via the karton tab search, I dont want to view the whole app
# as that user ... but only that karton tab. If then Amir or I switch the
# tab, then its no longer that users view."): as_scope set, the member's
# Karton and Dvoranski treninzi are his (_in_member_tab), read and write,
# and any other request ends the view before it runs (_acting_guard) and
# runs as the staff member's own; the bar over its pages is staff's own,
# every link of it the exit (GET /kao/izlaz?kamo=…).

# (17.12.2026) as_termin: the termin of a view in its window (as_scope "termin", below)
_ACTING_KEYS = ("as_user_id", "as_seen", "as_back", "as_scope", "as_termin")
# the paths that never depend on who asks (the static files, the
# announcements' photos, the service worker, the healthcheck; since
# 27.11.2026 the two a browser may fetch on its own, 404 for everyone, so
# that one never ends a tab's view; from 7.12.2026 until the link went on
# 8.12.2026 a member's calendar link, whose token said whose it was): let be
_ACTING_FREE = ("/static/", "/slika/", "/sw.js", "/healthz", "/favicon.ico", "/apple-touch-icon")
# the two writes a page drawn for another identity may always send: the way
# out of the view and out of the session
_ACTING_EXITS = ("/kao/izlaz", "/logout")
ACTING_EXPIRED = "Pregled kao član je istekao — odaberi člana ponovno."
ACTING_ENDED = "Pregled kao član je završen — ništa nije spremljeno."
ACTING_STALE = "Stranica je bila otvorena prije ulaska u pregled kao član — ništa nije spremljeno."
ACTING_REFUSED = "U račun trenera ili vlasnika se ne ulazi."
# a page asked for off the member's two areas ends a tab's view: the page,
# the staff member's own, says so once (its slash form his)
ACTING_LEFT = "Izašao/la si iz pregleda člana."
# a tab's view (27.11.2026): the member's two areas, every address under them
# his, but these, which are staff's (the two entries, the templates, since
# 28.11.2026 the admin's list of members Dvoranski treninzi; and the
# read-only view /karton/<id>, _in_member_tab)
_TAB_AREAS = ("/karton", "/dvoranski")
_TAB_STAFF = ("/karton/clan", "/dvoranski/clan", "/dvoranski/clanovi", "/dvoranski/predlosci")


def _in_member_tab(path: str) -> bool:
    """In a tab's view (the session's as_scope), whether a request is the
    member's: his Karton and his Dvoranski treninzi, every address under
    them (his forms, his trainings, their writes), and /media (his files,
    his exercises' clips); not the staff routes under those two, the
    entries (/karton/clan, /dvoranski/clan), the read-only view of a karton
    (/karton/<id>), the admin's list of members (/dvoranski/clanovi) and
    the templates (/dvoranski/predlosci…). A path is read without its
    trailing slash."""
    p = path.rstrip("/") or "/"
    if p.startswith("/media/"):
        return True
    if not any(p == area or p.startswith(area + "/") for area in _TAB_AREAS):
        return False
    if re.fullmatch(r"/karton/[0-9]+", p):
        return False
    return not any(p == staff or p.startswith(staff + "/") for staff in _TAB_STAFF)


def _asks_for_page(request: Request) -> bool:
    """Whether a GET is a page asked for (a link followed, an address typed,
    a reload): a browser's navigation says so in Sec-Fetch-Mode
    ("navigate") or Sec-Fetch-Dest ("document"); one that sends no
    Sec-Fetch-* names HTML in its Accept. An image, a script, a fetch() is
    no page. The mode comes first (Fable's review, 27.11.2026, in a browser
    with the app's service worker, which every returning visitor has): the
    worker hands a navigation on with fetch(e.request), and Chromium sends
    that with Sec-Fetch-Dest "empty" and Sec-Fetch-Mode "navigate": read by
    its Dest alone, no page under the service worker was ever one. The
    headers' reading is _sec_fetch's (29.11.2026), shared with _page_asked;
    a request they say nothing of names HTML in its Accept or is none."""
    said = _sec_fetch(request)
    return said if said is not None else "text/html" in request.headers.get("accept", "")


def _with_flash(request: Request, text: str) -> str:
    """The very address asked for (its path and its query, an `ok` of its
    own left out) with `text` as its ok flash. Its leading slashes one
    (29.11.2026): "//evil.com/x" would be another site's address."""
    from urllib.parse import quote, urlencode

    pairs = [(k, v) for k, v in request.query_params.multi_items() if k != "ok"] + [("ok", text)]
    return quote("/" + request.url.path.lstrip("/")) + "?" + urlencode(pairs)


def _clock() -> float:
    """Now, as the idle limit counts it (epoch seconds); since 7.12.2026 the
    sign-in with Google's times in the session too (GOOGLE_FLOW_SECONDS,
    GOOGLE_PENDING_SECONDS)."""
    import time

    return time.time()


def _acting_check(session: dict, member_id) -> tuple[str, object, object]:
    """The session's view as a member, checked against the accounts now:
    ("ok", the staff member, the member); ("actor", …) when the one logged
    in is gone or no longer staff, or (29.11.2026) his password has changed
    since his login (_session_user: the session cleared, a guest's);
    ("member", …) when the member is gone or has become staff. The member's
    own password is his: a reset of it ends no staff member's view."""
    actor = _session_user(session)
    if actor is None or not _can_edit_copy(actor):
        return "actor", None, None
    member = db.get_user(member_id) if isinstance(member_id, int) else None
    if member is None or _can_edit_copy(member):
        return "member", actor, None
    return "ok", actor, member


def _record_acting(actor, member, method: str, path: str, status: int | None) -> None:
    """A row of the record (db.record_acting); a failure to write it is
    printed, never raised: the request it records stands."""
    try:
        db.record_acting(actor, member, method, path, status)
    except Exception as e:
        print(f"[kao] the record of {method} {path} failed: {e!r}")


async def _acting_guard(app_, scope, receive, send) -> None:
    """Before every route (_ActingGuard, inside SessionMiddleware).

    Not acting: a write (any method but GET, HEAD, OPTIONS) that names a
    member (the page it came from was drawn while acting: ?kao= / X-QMT-Kao)
    executes nothing, back to /kao saying the view has ended. Acting: the
    session is checked first. An actor who is no longer staff (or gone) is
    dropped to /, a member who is gone or has become staff, and a view idle
    for config.ACT_AS_IDLE_MINUTES, drop to /kao saying it expired: the three
    keys go and NOTHING runs, GET or POST (a form left open on the member's
    karton must never save into the staff member's own, nor anything else
    run as him), but a logout, which runs. In a tab's view (as_scope, since
    27.11.2026) a request off the member's two areas (_in_member_tab) and no
    exit ends the view before it runs, the keys gone, and is the staff
    member's own: a page asked for (_asks_for_page) is sent on to its very
    address saying so ("Izašao/la si iz pregleda člana."), so nobody takes
    his own page for the member's; a write that still names a member (its
    marker) runs nothing, back to /kao saying the view has ended, as any
    such write outside a view; anything else runs, as his. A prefetch or a
    prerender (_prefetch, 29.11.2026: the browser asking on its own, while
    staff are still on the member's page) ends nothing: a 503 with no body
    and Cache-Control: no-store, the session as it was. Then the last
    request's time is stamped, and a write runs only when its page was
    drawn for this member (its marker is his id; base.html adds it to every
    form and fetch of a page drawn while acting): else nothing, back to his
    karton saying so. "Izađi" and the logout always pass. A write that runs
    as the member is recorded with its status (None when the app failed),
    never failing the request.

    Since 17.12.2026 a termin's window (as_scope "termin", as_termin its
    termin: the section "the termin's window and its lock" below): the
    view's requests are the member's on his training of THAT termin alone
    (_in_termin_view, its id read with the termin, db.window_view); the
    window's own routes (_window_route: another name, "Termin", the lock)
    are the staff account's and end the view before they run, no flash, no
    marker asked (a prefetch of one ends nothing: 503); a page of a training
    off the view (the browser's Back to the name before) goes back to the
    window, no flash; any other request ends it as a tab's view ends. Idle
    or its member gone, it ends back at its window, not at /kao. And a
    session the tablet's lock holds (the session's `lock`) is the lock's
    guard's alone (_lock_guard), before anything else is asked."""
    if scope["type"] != "http" or scope["path"].startswith(_ACTING_FREE):
        await app_(scope, receive, send)
        return
    from urllib.parse import quote

    from starlette.concurrency import run_in_threadpool

    request = Request(scope)
    session, path, method = request.session, scope["path"], scope["method"]
    if session.get("lock") is not None:
        await _lock_guard(app_, scope, receive, send, request)
        return
    write = method not in ("GET", "HEAD", "OPTIONS")
    leaving = path in _ACTING_EXITS
    marker = request.query_params.get("kao") or request.headers.get("x-qmt-kao") or ""
    member_id = session.get("as_user_id")
    if member_id is None:
        # a window's own write (a name, the lock) is the staff account's
        # whatever page sent it: a member's page in the window carries his marker
        if write and marker and not leaving and not _window_route(method, path):
            await RedirectResponse("/kao?error=" + quote(ACTING_ENDED), status_code=303)(scope, receive, send)
            return
        await app_(scope, receive, send)
        return
    verdict, actor, member = await run_in_threadpool(_acting_check, session, member_id)
    seen, now = session.get("as_seen"), _clock()
    if verdict == "ok" and not (isinstance(seen, (int, float)) and now - seen <= config.ACT_AS_IDLE_MINUTES * 60):
        verdict = "expired"
    scope_kind = session.get("as_scope")
    if verdict != "ok":
        # a window's view ends back at its window (17.12.2026), another at /kao
        window = session.get("as_back") if scope_kind == "termin" and session.get("as_back") else None
        for key in _ACTING_KEYS:
            session.pop(key, None)
        if path == "/logout":
            await app_(scope, receive, send)
            return
        where = "/" if verdict == "actor" else _safe_next(window or "/kao") + "?error=" + quote(ACTING_EXPIRED)
        await RedirectResponse(where, status_code=303)(scope, receive, send)
        return
    if scope_kind == "termin" and not leaving:
        if _window_route(method, path):
            if _prefetch(request):
                from starlette.responses import Response

                await Response(status_code=503, headers={"Cache-Control": "no-store"})(scope, receive, send)
                return
            for key in _ACTING_KEYS:
                session.pop(key, None)
            await app_(scope, receive, send)
            return
        termin = session.get("as_termin")
        view = await run_in_threadpool(db.window_view, member_id, termin) if isinstance(termin, int) else None
        outside = not _in_termin_view(path, termin, view["training"] if view else None)
    else:
        outside = scope_kind is not None and not leaving and not _in_member_tab(path)
    if outside:
        if _prefetch(request):
            # a page the browser asks for on its own (29.11.2026: Chrome's and
            # Safari's address-bar preloading) ends nothing: staff are still on
            # the member's page, and their next save there must go. 503, no
            # body, not to be kept: the session as it was
            from starlette.responses import Response

            await Response(status_code=503, headers={"Cache-Control": "no-store"})(scope, receive, send)
            return
        # a tab's view, and a request off the member's two areas: the view
        # ends before anything runs, and the request is the staff member's
        # (a window's view, 17.12.2026: its window is its picker)
        window = _safe_next(session["as_back"]) if scope_kind == "termin" and session.get("as_back") else None
        for key in _ACTING_KEYS:
            session.pop(key, None)
        if write and marker:
            await RedirectResponse((window or "/kao") + "?error=" + quote(ACTING_ENDED),
                                   status_code=303)(scope, receive, send)
            return
        if not write and _asks_for_page(request):
            # a training's page off the view (the browser's Back to the name
            # before, a restored page asked again): back to the window, no flash
            if window and _GYM_PAGES.fullmatch(path.rstrip("/")):
                await RedirectResponse(window, status_code=303)(scope, receive, send)
                return
            await RedirectResponse(_with_flash(request, ACTING_LEFT), status_code=303)(scope, receive, send)
            return
        await app_(scope, receive, send)
        return
    session["as_seen"] = int(now)
    if write and not leaving and marker != str(member_id):
        window = _safe_next(session["as_back"]) if scope_kind == "termin" and session.get("as_back") else "/karton"
        await RedirectResponse(window + "?error=" + quote(ACTING_STALE), status_code=303)(scope, receive, send)
        return
    if not write:
        await app_(scope, receive, send)
        return
    status = None

    async def answered(message) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
        await send(message)

    try:
        await app_(scope, receive, answered)
    finally:
        await run_in_threadpool(_record_acting, actor, member, method, path, status)


# ---------- the termin's window and its lock: the guard's part (17.12.2026) ----------
#
# A termin's window (`/admin/session/<id>`: the section "the termin's window
# and its lock" under trainer admin, below) shows a member's training of
# that termin by a third way of acting as him (as_scope "termin"); locked
# for the gym ("Zaključaj za dvoranu", the session's `lock`), the tablet is
# confined by _lock_guard before any route runs. The owner: "I want the
# lock", "everyone can see the progress of everyone else", "the feedback
# note is private and should be input from their own phone".

# the window's own routes: its pages ("Termin", or locked the name picker;
# the day's termini, locked) and its writes (a name, the lock, its PIN)
_WINDOW_PAGES = re.compile(r"/admin/session/[0-9]+|/admin/danas")
_WINDOW_WRITES = re.compile(r"/admin/session/[0-9]+/(clan/[0-9]+|zakljucaj|pin)")
# of them the one write the lock lets run: a name
_WINDOW_NAME = re.compile(r"/admin/session/[0-9]+/clan/[0-9]+")
# a training's page and a termin's way into its training (the browser's Back in the window)
_GYM_PAGES = re.compile(r"/dvoranski/(trening|termin)/[0-9]+")
_TRAINING_PATH = re.compile(r"/dvoranski/trening/([0-9]+)(/.*)?")
# the lock's door: the PIN, which runs with the view as it is (a wrong PIN
# changes nothing on the page it was typed on)
_LOCK_DOOR = "/admin/otkljucaj"
# closed in the lock, whoever's (the brief's 8.): the osvrt, its page and
# its save ("the feedback note is private and should be input from their own
# phone"), the training's deletion, "Isprazni trening" and its date: on a
# shared screen one tap must not take a neighbour's whole training
_LOCK_CLOSED = re.compile(r"/dvoranski/trening/[0-9]+/(osvrt|obrisi|isprazni|datum)")
# the lock in the session: the staff account's id, and the termin the tablet stands on
_LOCK_KEYS = ("lock", "lock_termin")


def _window_route(method: str, path: str) -> bool:
    """A termin's window's own route, the staff account's: GET its page or
    the day's termini (/admin/danas), POST a name, the lock or its PIN."""
    p = path.rstrip("/") or "/"
    if method in ("GET", "HEAD"):
        return bool(_WINDOW_PAGES.fullmatch(p))
    return method == "POST" and bool(_WINDOW_WRITES.fullmatch(p))


def _in_termin_view(path: str, session_id, training_id) -> bool:
    """In a termin's window, whether a request is the member's: his training
    of THAT termin (`training_id`, None while it is not made) and every
    address under it (its writes), the termin's own way into it
    (/dvoranski/termin/<its id>), and /media (an exercise's clip). A path is
    read without its trailing slash."""
    p = path.rstrip("/") or "/"
    if p.startswith("/media/"):
        return True
    if isinstance(session_id, int) and p == f"/dvoranski/termin/{session_id}":
        return True
    m = _TRAINING_PATH.fullmatch(p)
    return m is not None and training_id is not None and int(m.group(1)) == training_id


def _locked(request: Request) -> bool:
    """Whether the tablet's lock holds the session (its `lock`)."""
    return request.session.get("lock") is not None


def _lock_owner(session: dict):
    """The lock's staff account, checked against the accounts now: the
    session's own (_session_user: its password's marker), staff still, and
    the one the lock names; else None."""
    staff = _session_user(session)
    if staff is None or not _can_edit_copy(staff) or session.get("lock") != staff.id:
        return None
    return staff


def _lock_view(member_id, session_id, path: str) -> bool:
    """Whether the lock lets a request of its view run: the view's member a
    member (there, not staff), booked on its termin, the termin today's
    (Zagreb's day) and not removed, and the request his training of it
    (_in_termin_view)."""
    if not isinstance(member_id, int) or not isinstance(session_id, int):
        return False
    member = db.get_user(member_id)
    if member is None or _can_edit_copy(member):
        return False
    view = db.window_view(member_id, session_id)
    if view is None or view["canceled"] or not view["booked"]:
        return False
    if view["starts_at"].astimezone(config.TZ).date() != config.today():
        return False
    return _in_termin_view(path, session_id, view["training"])


def _lock_home(session: dict) -> str:
    """The locked tablet's name picker: the window of the termin it stands
    on (a termin no longer today's, or removed, sends it on to the day's
    termini: session_roster)."""
    termin = session.get("lock_termin")
    return f"/admin/session/{termin}" if isinstance(termin, int) else "/admin/danas"


async def _lock_guard(app_, scope, receive, send, request: Request) -> None:
    """A session the tablet's lock holds, before any route (_acting_guard
    hands it here first). The tablet stands in the gym all day: nothing ends
    the lock but the PIN (POST /admin/otkljucaj) or a logout, never
    idleness. What runs, in this order:

    - POST /logout, always (the session goes whole);
    - the lock's account checked first: gone, no longer staff, its password
      changed, or not the one the lock names: the session is cleared whole,
      and the request goes to "/";
    - a prefetch runs nothing and ends nothing (503, not kept);
    - POST /admin/otkljucaj (the PIN), with the view as it is;
    - the window's pages and a name, the staff account's, the view ended
      first: GET /admin/session/<id> (the name picker; a termin not today's
      or removed sends it on to GET /admin/danas, the day's termini) and
      POST /admin/session/<id>/clan/<member>;
    - while the view holds a member (a name tapped): his training of the
      view's termin, as him, with his own rights (rule 1's window), if he is
      a member booked on it and the termin is today's and not removed:
      GET /dvoranski/termin/<that termin>, GET /dvoranski/trening/<his
      training of it> and its writes, GET /media/…; a write only with his
      marker (the page drawn for him); never …/osvrt (GET or POST),
      …/obrisi, …/isprazni, …/datum (_LOCK_CLOSED). No row of the record:
      the member writes himself;
    - nothing else: a page asked for goes (303) to the name picker, a write
      asked as a page (a form) too with ?odbijeno=1 (its sentence there),
      anything else is a bare 403. Never a staff page, a member's other
      page, the lock's own writes but the PIN (POST …/zakljucaj, …/pin),
      "Izađi" (/kao/izlaz), the login."""
    from starlette.responses import Response

    session, method = request.session, scope["method"]
    path = scope["path"].rstrip("/") or "/"
    write = method not in ("GET", "HEAD", "OPTIONS")
    if path == "/logout":
        await app_(scope, receive, send)
        return
    if await run_in_threadpool(_lock_owner, session) is None:
        session.clear()
        await RedirectResponse("/", status_code=303)(scope, receive, send)
        return
    if _prefetch(request):
        await Response(status_code=503, headers={"Cache-Control": "no-store"})(scope, receive, send)
        return
    if write and path == _LOCK_DOOR:
        await app_(scope, receive, send)
        return
    if _window_route(method, path) and (not write or _WINDOW_NAME.fullmatch(path)):
        for key in _ACTING_KEYS:
            session.pop(key, None)
        await app_(scope, receive, send)
        return
    member_id = session.get("as_user_id")
    if member_id is not None and session.get("as_scope") == "termin" and not _LOCK_CLOSED.fullmatch(path):
        marker = request.query_params.get("kao") or request.headers.get("x-qmt-kao") or ""
        if ((not write or marker == str(member_id))
                and await run_in_threadpool(_lock_view, member_id, session.get("as_termin"), path)):
            await app_(scope, receive, send)
            return
    if _asks_for_page(request):
        home = _lock_home(session)
        await RedirectResponse(home + ("?odbijeno=1" if write else ""), status_code=303)(scope, receive, send)
        return
    await Response(status_code=403, headers={"Cache-Control": "no-store"})(scope, receive, send)


def _kao_members() -> list[dict]:
    """Every member staff may act as (an account that is neither a trainer
    nor the owner), in the alphabet's order (his full name, the email for
    one with none: models.alpha_key), each {"user", "name" (his full name,
    else his email), "plans" (his running plans by their names, PLAN_LABELS
    in PLAN_TYPES' order, joined by " · "; "" for none), "status" (since
    28.11.2026, build 3 of the admin view: models.member_status, his name's
    colour, from the rows the overview read: no query more), "groups"
    (since build 4 of the same day: _member_groups of his running plans,
    the chips', from the same rows: no query more)}: /kao's rows and, since
    26.11.2026 (build 4), the Karton tab's picker, one list (since
    27.11.2026 its search, which opens his karton; since 28.11.2026 the
    admin's Kartoni and Dvoranski treninzi)."""
    today = config.today()
    order = {p: i for i, p in enumerate(PLAN_TYPES)}
    members = []
    for row in db.memberships_overview():
        u = row["user"]
        if _can_edit_copy(u):                        # the owner, listed there when he does not train
            continue
        running = sorted((m.plan for m in row["plans"] if m.is_active(today)), key=lambda p: order.get(p, len(order)))
        members.append({"user": u, "name": u.full_name or u.email,
                        "plans": " · ".join(PLAN_LABELS.get(p, p) for p in running),
                        "status": member_status(row["plans"], today), "groups": _member_groups(running)})
    members.sort(key=lambda m: (alpha_key(m["name"]), m["user"].email))
    return members


# The chips over the staff lists of members (28.11.2026, build 4 of
# roadmap/2026-11-28-admin-view-plan.md), in their order: each its ?grupa=
# value and its word. "svi" is every member; the rest are _member_groups'.
MEMBER_GROUPS = (("svi", "Svi"), ("dvorana", "Dvorana"), ("online", "Online"), ("bez", "Bez članarine"))


def _members_list(request: Request, user, template: str, path: str, start: str = "svi"):
    """A staff list of members (kao.html and the two pages that are it with
    their own words: /kao, /kartoni, /dvoranski/clanovi): every member
    (_kao_members, its one read) and the four chips over the rows
    (MEMBER_GROUPS), one chosen: `?grupa=`, or the page's `start` for none
    or for a value that is none of the four. The chosen group's rows are
    drawn, the rest `hidden` (each row's groups in it for the script); each
    chip says how many members it holds, the whole list's, and is a link to
    its list, the page without the script: `path`, `?grupa=` only when it is
    not `start`, the page's `?q=` kept (the search is the script's, which
    narrows the rows by it at load: the server draws the group alone).
    "prikaži sve" leads to Svi with no `q`."""
    from urllib.parse import quote, urlencode

    members = _kao_members()
    keys = [key for key, _ in MEMBER_GROUPS]
    asked = request.query_params.get("grupa", "")
    group = asked if asked in keys else start
    q = request.query_params.get("q", "").strip()

    def url(key: str, typed: str) -> str:
        query = urlencode([(k, v) for k, v in (("grupa", key if key != start else ""), ("q", typed)) if v],
                          quote_via=quote)
        return path + ("?" + query if query else "")

    counts = {key: sum(1 for m in members if key == "svi" or key in m["groups"]) for key in keys}
    chips = [{"key": key, "word": word, "count": counts[key], "href": url(key, q)} for key, word in MEMBER_GROUPS]
    return templates.TemplateResponse(request, template, _ctx(
        request, user, members=members, group=group, group_start=start, group_chips=chips,
        group_n=counts[group], group_all=url("svi", "")))


@app.get("/kao", response_class=HTMLResponse)
def kao_page(request: Request):
    """"Gledaj kao član" (Admin ▾'s first item): every member (_kao_members)
    with his running plans (none: "bez članarine"), and "Otvori →", POST
    /kao/<id>. A search filters the rows as it is typed (the page's script;
    the whole list without it), and since 28.11.2026 four chips by what a
    member runs now (_members_list), opening on Svi. The owner also gets the
    way to the record (/kao/zapisi)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    return _members_list(request, user, "kao.html", "/kao")


@app.get("/kao/zapisi", response_class=HTMLResponse)
def kao_zapisi(request: Request):
    """"Radnje u ime članova", the record (the owner's alone: "Only a record
    for me"): every entry into a member's account and every write done as
    one, newest first, db.ACTING_LOG_PAGE (100) a page (?str=2, "Novije" /
    "Starije"): when (Zagreb), who, as whom, what (the method and the
    path), the status."""
    user, redirect = _require_owner(request)
    if redirect:
        return redirect
    raw = request.query_params.get("str", "")
    page = int(raw) if re.fullmatch(r"[1-9][0-9]{0,5}", raw) else 1
    rows, older = db.acting_log(page)
    # "Kao koga" in his status's colour now (28.11.2026, build 3 of the admin
    # view), while his account is there (member_id, SET NULL when it goes):
    # the page's members read in one go, their plans in another; "Tko" is
    # always the admin's colour (the template's)
    ids = {r.member_id for r in rows if r.member_id is not None}
    accounts, statuses = db.users_by_id(ids), db.member_statuses(ids)
    whom = {i: _status_of(u, statuses) for i, u in accounts.items()}
    return templates.TemplateResponse(request, "kao_zapisi.html", _ctx(
        request, user, rows=rows, page=page, older=older, tz=config.TZ, whom=whom))


@app.post("/kao/izlaz")
def kao_izlaz(request: Request):
    """"Izađi" (the bar's): the view as a member ends, back where it was
    entered from (as_back; /kao by default). Always passes the guard's
    check of the page's identity, as the logout does."""
    back = request.session.get("as_back")
    for key in _ACTING_KEYS:
        request.session.pop(key, None)
    return RedirectResponse(_safe_next(back) if back else "/kao", status_code=303)


@app.get("/kao/izlaz")
def kao_izlaz_go(request: Request, kamo: str = ""):
    """Every link of the bar over a tab's view (27.11.2026: staff's own bar,
    base.html's bar_href) is this: the view ends (ending one is safe, a GET
    may) and the link goes where it says, `kamo` (a local path,
    _safe_next), no flash for a step this deliberate; with no `kamo`, where
    "Izađi" goes. An exit, as "Izađi" and the logout: the guard lets it
    pass. A GET: no row of the record."""
    back = request.session.get("as_back")
    for key in _ACTING_KEYS:
        request.session.pop(key, None)
    if kamo.strip():
        return RedirectResponse(_safe_next(kamo), status_code=303)
    return RedirectResponse(_safe_next(back) if back else "/kao", status_code=303)


def _enter_member(request: Request, user, member, natrag: str, kamo: str, tab: bool = False):
    """Into `member`'s account as `user` (staff: the route asks
    _require_trainer first), POST /kao/{id}'s way in (the Karton tab's POST
    /kao's too, from build 4 until 27.11.2026, when its field came to open
    his karton instead): into a member's only ("U račun trenera ili vlasnika
    se ne ulazi.", back to /kao). `natrag`, where "Izađi" returns (/kao by
    default), and `kamo`, where to land (his karton by default), each a
    local path (_safe_next). `tab` (27.11.2026, the two searches'): a tab's
    view, the session's as_scope, his Karton and Dvoranski treninzi alone
    (_acting_guard); else the whole app, as_scope gone. The entry is the
    record's first row (the route's own path); the osvrt prompt is not
    armed by it."""
    from urllib.parse import quote

    if _can_edit_copy(member):
        return RedirectResponse("/kao?error=" + quote(ACTING_REFUSED), status_code=303)
    request.session["as_user_id"] = member.id
    request.session["as_seen"] = int(_clock())
    request.session["as_back"] = _safe_next(natrag) if natrag.strip() else "/kao"
    if tab:
        request.session["as_scope"] = "tab"
    else:
        request.session.pop("as_scope", None)
    request.session.pop("fb_prompt", None)
    _record_acting(user, member, "POST", request.url.path, 303)
    return RedirectResponse(_safe_next(kamo) if kamo.strip() else "/karton", status_code=303)


@app.post("/kao/{user_id}")
def kao_enter(request: Request, user_id: int, natrag: str = Form(""), kamo: str = Form("")):
    """Into a member's account from the picker (/kao's "Otvori →"), a
    termin's roster or the trainer's view of a karton: a trainer or the
    owner (a member, a guest never reaches it; while acting this is the
    member's, who is refused too), _enter_member's rules; an account that
    is not there is 404."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    member = db.get_user(user_id)
    if member is None:
        raise HTTPException(status_code=404)
    return _enter_member(request, user, member, natrag, kamo)


@app.get("/tekstovi", response_class=HTMLResponse)
def tekstovi_page(request: Request):
    """Every plain text of the app on one page (25.11.2026, the owner: "If
    there is a place where he is not allowed to change text, lets allow
    it"): Admin ▾ → Tekstovi, the trainer's and the owner's. Page by page in
    the nav's order, each by area (copy.TEXT_PAGES), every plain slot its
    label over its text, which edit mode edits in place (POST /copy/{key},
    as anywhere): the texts only a member or a guest sees among them (the
    calendar's, the player's, the login pages', the dialogs', a confirm's,
    a placeholder's). Its search filters as it is typed (the script; the
    whole list without it)."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    # without the card payments' texts while those are off (copy.text_pages, 30.11.2026)
    pages = copy.text_pages(payments.enabled())
    total = sum(len(keys) for *_, areas in pages for _, keys in areas)
    return templates.TemplateResponse(request, "tekstovi.html", _ctx(request, user, text_pages=pages, total=total))


@app.get("/admin")
def admin_page(request: Request):
    """Termini, the weekly template's page, went on 17.12.2026 (the owner:
    "Can't he edit everything from the raspored tab now? That was the goal,
    to have everything on the raspored tab"): an old link lands where its
    content went, the raspored's edit mode, the group's grid with "Veličina
    grupe". Asked for as a page it takes the view along to the admin's, as
    Termini did (_staff_view), or the raspored would be the member view's."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    _staff_view(request, True, None, False)
    return RedirectResponse("/raspored?uredi=grupni", status_code=303)


@app.post("/admin/grupa")
def set_group_size(request: Request, size: str = Form(""), natrag: str = Form("")):
    """"Veličina grupe": how many every group termin ahead takes, the one
    place that number is kept (db.set_group_size, the owner's "Lets store
    this number at only one place"). Lowered, it takes nobody's booking: the
    flash says how many termini hold more than it. Since 17.12.2026 in the
    raspored's edit mode, the group's grid (on Termini until then), and back
    there (`natrag`, the edit mode it was sent from; else the group's)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    back = _raspored_path(natrag) or "/raspored?uredi=grupni"
    try:
        _, over = db.set_group_size(int(size), user.id)
    except ValueError:                           # no number, or past its bounds
        return _flashed(back, error=f"Veličina grupe je od {GROUP_MIN} do {GROUP_MAX} mjesta.")
    msg = f"Grupni termini sada imaju {int(size)} {plural(int(size), 'mjesto', 'mjesta', 'mjesta')}."
    if over:
        msg += (f" Više od toga već je rezervirano u {over} {plural(over, 'terminu', 'termina', 'termina')}: "
                "nitko ne gubi mjesto, a novih rezervacija tamo nema dok se ne oslobodi.")
    return _flashed(back, ok=msg)


def _raspored_path(natrag: str | None) -> str | None:
    """A way back to the raspored that a form carried (15.12.2026: a
    termin's panel, a day's tools, a weekly slot's form opened from a
    panel): a local /raspored address (_safe_next's rules, no fragment),
    else None (the form's own page)."""
    if natrag and _safe_next(natrag) == natrag and re.fullmatch(r"/raspored(\?[^#]*)?", natrag):
        return natrag
    return None


def _flashed(path: str, ok: str | None = None, error: str | None = None) -> RedirectResponse:
    """A redirect to `path` with its flash (?ok= / ?error=, quoted)."""
    from urllib.parse import quote

    for key, text in (("ok", ok), ("error", error)):
        if text:
            path += ("&" if "?" in path else "?") + f"{key}=" + quote(text)
    return RedirectResponse(path, status_code=303)


def _week_of(value: str) -> date | None:
    """A `week` a form of the raspored's "+ Termin" carried (its Monday, ISO;
    15.12.2026), as the Monday of a date of 2020–2100; else None."""
    picked = _iso_day(value)
    return _monday_of(picked) if picked is not None and WEEKS_FROM <= picked <= WEEKS_UNTIL else None


@app.post("/admin/templates")
def add_template(request: Request, title: str = Form(...), weekday: int = Form(...),
                 time: str = Form(...), duration_min: int = Form(60),
                 capacity: int = Form(1), note: str = Form(""),
                 kind: str = Form("grupni"), week: str = Form(""), natrag: str = Form("")):
    """A new weekly slot. `capacity` is every kind's but a group's, which
    takes the one size (db.own_places). The raspored's dialog posts here
    ("Svaki tjedan"; "+ Termin" since 15.12.2026, "Dodaj custom termin"
    since 17.12.2026), with the week it showed (`week`): back to that week,
    on the slot's day, with a flash; from the edit mode (`natrag`, its
    address) back to the edit mode. Termini's own form, which came back to
    Termini, went with it on 17.12.2026: a form with neither, this week."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    back = _raspored_path(natrag)
    monday = _week_of(week) or _monday_of(config.today())
    try:
        start_min = _parse_slot(weekday, time)        # edit_template's check, one rule (29.11.2026)
        if kind not in SESSION_KINDS:
            raise ValueError
    except ValueError:
        return _flashed(back or f"/raspored?week={monday.isoformat()}", error="Neispravan dan ili vrijeme.")
    db.add_template(title.strip(), weekday, start_min,
                    max(15, min(240, duration_min)), max(1, min(40, capacity)),
                    note.strip() or None, kind)
    return _flashed(back or f"/raspored?week={monday.isoformat()}&day={(monday + timedelta(days=weekday)).isoformat()}",
                    ok="Termin je dodan u tjedni raspored: ponavlja se svaki tjedan.")


def _parse_slot(weekday: int, time: str):
    h, m = map(int, time.split(":"))
    if not (0 <= weekday <= 6 and 0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError
    return h * 60 + m


@app.get("/admin/templates/{template_id}", response_class=HTMLResponse)
def edit_template_page(request: Request, template_id: int, natrag: str | None = None):
    """A weekly slot's form: a termin's panel opens it ("Uredi za svaki
    tjedan", 15.12.2026) with the raspored's week to come back to, and
    since 17.12.2026 the edit mode's list of the slots that are no cell,
    with the edit mode (`natrag`, _raspored_path), which its two forms
    carry; with none, back to /raspored (Termini until that day)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    t = db.get_template(template_id)
    if t is None:
        raise HTTPException(status_code=404)
    end = (t.start_min + t.duration_min) % (24 * 60)
    return templates.TemplateResponse(request, "template_edit.html", _ctx(
        request, user, t=t, weekdays=WEEKDAYS,
        kinds=SESSION_KINDS, kind_labels=PLAN_LABELS, group_size=db.group_size(),
        time_value=f"{t.start_min // 60:02d}:{t.start_min % 60:02d}", end=f"{end // 60:02d}:{end % 60:02d}",
        natrag=_raspored_path(natrag) or "/raspored",
    ))


@app.post("/admin/templates/{template_id}/edit")
def edit_template(request: Request, template_id: int, title: str = Form(...),
                  weekday: int = Form(...), time: str = Form(...),
                  duration_min: int = Form(60), capacity: int = Form(1),
                  note: str = Form(""), kind: str = Form("grupni"), natrag: str = Form("")):
    """An edited weekly slot (db.update_template); back to the raspored it
    was opened from (`natrag`, since 15.12.2026), else /raspored (Termini
    until 17.12.2026)."""
    from urllib.parse import quote

    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    back = _raspored_path(natrag)
    try:
        start_min = _parse_slot(weekday, time)
        if kind not in SESSION_KINDS:
            raise ValueError
    except ValueError:
        return _flashed(f"/admin/templates/{template_id}" + (f"?natrag={quote(back)}" if back else ""),
                        error="Neispravan dan ili vrijeme.")
    db.update_template(template_id, title.strip(), weekday, start_min,
                       max(15, min(240, duration_min)), max(1, min(40, capacity)),
                       note.strip() or None, kind)
    return _flashed(back or "/raspored", ok="Promjena je spremljena u tjednom rasporedu. Budući termini bez "
                                            "rezervacija su preračunati; rezervirani ostaju kakvi jesu.")


@app.post("/admin/templates/{template_id}/delete")
def delete_template(request: Request, template_id: int, natrag: str = Form("")):
    """"Ukloni za svaki tjedan" ("Obriši stavku" until 17.12.2026): a
    weekly slot out of the timetable (db.delete_template); back as its
    edit."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    db.delete_template(template_id)
    return _flashed(_raspored_path(natrag) or "/raspored",
                    ok="Termin je uklonjen iz tjednog rasporeda. Budući termini bez rezervacija su uklonjeni; "
                       "rezervirani ostaju na svojim datumima.")


# ---------- the weekly timetable's grid (17.12.2026; db.set_weekly_hours) ----------

# a mark of the grid as its form sends it: "<weekday>-<hour>" (a weekend's
# parses, db.set_weekly_hours refuses it with its sentence)
_GRID_MARK = re.compile(r"([0-6])-(1?[0-9]|2[0-3])")


@app.post("/raspored/predlozak")
def save_weekly_hours(request: Request, kind: str = Form(""), otvori: list[str] = Form([]),
                      zatvori: list[str] = Form([]), natrag: str = Form("")):
    """"Spremi promjene" of the edit mode (17.12.2026): the kind, its marks
    (`otvori`, `zatvori`: the cells staff tapped, never the whole grid) and
    the way back (`natrag`, the edit mode it was drawn on; else that kind's).
    db.set_weekly_hours writes them in one transaction; the flash counts
    the cells opened and closed and says how many booked termini of the
    closed hours stay. A refusal (a weekend's mark, a cell that is none)
    writes nothing and says why. One log line, counts and ids alone."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    back = _raspored_path(natrag) or f"/raspored?uredi={kind if kind in SESSION_KINDS else 'grupni'}"
    marks = [[_GRID_MARK.fullmatch(v) for v in values] for values in (otvori, zatvori)]
    if not all(m for found in marks for m in found):
        return _flashed(back, error=db.CELL_REFUSAL)
    opening, closing = ({(int(m[1]), int(m[2])) for m in found} for found in marks)
    try:
        done = db.set_weekly_hours(kind, opening, closing)
    except ValueError as e:
        return _flashed(back, error=str(e))
    print(f"[raspored] weekly {kind} by {user.id}: opened {done.opened}, closed {done.closed}, kept {done.kept}")
    parts = [f"{word} {n}" for word, n in (("otvoreno", done.opened), ("zatvoreno", done.closed)) if n]
    said = ("Tjedni raspored je promijenjen: " + ", ".join(parts) + "." if parts
            else "Ništa nije promijenjeno: tjedni raspored je već takav.")
    if done.kept:
        said += f" Rezervirani termini zatvorenih sati ostaju u rasporedu: {done.kept}."
    return _flashed(back, ok=said)


@app.get("/admin/session/{session_id}", response_class=HTMLResponse)
def session_roster(request: Request, session_id: int):
    """A termin's window (17.12.2026; its page since 26.11.2026, and from
    15.12.2026 until then also its panel on the raspored, ?okvir=1, which
    went with the panel): its head and the names strip (_window), then
    "Termin", what the panel was: "Dodaj člana", who is on it with "Kao član
    →" (into his whole app, "Izađi" back here), a late arrival's "Ukloni",
    removing the termin for its date or bringing it back, its weekly slot's
    form. Every form of it comes back here. A tap on a name opens that
    member's training of the termin in the window (POST …/clan/<id>).
    Locked for the gym (the session's `lock`): the name picker of a termin
    of today that is not removed (the tablet then stands on it: its
    `lock_termin`); any other termin, or none, sends the tablet on to the
    day's termini (GET /admin/danas)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    with db.session_scope() as s:
        sess = s.get(db.TrainingSession, session_id)
        # the weekly slot it comes from ("Uredi za svaki tjedan", 15.12.2026), None for a one-off or a slot gone
        slot = s.get(db.SessionTemplate, sess.template_id) if sess is not None and sess.template_id else None
    locked = _locked(request)
    if locked and (sess is None or not _lock_today(sess)):
        return RedirectResponse("/admin/danas", status_code=303)
    if sess is None:
        raise HTTPException(status_code=404)
    people = db.roster(session_id)
    if locked:
        request.session["lock_termin"] = sess.id
        return templates.TemplateResponse(request, "roster.html", _ctx(
            request, user, tablet=_window(request, sess, people, own=True), picker=True))
    now = datetime.now(config.TZ)
    statuses = db.member_statuses(p.id for p in people if not _can_edit_copy(p))
    # "Dodaj člana" (10.12.2026, db.add_late): on a termin that has begun,
    # LATE_DAYS back at most, not cancelled; since 15.12.2026 on one still
    # ahead too (db.add_ahead, book()'s rules), never a removed one; offered
    # every member who is not on the roster (_kao_members: its one read)
    ahead = sess.starts_at > now
    can_add = not sess.canceled and (ahead or db.late_refusal(sess, now) is None)
    on_roster = {p.id for p in people}
    local = sess.starts_at.astimezone(config.TZ)
    week = f"/raspored?week={_monday_of(local.date()).isoformat()}&day={local.date().isoformat()}"
    page = {
        "sess": sess, "places": db.places(sess, db.group_size()), "local_time": local,
        "end_time": local + timedelta(minutes=sess.duration_min),
        "people": people,
        # "Kao član →" on a member's row (26.11.2026), never on staff's
        "staff_ids": {p.id for p in people if _can_edit_copy(p)},
        # each name's colour (28.11.2026, build 3 of the admin view): the
        # booked members' statuses in one read, a staff member's the admin's
        "status_of": {p.id: _status_of(p, statuses) for p in people},
        # the rows staff added (10.12.2026): marked, each its "Ukloni"
        "added": db.added_late(session_id),
        "can_add": can_add, "ahead": ahead,
        "candidates": [m for m in _kao_members() if m["user"].id not in on_roster] if can_add else [],
        "kind_label": PLAN_LABELS.get(sess.kind, sess.kind), "slot": slot,
        # a termin of the weekly timetable keeps no note of its own: its slot's
        "note": sess.note or (slot.note if slot else None),
        # where its slot's form comes back to ("Uredi za svaki tjedan"):
        # the raspored's week of the termin, on its day ("← Raspored" too)
        "week_back": week,
    }
    return templates.TemplateResponse(request, "roster.html", _ctx(
        request, user, tablet=_window(request, sess, people, own=True, staff=user, statuses=statuses,
                                      note=page["note"]), **page))


def _termin_back(session_id: int, ok: str | None = None, error: str | None = None) -> RedirectResponse:
    """Where a form of a termin's window comes back to: the window (since
    17.12.2026 always; from 15.12.2026 until then the raspored's week with
    the termin's panel open again, `natrag`, when the panel sent it)."""
    return _flashed(f"/admin/session/{session_id}", ok=ok, error=error)


def _told(n: int) -> str:
    """How many members a removal tells, as a flash says it: "3 člana
    dobivaju obavijest i email."."""
    return f"{n} {plural(n, 'član dobiva', 'člana dobivaju', 'članova dobiva')} obavijest i email."


@app.post("/admin/session/{session_id}/cancel")
def cancel_session(request: Request, session_id: int, background: BackgroundTasks, undo: str = Form("")):
    """The trainer cancels a termin (or restores it, `undo`); since
    15.12.2026 in the admin's words "Ukloni samo ovaj termin" / "Vrati
    termin" (the owner: "an option to remove certain training slots only for
    that particular week"; db.set_session_canceled). Since 8.12.2026 the
    Google calendar of every member with a working connection who has it
    booked is synced after the response (gcal_sync.soon_holders: the event
    goes, or comes back). Since 15.12.2026 the members who hold it are told,
    after the response, a notification and an email each
    (reminders.tell_changed; the owner: "Yes, notification"), the same when
    it comes back; nobody for one that has begun. One log line, ids alone.
    Back to the termin's window with a flash (to the raspored's panel, when
    it sent it, from 15.12.2026 until 17.12.2026)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    removed = undo != "1"
    res = db.set_session_canceled(session_id, removed)
    background.add_task(gcal_sync.soon_holders, session_id)
    if not res.changed:
        return _termin_back(session_id, ok="Termin je već uklonjen." if removed else "Termin je već vraćen.")
    print(f"[raspored] termin {session_id} {'removed' if removed else 'restored'} by {user.id}; "
          f"members told: {sorted(res.told) or 'none'}")
    if res.told:
        background.add_task(reminders.tell_changed, res.told, removed, f"termin-{session_id}")
    said = "Termin je uklonjen." if removed else "Termin je vraćen."
    return _termin_back(session_id, ok=said + (" " + _told(len(res.told)) if res.told else ""))


@app.post("/admin/session/{session_id}/dodaj")
def roster_add(request: Request, session_id: int, background: BackgroundTasks, user_id: int = Form(...)):
    """"Dodaj člana" (10.12.2026; the trainer, through the owner: "Dodati
    mogucnost da ja mogu prijaviti osobu koja je dosla naknadno u termin.
    Samo admin."): staff add a member to a termin that has begun
    (db.add_late: its rules and their sentences), back to the roster saying
    how it went. Staff alone, never while acting as a member (the request is
    then the member's: _require_trainer refuses it). Nobody is told; his
    Google calendar follows after the response (gcal_sync.soon_termin). A
    termin that is not there: 404. One log line, ids alone.

    Since 15.12.2026 (the owner: "Dodaj člana" may work for a termin still
    ahead too) one still ahead: booked by every rule of book() (db.add_ahead,
    its refusals in staff's words where there are some), his Google calendar
    synced as after any booking (gcal_sync.soon), and he is told: a
    notification, "Novi termin u tvom rasporedu" (reminders.tell_added).
    Which of the two is the termin's start as read here; the add takes the
    termin's lock either way. Back to the termin's window.

    Since 16.12.2026 a refusal that names the way out through uplate or
    Članarine reads to a Trener "javi adminu da …" (db._late_words: he has
    neither page; the owner: "Yes, reword it")."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    with db.session_scope() as s:
        sess = s.get(db.TrainingSession, session_id)
    if sess is None:
        raise HTTPException(status_code=404)
    ahead = sess.starts_at > datetime.now(config.TZ)
    try:
        admin = _is_admin(user)          # a Trener's refusal sends him to an admin, not to Članarine
        member = (db.add_ahead(user_id, session_id, admin=admin) if ahead
                  else db.add_late(user.id, user_id, session_id, admin=admin))
    except LookupError:
        raise HTTPException(status_code=404)
    except db.BookingError as e:
        return _termin_back(session_id, error=str(e))
    print(f"[roster] member {user_id} added to termin {session_id} by {user.id}")
    if ahead:
        background.add_task(gcal_sync.soon, [user_id])
        background.add_task(reminders.tell_added, user_id, session_id, sess.title, sess.starts_at)
    else:
        background.add_task(gcal_sync.soon_termin, user_id, session_id)
    return _termin_back(session_id, ok=f"Dodano u termin: {member.full_name or member.email}.")


@app.post("/admin/session/{session_id}/ukloni")
def roster_remove(request: Request, session_id: int, background: BackgroundTasks, user_id: int = Form(...)):
    """"Ukloni" on a row staff added (10.12.2026, db.remove_late): the
    booking goes, his paket's place or his bought termin his again; a
    booking he made himself is never removed here. Back to the roster
    saying how it went; his Google calendar follows after the response.
    Staff alone, as "Dodaj člana". One log line, ids alone. Back to the
    termin's window (from 15.12.2026 until 17.12.2026 to the raspored's
    panel when sent from it)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    try:
        member = db.remove_late(user_id, session_id)
    except db.BookingError as e:
        return _termin_back(session_id, error=str(e))
    print(f"[roster] member {user_id} removed from termin {session_id} by {user.id}")
    background.add_task(gcal_sync.soon_termin, user_id, session_id)
    name = (member.full_name or member.email) if member is not None else ""
    return _termin_back(session_id, ok=f"Uklonjeno iz termina: {name}.")


# ---------- the termin's window and its lock (17.12.2026) ----------
#
# The owner: "we built a feature where Amir can choose a particular
# timeslot and see who booked the training on that time slot. What we need
# to implement is a window which opens when he clicks on a particular
# training slot … the goal is for him to setup a tablet in the middle of the
# gym and then people can use the tablet instead of their phones to track
# their trainings … On one swipe to the left or right or by selecting their
# names they go to their own training … We would replace the current popup
# we currently have with that." To three questions: "I want the lock",
# "everyone can see the progress of everyone else", "the feedback note is
# private and should be input from their own phone".
#
# The window is the termin's page, /admin/session/<id> (session_roster): its
# head and its names strip, "Termin" (what the panel was), and a name: that
# member's training of the termin drawn in the window (POST …/clan/<id>,
# window_enter), a third way of acting as a member, `as_scope` "termin"
# (the guard: _acting_guard, _in_termin_view). Locked for the gym
# ("Zaključaj za dvoranu", today's termin alone): the session's `lock` (the
# staff account's id) and `lock_termin` (the termin the tablet stands on);
# _lock_guard confines it; the PIN (users.tablet_pin, bcrypt; auth's
# throttle) or a logout end it. docs/staff.md, docs/gym-training.md.

# the lock's words (staff's own chrome, fixed: the brief's 14.)
LOCK_TODAY = "Za dvoranu se zaključava termin današnjeg dana koji nije uklonjen."
PIN_SHAPE = "PIN ima točno 4 znamenke."
PIN_TWICE = "PIN-ovi se ne podudaraju — upiši isti PIN dvaput."
PIN_CHANGED = "PIN je promijenjen."
PIN_OUT = "Previše pogrešnih PIN-ova: tablet je odjavljen. Prijavi se ponovno."
UNLOCKED = "Tablet je otključan."


def _lock_today(sess) -> bool:
    """Whether a termin may be the lock's (7.): today's, Zagreb's day, and
    not removed."""
    return not sess.canceled and sess.starts_at.astimezone(config.TZ).date() == config.today()


def _initial(last: str) -> str:
    """A last name's initial as Croatian writes it: Lj, Nj and Dž are one
    letter ("Ljubić" → "Lj"), any other its first."""
    two = last[:2]
    if two.casefold() in ("lj", "nj", "dž"):
        return two[0].upper() + two[1].lower()
    return last[:1].upper()


def _plain_names(people) -> dict[int, str]:
    """The names a locked tablet shows (10.), by account: the first name and
    the last name's initial, "Ana K."; two alike (folded) get the whole last
    name. Never an email, never a status."""
    def short(p) -> str:
        first, last = (p.name or "").strip(), (p.last_name or "").strip()
        if not last:
            return first or "—"
        return f"{first} {_initial(last)}." if first else last

    shorts = {p.id: short(p) for p in people}
    seen: dict[str, int] = {}
    for text in shorts.values():
        seen[fold(text)] = seen.get(fold(text), 0) + 1
    return {p.id: (p.full_name or shorts[p.id]) if seen[fold(shorts[p.id])] > 1 else shorts[p.id] for p in people}


def _chip_mark(t: dict | None) -> str:
    """How a training stands on its name's chip (12.): nothing while no set
    is saved in it, "✓" when every block is done, else "2/6", its blocks done
    of all (the overview's dock's count)."""
    if t is None or not t["ticked"] or not t["blocks"]:
        return ""
    return "✓" if t["done"] == t["blocks"] else f"{t['done']}/{t['blocks']}"


def _window(request: Request, sess, people=None, current=None, own: bool = False, staff=None,
            statuses: dict | None = None, note: str | None = None) -> dict:
    """A termin's window, as _tablet.html draws its head: the day, the time
    and the title; unlocked "← Raspored" (its week, on its day), the facts
    and the note the panel had, and on its own page the lock (offered on a
    termin of today that is not removed) or why not; the names strip, first
    "Termin" (unlocked), then a chip for every member booked on it in the
    alphabet's order of their names (folded, as qmtFold folds them), the one
    on screen marked; each its mark (_chip_mark) and its training's id (the
    pause the tablet keeps for it); the neighbours a swipe leads to ("prev",
    "next"; unlocked the first name's prev is "Termin"); the name of whose
    training is on screen. Unlocked the names are staff's, whole and in
    their status's colour; locked plain (_plain_names). `own`: the window's
    own page, its title the page's h1 (a training has its own)."""
    locked = _locked(request)
    people = db.roster(sess.id) if people is None else people
    members = sorted((p for p in people if not _can_edit_copy(p)),
                     key=lambda p: (fold(p.full_name or p.email), p.id))
    if not locked and statuses is None:
        statuses = db.member_statuses(p.id for p in members)
    names = _plain_names(members) if locked else {p.id: p.full_name or p.email for p in members}
    trainings = db.termin_trainings(sess.id)
    local = sess.starts_at.astimezone(config.TZ)
    end = local + timedelta(minutes=sess.duration_min)
    places = db.places(sess, db.group_size())
    chips = [{"uid": p.id, "name": names[p.id], "status": None if locked else _status_of(p, statuses or {}),
              "mark": _chip_mark(trainings.get(p.id)), "training": (trainings.get(p.id) or {}).get("id"),
              "current": current is not None and p.id == current.id, "swipe": None} for p in members]
    # the swipe's order (5.): "Termin" (None) first, unlocked; then the names.
    # A swipe is a member's training's (`current`): its neighbours; at either
    # end none (`edge`)
    order = ([None] if not locked else []) + [c["uid"] for c in chips]
    here, edge = (current.id if current is not None else None), object()
    prev = nxt = edge
    if here is not None and here in order:
        k = order.index(here)
        prev = order[k - 1] if k > 0 else edge
        nxt = order[k + 1] if k + 1 < len(order) else edge
    for c in chips:
        c["swipe"] = "prev" if c["uid"] == prev else "next" if c["uid"] == nxt else None
    return {"sess": sess, "local": local, "end": end, "day": f"{WEEKDAYS[local.weekday()]} {local:%-d.%-m.%Y.}",
            "places": places, "facts": f"{PLAN_LABELS.get(sess.kind, sess.kind)} · {sess.duration_min} min · "
                                       f"{len(people)}/{places} mjesta",
            "note": note, "chips": chips, "termin_on": current is None and not locked,
            "termin_swipe": "prev" if prev is None else None,
            "current": next((c for c in chips if c["current"]), None),
            "locked": locked, "own": own, "today": _lock_today(sess),
            # the lock's dialog asks a PIN twice the first time (6.): the
            # staff account's own, on the window's own page
            "pin_set": bool(staff is not None and staff.tablet_pin),
            "back": f"/raspored?week={_monday_of(local.date()).isoformat()}&day={local.date().isoformat()}"}


def _window_of(request: Request, acting) -> dict | None:
    """The window a member's page is drawn in while its view is a termin's
    window's (as_scope "termin", _ctx): its termin's (as_termin), the
    member's chip marked and his name large above his training. None for
    a termin that is gone."""
    termin = request.session.get("as_termin")
    if not isinstance(termin, int):
        return None
    with db.session_scope() as s:
        sess = s.get(db.TrainingSession, termin)
    return _window(request, sess, current=acting[1]) if sess is not None else None


@app.post("/admin/session/{session_id}/clan/{user_id}")
def window_enter(request: Request, session_id: int, user_id: int):
    """A name in a termin's window (4.): that member's training of this
    termin, in the window. The training is made the first time as
    /dvoranski/termin/<id> makes it (db.gym_training_for: his booking, the
    termin not removed; unlocked staff's rights, at any time; locked the
    member's own, rule 1's window); then the session's view is the window's
    (as_scope "termin", as_termin the termin, as_back the window) and the
    page his training's. A refusal: the window with its sentence. Staff
    alone (the guard ends any view before: a window's own route); locked, a
    termin of today that is not removed (else the day's termini). Unlocked
    the entry is a row of the record, as any entry; locked none (there the
    member writes himself). A member no longer on the termin: the window."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    locked = _locked(request)
    with db.session_scope() as s:
        sess = s.get(db.TrainingSession, session_id)
    if locked and (sess is None or not _lock_today(sess)):
        return RedirectResponse("/admin/danas", status_code=303)
    if sess is None:
        raise HTTPException(status_code=404)
    member = db.get_user(user_id)
    if member is None or _can_edit_copy(member) or user_id not in {p.id for p in db.roster(session_id)}:
        return _termin_back(session_id)
    try:
        training_id = db.gym_training_for(user_id, session_id, staff=not locked)
    except db.BookingError as e:
        return _termin_back(session_id, error=str(e))
    request.session["as_user_id"] = member.id
    request.session["as_seen"] = int(_clock())
    request.session["as_back"] = f"/admin/session/{session_id}"
    request.session["as_scope"] = "termin"
    request.session["as_termin"] = session_id
    request.session.pop("fb_prompt", None)
    if not locked:
        _record_acting(user, member, "POST", request.url.path, 303)
    return RedirectResponse(f"/dvoranski/trening/{training_id}", status_code=303)


def _pin_pair(pin: str, pin2: str) -> str | None:
    """A new PIN typed twice: the refusal's sentence, or None for a PIN of
    its shape typed alike."""
    if not auth.pin_ok(pin):
        return PIN_SHAPE
    if pin != pin2:
        return PIN_TWICE
    return None


@app.post("/admin/session/{session_id}/zakljucaj")
def tablet_lock(request: Request, session_id: int, pin: str = Form(""), pin2: str = Form("")):
    """"Zaključaj za dvoranu" (6., 7.): a termin of today that is not
    removed, its window locked for the gym. The first lock of an account
    sets its PIN, typed twice (4 digits, kept as a password is); a later
    one asks nothing. The lock lives in the session (`lock`, the staff
    account's id; `lock_termin`, the termin the tablet stands on), signed as
    the session is, nothing of the PIN in it; any view ends. One row of the
    record (who, when); then the name picker. A refusal: back to the
    window, the lock's dialog open with its sentence. Staff alone; the lock
    refuses it while it holds (_lock_guard)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote

    with db.session_scope() as s:
        sess = s.get(db.TrainingSession, session_id)
    if sess is None:
        raise HTTPException(status_code=404)
    if not _lock_today(sess):
        return _termin_back(session_id, error=LOCK_TODAY)
    if not user.tablet_pin:
        wrong = _pin_pair(pin.strip(), pin2.strip())
        if wrong:
            return RedirectResponse(f"/admin/session/{session_id}?zakljucaj=1&error={quote(wrong)}", status_code=303)
        db.set_tablet_pin(user.id, auth.hash_password(pin.strip()))
    for key in _ACTING_KEYS:
        request.session.pop(key, None)
    request.session["lock"] = user.id
    request.session["lock_termin"] = session_id
    _record_acting(user, None, "POST", request.url.path, 303)
    print(f"[tablet] termin {session_id} locked by {user.id}")
    return RedirectResponse(f"/admin/session/{session_id}", status_code=303)


@app.post("/admin/session/{session_id}/pin")
def tablet_pin(request: Request, session_id: int, pin: str = Form(""), pin2: str = Form("")):
    """"Promijeni PIN" in the lock's dialog (6.): a new one typed twice, no
    old one asked (whoever is there is in the account already). Back to the
    window, its flash; a refusal with the dialog open. Staff alone; the lock
    refuses it while it holds."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote

    wrong = _pin_pair(pin.strip(), pin2.strip())
    if wrong:
        return RedirectResponse(f"/admin/session/{session_id}?zakljucaj=1&promijeni=1&error={quote(wrong)}",
                                status_code=303)
    db.set_tablet_pin(user.id, auth.hash_password(pin.strip()))
    print(f"[tablet] PIN changed by {user.id}")
    return _termin_back(session_id, ok=PIN_CHANGED)


@app.post("/admin/otkljucaj")
def tablet_unlock(request: Request, pin: str = Form(""), natrag: str = Form("")):
    """"Otključaj" (11.): the lock's own account's PIN ends the lock and any
    view, a row of the record (who, when), and the tablet lands on the
    window of the termin it stood on, "Termin", as the staff account (the
    raspored for one that is gone). A try is counted before it is checked
    (auth.pin_try: five wrong ones in a row and every try is refused for a
    minute, the right one too); a wrong one, or one refused so, changes
    nothing, back where it was typed (`natrag`, a page of this site) with
    the dialog open and why. It runs with the view as it is (_lock_guard:
    a wrong PIN on a member's training leaves him there), so it asks the
    session's own account itself, not current_user; outside the lock it
    has nothing to open: the front page."""
    staff = _session_user(request.session)
    if staff is None or not _can_edit_copy(staff) or request.session.get("lock") != staff.id:
        return RedirectResponse("/", status_code=303)
    back = _safe_next(natrag.split("?")[0]) if natrag.strip() else _lock_home(request.session)
    attempt = auth.pin_try(staff.id)
    if attempt is None:
        return RedirectResponse(f"{back}?otkljucaj=1&pin=cekaj", status_code=303)
    if not auth.pin_ok(pin.strip()) or not auth.verify_password(pin.strip(), staff.tablet_pin):
        if auth.pin_wrong(staff.id):
            # the account's PIN_OUT-th wrong PIN in a row (Fable's review,
            # 17.12.2026): the session ends whole, as a logout ends it, and
            # the login page says why. Ten guesses a login, never ten thousand
            request.session.clear()
            print(f"[tablet] {auth.PIN_OUT} wrong PINs in a row for {staff.id}: the session ended")
            return _flashed("/login", error=PIN_OUT)
        return RedirectResponse(f"{back}?otkljucaj=1&pin=pogresan", status_code=303)
    auth.pin_right(staff.id)
    termin = request.session.get("lock_termin")
    for key in _ACTING_KEYS + _LOCK_KEYS:
        request.session.pop(key, None)
    _record_acting(staff, None, "POST", request.url.path, 303)
    print(f"[tablet] unlocked by {staff.id}")
    return _flashed(f"/admin/session/{termin}" if isinstance(termin, int) else "/raspored", ok=UNLOCKED)


@app.get("/admin/danas", response_class=HTMLResponse)
def tablet_today(request: Request):
    """"Termini danas" (9.), the locked tablet's: the day's termini that are
    not removed (today's week made first, as a week's view makes it), each
    its time, its title and how many are on it, a tap moving the tablet to
    that termin's name picker; the one it stands on marked. Unlocked there
    is nothing of the lock's to show: the raspored's week. Staff alone."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    if not _locked(request):
        return RedirectResponse("/raspored", status_code=303)
    today = config.today()
    db.materialize_week(_monday_of(today))
    start, end = db.day_bounds(today)
    rows = [r for r in db.sessions_between(start, end) if not r["session"].canceled]
    termini = [{"id": r["session"].id, "title": r["session"].title, "booked": r["booked"], "places": r["places"],
                "time": f"{r['session'].starts_at.astimezone(config.TZ):%H:%M}",
                "end": f"{r['session'].starts_at.astimezone(config.TZ) + timedelta(minutes=r['session'].duration_min):%H:%M}",
                "here": r["session"].id == request.session.get("lock_termin")} for r in rows]
    return templates.TemplateResponse(request, "roster.html", _ctx(
        request, user, danas=termini,
        tablet={"danas": True, "locked": True, "day": f"{WEEKDAYS[today.weekday()]} {today:%-d.%-m.%Y.}"}))


def _day_change(request: Request, day: str, background: BackgroundTasks, natrag: str, removed: bool):
    """"Zatvori cijeli dan" (`removed`) and "Otvori dan" (15.12.2026, the
    owner's yes to "Zatvori cijeli dan" for holidays; db.set_day_removed):
    every termin of the day that has not begun removed by the rule of one
    (a day past the booking window made for it first, so it stays closed),
    or every removed one of it brought back. Each member who holds one is
    told once, a notification and an email listing his termini of that day
    (reminders.tell_changed), after the response, and his Google calendar
    follows. Staff alone; a day that is no date of 2020–2100: 404. One log
    line, ids alone. Back to the raspored it was sent from (`natrag`), else
    that day's week."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    picked = _iso_day(day)
    if picked is None or not WEEKS_FROM <= picked <= WEEKS_UNTIL:
        raise HTTPException(status_code=404)
    back = _raspored_path(natrag) or f"/raspored?week={_monday_of(picked).isoformat()}&day={picked.isoformat()}"
    res = db.set_day_removed(picked, removed)
    if not res.changed:
        return _flashed(back, ok=("Nijedan termin tog dana nije ostao za uklanjanje." if removed
                                  else "Nijedan uklonjeni termin tog dana nije ostao za vraćanje."))
    print(f"[raspored] day {picked.isoformat()} {'closed' if removed else 'opened'} by {user.id}: "
          f"termini {res.changed}; members told: {sorted(res.told) or 'none'}")
    for sid in res.changed:
        background.add_task(gcal_sync.soon_holders, sid)
    if res.told:
        background.add_task(reminders.tell_changed, res.told, removed, f"dan-{picked.isoformat()}")
    n = len(res.changed)
    said = (f"Dan je zatvoren: {n} {plural(n, 'termin je uklonjen', 'termina su uklonjena', 'termina je uklonjeno')}."
            if removed else
            f"Dan je otvoren: {n} {plural(n, 'termin je vraćen', 'termina su vraćena', 'termina je vraćeno')}.")
    return _flashed(back, ok=said + (" " + _told(len(res.told)) if res.told else ""))


@app.post("/admin/dan/{day}/zatvori")
def close_day(request: Request, day: str, background: BackgroundTasks, natrag: str = Form("")):
    """"Zatvori cijeli dan" (_day_change)."""
    return _day_change(request, day, background, natrag, removed=True)


@app.post("/admin/dan/{day}/otvori")
def open_day(request: Request, day: str, background: BackgroundTasks, natrag: str = Form("")):
    """"Otvori dan" (_day_change)."""
    return _day_change(request, day, background, natrag, removed=False)


@app.post("/admin/oneoff")
def add_oneoff(request: Request, title: str = Form(...), day: str = Form(...),
               time: str = Form(...), duration_min: int = Form(60),
               capacity: int = Form(1), note: str = Form(""),
               kind: str = Form("grupni"), week: str = Form(""), natrag: str = Form("")):
    """One-off session outside the weekly timetable (extra 1:1, workshop...).
    `capacity` is every kind's but a group's (db.own_places). Back to the
    week of its date; since 15.12.2026 on its day, with a flash, and a
    refusal from the raspored's dialog ("Samo ovaj datum") back to the week
    it showed (`week`; none, this week: Termini until 17.12.2026). Since
    17.12.2026 the dialog in the edit mode sends its address (`natrag`):
    back there, the termin made or refused."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    back = _raspored_path(natrag)
    monday = _week_of(week) or _monday_of(config.today())
    try:
        d = date.fromisoformat(day)
        h, m = map(int, time.split(":"))
        starts = datetime(d.year, d.month, d.day, h, m, tzinfo=config.TZ)
        assert starts > datetime.now(config.TZ) and kind in SESSION_KINDS
    except (ValueError, AssertionError):
        return _flashed(back or f"/raspored?week={monday.isoformat()}", error="Neispravan datum ili vrijeme.")
    db.add_oneoff_session(title.strip(), starts, max(15, min(240, duration_min)),
                          max(1, min(40, capacity)), note.strip() or None, kind)
    return _flashed(back or f"/raspored?week={(d - timedelta(days=d.weekday())).isoformat()}&day={d.isoformat()}",
                    ok="Termin je dodan.")


# ---------- profil (basic info, prompted after signup) ----------

# the longest name, last name and phone the profile takes: the columns'
# (users.name / last_name String(120), phone String(40))
PROFILE_NAME_MAX, PROFILE_PHONE_MAX = 120, 40


@app.get("/profil", response_class=HTMLResponse)
def profil_page(request: Request):
    user = current_user(request)
    if user is None:
        from urllib.parse import quote
        return RedirectResponse(f"/login?next={quote('/profil')}", status_code=303)
    # the person's own data only: plans, uplate and računi are /moja-clanarina's
    # (tz: the Račun card's registration date, in the studio's time zone;
    # sexes: "Spol"'s options after its none, 27.11.2026; the fields'
    # maxlength the columns', 29.11.2026)
    # notifications (30.11.2026): the account's own, so none while staff act
    # as a member: the key the browser subscribes with, None for no card
    # (5.12.2026: while staff act as him, the card as a preview, its button
    # disabled, the owner: "I dont see the "ukljuci obavijesti" option").
    # A staff account's own profile has the card too since 16.12.2026 (the
    # owner: "Why dont I see the ukljuci obavijesti when I login as an admin
    # on the my profil? It should be the same for me and for the users"): it
    # was on Poruke → Postavke alone since 5.12., and still is there; the
    # same routes and script, the card's lead staff's (push_staff: what a
    # staff device is told is a member's message, not a member's reminders)
    key = db.push_keys().public if not _actor(request) else None
    return templates.TemplateResponse(request, "profil.html", _ctx(
        request, user, first_login="dopuni" in request.query_params, tz=config.TZ, sexes=SEXES,
        name_max=PROFILE_NAME_MAX, phone_max=PROFILE_PHONE_MAX, push_key=key,
        push_preview=_actor(request) is not None, push_staff=_is_staff(user) and not _actor(request),
        # the card "Kalendar", his Google Calendar (8.12.2026; since the
        # link went the same day, the card is this alone): its state, None
        # for no card; never while staff act as him (the consent is his)
        gcal=None if _actor(request) else _google_block(user),
        # an account with no password (7.12.2026: made by a sign-in with
        # Google, or one whose password its first such sign-in cancelled):
        # the Račun card says how he sets one
        no_password=user.password_hash is None))


# ---------- push notifications (30.11.2026) ----------
#
# The card "Obavijesti" on /profil: each browser is switched on and off by
# itself. Every answer is JSON for its script; `endpoint` is the browser's
# address at its maker's push service (push.py says which are taken), always
# matched to the member logged in.

def _push_member(request: Request):
    """(the account, None), or (None, the refusal): nobody logged in, or
    staff acting as a member, whose own phone would then get the member's
    notifications. Since 5.12.2026 a staff account switches its own on too
    (Poruke → Postavke: a member's message in the chat's working hours;
    the owner: "Can I also test the notification myself"); its profile
    still draws no card, staff have no reminders."""
    user = current_user(request)
    if user is None:
        return None, _private(JSONResponse({"ok": False}, status_code=401))
    if _actor(request):
        return None, _private(JSONResponse({"ok": False}, status_code=403))
    return user, None


@app.post("/profil/obavijesti")
def push_on(request: Request, endpoint: str = Form(...), p256dh: str = Form(...), auth_key: str = Form(...)):
    """Switch notifications on in this browser. 400: an address that is no
    known push service's, or keys that are none (push.read_device)."""
    user, refusal = _push_member(request)
    if refusal:
        return refusal
    if not push.read_device(endpoint, p256dh, auth_key):
        return _private(JSONResponse({"ok": False}, status_code=400))
    db.add_push_device(user.id, endpoint, p256dh, auth_key)
    return _private(JSONResponse({"ok": True, "on": True}))


@app.post("/profil/obavijesti/kljuc")
def push_key(request: Request):
    """The app's public key, for a browser to subscribe with (5.12.2026):
    the reminder card on every member page (base.html) asks for it once its
    "Uključi" is pressed, so no page reads it for nothing."""
    user, refusal = _push_member(request)
    return refusal or _private(JSONResponse({"ok": True, "key": db.push_keys().public}))


@app.post("/profil/obavijesti/stanje")
def push_state(request: Request, endpoint: str = Form("")):
    """Whether this browser's notifications are this member's: one that
    logged out, or whose browser another member switched them on in since,
    has none, whatever the browser itself still holds."""
    user, refusal = _push_member(request)
    return refusal or _private(JSONResponse({"ok": True, "on": db.has_push_device(user.id, endpoint)}))


@app.post("/profil/obavijesti/iskljuci")
def push_off(request: Request, endpoint: str = Form("")):
    """Switch them off in this browser."""
    user, refusal = _push_member(request)
    if refusal:
        return refusal
    db.drop_push_device(user.id, endpoint)
    return _private(JSONResponse({"ok": True, "on": False}))


@app.post("/profil/obavijesti/proba")
def push_trial(request: Request, endpoint: str = Form("")):
    """"Pošalji probnu", to this browser alone, at most one in
    db.PUSH_TEST_SECONDS (429). "on" False: its push service no longer knows
    it, so it was forgotten and can be switched on anew."""
    user, refusal = _push_member(request)
    if refusal:
        return refusal
    if not db.has_push_device(user.id, endpoint):
        return _private(JSONResponse({"ok": False, "on": False}))
    device = db.claim_push_test(user.id, endpoint)
    if device is None:
        return _private(JSONResponse({"ok": False, "on": True}, status_code=429))
    message = reminders.staff_trial() if _is_staff(user) else reminders.trial()
    sent = reminders.notify([device], message, reminders.TTL_TEST)
    return _private(JSONResponse({"ok": sent, "on": db.has_push_device(user.id, endpoint)}))


# ---------- his termini in his Google Calendar (8.12.2026) ----------
#
# The owner, after the private link of 7.12.2026 (the first step: a link
# every calendar app subscribes to): "I booked 3 slots but still not there"
# (Google reads a link when it wants); he had expected "do the users then
# need to just click this toggle somewhere and allow the app to add events
# to their calendar"; "Lets start with step B then". The same day, of the
# link: "I prefer google only, remove it completely and put the google sync
# option for people who are eligible for that on the raspored tab", and of
# disconnecting: "can we implement a desync option in the "profil" tab
# instead?". So the link went (its routes, kalendar.py; its column, unused
# and since 10.12.2026 in no model, goes in the release after), and
# connecting is offered on the raspored (its card #gkal) and on the profile
# (the card "Kalendar", _google_block), disconnecting on the profile alone.
# GET /profil/kalendar/google starts Google's consent
# (google.calendar_auth_url: the one scope calendar.app.created and a
# refresh token), its `next` the page it was asked from (_calendar_next);
# its answer comes back to the login's own address,
# /prijava/google/povratak, the one registered at Google, where the kind of
# the session's flow tells the two apart (_calendar_back), and lands where
# he started; POST /profil/kalendar/google/odspoji takes it away. Each a
# member's own, logged in, never while staff act as him (the consent and
# the key are his: no card is drawn and these refuse, CALENDAR_BY_MEMBER).
# Dormant unless config.google_calendar(); the start and the answer are a
# 404 for an account config.google_calendar_for says no to (the test mode's
# list). gcal_sync.py writes the calendar; no route here waits on it but
# these two. Their flashes are the routes' own (docs/copy.md: code), the
# log says a failure's kind, never a value.

# staff acting as a member: the start's and "Odspoji"'s refusal, on /profil
CALENDAR_BY_MEMBER = "Kalendar član uključuje sam."
CALENDAR_FLOW = "kalendar"       # the `kind` of the session's g_flow while the calendar's consent is under way
# the pages a consent may start from and come back to (`next`), the first
# the raspored's card, the second the profile's; anything else is the profile
CALENDAR_PAGES = ("/raspored", "/profil")
GCAL_CONNECTED = "Google kalendar je povezan."
GCAL_OFF = "Google kalendar je odspojen."
GCAL_FAILED = "Povezivanje s Google kalendarom nije uspjelo. Pokušaj ponovno."
# he said no on Google's page, or unticked the calendar's access there
GCAL_DENIED = "Nisi dopustio/la pristup kalendaru, pa ništa nije povezano."


def _calendar_member(request: Request):
    """(the account, None), or (None, the refusal): nobody logged in (to
    the login), or staff acting as a member (CALENDAR_BY_MEMBER on
    /profil, whose card they do not see)."""
    from urllib.parse import quote

    user = current_user(request)
    if user is None:
        return None, RedirectResponse("/login", status_code=303)
    if _actor(request):
        return None, RedirectResponse("/profil?error=" + quote(CALENDAR_BY_MEMBER), status_code=303)
    return user, None


def _calendar_next(value) -> str:
    """Where a consent comes back to: the raspored or the profile, the one
    it was started from (CALENDAR_PAGES, matched whole: no query, no other
    path, no address of another site); anything else, none too, the
    profile."""
    return value if value in CALENDAR_PAGES else "/profil"


def _google_calendar_works(user) -> bool:
    """Whether his termini go to his Google Calendar now: the connection on
    (config.google_calendar) and his row working, whatever the testers'
    list says (the syncs follow the rows: a tester taken off it stays
    synced). The consent's start asks it (one connected already goes
    back)."""
    if not config.google_calendar():
        return False
    row = db.google_calendar_of(user.id)
    return row is not None and row.broken_at is None


def _google_block(user) -> dict | None:
    """His Google Calendar's state as his own profile's card "Kalendar"
    and his raspored's card (#gkal) draw it: None for no card (the
    connection off, or he may not connect and has no working connection),
    else {"state": "off"} (he may connect: the lead and "Poveži Google
    kalendar"), {"state": "on", "email": the Google account's address}
    ("Povezano s računom …" and "Odspoji" on the profile, nothing on the
    raspored; a tester taken off the list keeps it), or {"state": "broken"}
    (Google refused the token, and he may connect again: the sentence and
    "Poveži ponovno")."""
    if not config.google_calendar():
        return None
    row = db.google_calendar_of(user.id)
    if row is not None and row.broken_at is None:
        return {"state": "on", "email": row.email}
    if not config.google_calendar_for(user.email, _is_staff(user)):
        return None
    return {"state": "broken" if row is not None else "off"}


def _to_google_card(ok: str | None = None, error: str | None = None, dest: str = "/profil") -> RedirectResponse:
    """Back to where the card was (`dest`, _calendar_next's), with its
    flash: the profile's at its card (#kalendar), the raspored's at its
    top, its own alerts'."""
    from urllib.parse import quote

    flash = f"?error={quote(error)}" if error else (f"?ok={quote(ok)}" if ok else "")
    dest = _calendar_next(dest)
    return RedirectResponse(dest + flash + ("#kalendar" if dest == "/profil" else ""), status_code=303)


def _calendar_failed(reason: str, sentence: str = GCAL_FAILED, dest: str = "/profil") -> RedirectResponse:
    """A failed connection: its sentence where he started (`dest`), the log
    saying its kind alone (`reason`: a fixed word or an exception's type)."""
    print(f"[google] calendar connection failed: {reason}")
    return _to_google_card(error=sentence, dest=dest)


@app.get("/profil/kalendar/google")
def google_calendar_start(request: Request, next: str | None = None):
    """"Poveži Google kalendar" and "Poveži ponovno", on the raspored's card
    (next=/raspored) and the profile's (next=/profil): a state and a nonce
    kept in the session as the login's (`g_flow`), with its kind
    (CALENDAR_FLOW), whose it is (his id) and where he started
    (_calendar_next: the raspored or the profile, anything else the
    profile), then Google's consent page (google.calendar_auth_url). A
    guest to the login, staff acting as a member refused
    (CALENDAR_BY_MEMBER); 404 while the connection is off and for an
    account it is not for; one connected already back where he started
    ("Odspoji", on the profile, comes first)."""
    if not config.google_calendar():
        raise HTTPException(status_code=404)
    user, refusal = _calendar_member(request)
    if refusal:
        return refusal
    if not config.google_calendar_for(user.email, _is_staff(user)):
        raise HTTPException(status_code=404)
    dest = _calendar_next(next)
    if _google_calendar_works(user):
        return _to_google_card(dest=dest)
    import secrets

    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    request.session["g_flow"] = {"kind": CALENDAR_FLOW, "state": state, "nonce": nonce, "user": user.id,
                                 "next": dest, "at": int(_clock())}
    return RedirectResponse(google.calendar_auth_url(state, nonce), status_code=303)


def _calendar_flow_ok(flow: dict, state: str) -> bool:
    """Whether the session's calendar consent is this answer's: its state
    the one Google sent back (constant time), its nonce kept, not older
    than GOOGLE_FLOW_SECONDS (_google_flow_ok's rules, without a `next`)."""
    if not isinstance(state, str) or not state or not state.isascii():
        return False
    kept, at = flow.get("state"), flow.get("at")
    if not isinstance(kept, str) or not isinstance(flow.get("nonce"), str):
        return False
    if isinstance(at, bool) or not isinstance(at, (int, float)) or not 0 <= _clock() - at <= GOOGLE_FLOW_SECONDS:
        return False
    import secrets

    return secrets.compare_digest(state.encode(), kept.encode())


def _calendar_back(request: Request, background: BackgroundTasks, flow: dict, code: str, state: str, error: str):
    """Google's answer to the calendar's consent (google_back, which has
    taken the flow out of the session: used once). In order: the
    connection on and for this account (else 404); the session's user the
    member who started it, and no staff acting as a member; the state the
    session's; Google's `error` (he said no: GCAL_DENIED) or no code; the
    code traded (google.exchange_calendar) and the id_token's claims
    checked as a sign-in's (google.claims: the Google account's subject and
    address, which need not be the account he logs in with); the
    calendar's scope among those granted (Google lets him untick it:
    GCAL_DENIED, nothing stored); a refresh token. Then the connection
    stored (gcal_sync.connect: the token sealed) and his first sync after
    the response (the calendar made, his termini from today on written).
    Every other failure GCAL_FAILED, nothing stored; the log says its kind
    alone. Each answer, "Google kalendar je povezan." and every failure's
    sentence, lands where he started (the flow's `next`, _calendar_next:
    the raspored, or the profile at its card)."""
    if not config.google_calendar():
        raise HTTPException(status_code=404)
    dest = _calendar_next(flow.get("next"))
    user = current_user(request)
    if user is None or _actor(request) is not None or flow.get("user") != user.id:
        return _calendar_failed("user", dest=dest)
    if not config.google_calendar_for(user.email, _is_staff(user)):
        raise HTTPException(status_code=404)
    if not _calendar_flow_ok(flow, state):
        return _calendar_failed("state", dest=dest)
    if error or not code:
        return _calendar_failed("google", GCAL_DENIED if error == "access_denied" else GCAL_FAILED, dest)
    try:
        grant = google.exchange_calendar(code)
        who = google.claims(grant.id_token, flow["nonce"], datetime.now(config.TZ))
    except google.GoogleError as e:
        return _calendar_failed(type(e).__name__, dest=dest)
    if google.CALENDAR_SCOPE not in grant.scopes:
        return _calendar_failed("scope", GCAL_DENIED, dest)
    if not grant.refresh_token:
        return _calendar_failed("refresh_token", dest=dest)
    gcal_sync.connect(user.id, who["sub"], who["email"], grant.refresh_token)
    background.add_task(gcal_sync.soon, [user.id])
    return _to_google_card(ok=GCAL_CONNECTED, dest=dest)


@app.post("/profil/kalendar/google/odspoji")
def google_calendar_off(request: Request):
    """"Odspoji" (it asked first): gcal_sync.disconnect, the app's
    calendar deleted at Google, the token revoked, the row deleted, each
    best effort, the row always (a few seconds at most, in this request's
    thread). Any account with a connection, whatever the testers' list
    says; staff acting as a member refused; 404 while the connection is
    off."""
    if not config.google_calendar():
        raise HTTPException(status_code=404)
    user, refusal = _calendar_member(request)
    if refusal:
        return refusal
    gcal_sync.disconnect(user.id)
    return _to_google_card(ok=GCAL_OFF)


@app.post("/profil")
async def profil_save(request: Request, name: str = Form(...), last_name: str = Form(...),
                      birth_date: str = Form(""), phone: str = Form("")):
    """The profile's fields, every one as posted. The height, a field here
    from 23.11.2026, is the karton's since 26.11.2026 (the owner's note:
    "visinu maknut iz profila u karton"; POST /karton/masa's since
    6.12.2026, POST /karton/visina's until then): nothing here
    reads it, and a save keeps the stored one. "Spol" (27.11.2026,
    db.read_sex: "f", "m" and since 3.12.2026 "x", "Ne želim navesti";
    "" is refused, db.NO_SEX, as anything else, nothing saved): a form
    that posts none (a page drawn before the field) keeps the stored one.
    It is read off the form itself: FastAPI takes an emptied field for one
    not sent.
    Staff acting as the member set his: it is his profile (the record has
    the write). The form is read here, on the event loop, and the rest in
    the thread pool (29.11.2026: _profil_save), so a database wait holds no
    other request up."""
    form = await request.form()
    return await run_in_threadpool(_profil_save, request, form, name, last_name, birth_date, phone)


def _profil_save(request: Request, form, name: str, last_name: str, birth_date: str, phone: str):
    """POST /profil after its form is read (profil_save)."""
    sex = form.get("sex")
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    born = None
    if birth_date.strip():
        try:
            born = date.fromisoformat(birth_date)
            assert date(1900, 1, 1) <= born <= config.today()
        except (ValueError, AssertionError):
            return RedirectResponse("/profil?error=Neispravan+datum+rođenja.", status_code=303)
    if not name.strip() or not last_name.strip():
        return RedirectResponse("/profil?error=Ime+i+prezime+su+obavezni.", status_code=303)
    # the columns' lengths (29.11.2026: past them the save was a 500), as stored: stripped
    if len(name.strip()) > PROFILE_NAME_MAX or len(last_name.strip()) > PROFILE_NAME_MAX:
        return RedirectResponse(f"/profil?error=Najviše+{PROFILE_NAME_MAX}+znakova.", status_code=303)
    if not (auth.name_ok(name) and auth.name_ok(last_name)):       # 10.12.2026, as /signup
        from urllib.parse import quote
        return RedirectResponse("/profil?error=" + quote(NAME_REFUSED), status_code=303)
    if len(phone.strip()) > PROFILE_PHONE_MAX:
        return RedirectResponse(f"/profil?error=Najviše+{PROFILE_PHONE_MAX}+znakova.", status_code=303)
    try:
        if sex is not None and not isinstance(sex, str):
            raise ValueError(db.BAD_SEX)                          # a file where a choice goes
        given = db.KEEP if sex is None else db.read_sex(sex)
        if given is None:                                         # 3.12.2026: asked of everyone
            raise ValueError(db.NO_SEX)
    except ValueError as e:
        from urllib.parse import quote
        return RedirectResponse("/profil?error=" + quote(str(e)), status_code=303)
    entry_pass = not user.profile_complete       # the after-sign-up completion
    db.update_profile(user.id, name, last_name, born, phone, sex=given)
    if entry_pass and born is not None:
        # done onboarding: drop them on the landing page, not back on the form
        # (still incomplete -> stay here so they can finish)
        from urllib.parse import quote

        return RedirectResponse("/?ok=" + quote("Profil je spremljen — dobrodošli!"),
                                status_code=303)
    return RedirectResponse("/profil?ok=Podaci+su+spremljeni.", status_code=303)


# ---------- karton (personal file: upitnik + diary + calendar) ----------

def _diary_rows(subject_id: int, staff: bool = False) -> list[dict]:
    """The dnevnik, newest first: every past termin this client booked, each
    carrying what was written about it — an osvrt, a "nisam bio/la", or nothing
    yet. Session-less legacy rows keep their place by date. Nothing is dropped:
    an osvrt whose termin falls outside booking_history's window still shows.
    Since 30.10.2026 his finished online passes (db.passes) join them by when
    they were started, each with its day's number of exercises now (`size`,
    None for a day that is gone or holds no exercise now) and, since
    4.11.2026, how many of those it saved (`done`: an entry whose exercise
    has left the day since is not counted; with no size, every entry).

    Since 26.11.2026 (build 3) his gym trainings join them (db.gym_trainings):
    a termin's rides on its termin's row (`gym`; the template shows it once
    it holds anything), each termin's row saying whether its training is
    his to write now (`open`: db.gym_window_open); one outside a termin (or
    let go of its termin, or of a termin past booking_history's twenty, or
    of one still ahead that holds something) has a row of its own, `open`
    by db.gym_can_write. A termin's training that holds nothing and no row
    of its termin here is no row: its termin says so once it is past.

    Since 7.12.2026, for staff acting as him alone (`staff`; never his own
    view, never the trainer's read-only karton), the diary is where they
    open a training that is not his to write yet (the owner, looking at a
    member's tab through "Otvori kao član": "Lets show the open trainings in
    the admin view the same as Filip sees it. The admin can open the
    training only through the karton calendar and change it there."; the
    tab listed those termini for staff from 27.11.2026 until then): every
    booked termin of his still ahead whose window opens later
    (db.gym_later_termini, the days the calendar marks "next") is a row on
    its day (`later`), at its start like any termin's row, so the diary's
    order holds (the latest first: a month's rows ahead above its past
    ones), its training riding on it (`gym`, None until it is made) and
    `opens`, when it opens for him (_gym_opens_for). One whose training
    holds anything is the training's own row already (the loop below):
    that row carries `opens` instead, so a termin is never two rows."""
    from datetime import datetime, time

    sessions = db.booking_history(subject_id)
    logs = db.training_logs(subject_id)
    gyms = db.gym_trainings(subject_id)
    now = datetime.now(config.TZ)
    by_session = {x.session_id: x for x in logs if x.session_id}
    gym_by_session = {g.session_id: g for g in gyms if g.session_id}
    later = {s.id: s for s in db.gym_later_termini(subject_id, now)} if staff else {}

    rows, attached, gym_attached = [], set(), set()
    for s in sessions:
        log = by_session.get(s.id)
        if log is not None:
            attached.add(log.id)
        g = gym_by_session.get(s.id)
        if g is not None:
            gym_attached.add(g.id)
        rows.append({"session": s, "log": log, "gym": g, "at": s.starts_at.astimezone(config.TZ),
                     "open": db.gym_window_open(s.starts_at, now)})
    for s in later.values():
        g = gym_by_session.get(s.id)
        if g is not None and g.holds_anything:
            continue                                # the training's own row, below
        rows.append({"session": s, "log": None, "gym": g, "at": s.starts_at.astimezone(config.TZ),
                     "open": False, "later": True, "opens": _gym_opens_for(s.starts_at)})
    for x in logs:
        if x.id in attached:
            continue
        at = (x.session.starts_at.astimezone(config.TZ) if x.session
              else datetime.combine(x.date, time(0), tzinfo=config.TZ))
        rows.append({"session": x.session, "log": x, "at": at})
    for g in gyms:
        if g.id in gym_attached or (g.session_id is not None and not g.holds_anything):
            continue
        at = (g.starts_at.astimezone(config.TZ) if g.starts_at is not None
              else datetime.combine(g.held_on, time(0), tzinfo=config.TZ))
        row = {"session": None, "log": None, "gym": g, "at": at, "open": db.gym_can_write(g, now)}
        if g.session_id in later:
            row["opens"] = _gym_opens_for(later[g.session_id].starts_at)
        rows.append(row)
    workouts = db.passes(subject_id)
    held = db.day_item_ids({w.day_id for w in workouts if w.day_id is not None})
    for w in workouts:
        ids = held.get(w.day_id)             # None: the day gone, or holding no exercise now
        rows.append({"session": None, "log": None, "workout": w, "at": w.started_at.astimezone(config.TZ),
                     "size": len(ids) if ids else None, "done": w.done_in(ids) if ids else w.done_count})
    rows.sort(key=lambda r: r["at"], reverse=True)
    return rows


# a day's marks on the diary's calendar, the one shown when a day holds
# several: what asks to be done first, then what was done
DIARY_RANK = {"todo": 3, "done": 2, "absent": 1, "next": 0}


def _diary_marks(diary: list[dict], upcoming) -> dict[str, str]:
    """The diary's month calendar (5.12.2026, the owner: "should we add a
    similar monthly view with marks when a training was done? If there is
    something missing then its a different color to when the training was
    completed and the training log was filled in"): ISO day → its mark.
    "done", a training written (a gym training that holds anything, an old
    osvrt, a finished online pass); "todo", one owed (a termin past with
    nothing written, a training outside a termin that holds nothing);
    "absent", "Nisam bio/la"; "next", a termin of his still ahead. A
    canceled termin marks nothing; a day of several shows DIARY_RANK's
    first. The rows are _diary_rows' (each its kind as the template draws
    it), the termini db.my_upcoming's. A termin's row ahead (7.12.2026,
    staff acting as him: `later`) is "next", as its termin marks it, so
    staff's calendar is his."""
    marks: dict[str, str] = {}

    def put(day: date, mark: str) -> None:
        key = day.isoformat()
        if DIARY_RANK[mark] > DIARY_RANK.get(marks.get(key, ""), -1):
            marks[key] = mark

    for row in diary:
        log, s, g = row.get("log"), row.get("session"), row.get("gym")
        if row.get("later"):
            mark = "next"
        elif row.get("workout"):
            mark = "done"
        elif g is not None and (g.holds_anything or s is None):
            mark = "done" if g.holds_anything else "todo"
        elif log is not None:
            mark = "absent" if log.absent else "done"
        elif s is not None and not s.canceled:
            mark = "todo"
        else:
            continue
        put(row["at"].date(), mark)
    for s in upcoming:
        if not s.canceled:
            put(s.starts_at.astimezone(config.TZ).date(), "next")
    return marks


# The weight card's history (23.11.2026): the newest twelve in the list,
# the rest under "prikaži sve" (the member's); the trainer's view folds the
# whole of a longer one under "Povijest".
WEIGHTS_SHOWN = 12
# An exercise's history on the karton (25.11.2026, "Povijest vježbe"): the
# newest ten times, the rest under "prikaži sve".
HISTORY_SHOWN = 10


def _body_rows(height_cm: int | None, latest) -> list[tuple[str, str, str]]:
    """The karton's head rows of the body: the height and the newest entry
    that has a mass (a models.Weight, None for none; since 25.11.2026 an
    entry may be a document alone) with its day (_date_text: its year in
    another year), each only when it is known; [] for none. A row is (its
    label's slot, the number, a note): ("karton.weight.height_label",
    "178 cm", ""), ("karton.weight.mass_label", "82,5 kg", "(12.11.)"). One
    line "Visina 178 cm · Masa 82,5 kg (12.11.)" from 23.11.2026; since
    6.12.2026 a row each, the number bold (the owner: "bold the numbers
    here and put them in separate rows"), the label the body card's own
    slot, so an edit of it says the same in both places."""
    rows = []
    if height_cm:
        rows.append(("karton.weight.height_label", f"{height_cm} cm", ""))
    if latest is not None:
        rows.append(("karton.weight.mass_label", f"{latest.kg_text} kg", f"({_date_text(latest.measured_on)})"))
    return rows


def _month_label(d: date) -> str:
    """A month as the karton's photos name it, "studeni 2026." (the
    nominative, as the month view's label)."""
    return f"{MONTHS[d.month - 1]} {d.year}."


templates.env.globals["month_label"] = _month_label


def _render_karton(request: Request, viewer, subject, own: bool):
    import json

    onboarding = db.get_onboarding(subject.id)
    answers = json.loads(onboarding.answers) if onboarding else {}
    texts = db.copy_texts()
    # The upitnik block. A version-2 response: its score ("6,4 / 10"), part
    # 1's answers as chips, and for the trainer every answer it holds under
    # its question as the gym owner words it now (every question there is,
    # a hidden one too, a conditional one indented under the one it is
    # asked after; one deleted since under "(pitanje uklonjeno)": a
    # client's answers are never dropped), and where it hurts, the pain
    # flag's words (upitnik.pain_where: the answer to the free-text question
    # asked after the pain question). A version-1 row: its answers as
    # QUESTIONS_V1 reads them.
    pain_where = None
    if onboarding is not None and onboarding.version >= 2:
        rows = db.upitnik_questions()
        yes, no = (texts.get(f"upitnik.{k}") or copy.SLOTS[f"upitnik.{k}"].default for k in ("yes", "no"))
        u_rows = upitnik.answer_rows(answers, rows, yes, no)
        u_chips, u_score = upitnik.chips(answers, rows), upitnik.score_text(onboarding.score)
        pain_where = upitnik.pain_where(answers, rows)
    else:
        u_rows, u_chips, u_score = upitnik.answer_rows_v1(answers), [], None
    today = config.today()
    born = subject.birth_date
    age = (today.year - born.year - ((today.month, today.day) < (born.month, born.day))
           if born else None)
    pending = db.pending_feedback(subject.id) if own else []
    # staff acting as him (7.12.2026): his termini ahead are rows too, their
    # way into a training not his yet (_diary_rows); his own view and the
    # trainer's read-only karton have none
    diary = _diary_rows(subject.id, staff=own and _gym_staff(request))
    # the upcoming termini; their way into a gym training ("Upiši trening →",
    # 26.11.2026, build 3) went with build 2 of the dvoranski treninzi
    # (27.11.2026): the tab lists the open ones, the karton keeps the record
    upcoming = db.my_upcoming(subject.id)
    # the body and the photos (23.11.2026, Amir's karton, part 2): the
    # weights, the newest day first (the rail card's value and history, the
    # head line's "Masa"), the photos, the newest month first, and for the
    # member's own photo form the months a photo may be filed to, this one
    # first (its button says "Zamijeni ovomjesečnu" when this month has one)
    weights = db.weights(subject.id)
    photos = db.photos(subject.id)
    # "Tjelesna kompozicija" (25.11.2026): an entry may be a document with no
    # mass; the card's value and the head line's "Masa" are the newest entry
    # that has one. The documents under the limitations, the newest first.
    latest_kg = next((w for w in weights if w.kg is not None), None)
    docs = db.limitation_files(subject.id)
    # "Povijest vježbe" (25.11.2026): the exercises this karton holds (its
    # picker, #hx-json: [id, name, "5× · zadnji put 23.11.2026."]), and with
    # ?vjezba=<id> one of them, every time it was done and its estimated max
    # (the maxes' own); an id the karton does not hold says so. The member's
    # sets read once for the three (29.11.2026; each read them itself until
    # then)
    entries = db._logged_sets(subject.id)
    maxes = db.estimated_maxes(subject.id, entries)
    logged = db.logged_exercises(subject.id, entries)
    hx, hx_unknown, picked = None, False, request.query_params.get("vjezba", "").strip()
    if picked:
        # a library id, or since 26.11.2026 an exercise gone from the library
        # in a gym training, read under its name's negative key (db.gone_key)
        pick = int(picked) if re.fullmatch(r"-?[0-9]{1,10}", picked) else None
        found = next((e for e in logged if e.exercise_id == pick), None)
        if found is None:
            hx_unknown = True
        else:
            hx = {"exercise": found, "rows": db.exercise_history(subject.id, found.exercise_id, entries),
                  "max": next((m for m in maxes if m.exercise_id == found.exercise_id), None)}
    hx_rows = [[e.exercise_id, e.name, f"{e.times}× · zadnji put {e.last_on.strftime('%-d.%-m.%Y.')}"]
               for e in logged]
    # a staff member's own karton (24.11.2026): his diary (his online passes,
    # his trainings outside a termin), maxes, weight, limitations and photos
    # as a member's; no upitnik card (staff never fill it: POST /upitnik
    # refuses them) and no termini (they book none). The search for a member
    # at its top (27.11.2026) went on 28.11.2026 (build 2 of the admin view):
    # a member's karton is opened from the admin's Članovi → Kartoni
    staff_own = own and _can_edit_copy(subject)
    # the title's name in his status's colour (28.11.2026, build 3 of the
    # admin view), read only where the title names him: the read-only
    # karton, and his own while staff act as him ("Karton — Ivan Horvat")
    names = not own or _actor(request) is not None
    # his plans as _ctx read them (29.11.2026, _member_plans: one read a page),
    # his status and, on his own karton, the questionnaire card's online plan
    plans = [] if _can_edit_copy(subject) else _member_plans(request, subject)
    groups = set(_member_groups(_running(plans, today)))
    subject_status = (_status_of(subject, {} if _can_edit_copy(subject) else {subject.id: member_status(plans, today)})
                      if names else None)
    # the slash forms read as the member's (27.11.2026): the texts here are
    # about him, the trainer's view of his karton too
    return templates.TemplateResponse(request, "karton.html", _ctx(
        request, viewer, copy_texts=texts, subject=subject, own=own, age=age, staff_own=staff_own, rod=_rod(subject),
        subject_status=subject_status,
        can_upitnik=own and not staff_own and bool(groups & {"online", "dvorana"}),
        # the programmes' words about his razina: for a member who has them
        has_programmes="online" in groups,
        onboarding=onboarding, answers=answers,
        levels=upitnik.LEVELS, goals=upitnik.GOALS, max_score_v1=upitnik.MAX_SCORE_V1,
        u_rows=u_rows, u_chips=u_chips, u_score=u_score, pain_ask=upitnik.PAIN_ASK, pain_where=pain_where,
        pain_note=texts.get("upitnik.pain_note", copy.SLOTS["upitnik.pain_note"].default),
        diary=diary,
        # the diary's month calendar (5.12.2026): each day's mark, and the
        # months' names its script titles a month with
        diary_marks=_diary_marks(diary, upcoming), month_names=[m.capitalize() for m in MONTHS],
        # the termini he still owes his training stand out in the diary
        pending_ids={x.id for x in pending},
        feelings=FEELING_LABELS,
        upcoming=upcoming,
        maxes=maxes, first_day=db.FIRST_DAY,
        weights=weights, weights_shown=WEIGHTS_SHOWN, latest_kg=latest_kg,
        body_rows=_body_rows(subject.height_cm, latest_kg),
        photos=photos, photo_months=db.photo_months(today) if own else [],
        month_has_photo=any(p.month == today.replace(day=1) for p in photos),
        limitations_max=db.LIMITATIONS_MAX, image_mb=IMAGE_MB,
        docs=docs, docs_max=db.MAX_LIMITATION_FILES, doc_name_max=db.DOC_NAME_MAX,
        # whether his own karton offers an upload (6.12.2026, _may_upload)
        may_upload=own and _may_upload(request, subject),
        logged=logged, hx=hx, hx_unknown=hx_unknown, hx_rows=hx_rows, hx_shown=HISTORY_SHOWN,
        karton_path="/karton" if own else f"/karton/{subject.id}",
        # the trainer's view of a member's karton: "Otvori kao član" (26.11.2026)
        can_act=not own and not _can_edit_copy(subject),
        today=config.today(), tz=config.TZ,
    ))


@app.get("/karton", response_class=HTMLResponse)
def karton_self(request: Request):
    """The viewer's own karton: a member's, and since 24.11.2026 staff's too
    (the owner: "Lets show the Karton tab in the Admin view as well so that
    Amir can check out the changes we made there"; until then a trainer was
    sent to /clanarine). While staff act as a member it is the member's (in
    a tab's view too: the admin's Kartoni, POST /karton/clan, lands here).
    A client's read-only karton is /karton/{id}, staff's."""
    user = current_user(request)
    if user is None:
        from urllib.parse import quote
        return RedirectResponse(f"/login?next={quote('/karton')}", status_code=303)
    return _render_karton(request, user, user, own=True)


PICK_MEMBER = "Odaberi člana s popisa."
# the admin's two lists of members (28.11.2026, build 2 of the admin view):
# where a tab's view of a member is entered from, and where its "Izađi"
# returns (_find_member's `natrag`, the lists' own)
KARTONI = "/kartoni"
GYM_MEMBERS = "/dvoranski/clanovi"


def _find_member(request: Request, user, clan: str, natrag: str, kamo: str):
    """A tab's view's entry (27.11.2026, evening; the owner: "when he enters
    the karton tab via the search bar, it should be read and write, just
    like going to Admin->gledaj kao član ... When entered via the karton tab
    search, I dont want to view the whole app as that user"; since
    28.11.2026 the admin's lists post it, Kartoni and Dvoranski treninzi,
    the member tabs' searches gone): `clan`, 1–9 digits (its spaces aside)
    naming a member (an account that is neither a trainer nor the owner:
    _kao_members' rule) → a tab's view of him (_enter_member: `natrag`, the
    list, where "Izađi" returns; `kamo` his tab, where it lands, his own page
    there, every form of his); nothing, junk, an id naming nobody or a staff
    account → back to `natrag` saying "Odaberi člana s popisa.", nothing
    entered, no row. `user` is the staff member the route let in
    (_require_trainer)."""
    from urllib.parse import quote

    back = _safe_next(natrag)
    raw = clan.strip()
    member = db.get_user(int(raw)) if re.fullmatch(r"[0-9]{1,9}", raw) else None
    if member is None or _can_edit_copy(member):
        return RedirectResponse(back + ("&" if "?" in back else "?") + "error=" + quote(PICK_MEMBER), status_code=303)
    return _enter_member(request, user, member, back, kamo, tab=True)


@app.get("/kartoni", response_class=HTMLResponse)
def kartoni_page(request: Request):
    """"Kartoni" (28.11.2026, build 2 of roadmap/2026-11-28-admin-view-plan.md;
    the admin's Članovi → Kartoni; the owner: "I would remove the search bar
    and all other admin operations from the Karton and Dvoranski treninzi
    and Online treninzi into separate admin tabs"): every member, /kao's
    rows and order (_kao_members) and its look (kao.html), each "Otvori
    karton →", POST /karton/clan: a tab's view of him, landing on his
    /karton, "Izađi" back here; /kao's chips (_members_list), opening on
    Svi. Staff's (a member 403, a guest to the login)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    return _members_list(request, user, "kartoni.html", KARTONI)


@app.post("/karton/clan")
def karton_find(request: Request, clan: str = Form(""), natrag: str = Form("")):
    """A member's karton, read and write (27.11.2026; the Karton tab's search
    until 28.11.2026, the admin's Kartoni since, its rows posting `natrag`,
    the list): staff's (a member 403, while acting in the whole app too; in
    a tab's view the guard has ended it first, so the staff member asks). A
    member picked → a tab's view of him, landing on his /karton
    (_find_member), "Izađi" back to `natrag` (Kartoni when none is sent);
    refused, back there saying so. Declared before /karton/{user_id}."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    return _find_member(request, user, clan, natrag.strip() or KARTONI, "/karton")


@app.get("/karton/clan")
def karton_find_gone(request: Request):
    """The search's GET of 27.11.2026 (it opened a member's read-only
    karton) went with the evening's build: a GET enters nothing, so a page
    or a link still holding it lands where the search is now, the admin's
    Kartoni (28.11.2026; the Karton tab until Fable's review of that build:
    it no longer holds a search). Staff's (a member 403). Declared before
    /karton/{user_id}, which would take "clan" for an id."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    return RedirectResponse(KARTONI, status_code=303)


@app.get("/karton/{user_id}", response_class=HTMLResponse)
def karton_client(request: Request, user_id: int):
    """A member's karton, read only, staff's. For some hours of 27.11.2026
    it was the owner's alone (the owner: "I would then not even allow him to
    open that"), then the Karton tab's search (GET /karton/clan) made it the
    trainer's way to a member's karton (the owner: "that user's Karton is
    opened, not the whole app as his view"), until the same evening's
    build, when the search came to open a tab's view of him instead (POST
    /karton/clan): Korisnici's "Karton" leads here, its "Otvori kao član"
    the whole app. Staff's in a tab's view too (_in_member_tab). Since
    28.11.2026 an admin page (_page_kind), under Članovi → Kartoni, its
    crumb "Kartoni"."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    with db.session_scope() as s:
        subject = s.get(db.User, user_id)
    if subject is None:
        raise HTTPException(status_code=404)
    return _render_karton(request, user, subject, own=False)


@app.get("/vodic", response_class=HTMLResponse)
def vodic_page(request: Request):
    """The guide through the training (29.10.2026, the owner: "a guide
    through the training", the gym owner's text, copy.VODIC_SECTIONS) on a
    page of its own: the guide /upitnik opens on, the same partial
    (_vodic.html), its button a link to /upitnik?od=1, which opens on the
    first question (the guide read). For members, a plan or not, and for
    the trainer and the owner, who retype its texts here or on /upitnik; a
    guest is sent to log in. In no nav and linked from nowhere yet: the
    first sign-up and the first payment are to lead here later (the
    owner), one link each."""
    user = current_user(request)
    if user is None:
        from urllib.parse import quote
        return RedirectResponse(f"/login?next={quote('/vodic')}", status_code=303)
    return templates.TemplateResponse(request, "vodic.html", _ctx(request, user))


# a member with no plan of the gym's or the online one
UPITNIK_REFUSED = "Upitnik je dio članarine — javi se treneru."


@app.get("/upitnik", response_class=HTMLResponse)
def upitnik_page(request: Request, od: str = ""):
    """The online-trening upitnik (qmt.upitnik, version 2 since 26.10.2026),
    one question per screen, its questions the rows of upitnik_questions in
    their order (qmt.upitnik.steps), a conditional one (27.10.2026) only
    when the answer it is asked after is given (the page's script, from
    each step's data-parent and its condition). A client with an online
    plan or (since 1.12.2026) a gym plan running fills it (_has_upitnik),
    from the first question every time: a refill starts
    fresh, nothing is preselected; he is asked the shown questions that no
    hidden question mutes (upitnik.client_steps, built from every row, so
    a hidden question hides the questions asked after it). The
    trainer and the owner get it too, a plan or not: this is where they
    edit it (they never submit it: POST /upitnik refuses them). Their page
    holds every question, a hidden one marked off (a step only in edit
    mode), and in edit mode each question's controls (its switch, ↑ / ↓,
    "Obriši pitanje", its settings, "Pita se" among them), the lines under
    them that say what the settings do and when it is asked, the scoring's
    summary above the first question, and "+ Dodaj pitanje" under the last
    while there is room for another. Since 29.10.2026 it opens on the guide
    through the training (_vodic.html: the gym owner's introduction, before
    question 1), a refill too, the editor's preview too; with ?od=1 (the
    guide read: /vodic's button, a refused submission), and for a member
    with no online plan (the guide is its programmes'), on the first
    question. The form's data-start names that step."""
    from urllib.parse import quote

    user = current_user(request)
    if user is None:
        return RedirectResponse(f"/login?next={quote('/upitnik')}", status_code=303)
    editor = _can_edit_texts(user)
    if not editor and not _has_upitnik(user):
        return RedirectResponse("/karton?error=" + quote(UPITNIK_REFUSED), status_code=303)
    rows = db.upitnik_questions()
    if not editor and user.sex is None and any(q.audience == "not_m" for q in upitnik.client_steps(rows)):
        # 3.12.2026: a man is asked none of the questions marked so (the
        # pregnancy ones), so one never asked "Spol" (an account made before
        # it was asked of all) says it first, while such a question is asked
        return templates.TemplateResponse(request, "upitnik_spol.html", _ctx(
            request, user, sexes=SEXES, unsaid=SEX_UNSAID, od=od))
    steps = upitnik.steps(rows) if editor else _asked_of(user, rows)
    # the questions others are asked after (shown ones that a deletion
    # would leave asked of everyone): their "Obriši pitanje" says so
    parents = {q.parent for q in steps if q.condition and q.shown and q.parent is not None} if editor else set()
    # where it opens: the guide, or with ?od=1 the first question asked (an
    # editor's first row may be hidden; with none at all, the last screen)
    first = next((q.id for q in steps if q.shown and not q.muted), "end")
    return templates.TemplateResponse(request, "upitnik.html", _ctx(
        request, user, steps=steps, scale=upitnik.SCALE, yes=upitnik.YES, no=upitnik.NO,
        text_max=upitnik.TEXT_MAX, pain_high_at=upitnik.PAIN_HIGH,
        # the guide is the online programmes': a gym member starts at the questions
        start=f"step-{first}" if od == "1" or not _has_online(user) else "step-vodic",
        last_row=len(rows), summary=upitnik.scoring_summary(steps) if editor else None,
        lines={q.id: upitnik.setting_line(q) for q in steps} if editor else {},
        ifs={q.id: upitnik.condition_line(q) for q in steps} if editor else {},
        blocked=upitnik.blocked_moves(steps) if editor else {}, parents=parents,
        kinds=upitnik.KINDS, scorings=upitnik.SCORING, roles=upitnik.ROLE_LABELS, role_kinds=upitnik.ROLES,
        audiences=upitnik.AUDIENCES,
        parts=upitnik.PARTS, cond_kinds=upitnik.CONDITION_KINDS, short=upitnik.short,
        answer_choices=upitnik.answer_choices,
        can_add_question=editor and len(rows) < db.MAX_UPITNIK_QUESTIONS))


@app.post("/upitnik")
async def upitnik_submit(request: Request):
    """A filled upitnik: every question asked (the shown rows no hidden
    question mutes, as they are now: upitnik.client_steps) must be
    answered (upitnik.read: a choice with one of its options
    as the row holds them now, a multi with one or more of them, a scale
    1–10, yes / no, a free text; a conditional question when the answer it
    is asked after was given) and the consent ticked, or back to the form
    saying why, nothing stored. Then scored and leveled over the same questions
    (upitnik.evaluate: the scored scales, the safety rules), saved with the
    goal upitnik.GOAL, and straight to the programmes: the flash names the
    level, and for a client in pain adds the sentence that sends him to the
    trainer first (upitnik.pain_note). A member with no online plan has no
    programmes: to the raspored (1.12.2026). The trainer and the owner edit the
    questionnaire and never fill it (the page they get is the editor's: a
    choice is his options list, no radio): refused. A refusal comes back
    with ?od=1, on the first question (29.10.2026): whoever sends the form
    has read the guide that stands before it. The form is read first, on
    the event loop, and the rest in the thread pool (29.11.2026:
    _upitnik_submit)."""
    form = await request.form()
    return await run_in_threadpool(_upitnik_submit, request, form)


def _upitnik_submit(request: Request, form):
    """POST /upitnik after its form is read (upitnik_submit)."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if _actor(request):
        # staff acting as the member (26.11.2026): his consent is his own
        from urllib.parse import quote
        return RedirectResponse(
            "/upitnik?od=1&error=" + quote("Upitnik ispunjava član sam — privola mora biti njegova."), status_code=303)
    if _can_edit_copy(user):                         # staff never fill it; since 15.12.2026 an admin alone edits it
        return RedirectResponse("/upitnik?od=1&error=Upitnik+ispunjavaju+članovi" + (
            "+—+ovdje+se+uređuju+samo+tekstovi." if _can_edit_texts(user) else "."), status_code=303)
    import json
    from urllib.parse import quote

    if not _has_upitnik(user):
        return RedirectResponse("/karton?error=" + quote(UPITNIK_REFUSED), status_code=303)

    texts = db.copy_texts()
    asked = _asked_of(user, db.upitnik_questions())
    # every value a field was sent with (a multi's ticks are several), each
    # cleaned as a copy text is, so an option's text compares as the row
    # stored it (a browser sends a line break inside one as CRLF)
    posted = {key: [copy.clean(v) for v in form.getlist(key) if isinstance(v, str)] for key in form.keys()}
    try:
        answers = upitnik.read(posted, asked)
    except ValueError:
        return RedirectResponse("/upitnik?od=1&error=Odgovori+na+sva+pitanja.", status_code=303)
    if not any(posted.get("consent", ())):
        return RedirectResponse("/upitnik?od=1&error=" + quote("Potvrdi pristanak na obradu podataka o zdravlju."),
                                status_code=303)
    result = upitnik.evaluate(answers, asked)
    db.save_onboarding(user.id, json.dumps(answers, ensure_ascii=False), result.score, result.level, upitnik.GOAL,
                       version=upitnik.VERSION, pain_level=result.pain_level, pain_high=result.pain_high,
                       needs_review=result.needs_review, consented_at=datetime.now(config.TZ))
    # straight to the programmes — the routing is the whole point of the
    # upitnik; a gym member has none, and goes back to book (1.12.2026)
    flash = f"Upitnik je spremljen — {upitnik.LEVELS[result.level]}."
    note = texts.get("upitnik.pain_note", copy.SLOTS["upitnik.pain_note"].default)
    if result.pain_high and note:
        flash += f" {note}"
    return RedirectResponse(("/treninzi" if _has_online(user) else "/raspored") + "?ok=" + quote(flash),
                            status_code=303)


def _asked_of(user, rows) -> tuple:
    """The questions this member is asked (3.12.2026): the shown ones no
    hidden question mutes (upitnik.client_steps), less those not for him
    (upitnik.for_reader: an online plan's without one running, a woman's
    for a man). GET /upitnik draws them and POST /upitnik reads them."""
    return upitnik.for_reader(upitnik.client_steps(rows), _has_online(user), user.sex)


@app.post("/upitnik/spol")
def upitnik_spol(request: Request, sex: str = Form(""), od: str = Form("")):
    """The step before the questionnaire for an account never asked "Spol"
    (3.12.2026): f, m or x, then the questionnaire. Refused without one,
    back to it. A member's (staff acting as him set his, as on the
    profile); an admin, who edits the questionnaire, has none to fill, and
    a Trener, who reads it as a member does (15.12.2026), sets his own here."""
    from urllib.parse import quote

    user = current_user(request)
    if user is None:
        return RedirectResponse("/login?next=" + quote("/upitnik"), status_code=303)
    if _can_edit_texts(user):                        # a Trener reads it as a member: this step his too (15.12.2026)
        return RedirectResponse("/upitnik", status_code=303)
    back = "/upitnik" + ("?od=1" if od == "1" else "")
    try:
        chosen = db.read_sex(sex)
        if chosen is None:
            raise ValueError(db.NO_SEX)
    except ValueError as e:
        return RedirectResponse(back + ("&" if "?" in back else "?") + "error=" + quote(str(e)), status_code=303)
    db.set_sex(user.id, chosen)
    return RedirectResponse(back, status_code=303)


# ---------- the chat with the trainer (3.12.2026) ----------
#
# The owner: "a chat in the app which will be a chat with the trainer Amir.
# Amir will see messages in his inbox, the chat box for users will be a
# bubble in the lower part of the screen … Users will have a limit of one
# message per day sent to Amir via the app." A member's side: the bubble on
# his pages (base.html) opens a window that GET /poruke/nit fills; /poruke
# is the same as a page (no script, a phone's link). Staff's: Članovi →
# Poruke, every thread (/poruke/clanovi) and each one (/poruke/clan/<id>),
# which they answer without a limit. docs/chat.md.

def _chat_member(request: Request):
    """(the member, None) for the chat's member routes, or (None, the
    answer): a guest to the login, staff to their inbox."""
    from urllib.parse import quote

    user = current_user(request)
    if user is None:
        return None, RedirectResponse("/login?next=" + quote("/poruke"), status_code=303)
    if _can_edit_copy(user):
        return None, RedirectResponse("/poruke/clanovi", status_code=303)
    return user, None


def _chat_view(request: Request, user) -> dict:
    """What a member's thread shows: its messages, opened now (the trainer's
    are read once he sees them, but never while staff act as him: he has
    not), whether he may write (today's one not sent), and his message of
    today while he may still change it (5.12.2026: until the trainer reads
    it). While staff act as him (since 5.12.2026, the owner: "so that Amir
    can fully see how the users see it on their page") the same, its box
    and buttons dimmed: his messages are his own (`acting`)."""
    acting = _actor(request) is not None
    if not acting:
        db.mark_read(user.id, by_staff=False)
    sent = db.sent_today(user.id)
    messages = db.thread(user.id)
    return {"messages": messages, "can_write": not sent,
            "editable": db.editable_message(user.id) if sent else None,
            "acting": acting, "message_max": db.MESSAGE_MAX, "tz": config.TZ,
            # who of the staff wrote each (15.12.2026, _writer): its writer's first name and role
            "writers": {m.id: _writer(m.sender) for m in messages if m.from_staff}}


def _writer(sender) -> tuple[str, bool] | None:
    """Who of the staff wrote a message, as his member is told (15.12.2026,
    the owner: "when a message is sent to a user, it should be said if its
    Amir sending the message or the Trainer and which Trainer"): (the
    writer's first name, whether he is a Trener: staff who is no admin, his
    role now, no column on the message). _chat.html says it under the
    message, "Amir" or "Trener Marko" (the word the slot poruke.trainer, the
    admin's to change), and _tell_member's title the same. None for no
    writer (the automatic reply, an account gone) and for one with no name:
    the word alone, as before. Never his last name, nor his address."""
    name = (sender.name or "").strip() if sender is not None else ""
    return (name, not _is_admin(sender)) if name else None


@app.get("/poruke", response_class=HTMLResponse)
def poruke(request: Request):
    """A member's thread with the trainer as a page: the bubble's window
    without a script, and the way in from a notification."""
    user, answer = _chat_member(request)
    if answer:
        return answer
    return templates.TemplateResponse(request, "poruke.html", _ctx(request, user, **_chat_view(request, user)))


@app.get("/poruke/nit", response_class=HTMLResponse)
def poruke_nit(request: Request):
    """The bubble's window's insides (fetched when it opens): the thread
    and the box to write in, the page's own partial."""
    user, answer = _chat_member(request)
    if answer:
        return answer
    return _private(templates.TemplateResponse(request, "_chat_panel.html",
                                               _ctx(request, user, **_chat_view(request, user))))


ACTING_WRITES = "Poruku treneru piše član sam."


def _chat_answer(request: Request, error: str | None, ok: str):
    """How a member's send or edit went: JSON to the bubble's window
    (X-Chat: 1), else a redirect back to /poruke saying it."""
    from urllib.parse import quote

    if request.headers.get("x-chat") == "1":
        return _private(JSONResponse({"ok": error is None, "error": error}, status_code=400 if error else 200))
    return RedirectResponse("/poruke?" + ("error=" + quote(error) if error else "ok=" + quote(ok)), status_code=303)


@app.post("/poruke")
def poruke_posalji(request: Request, background: BackgroundTasks, tekst: str = Form("")):
    """A member's message: one a day (db.send_member_message). The bubble's
    window sends it with fetch (X-Chat: 1) and is answered JSON; the page's
    form, a redirect back to it saying how it went. Refused while staff act
    as him.

    The chat's working hours (5.12.2026, the owner): in them, staff's
    devices are told (after the answer: a slow push service holds nobody
    up); outside them the message goes in all the same, nobody is told,
    and the member has the automatic reply (the poruke.away slot, as he
    reads it) in his thread at once."""
    user, answer = _chat_member(request)
    if answer:
        return answer
    error = None
    if _actor(request):
        error = ACTING_WRITES
    else:
        open_now = db.chat_open()
        away = None
        if not open_now:
            away = grammar.gendered(_with_group(db.copy_texts().get("poruke.away", copy.SLOTS["poruke.away"].default),
                                                request), _rod(user))
        try:
            message = db.send_member_message(user.id, tekst, away=away)
        except ValueError as e:
            error = grammar.gendered(str(e), _rod(user))
        else:
            if open_now:
                background.add_task(_tell_staff, user.id, message.id, user.full_name or user.email, message.body)
    return _chat_answer(request, error, "Poruka je poslana.")


@app.post("/poruke/uredi")
def poruke_uredi(request: Request, tekst: str = Form("")):
    """The member changes today's message (5.12.2026, db.edit_member_message:
    until the trainer reads it). Nobody is told of an edit. Refused while
    staff act as him."""
    user, answer = _chat_member(request)
    if answer:
        return answer
    error = None
    if _actor(request):
        error = ACTING_WRITES
    else:
        try:
            db.edit_member_message(user.id, tekst)
        except ValueError as e:
            error = grammar.gendered(str(e), _rod(user))
    return _chat_answer(request, error, "Poruka je uređena.")


def _short(text: str, most: int = 140) -> str:
    """A notification's body: the text on one line, at most `most` characters."""
    body = " ".join(copy.clean(text).split())
    return body[:most] + ("…" if len(body) > most else "")


def _tell_staff(member_id: int, message_id: int, name: str, text: str) -> None:
    """A member's message, in the chat's working hours, to every staff
    device switched on (db.staff_push_devices): who wrote and its first
    words, opening his thread. Since 10.12.2026 (the owner: "yes one
    notification per message is fine") each message its own notification,
    tag "poruka-<member>-<message>": a second no longer takes the first's
    place, so Android's own number on the icon counts them, and staff
    opening his thread close his alone (poruke_clan.html); `badge`, the
    members' unread messages with this one (db.staff_unread), the number an
    iPhone's or a computer's installed app shows (sw.js). A failure is a log
    line."""
    devices = db.staff_push_devices()
    if not devices:
        return
    try:
        reminders.notify(devices, {"title": f"Nova poruka: {name}"[:120], "body": _short(text),
                                   "url": f"/poruke/clan/{member_id}", "tag": f"poruka-{member_id}-{message_id}",
                                   "badge": db.staff_unread()},
                         reminders.TTL_MEMBERSHIP)
    except Exception as e:                               # noqa: BLE001 — a notification never fails the send
        print(f"[push] {type(e).__name__}")


# ---- staff's side: Članovi → Poruke, its three pages (Razgovori, Obavijesti,
# Postavke; since 5.12.2026 the last two, the owner: "in the same tab") ----

@app.get("/poruke/clanovi", response_class=HTMLResponse)
def poruke_clanovi(request: Request):
    """Staff's inbox: every member's thread, the newest message first, its
    unread count, the member's name in his status's colour."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    rows = db.inbox()
    statuses = db.member_statuses(r.member.id for r in rows)
    # "Nova poruka" (5.12.2026, the owner: "Amir … should be able to send a
    # message to anyone at any time"): every member, each a way into his
    # thread, where staff write first (_kao_members: its one read)
    return templates.TemplateResponse(request, "poruke_clanovi.html", _ctx(
        request, user, rows=rows, tz=config.TZ, status_of={r.member.id: _status_of(r.member, statuses) for r in rows},
        members=_kao_members(), poruke_tab="razgovori"))


@app.get("/poruke/clan/{member_id}", response_class=HTMLResponse)
def poruke_clan(request: Request, member_id: int):
    """One member's thread for staff, his messages read as it opens, and
    the reply's box. A member who is no member (staff, or none): 404.
    The owner reads without marking them read (5.12.2026, his: "can you
    mirror the inbox Amir sees … at least for this development phase"):
    the trainer's count, the member's "Pročitano" and his edit stay as
    they were until the trainer opens it."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    member = db.get_user(member_id)
    if member is None or _is_staff(member):
        raise HTTPException(status_code=404)
    owner = _is_owner(user)
    if not owner:
        db.mark_read(member_id, by_staff=True)
    statuses = db.member_statuses([member_id])
    return templates.TemplateResponse(request, "poruke_clan.html", _ctx(
        request, user, member=member, messages=db.thread(member_id), tz=config.TZ, message_max=db.MESSAGE_MAX,
        status=_status_of(member, statuses), owner_reads=owner, poruke_tab="razgovori"))


@app.post("/poruke/clan/{member_id}")
def poruke_odgovor(request: Request, member_id: int, background: BackgroundTasks, tekst: str = Form("")):
    """A staff member's reply: no limit; the member's devices are told
    (a notification, after the answer is sent: a slow push service holds
    nobody up)."""
    from urllib.parse import quote

    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    back = f"/poruke/clan/{member_id}"
    try:
        sent = db.send_staff_message(user.id, member_id, tekst)
    except LookupError:
        raise HTTPException(status_code=404)
    except ValueError as e:
        return RedirectResponse(back + "?error=" + quote(str(e)), status_code=303)
    background.add_task(_tell_member, member_id, sent.id, tekst)
    return RedirectResponse(back + "?ok=" + quote("Odgovor je poslan."), status_code=303)


def _tell_member(member_id: int, message_id: int, text: str) -> None:
    """A staff message's notification to the member's devices (none
    switched on: nothing); a failure is a log line, never an error page.
    "Trener ti je odgovorio" when the member wrote last before it (a
    reply), else "Poruka od trenera" (5.12.2026: staff write first too).
    Since 10.12.2026 each message its own notification, tag
    "poruka-<message>" (a second no longer takes the first's place:
    Android's own number on the icon counts them; his reading closes them,
    base.html), with `badge`, his unread messages with this one
    (db.member_unread), the number an iPhone's installed app shows (sw.js).
    Since 15.12.2026 the title names its writer as his thread does
    (_writer), in words that decline no name and give no verb a gender:
    "Odgovor: Amir" / "Odgovor: Trener Marko" after his own message, else
    "Nova poruka: Amir" / "Nova poruka: Trener Marko"; with no name, the
    two titles of before."""
    devices = db.push_devices_of(member_id)
    if not devices:
        return
    thread = db.thread(member_id)
    talk = [m for m in thread if not m.auto and m.broadcast_id is None]
    reply = len(talk) > 1 and not talk[-2].from_staff
    who = next((_writer(m.sender) for m in thread if m.id == message_id), None)
    if who is None:
        title = "Trener ti je odgovorio" if reply else "Poruka od trenera"
    else:
        word = db.copy_texts().get("poruke.trainer", copy.SLOTS["poruke.trainer"].default)
        title = ("Odgovor: " if reply else "Nova poruka: ") + (f"{word} {who[0]}" if who[1] else who[0])
    try:
        reminders.notify(devices, {"title": title, "body": _short(text), "url": "/poruke",
                                   "tag": f"poruka-{message_id}", "badge": db.member_unread(member_id)},
                         reminders.TTL_MEMBERSHIP)
    except Exception as e:                               # noqa: BLE001 — a notification never fails the reply
        print(f"[push] {type(e).__name__}")


# --- messages to many (5.12.2026) ---
#
# The owner: "Amir (and me for now) should have an option to send a message
# via a push notification to all registered users so that they get a
# notification message. The same message they can read in their own chat as
# well. He should also have an option to send a push notification message to
# only a selected group or a manually selected users. The user groups are the
# same ones we defined before for the search pills filter." One form: a
# chip ticks its group (MEMBER_GROUPS, _member_groups' rule), a name is
# ticked or unticked by hand, a confirm says how many; "Pošalji meni probno"
# shows the notification on the sender's own devices first. Each member gets
# his copy in his thread and, where he switched them on, a notification;
# staff's list of sent ones says on how many phones it landed and how many
# have read it. The inbox lists none of it (db.inbox).

BROADCAST_TITLE = "Poruka od trenera"      # a notification's title, a reminder's kind of words (code)


def _broadcast_page(request: Request, user, tekst: str = "", chosen: set[int] | None = None,
                    error: str | None = None, ok: str | None = None, auto=None, auto_say: tuple | None = None):
    """Obavijesti: the form (its members, the chips with their counts and
    members, those ticked: `chosen`, else the `?grupa=` chip's, else none),
    and the list of sent ones."""
    members = _kao_members()
    chips = [{"key": key, "word": word,
              "ids": [m["user"].id for m in members if key == "svi" or key in m["groups"]]} for key, word in MEMBER_GROUPS]
    if chosen is None:
        asked = request.query_params.get("grupa", "")
        chosen = next((set(c["ids"]) for c in chips if c["key"] == asked), set())
    for chip in chips:
        chip["on"] = bool(chip["ids"]) and set(chip["ids"]) == chosen
    return templates.TemplateResponse(request, "poruke_obavijesti.html", _ctx(
        request, user, members=members, chips=chips, chosen=chosen, tekst=tekst, sent=db.sent_broadcasts(),
        tz=config.TZ, message_max=db.MESSAGE_MAX, poruke_tab="obavijesti", form_error=error, form_ok=ok,
        # the automatic notifications (5.12.2026): as saved, or as typed
        # when a save or a test was refused; its own line (ok, sentence)
        auto=auto or db.push_settings(), auto_say=auto_say, sunday_hours=db.SUNDAY_HOURS,
        expiring_days=db.EXPIRING_DAYS, slots_days=db.SLOTS_DAYS, push_title_max=db.PUSH_TITLE_MAX,
        push_body_max=db.PUSH_BODY_MAX))


def _audience(chosen: set[int], members: list[dict]) -> str:
    """The sent one's "to whom": the group's word when the chosen are
    exactly one group (Svi first), else "Odabrani"."""
    for key, word in MEMBER_GROUPS:
        group = {m["user"].id for m in members if key == "svi" or key in m["groups"]}
        if group and chosen == group:
            return word
    return "Odabrani"


def _ids(values: list[str]) -> set[int]:
    return {int(v) for v in values if v.isdigit()}


@app.get("/poruke/obavijesti", response_class=HTMLResponse)
def poruke_obavijesti(request: Request):
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    return _broadcast_page(request, user)


@app.post("/poruke/obavijesti")
def poruke_obavijest(request: Request, background: BackgroundTasks, tekst: str = Form(""),
                     clan: list[str] = Form([])):
    """Send it (db.send_broadcast), then, after the answer, the
    notifications (_push_broadcast). A refusal draws the form again as it
    was filled."""
    from urllib.parse import quote

    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    members = _kao_members()
    chosen = {m["user"].id for m in members} & _ids(clan)
    try:
        sent, found = db.send_broadcast(user.id, tekst, chosen, _audience(chosen, members))
    except ValueError as e:
        return _broadcast_page(request, user, tekst, _ids(clan), error=str(e))
    background.add_task(_push_broadcast, sent.id, found, sent.body)
    n = len(found)
    return RedirectResponse("/poruke/obavijesti?ok=" + quote(
        f"Obavijest je poslana: {n} {plural(n, 'član', 'člana', 'članova')}."), status_code=303)


def _broadcast_message(text: str, tag: str, badge: int | None = None) -> dict:
    """A message to many as a notification; `badge`, a member's unread
    messages with it (the number on the app's icon: sw.js), on a member's
    own alone (the test to the sender's devices carries none)."""
    message = {"title": BROADCAST_TITLE, "body": _short(text), "url": "/poruke", "tag": tag}
    return message if badge is None else {**message, "badge": badge}


def _push_broadcast(broadcast_id: int, member_ids: list[int], text: str) -> None:
    """Its notification to each member's devices, then on how many members'
    phones it landed (db.set_broadcast_pushed). Since 10.12.2026 each
    member's names his copy in his thread, "poruka-<its id>", as a message
    from the trainer does (_tell_member: his reading closes it), and
    carries his unread messages with it (db.broadcast_copies, one read for
    all). One member's failure is a log line and stops nobody else's."""
    devices = db.push_devices()
    copies = db.broadcast_copies(broadcast_id)
    landed = 0
    for uid in member_ids:
        if uid not in devices or uid not in copies:
            continue
        copy_id, unread = copies[uid]
        try:
            landed += bool(reminders.notify(devices[uid], _broadcast_message(text, f"poruka-{copy_id}", unread),
                                            reminders.TTL_MEMBERSHIP))
        except Exception as e:                           # noqa: BLE001 — one member never stops the rest
            print(f"[push] {type(e).__name__}")
    db.set_broadcast_pushed(broadcast_id, landed)


NO_OWN_DEVICE = "Na tvom računu obavijesti nisu uključene: uključi ih pod Postavke, na ovom uređaju."


@app.post("/poruke/obavijesti/proba")
def poruke_obavijest_proba(request: Request, tekst: str = Form(""), clan: list[str] = Form([])):
    """"Pošalji meni probno": the notification as members would get it, to
    the sender's own devices alone; nothing stored. The form's script asks
    with fetch (X-Proba: 1, JSON); without it the form is drawn again as
    filled, saying how it went."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    error = ok = None
    try:
        text = db.message_text(tekst)
    except ValueError as e:
        error = str(e)
    else:
        devices = db.push_devices_of(user.id)
        if not devices:
            error = NO_OWN_DEVICE
        elif reminders.notify(devices, _broadcast_message(text, "obavijest-proba"), reminders.TTL_TEST):
            ok = "Probna obavijest je poslana na tvoje uređaje."
        else:
            error = "Slanje nije uspjelo. Pokušaj ponovno."
    if request.headers.get("x-proba") == "1":
        return _private(JSONResponse({"ok": error is None, "say": error or ok}))
    return _broadcast_page(request, user, tekst, _ids(clan), error=error, ok=ok)


# --- the automatic notifications (5.12.2026) ---
#
# The owner: "Can we have a section in the "poruke" tab where Amir can turn
# on/control the automated push notifications. He needs one going to users
# for which the subscription is running out and a second one on Sundays as a
# reminder to everyone to remember to book their training time slots." A
# card on Obavijesti (db.push_settings; reminders.py sends them). Since the
# same evening each reminder's email is switched on it too, beside its
# notification, and the termini that run out are a row of their own.

AUTO_FLAGS = ("expiring_on", "expiring_email_on", "slots_on", "slots_email_on", "grace_on", "termin_on",
              "termin_email_on", "sunday_on", "sunday_skip_booked")


def _auto_form(form):
    """The card's form as settings (a box not ticked is off; a number that
    is none stays as typed for the refusal to name)."""
    from types import SimpleNamespace

    def num(key: str, default: int) -> int:
        try:
            return int(str(form.get(key, default)))
        except ValueError:
            return -1
    return SimpleNamespace(**{k: form.get(k) == "1" for k in AUTO_FLAGS},
                           expiring_days=num("expiring_days", 3), slots_days=num("slots_days", 7),
                           sunday_hour=num("sunday_hour", 18),
                           sunday_title=str(form.get("sunday_title", ""))[:200],
                           sunday_body=str(form.get("sunday_body", ""))[:600])


@app.post("/poruke/automatske")
async def poruke_automatske(request: Request):
    """Save the card (db.set_push_settings): every setting at once. A
    refusal draws the page again as typed, its sentence on the card."""
    form = await request.form()
    return await run_in_threadpool(_save_auto, request, form)


def _save_auto(request: Request, form):
    from urllib.parse import quote

    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    auto = _auto_form(form)
    try:
        db.set_push_settings(vars(auto), user.id)
    except ValueError as e:
        return _broadcast_page(request, user, auto=auto, auto_say=(False, str(e)))
    return RedirectResponse("/poruke/obavijesti?ok=" + quote("Automatske obavijesti su spremljene.") + "#automatske",
                            status_code=303)


@app.post("/poruke/automatske/proba")
async def poruke_automatske_proba(request: Request):
    """The Sunday reminder as typed, to the sender's own devices alone,
    nothing saved: JSON for the card's script (X-Proba: 1), else the page
    again as typed."""
    form = await request.form()
    return await run_in_threadpool(_auto_trial, request, form)


def _auto_trial(request: Request, form):
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    auto = _auto_form(form)
    title, body = " ".join(auto.sunday_title.split()), copy.clean(auto.sunday_body)
    if not title or not body:
        said = (False, db.NO_PUSH_WORDS)
    elif len(title) > db.PUSH_TITLE_MAX or len(body) > db.PUSH_BODY_MAX:
        said = (False, db.LONG_PUSH_WORDS)
    else:
        devices = db.push_devices_of(user.id)
        if not devices:
            said = (False, NO_OWN_DEVICE)
        elif reminders.notify(devices, reminders.sunday_message(title, body), reminders.TTL_TEST):
            said = (True, "Probna obavijest je poslana na tvoje uređaje.")
        else:
            said = (False, "Slanje nije uspjelo. Pokušaj ponovno.")
    if request.headers.get("x-proba") == "1":
        return _private(JSONResponse({"ok": said[0], "say": said[1]}))
    return _broadcast_page(request, user, auto=auto, auto_say=said)


# --- the chat's working hours and staff's notifications (5.12.2026) ---

def _hours_rows(hours: dict[int, list]) -> list[dict]:
    """Postavke's seven rows: each day's name, whether it has hours, and
    its shifts' "from" and "until" as the time fields take them ("07:00"),
    the second's empty for a day with one."""
    def hm(spans: list, n: int, i: int) -> str:
        return spans[n][i].strftime("%H:%M") if len(spans) > n else ""

    return [{"day": d, "name": DAY_WEEKDAYS[d], "on": d in hours,
             "opens": hm(hours.get(d, []), 0, 0), "closes": hm(hours.get(d, []), 0, 1),
             "opens2": hm(hours.get(d, []), 1, 0), "closes2": hm(hours.get(d, []), 1, 1)} for d in range(7)]


def _settings_page(request: Request, user, rows: list[dict] | None = None, error: str | None = None):
    hours = db.chat_hours()
    return templates.TemplateResponse(request, "poruke_postavke.html", _ctx(
        request, user, hours=rows or _hours_rows(hours), open_now=db.chat_open(), push_key=db.push_keys().public,
        poruke_tab="postavke", form_error=error))


@app.get("/poruke/postavke", response_class=HTMLResponse)
def poruke_postavke(request: Request):
    """Postavke: the chat's working hours (the owner: "a place where Amir
    can define what working hours are for the chat"), the automatic reply's
    text (the slot, edited in place), and this device's notifications of a
    member's message (the profile's card and script, staff's words)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    return _settings_page(request, user)


@app.post("/poruke/postavke")
async def poruke_postavke_spremi(request: Request):
    """The hours as posted: `dan` each day ticked, `od<d>` and `do<d>` its
    times ("HH:MM"), `od2_<d>` and `do2_<d>` its second shift's (both
    empty: none). A day ticked without its first shift's two, with one of
    the second's alone, an end not after its start, or a second shift that
    starts before the first ends, refuses the whole form, drawn again as
    typed. The form is
    read here, on the event loop (its fields are named by the day), the
    rest in the thread pool (_save_hours), as the profile's save."""
    form = await request.form()
    return await run_in_threadpool(_save_hours, request, form)


def _save_hours(request: Request, form):
    """POST /poruke/postavke after its form is read."""
    from urllib.parse import quote

    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    ticked = _ids(form.getlist("dan"))
    rows = [{"day": d, "name": DAY_WEEKDAYS[d], "on": d in ticked, "opens": str(form.get(f"od{d}", ""))[:5],
             "closes": str(form.get(f"do{d}", ""))[:5], "opens2": str(form.get(f"od2_{d}", ""))[:5],
             "closes2": str(form.get(f"do2_{d}", ""))[:5]} for d in range(7)]

    def hm(text: str):
        return datetime.strptime(text, "%H:%M").time()

    hours, error = {}, None
    for row in rows:
        if not row["on"]:
            continue
        day = row["name"].capitalize()
        try:
            spans = [(hm(row["opens"]), hm(row["closes"]))]
        except ValueError:
            error = db.NO_HOURS.format(day=day)
            break
        if row["opens2"] or row["closes2"]:
            try:
                spans.append((hm(row["opens2"]), hm(row["closes2"])))
            except ValueError:
                error = db.NO_SECOND.format(day=day)
                break
        hours[row["day"]] = spans
    if error is None:
        try:
            db.set_chat_hours(hours)
        except ValueError as e:
            error = str(e)
    if error:
        return _settings_page(request, user, rows, error)
    return RedirectResponse("/poruke/postavke?ok=" + quote("Radno vrijeme je spremljeno."), status_code=303)


@app.post("/upitnik/odgodi")
def upitnik_odgodi(request: Request):
    """The raspored card's "Podsjeti me za mjesec dana" (1.12.2026): it asks
    again a month from today (db.postpone_upitnik). The member's own to
    press: staff acting as him are refused, or his reminder would be put
    off without him. Nothing else takes the card away but the filled
    questionnaire."""
    from urllib.parse import quote

    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if _actor(request):
        return RedirectResponse("/raspored?error=" + quote("Podsjetnik odgađa član sam."), status_code=303)
    if not _can_edit_copy(user):
        until = db.postpone_upitnik(user.id, config.today())
        return RedirectResponse("/raspored?ok=" + quote(f"Podsjetit ćemo te {until:%-d.%-m.%Y.}"), status_code=303)
    return RedirectResponse("/raspored", status_code=303)


# ---------- the upitnik's questions: added, set, moved, deleted (their texts: POST /copy/{key}) ----------
# The editor's controls in edit mode on /upitnik (the trainer, the owner).
# "nova" is declared before "{question_id}": a path parameter that fails
# its int is a 422, never the next route.

@app.post("/upitnik/pitanje/nova")
def upitnik_pitanje_nova(request: Request):
    """The editor's "+ Dodaj pitanje" (edit mode, a plain form): a new
    question after the last one, a scale in part 2 that scores nothing,
    shown, with placeholder texts to retype in place (copy.UPITNIK_BLANK).
    Back to it on /upitnik; at the cap with a sentence why."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    question = db.add_upitnik_question(user.id)
    if question is None:
        return RedirectResponse(f"/upitnik?error=Najviše+{db.MAX_UPITNIK_QUESTIONS}+pitanja.", status_code=303)
    return RedirectResponse(f"/upitnik#step-q{question.id}", status_code=303)


@app.post("/upitnik/pitanje/{question_id}")
async def upitnik_pitanje(request: Request, question_id: int):
    """A question's settings, as the editor's controls post them at a
    change (fetch, JSON back, as POST /copy/{key}): part ("1"–"4"), kind
    (choice, multi, scale, yesno, text), scoring ("", baza, navike: a
    scale's), role ("", pain: a scale, injuries: a yes / no; taking one
    another question holds takes it from that one), shown ("on" / "off"),
    and since 27.10.2026 its "Pita se", two fields posted together:
    parent_id (an earlier question's id) and condition (the answer to it
    that asks this one: "yes" / "no", an option's text, ">=N"), both empty
    for always. The rules are qmt.upitnik.settings' and
    qmt.upitnik.condition's (the question before it, no circle, an answer
    it can give), their sentence the 400's error; a question that is not
    there is a 404. The answer is the row's settings as stored ("on": its
    switch, as a flag's answer says it). The form is read first, on the
    event loop, and the rest in the thread pool (29.11.2026:
    _upitnik_pitanje)."""
    form = await request.form()
    return await run_in_threadpool(_upitnik_pitanje, request, form, question_id)


def _upitnik_pitanje(request: Request, form, question_id: int):
    """POST /upitnik/pitanje/{id} after its form is read (upitnik_pitanje)."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    changes = {key: value for key, value in form.items() if isinstance(value, str)}
    try:
        q = db.set_upitnik_question(question_id, changes, user.id)
    except LookupError:
        return JSONResponse({"ok": False, "error": "Nepoznato pitanje."}, status_code=404)
    except ValueError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    return JSONResponse({"ok": True, "id": q.id, "part": q.part, "kind": q.kind, "scoring": q.scoring,
                         "role": q.role, "shown": q.shown, "on": q.shown, "parent_id": q.parent_id,
                         "condition": q.condition, "audience": q.audience})


@app.post("/upitnik/pitanje/{question_id}/pomak")
def upitnik_pitanje_pomak(request: Request, question_id: int, smjer: str = Form("")):
    """The editor's ↑ / ↓ (edit mode, a plain form): the question trades
    places with the one before it (smjer=gore) or after it (dolje), in the
    order of every question, the hidden too. Back to it on /upitnik; at
    either end nothing moves. A move that would put a question before the
    one it is asked after (27.10.2026) is refused: back to the top of the
    page, where the sentence shows ("Potpitanje ne može ići ispred svog
    pitanja."; his page says it at the press already, data-refuse)."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    try:
        db.move_upitnik_question(question_id, smjer, user.id)
    except ValueError as e:
        from urllib.parse import quote
        return RedirectResponse("/upitnik?error=" + quote(str(e)), status_code=303)
    return RedirectResponse(f"/upitnik#step-q{question_id}", status_code=303)


@app.post("/upitnik/pitanje/{question_id}/obrisi")
def upitnik_pitanje_obrisi(request: Request, question_id: int):
    """The editor's "Obriši pitanje" (edit mode, a plain form the pill sends
    at its second tap): the question goes; the answers clients gave it stay
    (the karton prints them under "(pitanje uklonjeno)"). Back to /upitnik,
    at the question that was before it (the first one, when it was first).
    A question already gone is nothing to do."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    ids = [q.id for q in db.upitnik_questions()]
    near = None
    if question_id in ids:
        i = ids.index(question_id)
        rest = ids[:i] + ids[i + 1:]
        near = rest[max(i - 1, 0)] if rest else None
    db.delete_upitnik_question(question_id)
    return RedirectResponse("/upitnik" + (f"#step-q{near}" if near else ""), status_code=303)


@app.post("/karton/absent/{session_id}")
def karton_absent(request: Request, session_id: int):
    """"Nisam bio/la" — recorded against this client only; the termin itself is
    shared and stays as it was."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    try:
        db.mark_session_absent(user.id, session_id)
    except db.BookingError as e:
        from urllib.parse import quote
        return RedirectResponse(f"/karton?error={quote(str(e))}", status_code=303)
    return RedirectResponse("/karton?ok=Zabilježeno+—+nisi+bio/la+na+terminu.",
                            status_code=303)


@app.post("/karton/log/{log_id}/edit")
def karton_log_edit(request: Request, log_id: int, effort: int = Form(...),
                    feeling: str = Form(""), note: str = Form(""), day: str | None = Form(None)):
    """The client corrects their own osvrt — same fields, same rules as
    writing it was: a TrainingLog row of the plain form of 23.11.2026 (none
    is made since 26.11.2026, build 3), its napor, osjećaj and komentar; its
    exercises are read only since then. A training outside a termin's date
    may move too (`day`, db.read_day: the form of such a row posts it), a
    termin's never (db.update_training_log keeps it). A refusal changes
    nothing and says why."""
    from urllib.parse import quote

    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if not 1 <= effort <= 10 or (feeling and feeling not in FEELING_LABELS):
        return RedirectResponse("/karton?error=Neispravan+osvrt.", status_code=303)
    try:
        when = None if day is None else db.read_day(day)
        saved = db.update_training_log(log_id, user.id, effort, feeling or None, note.strip(), day=when)
    except ValueError as e:
        return RedirectResponse(f"/karton?error={quote(str(e))}", status_code=303)
    if not saved:
        return RedirectResponse("/karton?error=Zapis+ne+postoji.", status_code=303)
    return RedirectResponse(f"/karton?ok=Osvrt+je+spremljen.#log-{log_id}", status_code=303)


@app.post("/karton/log/{log_id}/delete")
def karton_log_delete(request: Request, log_id: int):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if not db.delete_training_log(log_id, user.id):
        raise HTTPException(status_code=404)
    return RedirectResponse("/karton?ok=Zapis+je+obrisan.", status_code=303)


# ---------- the karton's body and photos (23.11.2026, Amir's karton, part 2) ----------
#
# The member's own: his weight on a day, his limitations and pains, a photo
# of a month. Each route writes for the member logged in and comes back to
# its card on /karton (#masa, #ogranicenja, #napredak) with what happened;
# a refusal stores nothing and says why. A delete matches his own rows only
# (another member's id is 404).

def _karton_back(card: str, error: str | None = None, ok: str | None = None) -> RedirectResponse:
    from urllib.parse import quote

    query = f"error={quote(error)}" if error else f"ok={quote(ok or '')}"
    return RedirectResponse(f"/karton?{query}#{card}", status_code=303)


def _may_upload(request: Request, user) -> bool:
    """Whether `user` (current_user's: the member while staff act as him)
    may add a file to his karton (6.12.2026, the owner: "1) yes"; the second
    security review: with sign-up open to anyone, anyone could keep files
    on the studio's storage): staff on their own karton, staff acting as a
    member whatever his plans, and a member who has had a plan, running or
    lapsed (db.may_upload's rule: a membership row at all), read from the
    rows this request holds of him (_member_plans: the karton's page reads
    them once, and asks no more). One rule for the three routes that store
    a file and the karton's page, which offers no upload to one who may
    not; the body guard asks db.may_upload of the session's own account
    (_sends_files)."""
    return _actor(request) is not None or _is_staff(user) or bool(_member_plans(request, user))


def _spool_upload(upload: UploadFile, raw: Path) -> bool:
    """An upload spooled to `raw` in 1 MB chunks, to IMAGE_MB (15) at most:
    False as soon as it is bigger (the cap trips before Pillow reads a byte,
    let alone storage; the caller's temp dir takes what was written). The
    karton's monthly photo and its documents (25.11.2026)."""
    total = 0
    with raw.open("wb") as f:
        while chunk := upload.file.read(1 << 20):
            total += len(chunk)
            if total > IMAGE_MB * 1024 * 1024:
                return False
            f.write(chunk)
    return True


# A karton document (25.11.2026, Amir: "U ograničenja i bolovi treba dodati
# mogućnost da se doda slika ili pdf … tjelesna kompozicija gdje opet mogu
# dodati pdf ili sliku"): a PDF, kept as it came, or an image, shrunk as the
# photos are but to a larger side, so a photographed printout stays legible.
DOC_PX = 2400
_DOC_SUFFIXES = (".pdf",) + _IMAGE_SUFFIXES
_DOC_UNSUPPORTED = "Nepodržan format — dozvoljeno: pdf, jpg, png, webp."
# what /media serves a member's file as, by its stored name's extension
_MEMBER_FILE_TYPES = {".pdf": "application/pdf", ".jpg": "image/jpeg"}


def _store_document(upload: UploadFile | None, stem: str) -> str | None:
    """A karton document stored (25.11.2026): its new name, `stem` and a
    random part (nalaz-<user id>-<hex>.<ext> under the limitations,
    sastav-<user id>-<YYYYMMDD>-<hex>.<ext> for an entry of "Tjelesna
    kompozicija"); None when no file came (none chosen: its name empty).
    A PDF by its name (.pdf) AND its first bytes (%PDF-), stored as it is
    (application/pdf); an image by its name (jpg / png / webp) and by what
    Pillow finds, shrunk to DOC_PX (_shrink_image: upright, no EXIF) and
    stored as .jpg (image/jpeg); at most IMAGE_MB (_spool_upload). ValueError
    with the sentence to show: another format, a fake PDF, an image Pillow
    cannot read ("Nepodržan format — dozvoljeno: pdf, jpg, png, webp."), one
    too big, an image of too many pixels (ImageTooBig's sentence,
    29.11.2026; a PNG's or a WebP's its own since 6.12.2026); nothing is
    stored then."""
    if upload is None or not (upload.filename or "").strip():
        return None
    import secrets
    import tempfile

    suffix = Path(upload.filename.replace("\\", "/")).suffix.lower()
    if suffix not in _DOC_SUFFIXES:
        raise ValueError(_DOC_UNSUPPORTED)
    with tempfile.TemporaryDirectory() as tmp:       # whatever is left in it goes, a refusal's bytes too
        raw = Path(tmp) / "upload"
        if not _spool_upload(upload, raw):
            raise ValueError(f"Dokument je veći od {IMAGE_MB} MB.")
        if suffix == ".pdf":
            with raw.open("rb") as f:
                if f.read(5) != b"%PDF-":                 # a file of another kind renamed
                    raise ValueError(_DOC_UNSUPPORTED)
            name, path, kind = f"{stem}-{secrets.token_hex(8)}.pdf", raw, "application/pdf"
        else:
            path = Path(tmp) / "dokument.jpg"
            try:
                path.write_bytes(_shrink_image(raw, DOC_PX))
            except ImageTooBig as e:
                raise ValueError(str(e)) from None
            except ValueError:
                raise ValueError(_DOC_UNSUPPORTED) from None
            name, kind = f"{stem}-{secrets.token_hex(8)}.jpg", "image/jpeg"
        storage.save(name, path, kind)
    return name


def _saved_body(height: bool, mass: bool, doc: bool) -> str:
    """What the body card's form saved, said: "Visina je spremljena.",
    "Masa i dokument su spremljeni.", "Visina, masa i dokument su
    spremljeni." (the plural masculine once the document is in it)."""
    words = [w for w, did in (("visina", height), ("masa", mass), ("dokument", doc)) if did]
    if len(words) == 1:
        said, verb = words[0], "je spremljen" if doc else "je spremljena"
    else:
        said, verb = ", ".join(words[:-1]) + " i " + words[-1], "su spremljeni" if doc else "su spremljene"
    return f"{said[0].upper()}{said[1:]} {verb}."


@app.post("/karton/masa")
def karton_weight(request: Request, kg: str = Form(""), day: str = Form(""), visina: str = Form(""),
                  visina_polje: str = Form(""), dokument: UploadFile | None = File(None)):
    """The member's "Tjelesna kompozicija" form (multipart since
    25.11.2026). An entry on a day: a mass, kg 20–300 in steps of 0.1,
    "82,5" or "82.5" (db.read_weight: "Neispravna masa."), a document
    (_store_document: a PDF or an image, sastav-<id>-<YYYYMMDD>-<hex>, its
    link named by the upload's own name), or both; the day not in the
    future, not before 2020 (db.read_day: "Neispravan datum."). A second
    save that day replaces what it gives and keeps what it does not
    (db.set_weight), a document replaced deleted from storage. And since
    6.12.2026 the height, in the same form (the owner: "height should be
    input on the press of the same button as weight"; its own toggle and
    POST /karton/visina from 26.11.2026): the field comes filled with the
    stored one, whole centimetres 100–250 (db.read_height: "Neispravna
    visina."), emptied to clear it; a form without the field (a page drawn
    before it) leaves the height as it is. The field's presence is the
    hidden visina_polje=1 beside it: FastAPI reads an emptied field as one
    not sent, so the field alone could not tell "cleared" from "not on the
    page". Nothing new at all (no mass, no
    document, the height as stored): "Upiši masu ili dodaj dokument.". A
    refusal stores nothing: every field is read before anything is saved,
    and the entry (which can still fail, its account gone) before the
    height. Since 6.12.2026 a document for a day whose entry holds none,
    past db.MAX_WEIGHT_FILES (60) of his, is refused before a byte is
    stored (db.weight_files_full; db.set_weight holds it under the lock):
    "Najviše 60 dokumenata — obriši neki stariji pa dodaj novi.". And a
    document only from one who may upload (_may_upload, the same day: a
    member who has had a plan, staff): "Dokumente i fotografije možeš
    dodavati kad imaš članarinu."; a mass or the height alone, anyone."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    try:
        height = db.read_height(visina) if visina_polje == "1" else user.height_cm
        mass = db.read_weight(kg) if kg.strip() else None
        has_doc = dokument is not None and bool((dokument.filename or "").strip())
        entry = mass is not None or has_doc
        if not entry and height == user.height_cm:
            raise ValueError(db.NO_MASS_NOR_FILE)
        on = db.read_day(day) if entry else None
        if has_doc and not _may_upload(request, user):           # a mass or the height alone stays open
            raise ValueError(db.UPLOADS_NEED_PLAN)
        if has_doc and db.weight_files_full(user.id, on):        # said before a byte is stored
            raise ValueError(db.TOO_MANY_WEIGHT_FILES)
        name = _store_document(dokument, f"sastav-{user.id}-{on:%Y%m%d}") if has_doc else None
    except ValueError as e:
        return _karton_back("masa", error=str(e))
    if entry:
        try:
            old = db.set_weight(user.id, on, mass, file=name,
                                file_name=db.doc_name("", dokument.filename) if name else "")
        except (ValueError, LookupError) as e:           # the account went while its file went up
            if name:
                storage.delete(name)
            if isinstance(e, LookupError):
                return RedirectResponse("/login", status_code=303)
            return _karton_back("masa", error=str(e))
        if old:
            storage.delete(old)
    moved = height != user.height_cm
    if moved and not db.set_height(user.id, height):
        return RedirectResponse("/login", status_code=303)
    return _karton_back("masa", ok=_saved_body(moved, mass is not None, bool(name)))


@app.post("/karton/masa/{weight_id}/obrisi")
def karton_weight_delete(request: Request, weight_id: int):
    """An entry of the member's own taken out of his history (its ✕ asks
    first): the row, then its document's file; another member's, or one
    gone, is 404."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    name = db.delete_weight(weight_id, user.id)
    if name is None:
        raise HTTPException(status_code=404)
    if name:
        storage.delete(name)
    return _karton_back("masa", ok="Unos je obrisan.")


@app.post("/karton/ogranicenja")
def karton_limitations(request: Request, text: str = Form("")):
    """The member's limitations and pains, his own text (the card's Uredi):
    cleaned as copy is, at most 2000 characters (db.set_limitations:
    "Najviše 2000 znakova."), empty for none. The trainer reads it on
    /karton/{id}, flagged when it is not empty."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    try:
        db.set_limitations(user.id, text)
    except ValueError as e:
        return _karton_back("ogranicenja", error=str(e))
    except LookupError:
        return RedirectResponse("/login", status_code=303)
    return _karton_back("ogranicenja", ok="Ograničenja su spremljena.")


@app.post("/karton/ogranicenja/dokument")
def karton_limitation_doc(request: Request, naziv: str = Form(""), dokument: UploadFile | None = File(None)):
    """A document under the member's limitations (25.11.2026; the card's
    "Dodaj dokument", multipart): the file (_store_document: a PDF or an
    image, nalaz-<user id>-<hex>), and the name its list shows, "Naziv
    (neobavezno)", 80 characters, or the upload's own name, or "Dokument"
    (db.doc_name). At most ten (db.add_limitation_file: "Najviše 10
    dokumenata."). Since 6.12.2026 only from one who may upload
    (_may_upload: a member who has had a plan, staff). A refusal stores
    nothing and says why; the flash names no file."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if not _may_upload(request, user):                                   # 6.12.2026: a member who has had a plan
        return _karton_back("ogranicenja", error=db.UPLOADS_NEED_PLAN)
    if len(db.limitation_files(user.id)) >= db.MAX_LIMITATION_FILES:      # said before a byte is stored
        return _karton_back("ogranicenja", error=db.TOO_MANY_FILES)
    try:
        name = _store_document(dokument, f"nalaz-{user.id}")
        if name is None:
            raise ValueError(_DOC_UNSUPPORTED)
    except ValueError as e:
        return _karton_back("ogranicenja", error=str(e))
    try:
        db.add_limitation_file(user.id, name, db.doc_name(naziv, dokument.filename))
    except (ValueError, LookupError) as e:               # the tenth went in meanwhile, or the account went
        storage.delete(name)
        if isinstance(e, LookupError):
            return RedirectResponse("/login", status_code=303)
        return _karton_back("ogranicenja", error=str(e))
    return _karton_back("ogranicenja", ok="Dokument je spremljen.")


@app.post("/karton/ogranicenja/dokument/{file_id}/obrisi")
def karton_limitation_doc_delete(request: Request, file_id: int):
    """A document of the member's own deleted (its ✕ asks first): the row,
    then its file; another member's, or one gone, is 404."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    name = db.delete_limitation_file(file_id, user.id)
    if name is None:
        raise HTTPException(status_code=404)
    storage.delete(name)
    return _karton_back("ogranicenja", ok="Dokument je obrisan.")


@app.post("/karton/slika")
def karton_photo(request: Request, mjesec: str = Form(""), slika: UploadFile | None = File(None)):
    """A member's photo of a month (the photo card's form, multipart): the
    month it is OF, this one or one of the eleven before it (db.read_month:
    "Neispravan mjesec."), and the file, jpg / png / webp by its name and by
    what Pillow finds in it, at most IMAGE_MB (15) MB, spooled as an
    announcement's photo is, then _shrink_image's (upright, 1600 px on its
    long side at most, a progressive JPEG with no EXIF), stored as
    napredak-<user id>-<YYYYMM>-<hex>.jpg. One a month: a photo that month
    had is replaced (db.set_photo) and its file deleted once no row names
    it. Served by /media to the member and staff only. Since 6.12.2026 only
    from one who may upload (_may_upload: a member who has had a plan,
    staff)."""
    import secrets
    import tempfile

    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if not _may_upload(request, user):                                   # 6.12.2026: a member who has had a plan
        return _karton_back("napredak", error=db.UPLOADS_NEED_PLAN)
    try:
        month = db.read_month(mjesec)
    except ValueError as e:
        return _karton_back("napredak", error=str(e))
    if slika is None or Path(slika.filename or "").suffix.lower() not in _IMAGE_SUFFIXES:
        return _karton_back("napredak", error=_IMAGE_UNSUPPORTED)
    with tempfile.TemporaryDirectory() as tmp:       # whatever is left in it goes, a refusal's bytes too
        raw, out = Path(tmp) / "upload", Path(tmp) / "slika.jpg"
        # spooled in 1 MB chunks to the cap, as copy_image_upload does
        if not _spool_upload(slika, raw):
            return _karton_back("napredak", error=f"Slika je veća od {IMAGE_MB} MB.")
        try:
            out.write_bytes(_shrink_image(raw))
        except ImageTooBig as e:
            return _karton_back("napredak", error=str(e))
        except ValueError:
            return _karton_back("napredak", error=_IMAGE_UNSUPPORTED)
        name = f"napredak-{user.id}-{month:%Y%m}-{secrets.token_hex(8)}.jpg"
        storage.save(name, out, "image/jpeg")
    try:
        old = db.set_photo(user.id, month, name)
    except LookupError:                                  # the account went while its photo went up
        storage.delete(name)
        return RedirectResponse("/login", status_code=303)
    if old:
        storage.delete(old)
    return _karton_back("napredak", ok="Fotografija je spremljena.")


@app.post("/karton/slika/{photo_id}/obrisi")
def karton_photo_delete(request: Request, photo_id: int):
    """A photo of the member's own deleted (its ✕ asks first): the row,
    then its file; another member's, or one gone, is 404."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    name = db.delete_photo(photo_id, user.id)
    if name is None:
        raise HTTPException(status_code=404)
    storage.delete(name)
    return _karton_back("napredak", ok="Fotografija je obrisana.")


# ---------- the gym training (26.11.2026, build 3; since 27.11.2026 blocks, at /dvoranski) ----------
#
# roadmap/2026-11-26-gym-training-plan.md, build 3; the owner: "I would
# remove the 'dodaj trening' and automatically add the training with its
# title already after a user booked it" … "The training should have a date
# and time written on it so that there is no confusion which training they
# edit." Since 27.11.2026 (build 1 of roadmap/2026-11-27-dvoranski-treninzi-
# plan.md; the owner: "A gym training consists of 'Stanica' and 'Kružni
# set'"; "not static: the online player's layout") a member's training
# (models.GymTraining) is a row of blocks on ONE page in the player's layout
# (karton_trening.html, /dvoranski/trening/<id>): the segmented strip, "←
# Natrag", the clock from the first tick, "Završi trening"; the head; the
# block on screen as the main card (?blok=<id>: by default the first not
# done; every one done, the "what next" card; none at all, the template
# chooser); the overview of every block (#pregled), its end "+ Stanica" and
# "+ Kružni set"; the foot. A Stanica is its one exercise: empty, ONE form
# (the exercise and what is asked) and "Kreni"; started, its set table, a
# tick per set that saves (rule 4, a fetch POST, JSON back) and starts the
# pause bar, its rating, "Nastavi trening" (the next block not done) and
# "Završi trening". A Kružni set is set up (its rows, Krugova, the pause
# after a Krug; "Kreni" opens Krug 1), then done a Krug at a time, each Krug
# one form ("Krug 2 odrađen"), a saved one corrected during the pause
# ("Spremi izmjene"). The routes are the effective user's own (current_user:
# the member, staff acting as him too): another member's training is 404.
# Every write asks db.gym_can_write, `staff` being app._actor; a refused one
# changes nothing and says so in the main card. The old addresses
# (/karton/termin/<id>/trening, /karton/trening/<id> and its osvrt) lead
# here, query kept; their writes went. Since build 2 (27.11.2026) the pages
# hang under the tab "Dvoranski treninzi" (GET /dvoranski, below): its tab
# lit, "← Natrag" to it (the karton's diary row for a viewer with no tab),
# and a training outside a termin made there (POST /dvoranski/trening; the
# Karton's own form, POST /karton/trening, went).

# the end of a training's window as its state line says it: "do četvrtka 26.11. u ponoć"
WEEKDAYS_GEN = ("ponedjeljka", "utorka", "srijede", "četvrtka", "petka", "subote", "nedjelje")
GYM_SAVED = "Spremljeno."
# a tick on a row that holds no number (an exercise asked nothing: its
# inputs start empty): refused, so that a tick shown is always a set saved
GYM_EMPTY_ROW = "Upiši broj pa označi seriju."
# the clock shows while the training's first tick is at most this old
GYM_CLOCK_HOURS = 4


def _gym_staff(request: Request) -> bool:
    """Staff acting as the member (rule 1: they write at any time). Never
    in the tablet's lock (17.12.2026): there the member writes himself, with
    his own rights (rule 1's window; rule 15's staff-only parts closed)."""
    return _actor(request) is not None and not _locked(request)


def _window_termin(request: Request) -> int | None:
    """The termin of a view in its window (17.12.2026: as_scope "termin"),
    while staff act as its member; else None."""
    termin = request.session.get("as_termin")
    if request.session.get("as_scope") != "termin" or not isinstance(termin, int) or _acting(request) is None:
        return None
    return termin


def _gym_diary_back(request: Request, t, saved: bool = False) -> str | None:
    """Where "← Natrag" on a training's page and the save of its osvrt lead
    staff acting as the member when the training is not his to write right
    now (db.gym_can_write as his: a termin's before its window or after it):
    his karton's diary row, the way they came in. The owner, 7.12.2026:
    "The admin can open the training only through the karton calendar and
    change it there."; his tab does not list such a training for staff since
    then, so the tab would be the wrong way back. The row: the training's
    own ("/karton#gt-<id>") once it holds anything or when it has no termin,
    else its termin's ("/karton#s-<session id>"), as the way back of a
    member with no tab names it; `saved`, its osvrt just saved, it holds
    something now: its own row, "Trening je spremljen." with it. None for
    anyone else, and for staff on a training open to him: their way back as
    it was (the tab, or the karton for a member who has no tab)."""
    from urllib.parse import quote

    if not _gym_staff(request) or db.gym_can_write(t):
        return None
    if saved:
        return f"/karton?ok={quote('Trening je spremljen.')}#gt-{t.id}"
    return f"/karton#{'gt-%d' % t.id if t.holds_anything or t.session_id is None else 's-%d' % t.session_id}"


def _gym_last_day(staff: bool) -> date:
    """The last day a training outside a termin may be given (its form's
    date `max`, db.read_day's `ahead`): today for the member (and staff's
    own), for staff acting as the member GYM_PLAN_DAYS ahead (28.11.2026:
    they plan his training)."""
    return config.today() + timedelta(days=db.GYM_PLAN_DAYS if staff else 0)


def _gym_plans(user_id: int) -> list[tuple[str, str]]:
    """The member's running gym plans a training staff add outside a termin
    may count against (28.11.2026), in SESSION_KINDS' order: (its key, its
    words on the form: its PLAN_LABELS name, a tiered one's count in the
    cycle that holds today, db.cycle_usage: "Grupni trening · 3 od 8 u ovom
    ciklusu", one held by termini what is left of them: "Reformer · još 3
    termina")."""
    today = config.today()
    held = {m.plan: m for m in db.memberships_for(user_id) if m.is_active(today)}
    out = []
    for kind in SESSION_KINDS:
        if kind in held:
            m = held[kind]
            usage = None if m.per_slot else db.cycle_usage(user_id, kind)
            left = m.slots_left(today) if m.per_slot else 0
            count = (f" · još {left} {_termin(left)}" if m.per_slot
                     else f" · {usage['used']} od {usage['quota']} u ovom ciklusu" if usage else "")
            out.append((kind, PLAN_LABELS[kind] + count))
    return out


def _gym_at(g) -> datetime:
    """When a training outside a termin is, as the tab orders its cards
    (28.11.2026): its start when it has one, else its day's start."""
    if g.starts_at is not None:
        return g.starts_at.astimezone(config.TZ)
    return datetime.combine(g.held_on, datetime.min.time(), tzinfo=config.TZ)


def _gym_of(request: Request, training_id: int):
    """(the effective user, his training) for a route; (None, None) for a
    guest; 404 for a training that is not his."""
    user = current_user(request)
    if user is None:
        return None, None
    t = db.gym_training(training_id, user.id)
    if t is None:
        raise HTTPException(status_code=404)
    return user, t


def _gym_block(t, block_id: int):
    """A block of this training, or 404."""
    b = next((x for x in t.blocks if x.id == block_id), None)
    if b is None:
        raise HTTPException(status_code=404)
    return b


def _gym_url(training_id: int, anchor: str = "", **query) -> str:
    """The training's page with its query (None leaves a key out) and an
    anchor: /dvoranski/trening/<id>?blok=<b>&error=…#krug-<b>-<n>."""
    from urllib.parse import urlencode

    pairs = [(k, str(v)) for k, v in query.items() if v is not None]
    return f"/dvoranski/trening/{training_id}" + (f"?{urlencode(pairs)}" if pairs else "") + (f"#{anchor}" if anchor else "")


def _gym_back(training_id: int, anchor: str = "", **query) -> RedirectResponse:
    return RedirectResponse(_gym_url(training_id, anchor, **query), status_code=303)


def _gym_until(starts_at: datetime) -> str:
    """When a termin's training closes for its member, its state line's
    words after "Upis je otvoren do": the day after the termin, "četvrtka
    26.11. u ponoć" (its midnight: db.gym_window)."""
    day = starts_at.astimezone(config.TZ).date() + timedelta(days=1)
    return f"{WEEKDAYS_GEN[day.weekday()]} {day.day}.{day.month}. u ponoć"


def _gym_when(t) -> str:
    """The training's date and time as its page says them, right under its
    title: "srijeda 25.11.2026. · 18:00" (a termin's, its start), "srijeda
    25.11.2026." (outside a termin, its date)."""
    if t.starts_at is not None:
        at = t.starts_at.astimezone(config.TZ)
        return f"{DAY_WEEKDAYS[at.weekday()]} {at:%-d.%-m.%Y.} · {at:%H:%M}"
    return f"{DAY_WEEKDAYS[t.held_on.weekday()]} {t.held_on:%-d.%-m.%Y.}"


def _gym_rows(it) -> list[dict]:
    """A Stanica's set table, {"reps", "kg", "sec": an input's value,
    "ticked"} per row: the ticked sets as saved, then a row per planned set
    left (three when no Serije was given), each prefilled with what was
    asked (its reps, seconds and kg) and nothing else (rule 5: no load next
    time here)."""
    planned = min(it.sets or 3, db.MAX_SETS)
    first = {"reps": "" if it.reps is None else str(it.reps), "kg": _kg_value(it.kg),
             "sec": "" if it.seconds is None else str(it.seconds)}
    rows = [dict(_set_values(st), ticked=True) for st in it.done_sets[:db.MAX_SETS]]
    return rows + [dict(first, ticked=False) for _ in range(planned - len(rows))]


def _gym_krugs(b, want: int | None, just: int | None) -> list[dict]:
    """A Kružni set's Krug as the page shows them, in order: {"n", "saved",
    "open", "line" (a saved one's folded line), "rows": per row a Krug takes
    inputs for (GymTrainingBlock.round_rows) {"it", "fields" (db.set_fields),
    "reps", "kg", "sec"}}. Shown: every saved Krug (folded, a `<details>`
    opened again to be corrected; the one just saved, `just`, open with
    "Spremi izmjene") and the Krug on screen, the first not saved (open;
    `want`, the Krug a refused save came back to, open too); a later one
    not saved is not. First values: what this Krug saved, else what the
    Krug before did, else what was asked (rule 5: no load next time)."""
    if not b.circuit or not b.rounds:
        return []
    saved, current, rows = b.rounds_saved, b.current_round, b.round_rows
    out = []
    for n in range(1, b.rounds + 1):
        if n not in saved and n != current:
            continue
        cells = []
        for it in rows:
            mine = it.round_set(n)
            before = it.round_set(n - 1) if n > 1 else None
            if mine is not None:
                values = _set_values(mine)
            elif before is not None:
                values = _set_values(before)
            else:
                values = {"reps": "" if it.reps is None else str(it.reps), "kg": _kg_value(it.kg),
                          "sec": "" if it.seconds is None else str(it.seconds)}
            cells.append({"it": it, "fields": db.set_fields(it), **values})
        out.append({"n": n, "saved": n in saved, "open": n == current or n == just or n == want,
                    "line": b.round_line(n), "rows": cells})
    return out


def _gym_next(t, b) -> str:
    """"Nastavi trening"'s target from block `b`: the next block after it
    that is not done, else the first not done before it, else the "what
    next" card (?dalje=1)."""
    blocks = t.blocks
    k = next((i for i, x in enumerate(blocks) if x.id == b.id), -1)
    later = [x for x in blocks[k + 1:] if not x.done]
    earlier = [x for x in blocks[:max(k, 0)] if not x.done]
    target = (later or earlier or [None])[0]
    return _gym_url(t.id, blok=target.id) if target is not None else _gym_url(t.id, dalje=1)


def _gym_next_empty(t, block_id: int) -> int | None:
    """"Spremi" on an empty block (28.11.2026): the next block after
    `block_id` that holds no exercise, else the first such before it, else
    None (every block is written)."""
    blocks = t.blocks
    k = next((i for i, x in enumerate(blocks) if x.id == block_id), -1)
    empty = [x for x in blocks[k + 1:] + blocks[:max(k, 0)] if not x.exercise_rows]
    return empty[0].id if empty else None


def _gym_saved(training_id: int, user_id: int, block_id: int) -> RedirectResponse:
    """Where "Spremi" on an empty block leads: the next block that holds no
    exercise, "Spremljeno." in it; with none left, back at this one."""
    t = db.gym_training(training_id, user_id)
    nxt = _gym_next_empty(t, block_id) if t is not None else None
    return _gym_back(training_id, "glavno", blok=nxt or block_id, ok=GYM_SAVED)


def _gym_overview(t, shown, writable: bool) -> list[dict]:
    """The overview's rows (#pregled), every block in order (read only:
    the blocks that hold an exercise, each with its record's lines):
    {"b", "label" (a Stanica's "Stanica 1"; a Kružni set's is a slot, None
    here), "who" (the block's name in its controls' accessible names,
    "Stanica 1" / "Kružni set": code, as aria-labels are), "name" (a
    Stanica's exercise, "" for an empty block), "facts" (what was asked;
    "4 vježbe · krug 2/4"), "mark", "cur" (the one on screen), "href",
    "lines"}."""
    out = []
    for b in t.blocks if writable else t.record_blocks:
        it = b.item
        label = None if b.circuit else f"Stanica {t.station_number(b)}"
        out.append({"b": b, "label": label, "who": label or GYM_BLOCK_KINDS["kruzni"],
                    "name": "" if b.circuit or it is None or it.is_slot else it.name, "facts": b.facts,
                    "mark": b.mark, "cur": shown is not None and b.id == shown.id,
                    "href": _gym_url(t.id, blok=b.id), "lines": [] if writable else b.lines()})
    return out


def _gym_page(request: Request, user, t, status_code: int = 200):
    """The training's page (karton_trening.html; the module's comment above
    this section). Its state line: a termin's training open to its member
    says until when ("Upis je otvoren do četvrtka 26.11. u ponoć"), closed
    after it ("Upis je zatvoren — trener ga i dalje može urediti.", read
    only: the head, the state line and the overview of what was done),
    before it rule 2's sentence; staff acting as him outside his window "Za
    člana je upis zatvoren; uređuješ kao trener."; a training outside a
    termin none. The query: ?blok=<id> the block on screen, ?dalje=1 the
    "what next" card, ?uredi=1 its "Uredi" open, ?krug=<n> a Krug to show
    open (Kreni's Krug 1, a refused save's), ?spremljen=<n> the Krug just
    saved (open, "Spremi izmjene"), ?kreni=1 the focus in a started
    station's first set, ?red=<id> in a Kružni set's new row, ?odmor=<s>
    (1–3600, anything else ignored) the pause bar at load, ?predlozak=1 the
    chooser's word, ?pregled=1 the overview's (a new order refused,
    29.11.2026)."""
    q = request.query_params
    now = datetime.now(config.TZ)
    staff = _gym_staff(request)
    writable = db.gym_can_write(t, now, staff)
    state_key, state_text = None, ""
    if t.session_id is not None:
        if db.gym_can_write(t, now):
            state_key, state_text = "gym.state.open", _gym_until(t.starts_at)
        elif staff:
            state_key = "gym.state.staff"
        elif t.starts_at is not None and now < db.gym_window(t.starts_at)[0]:
            state_text = db.gym_opens_text()
        else:
            state_key = "gym.state.closed"
    asked = _id(q.get("blok"))
    shown = next((b for b in t.blocks if b.id == asked), None)
    if shown is None and q.get("dalje") != "1":
        shown = next((b for b in t.blocks if not b.done), None)
    view = None                                     # the main card
    if writable:
        view = ("chooser" if not t.blocks else "next" if shown is None
                else "circuit" if shown.circuit else "station")
    krug = _id(q.get("krug")) if shown is not None and shown.circuit else None
    just = _id(q.get("spremljen")) if shown is not None and shown.circuit else None
    setup = view == "circuit" and not shown.rounds_saved and krug is None
    templates_ = db.gym_templates() if writable and (not t.blocks or not t.ticked) else []
    rest = _id(q.get("odmor"))
    first = t.first_tick
    clock = (first.astimezone(config.TZ).isoformat(timespec="seconds")
             if writable and t.finished_at is None and first is not None
             and now - first <= timedelta(hours=GYM_CLOCK_HOURS) else "")
    total = len(t.blocks)
    station = view == "station"
    overview = _gym_overview(t, shown if view in ("station", "circuit") else None, writable)
    # a form's word comes back to the main card (?blok=, the block on screen)
    # or to the chooser (?predlozak=1, while it is on the page: the main
    # card's, or the foot's before the first tick), or to the overview
    # (?pregled=1: a new order refused, 29.11.2026), never to the page's top
    at_chooser = q.get("predlozak") == "1" and (view == "chooser" or (bool(t.blocks) and bool(templates_)))
    at_overview = q.get("pregled") == "1" and bool(overview) and not at_chooser
    in_card = (view in ("station", "circuit") and asked is not None and shown.id == asked and not at_chooser
               and not at_overview)
    here = at_chooser or in_card or at_overview
    texts = db.copy_texts()
    return templates.TemplateResponse(request, "karton_trening.html", _ctx(
        request, user, copy_texts=texts, t=t, when=_gym_when(t), writable=writable, state_key=state_key,
        state_text=state_text, can_date=writable and t.outside and (staff or not t.plan),
        # a training staff made against a gym plan: its day and its deletion are staff's (db.GYM_STAFFS)
        can_drop=staff or not t.plan, view=view, shown=shown,
        kicker=f"Stanica {t.station_number(shown)} od {t.stations_count}" if station else "",
        rows=_gym_rows(shown.item) if station and shown.started and not shown.item.gone else [],
        fields=",".join(db.set_fields(shown.item)) if station else "",
        fixed=station and bool(shown.item.done_sets),
        setup=setup, krugs=_gym_krugs(shown, krug, just) if view == "circuit" and not setup else [],
        krug_head=(f"Krug {shown.current_round} od {shown.rounds}" if shown.current_round is not None
                   else shown.rounds_text) if view == "circuit" else "",
        next_href=_gym_next(t, shown) if shown is not None and writable else "",
        overview=overview,
        # the block on screen, which the overview's ↑ / ↓ keep (?blok=) when
        # the page comes back (29.11.2026)
        prikazan=shown.id if view in ("station", "circuit") else None,
        strip=[("cur" if shown is not None and b.id == shown.id and view != "next" else "done" if b.done else "")
               for b in t.blocks] if writable else [],
        segments=total <= SEGMENTS_MAX, track=round(100 * sum(1 for b in t.blocks if b.done) / total) if total else 0,
        done_n=sum(1 for b in t.blocks if b.done), n_blocks=total, clock=clock,
        templates_=templates_, can_add=writable and total < db.GYM_MAX_BLOCKS,
        uredi=q.get("uredi") == "1", krug_word=krug, red=_id(q.get("red")), focus_set=q.get("kreni") == "1",
        odmor=rest if writable and rest is not None and 1 <= rest <= 3600 else None,
        at_chooser=at_chooser, at_overview=at_overview, in_card=in_card, here=here,
        # "← Natrag": the tab (build 2, 27.11.2026) for a member who has it;
        # one with no tab (no gym plan running) the karton's diary row, as
        # build 1's, and so for staff acting as him since 28.11.2026 (the
        # owner: "This is also only for people with a gym membership.": the
        # tab shows such a member's gate to staff too; from the evening of
        # 27.11.2026 until then the tab, his page whatever his plans). Since
        # 7.12.2026 staff on a training not his to write now go back to its
        # diary row whatever his plans (_gym_diary_back: the tab no longer
        # lists it for them). Since 17.12.2026 in a termin's window: the
        # window (the name picker, locked), the way there and nowhere else
        back=(f"/admin/session/{_window_termin(request)}" if _window_termin(request) else
              _gym_diary_back(request, t) or ("/dvoranski" if _has_gym(user) else
              f"/karton#{'gt-%d' % t.id if t.holds_anything or t.session_id is None else 's-%d' % t.session_id}")),
        library_rows=[[e.id, e.name, e.tags] for e, _ in db.exercises()] if writable and view in ("station", "circuit") else [],
        tags=_tag_chips() if writable and station else [], max_sets=db.MAX_SETS, first_day=db.FIRST_DAY,
        today=config.today(),
        # "promijeni datum" (28.11.2026): for staff acting as the member the
        # day up to GYM_PLAN_DAYS ahead and its time of day (its value the
        # stored one, emptied to take it away); the member's the day alone,
        # today at the latest, as before
        plan_ahead=staff, last_day=_gym_last_day(staff),
        time_value=f"{t.starts_at.astimezone(config.TZ):%H:%M}" if t.outside and t.starts_at is not None else "",
        # a training staff made counts against a gym plan of his: said under the date
        plan_label=PLAN_LABELS.get(t.plan, "") if t.plan else ""), status_code=status_code)


def _same_query(request: Request, path: str) -> RedirectResponse:
    """An old address's way to its new one, its query kept."""
    query = request.url.query
    return RedirectResponse(path + (f"?{query}" if query else ""), status_code=303)


@app.get("/karton/termin/{session_id}/trening")
def gym_from_termin_old(request: Request, session_id: int):
    """The old address of a termin's training (26.11.2026–27.11.2026):
    /dvoranski/termin/<id>, its query kept."""
    return _same_query(request, f"/dvoranski/termin/{session_id}")


@app.get("/karton/trening/{training_id}")
def gym_page_old(request: Request, training_id: int):
    """The old address of a training's page: /dvoranski/trening/<id>."""
    return _same_query(request, f"/dvoranski/trening/{training_id}")


@app.get("/karton/trening/{training_id}/osvrt")
def gym_osvrt_old(request: Request, training_id: int):
    """The old address of a training's osvrt: /dvoranski/trening/<id>/osvrt."""
    return _same_query(request, f"/dvoranski/trening/{training_id}/osvrt")


# ---------- the tab "Dvoranski treninzi" (27.11.2026, build 2) ----------
#
# roadmap/2026-11-27-dvoranski-treninzi-plan.md, build 2; the owner: "how
# long would it take to create a new tab called 'Dvoranski treninzi' in the
# same level of hierarchy as the 'Online treninzi' … Maybe it would make
# sense for the user to only input in the 'Dvoranski treninzi' tab but Amir
# and I can always check the user's Karton?" … "I would show the tab only to
# members with a gym plan." Members write their gym trainings there, the
# Karton keeps the record (its diary, each row a link into the training's
# page). The tab is _has_gym's: a member with a running plan that books
# termini, staff always, while staff act as a member his plans.

# when a termin's training opens for its member, as staff acting as him read
# it on a later termin's row of his karton's diary (the tab's card from
# 27.11.2026 until 7.12.2026): "u petak 28.11. u 14:00" (the weekday after
# "u", the accusative)
WEEKDAYS_ACC = ("ponedjeljak", "utorak", "srijedu", "četvrtak", "petak", "subotu", "nedjelju")


def _gym_opens_for(starts_at: datetime) -> str:
    """A later termin's line for staff acting as its member (27.11.2026; on
    his karton's diary row since 7.12.2026, _diary_rows, the tab's card
    until then): when its training opens for him, its window's start
    (db.gym_window, the booking's cancel deadline): "Članu se otvara u
    petak 28.11. u 14:00."."""
    at = db.gym_window(starts_at)[0].astimezone(config.TZ)
    return f"Članu se otvara u {WEEKDAYS_ACC[at.weekday()]} {at.day}.{at.month}. u {at:%H:%M}."


def _gym_facts(t) -> str:
    """What a training on the tab's card holds, one muted line: "3 vježbe"
    (none while no exercise is chosen), its saved osvrt's facts after it
    ("3 vježbe · napor 7/10 · Dobro"); "" for none or nothing."""
    if t is None:
        return ""
    return " · ".join(([t.count_text] if t.exercise_items else []) + ([t.osvrt_text] if t.osvrt_text else []))


@app.get("/dvoranski", response_class=HTMLResponse)
def dvoranski_page(request: Request):
    """The tab's page (dvoranski.html): a guest to the login; a member with
    no gym plan the gate, as /treninzi's for one with no online plan ("Dvoranski
    treninzi su dio članarine za dvoranu."), and since 28.11.2026 staff acting
    as him the same gate, one sentence of theirs under it (the owner: "This
    is also only for people with a gym membership."; from the evening of
    27.11.2026 until then his page whatever his plans); staff always, for
    their own trainings. "Otvoreni treninzi" since that evening is
    everything still being written (the owner, of "Zadnji treninzi", which
    went: "remove it, only list the active trainings"), one card each: his
    booked termini whose training he may write now (db.gym_open_termini:
    the termin's title, its date and time, until when, what it holds,
    "Upiši trening" while it holds no block, else "Nastavi trening", →
    /dvoranski/termin/<id>); his trainings outside a termin with no osvrt
    saved: one made outside a termin dated yesterday or later (since
    28.11.2026: staff plan one ahead, his from the moment it is made), one
    let go of its termin today or yesterday as before (the termin's own
    rule, "until the end of the day after it"): "Trening"
    where it has no title of its own, its date and its time when it has
    one, for one staff made against a gym plan of his "Broji se u
    članarinu: …", what it holds, the same two buttons, → its page. Since
    28.11.2026 the cards in one order by when they are (a termin's start, a
    training's time, or its day's start with no time). None of them: his
    next booked termin and when its training opens, or "Nemaš otvorenih
    treninga.". Staff acting as him see exactly his list since 7.12.2026
    (the owner, looking at it through "Otvori kao član": "Lets show the open
    trainings in the admin view the same as Filip sees it. The admin can
    open the training only through the karton calendar and change it
    there."): his later booked termini, however far ahead, which they saw
    here from 27.11.2026 (db.gym_later_termini; the owner then: "He can see
    all booked slots by the users, no matter how far ahead they are"), are
    rows of his karton's diary for them (_diary_rows), their way in there.
    "Trening", the form (POST /dvoranski/trening;
    a refused date's sentence in it): the day, today or before; for staff
    acting as him the day up to GYM_PLAN_DAYS ahead, a time of day and the
    gym plan it counts against (_gym_plans). Staff's own page is their own
    trainings' as a member's (the search for a member and "Predlošci
    treninga →" at its top went on 28.11.2026 to the admin's Treninzi →
    Dvoranski treninzi, /dvoranski/clanovi). The way to the karton's diary
    at the page's foot."""
    from urllib.parse import quote

    user = current_user(request)
    if user is None:
        return RedirectResponse(f"/login?next={quote('/dvoranski')}", status_code=303)
    staff_view = _gym_staff(request)
    has_plan = _has_gym(user)                       # the member's plans, whoever looks (28.11.2026)
    cards, next_text = [], ""
    if has_plan:
        now = datetime.now(config.TZ)
        today = now.date()
        gyms = db.gym_trainings(user.id)
        by_session = {g.session_id: g for g in gyms if g.session_id is not None}
        for s in db.gym_open_termini(user.id, now):
            t = by_session.get(s.id)
            cards.append({
                # _gym_when reads a termin's start as a training's: "srijeda 25.11.2026. · 18:00"
                "kind": "open", "id": s.id, "title": s.title, "when": _gym_when(s), "until": _gym_until(s.starts_at),
                "holds": _gym_facts(t), "started": t is not None and bool(t.blocks), "at": s.starts_at})
        # a training outside a termin still being written: no osvrt; one made
        # outside a termin dated yesterday or later (a planned one: his from
        # the moment it is made), one let go of its termin today or yesterday
        for g in gyms:
            if g.session_id is not None or g.finished_at is not None or g.held_on < today - timedelta(days=1):
                continue
            if not g.outside and g.held_on > today:
                continue
            cards.append({"kind": "outside", "id": g.id, "title": g.title, "when": _gym_when(g),
                          "plan": PLAN_LABELS.get(g.plan, "") if g.plan else "",
                          "holds": _gym_facts(g), "started": bool(g.blocks), "at": _gym_at(g)})
        # (staff acting as him get his list and nothing more since 7.12.2026:
        # a later termin is theirs to open from his karton's diary)
        # one order by when they are (28.11.2026); at one moment a termin's card first
        cards.sort(key=lambda row: (row["at"], row["kind"] == "outside", row["id"]))
        if not cards:
            nxt = next((s for s in db.my_upcoming(user.id) if not s.canceled), None)
            if nxt is not None:
                at = nxt.starts_at.astimezone(config.TZ)
                next_text = f"{nxt.title}, {WEEKDAYS_SHORT[at.weekday()]} {at:%-d.%-m.} u {at:%H:%M}"
    # the page's error is its form's (a refused date); the search for a
    # member at its top went on 28.11.2026 (build 2 of the admin view) to
    # the admin's Treninzi → Dvoranski treninzi (/dvoranski/clanovi)
    return templates.TemplateResponse(request, "dvoranski.html", _ctx(
        request, user, has_plan=has_plan, cards=cards, next_text=next_text, gym_hours=config.CANCEL_CUTOFF_HOURS,
        error=request.query_params.get("error", ""),
        first_day=db.FIRST_DAY, today=config.today(),
        # staff acting as the member (28.11.2026): the gate says why to them
        # too; the form takes a day ahead, a time and the gym plan it counts
        # against (each plan's words, _gym_plans)
        staff_gate=staff_view and not has_plan, plan_ahead=staff_view and has_plan,
        last_day=_gym_last_day(staff_view), gym_plans=_gym_plans(user.id) if staff_view and has_plan else []))


@app.get("/dvoranski/clanovi", response_class=HTMLResponse)
def gym_members_page(request: Request):
    """"Dvoranski treninzi", the admin's (28.11.2026, build 2 of the admin
    view: Treninzi → Dvoranski treninzi; the owner: "I would remove the
    search bar and all other admin operations from the Karton and Dvoranski
    treninzi ... into separate admin tabs"): "Predlošci treninga →" (the
    templates' list) and every member, /kao's rows and order (_kao_members)
    and its look (kao.html), a member with no gym plan too (his tab says why
    nothing can be added), each "Otvori treninge →", POST /dvoranski/clan: a
    tab's view of him, landing on his /dvoranski, "Izađi" back here; /kao's
    chips (_members_list), opening on Dvorana (the plan agreed:
    "Dvoranski treninzi opens on Dvorana, Kartoni on Svi."; a member with no
    gym plan under Svi or Bez članarine).
    Staff's (a member 403, a guest to the login)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    return _members_list(request, user, "dvoranski_clanovi.html", GYM_MEMBERS, start="dvorana")


@app.post("/dvoranski/clan")
def dvoranski_find(request: Request, clan: str = Form(""), natrag: str = Form("")):
    """A member's Dvoranski treninzi, his tab (27.11.2026, evening; the owner:
    "We need a similar search bar on the top of the 'Dvoranski treninzi' tab
    where Amir can choose to enter that tab of a specific user and input a
    training for him"; the search on staff's own tab until 28.11.2026, the
    admin's Dvoranski treninzi since, its rows posting `natrag`, the list):
    a member picked → a tab's view of him (_find_member), landing on his
    /dvoranski, "Izađi" back to `natrag` (the list when none is sent);
    refused, back there saying so. Staff's (a member 403)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    return _find_member(request, user, clan, natrag.strip() or GYM_MEMBERS, "/dvoranski")


@app.post("/dvoranski/trening")
def gym_outside(request: Request, day: str = Form(""), time: str = Form(""), plan: str = Form("")):
    """"Dodaj trening" on the tab's "Trening" (27.11.2026,
    build 2; the Karton's "+ Dodaj trening izvan termina" from 26.11.2026
    until then, POST /karton/trening): a gym training outside a termin on
    that date (db.read_day: not before 2020, not in the future;
    db.add_gym_outside), then its page, where it is written as a termin's
    is. Made by a member with a gym plan and by staff for themselves; since
    28.11.2026 for a member only while a gym plan of his runs, whoever makes
    it (the owner: "This is also only for people with a gym membership.";
    from the evening of 27.11.2026 until then staff acting as a member made
    it whatever his plans): anyone else back to the tab, which shows him the
    gate, nothing made. Staff acting as the member plan it (28.11.2026): the
    day up to GYM_PLAN_DAYS ahead, a time of day ("Vrijeme (neobavezno)",
    db.read_time; empty for none) and the gym plan of his it counts against
    (`plan`; db.add_gym_outside refuses one that is none of his running
    gym plans, a day after its dospijeće, a full cycle); the member's own
    form has neither, and a time or a plan he posts is ignored. Refused:
    back at the form, its sentence there, nothing made."""
    from urllib.parse import quote

    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if not _has_gym(user):                           # the member's plans, whoever posts (28.11.2026)
        return RedirectResponse("/dvoranski", status_code=303)
    staff = _gym_staff(request)
    try:
        when = db.read_day(day, ahead=db.GYM_PLAN_DAYS if staff else 0)
        at = db.read_time(time) if staff else None
        made = db.add_gym_outside(user.id, when, at, plan.strip() if staff else None)
    except (ValueError, db.BookingError) as e:
        return RedirectResponse(f"/dvoranski?error={quote(str(e))}#trening-novi", status_code=303)
    return RedirectResponse(f"/dvoranski/trening/{made}", status_code=303)


# ---------- Amir's templates (27.11.2026, build 3 of the dvoranski treninzi) ----------
#
# roadmap/2026-11-27-dvoranski-treninzi-plan.md, build 3; the owner: "In the
# start, there would be two templates. […]"; "Amir will create the third
# template later and give it a name"; "I dont like the fact that I need to go
# to 'Online treninzi' and create a new programme there which is not
# applicable to gym trainings." Staff's two pages under the tab (lit there:
# base.html's every /dvoranski page), the way in staff's own /dvoranski's
# "Predlošci treninga →": the list (dvoranski_predlosci.html) and a
# template's editor, its name and its blocks (dvoranski_predlozak.html). A
# template is its blocks alone, a Stanica's exercise and numbers the
# member's (the owner: "The template's stations are empty"). Every route is
# _require_trainer's: a member 403, a guest to the login, and while staff act
# as a member refused as every staff page. A save or a move comes back at its
# row (?predlozak=<id> on the list, ?blok=<id> on the editor), the name's at
# its card (?naziv=1), an add refused or a block removed in its section
# (?novi=1, ?blokovi=1): the word there ("Spremljeno."), never at the page's
# top; a template deleted, the list's top. Staff's own words (literals).

GYM_TEMPLATES_URL = "/dvoranski/predlosci"


def _tpl_url(template_id: int | None = None, anchor: str = "", **query) -> str:
    """An address of the templates' pages: the list (no id) or a template's
    editor, with its query (a value that is None or empty left out) and its
    anchor."""
    from urllib.parse import urlencode

    path = GYM_TEMPLATES_URL if template_id is None else f"{GYM_TEMPLATES_URL}/{template_id}"
    q = urlencode({k: v for k, v in query.items() if v not in (None, "")})
    return path + (f"?{q}" if q else "") + (f"#{anchor}" if anchor else "")


@app.get("/dvoranski/predlosci", response_class=HTMLResponse)
def gym_templates_page(request: Request):
    """"Predlošci treninga": every template in its order (the member's
    chooser's), its name in 700 a link to its editor, its facts (the
    chooser's words; one with no block "prazan — članovi ga ne vide"),
    Uredi, ↑ / ↓ and ✕ (asks); under them "+ Novi predložak" (not at the
    cap: its sentence in its place); none, "Još nema predložaka."."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    tpls = db.gym_templates(all=True)
    return templates.TemplateResponse(request, "dvoranski_predlosci.html", _ctx(
        request, user, tpls=tpls, can_add=len(tpls) < db.GYM_MAX_TEMPLATES, too_many=db.TOO_MANY_TEMPLATES,
        title_max=db.GYM_TEMPLATE_TITLE_MAX))


@app.post("/dvoranski/predlosci")
def gym_template_new(request: Request, title: str = Form("")):
    """"+ Novi predložak": a template of that name after the last, with no
    block (db.add_gym_template), then its editor. Refused ("Upiši naziv
    predloška.", "Najviše 80 znakova.", "Najviše 12 predložaka."): the
    sentence in the add card (?novi=1#novi), nothing made."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    try:
        template_id = db.add_gym_template(title)
    except ValueError as e:
        return RedirectResponse(_tpl_url(anchor="novi", novi=1, error=str(e)), status_code=303)
    return RedirectResponse(_tpl_url(template_id), status_code=303)


@app.get("/dvoranski/predlosci/{template_id}", response_class=HTMLResponse)
def gym_template_page(request: Request, template_id: int):
    """A template's editor: a crumb back to the list, its name the h1;
    Naziv and Spremi; then "Blokovi", a row per block in its order (a
    Stanica, numbered among the stations as a member's overview numbers
    them, nothing to set; a Kružni set with its three numbers in one small
    form), each with ↑ / ↓ and ✕ (one tap); "+ Stanica" and "+ Kružni set"
    after the last (not at 40: its sentence in their place), the muted line
    on the member's freedom, and "Obriši predložak" at the bottom (asks).
    None such: 404."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    tpl = db.gym_template(template_id)
    if tpl is None:
        raise HTTPException(status_code=404)
    return templates.TemplateResponse(request, "dvoranski_predlozak.html", _ctx(
        request, user, tpl=tpl, can_add=len(tpl.blocks) < db.GYM_MAX_BLOCKS, too_many=db.TOO_MANY_BLOCKS,
        title_max=db.GYM_TEMPLATE_TITLE_MAX, max_rows=db.GYM_MAX_ROWS, rounds=db.GYM_ROUNDS))


@app.post("/dvoranski/predlosci/{template_id}/naziv")
def gym_template_rename(request: Request, template_id: int, title: str = Form("")):
    """The editor's Naziv (db.rename_gym_template): back at its card
    (?naziv=1#naziv), "Spremljeno." or the refusal's sentence there."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    try:
        saved = db.rename_gym_template(template_id, title)
    except ValueError as e:
        return RedirectResponse(_tpl_url(template_id, "naziv", naziv=1, error=str(e)), status_code=303)
    if not saved:
        raise HTTPException(status_code=404)
    return RedirectResponse(_tpl_url(template_id, "naziv", naziv=1, ok="Spremljeno."), status_code=303)


@app.post("/dvoranski/predlosci/{template_id}/pomak")
def gym_template_move(request: Request, template_id: int, smjer: str = Form("")):
    """↑ / ↓ on the list (`smjer` gore / dolje, db.move_gym_template): back
    at its row (#predlozak-<id>), "Spremljeno." there when it moved; at
    either end, for a template gone or a direction that is neither, nothing
    moves and no word."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    moved = db.move_gym_template(template_id, smjer)
    return RedirectResponse(_tpl_url(anchor=f"predlozak-{template_id}", predlozak=template_id,
                                     ok="Spremljeno." if moved else None), status_code=303)


@app.post("/dvoranski/predlosci/{template_id}/obrisi")
def gym_template_delete(request: Request, template_id: int):
    """The list's ✕ and the editor's "Obriši predložak" (each asks first):
    the template and its blocks go (db.delete_gym_template); the trainings
    made from it keep theirs. Back at the list, "Predložak je obrisan." at
    its top (one already gone: the list, no word)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    if not db.delete_gym_template(template_id):
        return RedirectResponse(_tpl_url(), status_code=303)
    return RedirectResponse(_tpl_url(ok="Predložak je obrisan."), status_code=303)


@app.post("/dvoranski/predlosci/{template_id}/blok")
def gym_template_block_add(request: Request, template_id: int, vrsta: str = Form("")):
    """"+ Stanica" (`vrsta` stanica) and "+ Kružni set" (kruzni: 4 rows, 4
    Krug), after the last block (db.add_gym_template_block): back at the
    new row, "Spremljeno." there. Refused at 40 ("Najviše 40 stanica i
    kružnih setova."): in the blocks' section (?blokovi=1#blokovi), nothing
    added. A template gone, or a kind that is none: 404."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    try:
        block_id = db.add_gym_template_block(template_id, vrsta)
    except ValueError as e:
        return RedirectResponse(_tpl_url(template_id, "blokovi", blokovi=1, error=str(e)), status_code=303)
    if block_id is None:
        raise HTTPException(status_code=404)
    return RedirectResponse(_tpl_url(template_id, f"blok-{block_id}", blok=block_id, ok="Spremljeno."),
                            status_code=303)


@app.post("/dvoranski/predlosci/{template_id}/blok/{block_id}")
def gym_template_block_save(request: Request, template_id: int, block_id: int, slots: str = Form(""),
                            rounds: str = Form(""), rest: str = Form("")):
    """A Kružni set's three numbers: Vježbi (`slots`, 1–12), Krugova
    (`rounds`, 1–20), "Pauza nakon kruga (s)" (`rest`, 0–3600, empty for
    none): db.set_gym_template_block. Back at its row (?blok=<id>), its word
    there: "Spremljeno." or "Neispravan broj." (nothing changed). Not this
    template's block, or a Stanica: 404."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    try:
        saved = db.set_gym_template_block(template_id, block_id, _count(slots), _count(rounds), _count(rest))
    except ValueError as e:
        return RedirectResponse(_tpl_url(template_id, f"blok-{block_id}", blok=block_id, error=str(e)),
                                status_code=303)
    if not saved:
        raise HTTPException(status_code=404)
    return RedirectResponse(_tpl_url(template_id, f"blok-{block_id}", blok=block_id, ok="Spremljeno."),
                            status_code=303)


@app.post("/dvoranski/predlosci/{template_id}/blok/{block_id}/pomak")
def gym_template_block_move(request: Request, template_id: int, block_id: int, smjer: str = Form("")):
    """↑ / ↓ on the editor (`smjer` gore / dolje,
    db.move_gym_template_block): back at its row, "Spremljeno." there when
    it moved; at either end, for a block gone or a direction that is
    neither, nothing moves and no word."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    moved = db.move_gym_template_block(template_id, block_id, smjer)
    return RedirectResponse(_tpl_url(template_id, f"blok-{block_id}", blok=block_id,
                                     ok="Spremljeno." if moved else None), status_code=303)


@app.post("/dvoranski/predlosci/{template_id}/blok/{block_id}/obrisi")
def gym_template_block_delete(request: Request, template_id: int, block_id: int):
    """✕ on the editor, one tap (nothing a member wrote is in a template):
    the block goes (db.delete_gym_template_block). Back in the blocks'
    section, its word there ("Stanica je uklonjena." / "Kružni set je
    uklonjen.", the training page's); a block already gone, no word."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    kind = db.delete_gym_template_block(template_id, block_id)
    word = {"stanica": "Stanica je uklonjena.", "kruzni": "Kružni set je uklonjen."}.get(kind)
    return RedirectResponse(_tpl_url(template_id, "blokovi", blokovi=1 if word else None, ok=word), status_code=303)


@app.get("/dvoranski/termin/{session_id}")
def gym_from_termin(request: Request, session_id: int):
    """A termin's training (rule 2): the member's, made the first time it
    is opened (db.gym_training_for: his booking, the termin not canceled,
    the window open for a member; staff acting as him at any time), then
    its page. A refusal: his karton, its sentence at the top. The way in
    from the tab's "Otvoreni treninzi" (27.11.2026), the karton's diary
    rows, the raspored's "Tvoj sljedeći termin", the login's osvrt prompt,
    and a roster's "Kao član →"."""
    from urllib.parse import quote

    user = current_user(request)
    if user is None:
        return RedirectResponse(f"/login?next={quote(request.url.path)}", status_code=303)
    try:
        training_id = db.gym_training_for(user.id, session_id, staff=_gym_staff(request))
    except db.BookingError as e:
        # in a termin's window (17.12.2026) the refusal is said there
        where = f"/admin/session/{session_id}" if _window_termin(request) == session_id else "/karton"
        return RedirectResponse(f"{where}?error={quote(str(e))}", status_code=303)
    return RedirectResponse(f"/dvoranski/trening/{training_id}", status_code=303)


@app.get("/dvoranski/trening/{training_id}", response_class=HTMLResponse)
def gym_page(request: Request, training_id: int):
    """A training's page, the member's own (another's 404)."""
    from urllib.parse import quote

    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse(f"/login?next={quote(request.url.path)}", status_code=303)
    return _gym_page(request, user, t)


def _gym_osvrt(request: Request, user, t, error: str | None = None, form: dict | None = None,
               status_code: int = 200):
    """The osvrt's page (karton_trening_osvrt.html): the finish screen's
    clothes, its napor, osjećaj and comment the saved ones (or what a
    refused one posted)."""
    v = form or {"effort": t.effort, "feeling": t.feeling or "", "note": t.note or ""}
    return templates.TemplateResponse(request, "karton_trening_osvrt.html", _ctx(
        request, user, t=t, when=_gym_when(t), feelings=FEELING_LABELS, error=error, v=v), status_code=status_code)


@app.get("/dvoranski/trening/{training_id}/osvrt", response_class=HTMLResponse)
def gym_osvrt_page(request: Request, training_id: int):
    """"Završi trening" (and "Uredi osvrt"): the osvrt. Not writable now:
    the training's page, which says so."""
    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if not db.gym_can_write(t, staff=_gym_staff(request)):
        return RedirectResponse(f"/dvoranski/trening/{training_id}", status_code=303)
    return _gym_osvrt(request, user, t)


@app.post("/dvoranski/trening/{training_id}/osvrt")
def gym_osvrt_save(request: Request, training_id: int, effort: str = Form(""), feeling: str = Form(""),
                   note: str = Form("")):
    """The osvrt saved (db.finish_gym_training: napor 1–10, osjećaj, a
    comment), then where "← Natrag" leads (below), "Trening je spremljen.";
    a refused one the page again, its sentence and what was chosen; a
    training no longer writable its page, saying so."""
    from urllib.parse import quote

    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    try:
        saved = db.finish_gym_training(training_id, user.id, _id(effort), feeling or None, note,
                                       staff=_gym_staff(request))
    except ValueError as e:
        return _gym_osvrt(request, user, t, error=str(e), status_code=400,
                          form={"effort": _id(effort), "feeling": feeling, "note": note})
    except db.BookingError as e:
        return _gym_back(training_id, error=str(e))
    if not saved:
        raise HTTPException(status_code=404)
    # back where "← Natrag" leads (Fable's review of build 2, 27.11.2026): the
    # tab for a member who has it (staff acting as him alike since 28.11.2026:
    # the tab shows his gate to them too), a termin's training still open
    # there with its napor; the karton's diary row for one who has not, as
    # build 1's; and since 7.12.2026 for staff on a training not his to
    # write now, whatever his plans (_gym_diary_back); in a termin's window
    # (17.12.2026, staff's: the lock closes the osvrt) his training there
    if _window_termin(request):
        return _gym_back(training_id, ok="Trening je spremljen.")
    diary = _gym_diary_back(request, t, saved=True)
    if diary:
        return RedirectResponse(diary, status_code=303)
    if _has_gym(user):
        return RedirectResponse(f"/dvoranski?ok={quote('Trening je spremljen.')}", status_code=303)
    return RedirectResponse(f"/karton?ok={quote('Trening je spremljen.')}#gt-{training_id}", status_code=303)


@app.post("/dvoranski/trening/{training_id}/predlozak")
def gym_template(request: Request, training_id: int, predlozak: str = Form("")):
    """"Odaberi predložak" (and "Promijeni predložak"): a template's blocks
    in place of the training's while no set is ticked in it
    (db.apply_gym_template), then the page on its first block. Refused
    ("Odaberi predložak s popisa.", "Trening je već započet — predložak se
    više ne može zamijeniti."): its sentence at the chooser (?predlozak=1),
    nothing changed."""
    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    try:
        saved = db.apply_gym_template(training_id, user.id, _id(predlozak), staff=_gym_staff(request))
    except (ValueError, db.BookingError) as e:
        return _gym_back(training_id, "predlozak", predlozak=1, error=str(e))
    if not saved:
        raise HTTPException(status_code=404)
    return _gym_back(training_id)


@app.post("/dvoranski/trening/{training_id}/blok")
def gym_block_add(request: Request, training_id: int, vrsta: str = Form("")):
    """"+ Stanica" (`vrsta` stanica) and "+ Kružni set" (kruzni), after the
    last block (db.add_gym_block: at most 40), then the page on it: a
    Stanica's form, a Kružni set's setup. Refused: its sentence at the
    page's top."""
    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    try:
        block_id = db.add_gym_block(training_id, user.id, vrsta, staff=_gym_staff(request))
    except (ValueError, db.BookingError) as e:
        return _gym_back(training_id, error=str(e))
    if block_id is None:
        raise HTTPException(status_code=404)
    return _gym_back(training_id, blok=block_id)


@app.post("/dvoranski/trening/{training_id}/blok/{block_id}/obrisi")
def gym_block_delete(request: Request, training_id: int, block_id: int):
    """"Ukloni stanicu" / "Ukloni kružni set" (db.delete_gym_block, its sets
    with it: the page asks first while it holds one), then the page on the
    first block not done, the word at its top."""
    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    b = _gym_block(t, block_id)
    try:
        db.delete_gym_block(block_id, user.id, staff=_gym_staff(request), training_id=training_id)
    except db.BookingError as e:
        return _gym_back(training_id, blok=block_id, error=str(e))
    return _gym_back(training_id, ok="Kružni set je uklonjen." if b.circuit else "Stanica je uklonjena.")


@app.post("/dvoranski/trening/{training_id}/poredak")
async def gym_order(request: Request, training_id: int):
    """The overview's new order (29.11.2026; the owner: "lets make a change
    where anyone can reorder the 'stanica' and 'kruzni set' on the right. On
    the phone a drag and drop reordering as well."; rule 10): `blok`,
    repeated, every block's id in the new order (db.order_gym_blocks:
    exactly the training's blocks, each once). The page's script posts it
    when a drag or an arrow key changed the order (fetch, Accept:
    application/json: {"ok": true}, or 400 {"ok": false, "error": the
    sentence}: GYM_CHANGED for a list that is not the training's blocks now,
    GYM_CLOSED); otherwise back at the overview (#pregled), the block that
    was on screen kept (`prikazan`, ?blok=), a refusal's sentence there
    (?pregled=1), never at the page's top. The form is read first, on the
    event loop, and the rest in the thread pool (_gym_order)."""
    form = await request.form()
    return await run_in_threadpool(_gym_order, request, form, training_id)


def _gym_order(request: Request, form, training_id: int):
    """POST …/poredak after its form is read (gym_order)."""
    as_json = "application/json" in request.headers.get("accept", "")
    user, t = _gym_of(request, training_id)
    if user is None:
        if as_json:
            return JSONResponse({"ok": False, "error": "Prijavi se ponovno."}, status_code=401)
        return RedirectResponse("/login", status_code=303)
    ids = [_id(v) if isinstance(v, str) else None for v in form.getlist("blok")]
    shown = form.get("prikazan")
    try:
        if None in ids:
            raise ValueError(db.GYM_CHANGED)
        saved = db.order_gym_blocks(training_id, user.id, ids, staff=_gym_staff(request))
        error = None
    except (ValueError, db.BookingError) as e:
        saved, error = True, str(e)
    if not saved:
        raise HTTPException(status_code=404)
    if as_json:
        if error:
            # the script says the sentence as it comes: as its member reads it
            return JSONResponse({"ok": False, "error": grammar.gendered(error, user.sex)}, status_code=400)
        return JSONResponse({"ok": True})
    return _gym_back(training_id, "pregled", blok=_id(shown) if isinstance(shown, str) else None,
                     pregled=1 if error else None, error=error)


@app.post("/dvoranski/trening/{training_id}/blok/{block_id}/pomak")
def gym_block_move(request: Request, training_id: int, block_id: int, smjer: str = Form(""),
                   prikazan: str = Form("")):
    """The overview's ↑ / ↓, the way without the page's script (29.11.2026,
    rule 10; `smjer` gore / dolje, db.move_gym_block): the block trades
    places with its neighbour; at either end, or for a direction that is
    neither, nothing moves. Back at the overview (#pregled), the block that
    was on screen kept (`prikazan`, ?blok=); refused (GYM_CLOSED): its
    sentence there (?pregled=1). Another member's training, or a block not
    of it: 404."""
    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    _gym_block(t, block_id)
    shown = _id(prikazan)
    if smjer in ("gore", "dolje"):
        try:
            db.move_gym_block(block_id, user.id, smjer == "gore", staff=_gym_staff(request), training_id=training_id)
        except db.BookingError as e:
            return _gym_back(training_id, "pregled", blok=shown, pregled=1, error=str(e))
    return _gym_back(training_id, "pregled", blok=shown)


@app.post("/dvoranski/trening/{training_id}/blok/{block_id}/stanica")
def gym_station_save(request: Request, training_id: int, block_id: int, exercise_id: str = Form(""),
                     sets: str = Form(""), reps: str = Form(""), kg: str = Form(""), rest: str = Form(""),
                     seconds: str = Form(""), note: str = Form(""), uredi: str = Form(""),
                     spremi: str = Form("")):
    """A Stanica's exercise and plan in one write ("Kreni"; an empty
    station's "Spremi", `spremi`, since 28.11.2026; "Uredi"'s "Spremi",
    `uredi`): the exercise (needed while it holds none: "Odaberi vježbu s
    popisa."; fixed once a set is ticked), Serije, Ponavljanja, Opterećenje
    (kg), Pauza (s), Vrijeme (s), Komentar (db.set_gym_station). Kreni: the
    station back started, the focus in its first set (?kreni=1); an empty
    station's Spremi: the next block that holds no exercise, "Spremljeno."
    in it (a training written one block after another: Amir preparing a
    member's; with none left, this station); Uredi's Spremi: back at it,
    "Spremljeno.". Refused: its sentence in the card, the form open again
    (?uredi=1 for a started one), nothing changed."""
    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    _gym_block(t, block_id)
    again = 1 if uredi else None
    try:
        saved = db.set_gym_station(block_id, user.id, _id(exercise_id), _count(sets), _count(reps), _count(seconds),
                                   db.read_item_kg(kg), _count(rest), note, staff=_gym_staff(request),
                                   training_id=training_id)
    except (ValueError, db.BookingError) as e:
        return _gym_back(training_id, "glavno", blok=block_id, uredi=again, error=str(e))
    if not saved:
        raise HTTPException(status_code=404)
    if uredi:
        return _gym_back(training_id, "glavno", blok=block_id, ok=GYM_SAVED)
    if spremi:
        return _gym_saved(training_id, user.id, block_id)
    return _gym_back(training_id, "glavno", blok=block_id, kreni=1)


@app.post("/dvoranski/trening/{training_id}/blok/{block_id}/odradeno")
async def gym_station_done(request: Request, training_id: int, block_id: int):
    """A Stanica's tick (rule 4, "a tick saves"): its set table's rows that
    hold a number, `rows` rows of reps_n / kg_n (sec_n: the shape what was
    asked makes, db.set_fields, named by the form's `polja`, a page drawn
    for another shape refused as the player refuses a changed day), saved
    whole (db.save_gym_done). The page's script posts the ticked rows alone
    at each tick, untick or change of a ticked row (fetch, Accept:
    application/json: {"ok", "error", "mark", "done"}, 400 with the
    sentence for a refusal; a ticked row with no number in it is one,
    GYM_EMPTY_ROW, "Upiši broj pa označi seriju.", nothing saved); without
    it the table's "Spremi" posts every row, back at the station. The form
    is read first, on the event loop, and the rest in the thread pool
    (29.11.2026: _gym_station_done), so a tick waiting on the training's
    row holds no other request up."""
    form = await request.form()
    return await run_in_threadpool(_gym_station_done, request, form, training_id, block_id)


def _gym_station_done(request: Request, form, training_id: int, block_id: int):
    """POST …/blok/{bid}/odradeno after its form is read (gym_station_done)."""
    as_json = "application/json" in request.headers.get("accept", "")
    user, t = _gym_of(request, training_id)
    if user is None:
        if as_json:
            return JSONResponse({"ok": False, "error": "Prijavi se ponovno.", "mark": "", "done": False},
                                status_code=401)
        return RedirectResponse("/login", status_code=303)
    b = _gym_block(t, block_id)

    def field(name: str) -> str:
        value = form.get(name)
        return value if isinstance(value, str) else ""

    def answer(error: str | None = None, mark: str = "", done: bool = False):
        if as_json:
            # the script says the sentence as it comes: as its member reads
            # it (the slash forms, 27.11.2026; a redirect's is the page's)
            return JSONResponse({"ok": error is None, "error": grammar.gendered(error or "", user.sex), "mark": mark,
                                 "done": done}, status_code=400 if error else 200)
        return _gym_back(training_id, "glavno", blok=block_id, error=error, ok=None if error else GYM_SAVED)

    it = b.item
    # a Kružni set's rows are saved a Krug at a time (gym_round_save), never
    # by a tick: a page drawn for a Stanica no longer there is refused
    if b.circuit or it is None or field("polja") != ",".join(db.set_fields(it)):
        return answer(DAY_CHANGED)
    fields = db.set_fields(it)
    n = min(max(_id(field("rows")) or 0, 0), 30)
    raw = [{f: field(f"{SET_INPUTS[f]}_{i}") for f in fields} for i in range(1, n + 1)]
    # the script posts the ticked rows alone: one with no number in it is no
    # set (read_sets would drop it, the page still showing its tick), so the
    # whole save is refused and the page unticks it; the no-JS "Spremi"
    # posts every row, the empty ones dropped
    if as_json and any(not any(value.strip() for value in row.values()) for row in raw):
        return answer(GYM_EMPTY_ROW)
    try:
        typed = any(value.strip() for row in raw for value in row.values())
        sets = db.read_sets(raw, fields) if typed else []
        saved = db.save_gym_done(block_id, user.id, sets, staff=_gym_staff(request), training_id=training_id)
    except (ValueError, db.BookingError) as e:
        return answer(str(e))
    if not saved:
        raise HTTPException(status_code=404)
    it.done = json.dumps(sets)                        # the detached copy, for its mark
    return answer(mark=it.mark, done=b.done)


@app.post("/dvoranski/trening/{training_id}/blok/{block_id}/ocjena")
async def gym_block_rate(request: Request, training_id: int, block_id: int):
    """A block's rating, its own small write (db.rate_gym_block: `effort`
    1–10, empty for none): a Stanica's "Koliko je bilo teško?", a Kružni
    set's "Koliko je bio težak ovaj kružni set?". The page's script sends
    it at a tap (fetch, Accept: application/json: {"ok", "error"}); without
    it the form's "Spremi", back at the block. The form is read first, on
    the event loop, and the rest in the thread pool (29.11.2026:
    _gym_block_rate)."""
    form = await request.form()
    return await run_in_threadpool(_gym_block_rate, request, form, training_id, block_id)


def _gym_block_rate(request: Request, form, training_id: int, block_id: int):
    """POST …/blok/{bid}/ocjena after its form is read (gym_block_rate)."""
    as_json = "application/json" in request.headers.get("accept", "")
    user, t = _gym_of(request, training_id)
    if user is None:
        if as_json:
            return JSONResponse({"ok": False, "error": "Prijavi se ponovno."}, status_code=401)
        return RedirectResponse("/login", status_code=303)
    _gym_block(t, block_id)
    raw = form.get("effort")
    try:
        saved = db.rate_gym_block(block_id, user.id, db.read_effort(raw if isinstance(raw, str) else ""),
                                  staff=_gym_staff(request), training_id=training_id)
        error = None
    except (ValueError, db.BookingError) as e:
        saved, error = True, str(e)
    if not saved:
        raise HTTPException(status_code=404)
    if as_json:
        return JSONResponse({"ok": error is None, "error": grammar.gendered(error or "", user.sex)},
                            status_code=400 if error else 200)
    return _gym_back(training_id, "glavno", blok=block_id, error=error, ok=None if error else GYM_SAVED)


@app.post("/dvoranski/trening/{training_id}/blok/{block_id}/plan")
async def gym_circuit_plan(request: Request, training_id: int, block_id: int):
    """A Kružni set's rows and plan in one write (db.save_gym_circuit): its
    rows, the page's own (`stavke`), each vjezba_<id> (a library exercise,
    or empty: an empty row is let be), reps_<id>, kg_<id>, sec_<id>;
    Krugova (`rounds`) and "Pauza nakon kruga (s)" (`rest`). Then "+
    vježba" (`dodaj`: a row more, db.add_gym_row, at most 12) or a row's ✕
    (`ukloni`, its id: db.delete_gym_row, the page asks first while it
    holds a set; what was typed in that row goes with it, the save keeping
    it as stored), each after the save, so a refused save removes and adds
    nothing; back at the form, after "+ vježba" with the new row's picker
    focused (?red=); else "Kreni" (`kreni`, the setup's): Krug 1 open
    (?krug=1), or with every row empty the setup again, "Upiši bar jednu
    vježbu."; "Uredi"'s Spremi: the set back, "Spremljeno.". Refused: its
    sentence in the card, the form open again (?uredi=1). The form is read
    first, on the event loop, and the rest in the thread pool (29.11.2026:
    _gym_circuit_plan)."""
    form = await request.form()
    return await run_in_threadpool(_gym_circuit_plan, request, form, training_id, block_id)


def _gym_circuit_plan(request: Request, form, training_id: int, block_id: int):
    """POST …/blok/{bid}/plan after its form is read (gym_circuit_plan)."""
    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    b = _gym_block(t, block_id)

    def field(name: str) -> str:
        value = form.get(name)
        return value if isinstance(value, str) else ""

    staff = _gym_staff(request)
    drop = _id(field("ukloni"))
    drawn = [x for x in (_id(v) for v in field("stavke").split(",")) if x is not None]
    stored = {it.id: it for it in b.items}

    def row(iid: int) -> dict:
        if iid == drop and iid in stored:            # the row the ✕ takes out: as it is stored
            it = stored[iid]
            return {"exercise_id": it.exercise_id, "reps": it.reps, "kg": it.kg, "seconds": it.seconds}
        return {"exercise_id": _id(field(f"vjezba_{iid}")), "reps": _count(field(f"reps_{iid}")),
                "kg": db.read_item_kg(field(f"kg_{iid}")), "seconds": _count(field(f"sec_{iid}"))}

    try:
        if drop is not None and drop not in drawn:
            raise ValueError(db.GYM_CHANGED)
        rows = {iid: row(iid) for iid in drawn}
        if not db.save_gym_circuit(block_id, user.id, rows, _count(field("rounds")), _count(field("rest")),
                                   staff=staff, training_id=training_id):
            raise HTTPException(status_code=404)
        if drop is not None and not db.delete_gym_row(drop, user.id, staff=staff, training_id=training_id):
            raise ValueError(db.GYM_CHANGED)
        added = None
        if field("dodaj"):
            added = db.add_gym_row(block_id, user.id, staff=staff, training_id=training_id)
    except (ValueError, db.BookingError) as e:
        return _gym_back(training_id, "glavno", blok=block_id, uredi=1, error=str(e))
    if field("dodaj"):
        return _gym_back(training_id, f"red-{added}", blok=block_id, uredi=1, red=added)
    if drop is not None:
        return _gym_back(training_id, "glavno", blok=block_id, uredi=1)
    if field("spremi") and not b.rounds_saved:
        # the setup's "Spremi" (28.11.2026): written, and the next block that
        # holds no exercise opens, as an empty station's
        return _gym_saved(training_id, user.id, block_id)
    if field("kreni") and not b.rounds_saved:
        if all(r["exercise_id"] is None for r in rows.values()):
            # "Kreni" with every row empty (Fable's review, 27.11.2026): a Krug
            # needs an exercise, so the setup stays and says so; what was typed
            # is saved
            return _gym_back(training_id, "glavno", blok=block_id, uredi=1, error=db.NO_ROUND_EXERCISE)
        return _gym_back(training_id, "glavno", blok=block_id, krug=1)
    return _gym_back(training_id, "glavno", blok=block_id, ok=GYM_SAVED)


@app.post("/dvoranski/trening/{training_id}/blok/{block_id}/krug/{n}")
async def gym_round_save(request: Request, training_id: int, block_id: int, n: int):
    """A Krug of a Kružni set ("Krug 2 odrađen"; on a saved one "Spremi
    izmjene"): each row's inputs, reps_<item id>, kg_<item id>,
    sec_<item id> (its db.set_fields; every one empty: not done in this
    Krug) and the rows the page was drawn for (`stavke`), saved whole
    (db.save_gym_round). Back at it (?spremljen=<n>#krug-<b>-<n>: the Krug
    open under its ✓ with "Spremi izmjene", the next one under it), the
    pause bar counting the set's pause after a Krug at load (?odmor=, a
    first save's only: a correction is made during the pause). Refused
    ("Upiši bar jednu vježbu.", "Neispravan broj.", a page drawn for other
    rows, a Krug past its Krug: GYM_CHANGED): back at that Krug, open, its
    sentence in it, nothing saved. The form is read first, on the event
    loop, and the rest in the thread pool (29.11.2026: _gym_round_save)."""
    form = await request.form()
    return await run_in_threadpool(_gym_round_save, request, form, training_id, block_id, n)


def _gym_round_save(request: Request, form, training_id: int, block_id: int, n: int):
    """POST …/blok/{bid}/krug/{n} after its form is read (gym_round_save)."""
    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    b = _gym_block(t, block_id)

    def field(name: str) -> str:
        value = form.get(name)
        return value if isinstance(value, str) else ""

    rows = b.round_rows
    drawn = sorted(x for x in (_id(v) for v in field("stavke").split(",")) if x is not None)
    first = n not in b.rounds_saved
    try:
        if not b.circuit or not b.rounds or not 1 <= n <= b.rounds or drawn != sorted(it.id for it in rows):
            raise ValueError(db.GYM_CHANGED)
        raw = {it.id: {f: field(f"{SET_INPUTS[f]}_{it.id}") for f in db.set_fields(it)} for it in rows}
        sets = {it.id: None if all(not v.strip() for v in raw[it.id].values())
                else db.read_sets([raw[it.id]], db.set_fields(it))[0] for it in rows}
        saved = db.save_gym_round(block_id, user.id, n, sets, staff=_gym_staff(request), training_id=training_id)
    except (ValueError, db.BookingError) as e:
        return _gym_back(training_id, f"krug-{block_id}-{n}", blok=block_id, krug=n, error=str(e))
    if not saved:
        raise HTTPException(status_code=404)
    rest = b.rest_seconds if first else None
    return _gym_back(training_id, f"krug-{block_id}-{n}", blok=block_id, spremljen=n, odmor=rest or None)


@app.post("/dvoranski/trening/{training_id}/blok/{block_id}/krugovi")
def gym_rounds_change(request: Request, training_id: int, block_id: int, smjer: str = Form("")):
    """"+ krug" (`smjer` plus) and "− krug" (minus): a Kružni set's Krug one
    more, or its last one less, never a saved one ("Zadnji krug je već
    upisan — ne može se ukloniti.") and never below 1 (db.set_gym_rounds);
    back at it, the word in its card."""
    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    _gym_block(t, block_id)
    try:
        db.set_gym_rounds(block_id, user.id, {"plus": 1, "minus": -1}.get(smjer, 0), staff=_gym_staff(request),
                          training_id=training_id)
    except (ValueError, db.BookingError) as e:
        return _gym_back(training_id, "glavno", blok=block_id, error=str(e))
    return _gym_back(training_id, "glavno", blok=block_id)


@app.post("/dvoranski/trening/{training_id}/isprazni")
def gym_empty(request: Request, training_id: int):
    """"Isprazni trening": every block and its sets go, the training and its
    osvrt stay (db.empty_gym_training); its page offers the templates."""
    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    try:
        db.empty_gym_training(training_id, user.id, staff=_gym_staff(request))
    except db.BookingError as e:
        return _gym_back(training_id, error=str(e))
    return _gym_back(training_id, ok="Trening je ispražnjen.")


@app.post("/dvoranski/trening/{training_id}/datum")
def gym_day(request: Request, training_id: int, day: str = Form(""), time: str = Form("")):
    """"promijeni datum", a training made outside a termin's (no session, no
    title: GymTraining.outside; db.read_day's rules; db.set_gym_day): the
    member's the day alone, today or before, its time kept as stored (one
    he posts is ignored); since 28.11.2026 staff acting as him the day up
    to GYM_PLAN_DAYS ahead and its time (db.read_time; emptied, none), and
    one that counts against a gym plan of his judged as an add (its
    dospijeće, its cycle's paket). A termin's training, or one let go of its
    termin, has no such form: 404."""
    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if not t.outside:
        raise HTTPException(status_code=404)
    staff = _gym_staff(request)
    try:
        when = db.read_day(day, ahead=db.GYM_PLAN_DAYS if staff else 0)
        at = db.read_time(time) if staff else db.KEEP
        db.set_gym_day(training_id, user.id, when, at, staff=staff)
    except (ValueError, db.BookingError) as e:
        return _gym_back(training_id, error=str(e))
    return _gym_back(training_id, ok="Datum je spremljen.")


@app.post("/dvoranski/trening/{training_id}/obrisi")
def gym_delete(request: Request, training_id: int):
    """"Obriši trening", a training outside a termin's (or one let go of its
    termin), its blocks and osvrt with it (db.delete_gym_training); a
    termin's goes with its booking: 404 here. Then the tab (the karton for a
    viewer who has none)."""
    user, t = _gym_of(request, training_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if t.session_id is not None:
        raise HTTPException(status_code=404)
    try:
        db.delete_gym_training(training_id, user.id, staff=_gym_staff(request))
    except db.BookingError as e:
        return _gym_back(training_id, error=str(e))
    if _has_gym(user):                                # the tab for a member who has it, as the osvrt's save
        return RedirectResponse("/dvoranski?ok=Trening+je+obrisan.", status_code=303)
    return RedirectResponse("/karton?ok=Trening+je+obrisan.#osvrti", status_code=303)


# ---------- treninzi (custom training programmes) ----------

# The exercises' clips (the library, 30.10.2026): what a file may be by its
# extension, the content type it is stored and served with, and the bytes it
# must start with (sniffed, so a file of another kind renamed is refused
# before it is stored). An MP4 or a QuickTime .mov is ISO base media, its
# first box "ftyp" at byte 4; a WebM is EBML, 1A 45 DF A3 at byte 0.
_VIDEO_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}
_VIDEO_SIGNATURES = {".mp4": (4, b"ftyp"), ".mov": (4, b"ftyp"), ".webm": (0, b"\x1a\x45\xdf\xa3")}
_VIDEO_UNSUPPORTED = "Nepodržan format — dozvoljeno: mp4, mov, webm."


def _save_video(upload: UploadFile | None, prefix: str) -> str | None:
    """Store an uploaded clip, an exercise's or a day's intro video; its new
    file name, the prefix the caller names it by and a random part
    (vjezba-<id>-<hex>.<ext>, dan-<id>-<hex>.<ext>), or None when no file
    came (or an empty one).

    Spooled to a temp file in 1 MB chunks to a size cap, config.VIDEO_MAX_MB:
    a phone video can be huge and must fail cleanly, not fill the disk, and
    the cap trips BEFORE any byte reaches R2. Then its first bytes must be its
    kind's (_VIDEO_SIGNATURES). Raises ValueError with the Croatian sentence
    to show on a refusal. No transcoding (the spec): stored as it comes."""
    if upload is None or not (upload.filename or "").strip():
        return None
    import secrets
    import tempfile

    suffix = Path(upload.filename).suffix.lower()
    if suffix not in _VIDEO_TYPES:
        raise ValueError(_VIDEO_UNSUPPORTED)
    limit = config.VIDEO_MAX_MB * 1024 * 1024
    total, head = 0, b""
    fd, tmp_name = tempfile.mkstemp(suffix=suffix)
    tmp = Path(tmp_name)
    try:
        with open(fd, "wb") as f:
            while chunk := upload.file.read(1 << 20):
                total += len(chunk)
                if total > limit:
                    raise ValueError(f"Video je prevelik — najviše {config.VIDEO_MAX_MB} MB.")
                head += chunk[:max(0, 16 - len(head))]
                f.write(chunk)
        if total == 0:
            return None
        at, magic = _VIDEO_SIGNATURES[suffix]
        if head[at:at + len(magic)] != magic:
            raise ValueError(_VIDEO_UNSUPPORTED)
        name = f"{prefix}-{secrets.token_hex(8)}{suffix}"
        storage.save(name, tmp, _VIDEO_TYPES[suffix])
        return name
    finally:
        tmp.unlink(missing_ok=True)          # a refusal's bytes; a stored file has moved on already


# Where "Nova vježba →" in the day editor comes back to once the exercise
# is made: a path of the treninzi pages, nothing else (no other site, no
# other page of the app, no query).
_NATRAG = re.compile(r"/treninzi/[0-9A-Za-z/_-]*")


def _natrag(path: str | None) -> str | None:
    return path if path and _NATRAG.fullmatch(path) else None


def _id(value: str | None) -> int | None:
    """A posted or queried row id: ASCII digits, nine at most (an integer
    column's), else None. str.isdigit() would let "²" through to int()."""
    return int(value) if value and re.fullmatch(r"[0-9]{1,9}", value) else None


def _ids(values: list[str]) -> set[int]:
    """The ticked similar exercises, as posted (checkbox values): the ids."""
    return {i for i in map(_id, values) if i is not None}


def _program_or_403(request: Request, program_id: int):
    """(user, program) if the requester may SEE this programme, else raise.
    A client sees a programme only through an assignment; the library is
    trainer-only."""
    user = current_user(request)
    if user is None:
        return None, None
    p = db.get_program(program_id)
    if p is None:
        raise HTTPException(status_code=404)
    if not _is_staff(user):                          # staff see every programme (the owner too, 26.11.2026)
        # Paid product first, onboarding second: no active `online` plan means
        # no programme content at all; with a plan, the upitnik must still
        # route the client into a razina before assignments show.
        if not _has_online(user):
            raise HTTPException(status_code=403, detail="Online treninzi su dio zasebne članarine.")
        if db.get_onboarding(user.id) is None:
            raise HTTPException(status_code=403, detail="Prvo ispuni upitnik.")
        if not db.client_can_view(p, user.id):
            raise HTTPException(status_code=403, detail="Ovo nije tvoj trening.")
    return user, p


def _by_type(programs: list) -> list[tuple[str, str, list]]:
    """A razina's online programmes as a member's list groups them (since
    23.11.2026): one group per type that has one, in GOALS' order under its
    label; one of a type not among them (none can be made: both forms
    require a type) last, under no label."""
    groups = [(key, label, [p for p in programs if p.goal == key]) for key, label in upitnik.GOALS.items()]
    groups = [g for g in groups if g[2]]
    untyped = [p for p in programs if p.goal not in upitnik.GOALS]
    if untyped:
        groups.append(("", "", untyped))
    return groups


@app.get("/treninzi", response_class=HTMLResponse)
def treninzi(request: Request):
    user = current_user(request)
    if user is None:
        from urllib.parse import quote
        return RedirectResponse(f"/login?next={quote('/treninzi')}", status_code=303)
    if _is_staff(user):
        # staff's (the owner's too, whatever his flag) since 28.11.2026, build
        # 2 of the admin view: the member's list, not the table (the admin's
        # Treninzi → Online treninzi, /programi): every online programme, by
        # razina in LEVELS' order, each under its caption, a razina's by type
        # as a member's list is (a razina with none says so); a programme of
        # no razina is no member's, and no list's
        staff_groups = [(level, label, _by_type(db.programs_for_level(level))) for level, label in upitnik.LEVELS.items()]
        return templates.TemplateResponse(request, "treninzi.html", _ctx(
            request, user, staff_groups=staff_groups, groups=[], onboarding=None, has_plan=True, levels=upitnik.LEVELS))
    has_plan = _has_online(user)
    onboarding = db.get_onboarding(user.id) if has_plan else None
    # gates stack: no `online` plan -> only the gate card; with a plan but no
    # upitnik -> only the prompt; then the matched programmes render — the
    # whole online side is automatic, nothing is handed out per client.
    # Since 23.11.2026 every programme of his razina, whatever its type
    # (_by_type)
    programs = db.programs_for_level(onboarding.level) if onboarding else []
    return templates.TemplateResponse(request, "treninzi.html", _ctx(
        request, user, groups=_by_type(programs), onboarding=onboarding,
        has_plan=has_plan, levels=upitnik.LEVELS))


@app.get("/programi", response_class=HTMLResponse)
def programi(request: Request):
    """"Online treninzi", the admin's (28.11.2026, build 2 of the admin view:
    Treninzi → Online treninzi; staff's /treninzi until then): the table of
    every programme per razina, its type, its trainings and exercises (a
    template's empty slots beside them), a dvoranski one's chip, and "Novi
    program" (POST /treninzi, which keeps its address). Staff's (a member
    403, a guest to the login); the programme's and a day's editors lead
    back here."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    rows = db.all_programs()
    goal_order = list(upitnik.GOALS)
    # one section per razina, goals in a fixed order inside each
    groups = [{"label": label,
               "rows": sorted((r for r in rows if r[0].level == level),
                              key=lambda r: (goal_order.index(r[0].goal)
                                             if r[0].goal in upitnik.GOALS else 99,
                                             r[0].title))}
              for level, label in upitnik.LEVELS.items()]
    untagged = [r for r in rows if r[0].level not in upitnik.LEVELS]
    # a template's empty slots, said beside its count of exercises
    # (26.11.2026): "0 · 7 praznih mjesta", not "0 prazno!"
    slots = {pid: f"{n} {plural(n, 'prazno mjesto', 'prazna mjesta', 'praznih mjesta')}"
             for pid, n in db.program_slot_counts().items()}
    # the lead's sentence on dvoranski programmes prints only while one
    # exists (27.11.2026, build 3: no form makes a new one)
    return templates.TemplateResponse(request, "treninzi_admin.html", _ctx(
        request, user, groups=groups, untagged=untagged, slots=slots,
        levels=upitnik.LEVELS, goals=upitnik.GOALS,
        has_gym_programs=any(p.venue == "dvorana" for p, *_ in rows)))


# a programme's title at most (29.11.2026): the column's, programs.title
# String(160); the two forms' maxlength, the two routes' refusal
PROGRAM_TITLE_MAX = 160


@app.post("/treninzi")
def create_program(request: Request, title: str = Form(...), intro: str = Form(""),
                   level: str = Form(...), goal: str = Form(...)):
    """"Novi program": its title, type, razina and intro; then its editor,
    the programme with no day. Every new programme is online since
    27.11.2026 (build 3 of the dvoranski treninzi; the owner: "I dont like
    the fact that I need to go to 'Online treninzi' and create a new
    programme there which is not applicable to gym trainings": a gym
    training starts from Amir's templates, /dvoranski/predlosci): the form
    asks no Vrsta, and a posted `venue` is ignored (Online or Dvoranski from
    24.11.2026 until then). Its form is the admin's Online treninzi
    (/programi, 28.11.2026), where a refusal comes back."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    title = title.strip()
    if not title:
        return RedirectResponse("/programi?error=Naziv+je+obavezan.", status_code=303)
    if len(title) > PROGRAM_TITLE_MAX:               # the column's (29.11.2026: past it a 500)
        return RedirectResponse(f"/programi?error=Najviše+{PROGRAM_TITLE_MAX}+znakova.", status_code=303)
    if level not in upitnik.LEVELS or goal not in upitnik.GOALS:
        return RedirectResponse("/programi?error=Odaberi+razinu+i+tip+programa.", status_code=303)
    pid = db.create_program(title, intro.strip() or None, level, goal)
    return RedirectResponse(f"/treninzi/{pid}/uredi", status_code=303)


# ---------- the library of exercises (Amir's, 30.10.2026) ----------
# Declared before /treninzi/{program_id}: that path would take "vjezbe" for a
# programme's id.

# The tags under both exercise searches (23.11.2026: _tagbar.html): a tag at
# least this many exercises carry is a chip; one carried by a single
# exercise is not (on prod those are typos: "hip thurst", "bučice").
TAG_CHIP_MIN = 2


def _tag_chips() -> list[str]:
    """The library's tags that are chips, the most used first, each in its
    most frequent spelling (db.tag_counts)."""
    return [t for t, n in db.tag_counts() if n >= TAG_CHIP_MIN]


@app.get("/treninzi/vjezbe", response_class=HTMLResponse)
def vjezbe(request: Request, q: str = ""):
    """The library: every exercise in the alphabet's order, its tags, whether
    it has a clip and how many programmes hold it. The search filters as it
    is typed since 23.11.2026 (the owner: "I want this to be in real time
    i.e. when I search the dropdown changes"), so every row is on the page,
    `q` or not: each with whether `q` keeps it (models.matches: every word
    in the name or the tags, folded), and the page's script hides the
    others as the box changes. The server marks them `hidden` too: that is
    the page without the script, and what a reload of the address the
    script keeps (?q=…) opens on. Under the search the tags as chips
    (23.11.2026, _tag_chips): without the script each links to its ?q=,
    the one that is the whole of `q` (`tag_on`, folded) pressed."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    q = " ".join(q.split())
    rows = [(e, n, matches(q, e.name, e.tags)) for e, n in db.exercises()]
    tags = _tag_chips()
    tag_on = next((t for t in tags if fold(t) == fold(q)), "") if q else ""
    return templates.TemplateResponse(request, "vjezbe.html", _ctx(
        request, user, rows=rows, q=q, found=sum(1 for *_, hit in rows if hit), total=len(rows),
        tags=tags, tag_on=tag_on))


def _exercise_page(request: Request, user, e, form: dict | None = None, error: str | None = None,
                   natrag: str | None = None, status_code: int = 200):
    """An exercise's form page: a new one (e None) or one of the library. With
    `form`, what was posted and refused (a name taken, say), shown again under
    the error. "Zamjene za ovu vježbu" (since 4.11.2026 a swap has a
    direction): every other exercise to tick, a tick a swap this one -> that
    one, the ticked ones first, each group in the alphabet's order. `reverse`
    is the exercises this one may stand in for (the reverse rows, as
    stored): a ticked row among them is a mutual pair and carries "u oba
    smjera" (an unticked one nothing), and the line under the list names
    them all (Exercise.stands_in_for). `prepared` (29.11.2026): how many gym
    items hold it with no set saved, and of how many members' trainings
    (db.prepared_gym_items), which the delete empties: its question says
    so."""
    if form is None:
        form = ({"name": e.name, "instructions": e.instructions, "rep_note": e.rep_note, "tags": e.tags,
                 "alternatives": {a.id for a in e.alternatives}} if e is not None else
                {"name": "", "instructions": "", "rep_note": "", "tags": "", "alternatives": set()})
    choices = [x for x, _ in db.exercises() if e is None or x.id != e.id]
    choices.sort(key=lambda x: x.id not in form["alternatives"])      # stable: the alphabet within each
    return templates.TemplateResponse(request, "vjezba.html", _ctx(
        request, user, e=e, v=form, choices=choices, error=error, natrag=natrag,
        reverse={x.id for x in e.stands_in_for} if e is not None else set(),
        programs=db.exercise_programs(e.id) if e is not None else [],
        prepared=db.prepared_gym_items(e.id) if e is not None else (0, 0),
        video_max_mb=config.VIDEO_MAX_MB), status_code=status_code)


@app.get("/treninzi/vjezbe/nova", response_class=HTMLResponse)
def vjezba_nova_page(request: Request, natrag: str = ""):
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    return _exercise_page(request, user, None, natrag=_natrag(natrag))


@app.post("/treninzi/vjezbe/nova")
def vjezba_nova(request: Request, name: str = Form(""), instructions: str = Form(""),
                rep_note: str = Form(""), tags: str = Form(""), alternative: list[str] = Form([]),
                natrag: str = Form("")):
    """Make the exercise, then its page (to add the clip), or back where
    "Nova vježba →" came from (`natrag`, a day's editor), the new exercise
    chosen in its picker."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote
    back, wanted = _natrag(natrag), _ids(alternative)
    try:
        eid = db.create_exercise(name, instructions, rep_note, tags, wanted, user.id)
    except ValueError as err:
        form = {"name": name, "instructions": instructions, "rep_note": rep_note, "tags": tags, "alternatives": wanted}
        return _exercise_page(request, user, None, form=form, error=str(err), natrag=back, status_code=400)
    if back:
        return RedirectResponse(f"{back}?vjezba={eid}&ok={quote('Vježba je spremljena.')}#dodaj", status_code=303)
    return RedirectResponse(f"/treninzi/vjezbe/{eid}?ok={quote('Vježba je spremljena — dodaj joj video.')}",
                            status_code=303)


@app.get("/treninzi/vjezbe/{exercise_id}", response_class=HTMLResponse)
def vjezba_page(request: Request, exercise_id: int):
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    e = db.exercise(exercise_id)
    if e is None:
        raise HTTPException(status_code=404)
    return _exercise_page(request, user, e)


@app.post("/treninzi/vjezbe/{exercise_id}")
def vjezba_save(request: Request, exercise_id: int, name: str = Form(""), instructions: str = Form(""),
                rep_note: str = Form(""), tags: str = Form(""), alternative: list[str] = Form([])):
    """The form's one POST: the texts and the exercises a client may swap
    this one for (its own direction) together."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    wanted = _ids(alternative)
    try:
        saved = db.update_exercise(exercise_id, name, instructions, rep_note, tags, wanted, user.id)
    except ValueError as err:
        e = db.exercise(exercise_id)
        if e is None:
            raise HTTPException(status_code=404)
        form = {"name": name, "instructions": instructions, "rep_note": rep_note, "tags": tags, "alternatives": wanted}
        return _exercise_page(request, user, e, form=form, error=str(err), status_code=400)
    if not saved:
        raise HTTPException(status_code=404)
    return RedirectResponse(f"/treninzi/vjezbe/{exercise_id}?ok=Spremljeno.", status_code=303)


@app.post("/treninzi/vjezbe/{exercise_id}/video")
def vjezba_video(request: Request, exercise_id: int, video: UploadFile | None = File(None)):
    """Store a clip and put it on the exercise; the one it had goes from
    storage once the row names the new one. Sync on purpose: FastAPI runs it
    in a thread, so storing 100 MB (to R2 on the box) never holds up the
    event loop."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote
    back = f"/treninzi/vjezbe/{exercise_id}"
    if db.exercise(exercise_id) is None:
        raise HTTPException(status_code=404)
    try:
        name = _save_video(video, f"vjezba-{exercise_id}")
    except ValueError as err:
        return RedirectResponse(f"{back}?error={quote(str(err))}", status_code=303)
    if name is None:
        return RedirectResponse(f"{back}?error={quote('Odaberi video.')}", status_code=303)
    try:
        old = db.set_exercise_video(exercise_id, name, user.id)
    except LookupError:                          # the exercise deleted while its clip went up
        storage.delete(name)
        raise HTTPException(status_code=404)
    if old:
        storage.delete(old)
    return RedirectResponse(f"{back}?ok={quote('Video je spremljen.')}", status_code=303)


@app.post("/treninzi/vjezbe/{exercise_id}/video/ukloni")
def vjezba_video_ukloni(request: Request, exercise_id: int):
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    try:
        old = db.set_exercise_video(exercise_id, None, user.id)
    except LookupError:
        raise HTTPException(status_code=404)
    if old:
        storage.delete(old)
    return RedirectResponse(f"/treninzi/vjezbe/{exercise_id}?ok=Video+je+uklonjen.", status_code=303)


@app.post("/treninzi/vjezbe/{exercise_id}/obrisi")
def vjezba_obrisi(request: Request, exercise_id: int):
    """Delete an exercise, whatever holds it (4.11.2026), then its clip: it
    leaves every training (day) that held it, the trainings stay. Back on
    the library, the flash saying how many trainings it left ("Vježba je
    obrisana i maknuta iz 3 treninga."), or "Vježba je obrisana." when none
    held it (or it was gone already)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote
    video, days = db.delete_exercise(exercise_id) or (None, 0)
    if video:
        storage.delete(video)
    said = f"Vježba je obrisana i maknuta iz {days} treninga." if days else "Vježba je obrisana."
    return RedirectResponse(f"/treninzi/vjezbe?ok={quote(said)}", status_code=303)


@app.get("/treninzi/{program_id}", response_class=HTMLResponse)
def program_view(request: Request, program_id: int):
    """A programme: its intro, then its days as cards, each a link to its
    page and saying the viewer's state on it (30.10.2026: "odrađen 2×", "u
    tijeku", since 31.10.2026 "nedovršen" for a pass open too long; nothing
    for a day never done; db.day_states, one query)."""
    user, p = _program_or_403(request, program_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request, "trening_view.html", _ctx(
        request, user, p=p, states=db.day_states(user.id, [d.id for d in p.days])))


def _day_or_404(program_id: int, day_id: int):
    """A day of this programme, its items loaded; 404 when it is gone or is
    another programme's."""
    day = db.get_day(day_id)
    if day is None or day.program_id != program_id:
        raise HTTPException(status_code=404)
    return day


def _day_items(day) -> list:
    """The day's exercises in its display order, its sections in their
    order, each in position order (ProgramDay.by_section). The player walks
    them as steps (_steps: a circuit part round by round). A slot
    (26.11.2026: a dvoranski day's row with no exercise yet) is none of
    them: no step, no mark, not counted (ProgramDay.exercise_items)."""
    return day.exercise_items


@dataclass(frozen=True)
class Step:
    """One screen of the player: an exercise of the day (`item`, a
    ProgramDayItem), or since 25.11.2026 one round of a circuit part (the
    owner's note to Amir: "on označi koje krugove koje je odradio"):
    `round` (1-based), the part's circuit (ProgramDayCircuit) and its
    exercises (`items`, the day's order), `item` None. Until then (since
    24.11.2026) a circuit's step was one exercise of one round."""
    item: object | None = None
    round: int | None = None
    circuit: object | None = None
    items: tuple = ()

    @property
    def item_ids(self) -> list[int]:
        """The exercises on its screen: a normal step's one, a round's every one."""
        return [self.item.id] if self.item is not None else [it.id for it in self.items]


def _steps(day, items: list) -> list[Step]:
    """The player's steps through a day: `items` in the day's display order
    (_day_items), a normal part one step per item, a circuit part
    (ProgramDay.circuit) one step per round, its every exercise on it
    (25.11.2026; round 1, round 2, …). The player's k indexes them,
    1-based: step k is steps[k - 1]. A day with no circuit is its items,
    one step each, as ever."""
    parts: dict[str, list] = {}
    for it in items:                         # in display order: the parts come in SECTIONS' order
        parts.setdefault(it.section, []).append(it)
    steps: list[Step] = []
    for section, rows in parts.items():
        circ = day.circuit(section)
        if circ is None:
            steps += [Step(it) for it in rows]
            continue
        steps += [Step(round=r, circuit=circ, items=tuple(rows)) for r in range(1, circ.rounds + 1)]
    return steps


def _rounds_of(entry) -> set[int]:
    """The rounds a pass's entry (WorkoutLog.done_items') holds a set of: a
    circuit's exercise's, each set carrying its round
    (db.save_circuit_round)."""
    sets = entry.get("sets") if isinstance(entry, dict) and isinstance(entry.get("sets"), list) else []
    return {s["round"] for s in sets if isinstance(s, dict) and type(s.get("round")) is int}


def _saved(step: Step, done: dict) -> bool:
    """Whether the pass (its done_items) saved a step: a normal step when
    its item has an entry, a round when any exercise of it holds a set of
    that round (25.11.2026: an exercise left empty is not done in it)."""
    if step.item is not None:
        return step.item.id in done
    return any(step.round in _rounds_of(done.get(it.id)) for it in step.items)


@dataclass(frozen=True)
class Mark:
    """An exercise's saved mark (_marks): `text` "✓" or "2/3", `label` its
    words for a screen reader ("spremljeno 2 od 3 kruga")."""
    text: str
    label: str

    @property
    def full(self) -> bool:
        return self.text == "✓"


def _marks(day, items: list, done: dict) -> dict[int, Mark]:
    """Each exercise's saved mark while a pass is open, the day page's list
    and the player's: "✓" saved (a circuit's exercise: every round), "2/3"
    a circuit's exercise some of whose rounds are saved (24.11.2026); an
    exercise with nothing saved is not in it."""
    marks = {}
    for it in items:
        if it.id not in done:
            continue
        circ = day.circuit(it.section)
        n = None if circ is None else len({r for r in _rounds_of(done[it.id]) if r <= circ.rounds})
        if circ is None or n >= circ.rounds:
            marks[it.id] = Mark("✓", "spremljeno")
        elif n:
            marks[it.id] = Mark(f"{n}/{circ.rounds}", f"spremljeno {n} od {circ.rounds} "
                                                      + plural(circ.rounds, "kruga", "kruga", "krugova"))
    return marks


def _date_text(d: date) -> str:
    """A pass's day as the history prints it: "12.11.", "12.11.2025." in
    another year."""
    return f"{d.day}.{d.month}." + (f"{d.year}." if d.year != config.today().year else "")


templates.env.globals["pass_date"] = _date_text


def _when_text(d: date) -> str:
    """A day as the day page says it: "danas", "jučer", else its date
    (_date_text). The finish screen's stale sentence too (pass_when)."""
    today = config.today()
    return "danas" if d == today else "jučer" if d == today - timedelta(days=1) else _date_text(d)


templates.env.globals["pass_when"] = _when_text


def _state_line(state: dict, done_n: int, n_items: int, stale: bool) -> str:
    """The viewer's state on a day (db.day_state), in the day page's words:
    a pass in progress first (`stale`, its WorkoutLog.stale as the route
    judged it: one open too long, how much of the day's `n_items` it saved,
    `done_n`, and that it can only be finished or dropped, 31.10.2026; a day
    that holds no exercise now, every exercise the pass saved: "2 vježbe",
    WorkoutLog.done_text, 4.11.2026), then how often and when last, else
    none. The two lines that name no value ("U tijeku — nastavi gdje si
    stao/la.", "Još nije odrađen.") are copy slots since 25.11.2026,
    dan.state.open / .new, which the template prints: "" for those."""
    if state["open"] is not None:
        if stale:
            count = (f"{done_n} od {n_items} {plural(n_items, 'vježbe', 'vježbe', 'vježbi')}" if n_items
                     else state["open"].done_text)
            return (f"Nedovršen trening od {_when_text(state['open'].date)} ({count}) — nastavak nije moguć: "
                    "završi ga ili ga odbaci.")
        return ""
    if state["count"]:
        return f"Odrađen {state['count']}× · zadnji put {_when_text(state['last'])}"
    return ""


@app.get("/treninzi/{program_id}/dan/{day_id}", response_class=HTMLResponse)
def program_day_view(request: Request, program_id: int, day_id: int):
    """A day of a programme, the client's page (the trainer's too): its
    intro and intro video, then the whole list of its exercises in their
    sections, each with its dose, rest and note, its clip opened in place.
    Since 30.10.2026 (stage 3, the player) the viewer's state on it under
    the lead ("Još nije odrađen." / "Odrađen 2× · zadnji put 12.11." / "U
    tijeku — …"), "Kreni" into the player (or "Nastavi", with "Odbaci
    započeti trening", while a pass is open, whose saved exercises the list
    ticks), and at the bottom his last five passes ("Povijest"), each with
    its sets. A pass open too long (31.10.2026, WorkoutLog.stale) says so
    ("Nedovršen trening od jučer (6 od 8 vježbi) — …"), and "Završi trening"
    (its finish screen) stands in Kreni's place, Odbaci beside it. A circuit
    part (24.11.2026, kružni trening) says so under its caption, its rows
    the dose of a round, and while a pass is open a row's mark says its
    rounds (_marks: "✓" every round, "2/3" some)."""
    user, p = _program_or_403(request, program_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    day = _day_or_404(program_id, day_id)
    state = db.day_state(user.id, day_id)
    items, log = _day_items(day), state["open"]
    done = log.done_items if log is not None else {}
    stale = log is not None and log.stale()
    return templates.TemplateResponse(request, "trening_day.html", _ctx(
        request, user, p=p, day=day, state=state, stale=stale,
        state_line=_state_line(state, sum(1 for it in items if it.id in done), len(items), stale),
        marks=_marks(day, items, done), history=db.passes(user.id, day_id, limit=5), order=[it.id for it in items],
        feelings=FEELING_LABELS))


# ---------- the player (30.10.2026, stage 3 of the online treninzi spec) ----------
# The owner: a client does a day exercise by exercise, as on Shape Club's Gym
# Program page, the set log prefilled as Shape does it (reps from the plan,
# kg from the last saved log), the whole list beside it, the swap among the
# similar exercises, the osvrt at the end, and every pass kept. "Kreni" on a
# day opens a pass (db.start_pass), each exercise's screen saves its set log
# (db.save_sets) and may swap it (db.swap_exercise), the finish screen's
# osvrt closes it (db.finish_pass), "Odbaci" drops it (db.drop_pass). Every
# route goes through _program_or_403 and the day check, as the day's page: a
# client reaches only his matched programmes' days; staff may use it too,
# their passes their own (on the days, and since 24.11.2026 on their own
# karton's diary).
# A pass with no activity for PASS_STALE_HOURS (31.10.2026, the owner: no
# hanging training; WorkoutLog.stale) cannot be continued: Kreni / Nastavi,
# an exercise's screen, its save and its swap all lead to the finish screen,
# where it is finished or dropped. Leaving the player or the finish screen
# asks first (_pass_leave.html, the page's script).

def _day_base(program_id: int, day_id: int) -> str:
    return f"/treninzi/{program_id}/dan/{day_id}"


def _next_k(steps: list[Step], log) -> int:
    """Where "Kreni" / "Nastavi" lands: the first step the pass has not
    saved (_saved: a circuit's step its round), the last when it has saved
    them all."""
    done = log.done_items
    return next((n for n, st in enumerate(steps, start=1) if not _saved(st, done)), len(steps))


def _step_rest(step: Step) -> int | None:
    """The rest after a step, in seconds, which rides on its save's redirect
    (?odmor=: the next step's screen counts it down): a normal step's its
    item's rest after it; a round's the circuit's rest after a round, after
    the final round too (the pause before the next part), and nothing else
    (25.11.2026: no pause between a circuit's exercises, so no fallback to
    an exercise's own). None for none or 0."""
    if step.circuit is not None:
        return step.circuit.rest_seconds or None
    return step.item.rest_after_seconds or None


# the bar over the player: one segment per step while the day has at most
# this many, a single track past them (24.11.2026: a circuit multiplies the
# steps, and 60 segments do not fit a phone)
SEGMENTS_MAX = 40


def _kg_value(kg) -> str:
    """A weight as a number input's value: "20", "2.5" (its dot); "" for
    none (0)."""
    return f"{float(kg):g}" if kg else ""


# an item's planned weight in the day editor's Kilaža (kg) input (25.11.2026)
templates.env.filters["kg_value"] = _kg_value


def _set_values(st: dict) -> dict:
    """A saved set as its inputs' values, {"reps", "kg", "sec"}."""
    return {"reps": str(st.get("reps", "")), "kg": _kg_value(st.get("kg")), "sec": str(st.get("seconds", ""))}


def _first_values(it, st: dict | None, load) -> dict:
    """A set's first values in the player, {"reps", "kg", "sec"} as its
    inputs' values, from `st`, the client's set of last time at this place
    as the next time fills it (db.next_load's `next`: adjusted by the
    rating's band, as he did it with none; None when he never logged the
    exercise), and the plan (`it`): the PON. his reps when he rated an
    exercise he did with no weight (load.kind "reps"), else the plan's; the
    SEK. his seconds when he rated a timed one, else the plan's; the KG his
    weight when the set has one, else the plan's kg (25.11.2026), else
    none. With no rating that is the prefill as it was before the rating:
    the plan's reps and seconds, the last weights."""
    rated = load is not None and load.rated and st is not None
    reps = st.get("reps") if rated and load.kind == "reps" and "reps" in st else it.reps
    sec = st.get("seconds") if rated and load.kind == "seconds" and "seconds" in st else it.seconds
    kg = st.get("kg") if st is not None and (st.get("kg") or 0) > 0 else it.kg
    return {"reps": "" if reps is None else str(reps), "kg": _kg_value(kg), "sec": "" if sec is None else str(sec)}


def _at(sets: list, i: int):
    """Set i of a list, the last one's past them; None for none."""
    return (sets[i] if i < len(sets) else sets[-1]) if sets else None


def _log_rows(it, entry: dict | None, load) -> list[dict]:
    """The set log's rows for an item, as the player prints them, each
    {"reps", "kg", "sec": an input's value, "extra": a set past the plan's}
    (the page shows the item's fields of them, db.set_fields: reps and kg,
    seconds, or since 24.11.2026 reps and seconds): the sets this pass
    saved for it, as saved; else a row per planned set (the plan's sets, 1
    when it says none, MAX_SETS at most), each from the client's last time
    as the next time fills it (`load`, db.next_load: set i's, the last
    one's for a set past them) and the plan (_first_values: its reps and
    seconds, and since 25.11.2026 its kg where he has no weight); then one
    empty row more ("dodatna serija"), while there is room."""
    planned = min(it.sets or 1, db.MAX_SETS)
    if entry is not None:
        rows = [_set_values(s) for s in entry.get("sets", []) if isinstance(s, dict)]
    else:
        src = list(load.next) if load is not None else []
        rows = [_first_values(it, _at(src, i), load) for i in range(planned)]
    if len(rows) < db.MAX_SETS:
        rows.append({"reps": "", "kg": "", "sec": ""})
    for n, row in enumerate(rows, start=1):
        row["extra"] = n > planned
    return rows


def _round_blocks(user, log, step: Step, by_id: dict) -> list[dict]:
    """A round's exercises as its screen shows them (25.11.2026), in the
    day's order, each {"it", "ex" (the exercise done: the similar one the
    pass swapped in, else the plan's), "fields" (db.set_fields), "dose" (the
    planned dose of a round, round_dose, and after a rating the word for
    the next time: "10 ponavljanja · malo lakše"), "reps", "kg", "sec" (the
    inputs' first values)}: what this pass saved for it in this round, as
    saved; else _first_values from the set of this round's place last time
    (db.next_loads, this pass's entries of the round's exercises left out:
    the rounds before are this training, not last time) and, for the
    weight, this pass's in the round before when it has one."""
    done, swaps = log.done_items, log.swap_items
    exs = {it.id: by_id.get(swaps.get(it.id)) or by_id.get(it.exercise_id) or it.exercise for it in step.items}
    loads = db.next_loads(user.id, {ex.id for ex in exs.values()}, {(log.id, it.id) for it in step.items})
    blocks = []
    for it in step.items:
        ex, entry = exs[it.id], done.get(it.id)
        load = loads.get(ex.id)
        sets = [s for s in entry.get("sets", []) if isinstance(s, dict)] if isinstance(entry, dict) else []
        mine = next((s for s in sets if s.get("round") == step.round), None)
        if mine is not None:
            values = _set_values(mine)
        else:
            values = _first_values(it, _at(list(load.next) if load else [], step.round - 1), load)
            before = next((s for s in sets if s.get("round") == step.round - 1), None)
            if before is not None and (before.get("kg") or 0) > 0:
                values["kg"] = _kg_value(before["kg"])
        dose = " · ".join(w for w in (it.round_dose, load.short if load else "") if w)
        blocks.append({"it": it, "ex": ex, "fields": db.set_fields(it), "dose": dose, **values})
    return blocks


def _next_line(load) -> str:
    """The card's line under the dose (25.11.2026) when the client's newest
    entry of the exercise has a rating: "Prošli put (23.11.): 10 × 20 kg,
    težina 5 — malo više: 21 kg." ("…, težina 8 — ostaje isto.", "…,
    težina 9 — malo lakše: 18 kg."; reps and seconds in their own words,
    "… — malo više: 11 ponavljanja."); "" with no rating."""
    if load is None or not load.rated:
        return ""
    line = f"Prošli put ({_date_text(load.on)}): {load.done_text}, težina {load.effort} — {load.word}"
    return line + ("." if load.band == "same" else f": {load.next_text}.")


def _player(request: Request, user, p, day, steps: list[Step], k: int, log, error: str | None = None,
            posted=None, effort: int | None = None, status_code: int = 200, odmor: int | None = None):
    """Step k's screen in the pass `log` (_steps: an exercise, or since
    25.11.2026 a round of a circuit part): the bar (one segment per step, a
    single track past SEGMENTS_MAX), then an exercise's clip with ‹ ›, its
    card (the swapped one's name, clip and cues when the pass swapped it,
    "Zamjena za: …" naming the plan's; under the dose the line for the
    next time, _next_line), its set log (_log_rows; `posted`, what a
    refused save sent, kept under `error`), the rating (its entry's, or
    `effort` as posted) and the swap list (the plan's exercise's similar
    exercises, "Vrati …" first when swapped); or a round's card
    ("KRUŽNI DIO", "Krug 2 od 3", the part's name, its exercises with
    their inputs, _round_blocks, or `posted`'s; the round's rating; no
    clip box, no swap); and the day's whole list, each row a link to its
    exercise's first step not saved (its first when all are; a circuit's
    exercise its part's first round not saved), the exercises on screen
    ringed, its mark (_marks). `odmor` is the rest the client takes before
    this step (seconds, from the previous one's save: the form's
    data-odmor, which the script counts down at load); None for none."""
    step = steps[k - 1]
    it, circ = step.item, step.circuit
    items = _day_items(day)
    done, swaps = log.done_items, log.swap_items
    on_screen = [it] if it is not None else list(step.items)
    by_id = db.exercises_by_id({x.exercise_id for x in on_screen} | set(swaps.values()))
    step_saved = [_saved(st, done) for st in steps]
    first, unsaved = {}, {}
    for n, st in enumerate(steps, start=1):
        for item_id in st.item_ids:
            first.setdefault(item_id, n)
            if not step_saved[n - 1]:
                unsaved.setdefault(item_id, n)
    view = dict(
        p=p, day=day, items=items, steps=steps, step=step, k=k, n_steps=len(steps), n_items=len(items), log=log,
        done=done, done_n=sum(1 for x in items if x.id in done), saved=step_saved[k - 1], step_saved=step_saved,
        segments=len(steps) <= SEGMENTS_MAX, track=round(sum(step_saved) * 100 / len(steps), 2),
        links={item_id: unsaved.get(item_id, n) for item_id, n in first.items()}, cur=set(step.item_ids),
        marks=_marks(day, items, done), max_sets=db.MAX_SETS, odmor=odmor,
        swap_names={x.id: by_id[swaps[x.id]].name for x in items if x.id in swaps and swaps[x.id] in by_id},
        error=error or request.query_params.get("error"), base=_day_base(p.id, day.id))
    # the rests as their values ("60 s"; "" for none): the template prints
    # each after its words, copy slots since 25.11.2026 ("Odmor nakon kruga:",
    # "Odmor između serija:", "Odmor nakon vježbe:")
    if it is None:                                   # a round of a circuit part (25.11.2026)
        # its h1 and the page's title the part as the day names it (26.11.2026: "Krug 1", else "Glavni dio A")
        view.update(it=None, blocks=posted if posted is not None else _round_blocks(user, log, step, by_id),
                    effort=effort, title=day.part_label(circ.section), round_rest=circ.rest_text)
    else:
        planned = by_id.get(it.exercise_id) or it.exercise
        swapped = by_id.get(swaps[it.id]) if it.id in swaps else None
        ex = swapped or planned
        entry = done.get(it.id)
        load = db.next_load(user.id, ex.id, {(log.id, it.id)})
        view.update(it=it, ex=ex, planned=planned, swapped=swapped, title=ex.name,
                    alternatives=[a for a in planned.alternatives if swapped is None or a.id != swapped.id],
                    dose=it.dose, rest_between=it.rest_text, rest_after=it.rest_after_text, next_line=_next_line(load),
                    rows=posted if posted is not None else _log_rows(it, entry, load),
                    effort=effort if posted is not None else effort_of(entry), fields=db.set_fields(it))
    return templates.TemplateResponse(request, "trening_player.html", _ctx(request, user, **view),
                                      status_code=status_code)


def _pass_day(request: Request, program_id: int, day_id: int):
    """(user, programme, day, its steps: _steps) for the player's routes,
    or (None, …) for a guest; 403 / 404 as the day's page."""
    user, p = _program_or_403(request, program_id)
    if user is None:
        return None, None, None, None
    day = _day_or_404(program_id, day_id)
    return user, p, day, _steps(day, _day_items(day))


@app.post("/treninzi/{program_id}/dan/{day_id}/kreni")
def pass_start(request: Request, program_id: int, day_id: int):
    """"Kreni" (and "Nastavi": the same form): the viewer's pass through the
    day, a new one or the one in progress, then the first step it has not
    saved (step 1 of a new one; the last when all are; a circuit's round is
    saved when an exercise of it holds a set of it, _saved). A day with no exercise starts
    nothing, and a pass left open on it (its exercises deleted since,
    4.11.2026) goes to its finish screen (_past_the_end); a pass in progress
    that is stale (open too long) is not continued: its finish screen."""
    user, p, day, steps = _pass_day(request, program_id, day_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    base = _day_base(program_id, day_id)
    if not steps:
        if db.open_pass(user.id, day_id) is not None:
            return _past_the_end(base, steps)
        return RedirectResponse(base, status_code=303)
    log = db.start_pass(user.id, p, day)
    if log.stale():
        return RedirectResponse(f"{base}/kraj", status_code=303)
    return RedirectResponse(f"{base}/vjezba/{_next_k(steps, log)}", status_code=303)


# a save whose page was drawn for another list (its hidden item is not
# exercise k's: an exercise deleted from the day, or moved, since)
DAY_CHANGED = "Trening se u međuvremenu promijenio — provjeri vježbu i spremi ponovno."
# a set log's field (db.SET_SHAPES) -> its inputs' name on the page, n the row: reps_n, kg_n, sec_n
SET_INPUTS = {"reps": "reps", "kg": "kg", "seconds": "sec"}


def _past_the_end(base: str, steps: list) -> RedirectResponse:
    """Where a k past the day's count of steps goes, with a pass in progress
    (4.11.2026: an exercise deleted from the library leaves the day while a
    client is on its player, his page still counting the old list; since
    24.11.2026 a circuit switched off or given fewer rounds does the same):
    the day's last step, or the finish screen when none is left."""
    return RedirectResponse(f"{base}/vjezba/{len(steps)}" if steps else f"{base}/kraj", status_code=303)


@app.get("/treninzi/{program_id}/dan/{day_id}/vjezba/{k}", response_class=HTMLResponse)
def pass_exercise(request: Request, program_id: int, day_id: int, k: int, odmor: str = ""):
    """Step k of the day (1-based, its display order: _steps, an exercise,
    in a circuit part one round of it) in the viewer's pass in progress; k
    below 1 is 404, and without a pass in progress the day's page (where
    "Kreni" is), with a stale one (open too long) its finish screen. A k
    past the day's count of steps goes to its last step, or to the finish
    screen when it has none left (_past_the_end). `odmor` (the previous
    step's save: its rest after it, in seconds) starts the rest bar at
    load: an int 1–3600, anything else is ignored."""
    user, p, day, steps = _pass_day(request, program_id, day_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if k < 1:
        raise HTTPException(status_code=404)
    base = _day_base(program_id, day_id)
    log = db.open_pass(user.id, day_id)
    if log is None:
        return RedirectResponse(base, status_code=303)
    if log.stale():
        return RedirectResponse(f"{base}/kraj", status_code=303)
    if k > len(steps):
        return _past_the_end(base, steps)
    rest = _id(odmor)
    return _player(request, user, p, day, steps, k, log, odmor=rest if rest is not None and 1 <= rest <= 3600 else None)


@app.post("/treninzi/{program_id}/dan/{day_id}/vjezba/{k}")
async def pass_save(request: Request, program_id: int, day_id: int, k: int):
    """Exercise k's "Spremi": its set log, `rows` rows of reps_n and kg_n (a
    timed exercise's sec_n; since 24.11.2026 one that asks reps and seconds
    reps_n and sec_n: the item's db.set_fields), read by db.read_sets, and
    since 25.11.2026 its rating (`effort`, 1–10 or none: db.read_effort),
    saved into the pass (db.save_sets: the exercise done, the swapped one
    when swapped); then the next exercise, or the finish screen after the
    last. When the day's item (the plan's, swapped or not) has a rest after
    it, the next exercise comes with it (?odmor=<seconds>: its screen counts it down);
    the finish screen never does. A refusal comes back as the screen, its
    sentence under the name and what was typed kept. A stale pass (open too
    long) saves nothing: its finish screen. k below 1 is 404; a k past the
    day's count saves nothing either: the day's last exercise, or the
    finish screen when it has none left (_past_the_end). The form names its
    item (`item`, 4.11.2026): one that is not exercise k's now, or none, is
    refused as a bad number is (DAY_CHANGED), nothing saved: the page was
    drawn before the day changed, and its sets are not this exercise's (a
    `round` posted to it too: a round's page).
    A circuit's round (25.11.2026: one screen per round, its one button
    "Krug 2 odrađen") posts each exercise's inputs, reps_<item id>,
    kg_<item id>, sec_<item id> (its db.set_fields), the round's rating,
    and names its part (`part`, the section's key) and its `round`: either
    not step k's now is refused as a changed day is. An exercise with every
    input empty is not done in the round; the round is saved into the pass
    whole (db.save_circuit_round), "Upiši bar jednu vježbu." when nothing
    is done, and the next step comes with the circuit's rest after a round
    (_step_rest). The form is read first, on the event loop, and the rest
    in the thread pool (29.11.2026: _pass_save)."""
    form = await request.form()
    return await run_in_threadpool(_pass_save, request, form, program_id, day_id, k)


def _pass_save(request: Request, form, program_id: int, day_id: int, k: int):
    """POST …/vjezba/{k} after its form is read (pass_save)."""
    user, p, day, steps = _pass_day(request, program_id, day_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if k < 1:
        raise HTTPException(status_code=404)
    base = _day_base(program_id, day_id)
    log = db.open_pass(user.id, day_id)
    if log is None:
        return RedirectResponse(base, status_code=303)
    if log.stale():
        return RedirectResponse(f"{base}/kraj", status_code=303)
    if k > len(steps):
        return _past_the_end(base, steps)

    def field(name: str) -> str:
        value = form.get(name)
        return value if isinstance(value, str) else ""

    step = steps[k - 1]
    rated = _id(field("effort"))                     # a refused screen keeps the rating chosen, when it is one
    rated = rated if rated is not None and 1 <= rated <= 10 else None
    if step.item is None:
        return _round_save(request, user, p, day, steps, k, log, field, rated)
    it = step.item
    fields = db.set_fields(it)
    n = min(max(_id(field("rows")) or 1, 1), 30)
    raw = [{f: field(f"{SET_INPUTS[f]}_{i}") for f in fields} for i in range(1, n + 1)]

    def refused(sentence: str):
        # the screen again, what was typed back in its inputs: a weight with
        # a comma as a number input's value takes a dot, or the browser
        # would empty it
        planned = min(it.sets or 1, db.MAX_SETS)
        kept = [{"reps": r.get("reps", ""), "kg": r.get("kg", "").replace(",", "."), "sec": r.get("seconds", ""),
                 "extra": i > planned} for i, r in enumerate(raw, start=1)]
        return _player(request, user, p, day, steps, k, log, error=sentence, posted=kept, effort=rated,
                       status_code=400)

    if field("item") != str(it.id) or field("round") or field("part"):
        return refused(DAY_CHANGED)
    swaps = log.swap_items
    exercise = (db.exercises_by_id([swaps[it.id]]).get(swaps[it.id]) if it.id in swaps else None) or it.exercise
    try:
        sets = db.read_sets(raw, fields)
        saved = db.save_sets(log.id, user.id, it, sets, exercise, effort=db.read_effort(field("effort")))
    except ValueError as err:
        return refused(str(err))
    if not saved:
        return RedirectResponse(base, status_code=303)
    return _after_save(base, steps, k)


def _after_save(base: str, steps: list[Step], k: int) -> RedirectResponse:
    """Where a saved step goes: the next one, with the rest after this one
    (_step_rest, ?odmor=), or the finish screen after the last (never with
    a rest)."""
    if k == len(steps):
        return RedirectResponse(f"{base}/kraj", status_code=303)
    rest = _step_rest(steps[k - 1])
    return RedirectResponse(f"{base}/vjezba/{k + 1}" + (f"?odmor={rest}" if rest else ""), status_code=303)


def _round_save(request: Request, user, p, day, steps: list[Step], k: int, log, field, rated: int | None):
    """pass_save for a circuit's round (25.11.2026): each exercise of the
    part (as the day holds them now) read from its inputs, `field` the
    form's (reps_<item id>, kg_<item id>, sec_<item id>, its db.set_fields;
    every one empty: not done in this round), the rating (`effort`), saved
    whole (db.save_circuit_round). A `part` or a `round` that is not step
    k's now is refused as a changed day is (DAY_CHANGED); a refusal is the
    round's screen again, 400, its sentence, what was typed kept (`rated`,
    the rating chosen)."""
    step = steps[k - 1]
    base = _day_base(p.id, day.id)
    raw = {it.id: {f: field(f"{SET_INPUTS[f]}_{it.id}") for f in db.set_fields(it)} for it in step.items}

    def refused(sentence: str):
        # the round's screen again, each exercise's inputs as typed (a
        # weight's comma a dot, a number input's value)
        blocks = _round_blocks(user, log, step, db.exercises_by_id(
            {it.exercise_id for it in step.items} | set(log.swap_items.values())))
        for b in blocks:
            typed = raw[b["it"].id]
            b.update(reps=typed.get("reps", ""), kg=typed.get("kg", "").replace(",", "."), sec=typed.get("seconds", ""))
        return _player(request, user, p, day, steps, k, log, error=sentence, posted=blocks, effort=rated,
                       status_code=400)

    if field("part") != step.circuit.section or field("round") != str(step.round):
        return refused(DAY_CHANGED)
    try:
        sets = {it.id: None if all(not v.strip() for v in raw[it.id].values())
                else db.read_sets([raw[it.id]], db.set_fields(it))[0] for it in step.items}
        saved = db.save_circuit_round(log.id, user.id, step.items, step.round, sets,
                                      effort=db.read_effort(field("effort")))
    except ValueError as err:
        return refused(str(err))
    if not saved:
        return RedirectResponse(base, status_code=303)
    return _after_save(base, steps, k)


@app.post("/treninzi/{program_id}/dan/{day_id}/vjezba/{k}/zamjena")
def pass_swap(request: Request, program_id: int, day_id: int, k: int, exercise_id: str = Form(""),
              vrati: str = Form("")):
    """"⇄" in the swap list: a similar exercise in place of exercise k for
    this pass (`exercise_id`), or the plan's back (`vrati`); back on its
    screen, a refusal's sentence with it. A stale pass (open too long)
    swaps nothing: its finish screen. k below 1 is 404; a k past the day's
    count swaps nothing: the day's last exercise, or the finish screen when
    it has none left (_past_the_end, 4.11.2026). A swap is a normal step's:
    a circuit's round (25.11.2026) offers none, and one posted to it swaps
    nothing, back on its screen."""
    user, p, day, steps = _pass_day(request, program_id, day_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if k < 1:
        raise HTTPException(status_code=404)
    from urllib.parse import quote
    base = _day_base(program_id, day_id)
    log = db.open_pass(user.id, day_id)
    if log is None:
        return RedirectResponse(base, status_code=303)
    if log.stale():
        return RedirectResponse(f"{base}/kraj", status_code=303)
    if k > len(steps):
        return _past_the_end(base, steps)
    back = f"{base}/vjezba/{k}"
    if steps[k - 1].item is None:
        return RedirectResponse(back, status_code=303)
    try:
        db.swap_exercise(log.id, user.id, steps[k - 1].item, None if vrati else _id(exercise_id) or -1)
    except ValueError as err:
        return RedirectResponse(f"{back}?error={quote(str(err))}", status_code=303)
    return RedirectResponse(back, status_code=303)


def _finish_page(request: Request, user, p, day, log, error: str | None = None, form: dict | None = None,
                 status_code: int = 200):
    """The finish screen: the day, how many of its exercises the pass saved
    and how long it has run (WorkoutLog.active_seconds: a stale pass's to
    its last save), then the osvrt (`form`, what a refused one sent, kept
    under `error`). A stale pass (`stale`, open too long) says it was not
    finished and cannot be continued, with no way back to the exercises.
    The count is by exercise (one counts once it has any entry, a circuit's
    after one round too); "Natrag na vježbe" leads to the last step."""
    items = _day_items(day)
    done = log.done_items
    now = datetime.now(config.TZ)
    return templates.TemplateResponse(request, "trening_kraj.html", _ctx(
        request, user, p=p, day=day, log=log, n_items=len(items), done_n=sum(1 for x in items if x.id in done),
        n_steps=len(_steps(day, items)), elapsed=duration_text(log.active_seconds(now)), stale=log.stale(now),
        feelings=FEELING_LABELS, v=form or {"effort": None, "feeling": "", "note": ""}, error=error,
        base=_day_base(p.id, day.id)), status_code=status_code)


@app.get("/treninzi/{program_id}/dan/{day_id}/kraj", response_class=HTMLResponse)
def pass_end_page(request: Request, program_id: int, day_id: int):
    """The finish screen of the viewer's pass in progress (a stale one's
    too: where it is finished or dropped); without one, the day's page."""
    user, p, day, steps = _pass_day(request, program_id, day_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    log = db.open_pass(user.id, day_id)
    if log is None:
        return RedirectResponse(_day_base(program_id, day_id), status_code=303)
    return _finish_page(request, user, p, day, log)


@app.post("/treninzi/{program_id}/dan/{day_id}/kraj")
def pass_finish(request: Request, program_id: int, day_id: int, effort: str = Form(""), feeling: str = Form(""),
                note: str = Form("")):
    """"Spremi trening": the osvrt (napor 1–10, osjećaj or none, a comment)
    finishes the pass (db.finish_pass: its length the server's clock), then
    the day's page saying so. A refused osvrt ("Neispravan osvrt.") comes
    back as the finish screen, what was chosen kept."""
    user, p, day, steps = _pass_day(request, program_id, day_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    from urllib.parse import quote
    base = _day_base(program_id, day_id)
    log = db.open_pass(user.id, day_id)
    if log is None:
        return RedirectResponse(base, status_code=303)
    try:
        db.finish_pass(log.id, user.id, _id(effort), feeling or None, note)
    except ValueError as err:
        kept = {"effort": _id(effort), "feeling": feeling, "note": note}
        return _finish_page(request, user, p, day, log, error=str(err), form=kept, status_code=400)
    return RedirectResponse(f"{base}?ok={quote('Trening je spremljen.')}", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/odustani")
def pass_drop(request: Request, program_id: int, day_id: int):
    """"Odbaci": the viewer's pass in progress through the day is deleted,
    the sets it saved with it (a finished pass is never deleted here); back
    on the day's page."""
    user, p, day, steps = _pass_day(request, program_id, day_id)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    from urllib.parse import quote
    base = _day_base(program_id, day_id)
    log = db.open_pass(user.id, day_id)
    if log is None or not db.drop_pass(log.id, user.id):
        return RedirectResponse(base, status_code=303)
    return RedirectResponse(f"{base}?ok={quote('Započeti trening je odbačen.')}", status_code=303)


@app.get("/treninzi/{program_id}/uredi", response_class=HTMLResponse)
def program_edit_page(request: Request, program_id: int):
    """The programme's editor: its form, then its days (each opens the day
    editor, moves with ↑ / ↓ or goes with ✕) and "+ Dodaj trening"."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    p = db.get_program(program_id)
    if p is None:
        raise HTTPException(status_code=404)
    return templates.TemplateResponse(request, "trening_edit.html", _ctx(
        request, user, p=p, levels=upitnik.LEVELS, goals=upitnik.GOALS))


@app.post("/treninzi/{program_id}/edit")
def program_edit(request: Request, program_id: int, title: str = Form(...),
                 intro: str = Form(""), level: str = Form(...), goal: str = Form(...)):
    """"Uredi program"'s form: its type, razina, title and intro. Its Vrsta
    is the stored one since 27.11.2026 (build 3 of the dvoranski treninzi:
    the form asks none, and a posted `venue` is ignored): a dvoranski
    programme stays one, its days' empty slots as they were (db.
    update_program, venue None)."""
    from urllib.parse import quote

    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    if level not in upitnik.LEVELS or goal not in upitnik.GOALS:
        return RedirectResponse(f"/treninzi/{program_id}/uredi?error=Odaberi+razinu+i+tip+programa.",
                                status_code=303)
    if len(title.strip()) > PROGRAM_TITLE_MAX:       # the column's (29.11.2026: past it a 500)
        return RedirectResponse(f"/treninzi/{program_id}/uredi?error=Najviše+{PROGRAM_TITLE_MAX}+znakova.",
                                status_code=303)
    try:
        db.update_program(program_id, title.strip() or "Program", intro.strip() or None,
                          level, goal)
    except ValueError as err:
        return RedirectResponse(f"/treninzi/{program_id}/uredi?error={quote(str(err))}", status_code=303)
    return RedirectResponse(f"/treninzi/{program_id}/uredi?ok=Spremljeno.", status_code=303)


@app.post("/treninzi/{program_id}/delete")
def program_delete(request: Request, program_id: int):
    """The programme, its days and their items go, then the days' intro
    videos' files; the exercises and their clips stay in the library. Back
    to the admin's Online treninzi (/programi, 28.11.2026)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    for name in db.delete_program(program_id) or ():
        storage.delete(name)
    return RedirectResponse("/programi?ok=Program+je+obrisan.", status_code=303)


# ---------- a programme's days (30.10.2026, stage 2 of the online treninzi spec) ----------
# Amir's: each route through _require_trainer; a day that is not the
# programme's, and an item that is not the day's, is 404.

def _program_day(program_id: int, day_id: int):
    """(programme, day) for the editors, both loaded; 404 when either is gone
    or the day is another programme's."""
    p = db.get_program(program_id)
    day = db.get_day(day_id)
    if p is None or day is None or day.program_id != program_id:
        raise HTTPException(status_code=404)
    return p, day


def _day_item(program_id: int, day_id: int, item_id: int):
    """An item of this programme's day, or 404."""
    it = db.get_day_item(item_id)
    if it is None or it.day_id != day_id or it.day.program_id != program_id:
        raise HTTPException(status_code=404)
    return it


def _count(value: str | None) -> int | None:
    """A posted number of the day editor's row: "" (or spaces) is none;
    ASCII digits, nine at most, a number; anything else ValueError with
    db.BAD_NUMBER, the row's sentence."""
    value = (value or "").strip()
    if not value:
        return None
    if not re.fullmatch(r"[0-9]{1,9}", value):
        raise ValueError(db.BAD_NUMBER)
    return int(value)


@app.post("/treninzi/{program_id}/dani")
def day_add(request: Request, program_id: int):
    """"+ Dodaj trening": a day after the last, then its editor."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    day_id = db.add_day(program_id)
    if day_id is None:
        raise HTTPException(status_code=404)
    return RedirectResponse(f"/treninzi/{program_id}/dan/{day_id}/uredi", status_code=303)


@app.get("/treninzi/{program_id}/dan/{day_id}/uredi", response_class=HTMLResponse)
def day_edit_page(request: Request, program_id: int, day_id: int, vjezba: str = "", dodaj: str = ""):
    """A day's editor: its title, weekday and intro, its intro video, then
    its exercises per section, each with its own form (since 24.11.2026 each
    section's "Kružno" too: day_circuit_save; since 25.11.2026 each ends
    with "+ Dodaj vježbu u ovaj dio", ?dodaj=<key>#dodaj), and the add
    card: the picker, which offers the whole library, the exercise `vjezba`
    chosen (one just made through "Nova vježba →", or the one a refused
    add named), the library's tags as chips under it (23.11.2026,
    _tag_chips), its Dio the part `dodaj` names (Glavni dio A without one)
    and the picker focused then, and the numbers (25.11.2026). The add's
    word (?ok= / ?error= with ?dodaj=) stands in that card. Since
    26.11.2026 each part's "Preimenuj" (day_part_name_save) beside its
    "Kružno", every part named as the day names it (ProgramDay.part_label),
    and on a dvoranski programme's day the slots: the add card's "Dodaj
    prazno mjesto" (day_slot_add) and a slot's row with "Popuni vježbom"
    (day_slot_fill)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    p, day = _program_day(program_id, day_id)
    return templates.TemplateResponse(request, "trening_day_edit.html", _ctx(
        request, user, p=p, day=day, choices=[e for e, _ in db.exercises()], chosen=_id(vjezba),
        add_dio=dodaj if dodaj in SECTIONS else None, tags=_tag_chips(), video_max_mb=config.VIDEO_MAX_MB))


@app.post("/treninzi/{program_id}/dan/{day_id}")
def day_save(request: Request, program_id: int, day_id: int, title: str = Form(""), weekday: str = Form(""),
             intro: str = Form("")):
    """The day's form: title, suggested weekday ("" none, "0"–"6") and
    intro."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote
    _program_day(program_id, day_id)
    back = f"/treninzi/{program_id}/dan/{day_id}/uredi"
    try:
        if weekday not in ("", "0", "1", "2", "3", "4", "5", "6"):
            raise ValueError("Odaberi dan u tjednu.")
        saved = db.update_day(day_id, title, int(weekday) if weekday else None, intro)
    except ValueError as err:
        return RedirectResponse(f"{back}?error={quote(str(err))}", status_code=303)
    if not saved:
        raise HTTPException(status_code=404)
    return RedirectResponse(f"{back}?ok=Spremljeno.", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/video")
def day_video(request: Request, program_id: int, day_id: int, video: UploadFile | None = File(None)):
    """The day's intro video, as an exercise's clip: stored, put on the day,
    the one it had deleted once the row names the new one."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote
    _program_day(program_id, day_id)
    back = f"/treninzi/{program_id}/dan/{day_id}/uredi"
    try:
        name = _save_video(video, f"dan-{day_id}")
    except ValueError as err:
        return RedirectResponse(f"{back}?error={quote(str(err))}", status_code=303)
    if name is None:
        return RedirectResponse(f"{back}?error={quote('Odaberi video.')}", status_code=303)
    try:
        old = db.set_day_video(day_id, name)
    except LookupError:                          # the day deleted while its video went up
        storage.delete(name)
        raise HTTPException(status_code=404)
    if old:
        storage.delete(old)
    return RedirectResponse(f"{back}?ok={quote('Video je spremljen.')}", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/video/ukloni")
def day_video_ukloni(request: Request, program_id: int, day_id: int):
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    _program_day(program_id, day_id)
    try:
        old = db.set_day_video(day_id, None)
    except LookupError:
        raise HTTPException(status_code=404)
    if old:
        storage.delete(old)
    return RedirectResponse(f"/treninzi/{program_id}/dan/{day_id}/uredi?ok=Video+je+uklonjen.", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/pomak")
def day_move(request: Request, program_id: int, day_id: int, smjer: str = Form("")):
    """↑ / ↓ in the programme's editor: the day trades places (and numbers)
    with its neighbour; back at its row."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    _program_day(program_id, day_id)
    db.move_day(day_id, smjer)
    return RedirectResponse(f"/treninzi/{program_id}/uredi#dan-{day_id}", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/obrisi")
def day_delete(request: Request, program_id: int, day_id: int):
    """The day and its items go, then its intro video's file; the later days
    move up. Its exercises stay in the library."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    _program_day(program_id, day_id)
    video = db.delete_day(day_id)
    if video:
        storage.delete(video)
    return RedirectResponse(f"/treninzi/{program_id}/uredi?ok=Trening+je+obrisan.", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/stavke")
def day_item_add(request: Request, program_id: int, day_id: int, exercise_id: str = Form(""),
                 section: str = Form("trening"), sets: str = Form(""), reps: str = Form(""),
                 seconds: str = Form(""), kg: str = Form("")):
    """"Dodaj vježbu": an exercise of the library, last in the chosen
    section, and since 25.11.2026 what the day asks of it at once (Serije,
    Ponavljanja, Sekunde, Kilaža (kg), each optional: db.add_day_item, a
    refused number adding nothing). Back at the add card (?dodaj=<the
    part>#dodaj), its Dio as it was and its picker focused, the card saying
    "Dodano u Glavni dio A: Sklekovi.", so several go in one after another;
    a refusal there too, the exercise kept chosen (?vjezba=); a section
    that is none at the top, as before."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote
    _, day = _program_day(program_id, day_id)
    back = f"/treninzi/{program_id}/dan/{day_id}/uredi"
    chosen = _id(exercise_id)
    if section not in SECTIONS:                      # no part to come back to: the top, as before
        return RedirectResponse(f"{back}?error=Odaberi+vje%C5%BEbu+iz+baze.", status_code=303)
    card = f"{back}?dodaj={section}"
    try:
        numbers = {"sets": _count(sets), "reps": _count(reps), "seconds": _count(seconds), "kg": db.read_item_kg(kg)}
        item_id = db.add_day_item(day_id, chosen, section, **numbers) if chosen is not None else None
    except ValueError as err:                        # a number refused: nothing added, the exercise kept chosen
        keep = f"&vjezba={chosen}" if chosen is not None else ""
        return RedirectResponse(f"{card}&error={quote(str(err))}{keep}#dodaj", status_code=303)
    if item_id is None:
        return RedirectResponse(f"{card}&error=Odaberi+vje%C5%BEbu+iz+baze.#dodaj", status_code=303)
    # the part as the day names it (26.11.2026: "Dodano u Krug 1: Sklekovi.")
    said = f"Dodano u {day.part_label(section)}: {db.get_day_item(item_id).exercise.name}."
    return RedirectResponse(f"{card}&ok={quote(said)}#dodaj", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/mjesto")
def day_slot_add(request: Request, program_id: int, day_id: int, section: str = Form("trening"),
                 hint: str = Form(""), sets: str = Form(""), reps: str = Form(""), seconds: str = Form(""),
                 kg: str = Form("")):
    """"Dodaj prazno mjesto" (26.11.2026, a dvoranski programme's day: the
    add card's second way, its own button posting the card's Dio and
    numbers here, with "Natuknica"): a slot last in the chosen section, no
    exercise yet, its hint and numbers (db.add_day_slot). Back at the add
    card as after an exercise (?dodaj=<the part>#dodaj), "Dodano u Krug 1:
    prazno mjesto."; a refusal there too (a number, "Neispravan broj."; an
    online programme's day, "Prazna mjesta idu samo u dvoranske
    programe."), nothing added; a section that is none at the top."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote
    _, day = _program_day(program_id, day_id)
    back = f"/treninzi/{program_id}/dan/{day_id}/uredi"
    if section not in SECTIONS:
        return RedirectResponse(f"{back}?error={quote(db.NO_SECTION)}", status_code=303)
    card = f"{back}?dodaj={section}"
    try:
        numbers = {"sets": _count(sets), "reps": _count(reps), "seconds": _count(seconds), "kg": db.read_item_kg(kg)}
        item_id = db.add_day_slot(day_id, section, hint, **numbers)
    except ValueError as err:
        return RedirectResponse(f"{card}&error={quote(str(err))}#dodaj", status_code=303)
    if item_id is None:                              # the day deleted meanwhile
        raise HTTPException(status_code=404)
    said = f"Dodano u {day.part_label(section)}: prazno mjesto."
    return RedirectResponse(f"{card}&ok={quote(said)}#dodaj", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/stavke/{item_id}")
def day_item_save(request: Request, program_id: int, day_id: int, item_id: int, section: str = Form("trening"),
                  sets: str = Form(""), reps: str = Form(""), seconds: str = Form(""), rest: str = Form(""),
                  rest_after: str = Form(""), note: str = Form(""), circuit: str = Form(""), kg: str = Form(""),
                  hint: str | None = Form(None)):
    """A row's form: its section, sets, reps and seconds (either or both
    since 24.11.2026), its planned weight (Kilaža (kg), 25.11.2026), rest
    (between sets), rest after it (before the next exercise) and note; an
    empty number is none. Back at the row, which carries the word
    ("Spremljeno." or the sentence of a refusal): `stavka` names it, so the
    page prints the alert in that row, not at its top, out of view on a
    phone scrolled to the row. A circuit part's row form (kružni trening)
    asks no sets, no rest between sets (24.11.2026) and no rest after it
    (25.11.2026: no pause between a circuit's exercises), which do not
    apply there, and says so (`circuit`): the item keeps the ones it has
    stored (db.KEEP), wherever its Dio takes it. A slot's row form
    (26.11.2026) posts its "Natuknica" too (`hint`); an exercise's posts
    none, and its row keeps the one it has."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote
    _day_item(program_id, day_id, item_id)
    back = f"/treninzi/{program_id}/dan/{day_id}/uredi"
    try:
        if circuit:                                  # none of the three applies there: kept as stored
            kept = db.KEEP, db.KEEP, db.KEEP
        else:
            kept = _count(sets), _count(rest), _count(rest_after)
        saved = db.update_day_item(item_id, section, kept[0], _count(reps), _count(seconds), kept[1], kept[2], note,
                                   kg=db.read_item_kg(kg), hint=db.KEEP if hint is None else hint)
    except ValueError as err:
        return RedirectResponse(f"{back}?error={quote(str(err))}&stavka={item_id}#stavka-{item_id}", status_code=303)
    if not saved:
        raise HTTPException(status_code=404)
    return RedirectResponse(f"{back}?ok=Spremljeno.&stavka={item_id}#stavka-{item_id}", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/stavke/{item_id}/vjezba")
def day_slot_fill(request: Request, program_id: int, day_id: int, item_id: int, exercise_id: str = Form("")):
    """A slot's "Popuni vježbom" → "Postavi" (26.11.2026): the exercise
    chosen from the library goes into the slot, which is an ordinary row
    from then on (db.fill_slot). Back at the row (?stavka=<id>#stavka-<id>)
    with "Spremljeno." or the refusal's sentence in it (none chosen
    "Odaberi vježbu s popisa.", "Nepoznata vježba.", a row that is no slot
    "Mjesto je već popunjeno."), and after a refusal its "Popuni vježbom"
    open again (`popuni`)."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote
    _day_item(program_id, day_id, item_id)
    at = f"&stavka={item_id}#stavka-{item_id}"
    back = f"/treninzi/{program_id}/dan/{day_id}/uredi"
    chosen = _id(exercise_id)
    try:
        if chosen is None:
            raise ValueError(db.NO_EXERCISE)
        saved = db.fill_slot(item_id, chosen)
    except ValueError as err:
        return RedirectResponse(f"{back}?error={quote(str(err))}&popuni=1{at}", status_code=303)
    if not saved:
        raise HTTPException(status_code=404)
    return RedirectResponse(f"{back}?ok=Spremljeno.{at}", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/dio/{section}/krug")
def day_circuit_save(request: Request, program_id: int, day_id: int, section: str, circuit: str = Form(""),
                     rounds: str = Form(""), rest: str = Form("")):
    """A part's "Kružno" form in the day editor (24.11.2026, kružni
    trening): "Kružni dio" ticked makes the part a circuit, `rounds` rounds
    (2–20) and `rest` seconds between two rounds (0–3600, empty for none),
    db.set_circuit; unticked, the part is a normal one again
    (db.clear_circuit), whatever the numbers say. Back at the part
    (#dio-<key>), which carries the word ("Spremljeno." or the sentence of
    a refusal): `dio` names it, so the page prints the alert in that part,
    not at its top, and opens its form again after a refusal. A section
    that is none comes back at the top ("Odaberi dio treninga.")."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote
    _program_day(program_id, day_id)
    back = f"/treninzi/{program_id}/dan/{day_id}/uredi"
    at = f"&dio={section}#dio-{section}" if section in SECTIONS else ""
    try:
        if circuit:
            saved = db.set_circuit(day_id, section, _count(rounds), _count(rest))
        else:
            saved = db.clear_circuit(day_id, section)
    except ValueError as err:
        return RedirectResponse(f"{back}?error={quote(str(err))}{at}", status_code=303)
    if not saved:
        raise HTTPException(status_code=404)
    return RedirectResponse(f"{back}?ok=Spremljeno.{at}", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/dio/{section}/naziv")
def day_part_name_save(request: Request, program_id: int, day_id: int, section: str, title: str = Form("")):
    """A part's "Preimenuj" form in the day editor (26.11.2026; the owner:
    "Lets have Glavni dio A, B and C but lets also allow Amir to rename
    them."): "Naziv dijela", this day's own name for the part
    (db.set_part_name: one line; empty, the default back). Back at the part
    as its "Kružno" form answers (?dio=<key>#dio-<key>, the word printed
    there), and `naziv` says it was this form: after a refusal ("Najviše 60
    znakova.") its "Preimenuj" opens again, not "Kružno". A section that is
    none comes back at the top ("Odaberi dio treninga.")."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    from urllib.parse import quote
    _program_day(program_id, day_id)
    back = f"/treninzi/{program_id}/dan/{day_id}/uredi"
    at = f"&dio={section}&naziv=1#dio-{section}" if section in SECTIONS else ""
    try:
        saved = db.set_part_name(day_id, section, title)
    except ValueError as err:
        return RedirectResponse(f"{back}?error={quote(str(err))}{at}", status_code=303)
    if not saved:
        raise HTTPException(status_code=404)
    return RedirectResponse(f"{back}?ok=Spremljeno.{at}", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/stavke/{item_id}/pomak")
def day_item_move(request: Request, program_id: int, day_id: int, item_id: int, smjer: str = Form("")):
    """↑ / ↓ on a row: it trades places with its neighbour in its section."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    _day_item(program_id, day_id, item_id)
    db.move_day_item(item_id, smjer)
    return RedirectResponse(f"/treninzi/{program_id}/dan/{day_id}/uredi#stavka-{item_id}", status_code=303)


@app.post("/treninzi/{program_id}/dan/{day_id}/stavke/{item_id}/obrisi")
def day_item_delete(request: Request, program_id: int, day_id: int, item_id: int):
    """✕ on a row: the exercise leaves the day; the library keeps it."""
    user, redirect = _require_trainer(request)
    if redirect:
        return redirect
    _day_item(program_id, day_id, item_id)
    db.delete_day_item(item_id)
    return RedirectResponse(f"/treninzi/{program_id}/dan/{day_id}/uredi", status_code=303)


@app.get("/media/{name}")
def media(request: Request, name: str):
    """An exercise's clip or a day's intro video — auth-gated, never a
    public static mount: staff (the trainer, the owner) watch any, a client
    one whose exercise is in a programme he is matched to (or may stand in
    for one that is: a swap's target, db.video_programs), or whose day is
    one of its days, while his online plan runs; since 26.11.2026 one of
    an exercise in one of his gym trainings, whatever his plans (the
    training's "Kako se izvodi", db.gym_clip). Since 23.11.2026 also a
    member's file from his karton (db.file_owner): his monthly photo, and
    since 25.11.2026 a document under his limitations or of his "Tjelesna
    kompozicija" (his health documents): the member whose file it is and
    staff see it, nobody else, whatever his plans; never public, never
    /slika, marked private, so no shared cache in front of the app keeps
    it, typed by its stored name (application/pdf, image/jpeg) and never
    sniffed, a PDF shown inline under its stored name (never the name the
    member typed: no header carries it)."""
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(status_code=404)
    staff = _is_staff(user)
    owner = db.file_owner(name)
    if _locked(request) and (owner is not None or not db.gym_clip(name, user.id)):
        # the gym tablet's lock (17.12.2026, Fable's review): the guard lets
        # /media through for the member whose training is on screen, for his
        # exercises' clips ("Kako se izvodi"). His karton's files are his own
        # by this route's rule, and would be the tablet's too by their name:
        # never there, whoever knows a name
        raise HTTPException(status_code=404)
    if owner is not None:
        if not staff and owner != user.id:
            raise HTTPException(status_code=403, detail="Ovo nije tvoj sadržaj.")
    else:
        programs = db.video_programs(name)
        if programs is None:
            raise HTTPException(status_code=404)
        # since 26.11.2026 (build 3) also an exercise's clip that is in one
        # of his gym trainings, whatever his plans (db.gym_clip)
        if not staff and not db.gym_clip(name, user.id) and (
                not _has_online(user) or not any(db.client_can_view(p, user.id) for p in programs)):
            raise HTTPException(status_code=403, detail="Ovo nije tvoj sadržaj.")
    private = {"Cache-Control": "private"} if owner is not None else None
    if storage.r2_enabled():
        # auth just passed — hand out a short-lived direct link; the bytes
        # come from Cloudflare, the bucket itself stays private
        return RedirectResponse(storage.presigned_url(name), status_code=307, headers=private)
    path = storage.local_path(name)
    if not path.is_file():
        raise HTTPException(status_code=404)
    if owner is not None:
        kind = _MEMBER_FILE_TYPES.get(path.suffix.lower(), "image/jpeg")
        headers = {**private, "X-Content-Type-Options": "nosniff"}
        if kind == "application/pdf":
            return FileResponse(path, media_type=kind, headers=headers, filename=name, content_disposition_type="inline")
        return FileResponse(path, media_type=kind, headers=headers)
    return FileResponse(path, media_type=_VIDEO_TYPES.get(path.suffix.lower()))


@app.get("/prehrana", response_class=HTMLResponse)
def prehrana(request: Request):
    return templates.TemplateResponse(request, "prehrana.html",
                                      _ctx(request, current_user(request)))


@app.get("/nutricionizam", include_in_schema=False)
def nutricionizam_legacy(request: Request):
    """Old name — keep bookmarks/links alive."""
    return RedirectResponse("/prehrana", status_code=301)


# ---------- članarine (staff record the uplate by hand and extend the plans) ----------

def _back_with_search(request: Request, path: str, **flash: str) -> RedirectResponse:
    """Back to a list's page (`path`) after one of its writes, with its
    flash (`ok=` or `error=`) and the search the page was sent from
    (29.11.2026: `?q=` of the Referer, when that is this page's own
    address), so the trainer who looked a member up still has him under
    the flash, not the whole list. /clanarine's, and since 7.12.2026
    /korisnici's (its search is /clanarine's)."""
    from urllib.parse import parse_qs, quote, urlencode, urlsplit

    pairs = dict(flash)
    try:
        ref = urlsplit(request.headers.get("referer", ""))
        asked = parse_qs(ref.query).get("q", [""])[0].strip() if ref.path == path else ""
    except ValueError:
        asked = ""
    if asked:
        pairs = {"q": asked[:200], **pairs}
    return RedirectResponse(path + "?" + urlencode(pairs, quote_via=quote), status_code=303)


def _clanarine_back(request: Request, **flash: str) -> RedirectResponse:
    """Back to /clanarine after one of its writes (_back_with_search)."""
    return _back_with_search(request, "/clanarine", **flash)


def _next_said(m, end: date) -> str:
    """"najkasnije do 8.1.2027.": the next payment of `m`'s period that ends
    on `end`, as a member's words say it since 15.12.2026 (the owner, of
    staff's pages too: "Yes, they should switch to the same wording"): its
    last day, dospijeće, and before it the payment day where staff set it
    after Kraj ("15.1.2027., najkasnije do 22.1.2027.")."""
    pay = m.pay_day_for(end)
    return (f"{pay:%-d.%-m.%Y.}, " if pay != end else "") + f"najkasnije do {m.dospijece_for(end):%-d.%-m.%Y.}"


def _pay_said(m, end: date | None = None) -> str:
    """"vrijedi do 1.1.2027., sljedeća uplata najkasnije do 8.1.2027.": the
    period of `m` that ends on `end` (its own Kraj by default) as staff's
    sentences say it since 15.12.2026, in a member's words for the three
    dates: "vrijedi do" Kraj alone, then the next payment (_next_said), its
    day named where it is not Kraj ("vrijedi do 1.1.2027., sljedeća uplata
    15.1.2027., najkasnije do 22.1.2027."). Until then the payment day and
    "(vrijedi do" dospijeće")" after "sljedeća uplata", and ", razdoblje do"
    Kraj after them where the two parted (9.12.2026)."""
    end = m.next_payment if end is None else end
    return f"vrijedi do {end:%-d.%-m.%Y.}, sljedeća uplata {_next_said(m, end)}"


def _back_to(m, nxt: date) -> str:
    """What an undo's question says the plan goes back to: the Kraj it
    restores and its next payment (_pay_said), the plan's days after Kraj
    as they are now (no undo changes them, 9.12.2026). Its last date's
    full stop ends it."""
    return f"Članarina se vraća na: {_pay_said(m, nxt)}"


def _undo_text(label: str, who: str, p, m) -> str:
    """"Poništi zadnju uplatu"'s question (29.11.2026): whose uplata of
    which plan and of which day is undone, and what the plan goes back to
    (its `before`: the next payment it had, with the payment day and
    dospijeće that gives `m`, the plan as it is, _back_to; or, when the plan
    was not held before it, that it is removed). A date's own full stop
    ends its sentence ("uplata od 29.11.2026. Članarina …")."""
    said = f"{label} za {who} — uplata od {p.paid_on.strftime('%-d.%-m.%Y.')}"
    if p.slots:
        said += f" za {p.slots} {_termin(p.slots)}."
    prior = p.prior
    if not prior["existed"]:
        return said + " Prije te uplate člana nije bilo na ovom planu: plan se uklanja."
    nxt = prior["next_payment"]
    if nxt is None:                          # held by termini before it too
        return said + " Termini te uplate se brišu; rezervirani ostaju rezervirani."
    return said + " " + _back_to(m, nxt)


def _undo_offer(row, label: str, who: str, m) -> dict:
    """The undo a plan's row offers on /clanarine (db.undoable): an uplata's
    or, since 30.11.2026, an extension's. Where its form posts, the field
    that names the row it shows, its button and its question. `m`: the
    plan as it is (its payment day's days after Kraj, which the undo keeps)."""
    if isinstance(row, db.PlanExtension):
        nxt = row.prior_next_payment
        when = row.created_at.astimezone(config.TZ).strftime("%-d.%-m.%Y.")
        if nxt is None:                      # one uplata's termini
            back = "Termini se vraćaju na prijašnji datum."
        else:
            back = _back_to(m, nxt)
        return {"id": row.id, "to": "ponisti-produljenje", "field": "extension",
                "button": "Poništi produljenje", "title": "Poništiti produljenje?", "cta": "Poništi produljenje",
                "text": f"{label} za {who} — produljenje za {_extension_text(row.days, row.extra_sessions)}, "
                        f"upisano {when} {back}"}
    return {"id": row.id, "to": "ponisti", "field": "payment",
            "button": "Poništi zadnju uplatu", "title": "Poništiti uplatu?", "cta": "Poništi uplatu",
            "text": _undo_text(label, who, row, m)}


def _extendable(m, today: date) -> list[dict]:
    """What "Produlji" may lengthen of a plan held by termini, for its
    dialog: each uplata's unused termini (its id, its last day, its words),
    the running ones, then the last three that ended."""
    running = len(m.open_packs(today))
    return [{"id": p.id, "until": p.until.isoformat(),
             "text": f"{n} {_termin(n)}, " + (f"do {p.until:%-d.%-m.%Y.}" if p.until >= today
                                              else f"isteklo {p.until:%-d.%-m.%Y.}")}
            for p, n in m.unused_packs(today)[:running + 3]]


# the days "Produlji" opens with
EXTEND_DAYS = 7


@app.get("/clanarine", response_class=HTMLResponse)
def clanarine_page(request: Request):
    """"Trenutne članarine": every member's card, his plans and their
    uplate (the trainer's ledger by hand). Its reads are the same for 5
    members as for 500 (29.11.2026): the overview's two, the edited texts,
    the newest undoable change of every plan on the page (db.undoable's
    two) and the trust counts of every lapsed one (db.trust_counts's one).
    `?q=` keeps the cards whose member's name or email holds every word
    typed (models.matches, folded): the page without its script, which
    filters the same way as it is typed; the rest are drawn hidden."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    texts = db.copy_texts()
    today = config.today()
    # in the alphabet's order, as the admin's other lists of members
    # (models.alpha_key on the full name, the email for one with none; the
    # overview's own order is the database's collation, where Č sorts after Z)
    rows = sorted(db.memberships_overview(), key=lambda r: alpha_key(r["user"].full_name or r["user"].email))
    q = request.query_params.get("q", "").strip()
    trust = db.trust_counts([m for row in rows for m in row["plans"] if not m.is_active(today)])
    undo = db.undoable([row["user"].id for row in rows])
    # "Treninga u razdoblju" (10.12.2026): each plan with a paket's own
    # period now, the cycle that holds his last paid day (the one
    # "Produlji" lengthens and "Treninga" sets), and what is used in it,
    # counted for the whole page in one statement (db.cycle_counts)
    periods = {(row["user"].id, m.plan): m.cycle_bounds(m.last_paid_day(today))
               for row in rows for m in row["plans"] if not m.per_slot and m.sessions_per_cycle}
    used = db.cycle_counts(periods)
    # "Napomena" (10.12.2026): the uplata each plan stands on, its note (one statement)
    paid = db.newest_payments([row["user"].id for row in rows])
    for row in rows:
        u = row["user"]
        row["who"] = u.full_name or u.email
        row["hit"] = matches(q, row["who"], u.email)
        # his name's colour (28.11.2026, build 3 of the admin view), from the
        # rows the overview read
        row["status"] = member_status(row["plans"], today)
        # what an uplata recorded now buys, said beside its button
        # (db.next_cycle, the rule record_payment follows): its Kraj, the
        # payment day that gives (the plan's days after Kraj, 9.12.2026) and
        # dospijeće; a plan sold by termini takes their number instead (30.11.2026)
        row["next"] = {}
        for m in row["plans"]:
            if m.plan not in SLOT_PLANS:
                nxt, dosp = db.next_cycle(m, today)
                row["next"][m.plan] = (nxt, m.pay_day_for(nxt), dosp)
        # the uplata's dialog (7.12.2026): its three dates as the rule sets
        # them now (db.uplata_dates), which staff may change
        row["dates"] = {m.plan: db.uplata_dates(m, m.plan, today) for m in row["plans"]}
        # a lapsed plan's termini in its grace week: trained on trust, unpaid
        row["trust"] = {}
        for m in row["plans"]:
            n = trust.get((u.id, m.plan), 0) if not m.is_active(today) else 0
            if n:
                row["trust"][m.plan] = f"{n} {_termin(n)} na povjerenje — neplaćeno"
        # the plan's newest change on its row while it can be undone
        row["undo"] = {m.plan: _undo_offer(undo[(u.id, m.plan)], PLAN_LABELS[m.plan], row["who"], m)
                       for m in row["plans"] if (u.id, m.plan) in undo}
        # the plans held by termini: what is left and until when, and what
        # "Produlji" may lengthen of them (its dialog's choices, JSON)
        row["slots"] = {m.plan: _slots_view(m, today) for m in row["plans"] if m.per_slot}
        row["packs"] = {m.plan: json.dumps(_extendable(m, today), ensure_ascii=False)
                        for m in row["plans"] if m.per_slot and m.unused_packs(today)}
        # what "Produlji" gave the cycle that is his now (30.11.2026)
        longer = {m.plan: m.extended_on(m.last_paid_day(today)) for m in row["plans"]}
        row["longer"] = {plan: _extension_text(ext.days, ext.extra) if ext is not None else ""
                         for plan, ext in longer.items()}
        # his own period's trainings (10.12.2026): the row's "Treninga" pill
        # and dialog (its dates, what is used, the number in force: its own
        # or the paket, the extension's trainings apart) and, while the
        # period has a number of its own, the line under the plan
        row["periods"] = {}
        for m in row["plans"]:
            if (u.id, m.plan) in periods:
                day, (start, end) = m.last_paid_day(today), periods[(u.id, m.plan)]
                own = m.period_number(day)
                row["periods"][m.plan] = {
                    "start": start, "end": end, "used": used.get((u.id, m.plan), 0), "own": own is not None,
                    "n": own if own is not None else m.sessions_per_cycle, "quota": m.quota_on(day),
                    "extra": longer[m.plan].extra if longer[m.plan] is not None else 0}
        # the uplata the plan stands on, its note: the line and "Napomena"
        row["paid"] = {m.plan: paid[(u.id, m.plan)] for m in row["plans"] if (u.id, m.plan) in paid}
    # the online tiers by name for the forms' Paket selects: the QMove
    # cards' titles, the gym owner's text (renaming a card renames the tier)
    return templates.TemplateResponse(request, "clanarine.html", _ctx(
        request, user, copy_texts=texts, rows=rows,
        plans=PLAN_TYPES, plan_labels=PLAN_LABELS, today=today,
        q=q, found=sum(1 for row in rows if row["hit"]),
        # a plan not held starts from today (the add form's line)
        new_cycle=db.next_cycle(None, today),
        # (each member's number, in his transfers' reference, is his id)
        # the plans sold by termini: a number in their forms, 1 to slots_max
        # (bought today, they last until slots_until)
        slot_plans=SLOT_PLANS, slots_max=SLOTS_MAX, termin_word=_termin, slots_until=add_month(today),
        # "Produlji"'s dialog: the days it opens with, its fields' limits, the grace week
        extend_days=EXTEND_DAYS, extend_max=(db.EXTEND_MAX_DAYS, db.EXTEND_MAX_EXTRA),
        grace_days=db.Membership.GRACE_DAYS,
        # the uplata's dialog (7.12.2026): a new plan's dates (the same by the
        # month and by termini), the fields' limits and the refusals'
        # sentences, the server's own (db._typed_refusal), said as the dates
        # are picked
        new_dates=db.uplata_dates(None, PLAN_TYPES[0], today),
        typed_limits=(today - timedelta(days=db.TYPED_BACK_DAYS), db.TYPED_SPAN_DAYS),
        typed_words={"paid_ahead": db.PAID_AHEAD, "paid_old": db.PAID_TOO_OLD, "start_old": db.START_TOO_OLD,
                     "start_ahead": db.START_AHEAD, "start_ahead_but": db.START_AHEAD_BUT,
                     "start_ahead_end": db.START_AHEAD_END,
                     "end_not_after": db.END_NOT_AFTER, "end_before_start": db.END_BEFORE_START,
                     "end_far": db.END_TOO_FAR, "end_past": db.END_PAST,
                     "pay_before": db.PAY_DAY_BEFORE_END, "pay_far": db.PAY_DAY_TOO_FAR,
                     "n_bad": db.PERIOD_SESSIONS_BAD},
        # "Sljedeća uplata" (9.12.2026), the uplata's fourth date and "Odgodi
        # uplatu"'s one: the most days it may be after Kraj
        pay_shift_max=db.Membership.PAY_SHIFT_MAX,
        # "Treninga u razdoblju" and "Napomena" (10.12.2026): their fields' limits
        period_max=db.PERIOD_SESSIONS_MAX, note_max=db.PAYMENT_NOTE_MAX,
        online_tier_names=copy.online_tier_names(texts)))


def _typed_day(value: str) -> date | None:
    """A date field of the uplata's dialog: the ISO day the browser sends
    ("2026-12-01"); None for an empty one (the rule's), a ValueError for
    anything else."""
    value = value.strip()
    if not value:
        return None
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError(value)
    return date.fromisoformat(value)


# a date field of the uplata's dialog that is no date
TYPED_DAY_BAD = "Datum nije ispravan — odaberi ga u kalendaru."


@app.post("/clanarine/{user_id}/uplata")
def clanarine_uplata(request: Request, user_id: int, plan: str = Form(...),
                     sessions: int | None = Form(None), tier: str | None = Form(None),
                     slots: str = Form(""), paid_on: str = Form(""), start: str = Form(""), end: str = Form(""),
                     pay_day: str = Form(""), period_sessions: str = Form(""), note: str = Form("")):
    """"Evidentiraj uplatu", staff alone: the plan started or prolonged by a
    month, or, for a plan sold by termini (SLOT_PLANS, 30.11.2026), `slots`
    of them added (1 to SLOTS_MAX, else the error's sentence and nothing
    recorded): db.record_payment. How it was paid is not asked (30.11.2026;
    until then a select, gotovina or kartica): a page drawn before that
    still posts its `method`, which is not read.

    Since 7.12.2026 the page's dialog sends the uplata's three dates as
    staff left or typed them (`paid_on`, `start`, `end`, ISO days; the
    trainer: "trebalp bi mi da ja mogu staviti pocetak clanarine, zavrsetak
    i datum placanja"); a form sent without the script carries none and is
    the rule's, as before. Since 9.12.2026, by the month, a fourth,
    `pay_day` ("Sljedeća uplata"; none, or the one offered, changes
    nothing); a plan sold by termini has none, and one sent for it is not
    read (as `sessions` and `tier` where they do not fit). A date that is
    no date, or one that breaks a rule (db._typed_refusal), comes back as
    the error's sentence, nothing recorded.

    Since 10.12.2026 two more: `period_sessions` ("Treninga u razdoblju"),
    the trainings of a period that is no whole number of months, read for
    grupni with a paket alone (none sent, or a form without the script: the
    rule's number, db.sessions_for_period; one that is no whole number from
    1 to db.PERIOD_SESSIONS_MAX, db.PERIOD_SESSIONS_BAD); and `note`
    ("Napomena"), staff's own words on the uplata, any plan (db.clean_note)."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    if plan not in PLAN_TYPES:
        raise HTTPException(status_code=400, detail="Nepoznat plan.")
    with db.session_scope() as s:
        target = s.get(db.User, user_id)
    if target is None:
        raise HTTPException(status_code=404)
    try:
        dates = {"paid_on": _typed_day(paid_on), "start": _typed_day(start), "end": _typed_day(end)}
        pay = _typed_day(pay_day) if plan not in SLOT_PLANS else None
    except ValueError:
        return _clanarine_back(request, error=TYPED_DAY_BAD)
    if plan in SLOT_PLANS:
        n = _whole(slots)
        if not 1 <= n <= SLOTS_MAX:
            return _clanarine_back(request, error=f"Upiši od 1 do {SLOTS_MAX} termina.")
        try:
            m = db.record_payment(user_id, plan, slots=n, note=note, **dates)
        except db.BookingError as e:
            return _clanarine_back(request, error=str(e))
        return _clanarine_back(request, ok=f"{PLAN_LABELS[plan]}: uplata evidentirana — {n} {_termin(n)} "
                                           f"do {m.bought[-1].until:%-d.%-m.%Y.}, ukupno preostalo "
                                           f"{m.slots_left(config.today())}.")
    # the treninga a month only mean something for grupni; anything else is unlimited
    quota = sessions if (plan in config.STRIPE_TIER_PRICES and sessions in config.GRUPNI_TIERS) else None
    # the QMove tier only for online (none named: record_payment keeps the row's, START for a new one)
    online_tier = tier if (plan == "online" and tier in ONLINE_TIERS) else None
    # the period's trainings (10.12.2026): a paket's alone; a value that is no number is none of 1 to the max
    typed_n = _whole(period_sessions) if quota and period_sessions.strip() else None
    try:
        m = db.record_payment(user_id, plan, sessions_per_cycle=quota, tier=online_tier, pay_day=pay,
                              period_sessions=typed_n, note=note, **dates)
    except db.BookingError as e:
        return _clanarine_back(request, error=str(e))
    from urllib.parse import quote
    # the flash names the tier as grupni's names its treninga: by its card's title
    named = f" ({copy.online_tier_names(db.copy_texts())[m.tier]})" if plan == "online" else ""
    # the number of trainings the period just bought has of its own (10.12.2026), said at once:
    # for a renewal paid early nothing on the page shows it until that period begins
    own = m.period_number(m.next_payment - timedelta(days=1)) if m.next_payment is not None else None
    counted = f", {own} {plural(own, 'trening', 'treninga', 'treninga')} u razdoblju" if own else ""
    msg = (f"{PLAN_LABELS[plan]}{f' ({quota} treninga/mj)' if quota else ''}{named}: uplata evidentirana — "
           f"{_pay_said(m)}{counted}")
    return _clanarine_back(request, ok=msg)


@app.post("/clanarine/{user_id}/ukloni")
def clanarine_ukloni(request: Request, user_id: int, plan: str = Form(...)):
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    if not db.remove_membership(user_id, plan):
        raise HTTPException(status_code=404)
    return _clanarine_back(request, ok="Članarina je uklonjena.")


@app.post("/clanarine/{user_id}/ponisti")
def clanarine_ponisti(request: Request, user_id: int, plan: str = Form(...), payment: int | None = Form(None)):
    """"Poništi zadnju uplatu" (29.11.2026), staff alone: the member's
    newest uplata of `plan` undone (db.void_last_payment: the membership
    back to what it was before it, or removed when it was the plan's
    first; the payment marked void, in no "Računi" and no /statistika).
    `payment` is the uplata the page showed (its form's hidden field): one
    that is no longer the newest undoable is refused, so a second send or a
    page drawn before a newer uplata undoes nothing more. The flash names
    the uplata's day and what the plan is now; refused, the error's
    sentence."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    if plan not in PLAN_TYPES:
        raise HTTPException(status_code=400, detail="Nepoznat plan.")
    from urllib.parse import quote
    try:
        p, m = db.void_last_payment(user_id, plan, user.id, payment_id=payment)
    except db.BookingError as e:
        return _clanarine_back(request, error=str(e))
    now = ("plan je uklonjen." if m is None else
           f"preostalo termina: {m.slots_left(config.today())}." if m.per_slot else
           _pay_said(m))
    msg = f"{PLAN_LABELS[plan]}: uplata od {p.paid_on.strftime('%-d.%-m.%Y.')} je poništena — {now}"
    return _clanarine_back(request, ok=msg)


def _read_price(value: str) -> Decimal | None:
    """An amount as staff type it ("35", "35,50", "35.50 €"): 0.01 to
    9999.99; None for an empty field, a ValueError for anything else."""
    value = value.replace("€", "").strip().replace(",", ".")
    if not value:
        return None
    if not re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,2})?", value) or not Decimal(value):
        raise ValueError(value)
    return Decimal(value).quantize(Decimal("0.01"))


# what each price of /clanarine/podaci is called, in PRICE_KEYS' order
PRICE_LABELS = {**{f"grupni:{n}": f"Grupni trening — {n} treninga" for n in PAKETI},
                **{plan: f"{PLAN_LABELS[plan]} — jedan termin" for plan in SLOT_PLANS}}
DETAILS_FIELDS = {"recipient": 70, "street": 70, "place": 70, "phone": 40}      # the columns' lengths


def _details_page(request: Request, user, typed: dict | None = None, error: str = "", status_code: int = 200):
    """/clanarine/podaci as it is stored, or as it was just typed when that
    was refused (nothing typed is lost)."""
    d = db.payment_details()
    stored = {name: getattr(d, name) if d is not None else "" for name in (*DETAILS_FIELDS, "iban")}
    stored["iban"] = uplatnica.spaced(stored["iban"])
    table = d.price_table if d is not None else {}
    prices = {k: tuple(uplatnica.euros(x) for x in table[k]) if k in table else ("", "") for k in PRICE_KEYS}
    if typed is not None:
        stored, prices = {**stored, **typed["fields"]}, typed["prices"]
    by = db.get_user(d.updated_by) if d is not None and d.updated_by else None
    return templates.TemplateResponse(request, "uplata_podaci.html", _ctx(
        request, user, values=stored, prices=prices, price_labels=PRICE_LABELS, lengths=DETAILS_FIELDS, problem=error,
        updated=d.updated_at.astimezone(config.TZ) if by is not None else None,
        updated_by=(by.full_name or by.email) if by is not None else ""), status_code=status_code)


@app.get("/clanarine/podaci", response_class=HTMLResponse)
def details_page(request: Request):
    """"Podaci za uplatu" (30.11.2026), staff alone: the account members pay
    to, the number they ask at, the exact prices and their bazna cijena
    (models.PaymentDetails)."""
    user, redirect = _require_admin(request)
    return redirect or _details_page(request, user)


@app.post("/clanarine/podaci")
async def details_save(request: Request):
    """Its form. Refused whole, nothing saved, what was typed still there:
    an IBAN whose control digits are wrong, a recipient without an IBAN or
    the other way round, a price that is none. A price left empty has none
    (its window shows the contact alone); an empty bazna cijena is the
    price's own. Saved, the owner gets an email whenever the IBAN is not the
    one it was (mailer.send_account_changed), whoever changed it."""
    form = await request.form()
    return await run_in_threadpool(_details_save, request, {k: str(v) for k, v in form.items()})


def _details_save(request: Request, form: dict[str, str]):
    """details_save after its form is read (the database and the email)."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    fields = {name: re.sub(r"\s+", " ", form.get(name, "")).strip()[:size] for name, size in DETAILS_FIELDS.items()}
    typed = {"fields": {**fields, "iban": form.get("iban", "").strip()[:60]},
             "prices": {k: (form.get(f"price_{k}", "").strip()[:20], form.get(f"base_{k}", "").strip()[:20])
                        for k in PRICE_KEYS}}

    def refuse(text: str):
        return _details_page(request, user, typed, text, status_code=400)

    iban = uplatnica.read_iban(typed["fields"]["iban"]) if typed["fields"]["iban"] else ""
    if iban is None:
        return refuse("IBAN nije ispravan: mora početi s HR, imati 21 znak i točan kontrolni broj. Provjeri ga.")
    if bool(iban) != bool(fields["recipient"]):
        return refuse("Upiši i primatelja i IBAN, ili ostavi oba prazna.")
    prices = {}
    for k in PRICE_KEYS:
        try:
            price, base = (_read_price(v) for v in typed["prices"][k])
        except ValueError:
            return refuse(f"{PRICE_LABELS[k]}: cijena mora biti broj, npr. 35 ili 35,50.")
        if price is None and base is not None:
            return refuse(f"{PRICE_LABELS[k]}: upiši i cijenu.")
        if price is not None:
            prices[k] = (price, base if base is not None else price)
    before = db.save_payment_details(user.id, iban=iban, prices=prices, **fields)
    if before != iban and config.OWNER_EMAIL:
        try:
            mailer.send_account_changed(config.OWNER_EMAIL, user.full_name or user.email, before, iban)
        except Exception as e:                           # noqa: BLE001 — saved whatever becomes of the email
            print(f"[mail] the account's change was not sent: {e}")
    from urllib.parse import quote
    return RedirectResponse("/clanarine/podaci?ok=" + quote("Podaci za uplatu su spremljeni."), status_code=303)


def _whole(value: str) -> int:
    """A form's whole number; -1, which no rule takes, for anything else
    (an empty field, a sign, a fraction, a number no one types)."""
    value = value.strip()
    return int(value) if value.isascii() and value.isdigit() and len(value) < 6 else -1


def _slots_said(m) -> str:
    """"5 do 8.1.2027.", or that none is left."""
    today = config.today()
    return ", ".join(f"{n} do {until:%-d.%-m.%Y.}" for until, n in db.slots_by_date(m, today)) or "nema ih."


@app.post("/clanarine/{user_id}/produlji")
def clanarine_produlji(request: Request, user_id: int, plan: str = Form(...), days: str = Form(""),
                       extra: str = Form("0"), pack: str = Form("")):
    """"Produlji" (30.11.2026), staff alone, any plan a member holds, at any
    time: its next payment and dospijeće `days` later, what is left of its
    trainings as it was, with `extra` more where staff add some; of a plan
    held by termini, one uplata's unused termini (`pack`, its id) `days`
    later (db.extend_membership, whose refusals show as the error)."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    if plan not in PLAN_TYPES:
        raise HTTPException(status_code=400, detail="Nepoznat plan.")
    n, more = _whole(days), _whole(extra)
    try:
        m = db.extend_membership(user_id, plan, n, more, by=user.id, pack=_whole(pack) if pack.strip() else None)
    except db.BookingError as e:
        return _clanarine_back(request, error=str(e))
    if m.per_slot:
        return _clanarine_back(request, ok=f"{PLAN_LABELS[plan]}: produljeno za {_extension_text(n, 0)} — "
                                           f"preostali termini vrijede: {_slots_said(m)}")
    # a plan without a paket takes no trainings, whatever was posted
    given = _extension_text(n, more if m.sessions_per_cycle else 0)
    return _clanarine_back(request, ok=f"{PLAN_LABELS[plan]}: produljeno za {given} — {_pay_said(m)}")


@app.post("/clanarine/{user_id}/ponisti-produljenje")
def clanarine_ponisti_produljenje(request: Request, user_id: int, plan: str = Form(...),
                                  extension: int | None = Form(None)):
    """"Poništi produljenje" (30.11.2026), staff alone: the plan's newest
    extension undone while nothing newer stands on it
    (db.void_last_extension). `extension` is the one the page showed, as
    "Poništi zadnju uplatu" posts its uplata."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    if plan not in PLAN_TYPES:
        raise HTTPException(status_code=400, detail="Nepoznat plan.")
    try:
        ext, m = db.void_last_extension(user_id, plan, user.id, extension_id=extension)
    except db.BookingError as e:
        return _clanarine_back(request, error=str(e))
    undone = f"{PLAN_LABELS[plan]}: produljenje za {_extension_text(ext.days, ext.extra_sessions)} je poništeno — "
    if m.per_slot:
        return _clanarine_back(request, ok=f"{undone}preostali termini vrijede: {_slots_said(m)}")
    return _clanarine_back(request, ok=f"{undone}{_pay_said(m)}")


@app.post("/clanarine/{user_id}/odgodi")
def clanarine_odgodi(request: Request, user_id: int, plan: str = Form(...), typed: str = Form("", alias="date")):
    """"Odgodi uplatu" (9.12.2026), staff alone, a plan held by the month:
    "Sljedeća uplata", the day its next payment is expected, from its Kraj
    to db.Membership.PAY_SHIFT_MAX days after it, without an uplata, for
    every month until staff change it (db.set_pay_day, whose refusals show
    as the error; a field `date` that is no date, or none, the uplata
    dialog's sentence). Says the payment day, dospijeće and, where they
    part, the period's end; the search kept. Since 15.12.2026 in the
    member's words (_pay_said): "vrijedi do" Kraj, the next payment
    "najkasnije do" dospijeće; back on Kraj, Kraj named once, as the
    period's end."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    if plan not in PLAN_TYPES:
        raise HTTPException(status_code=400, detail="Nepoznat plan.")
    try:
        day = _typed_day(typed)
    except ValueError:
        day = None
    if day is None:
        return _clanarine_back(request, error=TYPED_DAY_BAD)
    try:
        m = db.set_pay_day(user_id, plan, day)
    except db.BookingError as e:
        return _clanarine_back(request, error=str(e))
    if m.pay_day != m.next_payment:                  # "vrijedi do 1.1.2027., sljedeća uplata 15.1.2027., najkasnije do …"
        return _clanarine_back(request, ok=f"{PLAN_LABELS[plan]}: {_pay_said(m)}")
    return _clanarine_back(request, ok=f"{PLAN_LABELS[plan]}: sljedeća uplata opet na kraju razdoblja, "
                                       f"{m.next_payment:%-d.%-m.%Y.}, {_next_said(m, m.next_payment)}")


@app.post("/clanarine/{user_id}/treninga")
def clanarine_treninga(request: Request, user_id: int, plan: str = Form(...), n: str = Form("")):
    """"Treninga" (10.12.2026), staff alone, a group plan with a paket: the
    number of trainings of the member's own period now, in its paket's
    place (db.set_period_sessions, whose refusals show as the error; `n`
    that is no whole number, the range's sentence). Says what the period
    allows now (an extension's trainings with it) and until when; the
    search kept."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    if plan not in PLAN_TYPES:
        raise HTTPException(status_code=400, detail="Nepoznat plan.")
    try:
        m = db.set_period_sessions(user_id, plan, _whole(n))
    except db.BookingError as e:
        return _clanarine_back(request, error=str(e))
    day = m.last_paid_day(config.today())
    quota, end = m.quota_on(day), m.cycle_bounds(day)[1]
    return _clanarine_back(request, ok=f"{PLAN_LABELS[plan]}: {quota} {plural(quota, 'trening', 'treninga', 'treninga')} "
                                       f"u razdoblju do {end:%-d.%-m.%Y.}")


@app.post("/clanarine/{user_id}/napomena")
def clanarine_napomena(request: Request, user_id: int, plan: str = Form(...), payment: int | None = Form(None),
                       note: str = Form("")):
    """"Napomena" (10.12.2026), staff alone: staff's note on the uplata
    `payment` of that member's plan, the one the page showed (an empty
    text clears it; db.set_payment_note: one line, at most 200 characters;
    an uplata undone, another member's or another plan's is refused with
    its sentence). Says which uplata's note was kept or cleared; the
    search kept. The member never reads it."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    if plan not in PLAN_TYPES:
        raise HTTPException(status_code=400, detail="Nepoznat plan.")
    try:
        p = db.set_payment_note(user_id, plan, payment, note)
    except db.BookingError as e:
        return _clanarine_back(request, error=str(e))
    done = "spremljena" if p.note else "obrisana"
    return _clanarine_back(request, ok=f"{PLAN_LABELS[plan]}: napomena uz uplatu od {p.paid_on:%-d.%-m.%Y.} je {done}.")


# ---------- the error pages ----------
#
# Every error a browser asks a page for is a small Croatian page
# (error.html), never raw English JSON or "Internal Server Error": since
# 29.11.2026 an unknown address, a missing static file and a method a route
# does not take too (Starlette's own 404 and 405), a path or form value that
# fails its type (422) and a crash (500). A fetch keeps what it got:
# FastAPI's JSON, Starlette's plain text.
ERROR_PAGES = {400: "Uneseni tekst je predug ili neispravan — vrati se i skrati ga.",
               403: "Nemaš ovlasti za ovu stranicu.", 404: "Stranica ne postoji.",
               405: "Ova radnja ovdje nije dostupna.",
               413: "Datoteka je prevelika — vrati se i odaberi manju.",
               422: "Neispravan zahtjev — vrati se i pokušaj ponovno.",
               500: "Nešto je pošlo po zlu. Pokušaj ponovno; ako se ponovi, javi treneru."}
# the 500's own page when even error.html cannot be drawn (its _ctx reads
# the database, which may be what failed): no template, no database
ERROR_500_BARE = (
    '<!doctype html><html lang="hr"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1"><title>500 — QMT</title>'
    "<style>:root{color-scheme:light dark}body{margin:0;padding:10vh 16px 0;font-family:system-ui,sans-serif;"
    "text-align:center;background:Canvas;color:CanvasText}main{max-width:420px;margin:0 auto}"
    "p{line-height:1.5}a{color:inherit}</style></head><body><main><h1>500</h1>"
    f"<p>{ERROR_PAGES[500]}</p><p><a href=\"/raspored\">{copy.SLOTS['app.error.back'].default}</a></p>"
    "</main></body></html>")


def _wants_page(request: Request) -> bool:
    """Whether an error is answered with the Croatian page: a request a
    browser makes for a page, a navigation or a form post
    (_asks_for_page), or one whose Accept names HTML. A fetch (Accept
    application/json, or */* with no navigation) is not."""
    return _asks_for_page(request) or "text/html" in request.headers.get("accept", "")


def _error_page(request: Request, code: int, headers=None):
    """error.html for `code`, its sentence ERROR_PAGES'."""
    return templates.TemplateResponse(
        request, "error.html", _ctx(request, current_user(request), code=code, message=ERROR_PAGES[code]),
        status_code=code, headers=headers)


# The handlers are plain functions (29.11.2026): the page reads the
# database (_ctx), and Starlette runs a sync handler in its thread pool,
# where an async one would hold the one event loop while it waits. A fetch's
# answer is FastAPI's own, built here as its async handlers build it. Since
# the same day a value the database refuses (DataError) is a 400 page.

@app.exception_handler(StarletteHTTPException)
def croatian_http_errors(request: Request, exc: StarletteHTTPException):
    """403, 404 and 405 as the Croatian page (405 since 29.11.2026: "Ova
    radnja ovdje nije dostupna."), registered for Starlette's class, which
    covers FastAPI's and Starlette's own (the router's 404 and 405, a
    missing static file), for a request that wants a page (_wants_page); a
    fetch keeps FastAPI's JSON. A 403 or 404 a route raises (FastAPI's
    HTTPException, the one this handler took until then) is the page for
    every request, as it was. Any other status as before."""
    headers = getattr(exc, "headers", None)
    raised_here = isinstance(exc, HTTPException) and exc.status_code in (403, 404)   # a route's, as before
    if exc.status_code in (403, 404, 405, 413) and (raised_here or _wants_page(request)):
        return _error_page(request, exc.status_code, headers)
    from fastapi.responses import Response

    if exc.status_code < 200 or exc.status_code in (204, 205, 304):                   # no body allowed
        return Response(status_code=exc.status_code, headers=headers)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=headers)


@app.exception_handler(RequestValidationError)
def croatian_validation_errors(request: Request, exc: RequestValidationError):
    """A path or form value that fails its type (/karton/abc, effort=x,
    29.11.2026): for a request that wants a page the Croatian page, 422;
    else FastAPI's JSON, as before."""
    if _wants_page(request):
        return _error_page(request, 422)
    from fastapi.encoders import jsonable_encoder

    return JSONResponse({"detail": jsonable_encoder(exc.errors())}, status_code=422)


@app.exception_handler(DataError)
def croatian_data_errors(request: Request, exc: DataError):
    """The database refused a value (29.11.2026, the net under every form a
    route does not check itself: a text longer than its column, a number
    past its type): for a request that wants a page the Croatian page,
    400, "Uneseni tekst je predug ili neispravan — vrati se i skrati ga.";
    else JSON {"detail": that sentence}, 400. Logged: the route and the
    database's own words (never the statement's values, a member's text)."""
    reason = str(getattr(exc, "orig", None) or type(exc).__name__).splitlines()[0]
    print(f"[db] {request.method} {request.url.path}: refused, {reason}")
    if _wants_page(request):
        return _error_page(request, 400)
    return JSONResponse({"detail": ERROR_PAGES[400]}, status_code=400)


@app.exception_handler(Exception)
def croatian_server_errors(request: Request, exc: Exception):
    """A crash (29.11.2026): for a request that wants a page the Croatian
    page, 500; else Starlette's plain "Internal Server Error", as before.
    It never raises: when error.html cannot be drawn (_ctx reads the
    database, which may be what failed) its own bare page with the same
    sentence (ERROR_500_BARE). Starlette's ServerErrorMiddleware, which
    calls it, sends this and then raises the exception again, so the
    traceback still reaches the server's log (tests/test_booking.py holds
    it). ServerErrorMiddleware is outside every middleware of the app's, so
    the security headers are set here (_secure, 29.11.2026)."""
    try:
        if not _wants_page(request):
            response = PlainTextResponse("Internal Server Error", status_code=500)
        else:
            response = _error_page(request, 500)
    except Exception:
        response = HTMLResponse(ERROR_500_BARE, status_code=500)
    try:
        _secure(request.scope, response.headers)
    except Exception:
        pass
    return response


@app.get("/statistika", response_class=HTMLResponse)
def statistika(request: Request):
    """Owner's traffic view: uplate per plan per month, from the ledger.
    Card payments will land here too once Stripe writes to the same table."""
    user, redirect = _require_owner(request)
    if redirect:
        return redirect
    return templates.TemplateResponse(request, "statistika.html", _ctx(
        request, user, stats=db.payment_stats(),
        plans=PLAN_TYPES, plan_abbr=PLAN_ABBR, plan_labels=PLAN_LABELS))


# ---------- korisnici (every account; the roles, deleting an account: an admin's) ----------
#
# Until 7.12.2026 the owner's alone. Then staff's (the owner: "He
# should be able to delete a user from the app completely. Lets allow him to
# use the Korisnici tab where he can delete a user and all of its content
# completely" … "Lets implement a search bar as well on the Korisnici tab"):
# the list and deleting an account were _require_trainer's, the roles
# _require_owner's. Since 15.12.2026 (the roles) the page, deleting and the
# Trener's role are _require_admin's ("the number of users" is no Trener's;
# "Me and Amir appoint a Trainer"), the admin's role the owner's
# (POST /korisnici/{id}/admin), each row's buttons what its viewer may press
# (_role_moves).

def _deletion_lines(found: dict[str, int]) -> list[str]:
    """What deleting an account takes with it, in words, a line a kind and
    only the kinds he has (db.account_contents): "12 rezervacija", "2
    članarine", "Karton: 3 unosa mase, 2 dokumenta, 1 fotografija,
    upitnik", "5 dvoranskih treninga", "2 online treninga", "7 poruka",
    "6 datoteka"."""
    def n(kind: str, one: str, few: str, many: str) -> str:
        k = found.get(kind, 0)
        return f"{k} {plural(k, one, few, many)}" if k else ""

    karton = [n("weights", "unos mase", "unosa mase", "unosa mase"),
              n("documents", "dokument", "dokumenta", "dokumenata"),
              n("photos", "fotografija", "fotografije", "fotografija"),
              "upitnik" if found.get("upitnik") else "",
              n("logs", "zapis dnevnika", "zapisa dnevnika", "zapisa dnevnika")]
    lines = [n("bookings", "rezervacija", "rezervacije", "rezervacija"),
             n("memberships", "članarina", "članarine", "članarina"),
             "Karton: " + ", ".join(k for k in karton if k) if any(karton) else "",
             n("gym", "dvoranski trening", "dvoranska treninga", "dvoranskih treninga"),
             n("online", "online trening", "online treninga", "online treninga"),
             n("messages", "poruka", "poruke", "poruka"),
             n("files", "datoteka", "datoteke", "datoteka")]
    return [line for line in lines if line]


@app.get("/korisnici", response_class=HTMLResponse)
def users_page(request: Request):
    """"Korisnici" (staff since 7.12.2026; the owner's alone until then):
    every account, the admin's list of members' look (kao.html's rows), the
    newest first as it always was (db.list_all_users: who registered is
    what the owner opens it for, and the search finds a name), each with
    its name in its status's colour, its
    email, "čeka potvrdu" while it is not verified, its role (vlasnik,
    admin, trener, polaznik), a member's plans (the running ones, then the lapsed
    ones marked so), the day it registered, and its actions: a member's
    "Karton →", the role's buttons this viewer may press (_role_moves, since
    15.12.2026 an admin's page: the owner's alone until then), and "Obriši" for an account staff
    may delete (a member's: never a staff account), whose dialog says in
    numbers what goes (db.account_contents, one statement for the page).
    `?q=` keeps the rows whose name or email holds every word typed
    (models.matches, folded), as /clanarine's search: the page without its
    script, which filters the same way as it is typed; the rest are drawn
    hidden. The page reads the same number of statements for 5 accounts as
    for 500."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    users, today = db.list_all_users(), config.today()
    plans_map = {row["user"].id: row["plans"] for row in db.memberships_overview()}
    owner = _is_owner(user)
    contents = db.account_contents(u.id for u in users if not _is_staff(u))
    q = request.query_params.get("q", "").strip()
    order = {p: i for i, p in enumerate(PLAN_TYPES)}
    rows = []
    for u in users:
        held = sorted(plans_map.get(u.id, []), key=lambda m: order.get(m.plan, len(order)))
        staff = _is_staff(u)
        name = u.full_name or u.email
        rows.append({
            "user": u, "name": name, "staff": staff,
            # each name's colour (28.11.2026, build 3 of the admin view): a
            # member's status from the rows read above, a staff account's the admin's
            "status": "admin" if staff else member_status(held, today),
            "role": "vlasnik" if _is_owner(u) else "admin" if u.is_admin else "trener" if u.is_trainer else "polaznik",
            "moves": _role_moves(user, u),
            # a member's plans in words: the running ones, then the lapsed ones
            "plans": "" if staff else " · ".join(
                [PLAN_LABELS[m.plan] for m in held if m.is_active(today)]
                + [f"{PLAN_LABELS[m.plan]} (istekla)" for m in held if not m.is_active(today)]),
            # tz: the registration day in the studio's time zone, as /profil's
            # (29.11.2026: the database's zone until then, UTC on prod)
            "since": u.created_at.astimezone(config.TZ),
            # "Obriši": a member's account, never one's own nor a staff one (db.delete_account)
            "goes": json.dumps(_deletion_lines(contents.get(u.id, {})), ensure_ascii=False) if not staff else "",
            "hit": matches(q, name, u.email)})
    return templates.TemplateResponse(request, "korisnici.html", _ctx(
        request, user, rows=rows, owner=owner, q=q, found=sum(1 for r in rows if r["hit"]),
        unverified_days=db.UNVERIFIED_DAYS))


def _korisnici_back(request: Request, **flash: str) -> RedirectResponse:
    """Back to /korisnici after one of its writes, the search kept
    (_back_with_search, /clanarine's)."""
    return _back_with_search(request, "/korisnici", **flash)


@app.post("/korisnici/{user_id}/trainer")
def grant_trainer(request: Request, user_id: int, revoke: str = Form("")):
    """Granting or taking away the trainer role (staff): the owner's, and
    since 15.12.2026 an admin's too (the owner: "Me and Amir appoint a
    Trainer"), who may change only an account that is neither an admin,
    nor the owner, nor his own (ROLE_NOT_YOURS; asked in the write itself,
    db.set_trainer_id: an account made an admin meanwhile is not his).
    Taken away, staff takes the admin's rights with it. The owner's own
    role is never taken."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    with db.session_scope() as s:
        target = s.get(db.User, user_id)
    if target is None:
        raise HTTPException(status_code=404)
    if revoke == "1" and _is_owner(target):
        return _korisnici_back(request, error="Vlasniku se uloga ne može ukinuti.")
    if not db.set_trainer_id(user_id, revoke != "1", by_admin=None if _is_owner(user) else user.id):
        return _korisnici_back(request, error=ROLE_NOT_YOURS)
    msg = f"{target.name or target.email} " + ("više nije trener." if revoke == "1" else "je sada trener.")
    return _korisnici_back(request, ok=msg)


# ---- the admin's role (15.12.2026), the owner's alone ----

# an admin's press on an admin's, the owner's or his own role
ROLE_NOT_YOURS = "Ulogu admina i vlasnika mijenja samo vlasnik."


@app.post("/korisnici/{user_id}/admin")
def grant_admin(request: Request, user_id: int, revoke: str = Form("")):
    """Making an account an admin, or taking the admin's rights away (the
    owner: "I … am the owner and the highest in the hierarchy on the app.
    Then comes Amir who is the admin"): the owner's alone. Made an admin,
    an account is staff too; taken away, it stays staff, a Trener
    (db.set_admin_id). The owner's own role is never taken."""
    user, redirect = _require_owner(request)
    if redirect:
        return redirect
    with db.session_scope() as s:
        target = s.get(db.User, user_id)
    if target is None:
        raise HTTPException(status_code=404)
    if revoke == "1" and _is_owner(target):
        return _korisnici_back(request, error="Vlasniku se uloga ne može ukinuti.")
    if not db.set_admin_id(user_id, revoke != "1"):
        raise HTTPException(status_code=404)
    msg = f"{target.name or target.email} " + ("više nije admin." if revoke == "1" else "je sada admin.")
    return _korisnici_back(request, ok=msg)


def _role_moves(viewer, u) -> dict[str, bool]:
    """The role's buttons `viewer` gets on `u`'s row of /korisnici
    (15.12.2026), a step of the ladder each, Član ↔ Trener ↔ Admin, every
    press asking first: a member's "Promoviraj u trenera", a Trener's
    "Promoviraj u admina" (the owner's) and "Ukini trenera", an admin's
    "Ukini admina" (the owner's). An admin sees an admin's role, the
    owner's and his own as words; nobody's button takes the owner's."""
    owner = _is_owner(viewer)
    staff_his = not _is_owner(u) and (owner or (not u.is_admin and u.id != viewer.id))
    trener = u.is_trainer and not u.is_admin and not _is_owner(u)
    return {"to_trener": staff_his and not u.is_trainer, "to_admin": owner and trener,
            "off_trener": staff_his and trener, "off_admin": owner and u.is_admin and not _is_owner(u)}


# the word the question asks for before an account goes, and its refusal
DELETE_WORD = "OBRIŠI"
DELETE_WORD_WRONG = f"Za potvrdu upiši {DELETE_WORD} — račun nije obrisan."
# the deletion gave way to a write of the member's at that moment (a deadlock the database ended)
DELETE_BUSY = "Račun se upravo mijenjao pa nije obrisan — pokušaj ponovno."


@app.post("/korisnici/{user_id}/obrisi")
def delete_user(request: Request, user_id: int, background: BackgroundTasks, potvrda: str = Form("")):
    """"Obriši" on /korisnici (7.12.2026, staff; the owner: "He should be
    able to delete a user from the app completely"): the account and
    everything of it (db.delete_account), then his files from storage, once
    that has committed. Only with the word the dialog asks for typed into
    it, "OBRIŠI" (folded: "obrisi", any case, is the same word), which the
    server asks too: a slip or a replayed form deletes nothing. Its
    refusals come back as their sentences; an id with no account is a 404.
    Back to /korisnici with the search kept, "Korisnik je obrisan."; the
    log names only the two ids. No email goes. Staff acting as him then, or
    his own open session, end cleanly at their next request (the acting
    guard; current_user finds no one). Since 8.12.2026 his Google calendar's
    connection, read before the account goes (its row goes with it), is
    taken away at Google after the response (gcal_sync.forget: the app's
    calendar deleted, the token revoked, best effort): the deletion never
    waits on Google nor fails because of it."""
    user, redirect = _require_admin(request)
    if redirect:
        return redirect
    if fold(potvrda).strip() != fold(DELETE_WORD):
        return _korisnici_back(request, error=DELETE_WORD_WRONG)
    from sqlalchemy.exc import OperationalError

    connection = db.google_calendar_of(user_id)
    try:
        files = db.delete_account(user_id, user.id)
    except LookupError:
        raise HTTPException(status_code=404)
    except db.BookingError as e:
        return _korisnici_back(request, error=str(e))
    except OperationalError:
        # the database gave up a wait in a circle (a write of his that takes its row before his
        # membership's, db.set_gym_day, at that very moment): nothing was deleted, and a 500 would
        # leave staff not knowing whether it was
        return _korisnici_back(request, error=DELETE_BUSY)
    lost = 0
    for name in files:                                   # the rows are gone: a file left behind is harmless
        try:
            storage.delete(name)
        except Exception as e:                           # noqa: BLE001 — the account is deleted whatever a file does
            lost += 1
            print(f"[korisnici] a file of account {user_id} was not deleted: {type(e).__name__}")
    print(f"[korisnici] account {user_id} deleted by {user.id}" + (f" ({lost} files left)" if lost else ""))
    background.add_task(gcal_sync.forget, connection)
    return _korisnici_back(request, ok="Korisnik je obrisan.")


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    """Served from the root so the SW can control the whole origin —
    /static/sw.js could only control /static/."""
    path = Path(__file__).parent / "static" / "sw.js"
    return FileResponse(path, media_type="application/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
