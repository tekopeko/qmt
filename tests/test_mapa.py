"""The designer's folder (scripts/dizajn/mapa.py, 15.12.2026): every page a
file she and the Codex app can edit, the template applied to all of them,
the logo as files, a viewer. Here without the app or a database: stub pages
shaped as base.html makes them, written by mapa.write() into a temporary
folder. The names the folder's brief for Codex relies on; a block two pages
share a file at its place, one page's own and a data block inline; the
design layer the template's link; the images where the contract says, each
file's addresses relative to where it sits; the app's links and form
actions untouched; build.py's stops. Then the viewer and a page alone in
Chromium, from file:// as she opens them: the template, the theme, the
links, a form, "Izvorno", coming back to the window, and a phone's width."""

from __future__ import annotations

import importlib.util
import io
import os
import pathlib
import re

# conftest's session fixture imports qmt.db: never the dev database
os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("qmt_mapa", ROOT / "scripts" / "dizajn" / "mapa.py")
mapa = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mapa)

DARK_RED = "#3d0a0f"
# long enough to be a file when two pages have it (build.py's measure)
PAD = "/* " + "the app's own styles, as base.html prints them on every page. " * 8 + "*/\n"
APP_CSS = (':root, [data-theme="light"] { --bg: #f4f4f1; --text: #1d1d1f; --card-bg: #ffffff; }\n'
           '[data-theme="dark"] { --bg: #141414; --text: #f0f0f0; --card-bg: #2a2a2a; }\n'
           "body { background: var(--bg); color: var(--text); font: 16px sans-serif; margin: 0; }\n"
           ".card { background: var(--card-bg); padding: 16px; border-radius: 12px; }\n"
           ".hero { height: 60px; background: url(/static/gallery/dvorana.jpg) center / cover; }\n" + PAD)
APP_JS = ("window.__app = (window.__app || 0) + 1;\n"
          "// " + "the app's own script, as base.html prints it at the end of every page. " * 7 + "\n")
OWN_JS = ("window.__own = 'karton';\n"
          "// " + "a script only the karton has, which stays in its page however long it is. " * 7 + "\n")
JSON_DATA = '{"vjezbe": [' + ", ".join(f'{{"id": {n}, "ime": "Vježba {n}"}}' for n in range(30)) + "]}"
# an account number that is not the test one: its twin, the only other one the repo may hold
# (the commit guard: no account number but the two examples)
IBAN_OTHER = "HR1210010051863000161"


def stub(title: str, other: str, *, own: bool = False, layer: bool = True, extra: str = "") -> str:
    """A page as base.html makes one: the theme script, the icon, manifest
    and touch-icon links, the app's shared style, the design layer last in
    the head; the logo, a card, the images, links, a POST and a GET form, a
    data block and the app's shared script in the body."""
    return ('<!doctype html>\n<html lang="hr" data-theme="dark">\n<head>\n  <meta charset="utf-8">\n'
            f"  <title>{title} — QMT</title>\n"
            '  <link rel="icon" href="/static/logo.png">\n'
            '  <link rel="manifest" href="/static/manifest.webmanifest">\n'
            '  <link rel="apple-touch-icon" href="/static/icons/apple-touch-icon.png?v=2">\n'
            '  <meta name="marker-before-style">\n'
            f"  <style>{APP_CSS}</style>\n"
            '  <meta name="marker-after-style">\n'
            + ('  <style id="dizajn">\n.card { outline: 0; }\n  </style>\n' if layer else "")
            + "</head>\n<body>\n"
            '<header class="bar"><a class="brand" href="/"><img class="mark" src="/static/logo.png" alt="QMT logo"'
            ' width="36" height="36"></a></header>\n'
            f'<main>\n<h1>{title}</h1>\n<div class="hero"></div>\n<div class="card" id="kartica">Kartica</div>\n'
            '<img src="/static/icons/icon-192.png" alt="" width="44" height="44">\n'
            '<img src="/media/a/foto.jpg" alt="Foto A"> <img src="/media/b/foto.jpg" alt="Foto B">'
            ' <img src="/media/nema-je.jpg" alt="Nema"> <img src="/uplata/kod.png?n=12" data-src="/uplata/kod.png?n="'
            ' alt="Kod"> <img src="/slika/naslovnica" alt="Naslovnica">\n'
            f'<a id="to-other" href="{other}">Dalje</a> <a id="doc" href="/media/pravila.pdf">Pravila</a>'
            ' <a id="out" href="https://example.com/x">Van</a> <a id="mail" href="mailto:info@example.com">Pošta</a>\n'
            '<form method="post" action="/rezerviraj"><input type="hidden" name="id" value="7">'
            '<button id="post">Rezerviraj</button></form>\n'
            '<form method="get" action="/raspored"><input type="hidden" name="view" value="month">'
            '<button id="get">Mjesec</button></form>\n'
            '<dialog id="dlg"><form method="dialog"><button id="close">Zatvori</button></form></dialog>\n'
            f"{extra}"
            '<div style="height: 2400px"></div>\n</main>\n'
            f'<script type="application/json" id="podaci">{JSON_DATA}</script>\n'
            '<meta name="marker-before-script">\n'
            f"<script>{APP_JS}</script>\n"
            '<meta name="marker-after-script">\n'
            + (f"<script>{OWN_JS}</script>\n" if own else "")
            + "</body>\n</html>\n")


