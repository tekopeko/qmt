"""The trainer's colour choice (7.12.2026). The owner: "Lets also create an
interactive html file from the new defualt after we deploy everything today
to give to Amir who will then choose different color styles. We can use the
one we implemented this morning, the current version, the default we had
yesterday and then a new option where he can choose the 3 colors which are
main for us." And: "we only choose a type of red, green and yellow and we
use grey and black. … Do we have a nice systematic way of storing color
schemes?"

    python scripts/dizajn/izbor.py                    # → data/dizajn/za-amira-boje/qmt-boje.html
    python scripts/dizajn/izbor.py --decode '<kod>'   # a code he sent back → the scheme as a file

The schemes are files, sheme/<key>.css, in the designer's template format:
its sections 1 and 2, every colour token of base.html's two theme blocks
(the same names, the same order, each said in Croatian as build.py's
template says it), under a header naming the scheme and where it comes
from. bijela.css is the app as it is (tests/test_sheme.py holds it equal to
base.html), plava.css her first round, jucer.css the colours before her on
today's token names (its header says how each was mapped). A scheme is
colours only: the card's shape (SHAPE) and the template's section 3 (the
fonts, the text's size, the radii) are not in it. A chosen scheme goes into
the app value by value over the same tokens of base.html's two blocks
(docs/shell.md).

qmt-boje.html is one file that asks nothing of any server: a few pages of
the app (build.py's capture, from the local qmt_dizajn by default:
production's content with demo people only), each once; the schemes; the
fonts embedded (base.html's Barlow and Barlow Condensed, the latin and
latin-ext files, fetched once from Google Fonts into a cache, --fontovi);
and the shell, izbor_shell.html (the scheme, the theme, the page, the
width; "Vlastite boje", three colours from which izbor_boje.js derives the
red, green and gold families on a base scheme; "Kopiraj izbor", a line he
sends back with a code). The trainer's pages are a trainer's (OWNER_EMAIL
blanked: he is staff, not the owner).

The derivation exists once, in izbor_boje.js: the shell inlines it and
--decode runs it in Playwright's Chromium (a dev dependency the browser
tests already use), so the tokens a code decodes to are the page's own.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHEME = HERE / "sheme"
OUT = ROOT / "data" / "dizajn" / "za-amira-boje"
VERSION = "7.12.2026"
ORDER = ("bijela", "plava", "jucer")          # the chips' order; a new file comes after them
# the card's shape: in base.html's colour blocks, never in a scheme
SHAPE = ("--card-radius", "--card-edge-w", "--card-edge-top-w", "--card-edge-style", "--card-ring", "--card-soft")
LIGHT, DARK = ':root, [data-theme="light"]', '[data-theme="dark"]'
NAME = re.compile(r"QMT — SHEMA BOJA: (.+)")


def _build():
    """build.py, under a name of its own (a package called build may be installed)."""
    if "qmt_dizajn_build" not in sys.modules:
        spec = importlib.util.spec_from_file_location("qmt_dizajn_build", HERE / "build.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["qmt_dizajn_build"] = mod
        spec.loader.exec_module(mod)
    return sys.modules["qmt_dizajn_build"]


# ---------- the schemes ----------

def parse_scheme(text: str) -> dict:
    """A scheme file: its name and each theme's (token, value) pairs."""
    name = NAME.search(text).group(1).strip()
    body = re.sub(r"/\*.*?\*/", "", text, flags=re.S)

    def block(selector: str) -> list[tuple[str, str]]:
        start = body.index(selector + " {") + len(selector) + 2
        return [(k, v.strip()) for k, v in re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", body[start:body.index("}", start)])]

    return {"name": name, "light": block(LIGHT), "dark": block(DARK)}


def load_schemes() -> list[dict]:
    """sheme/*.css, ORDER's first: [{key, name, short, light, dark}]."""
    files = sorted(SHEME.glob("*.css"), key=lambda p: (ORDER.index(p.stem) if p.stem in ORDER else len(ORDER), p.stem))
    out = []
    for path in files:
        s = parse_scheme(path.read_text(encoding="utf-8"))
        out.append({"key": path.stem, "short": s["name"].split(" (")[0], **s})
    return out


