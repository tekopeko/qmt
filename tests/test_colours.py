"""The app's colours live in one place: base.html's tokens, one value a theme.

The owner, 1.12.2026: "They are too bright. We need a softer tones of red,
green and all colors […] Are the colors in the code hardcoded at random
places or do we have a colors file?", and of six sets on a page of his own
"the calm red with matched other colors palette". Since 7.12.2026 the set
is the designer's (her template's sections 1-2: Sanzo Wada's combination
245, the Carmine for what is filled), and the light theme's cards are dark:
inside them the --card-* inner set holds. Here: her set, that every colour
used as text is readable (WCAG AA, 4.5:1) where the app puts it, in both
themes and inside a card, that the places which cannot read a CSS variable
hold the same red, and that no page has a colour of its own.
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent / "src" / "qmt"
BASE = (ROOT / "web" / "templates" / "base.html").read_text(encoding="utf-8")
NUMBER = r"[0-9.]+"


def block(selector: str) -> dict[str, str]:
    """The tokens of one theme's block: {"accent": "#c13934", …}."""
    start = BASE.index("{", BASE.index(selector)) + 1
    css = re.sub(r"/\*.*?\*/", "", BASE[start:BASE.index("}", start)], flags=re.S)
    return {k: v.strip() for k, v in re.findall(r"--([a-z0-9-]+):\s*([^;]+);", css)}


LIGHT = block(':root, [data-theme="light"] {')
DARK = block('[data-theme="dark"] {\n      --bg')


def value(theme: dict[str, str], name: str) -> str:
    """A token's value with its var() followed, in its own block: the
    designer's dark theme says the "red" text is the text's white
    (--accent: var(--text)), the light one the alert's ink is the strong red."""
    v = theme[name]
    while v.startswith("var(--"):
        v = theme[v[len("var(--"):-1]]
    return v


def rgb(value: str) -> tuple[float, float, float]:
    if value.startswith("#"):
        h = value[1:] if len(value) == 7 else "".join(c * 2 for c in value[1:4])
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    return tuple(float(n) for n in re.findall(NUMBER, value)[:3])


def over(tint: str, ground: str) -> tuple[float, ...]:
    """An rgba() tint as it looks on a ground; a solid one (a hex: the
    designer's light --admin-soft) as it is."""
    if tint.startswith("#"):
        return rgb(tint)
    *channels, alpha = (float(n) for n in re.findall(NUMBER, tint))
    return tuple(c * alpha + g * (1 - alpha) for c, g in zip(channels, rgb(ground)))


def luminance(colour) -> float:
    channels = [(c / 255) / 12.92 if c / 255 <= .04045 else ((c / 255 + .055) / 1.055) ** 2.4 for c in colour]
    return .2126 * channels[0] + .7152 * channels[1] + .0722 * channels[2]


def contrast(a, b) -> float:
    one, two = sorted((luminance(a), luminance(b)), reverse=True)
    return (one + .05) / (two + .05)


def test_the_set_is_the_one_the_owner_chose():
    """The designer's (7.12.2026, which the owner asked to have on the
    page): the Carmine for what is filled, in both themes, the light Oil
    Green and the warm gold as the dark theme's text, her indigo's fill;
    the calm red #c8403a and its three until then."""
    assert LIGHT["accent-fill"] == DARK["accent-fill"] == "#a62c37"
    assert (DARK["good"], DARK["warn"]) == ("#a9bb57", "#e3a650")     # her gold as she wrote it (HERS, below)
    assert LIGHT["admin-fill"] == DARK["admin-fill"] == "#5d61a3"
    assert set(LIGHT) == set(DARK)                        # no colour in one theme alone