def picture(colour: tuple[int, int, int], kind: str = "JPEG") -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (8, 8), colour).save(out, kind)
    return out.getvalue()


IMAGES = {"/static/gallery/dvorana.jpg": ("image/jpeg", picture((90, 120, 160))),
          "/media/a/foto.jpg": ("image/jpeg", picture((200, 40, 40))),
          "/media/b/foto.jpg": ("image/jpeg", picture((40, 160, 60))),
          "/slika/naslovnica": ("image/png", picture((240, 200, 40), "PNG")),
          "/uplata/kod.png?n=12": ("image/png", picture((0, 0, 0), "PNG"))}


def source(group: str, address: str):
    return IMAGES.get(address)


def groups(changes: dict | None = None) -> list[dict]:
    """Filip's raspored and karton, the trainer's raspored (the same address
    in another group: a link finds its own group's first)."""
    pages = [
        {"name": "Član · Filip Marić", "pages": [
            {"path": "/raspored", "title": "Raspored · mjesec", "html": stub("Raspored", "/karton")},
            {"path": "/karton", "title": "Karton", "html": stub("Karton", "/raspored", own=True)}]},
        {"name": "Trener · admin", "pages": [
            {"path": "/raspored", "title": "Raspored · mjesec (trener)",
             "html": stub("Raspored trenera", "/karton")}]}]
    for (g, p), html in (changes or {}).items():
        pages[g]["pages"][p]["html"] = html
    return pages


def built(folder: pathlib.Path, data=None) -> dict:
    return mapa.write(folder, data if data is not None else groups(), source)


def read(folder: pathlib.Path, rel: str) -> str:
    return (folder / rel).read_text(encoding="utf-8")


# ---------- names ----------

def test_the_names_of_the_groups_and_the_pages():
    assert [mapa.slug(n.split(" · ")[0]) for n in (
        "Član · Filip Marić", "Gost", "Online · Ana Horvat (još nije objavljeno)", "Trener · admin",
        "Trener u ime člana · Filip")] == ["clan", "gost", "online", "trener", "trener-u-ime-clana"]
    assert [mapa.slug(t) for t in ("Raspored · mjesec", "Karton · povijest vježbe", "Raspored · mjesec (trener)",
                                   "Trening u dvorani · odrađen", "Početna")] == [
        "raspored-mjesec", "karton-povijest-vjezbe", "raspored-mjesec-trener", "trening-u-dvorani-odraden", "pocetna"]
    assert mapa.names(groups()) == [("clan", ["raspored-mjesec", "karton"]), ("trener", ["raspored-mjesec-trener"])]


