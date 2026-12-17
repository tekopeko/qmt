"""The designer's bundle (6.12.2026). The owner: "I employed a graphical
designer to help me design the app a little better. Can we create an
interactive HTML which I can send her which she can then edit with her
claude session? The html should include every page we have in the app for
example for Filip Maric … You can also give me a template which will be
easier for us to implement back into our app."

    sh scripts/dizajn/kopija.sh <box ip>    # production's content, demo people only
    python scripts/dizajn/build.py          # writes data/dizajn/za-dizajnericu/ (--baza qmt: the dev seed)

Three files, all for her, in a folder of their own that she opens in VS
Code (7.12.2026, the owner, of the second round: "Give me a CLAUDE.md file
as well so she can just paste the three files in her folder"). The third
is the brief her Claude Code session loads by itself, CLAUDE.md, written
out from this folder's UPUTE-ZA-CLAUDE.md (kept under that name here: a
CLAUDE.md in this repo would be read by the developer's own sessions):

- qmt-dizajn.html: every page of the app as it renders today, from a
  LOCAL database: by default qmt_dizajn, kopija.sh's copy of production
  with every real person taken out, so its texts, announcements, prices,
  timetable and exercises are the live ones (the first bundle was built
  from the dev seed and showed the seed's "Pilates za cure", which the live
  page never had: the owner, "What is going on"). The pages are the guest's,
  Filip Marić's (the demo member with a bit of everything), a demo
  member's online side, the trainer's admin and the trainer acting as Filip,
  one at a time in a frame, with a page list, a theme switch, a width
  switch (360 / 390 / 768 / 1280) and the template applied live. Links
  between the pages work, nothing is sent (fetch, forms and the service
  worker are stubbed). The raspored's week is a page of its own since
  7.12.2026, a member's and the trainer's, and the two views' switch
  leads between them (shell.html's route): in the first bundle that
  switch led back to the month, so she never saw the week ("the button
  switching to the weekly layout was not working"). The pages' shared <style> and <script> blocks are
  stored once (DATA.blocks) and put back when a page is shown.
- qmt-predlozak.css: the template she fills: base.html's token blocks as
  they are today (each token a line, said in Croatian what it colours),
  the fonts, the text's size and the radii, then section 4, the app's
  design layer as it is (templates/_dizajn.css: her own component rules of
  the round before, since 7.12.2026; empty rules for the main components
  until then), and a block for notes on what CSS cannot say. The same
  text is the editable block at the top of the html; what she sends back
  is that block, which goes 1:1 into base.html's theme blocks and
  _dizajn.css.

Local only: it refuses any database but qmt_dizajn and the dev one, each
through the local socket with no password, and blanks the live keys
before importing the app (the dev .env holds a live Resend key and
production's bucket, as tests/conftest.py does). It writes to that local
database: dev passwords for the accounts it logs in as (lozinka123, the
trainer trener123), once, three chat messages of Filip's, so the chat
has something to show, and, when he has no termin ahead, his next three
(freshen(), 15.12.2026: the demo people's termini on production end on
10.12.2026). A landing photo the local disk does not hold is
fetched from the live site (/slika is public); a progress photo of
Filip's is drawn again as the demo's placeholder. Every page is checked
for an account number other than the test one (HR1210010051863000160)
and for a key's shape; one found stops the build.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

for _key in ("RESEND_API_KEY", "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET",
             "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET"):
    os.environ[_key] = ""

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "data" / "dizajn" / "za-dizajnericu"
HERE = Path(__file__).resolve().parent

FILIP = "filip.maric.demo@example.com"
TEST_IBAN = "HR1210010051863000160"
PASSWORD = "lozinka123"          # the dev database's demo value (seed_demo's)
TRAINER_PASSWORD = "trener123"   # the dev trainer's (seed_demo's)
VERSION = "7.12.2026"


DATABASES = ("qmt_dizajn", "qmt")
LIVE = "https://qmtraining.eu"


def guard() -> None:
    """Only a local database of the two, through the socket, no password,
    never in production (seed_demo's rule, its name widened by one)."""
    from sqlalchemy.engine import make_url

    from qmt import config

    url = make_url(config.DATABASE_URL)
    if config.IS_PROD or (url.host or "") not in ("", "localhost", "127.0.0.1") or url.password \
            or url.database not in DATABASES:
        sys.exit("The bundle is built only from a local database: qmt_dizajn (kopija.sh) or qmt.")


def ids() -> dict:
    """The ids the page list needs: Filip's account, his gym trainings by
    state, an exercise of his maxes, his next termin; the first demo
    member with an online plan; a gym template."""
    from sqlalchemy import text

    from qmt import config, db

    with db.session_scope() as s:
        q = lambda sql, **kw: s.execute(text(sql), kw).all()           # noqa: E731
        filip = q("select id from users where email = :e", e=FILIP)
        if not filip:
            sys.exit(f"{FILIP} is not in the database: run kopija.sh (or, for the dev seed, the demo member's "
                     "script with LOCAL=1) first.")
        filip = filip[0][0]
        # the online side's member: one with an online plan and a filled
        # questionnaire (the programmes follow its level), a running plan first
        online = q("select u.email, u.name, m.id, m.next_payment from users u join memberships m on m.user_id = u.id "
                   "where m.plan = 'online' and not u.is_trainer and u.email <> :e "
                   "and exists (select 1 from onboarding_responses o where o.user_id = u.id) "
                   "order by m.next_payment < current_date, u.id limit 1", e=FILIP)
        gym = q("select id, session_id, held_on, finished_at from gym_trainings where user_id = :u order by held_on, id",
                u=filip)
        today = config.today()
        done = next(r[0] for r in gym if r[3] is not None and r[1] is not None)
        open_ = next((r[0] for r in gym if r[3] is None and r[2] <= today), done)
        prepared = next((r[0] for r in gym if r[3] is None and r[2] > today and r[1] is not None), open_)
        upcoming = next((r[1] for r in gym if r[2] > today and r[1] is not None), None)
        template = q("select id from gym_templates order by id limit 1")[0][0]
    maxes = db.estimated_maxes(filip)
    return {"filip": filip, "done": done, "open": open_, "prepared": prepared, "upcoming": upcoming,
            "ex": maxes[0].exercise_id if maxes else None, "template": template,
            "online": online[0][0] if online else None, "online_name": online[0][1] if online else "",
            "online_plan": online[0][2] if online and online[0][3] < today else None,
            "prog": None, "day": None}


def prepare(i: dict) -> None:
    """The dev passwords of the accounts the build logs in as, and three
    chat messages of Filip's once (straight into the table: the app's own
    send would push to devices)."""
    from sqlalchemy import text

    from qmt import auth, config, db

    with db.session_scope() as s:
        member = auth.hash_password(PASSWORD)
        for email, hashed in ((FILIP, member), (i["online"], member),
                              ("trener@qmt.local", auth.hash_password(TRAINER_PASSWORD))):
            s.execute(text("update users set password_hash = :h where email = :e"), {"h": hashed, "e": email})
        if i["online_plan"]:              # his online plan lapsed: running again, in this local copy only
            s.execute(text("update memberships set next_payment = :d where id = :m"),
                      {"d": config.today() + timedelta(days=30), "m": i["online_plan"]})
        if not s.execute(text("select 1 from messages where member_id = :u"), {"u": i["filip"]}).first():
            staff = s.execute(text("select id from users where email = 'trener@qmt.local'")).scalar()
            now = datetime.now(config.TZ)
            for back, mine, body in ((26, True, "Bok! Može li sutra umjesto 17 h doći u 18 h?"),
                                     (25, False, "Može, prebacio sam te na 18 h. Vidimo se!"),
                                     (2, True, "Hvala! Koljeno je bolje, javim kako ide čučanj.")):
                at = now - timedelta(hours=back)
                s.execute(text("insert into messages (member_id, sender_id, from_staff, body, day, created_at, read_at)"
                               " values (:m, :s, :f, :b, :d, :c, :r)"),
                          {"m": i["filip"], "s": i["filip"] if mine else staff, "f": not mine, "b": body,
                           "d": at.date(), "c": at, "r": at + timedelta(minutes=5)})


DEMO_AHEAD = 3                   # the days ahead that get a termin of Filip's
DEMO_HOUR = 18                   # the hour looked for first (an evening group, as his earlier ones)


def freshen() -> None:
    """The demo member's days ahead (15.12.2026). The demo people got their
    termini on production around 6.12.2026, the last on the 10th, so a copy
    taken later shows a member with nothing ahead: no "Tvoj sljedeći termin",
    no reserved day in either calendar, no training the trainer prepared,
    and for the trainer no termin with people on it. In this LOCAL copy
    only, and through the app's own rules (db.book: his plan, the window,
    the places), Filip is booked into one group termin on each of the next
    DEMO_AHEAD days that take him (from tomorrow: today's may have started),
    the other demo members beside him in the first where their plans let
    them, and the trainer's training for that termin is made from the first
    template. A copy in which he already has a termin ahead is left as it
    is, so a second build changes nothing."""
    from sqlalchemy import text

    from qmt import config, db

    now, today = datetime.now(config.TZ), config.today()
    with db.session_scope() as s:
        q = lambda sql, **kw: s.execute(text(sql), kw).all()           # noqa: E731
        filip = q("select id from users where email = :e", e=FILIP)
        if not filip:
            return                    # ids() says what to run first
        filip = filip[0][0]
        if q("select 1 from bookings b join training_sessions t on t.id = b.session_id "
             "where b.user_id = :u and t.starts_at > :n limit 1", u=filip, n=now):
            return
        ahead = q("select id, (starts_at at time zone :tz)::date from training_sessions "
                  "where kind = 'grupni' and not canceled and (starts_at at time zone :tz)::date > :d "
                  "order by 2, abs(extract(hour from starts_at at time zone :tz) - :h), starts_at",
                  tz=str(config.TZ), d=today, h=DEMO_HOUR)
        others = [r[0] for r in q("select id from users where email like '%@example.com' and email <> :e "
                                  "order by id", e=FILIP)]
        template = q("select id from gym_templates order by id limit 1")
    booked, days = [], set()
    for session_id, day in ahead:
        if len(booked) == DEMO_AHEAD:
            break
        if day in days:
            continue
        try:
            db.book(filip, session_id)
        except db.BookingError:
            continue                  # full, outside his plan or the window: the next one
        booked.append(session_id)
        days.add(day)
    if not booked:
        return
    for user_id in others:
        try:
            db.book(user_id, booked[0])
        except db.BookingError:
            pass                      # a lapsed demo member stays off the list, as in the app
    training = db.gym_training_for(filip, booked[0], staff=True)
    if template:
        try:
            db.apply_gym_template(training, filip, template[0][0], staff=True)
        except (ValueError, db.BookingError):
            pass


def pages(i: dict) -> list[tuple[str, str | None, list[tuple[str, str]], list[str]]]:
    """(group, account or None for the guest, [(address, title), …], the
    POSTs made after the login) in the order the list shows them."""
    member = [("/", "Početna"), ("/raspored", "Raspored · mjesec"), ("/raspored?view=week", "Raspored · tjedan"),
              ("/karton", "Karton"),
              *([(f"/karton?vjezba={i['ex']}", "Karton · povijest vježbe")] if i["ex"] else []),
              ("/dvoranski", "Dvoranski treninzi"),
              (f"/dvoranski/trening/{i['done']}", "Trening u dvorani · odrađen"),
              (f"/dvoranski/trening/{i['open']}", "Trening u dvorani · u tijeku"),
              # (his next termin's training, which the trainer prepared: a member sees it
              # only once it opens, 4 h before the termin, so his page says when)
              (f"/dvoranski/trening/{i['prepared']}", "Trening u dvorani · prije otvaranja"),
              ("/moja-clanarina", "Moja članarina"), ("/uplata/grupni?n=12", "Uplata na račun"),
              ("/cjenik", "Cjenik"), ("/prehrana", "Prehrana"), ("/poruke", "Poruke"), ("/profil", "Profil"),
              ("/upitnik", "Upitnik"), ("/vodic", "Vodič kroz trening")]
    # (a finished training's osvrt is on its page: /osvrt leads there)
    online = [("/treninzi", "Online treninzi")]
    if i["prog"] and i["day"]:
        # (the player's step needs a pass of his started, which the copy's
        # demo member cannot always start: the day page is the online side's last)
        online += [(f"/treninzi/{i['prog']}", "Program"), (f"/treninzi/{i['prog']}/dan/{i['day']}", "Dan programa")]
    # (the admin view's /raspored opens on the week since 15.12.2026: the month is asked for, and
    # the week stands first, so a bare /raspored link of the trainer's pages finds it; since
    # 17.12.2026 its edit mode, the group's grid, in the place of Termini's page, /admin)
    admin = [("/raspored?view=week", "Raspored · tjedan (trener)"), ("/raspored?view=month", "Raspored · mjesec (trener)"),
             ("/raspored?uredi=grupni", "Raspored · uređivanje tjednog rasporeda (trener)"),
             *([(f"/admin/session/{i['upcoming']}", "Termin")] if i["upcoming"] else []),
             ("/kartoni", "Kartoni"), (f"/karton/{i['filip']}", "Karton člana (pogled trenera)"),
             ("/dvoranski/clanovi", "Dvoranski treninzi · članovi"), ("/dvoranski/predlosci", "Predlošci treninga"),
             (f"/dvoranski/predlosci/{i['template']}", "Predložak treninga"),
             ("/clanarine", "Članarine"), ("/korisnici", "Korisnici"), ("/statistika", "Statistika"),
             ("/poruke/clanovi", "Poruke · pretinac"), (f"/poruke/clan/{i['filip']}", "Poruke · razgovor"),
             ("/programi", "Programi"), ("/treninzi/vjezbe", "Baza vježbi"), ("/tekstovi", "Tekstovi"),
             ("/kao/zapisi", "Radnje u ime članova")]
    guest = [("/", "Početna"), ("/login", "Prijava"), ("/signup", "Registracija"), ("/forgot", "Zaboravljena lozinka"),
             ("/cjenik", "Cjenik"), ("/privatnost", "Privatnost"), ("/uvjeti-koristenja", "Uvjeti korištenja")]
    # staff acting as the member ("Otvori kao član"): his app under the
    # trainer's strip, the trainer preparing his next training
    acting = [("/karton", "Karton (trener kao član)"), ("/dvoranski", "Dvoranski treninzi (trener kao član)"),
              (f"/dvoranski/trening/{i['prepared']}", "Priprema treninga člana")]
    groups = [("Član · Filip Marić", FILIP, member, []), ("Gost", None, guest, [])]
    if i["online"]:
        groups.append((f"Online · {i['online_name']} (još nije objavljeno)", i["online"], online, []))
    return groups + [
            ("Trener · admin", "trener@qmt.local", admin, []),
            ("Trener u ime člana · Filip", "trener@qmt.local", acting, [f"/kao/{i['filip']}"])]


# ---------- the pages, captured ----------

IMG_CACHE: dict[str, str] = {}
PIXEL = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw=="


MISSING: list[str] = []


def placeholder(name: str) -> bytes:
    """A progress photo the copy names but the local disk lacks: the demo
    member's photos are drawn placeholders (no person) anyway, so drawn
    again, its month from the name (napredak-<id>-<YYYYMM>-…)."""
    from PIL import Image, ImageDraw, ImageFont

    m = re.search(r"-(\d{4})(\d{2})-", name)
    months = ("siječanj veljača ožujak travanj svibanj lipanj srpanj kolovoz rujan listopad studeni "
              "prosinac").split()
    label = f"{months[int(m.group(2)) - 1]} {m.group(1)}" if m else ""
    w, h = 600, 800
    im = Image.new("RGB", (w, h))
    px = ImageDraw.Draw(im)
    hue = (92, 112, 140) if m and int(m.group(2)) % 2 else (140, 104, 92)
    for y in range(h):
        t = y / h
        px.line([(0, y), (w, y)], fill=tuple(int(c * (1 - t) + 30 * t) for c in hue))
    px.ellipse([225, 130, 375, 280], fill=(235, 235, 230))
    px.rounded_rectangle([190, 300, 410, 625], radius=60, fill=(235, 235, 230))
    try:
        big, small = ImageFont.load_default(size=56), ImageFont.load_default(size=24)
    except TypeError:
        big = small = ImageFont.load_default()
    px.text((w // 2, 690), "DEMO", font=big, fill=(255, 255, 255), anchor="mm")
    px.text((w // 2, 745), f"Napredak - {label}", font=small, fill=(255, 255, 255), anchor="mm")
    out = io.BytesIO()
    im.save(out, "JPEG", quality=80)
    return out.getvalue()


IMG_BYTES: dict[str, tuple[str, bytes] | None] = {}


def image(client, url: str) -> tuple[str, bytes] | None:
    """A local image as (content type, bytes), a photo cut to 900 px, JPEG
    72. One the local disk lacks: a landing photo from the live site
    (public), a progress photo drawn again; None for anything else, listed.
    Its own function since 15.12.2026: the folder bundle (mapa.py) writes
    the bytes as files, this file inlines them (data_uri)."""
    if url in IMG_BYTES:
        return IMG_BYTES[url]
    r = client.get(url)
    kind = r.headers.get("content-type", "").split(";")[0]
    body = r.content
    if r.status_code != 200 or not kind.startswith("image/"):
        name = url.rsplit("/", 1)[-1]
        if url.startswith("/slika/"):
            import httpx

            live = httpx.get(LIVE + url, timeout=30, follow_redirects=True)
            kind, body = live.headers.get("content-type", "").split(";")[0], live.content
            ok = live.status_code == 200 and kind.startswith("image/")
        elif url.startswith("/media/napredak-"):
            kind, body, ok = "image/jpeg", placeholder(name), True
        else:
            ok = False
        if not ok:
            if not url.endswith("?n="):   # the payment code's template address, which the page's script fills
                MISSING.append(url)
            IMG_BYTES[url] = None
            return None
    if kind in ("image/jpeg", "image/png", "image/webp") and len(body) > 60_000:
        from PIL import Image

        im = Image.open(io.BytesIO(body))
        im.thumbnail((900, 900))
        out = io.BytesIO()
        if im.mode in ("RGBA", "LA", "P") and kind == "image/png":
            im.save(out, "PNG", optimize=True)
        else:
            im.convert("RGB").save(out, "JPEG", quality=72, optimize=True)
            kind = "image/jpeg"
        body = out.getvalue()
    IMG_BYTES[url] = (kind, body)
    return IMG_BYTES[url]


def data_uri(client, url: str) -> str:
    """A local image as a data: URI (image()'s bytes); a pixel for one that did not load."""
    if url not in IMG_CACHE:
        got = image(client, url)
        IMG_CACHE[url] = PIXEL if got is None else f"data:{got[0]};base64,{base64.b64encode(got[1]).decode()}"
    return IMG_CACHE[url]


HEAD_DROP = re.compile(r'\s*<link rel="(?:icon|manifest|apple-touch-icon)"[^>]*>')
IBAN = re.compile(r"\bHR\d{2}(?:\s?\d){17}\b")
KEYS = re.compile(r"\b(?:re_[A-Za-z0-9]{16,}|sk_(?:live|test)_[A-Za-z0-9]{16,}|whsec_[A-Za-z0-9]{16,})")


def check_page(html: str, where: str) -> None:
    """Stops the build on an account number but the test one, or a key
    (the folder bundle, mapa.py, runs the same on every page)."""
    for found in IBAN.findall(html):
        if re.sub(r"\s", "", found) != TEST_IBAN:
            sys.exit(f"{where}: an account number other than the test one is on the page; nothing written.")
    if KEYS.search(html):
        sys.exit(f"{where}: something shaped like a key is on the page; nothing written.")


def clean(client, html: str, where: str) -> str:
    """A page as the bundle keeps it: its images inline, no icon or
    manifest, document links dead (a PDF is not an image to inline);
    stopped on an account number but the test one, or a key."""
    check_page(html, where)
    html = HEAD_DROP.sub("", html)
    html = re.sub(r'\ssrcset="[^"]*"', "", html)
    html = re.sub(r'(src|poster)="(/(?:static|media|slika|uplata)/[^"]+)"',
                  lambda m: f'{m.group(1)}="{data_uri(client, m.group(2))}"', html)
    html = re.sub(r"url\((['\"]?)(/(?:static|media|slika)/[^'\")]+)\1\)",
                  lambda m: f"url({m.group(1)}{data_uri(client, m.group(2))}{m.group(1)})", html)
    html = re.sub(r'href="/media/[^"]+"', 'href="#" data-dokument', html)
    return html


BLOCK = re.compile(r"<(style|script)\b([^>]*)>(.*?)</\1>", re.S)


def rendered(chosen=None) -> list[dict]:
    """The pages of pages(), or of `chosen`, a function of the ids as
    pages() is (izbor.py's shorter list for the trainer, 7.12.2026), as
    the app renders them: [{name, client, pages: [{path, title, html}]}],
    each group's client logged in as its account (its images are fetched
    with it). capture() keeps them for the one file; the folder bundle
    (mapa.py, 15.12.2026) writes them as files."""
    from fastapi.testclient import TestClient

    from qmt.web.app import app

    freshen()
    i = ids()
    prepare(i)
    if i["online"]:                       # the online member's first programme and its first day
        c = TestClient(app, base_url="http://testserver")
        c.post("/login", data={"email": i["online"], "password": PASSWORD})
        prog = re.search(r'href="/treninzi/(\d+)"', c.get("/treninzi").text)
        day = prog and re.search(rf'href="/treninzi/{prog.group(1)}/dan/(\d+)"', c.get(f"/treninzi/{prog.group(1)}").text)
        if prog and day:
            i["prog"], i["day"] = int(prog.group(1)), int(day.group(1))
    groups, skipped = [], []
    for group, account, wanted, setup in (chosen or pages)(i):
        client = TestClient(app, base_url="http://testserver")
        if account:
            r = client.post("/login", data={"email": account, "password": PASSWORD if account != "trener@qmt.local"
                                            else "trener123"}, follow_redirects=False)
            if r.status_code not in (302, 303):
                sys.exit(f"login as {account} failed ({r.status_code})")
        for path in setup:
            r = client.post(path, data={"natrag": "/karton"}, follow_redirects=False)
            if r.status_code not in (302, 303):
                sys.exit(f"{group}: POST {path} failed ({r.status_code})")
        shown = []
        for path, title in wanted:
            r = client.get(path)
            if r.status_code != 200 or "text/html" not in r.headers.get("content-type", "") \
                    or r.url.path != path.split("?")[0]:
                skipped.append(f"{group}: {path} ({r.status_code}, {r.url})")
                continue
            shown.append({"path": path, "title": title, "html": r.text})
        groups.append({"name": group, "client": client, "pages": shown})
    for line in skipped:
        print("not in the bundle:", line)
    return groups


def capture(chosen=None) -> dict:
    """The pages of rendered(), each cleaned (its images inline), their
    shared <style> and <script> blocks stored once."""
    blocks: list[str] = []
    index: dict[str, int] = {}

    def keep(m: re.Match) -> str:
        whole = m.group(0)
        if len(whole) < 400:
            return whole
        key = hashlib.sha1(whole.encode()).hexdigest()
        if key not in index:
            index[key] = len(blocks)
            blocks.append(whole)
        return f"<!--qmtB:{index[key]}-->"

    groups = []
    for group in rendered(chosen):
        groups.append({"name": group["name"], "pages": [
            {"path": page["path"], "title": page["title"],
             "html": BLOCK.sub(keep, clean(group["client"], page["html"], f"{group['name']} {page['path']}"))}
            for page in group["pages"]]})
    for url in MISSING:
        print("an image that did not load:", url)
    return {"version": VERSION, "groups": groups, "blocks": blocks}


# ---------- the template ----------

DOCS = {
    "--bg": "pozadina stranice",
    "--surface": "pozadina kartica, izbornika, polja za unos",
    "--surface-2": "uvučena siva: oznake (chips), retci, pozadina sporednih gumba",
    "--line": "tanke linije i rubovi (razdjelnici, rub polja)",
    "--text": "glavni tekst",
    "--muted": "sporedni tekst: napomene, datumi, opisi",
    "--accent": "crvena kao TEKST: poveznice, istaknute riječi",
    "--accent-fill": "crvena ISPUNA glavnog gumba (pod bijelim tekstom)",
    "--accent-fill-hover": "ta ispuna pod mišem",
    "--accent-strong": "jača crvena (tekst pod mišem, status 'istekao')",
    "--accent-tint-ink": "crveni tekst na blagoj crvenoj podlozi",
    "--accent-ink": "tekst NA crvenom gumbu",
    "--accent-dim": "blaga crvena podloga (tihi gumbi, odabrano)",
    "--good": "zelena kao tekst: 'imaš to', uspjeh, popunjeno",
    "--good-ink": "tekst NA zelenom gumbu",
    "--good-fill": "zelena ispuna gumba",
    "--good-strong": "jača zelena (status 'aktivan')",
    "--warn": "zlatna: izostanak, oprez ('Nisam bio/la', bolovi)",
    "--warn-soft": "njezina blaga podloga",
    "--st-active": "status člana: članarina traje",
    "--st-grace": "status člana: tjedan za uplatu",
    "--st-lapsed": "status člana: članarina istekla",
    "--st-none": "status člana: nikad nije imao članarinu",
    "--admin": "boja trenera (indigo) kao tekst",
    "--admin-soft": "njezina blaga podloga (gumbi za ulaz u račun člana)",
    "--admin-fill": "indigo ispuna",
    "--admin-ink": "tekst na indigo ispuni",
    "--shadow": "meka sjena (kartice, izbornici)",
    "--shadow-btn": "sjaj ispod glavnog crvenog gumba",
    "--card-bg": "KARTICA: pozadina",
    "--card-radius": "KARTICA: zaobljenost kutova",
    "--card-line": "KARTICA: boja ruba",
    "--card-edge-w": "KARTICA: debljina ruba",
    "--card-edge-top-w": "KARTICA: debljina gornjeg ruba (može biti deblji)",
    "--card-edge-style": "KARTICA: solid, dashed ili double",
    "--card-ring": "KARTICA: tvrda sjena u boji ruba, npr. '4px 4px 0'; '0 0 0' = bez",
    "--card-soft": "KARTICA: meka sjena; var(--shadow) ili '0 0 #0000' = bez",
    # the designer's own (7.12.2026), in her words
    "--title-soft": "sivi naslovi u cijeloj aplikaciji",
    "--alert-ink": "tekst greške i stanja 'istekla', 'popunjeno' (uz tamnocrvenu oznaku, vidi dio 4)",
    "--accent-dim-hover": "ta podloga pod mišem (malo jača, nikad puna crvena)",
    "--good-deep": "tamnozelena ISPUNA u kalendarima (Raspored: članarina aktivna; Karton: trening upisan), "
                   "pod bijelim brojem",
    "--bar-bg": "GORNJA TRAKA: pozadina",
    "--bar-menu-bg": "GORNJA TRAKA: izbornik koji se otvori na mobitelu",
    "--card-text": "glavni tekst u kartici",
    "--card-title-soft": "sivi naslov u kartici",
    "--card-muted": "sporedni tekst u kartici",
    "--card-ground": "najdublja podloga u kartici",
    "--card-surface": "polja za unos i sporedni gumbi u kartici",
    "--card-surface-2": "oznake (chips) i retci u kartici",
    "--card-divider": "tanke linije u kartici, rub polja",
    "--card-accent": "crvena kao tekst u kartici",
    "--card-accent-strong": "jača crvena u kartici",
    "--card-accent-tint-ink": "crveni tekst na blagoj crvenoj podlozi u kartici",
    "--card-alert-ink": "greška, 'istekla', 'popunjeno' u kartici",
    "--card-accent-dim": "blaga crvena podloga u kartici",
    "--card-accent-dim-hover": "ta podloga pod mišem",
    "--card-good": "zelena kao tekst u kartici",
    "--card-good-strong": "jača zelena u kartici",
    "--card-warn": "zlatna u kartici",
    "--card-warn-soft": "njezina blaga podloga",
    "--card-admin": "indigo kao tekst u kartici",
    "--card-admin-soft": "njegova blaga podloga",
    # her second round's three (7.12.2026), in her words
    "--good-fill-hover": "zelena ispuna gumba pod mišem (pod tekstom --good-ink)",
    "--good-deep-ink": "broj dana na tamnozelenoj ispuni u kalendarima",
    "--card-scheme": "KARTICA: light ili dark, prema boji kartice (polja za unos, klizači i kalendar polja u kartici)",
}
TYPE_DOCS = {
    "--font-display": "font naslova (uvijek VELIKIM slovima)",
    "--font-body": "font svega ostalog",
    "--text-size": "osnovna veličina teksta; sve veličine slova u aplikaciji rastu s njom",
    "--r-xl": "zaobljenost velikih kartica s fotografijom",
    "--r-lg": "zaobljenost kartica aplikacije",
    "--r-md": "zaobljenost gumba i polja",
}


def lines(pairs: list[tuple[str, str]], docs: dict) -> str:
    """A block's tokens one to a line, each said in Croatian (the
    template's sections 1-3, and izbor.py's colour schemes, 7.12.2026)."""
    width = max(len(f"  {k}: {v};") for k, v in pairs) + 2
    return "\n".join(f"  {k}: {v};".ljust(width) + (f"/* {docs[k]} */" if k in docs else "")
                     for k, v in pairs)


NOTES = ("/* ===== 5. BILJEŠKE =====\n"
         + "   Što CSS-om ne ide (raspored, novi elementi, drugačiji tekst): opiši po\n"
         + "   stranici, slobodno sa slikama u zasebnim datotekama.\n\n"
         + "   Kontrast, namjerne iznimke (par boja, omjer, zašto; vidi CLAUDE.md, pravilo 4):\n\n"
         + "   Općenito:\n\n"
         + "".join(f"   {g}:\n\n" for g in ("Početna", "Raspored", "Karton", "Dvoranski treninzi",
                                            "Moja članarina i uplata", "Cjenik", "Poruke", "Profil",
                                            "Upitnik i vodič", "Online treninzi", "Trener (admin)"))
         + "*/\n")


def template(header: str | None = None, notes: str | None = None) -> str:
    """qmt-predlozak.css: base.html's token blocks as they are, said in
    Croatian, then the component rules: since 7.12.2026 the app's design
    layer, templates/_dizajn.css, as it is (her rules of the round before,
    so the next round starts from them; empty rules for the main
    components until then), then the notes. `header` and `notes` replace
    the header (predlozak_glava.css, its {VERSION} filled) and section 5
    (NOTES): the folder bundle's own (mapa.py, 15.12.2026)."""
    base = (ROOT / "src/qmt/web/templates/base.html").read_text()

    def block(head: str) -> list[tuple[str, str]]:
        start = base.index(head + " {")
        body = base[start + len(head) + 2: base.index("\n    }", start)]
        body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
        return re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", body)

    light, dark = block(':root, [data-theme="light"]'), block('[data-theme="dark"]')
    both = [p for p in block(':root, [data-theme="light"], [data-theme="dark"]')
            if p[0] in TYPE_DOCS]
    layer = (ROOT / "src/qmt/web/templates/_dizajn.css").read_text()
    if header is None:
        header = (HERE / "predlozak_glava.css").read_text().replace("{VERSION}", VERSION)
    return (header
            + "\n/* ===== 1. BOJE I OBLICI — SVIJETLA TEMA ===== */\n"
            + ':root, [data-theme="light"] {\n' + lines(light, DOCS) + "\n}\n"
            + "\n/* ===== 2. BOJE I OBLICI — TAMNA TEMA (svaki token iz 1. i ovdje) ===== */\n"
            + '[data-theme="dark"] {\n' + lines(dark, DOCS) + "\n}\n"
            + "\n/* ===== 3. FONTOVI I ZAOBLJENJA (obje teme) =====\n"
            + "   Novi font: dodaj njegov @import NA SAM VRH ove datoteke (Google Fonts),\n"
            + "   pa ga upiši ovdje. */\n"
            + ':root, [data-theme="light"], [data-theme="dark"] {\n' + lines(both, TYPE_DOCS) + "\n}\n"
            + "\n/* ===== 4. KOMPONENTE =====\n"
            + "   Pravila komponenti kako su danas u aplikaciji (sloj dizajna iz prošlih\n"
            + "   krugova, _dizajn.css, zadnji stil na svakoj stranici). Mijenjaj, dodaj ili makni\n"
            + "   pravilo. Boje uvijek kao var(--token); nova boja = novi token u 1. I u 2.\n"
            + "   Možeš dodati pravilo za bilo koji selektor koji vidiš u pregledu (desni\n"
            + "   klik → Inspect). */\n\n"
            + layer + "\n"
            + "\n" + (NOTES if notes is None else notes))


# ---------- the bundle ----------

def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="The designer's bundle → data/dizajn/")
    ap.add_argument("--baza", choices=DATABASES, default="qmt_dizajn",
                    help="qmt_dizajn: kopija.sh's copy of production (default); qmt: the dev seed")
    os.environ["DATABASE_URL"] = f"postgresql+psycopg:///{ap.parse_args().baza}"
    guard()
    data = capture()
    css = template()
    if "</script" in css.lower():
        sys.exit("the template may not hold </script>")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("</", "<\\/").replace("<!--", "\\u003c!--")
    shell = (HERE / "shell.html").read_text()
    count = sum(len(g["pages"]) for g in data["groups"])
    html = (shell.replace("{{VERSION}}", VERSION).replace("{{COUNT}}", str(count))
            .replace("{{PREDLOZAK}}", css).replace("{{DATA}}", payload))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "qmt-dizajn.html").write_text(html)
    (OUT / "qmt-predlozak.css").write_text(css)
    # the brief for her Claude session (6.12.2026, the owner: "Shuold we also
    # create an md file for the designer's claude session?"), as it is, under
    # the name Claude Code loads by itself (7.12.2026: "Give me a CLAUDE.md
    # file as well so she can just paste the three files in her folder")
    (OUT / "CLAUDE.md").write_text((HERE / "UPUTE-ZA-CLAUDE.md").read_text())
    print(f"{count} pages, {len(data['blocks'])} shared blocks, "
          f"{(OUT / 'qmt-dizajn.html').stat().st_size / 1e6:.1f} MB → {OUT}")


if __name__ == "__main__":
    main()
