"""The designer's bundle (6.12.2026). The owner: "I employed a graphical
designer to help me design the app a little better. Can we create an
interactive HTML which I can send her which she can then edit with her
claude session? The html should include every page we have in the app for
example for Filip Maric … You can also give me a template which will be
easier for us to implement back into our app."

    python scripts/dizajn/build.py          # writes data/dizajn/

Three files, all for her (the third, UPUTE-ZA-CLAUDE.md, the brief her
Claude session reads first, copied as it is from this folder):

- qmt-dizajn.html: every page of the app as it renders today, from the
  LOCAL dev database (the guest's, Filip Marić's, the demo member with a
  bit of everything, the online side's through ivan, the trainer's admin),
  one at a time in a frame, with a page list, a theme switch, a width
  switch (360 / 390 / 768 / 1280) and the template applied live. Links
  between the pages work, nothing is sent (fetch, forms and the service
  worker are stubbed). The pages' shared <style> and <script> blocks are
  stored once (DATA.blocks) and put back when a page is shown.
- qmt-predlozak.css: the template she fills: base.html's token blocks as
  they are today (each token a line, said in Croatian what it colours),
  the fonts and the radii, empty rules for the main components (the app's
  own selectors), and a block for notes on what CSS cannot say. The same
  text is the editable block at the top of the html; what she sends back
  is that block, which goes 1:1 into base.html's theme blocks and the
  component rules.

Local only: it refuses any database but the dev one (seed_demo's guard),
and blanks the live keys before importing the app (the dev .env holds a
live Resend key and production's bucket, as tests/conftest.py does). It
writes to the dev database: Filip's password (lozinka123, a dev value) and,
once, three chat messages of his, so the chat has something to show. Every
page is checked for an account number other than the test one
(HR1210010051863000160) and for a key's shape; one found stops the build.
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
OUT = ROOT / "data" / "dizajn"
HERE = Path(__file__).resolve().parent

FILIP = "filip.maric.demo@example.com"
TEST_IBAN = "HR1210010051863000160"
PASSWORD = "lozinka123"          # the dev database's demo value (seed_demo's)
VERSION = "6.12.2026"


def guard() -> None:
    from qmt import config
    from seed_demo import reset_refused

    refused = reset_refused(config.DATABASE_URL, config.IS_PROD, None)
    if refused:
        sys.exit(refused)


def ids() -> dict:
    """The ids the page list needs, from the dev database: Filip's account,
    his gym trainings by state, an exercise of his maxes, his next termin;
    ivan's online programme and day; a gym template."""
    from sqlalchemy import text

    from qmt import config, db

    with db.session_scope() as s:
        q = lambda sql, **kw: s.execute(text(sql), kw).all()           # noqa: E731
        filip = q("select id from users where email = :e", e=FILIP)
        if not filip:
            sys.exit(f"{FILIP} is not in the dev database: run the demo member's script with LOCAL=1 first.")
        filip = filip[0][0]
        ivan = q("select id from users where email = 'ivan@qmt.local'")[0][0]
        gym = q("select id, session_id, held_on, finished_at from gym_trainings where user_id = :u order by held_on, id",
                u=filip)
        today = config.today()
        done = next(r[0] for r in gym if r[3] is not None and r[1] is not None)
        open_ = next((r[0] for r in gym if r[3] is None and r[2] <= today), done)
        prepared = next((r[0] for r in gym if r[3] is None and r[2] > today and r[1] is not None), open_)
        upcoming = next((r[1] for r in gym if r[2] > today and r[1] is not None), None)
        prog = q("select program_id, day_id from workout_logs where user_id = :u order by id desc limit 1", u=ivan)
        template = q("select id from gym_templates order by id limit 1")[0][0]
    maxes = db.estimated_maxes(filip)
    return {"filip": filip, "ivan": ivan, "done": done, "open": open_, "prepared": prepared, "upcoming": upcoming,
            "ex": maxes[0].exercise_id if maxes else None,
            "prog": prog[0][0] if prog else None, "day": prog[0][1] if prog else None, "template": template}


def prepare(i: dict) -> None:
    """Filip's dev password, and three chat messages of his once (straight
    into the table: the app's own send would push to devices)."""
    from sqlalchemy import text

    from qmt import auth, config, db

    with db.session_scope() as s:
        s.execute(text("update users set password_hash = :h where id = :u"),
                  {"h": auth.hash_password(PASSWORD), "u": i["filip"]})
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