def test_two_pages_of_a_group_with_one_name_stop_the_build(tmp_path):
    data = groups()
    data[0]["pages"].append({"path": "/raspored?view=week", "title": "Raspored: mjesec!", "html": stub("X", "/")})
    with pytest.raises(SystemExit, match="get one name"):
        built(tmp_path / "out", data)
    assert not (tmp_path / "out").exists()
    data = groups()
    data.append({"name": "Trener · drugi", "pages": []})
    with pytest.raises(SystemExit, match="get one folder"):
        built(tmp_path / "out", data)


# ---------- the folder ----------

def test_the_folder_holds_what_the_brief_for_codex_names(tmp_path):
    out = tmp_path / "qmt-dizajn"
    stats = built(out)
    here = ROOT / "scripts" / "dizajn"
    static = ROOT / "src" / "qmt" / "web" / "static"
    assert (out / "AGENTS.md").read_bytes() == (here / "UPUTE-ZA-CODEX.md").read_bytes()
    assert (out / "PROMJENE.md").read_bytes() == (here / "mapa_promjene.md").read_bytes()
    for rel in ("stranice/clan/raspored-mjesec.html", "stranice/clan/karton.html",
                "stranice/trener/raspored-mjesec-trener.html", "izvorno/stranice/clan/karton.html",
                "pregled.html", "zajednicko/stranice.js", "zajednicko/pregled-prije.js",
                "zajednicko/pregled-poslije.js"):
        assert (out / rel).is_file(), rel
    css = read(out, "qmt-predlozak.css")
    head = (here / "mapa_glava.css").read_text(encoding="utf-8").replace("{VERSION}", mapa.VERSION)
    assert css.startswith(head) and css.endswith(mapa.NOTES) and "{VERSION}" not in css
    assert "===== 1. BOJE I OBLICI" in css and "===== 4. KOMPONENTE" in css
    assert read(out, "izvorno/qmt-predlozak.css") == css
    logo = (static / "logo.png").read_bytes()
    for rel in ("logo/logo.png", "logo/qmt-logo-s-tekstom.png", "izvorno/logo/logo.png"):
        assert (out / rel).read_bytes() == logo, rel
    for icon in (static / "icons").glob("*.png"):
        assert (out / "logo" / "ikone" / icon.name).read_bytes() == icon.read_bytes()
        assert (out / "izvorno" / "logo" / "ikone" / icon.name).read_bytes() == icon.read_bytes()
    for mark in (here / "logo").rglob("*"):
        if mark.is_file() and not mark.name.startswith("."):
            assert (out / "logo" / mark.relative_to(here / "logo")).read_bytes() == mark.read_bytes()
    pages = read(out, "zajednicko/stranice.js")
    assert 'window.QMT_STRANICE = {"verzija": "' + mapa.VERSION + '"' in pages
    assert '{"naslov": "Raspored · mjesec (trener)", "put": "/raspored", "datoteka": "raspored-mjesec-trener.html"}' \
        in pages
    assert '"ime": "Član · Filip Marić", "mapa": "clan"' in pages
    assert stats["pages"] == 3 and stats["missing"] == ["/media/nema-je.jpg"]


