"""The trainer's colour choice in a browser (scripts/dizajn/izbor.py,
7.12.2026): the shell around two stub pages that use the tokens, no
database. Each scheme's chip puts its tokens on the page in both themes;
own colours keep their fills as picked and every word of the three
families readable (4.5:1, tests/test_colours.py's pairs), a fill no words
read on warning in its field; "Kopiraj izbor" gives the line and a code
that --decode turns into the tokens the page showed; the choice comes back
after a reload and from the address alone; nothing scrolls sideways on a
phone."""

from __future__ import annotations

import importlib.util
import os
import pathlib
import re
import subprocess
import sys

# conftest's session fixture imports qmt.db: never the dev database
os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("qmt_izbor", ROOT / "scripts" / "dizajn" / "izbor.py")
izbor = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(izbor)

SCHEMES = izbor.load_schemes()
BY = {s["key"]: s for s in SCHEMES}
NAMES = [k[2:] for k, _ in SCHEMES[0]["light"]]
DARK_RED, LIGHT_YELLOW_GREEN, MID_BLUE_GREEN = "#3d0a0f", "#c8e65a", "#2a8c86"


def stub(title: str, other: str) -> str:
    """A page as base.html makes one: the app's token blocks in its head,
    elements that read them, a link to the other page."""
    app = BY["bijela"]
    blocks = "".join(f"{sel} {{ " + " ".join(f"{k}: {v};" for k, v in s) + " }\n"
                     for sel, s in ((izbor.LIGHT, app["light"]), (izbor.DARK, app["dark"])))
    return (f'<!doctype html><html lang="hr" data-theme="dark"><head><meta charset="utf-8"><title>{title}</title>'
            f"<style>{blocks} body {{ background: var(--bg); color: var(--text); font: 16px sans-serif; }}</style>"
            '<style id="dizajn">.card { background: var(--card-bg); border: 2px solid var(--card-line); }</style>'
            f'</head><body><main><h1 style="color: var(--title-soft)">{title}</h1>'
            '<p style="color: var(--accent)">Crvena riječ</p>'
            '<button style="background: var(--accent-fill); color: var(--accent-ink)">Rezerviraj</button>'
            '<div class="card"><span style="color: var(--good)">Imaš članarinu</span>'
            '<span style="color: var(--warn)">Nisam bio</span></div>'
            f'<a href="{other}">Dalje</a></main></body></html>')


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> pathlib.Path:
    data = {"groups": [{"name": "Član · Filip Marić", "pages": [
        {"path": "/raspored", "title": "Raspored · mjesec", "html": stub("Raspored", "/karton")},
        {"path": "/karton", "title": "Karton", "html": stub("Karton", "/raspored")}]}], "blocks": []}
    path = tmp_path_factory.mktemp("izbor") / "qmt-boje.html"
    path.write_text(izbor.html(data, SCHEMES, ""), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def open_page(browser, built, width=390, height=844, url=None, clipboard="ok"):
    ctx = browser.new_context(viewport={"width": width, "height": height})
    if clipboard == "ok":       # what "Kopiraj izbor" copies, kept where the test reads it
        ctx.add_init_script("navigator.clipboard.writeText = t => { window.__copied = t; return Promise.resolve(); };")
    else:                       # an in-app browser that refuses the clipboard
        ctx.add_init_script("navigator.clipboard.writeText = () => Promise.reject(new Error('no'));"
                            "document.execCommand = () => false;")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url or built.as_uri())
    page.wait_for_function("() => { const d = document.getElementById('frame').contentDocument;"
                           " return d && d.getElementById('qmt-shema') && d.readyState === 'complete'; }")
    page.errors = errors
    return ctx, page


def shown(page) -> dict[str, str]:
    """The tokens on the inner page's root, as the browser computes them."""
    return page.evaluate("names => { const d = document.getElementById('frame').contentDocument;"
                         " const cs = d.defaultView.getComputedStyle(d.documentElement);"
                         " return Object.fromEntries(names.map(n => [n, cs.getPropertyValue('--' + n).trim()])); }",
                         NAMES)


def resolved(pairs) -> dict[str, str]:
    table = {k.lstrip("-"): v for k, v in pairs}

    def value(name):
        v = table[name]
        while v.startswith("var(--"):
            v = table[v[6:-1]]
        return v
    return {n: value(n) for n in table}