def pages(i: dict) -> list[tuple[str, str | None, list[tuple[str, str]], list[str]]]:
    """(group, account or None for the guest, [(address, title), …], the
    POSTs made after the login) in the order the list shows them."""
    member = [("/", "Početna"), ("/raspored", "Raspored"), ("/karton", "Karton"),
              *([(f"/karton?vjezba={i['ex']}", "Karton · povijest vježbe")] if i["ex"] else []),
              ("/dvoranski", "Dvoranski treninzi"),
              (f"/dvoranski/trening/{i['done']}", "Trening u dvorani · odrađen"),
              (f"/dvoranski/trening/{i['open']}", "Trening u dvorani · u tijeku"),
              (f"/dvoranski/trening/{i['prepared']}", "Trening u dvorani · pripremio trener"),
              ("/moja-clanarina", "Moja članarina"), ("/uplata/grupni", "Uplata na račun"),
              ("/cjenik", "Cjenik"), ("/prehrana", "Prehrana"), ("/poruke", "Poruke"), ("/profil", "Profil"),
              ("/upitnik", "Upitnik"), ("/vodic", "Vodič kroz trening")]
    # (a finished training's osvrt is on its page: /osvrt leads there)
    online = [("/treninzi", "Online treninzi")]
    if i["prog"]:
        online += [(f"/treninzi/{i['prog']}", "Program"), (f"/treninzi/{i['prog']}/dan/{i['day']}", "Dan programa"),
                   (f"/treninzi/{i['prog']}/dan/{i['day']}/vjezba/1", "Izvođenje · vježba")]
    admin = [("/admin", "Termini"), *([(f"/admin/session/{i['upcoming']}", "Termin")] if i["upcoming"] else []),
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
    return [("Član · Filip Marić", FILIP, member, []), ("Gost", None, guest, []),
            ("Online · Ivan (još nije objavljeno)", "ivan@qmt.local", online,
             [f"/treninzi/{i['prog']}/dan/{i['day']}/kreni"] if i["prog"] else []),
            ("Trener · admin", "trener@qmt.local", admin, []),
            ("Trener u ime člana · Filip", "trener@qmt.local", acting, [f"/kao/{i['filip']}"])]


# ---------- the pages, captured ----------

IMG_CACHE: dict[str, str] = {}
PIXEL = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw=="


def data_uri(client, url: str) -> str:
    """A local image as a data: URI (a photo cut to 900 px, JPEG 72); a
    pixel for what does not load."""
    if url in IMG_CACHE:
        return IMG_CACHE[url]
    r = client.get(url)
    kind = r.headers.get("content-type", "").split(";")[0]
    if r.status_code != 200 or not kind.startswith("image/"):
        IMG_CACHE[url] = PIXEL
        return PIXEL
    body = r.content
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
    IMG_CACHE[url] = f"data:{kind};base64,{base64.b64encode(body).decode()}"
    return IMG_CACHE[url]


HEAD_DROP = re.compile(r'\s*<link rel="(?:icon|manifest|apple-touch-icon)"[^>]*>')
IBAN = re.compile(r"\bHR\d{2}(?:\s?\d){17}\b")
KEYS = re.compile(r"\b(?:re_[A-Za-z0-9]{16,}|sk_(?:live|test)_[A-Za-z0-9]{16,}|whsec_[A-Za-z0-9]{16,})")


def clean(client, html: str, where: str) -> str:
    """A page as the bundle keeps it: its images inline, no icon or
    manifest, document links dead (a PDF is not an image to inline);
    stopped on an account number but the test one, or a key."""
    for found in IBAN.findall(html):
        if re.sub(r"\s", "", found) != TEST_IBAN:
            sys.exit(f"{where}: an account number other than the test one is on the page; nothing written.")
    if KEYS.search(html):
        sys.exit(f"{where}: something shaped like a key is on the page; nothing written.")
    html = HEAD_DROP.sub("", html)
    html = re.sub(r'\ssrcset="[^"]*"', "", html)
    html = re.sub(r'(src|poster)="(/(?:static|media|slika|uplata)/[^"]+)"',
                  lambda m: f'{m.group(1)}="{data_uri(client, m.group(2))}"', html)
    html = re.sub(r"url\((['\"]?)(/(?:static|media|slika)/[^'\")]+)\1\)",
                  lambda m: f"url({m.group(1)}{data_uri(client, m.group(2))}{m.group(1)})", html)
    html = re.sub(r'href="/media/[^"]+"', 'href="#" data-dokument', html)
    return html


BLOCK = re.compile(r"<(style|script)\b([^>]*)>(.*?)</\1>", re.S)


def capture() -> dict:
    from fastapi.testclient import TestClient

    from qmt.web.app import app

    i = ids()
    prepare(i)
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

    groups, skipped = [], []
    for group, account, wanted, setup in pages(i):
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
            html = BLOCK.sub(keep, clean(client, r.text, f"{group} {path}"))
            shown.append({"path": path, "title": title, "html": html})
        groups.append({"name": group, "pages": shown})
    for line in skipped:
        print("not in the bundle:", line)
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
}
TYPE_DOCS = {
    "--font-display": "font naslova (uvijek VELIKIM slovima)",
    "--font-body": "font svega ostalog",
    "--r-xl": "zaobljenost velikih kartica s fotografijom",
    "--r-lg": "zaobljenost kartica aplikacije",
    "--r-md": "zaobljenost gumba i polja",
}
COMPONENTS = (
    ("Gornja traka (plutajuća pilula, tamna u obje teme)", ".topbar"),
    ("Kartice izbornika u traci; .on je otvorena stranica", ".nav > a, .nav .navbtn"),
    ("Krug s inicijalima (desno u traci); boja = status člana", ".avatar"),
    ("Naslov stranice", "h1"),
    ("Naslov odjeljka ili kartice", "h2"),
    ("Manji naslov", "h3"),
    ("Sporedni tekst ispod naslova i u karticama", ".hint"),
    ("Kartica (oblik je u --card-* gore; ovdje unutarnji razmak i sl.)", ".card"),
    ("Glavni gumb (jedan po ekranu)", "button, .btn"),
    ("Glavni gumb unutar kartice, manji, bez sjaja", ".btn-sm"),
    ("Sporedni gumb uz glavni", ".btn-ghost"),
    ("Tihi crvenkasti gumb u retku tablice", ".btn-quiet"),
    ("Sivi gumb-pilula u retku: Uredi, Otvori, Ispuni osvrt", ".act"),
    ("Najtiši gumb u retku: Obriši, Poništi", ".act.act-quiet"),
    ("Poveznica unutar rečenice", ".tlink"),
    ("Polja za unos", "input, select, textarea"),
    ("Oznaka iznad polja", "label"),
    ("Mala oznaka (npr. stanje na kartici)", ".chip"),
    ("Poruka o grešci; .ok je poruka o uspjehu", ".alert"),
    ("Prozor za potvrdu (npr. 'Obrisati unos?')", ".fb-modal"),
)