def test_a_block_two_pages_share_is_one_file_at_its_place(tmp_path):
    out = tmp_path / "qmt-dizajn"
    built(out)
    shared = sorted(p.name for p in (out / "zajednicko").glob("app-*"))
    assert shared == ["app-01.css", "app-02.js"]           # the style first met, then the script
    css, js = read(out, "zajednicko/app-01.css"), read(out, "zajednicko/app-02.js")
    assert css.startswith("/* QMT: generated") and "not to be edited" in css.splitlines()[0]
    assert "loaded by 3 pages" in css.splitlines()[0] and css.count("\n") > 3
    assert js.startswith("// QMT: generated") and js.endswith(APP_JS) and "loaded by 3 pages" in js.splitlines()[0]
    for rel in ("stranice/clan/raspored-mjesec.html", "stranice/clan/karton.html",
                "stranice/trener/raspored-mjesec-trener.html"):
        page = read(out, rel)
        assert re.search(r'<meta name="marker-before-style">\s*<link rel="stylesheet" href="\.\./\.\./zajednicko/'
                         r'app-01\.css">\s*<meta name="marker-after-style">', page), rel
        assert re.search(r'<meta name="marker-before-script">\s*<script src="\.\./\.\./zajednicko/app-02\.js">'
                         r'</script>\s*<meta name="marker-after-script">', page), rel
        assert APP_CSS[:40] not in page and "window.__app" not in page
        # a data block stays where it is, however long and however many pages have it
        assert f'<script type="application/json" id="podaci">{JSON_DATA}</script>' in page
    karton = read(out, "stranice/clan/karton.html")
    assert f"<script>{OWN_JS}</script>" in karton                  # one page's own: inline
    # the same data, the same names and the same bytes
    again = tmp_path / "again"
    built(again)
    files = sorted(p.relative_to(out) for p in out.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(again) for p in again.rglob("*") if p.is_file())
    assert all((out / f).read_bytes() == (again / f).read_bytes() for f in files)


def test_the_design_layer_is_the_templates_link_and_a_page_without_one_stops_it(tmp_path):
    out = tmp_path / "qmt-dizajn"
    built(out)
    page = read(out, "stranice/clan/raspored-mjesec.html")
    assert '<style id="dizajn">' not in page
    assert re.search(r'<meta name="marker-after-style">\s*<link rel="stylesheet" id="qmt-predlozak" '
                     r'href="\.\./\.\./qmt-predlozak\.css">\s*</head>', page)
    first = '<head><script src="../../zajednicko/pregled-prije.js" data-put="/raspored" data-grupa="clan"' \
            ' data-stranica="raspored-mjesec"></script>'
    assert first in page
    assert page.rstrip().endswith('<script src="../../zajednicko/stranice.js"></script>'
                                  '<script src="../../zajednicko/pregled-poslije.js"></script></body>\n</html>')
    before = sorted(p.relative_to(out) for p in out.rglob("*"))
    with pytest.raises(SystemExit, match="design layers"):
        built(out, groups({(0, 1): stub("Karton", "/raspored", layer=False)}))
    assert sorted(p.relative_to(out) for p in out.rglob("*")) == before        # an older folder as it was


def test_the_images_land_where_the_contract_says(tmp_path):
    out = tmp_path / "qmt-dizajn"
    built(out)
    page = read(out, "stranice/clan/raspored-mjesec.html")
    for want in ('<link rel="icon" href="../../logo/logo.png">',
                 '<link rel="apple-touch-icon" href="../../logo/ikone/apple-touch-icon.png">',
                 '<img class="mark" src="../../logo/logo.png"', 'src="../../logo/ikone/icon-192.png"',
                 'src="../../slike/foto.jpg" alt="Foto A"', 'src="../../slike/foto-2.jpg" alt="Foto B"',
                 'src="../../slike/nema.gif" alt="Nema"', 'src="../../slike/naslovnica.png" alt="Naslovnica"',
                 # the payment code's: the image a file, the script's template of its address the app's
                 'src="../../slike/kod.png" data-src="/uplata/kod.png?n="'):
        assert want in page, want
    assert "manifest" not in page
    assert (out / "slike" / "foto.jpg").read_bytes() == IMAGES["/media/a/foto.jpg"][1]
    assert (out / "slike" / "foto-2.jpg").read_bytes() == IMAGES["/media/b/foto.jpg"][1]
    assert (out / "slike" / "nema.gif").read_bytes()[:6] == b"GIF89a"
    # in a shared style the address is the file's, a folder up
    assert "url(../slike/dvorana.jpg)" in read(out, "zajednicko/app-01.css")
    # the starting state: the generated parts the folder's own, the template and the logo izvorno/'s
    orig = read(out, "izvorno/stranice/clan/raspored-mjesec.html")
    for want in ('src="../../../zajednicko/pregled-prije.js"', 'href="../../../zajednicko/app-01.css"',
                 'src="../../../slike/foto.jpg"', 'src="../../logo/logo.png"',
                 'href="../../qmt-predlozak.css"', 'href="../../logo/ikone/apple-touch-icon.png"'):
        assert want in orig, want
    for rel in ("stranice/clan/raspored-mjesec.html", "izvorno/stranice/clan/raspored-mjesec.html",
                "zajednicko/app-01.css", "zajednicko/app-02.js"):
        assert "\x00" not in read(out, rel) and "/static/" not in read(out, rel) and "/media/a" not in read(out, rel)