def same(a: str, b: str) -> bool:
    return re.sub(r"\s+", " ", a.strip()) == re.sub(r"\s+", " ", b.strip())


def theme(page, which: str) -> None:
    page.click(f'#theme button[data-v="{which}"]')
    page.wait_for_function("t => document.getElementById('frame').contentDocument.documentElement"
                           ".getAttribute('data-theme') === t", arg=which)


def test_each_chip_puts_its_scheme_on_the_page_in_both_themes(browser, built):
    ctx, page = open_page(browser, built)
    for s in SCHEMES:
        page.click(f'#chips button[data-s="{s["key"]}"]')
        assert page.get_attribute(f'#chips button[data-s="{s["key"]}"]', "aria-pressed") == "true"
        for which in ("light", "dark"):
            theme(page, which)
            got, want = shown(page), resolved(s[which])
            bad = [n for n in NAMES if not same(got[n], want[n])]
            assert not bad, (s["key"], which, [(n, got[n], want[n]) for n in bad[:5]])
    assert not page.errors
    ctx.close()


# --- the contrast, as tests/test_colours.py measures it ---

def rgb(value: str) -> tuple[float, ...]:
    if value.startswith("#"):
        return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))
    return tuple(float(n) for n in re.findall(r"[0-9.]+", value)[:3])


def over(tint: str, ground: str) -> tuple[float, ...]:
    if tint.startswith("#"):
        return rgb(tint)
    *channels, alpha = (float(n) for n in re.findall(r"[0-9.]+", tint))
    return tuple(c * alpha + g * (1 - alpha) for c, g in zip(channels, rgb(ground)))


def contrast(a, b) -> float:
    def lum(c):
        ch = [(x / 255) / 12.92 if x / 255 <= .04045 else ((x / 255 + .055) / 1.055) ** 2.4 for x in c]
        return .2126 * ch[0] + .7152 * ch[1] + .0722 * ch[2]
    one, two = sorted((lum(a), lum(b)), reverse=True)
    return (one + .05) / (two + .05)


def low_pairs(t: dict[str, str]) -> list[str]:
    """The three families' pairs of tests/test_colours.py under 4.5:1."""
    low = []

    def need(what, ink, ground):
        r = contrast(rgb(t[ink]), ground)
        if r < 4.5:
            low.append(f"--{ink} {what} {r:.2f}")
    for g in ("bg", "surface", "surface-2"):
        for ink in ("accent", "accent-strong", "accent-tint-ink", "alert-ink", "good", "good-strong", "warn"):
            need(f"on --{g}", ink, rgb(t[g]))
        for ink, tint in (("accent-tint-ink", "accent-dim"), ("warn", "warn-soft")):
            need(f"on --{tint} over --{g}", ink, over(t[tint], t[g]))
    for ink, fill in (("accent-ink", "accent-fill"), ("accent-ink", "accent-fill-hover"), ("good-ink", "good-fill"),
                      ("good-ink", "good-fill-hover"), ("good-deep-ink", "good-deep")):
        need(f"on --{fill}", ink, rgb(t[fill]))
    for g in ("card-bg", "card-surface", "card-surface-2"):
        for ink in ("card-good", "card-good-strong", "card-warn"):
            need(f"on --{g}", ink, rgb(t[g]))
        need(f"on --card-warn-soft over --{g}", "card-warn", over(t["card-warn-soft"], t[g]))
    return low


def own(page, base: str, picks: list[str]) -> None:
    """Own colours on a base, typed into the three fields; back when the
    page has all three (the gold's by its tint, which has its rgb)."""
    page.click('#chips button[data-s="vlastite"]')
    page.select_option("#base", base)
    for i, value in enumerate(picks):
        page.fill(f"#h{i}", value.upper())
    gold = "rgba({}, {}, {},".format(*rgb(picks[2]))
    page.wait_for_function("p => { const d = document.getElementById('frame').contentDocument;"
                           " const cs = d.defaultView.getComputedStyle(d.documentElement);"
                           " return cs.getPropertyValue('--accent-fill').trim() === p[0]"
                           " && cs.getPropertyValue('--good-fill').trim() === p[1]"
                           " && cs.getPropertyValue('--warn-soft').trim().startsWith(p[2]); }",
                           arg=[picks[0], picks[1], gold])