# The designer's own values that are under 4.5:1 where the app puts them, kept
# as she wrote them. For half of 7.12.2026 three of her inks were a shade
# stronger and two hovers had tokens of their own, so that every line here
# passed; the owner, shown them beside hers: "Revert all changes of colors you
# made from heres. Make it exceptions if the colors fail the tests." Each line
# is the check's own words with its ratio: a value of hers that changes leaves
# its line unmatched, or adds one, and the test says which.
#   - the gold and the dark theme's indigo, each on its own tint;
#   - the buttons into a member's account under the pointer (.act-kao:hover:
#     a fifth of the indigo over what is under it), staff's alone;
#   - the dark ink on --good-strong, the green buttons' hover: on the light
#     PAGE that token is her dark text green, but both such buttons stand in a
#     card (the landing's "your plan", a training's ticked set), where it is
#     the light --card-good-strong (checked below, passes); the line stays so
#     a green button put on the page is not a surprise.
HERS = {
    # the gold on its tint: the light page's, the dark theme's and a card's inset rows
    "light: --warn on --warn-soft over --bg is 4.06:1",
    "dark: --warn on --warn-soft over --surface-2 is 4.25:1",
    "light: --card-warn on --card-warn-soft over --card-surface-2 is 4.25:1",
    "dark: --card-warn on --card-warn-soft over --card-surface-2 is 4.25:1",
    # the light indigo (the dark theme's, a card's) on its tint over an inset row
    "dark: --admin on --admin-soft over --surface-2 is 4.17:1",
    "light: --card-admin on --card-admin-soft over --card-surface-2 is 4.17:1",
    "dark: --card-admin on --card-admin-soft over --card-surface-2 is 4.17:1",
    # the buttons into a member's account under the pointer
    "light: --admin on .act-kao:hover over --bg is 3.73:1",
    "dark: --admin on .act-kao:hover over --surface is 4.17:1",
    "light: --card-admin on .act-kao:hover over --card-bg is 4.03:1",
    "dark: --card-admin on .act-kao:hover over --card-bg is 4.17:1",
    # a green button's hover on the light PAGE (none stands there)
    "light: --good-ink on --good-strong is 1.59:1",
}


def test_every_colour_used_as_text_is_readable_in_both_themes():
    """4.5:1 or better: each text colour on the three greys, the ones that
    stand on their own tint there too, and a filled control's words on it,
    at rest and under the pointer. Since 7.12.2026 also the designer's two
    new inks (the headings' grey, the alert's), and inside a card: in the
    light theme a card is dark blue (--card-bg), its text the inner set,
    each on the card's three grounds, and the number on the calendars'
    deep green; in the dark theme the inner set is the page's own. What is
    under it is exactly HERS, the designer's values the owner keeps."""
    low = []
    for theme, t in (("light", LIGHT), ("dark", DARK)):
        greys = {g: value(t, g) for g in ("bg", "surface", "surface-2")}

        def need(what: str, ink: str, ground) -> None:
            ratio = contrast(rgb(value(t, ink)), ground)
            if ratio < 4.5:
                low.append(f"{theme}: --{ink} {what} is {ratio:.2f}:1")

        def fifth(ink: str, ground: str):
            """color-mix(in srgb, <ink> 20%, transparent) over a ground: .act-kao:hover's."""
            return tuple(c * .2 + g * .8 for c, g in zip(rgb(value(t, ink)), rgb(value(t, ground))))

        for ink in ("text", "muted", "title-soft", "accent", "accent-strong", "accent-tint-ink", "alert-ink",
                    "good", "good-strong", "warn", "admin"):
            for name, grey in greys.items():
                need(f"on --{name}", ink, rgb(grey))
        for ink, tint in (("accent-tint-ink", "accent-dim"), ("warn", "warn-soft"), ("admin", "admin-soft")):
            for name, grey in greys.items():
                need(f"on --{tint} over --{name}", ink, over(value(t, tint), grey))
        # the admin's button under the pointer (.act-kao:hover): it stands on
        # the page or on a card, never on an inset row
        for name in ("bg", "surface"):
            need(f"on .act-kao:hover over --{name}", "admin", fifth("admin", name))
        need("on .act-kao:hover over --card-bg", "card-admin", fifth("card-admin", "card-bg"))
        for ink, fill in (("accent-ink", "accent-fill"), ("accent-ink", "accent-fill-hover"),
                          ("good-ink", "good-fill"), ("good-ink", "good-strong"), ("good-ink", "card-good-strong"),
                          ("admin-ink", "admin-fill")):
            need(f"on --{fill}", ink, rgb(value(t, fill)))
        # the card inside (her KARTICA IZNUTRA)
        for ink in ("card-text", "card-muted", "card-title-soft", "card-good", "card-good-strong", "card-warn",
                    "card-admin"):
            for ground in ("card-bg", "card-surface", "card-surface-2"):
                need(f"on --{ground}", ink, rgb(value(t, ground)))
        for ink, tint in (("card-warn", "card-warn-soft"), ("card-admin", "card-admin-soft")):
            for ground in ("card-bg", "card-surface", "card-surface-2"):
                need(f"on --{tint} over --{ground}", ink, over(value(t, tint), value(t, ground)))
        need("on --good-deep", "card-text", rgb(value(t, "good-deep")))   # her layer: the calendars' number on it
    assert sorted(low) == sorted(HERS), (sorted(set(low) - HERS), sorted(HERS - set(low)))


