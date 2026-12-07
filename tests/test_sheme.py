"""The colour schemes as files (7.12.2026, the owner: "Do we have a nice
systematic way of storing color schemes?"): scripts/dizajn/sheme/<key>.css,
each the designer's template's sections 1 and 2 with every colour token of
base.html's two theme blocks, the same names in the same order, and nothing
else (a scheme is colours: the card's shape and the template's section 3
are not in it). bijela.css is the app as it is, so a colour changed in
base.html is changed there too, or this says so; every value is a colour,
a shadow of colours, the card's light or dark, or a var() that resolves in
its own block. No browser, no database (scripts/dizajn/izbor.py)."""

from __future__ import annotations

import os
import pathlib
import re

# conftest's session fixture imports qmt.db: never the dev database
os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE = (ROOT / "src" / "qmt" / "web" / "templates" / "base.html").read_text(encoding="utf-8")
SHEME = sorted((ROOT / "scripts" / "dizajn" / "sheme").glob("*.css"))
# the card's shape: in base.html's two blocks, in no scheme
SHAPE = {"card-radius", "card-edge-w", "card-edge-top-w", "card-edge-style", "card-ring", "card-soft"}


def pairs(text: str, selector: str) -> list[tuple[str, str]]:
    """A block's (token, value) pairs in order, its comments out (test_colours.py's way)."""
    start = text.index("{", text.index(selector)) + 1
    body = re.sub(r"/\*.*?\*/", "", text[start:text.index("}", start)], flags=re.S)
    return [(k, v.strip()) for k, v in re.findall(r"--([a-z0-9-]+):\s*([^;]+);", body)]


def colours(block: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [(k, v) for k, v in block if k not in SHAPE]


APP_LIGHT = pairs(BASE, ':root, [data-theme="light"] {')
APP_DARK = pairs(BASE, '[data-theme="dark"] {\n      --bg')


def scheme(path: pathlib.Path) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
    return pairs(text, ':root, [data-theme="light"] {'), pairs(text, '[data-theme="dark"] {')


def test_every_scheme_holds_exactly_the_apps_colour_tokens():
    """The three the trainer compares are there, and each file has every
    colour token of base.html's light and dark blocks in their order, no
    more and no fewer; the six of the card's shape are base.html's alone."""
    assert {"bijela", "plava", "jucer"} <= {p.stem for p in SHEME}
    assert SHAPE <= {k for k, _ in APP_LIGHT} and SHAPE <= {k for k, _ in APP_DARK}
    for path in SHEME:
        light, dark = scheme(path)
        assert [k for k, _ in light] == [k for k, _ in colours(APP_LIGHT)], path.name
        assert [k for k, _ in dark] == [k for k, _ in colours(APP_DARK)], path.name
        assert re.search(r"QMT — SHEMA BOJA: \S", path.read_text(encoding="utf-8")), path.name   # the chip's name


def test_bijela_is_the_app_as_it_is():
    light, dark = scheme(ROOT / "scripts" / "dizajn" / "sheme" / "bijela.css")
    assert light == colours(APP_LIGHT)
    assert dark == colours(APP_DARK)


HEX = re.compile(r"#(?:[0-9a-f]{3}|[0-9a-f]{6})$")
RGB = re.compile(r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*(?:,\s*(?:0|1|0?\.\d+))?\s*\)$")
REF = re.compile(r"var\(--([a-z0-9-]+)\)$")
LENGTH = r"-?(?:0|\d*\.?\d+px)"
SHADOW = re.compile(rf"(?:inset\s+)?{LENGTH}(?:\s+{LENGTH}){{1,3}}\s+(\S.*)$")


def is_colour(value: str, table: dict[str, str], seen: tuple[str, ...] = ()) -> bool:
    ref = REF.match(value)
    if ref:
        name = ref.group(1)
        return name in table and name not in seen and is_colour(table[name], table, seen + (name,))
    rgb = RGB.match(value)
    return bool(HEX.match(value)) or (bool(rgb) and all(int(c) <= 255 for c in rgb.groups()))


def is_shadow(value: str, table: dict[str, str]) -> bool:
    ref = REF.match(value)
    if ref:
        return ref.group(1) in table and is_shadow(table[ref.group(1)], table)
    layers = re.split(r",\s*(?![^()]*\))", value)
    return all((m := SHADOW.match(layer.strip())) and is_colour(m.group(1), table) for layer in layers)


def test_every_value_is_a_colour_or_a_reference_inside_its_file():
    bad = []
    for path in SHEME:
        for theme, block in zip(("light", "dark"), scheme(path)):
            table = dict(block)
            for name, value in block:
                ok = (value in ("light", "dark") if name == "card-scheme"
                      else is_shadow(value, table) if name in ("shadow", "shadow-btn")
                      else is_colour(value, table))
                if not ok:
                    bad.append(f"{path.name} {theme}: --{name}: {value}")
    assert not bad, bad