def test_own_colours_untouched_are_the_base_itself_and_one_change_moves_one_family(browser, built):
    """Fable's review, 7.12.2026: "Vlastite boje" with its three fields as
    the base's own colours is that base token for token, in both themes and
    on every base (so the trainer starts from what he saw, and the
    calendars keep the base's own green); a new red moves the red's family
    alone, the green's and the gold's tokens staying the base's."""
    ctx, page = open_page(browser, built)
    page.click('#chips button[data-s="vlastite"]')
    for s in SCHEMES:
        page.select_option("#base", s["key"])
        page.click("#reset")
        for which in ("light", "dark"):
            theme(page, which)
            page.wait_for_function("v => { const d = document.getElementById('frame').contentDocument; return d.defaultView"
                                   ".getComputedStyle(d.documentElement).getPropertyValue('--bg').trim() === v; }",
                                   arg=resolved(s[which])["bg"])
            got, want = shown(page), resolved(s[which])
            bad = [n for n in NAMES if not same(got[n], want[n])]
            assert not bad, (s["key"], which, [(n, got[n], want[n]) for n in bad[:5]])
    base = SCHEMES[0]
    page.select_option("#base", base["key"])
    page.click("#reset")
    theme(page, "light")
    page.fill("#h0", "#2563EB")
    page.wait_for_function("() => { const d = document.getElementById('frame').contentDocument; return d.defaultView"
                           ".getComputedStyle(d.documentElement).getPropertyValue('--accent-fill').trim() === '#2563eb'; }")
    got, want = shown(page), resolved(base["light"])
    moved = {n for n in NAMES if not same(got[n], want[n])}
    assert moved and all("accent" in n or n in ("alert-ink", "card-alert-ink", "shadow-btn", "st-lapsed") for n in moved), moved
    assert same(got["good-deep"], want["good-deep"]) and same(got["warn"], want["warn"])
    assert not page.errors
    ctx.close()


def test_own_colours_keep_the_fills_as_picked_and_the_words_readable(browser, built):
    """A very dark red, a light yellow-green and a mid blue-green in each
    role: the fills are the picks in both themes, and every pair of the
    three families reads at 4.5:1, but the words on a fill none can be
    read on (the blue-green's: white 4.17:1), which its field says. The
    fields start at the base's own colours and follow another base until
    he types one; his own then stay."""
    ctx, page = open_page(browser, built)
    page.click('#chips button[data-s="vlastite"]')
    assert page.input_value("#h0") == "#A62C37"                 # Bijela's red
    page.select_option("#base", "jucer")
    assert page.input_value("#h0") == "#C8403A"                 # yesterday's
    page.fill("#h0", DARK_RED.upper())
    page.select_option("#base", "plava")
    assert page.input_value("#h0") == DARK_RED.upper()
    for base, picks, weak in (("bijela", [DARK_RED, LIGHT_YELLOW_GREEN, MID_BLUE_GREEN], None),
                              ("plava", [DARK_RED, LIGHT_YELLOW_GREEN, MID_BLUE_GREEN], None),
                              ("bijela", [MID_BLUE_GREEN, LIGHT_YELLOW_GREEN, DARK_RED], "w0"),
                              ("jucer", [DARK_RED, MID_BLUE_GREEN, LIGHT_YELLOW_GREEN], "w1")):
        own(page, base, picks)
        for which in ("light", "dark"):
            theme(page, which)
            t = shown(page)
            assert (t["accent-fill"], t["good-fill"]) == (picks[0], picks[1]), (base, which)
            low = low_pairs(t)
            if weak:
                fill = "accent" if weak == "w0" else "good"
                low = [x for x in low if not x.startswith(f"--{fill}-ink on --{fill}-fill ")]
            assert not low, (base, picks, which, low)
        for field in ("w0", "w1", "w2"):
            assert page.is_visible(f"#{field}") == (field == weak), (base, picks, field)
    assert not page.errors
    ctx.close()