def test_an_email_and_the_offline_page_hold_the_same_red():
    """Neither can read a CSS variable, so each has --accent-fill as a hex:
    a new red is changed in these two as well. Since 5.12.2026 the email is
    the app's light look (mailer._page), so each of its colours is a light
    token's value, the card's edge included, and it writes no other hex."""
    from qmt import mailer as m

    assert m.RED == LIGHT["accent-fill"]
    assert (m.RED_TEXT, m.INK, m.MUTED) == (LIGHT["accent"], LIGHT["text"], LIGHT["muted"])
    assert (m.GROUND, m.CARD, m.INSET, m.LINE) == (LIGHT["bg"], LIGHT["surface"], LIGHT["surface-2"], LIGHT["line"])
    assert m.EDGE == LIGHT["card-line"]
    source = (ROOT / "mailer.py").read_text(encoding="utf-8")
    named = {m.RED, m.RED_TEXT, m.INK, m.MUTED, m.GROUND, m.CARD, m.INSET, m.LINE, m.EDGE}
    assert set(re.findall(r"#[0-9a-f]{6}\b", source)) - {"#ffffff"} <= named
    offline = (ROOT / "web" / "static" / "sw.js").read_text(encoding="utf-8")
    assert re.findall(r"button\{[^}]*?background:(#[0-9a-f]{6})", offline) == [LIGHT["accent-fill"]]


def test_no_page_has_a_colour_of_its_own():
    """Outside base.html's two blocks of tokens a template writes greys,
    black and white alone (the dark bar, what lies over a photo): a red, a
    green, a gold or an indigo is a token, so it changes everywhere at
    once."""
    tokens = [BASE[BASE.index(':root, [data-theme="light"] {'):BASE.index("/* Compat aliases")]]
    found = []
    # (and the designer's layer, _dizajn.css, since 7.12.2026: a template too)
    for path in sorted((ROOT / "web" / "templates").glob("*.html")) + [ROOT / "web" / "templates" / "_dizajn.css"]:
        text = path.read_text(encoding="utf-8")
        if path.name == "base.html":
            text = text.replace(tokens[0], "")
        text = re.sub(r"\{#.*?#\}|/\*.*?\*/", "", text, flags=re.S)
        literals = re.findall(r"[:\s,(](#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3}))(?=[\s;,)\"'])", text)
        literals += re.findall(r"rgba?\([0-9][^)]*\)", text)
        found += [f"{path.name}: {v}" for v in literals if max(rgb(v)) - min(rgb(v)) > 8]
    assert not found, found