def scheme_text(name: str, notes: list[str], light: list[tuple[str, str]], dark: list[tuple[str, str]]) -> str:
    """A scheme as a file: the header (its name, then `notes`), then the
    template's sections 1 and 2 as build.py writes them."""
    b, rule = _build(), "=" * 74
    head = [f"/* {rule}", f"   QMT — SHEMA BOJA: {name}", f"   {rule}"]
    head += [f"   {line}" if line else "" for line in notes] + [f"   {rule} */"]
    return ("\n".join(head) + "\n\n/* ===== 1. BOJE — SVIJETLA TEMA ===== */\n"
            + f"{LIGHT} {{\n" + b.lines(light, b.DOCS) + "\n}\n"
            + "\n/* ===== 2. BOJE — TAMNA TEMA ===== */\n"
            + f"{DARK} {{\n" + b.lines(dark, b.DOCS) + "\n}\n")


def for_js(s: dict) -> dict:
    """A scheme as the shell and izbor_boje.js read it: names without the dashes."""
    return {"key": s["key"], "name": s["name"], "short": s["short"],
            "light": [[k[2:], v] for k, v in s["light"]], "dark": [[k[2:], v] for k, v in s["dark"]]}


# ---------- the code he sends back ----------

def encode(choice: dict) -> str:
    """The code line: base64url of the JSON, no padding (izbor_shell.html's code())."""
    raw = json.dumps(choice, separators=(",", ":"), ensure_ascii=True).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def read_code(text: str) -> dict:
    """The choice in a pasted line: the code alone, or the whole message
    ("QMT boje: …" and "Kod: …")."""
    for word in reversed(re.findall(r"[A-Za-z0-9_-]{12,}", text)):
        try:
            choice = json.loads(base64.urlsafe_b64decode(word + "=" * (-len(word) % 4)))
        except ValueError:
            continue
        if isinstance(choice, dict) and "v" in choice and ("s" in choice or ("b" in choice and "c" in choice)):
            return choice
    sys.exit("No code of the trainer's page in that text (the line under \"QMT boje: …\").")