def test_the_copied_line_decodes_to_the_tokens_the_page_showed(browser, built, tmp_path):
    ctx, page = open_page(browser, built)
    own(page, "plava", [DARK_RED, LIGHT_YELLOW_GREEN, MID_BLUE_GREEN])
    tokens = {}
    for which in ("light", "dark"):
        theme(page, which)
        tokens[which] = shown(page)
    page.click("#copy")
    page.wait_for_function("() => window.__copied")
    line, code_line = page.evaluate("() => window.__copied").split("\n")
    assert line == "QMT boje: Vlastite boje na podlozi Plava — crvena #3D0A0F, zelena #C8E65A, žuta #2A8C86"
    assert code_line.startswith("Kod: ") and re.fullmatch(r"[A-Za-z0-9_-]+", code_line[5:])
    assert page.get_attribute("#wa", "href").startswith("https://wa.me/?text=QMT%20boje%3A%20Vlastite")
    page.click('#chips button[data-s="jucer"]')
    page.click("#copy")
    page.wait_for_function("() => window.__copied.startsWith('QMT boje: Stara (prije dizajnerice)')")
    named = page.evaluate("() => window.__copied")
    ctx.close()
    # a phone's browser that refuses the clipboard: the text in a field, chosen
    ctx, page = open_page(browser, built, clipboard="refused")
    page.click("#copy")
    page.wait_for_selector("#out", state="visible")
    assert page.input_value("#outText").startswith("QMT boje: Bijela (nova)\nKod: ")
    assert page.evaluate("() => { const f = document.getElementById('outText');"
                         " return document.activeElement === f && f.selectionEnd - f.selectionStart === f.value.length; }")
    ctx.close()

    def decode(text):
        out = subprocess.run([sys.executable, str(ROOT / "scripts" / "dizajn" / "izbor.py"), "--decode", text],
                             capture_output=True, text=True, timeout=120, check=True).stdout
        return izbor.parse_scheme(out)
    back = decode(f"{line}\n{code_line}")          # the whole message, pasted
    assert back["name"].startswith("Vlastite boje na podlozi Plava — crvena #3D0A0F")
    for which in ("light", "dark"):
        want = resolved(back[which])
        bad = [n for n in NAMES if not same(tokens[which][n], want[n])]
        assert not bad, (which, [(n, tokens[which][n], want[n]) for n in bad[:5]])
    assert decode(named) == izbor.parse_scheme((ROOT / "scripts" / "dizajn" / "sheme" / "jucer.css").read_text(encoding="utf-8"))


def test_a_reload_and_a_link_bring_the_choice_back(browser, built):
    ctx, page = open_page(browser, built)
    own(page, "jucer", [DARK_RED, LIGHT_YELLOW_GREEN, MID_BLUE_GREEN])
    theme(page, "dark")
    page.select_option("#page", "0-1")
    page.wait_for_function("() => document.getElementById('frame').contentDocument.title === 'Karton'")
    before = shown(page)
    link = page.url

    def same_choice(p):
        p.wait_for_function("() => document.getElementById('frame').contentDocument.title === 'Karton'")
        assert p.get_attribute('#chips button[data-s="vlastite"]', "aria-pressed") == "true"
        assert (p.input_value("#base"), p.input_value("#h0"), p.input_value("#h2")) == ("jucer", "#3D0A0F", "#2A8C86")
        assert p.get_attribute('#theme button[data-v="dark"]', "aria-pressed") == "true"
        assert shown(p) == before
    page.reload()
    same_choice(page)
    ctx.close()
    ctx, page = open_page(browser, built, url=link)       # a fresh browser: the address alone
    assert "#boje=" in link
    same_choice(page)
    ctx.close()


@pytest.mark.parametrize("width", [360, 390])
def test_nothing_scrolls_sideways_on_a_phone(browser, built, width):
    """With everything the bar can show: own colours open, a warning, the
    field of a refused clipboard."""
    ctx, page = open_page(browser, built, width=width, height=740, clipboard="refused")
    own(page, "bijela", [MID_BLUE_GREEN, LIGHT_YELLOW_GREEN, DARK_RED])
    page.click("#copy")
    page.wait_for_selector("#out", state="visible")
    assert page.is_visible("#w0")
    over_edge = page.evaluate("w => [document.documentElement.scrollWidth, document.body.scrollWidth,"
                              " ...[...document.querySelectorAll('#bar *')].filter(e => e.offsetParent)"
                              ".filter(e => e.getBoundingClientRect().right > w + .5).map(e => e.id || e.className || e.tagName)]",
                              width)
    assert over_edge == [width, width], over_edge
    hexes = page.evaluate("() => [...document.querySelectorAll('.hex')].map(h => h.scrollWidth - h.clientWidth)")
    assert hexes == [0, 0, 0]                            # each colour's code whole in its field
    ctx.close()
