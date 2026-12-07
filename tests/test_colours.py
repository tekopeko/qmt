"""The app's colours live in one place: base.html's tokens, one value a theme.

The owner, 1.12.2026: "They are too bright. We need a softer tones of red,
green and all colors […] Are the colors in the code hardcoded at random
places or do we have a colors file?", and of six sets on a page of his own
"the calm red with matched other colors palette". Since 7.12.2026 the set
is the designer's (her template's sections 1-2: the Carmine for what is
filled; in her first round Sanzo Wada's combination 245 with dark cards on
a blue-grey page, in her second, the same day, a white page and white cards
in a grey edge); inside a card the --card-* inner set holds. Here: her set,
that every colour used as text is readable (WCAG AA, 4.5:1) where the app
puts it, in both themes and inside a card, that the places which cannot
read a CSS variable hold the same colours, and that no page has a colour of
its own.
"""
from __future__ import annotations

import json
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
    the calm red #c8403a and its three until then. Her second round the
    same day (the owner: "It is basically going back to previous color
    schemes"): a white page and white cards in the logo's grey edge, a
    dark-grey bar in both themes, a near-black dark theme, a lighter gold
    on the light page."""
    assert LIGHT["accent-fill"] == DARK["accent-fill"] == "#a62c37"
    assert (DARK["good"], DARK["warn"]) == ("#a9bb57", "#e3a650")
    assert LIGHT["admin-fill"] == DARK["admin-fill"] == "#5d61a3"
    assert (LIGHT["bg"], LIGHT["card-bg"], LIGHT["warn"], DARK["bg"]) == ("#ffffff", "#ffffff", "#915300", "#161616")
    assert LIGHT["card-line"] == DARK["card-line"] == "#666666"
    assert LIGHT["bar-bg"] == DARK["bar-bg"] == "rgba(43, 43, 43, .94)"
    assert set(LIGHT) == set(DARK)                        # no colour in one theme alone


def test_her_second_rounds_three_tokens_and_a_cards_colour_scheme():
    """Her second round's three new tokens (7.12.2026), in both themes:
    --card-scheme, a card's color-scheme (its inputs, sliders, a date
    field's calendar) light or dark as its ground is, which her layer's
    card rule now reads ("dark" was fixed there while the light theme's
    cards were dark blue); --good-deep-ink, the calendars' number on the
    deep green, and --good-fill-hover, the green buttons' hover, each a
    token of its own where the layer read the card's text and --good-strong,
    which a light card makes dark (measured above). No rule of the layer
    paints the card's text colour any more but the card rule's own --text."""
    for name in ("card-scheme", "good-deep-ink", "good-fill-hover"):
        assert name in LIGHT and name in DARK, name
    for t, scheme in ((LIGHT, "light"), (DARK, "dark")):
        assert t["card-scheme"] == scheme
        assert (luminance(rgb(value(t, "card-bg"))) > .18) == (scheme == "light")   # as the card's ground is
    layer = (ROOT / "web" / "templates" / "_dizajn.css").read_text(encoding="utf-8")
    rule = re.search(r"^\.card, \.auth-card, [^{]*\{(.*?)\}", layer, re.S | re.M).group(1)
    assert "color-scheme: var(--card-scheme);" in rule
    assert "color-scheme: dark" not in layer
    assert re.sub(r"/\*.*?\*/", "", layer, flags=re.S).count("var(--card-text)") == 1     # the card rule's --text
    assert re.search(r"\.pl-done\[aria-pressed=\"true\"\]:hover, \.offer \.owned:hover \{\s*background: var\(--good-fill-hover\);",
                     layer)


# The designer's own values that are under 4.5:1 where the app puts them, kept
# as she wrote them. For half of 7.12.2026 three of her inks were a shade
# stronger and two hovers had tokens of their own, so that every line here
# passed; the owner, shown them beside hers: "Revert all changes of colors you
# made from heres. Make it exceptions if the colors fail the tests." Each line
# is the check's own words with its ratio: a value of hers that changes leaves
# its line unmatched, or adds one, and the test says which.
# None since her second round (7.12.2026). Her first round's eleven (the gold
# and the light indigo on their tints, 4.06 to 4.25:1; the buttons into a
# member's account under the pointer, 3.73 to 4.17:1) pass on her new greys
# (4.54 and 4.64:1 at the least, 4.78:1). The twelfth, the dark ink on
# --good-strong (1.59:1 on the light page, which her section 5 still lists
# as "no page shows it"), is no pair the app draws any more: her layer gives
# the green buttons' hover a token of its own, --good-fill-hover, measured
# below. Her two red headings under it ("prije svega", "Napredna razina",
# --accent-fill as text: 2.62 and 2.24:1 in the dark theme) are her layer's
# rules, not a token's pair: the audit's baseline holds the one it sees.
HERS: set[str] = set()


def test_every_colour_used_as_text_is_readable_in_both_themes():
    """4.5:1 or better: each text colour on the three greys, the ones that
    stand on their own tint there too, and a filled control's words on it,
    at rest and under the pointer. Since 7.12.2026 also the designer's two
    new inks (the headings' grey, the alert's), and inside a card: its text
    the inner set, each on the card's three grounds (in the light theme a
    dark-blue card in her first round, a white one in her second; in the
    dark theme the page's own), and the number on the calendars' deep green
    (--good-deep-ink since her second round). What is under it is exactly
    HERS, the designer's values the owner keeps."""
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
        # a green button's hover: --good-fill-hover since her second round,
        # in a card or not (her layer; --good-strong, a card's --card-good-strong, until then)
        for ink, fill in (("accent-ink", "accent-fill"), ("accent-ink", "accent-fill-hover"),
                          ("good-ink", "good-fill"), ("good-ink", "good-fill-hover"),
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
        need("on --good-deep", "good-deep-ink", rgb(value(t, "good-deep")))   # her layer: the calendars' number on it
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


def test_the_places_without_variables_hold_the_tokens_greys():
    """The rest of what cannot read a variable (the designer's second
    round, 7.12.2026, moved every one): the offline page is the dark
    theme's ground, text and grey; the manifest's background the dark
    ground; its theme colour and the theme-color meta the bar's grey made
    solid (one in both themes); the email's card shadow the light theme's
    --shadow."""
    from qmt import mailer as m

    offline = (ROOT / "web" / "static" / "sw.js").read_text(encoding="utf-8")
    assert re.search(r"body\{background:(#[0-9a-f]{6});color:(#[0-9a-f]{6});", offline).groups() == (DARK["bg"], DARK["text"])
    assert re.findall(r"\bp\{color:(#[0-9a-f]{6});", offline) == [DARK["muted"]]
    bar = "#" + "".join(f"{round(c):02x}" for c in rgb(LIGHT["bar-bg"]))
    assert LIGHT["bar-bg"] == DARK["bar-bg"]
    manifest = json.loads((ROOT / "web" / "static" / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert (manifest["theme_color"], manifest["background_color"]) == (bar, DARK["bg"])
    assert re.findall(r'<meta name="theme-color" content="(#[0-9a-f]{6})">', BASE) == [bar]
    assert m.SHADOW == LIGHT["shadow"].replace(", ", ",")


# Google's own colours (7.12.2026, logging in with Google): its "G" mark, the
# gradient "super G" its sign-in branding guidelines require
# (developers.google.com/identity/branding-guidelines: the mark unmodified),
# as Google's own button SVG draws it: its mask's fill, its four blurred
# ellipses' fills and the stops of its conic gradient, in the one template
# that draws the button. Google's rule, not the app's palette: no token holds
# them, no theme changes them, and no other template may use them. (The
# button's own fill, stroke and words, Google's values too, are greys and white.)
GOOGLE_G = {"_google_button.html": {
    "#3186FF", "#E94FFF", "#FF4641", "#FF5B8B",
    "rgba(0, 165, 183, 1)", "rgba(108, 196, 0, 1)", "rgba(14, 188, 95, 1)", "rgba(253, 70, 65, 1)",
    "rgba(255, 106, 43, 1)", "rgba(255, 204, 0, 1)", "rgba(255, 211, 20, 1)", "rgba(255, 70, 65, 1)",
    "rgba(49, 134, 255, 1)"}}


def test_no_page_has_a_colour_of_its_own():
    """Outside base.html's two blocks of tokens a template writes greys,
    black and white alone (the dark bar, what lies over a photo): a red, a
    green, a gold or an indigo is a token, so it changes everywhere at
    once. Since 7.12.2026 an SVG's own colour (fill="#…", stroke="#…") is
    read too, and Google's "G" is the one exception (GOOGLE_G)."""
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
        literals += re.findall(r'\b(?:fill|stroke)="(#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3}))"', text)
        found += [f"{path.name}: {v}" for v in literals
                  if max(rgb(v)) - min(rgb(v)) > 8 and v not in GOOGLE_G.get(path.name, ())]
    assert not found, found
    # the exception holds exactly what the mark draws with: a colour it no
    # longer uses goes from the list
    google = re.sub(r"\{#.*?#\}", "", (ROOT / "web" / "templates" / "_google_button.html").read_text(encoding="utf-8"),
                    flags=re.S)
    drawn = set(re.findall(r'fill="(#[0-9A-Fa-f]{6})"', google)) | set(re.findall(r"rgba?\([0-9][^)]*\)", google))
    assert drawn == GOOGLE_G["_google_button.html"]