def derive(scheme: dict, picks: list[str]) -> dict:
    """izbor_boje.js's derive(), run in Chromium: {light, dark, warn, picks}."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            page.add_script_tag(content=(HERE / "izbor_boje.js").read_text(encoding="utf-8"))
            return page.evaluate("([s, c]) => QMTBoje.derive(s, c)", [for_js(scheme), picks])
        finally:
            browser.close()


def decode(text: str) -> str:
    """The scheme a code names, as a file: a named one as its file is; own
    colours derived on their base (the same derivation the page ran)."""
    choice = read_code(text)
    schemes = {s["key"]: s for s in load_schemes()}
    key = choice.get("s") or choice.get("b")
    if key not in schemes:
        sys.exit(f"The code names a scheme this checkout does not have: {key!r} (sheme/).")
    if choice.get("s"):
        return (SHEME / f"{key}.css").read_text(encoding="utf-8")
    base = schemes[key]
    d = derive(base, list(choice["c"]))
    red, green, gold = (c.upper() for c in d["picks"])
    weak = [w for w in ("red", "green", "gold") if d["warn"][w]]
    notes = [f"Own colours on the base {base['name']} (sheme/{key}.css): red {red}, green {green},",
             f"gold {gold}; the trainer's page of {choice['v']} (izbor_boje.js derived the red,",
             "green and gold families; every other token is the base's).",
             f"Code: {encode(choice)}"]
    if weak:
        notes.append(f"The page warned in the {' and '.join(weak)} field (\"slabo čitljivo\"): words on that")
        notes.append("colour's button or its tint are under 4.5:1 there.")
    name = f"Vlastite boje na podlozi {base['short']} — crvena {red}, zelena {green}, žuta {gold}"
    return scheme_text(name, notes, [(f"--{k}", v) for k, v in d["light"]], [(f"--{k}", v) for k, v in d["dark"]])


# ---------- the fonts ----------

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
SUBSETS = ("latin", "latin-ext")          # č ć đ š ž are latin-ext's


def fonts_css(cache: Path) -> str:
    """base.html's fonts as @font-face rules with the woff2 inline: its
    Google Fonts address (the same families and weights), the latin and
    latin-ext files only, each fetched once into `cache`."""
    import httpx

    base = (ROOT / "src/qmt/web/templates/base.html").read_text(encoding="utf-8")
    url = re.search(r'<link rel="stylesheet" href="(https://fonts\.googleapis\.com/css2\?[^"]+)">', base).group(1)
    cache.mkdir(parents=True, exist_ok=True)
    sheet = cache / f"fonts-{hashlib.sha1(url.encode()).hexdigest()[:12]}.css"
    if not sheet.exists():
        r = httpx.get(url.replace("&amp;", "&"), headers={"User-Agent": UA}, timeout=30)
        r.raise_for_status()
        sheet.write_text(r.text, encoding="utf-8")
    rules = []
    for subset, rule in re.findall(r"/\*\s*([a-z-]+)\s*\*/\s*(@font-face\s*\{[^}]*\})", sheet.read_text(encoding="utf-8")):
        if subset not in SUBSETS:
            continue
        src = re.search(r"url\((https://fonts\.gstatic\.com/[^)]+\.woff2)\)", rule).group(1)
        file = cache / src.rsplit("/", 1)[-1]
        if not file.exists():
            r = httpx.get(src, headers={"User-Agent": UA}, timeout=30)
            r.raise_for_status()
            file.write_bytes(r.content)
        inline = "data:font/woff2;base64," + base64.b64encode(file.read_bytes()).decode()
        rules.append(re.sub(r"\s+", " ", rule.replace(src, inline)))
    weights = sum(len(w.split(";")) for w in re.findall(r"wght@([0-9;]+)", url))
    if len(rules) != len(SUBSETS) * weights:
        sys.exit(f"Google Fonts gave {len(rules)} latin and latin-ext files, not one for each weight of {url}.")
    return "\n".join(rules)


# ---------- the pages ----------

def pages(i: dict) -> list:
    """The curated set (build.pages()'s form): the guest's front page and
    login, Filip Marić's member pages, the trainer's four."""
    b = _build()
    guest = [("/", "Početna"), ("/login", "Prijava")]
    member = [("/raspored", "Raspored · mjesec"), ("/raspored?view=week", "Raspored · tjedan"), ("/karton", "Karton"),
              ("/dvoranski", "Dvoranski treninzi"), (f"/dvoranski/trening/{i['done']}", "Trening u dvorani"),
              ("/moja-clanarina", "Moja članarina"), ("/uplata/grupni?n=12", "Uplata na račun"), ("/profil", "Profil")]
    trainer = [("/raspored", "Raspored (trener)"), ("/clanarine", "Članarine"), ("/korisnici", "Korisnici"),
               (f"/karton/{i['filip']}", "Karton člana (pogled trenera)")]
    return [("Gost", None, guest, []), ("Član · Filip Marić", b.FILIP, member, []), ("Trener", "trener@qmt.local", trainer, [])]


FONT_LINK = re.compile(r'\s*<link rel="(?:preconnect|stylesheet)" href="https://fonts\.(?:googleapis|gstatic)\.com[^"]*"[^>]*>')
FETCHED = re.compile(r"<(?:link|script|iframe|img|source|video|audio|embed|object|image|use)\b[^>]*?\s(?:src|href|data|poster)="
                     r"\"(?:https?:)?//[^\"]*\"|url\(\s*['\"]?(?:https?:)?//|@import", re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def check(where: str, html: str) -> None:
    """What would reach outside the file, and an email but the demo
    accounts' (@example.com), the staff's placeholders (@qmt.local,
    anonimiziraj.sql's) and the studio's public one (config.STUDIO_EMAIL,
    the front page's contact): each stops the build, with build.py's own
    checks (an account number but the test one, a key's shape)."""
    from qmt import config

    found = FETCHED.search(html)
    if found:
        sys.exit(f"{where}: the page would load something from outside the file: {found.group(0)[:120]}")
    for email in set(EMAIL.findall(html)):
        if email.lower() != config.STUDIO_EMAIL.lower() and email.rsplit("@", 1)[1].lower() not in ("example.com", "qmt.local"):
            sys.exit(f"{where}: an email that is no demo account's: {email}")


def capture() -> dict:
    """build.py's capture of pages(), without the fonts' links (they are
    inline), checked. A member's karton is fetched first and put back in
    its place after: the one-shot osvrt prompt after a login (base.html's
    #fbPrompt) shows on the first page rendered unless that is the karton
    (app._pop_feedback_prompt), and on the raspored it would cover the page
    at every visit, the page he compares most."""
    shown = {}

    def karton_first(i: dict) -> list:
        out = []
        for group, account, wanted, setup in pages(i):
            shown[group] = [path for path, _ in wanted]
            out.append((group, account, sorted(wanted, key=lambda w: w[0] != "/karton"), setup))
        return out

    data = _build().capture(karton_first)
    for group in data["groups"]:
        group["pages"].sort(key=lambda p: shown[group["name"]].index(p["path"]))
        for page in group["pages"]:
            page["html"] = FONT_LINK.sub("", page["html"])
            check(f"{group['name']} {page['path']}", page["html"])
    for n, block in enumerate(data["blocks"]):
        check(f"shared block {n}", block)
    return data


def html(data: dict, schemes: list[dict], fonts: str) -> str:
    """The one file: the shell with its data, the derivation inline."""
    js = (HERE / "izbor_boje.js").read_text(encoding="utf-8")
    shell = (HERE / "izbor_shell.html").read_text(encoding="utf-8")
    if "</script" in js.lower():
        sys.exit("izbor_boje.js may not hold </script>")
    first = next((f"{g}-{p}" for g, group in enumerate(data["groups"]) for p, page in enumerate(group["pages"])
                  if page["path"] == "/raspored"), "0-0")
    payload = json.dumps({"version": VERSION, "groups": data["groups"], "blocks": data["blocks"],
                          "sheme": [for_js(s) for s in schemes], "fonts": fonts, "start": first},
                         ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("</", "<\\/").replace("<!--", "\\u003c!--")
    count = sum(len(g["pages"]) for g in data["groups"])
    return (shell.replace("{{VERSION}}", VERSION).replace("{{COUNT}}", str(count))
            .replace("{{BOJE_JS}}", js).replace("{{DATA}}", payload))


def main() -> None:
    b = _build()
    ap = argparse.ArgumentParser(description="The trainer's colour choice → data/dizajn/za-amira-boje/")
    ap.add_argument("--baza", choices=b.DATABASES, default="qmt_dizajn",
                    help="qmt_dizajn: kopija.sh's copy of production (default); qmt: the dev seed")
    ap.add_argument("--fontovi", type=Path, default=Path(tempfile.gettempdir()) / "qmt-fontovi",
                    help="where the fonts are kept once fetched (default: the system's temporary folder)")
    ap.add_argument("--decode", metavar="KOD", help="the line he sent back: prints its scheme as a file")
    args = ap.parse_args()
    if args.decode:
        sys.stdout.write(decode(args.decode))
        return
    os.environ["DATABASE_URL"] = f"postgresql+psycopg:///{args.baza}"
    os.environ["OWNER_EMAIL"] = ""            # the trainer's pages as a trainer sees them (load_dotenv keeps a set one)
    b.guard()
    schemes = load_schemes()
    fonts = fonts_css(args.fontovi)
    data = capture()
    out = html(data, schemes, fonts)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "qmt-boje.html").write_text(out, encoding="utf-8")
    pages_ = [f"{g['name']}: {p['title']}" for g in data["groups"] for p in g["pages"]]
    print(f"{len(pages_)} pages, {len(data['blocks'])} shared blocks, {len(schemes)} schemes, "
          f"{len(fonts) / 1e6:.2f} MB of fonts, {(OUT / 'qmt-boje.html').stat().st_size / 1e6:.2f} MB → {OUT}")
    for line in pages_:
        print("  ", line)


if __name__ == "__main__":
    main()