def test_a_block_naming_her_logo_stays_in_its_page(tmp_path):
    """A style two pages share but which names the logo stays in each page:
    from zajednicko/ the copy in izvorno/ would show her new logo."""
    out = tmp_path / "qmt-dizajn"
    logo = "<style>.watermark { background: url(/static/logo.png) no-repeat; }\n" + PAD + "</style>\n"
    built(out, groups({(0, 0): stub("Raspored", "/karton", extra=logo),
                       (0, 1): stub("Karton", "/raspored", own=True, extra=logo)}))
    assert sorted(p.name for p in (out / "zajednicko").glob("app-*")) == ["app-01.css", "app-02.js"]
    for rel in ("stranice/clan/raspored-mjesec.html", "izvorno/stranice/clan/karton.html"):
        assert "<style>.watermark { background: url(../../logo/logo.png) no-repeat; }" in read(out, rel), rel


def test_the_apps_links_and_form_actions_are_untouched(tmp_path):
    out = tmp_path / "qmt-dizajn"
    built(out)
    original = stub("Karton", "/raspored", own=True)

    def tags(html: str) -> list[str]:
        return [t for t in re.findall(r"<(?:a|form)\b[^>]*>", html) if 'id="doc"' not in t]
    page = read(out, "stranice/clan/karton.html")
    assert '<form method="post" action="/rezerviraj">' in tags(original) and '<a id="to-other" href="/raspored">' \
        in tags(original)
    assert tags(page) == tags(original)
    assert '<a id="doc" href="#" data-dokument>Pravila</a>' in page      # a document is no page (build.py's)


def test_an_account_number_or_a_key_stops_the_build(tmp_path):
    out = tmp_path / "qmt-dizajn"
    with pytest.raises(SystemExit, match="account number"):
        built(out, groups({(1, 0): stub("Raspored", "/karton", extra=f"<p>IBAN: {IBAN_OTHER}</p>")}))
    key = "sk_" + "live_" + "Q" * 24
    with pytest.raises(SystemExit, match="shaped like a key"):
        built(out, groups({(0, 1): stub("Karton", "/raspored", extra=f"<p>{key}</p>")}))
    assert not out.exists()
    # the test account is the demo's: no stop
    built(out, groups({(0, 0): stub("Raspored", "/karton", extra="<p>HR12 1001 0051 8630 0016 0</p>")}))
    assert "HR12 1001 0051 8630 0016 0" in read(out, "stranice/clan/raspored-mjesec.html")


# ---------- in a browser, from file:// ----------

@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def folder(tmp_path) -> pathlib.Path:
    out = tmp_path / "qmt-dizajn"
    built(out)
    return out


def viewer(browser, folder, width=1280, height=800):
    """The viewer as she opens it (a double click: file://), its first-time
    help closed; the frame's page loaded."""
    ctx = browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto((folder / "pregled.html").as_uri())
    page.wait_for_selector("#upute[open]")
    page.click("#upute button")
    frame = page.frame(name="qmt-pregled")
    frame.wait_for_function("() => document.readyState === 'complete' && window.QMT_PREGLED")
    return ctx, page, frame