def template() -> str:
    """qmt-predlozak.css: base.html's token blocks as they are, said in
    Croatian, then the component rules (empty), then the notes."""
    base = (ROOT / "src/qmt/web/templates/base.html").read_text()

    def block(head: str) -> list[tuple[str, str]]:
        start = base.index(head + " {")
        body = base[start + len(head) + 2: base.index("\n    }", start)]
        body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
        return re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", body)

    def lines(pairs: list[tuple[str, str]], docs: dict) -> str:
        width = max(len(f"  {k}: {v};") for k, v in pairs) + 2
        return "\n".join(f"  {k}: {v};".ljust(width) + (f"/* {docs[k]} */" if k in docs else "")
                         for k, v in pairs)

    light, dark = block(':root, [data-theme="light"]'), block('[data-theme="dark"]')
    both = [p for p in block(':root, [data-theme="light"], [data-theme="dark"]')
            if p[0] in TYPE_DOCS]
    comps = "\n\n".join(f"/* {what} */\n{sel} {{\n}}" for what, sel in COMPONENTS)
    shell = (HERE / "predlozak_glava.css").read_text()
    return (shell.replace("{VERSION}", VERSION)
            + "\n/* ===== 1. BOJE I OBLICI — SVIJETLA TEMA ===== */\n"
            + ':root, [data-theme="light"] {\n' + lines(light, DOCS) + "\n}\n"
            + "\n/* ===== 2. BOJE I OBLICI — TAMNA TEMA (svaki token iz 1. i ovdje) ===== */\n"
            + '[data-theme="dark"] {\n' + lines(dark, DOCS) + "\n}\n"
            + "\n/* ===== 3. FONTOVI I ZAOBLJENJA (obje teme) =====\n"
            + "   Novi font: dodaj njegov @import NA SAM VRH ove datoteke (Google Fonts),\n"
            + "   pa ga upiši ovdje. */\n"
            + ':root, [data-theme="light"], [data-theme="dark"] {\n' + lines(both, TYPE_DOCS) + "\n}\n"
            + "\n/* ===== 4. KOMPONENTE =====\n"
            + "   Prazna pravila: upiši samo ono što mijenjaš. Boje uvijek kao var(--token);\n"
            + "   nova boja = novi token u 1. I u 2. Možeš dodati pravilo za bilo koji\n"
            + "   selektor koji vidiš u pregledu (desni klik → Inspect). */\n\n"
            + comps + "\n"
            + "\n/* ===== 5. BILJEŠKE =====\n"
            + "   Što CSS-om ne ide (raspored, novi elementi, drugačiji tekst): opiši po\n"
            + "   stranici, slobodno sa slikama u zasebnim datotekama.\n\n"
            + "   Općenito:\n\n"
            + "".join(f"   {g}:\n\n" for g in ("Početna", "Raspored", "Karton", "Dvoranski treninzi",
                                               "Moja članarina i uplata", "Cjenik", "Poruke", "Profil",
                                               "Upitnik i vodič", "Online treninzi", "Trener (admin)"))
            + "*/\n")


# ---------- the bundle ----------

def main() -> None:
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
    # create an md file for the designer's claude session?"): as it is
    (OUT / "UPUTE-ZA-CLAUDE.md").write_text((HERE / "UPUTE-ZA-CLAUDE.md").read_text())
    print(f"{count} pages, {len(data['blocks'])} shared blocks, "
          f"{(OUT / 'qmt-dizajn.html').stat().st_size / 1e6:.1f} MB → {OUT}")


if __name__ == "__main__":
    main()