def shown(page) -> str:
    return page.evaluate("() => { const b = document.querySelector('#list [aria-current=page]');"
                         " return b && b.firstChild.textContent; }")


def listed(page, title: str) -> None:
    """Waits until the viewer's list marks `title`."""
    page.wait_for_function("t => { const b = document.querySelector('#list [aria-current=page]');"
                           " return b && b.firstChild.textContent === t; }", arg=title)


def at(frame, ending: str) -> None:
    """Waits until the frame shows, loaded, the file whose path ends so."""
    frame.wait_for_function("e => location.pathname.endsWith(e) && document.readyState === 'complete'", arg=ending)


def theme_of(frame) -> str:
    return frame.evaluate("() => document.documentElement.getAttribute('data-theme')")


def card(frame) -> str:
    return frame.evaluate("() => getComputedStyle(document.getElementById('kartica')).backgroundColor")


def section_one(css: str, colour: str) -> str:
    """The template with its light theme's --card-bg (section 1) set to `colour`."""
    start = css.index(':root, [data-theme="light"] {', css.index("===== 1."))
    end = css.index("}", start)
    body = re.sub(r"(--card-bg:\s*)[^;]+;", lambda m: m.group(1) + colour + ";", css[start:end], count=1)
    assert body != css[start:end]
    return css[:start] + body + css[end:]


def test_the_viewer_lists_the_pages_shows_the_first_and_the_template_applies(browser, folder):
    ctx, page, frame = viewer(browser, folder)
    titles = page.evaluate("() => [...document.querySelectorAll('#list button')].map(b => b.firstChild.textContent)")
    assert titles == ["Raspored · mjesec", "Karton", "Raspored · mjesec (trener)"]
    assert page.evaluate("() => [...document.querySelectorAll('#list h2')].map(h => h.textContent)") == [
        "Član · Filip Marić", "Trener · admin"]
    assert frame.url.endswith("/stranice/clan/raspored-mjesec.html?tema=light")
    assert shown(page) == "Raspored · mjesec" and page.url.endswith("#clan/raspored-mjesec")
    assert card(frame) == "rgb(255, 255, 255)"                   # the template's white card (base.html's)
    assert frame.evaluate("() => document.querySelector('.brand .mark').naturalWidth") > 0
    frame.evaluate("() => window.scrollTo(0, 600)")
    # her agent changes a token in the template; "Osvježi" shows it, the scroll kept
    css = folder / "qmt-predlozak.css"
    css.write_text(section_one(css.read_text(encoding="utf-8"), DARK_RED), encoding="utf-8")
    page.click("#refresh")
    frame.wait_for_function("() => getComputedStyle(document.getElementById('kartica')).backgroundColor"
                            " === 'rgb(61, 10, 15)'")
    frame.wait_for_function("() => Math.abs(window.scrollY - 600) < 2")
    # the "css" message reads the template again without a reload
    frame.evaluate("() => { window.__stay = 1; }")
    css.write_text(section_one(css.read_text(encoding="utf-8"), "#123456"), encoding="utf-8")
    page.evaluate("() => document.getElementById('frame').contentWindow.postMessage({qmt: 'css'}, '*')")
    frame.wait_for_function("() => getComputedStyle(document.getElementById('kartica')).backgroundColor"
                            " === 'rgb(18, 52, 86)'")
    assert frame.evaluate("() => window.__stay") == 1
    assert frame.evaluate("() => document.querySelectorAll('#qmt-predlozak').length") == 1
    # "Izvorno": the same page from izvorno/, its template as built
    page.click("#orig")
    at(frame, "/izvorno/stranice/clan/raspored-mjesec.html")
    assert card(frame) == "rgb(255, 255, 255)"
    assert page.get_attribute("#orig", "aria-pressed") == "true" and page.inner_text("#orig") == "Moj dizajn"
    page.click("#orig")
    frame.wait_for_function("() => !location.pathname.includes('/izvorno/') && document.readyState === 'complete'")
    assert card(frame) == "rgb(18, 52, 86)"
    assert page.get_attribute("#orig", "aria-pressed") == "false" and page.inner_text("#orig") == "Izvorno"
    assert not page.errors
    ctx.close()


def test_the_theme_and_the_links_inside_the_page(browser, folder):
    ctx, page, frame = viewer(browser, folder)
    page.click('#theme button[data-v="dark"]')
    frame.wait_for_function("() => document.documentElement.getAttribute('data-theme') === 'dark'")
    assert card(frame) != "rgb(255, 255, 255)"
    # "Osvježi" keeps the theme the viewer gave it (the page was opened light)
    frame.evaluate("() => { window.__marked = 1; }")
    page.click("#refresh")
    frame.wait_for_function("() => document.readyState === 'complete' && window.QMT_PREGLED && !window.__marked")
    assert theme_of(frame) == "dark"
    # a link goes to the other page's file, the theme with it; the list follows
    frame.click("#to-other")
    at(frame, "/stranice/clan/karton.html")
    assert "tema=dark" in frame.url and theme_of(frame) == "dark"
    listed(page, "Karton")
    assert page.url.endswith("#clan/karton")
    # a POST form is not sent: the viewer says so
    frame.click("#post")
    page.wait_for_function("() => document.getElementById('toast').classList.contains('on')")
    assert page.inner_text("#toast") == "Obrasci se u pregledu ne šalju."
    assert frame.url.split("?")[0].endswith("/stranice/clan/karton.html")
    # a dialog's own form closes it
    frame.evaluate("() => document.getElementById('dlg').showModal()")
    frame.click("#close")
    frame.wait_for_function("() => !document.getElementById('dlg').open")
    # a link of the trainer's page to the raspored finds the trainer's own
    page.click("#list button >> text=Raspored · mjesec (trener)")
    at(frame, "/trener/raspored-mjesec-trener.html")
    frame.click("#to-other")                      # /karton: the trainer's group has none, Filip's has
    listed(page, "Karton")
    frame.click("#to-other")                      # back to /raspored, from Filip's karton: Filip's
    listed(page, "Raspored · mjesec")
    # an address outside the app: a toast, the page stays
    frame.click("#out")
    page.wait_for_function("() => document.getElementById('toast').textContent.startsWith('Vanjska poveznica')")
    # "Otvori samu": the frame's page in a tab of its own
    with page.expect_popup() as opened:
        page.click("#alone")
    alone = opened.value
    alone.wait_for_load_state()
    assert alone.url.endswith("/stranice/clan/raspored-mjesec.html?tema=dark")
    alone.close()
    # the choices come back with the viewer, its address without the page
    page.click('#width button[data-v="768"]')
    page.goto((folder / "pregled.html").as_uri())
    frame = page.frame(name="qmt-pregled")
    frame.wait_for_function("() => location.pathname.endsWith('/clan/raspored-mjesec.html')"
                            " && document.documentElement.getAttribute('data-theme') === 'dark'")
    assert not page.evaluate("() => document.getElementById('upute').open")          # her help: once
    assert page.get_attribute('#theme button[data-v="dark"]', "aria-pressed") == "true"
    assert page.get_attribute('#width button[data-v="768"]', "aria-pressed") == "true"
    assert not page.errors
    ctx.close()


def test_coming_back_to_the_window_reloads_the_page(browser, folder):
    """Her agent edits a file while she is in Codex: back in the viewer's
    window the page is read again. Focus moving into the frame is no
    leaving."""
    ctx, page, frame = viewer(browser, folder)
    frame.evaluate("() => { window.__marked = 1; }")
    page.evaluate("() => { window.dispatchEvent(new Event('blur')); }")     # the frame took the focus
    page.wait_for_timeout(100)
    page.evaluate("() => window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(300)
    assert frame.evaluate("() => window.__marked") == 1
    page.evaluate("() => { document.hasFocus = () => false; window.dispatchEvent(new Event('blur')); }")  # another app
    page.wait_for_timeout(100)
    page.evaluate("() => { delete document.hasFocus; window.dispatchEvent(new Event('focus')); }")
    frame.wait_for_function("() => document.readyState === 'complete' && window.QMT_PREGLED && !window.__marked")
    assert not page.errors
    ctx.close()


def test_a_page_opened_alone_finds_its_own_way(browser, folder):
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto((folder / "stranice" / "clan" / "raspored-mjesec.html").as_uri())
    page.click("#to-other")
    page.wait_for_url("**/stranice/clan/karton.html?tema=dark")
    page.click("#post")
    page.wait_for_function("() => { const t = document.getElementById('qmt-pregled-toast');"
                           " return t && t.style.opacity === '1'; }")
    assert page.inner_text("#qmt-pregled-toast") == "Obrasci se u pregledu ne šalju."
    page.click("#doc")
    page.wait_for_function("() => document.getElementById('qmt-pregled-toast').textContent"
                           " === 'Dokumenti se u pregledu ne otvaraju.'")
    # a GET form: its fields as the address's query (the raspored's month: its one page)
    page.click("#get")
    page.wait_for_url("**/stranice/clan/raspored-mjesec.html?tema=dark")
    # a script's own navigation (the app's, after a fetch the preview refuses) finds the page too
    page.evaluate("() => { location.href = '/karton'; }")
    page.wait_for_url("**/stranice/clan/karton.html?tema=dark")
    page.evaluate("() => { location.href = '/nepoznato'; }")
    page.wait_for_function("() => document.getElementById('qmt-pregled-toast').textContent"
                           " === 'Ta stranica nije u pregledu: /nepoznato'")
    assert page.url.split("?")[0].endswith("/stranice/clan/karton.html")
    assert page.evaluate("() => window.__app") == 1 and page.evaluate("() => window.__own") == "karton"
    assert not errors
    ctx.close()


def test_a_link_without_a_query_finds_the_page_the_folder_holds_with_one(browser, tmp_path):
    """"Moja članarina" links to /uplata/grupni; the folder's page is
    /uplata/grupni?n=12 (build.py's list). The link leads there, it does not
    say the page is missing."""
    data = groups({(0, 1): stub("Karton", "/uplata/grupni", own=True)})
    data[0]["pages"].append({"path": "/uplata/grupni?n=12", "title": "Uplata na račun",
                             "html": stub("Uplata", "/raspored")})
    out = tmp_path / "qmt-dizajn"
    built(out, data)
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto((out / "stranice" / "clan" / "karton.html").as_uri())
    page.click("#to-other")
    page.wait_for_url("**/stranice/clan/uplata-na-racun.html?tema=dark")
    # the address alone still wins where a page has it: /raspored, not a page with a query
    page.click("#to-other")
    page.wait_for_url("**/stranice/clan/raspored-mjesec.html?tema=dark")
    assert not errors
    ctx.close()


@pytest.mark.parametrize("width", [360, 390])
def test_nothing_scrolls_sideways_in_the_viewer_on_a_phone(browser, folder, width):
    ctx, page, frame = viewer(browser, folder, width=width, height=740)
    assert page.is_visible("#pick") and not page.is_visible("#list")
    page.select_option("#pick", "clan/karton.html")
    at(frame, "/clan/karton.html")
    over_edge = page.evaluate("w => [document.documentElement.scrollWidth, document.body.scrollWidth,"
                              " ...[...document.querySelectorAll('.ui-bar *')].filter(e => e.offsetParent)"
                              ".filter(e => e.getBoundingClientRect().right > w + .5).map(e => e.id || e.className"
                              " || e.tagName)]", width)
    assert over_edge == [width, width], over_edge
    assert not page.errors
    ctx.close()
