# QMT design tokens (generated from base.html — do not edit by hand)

_Regenerated 2026-12-07 by scripts/extract_tokens.py_

| token | light | dark | note |
|---|---|---|---|
| `--bg` | `#ffffff` | `#161616` | the page: white |
| `--surface` | `#ffffff` | `#242424` | the ground of inputs and of boxes on the page (inside a card: --card-surface) |
| `--surface-2` | `#f0f0f0` | `#303030` | the inset grey: chips, rows, a secondary button's ground |
| `--line` | `#d4d4d4` | `#3d3d3d` | hairlines and edges: dividers, an input's edge |
| `--text` | `#1f1f1f` | `#f2f2f2` | the text: a near-black |
| `--title-soft` | `#666666` | `#c4c4c4` | the headings' grey, the whole app (the logo's grey): her layer's heading rule |
| `--muted` | `#555555` | `#b3b3b3` | secondary text: notes, dates, descriptions (a neutral grey) |
| `--accent` | `#8a2330` | `var(--text)` | red as TEXT: links, words picked out (the Carmine darkened for text) |
| `--accent-fill` | `#a62c37` | `#a62c37` | red as a FILL: the main button, under white ink (the Carmine) |
| `--accent-fill-hover` | `#8c2330` | `#8c2330` | that fill under the pointer |
| `--accent-strong` | `#7a1d29` | `#ff9ba0` | a stronger red: a link's hover, the lapsed status |
| `--accent-tint-ink` | `#7a1d29` | `var(--text)` | red text ON --accent-dim (chips, quiet buttons): the stronger red keeps AA on the tint |
| `--alert-ink` | `var(--accent-strong)` | `var(--text)` | an error's words, a lapsed plan's and a full termin's state: beside her dark-red mark (her layer) |
| `--accent-ink` | `#ffffff` | `#ffffff` | text ON the red fill |
| `--accent-dim` | `rgba(166, 44, 55, .10)` | `rgba(166, 44, 55, .35)` | the soft red ground: quiet buttons, what is chosen |
| `--accent-dim-hover` | `rgba(166, 44, 55, .18)` | `rgba(166, 44, 55, .50)` | that ground under the pointer: a little stronger, never a solid red |
| `--good` | `#434f0e` | `#a9bb57` | green as text: "you have this", success, filled (the Oil Green, dark) |
| `--good-ink` | `#16200a` | `#121a05` | text ON the green fill: dark, the Oil Green is light |
| `--good-fill` | `#819238` | `#819238` | the green fill of a button (the Oil Green) |
| `--good-fill-hover` | `#9fb24c` | `#9fb24c` | that fill under the pointer, under --good-ink (her second round, 7.12.2026: the green buttons' hover, her layer; --good-strong until then, a dark text green on the light page and now in a light card) |
| `--good-deep` | `#2f6b3a` | `#2f6b3a` | the calendars' deep green FILL (Raspored: a plan runs; Karton: a training written) under its white number, --good-deep-ink. The owner's forest green (7.12.2026, his picker's "Šumska": "the green color in the calendars to šumska … but leave the green color on other uses like the one the designer chose"); her #5f7025 until then |
| `--good-deep-ink` | `#ffffff` | `#ffffff` | the number on that fill in the calendars (her second round: --card-text until then, which a light card makes dark) |
| `--good-strong` | `#384308` | `#9fb24c` | a stronger green: the active status |
| `--warn` | `#915300` | `#e3a650` | gold: absence, caution ("Nisam bio/la", pain); warmer, so it never reads as the olive green. Hers, lighter in her second round (#6e4000 in her first) |
| `--warn-soft` | `rgba(145, 83, 0, .12)` | `rgba(227, 166, 80, .15)` | its tint |
| `--st-active` | `var(--good-strong)` | `var(--good)` | a plan of his runs: green |
| `--st-grace` | `var(--warn)` | `var(--warn)` | a payment of his is due, the grace week: gold |
| `--st-lapsed` | `var(--alert-ink)` | `var(--alert-ink)` | he had a plan and none runs |
| `--st-none` | `var(--muted)` | `var(--muted)` | he never had a plan: grey |
| `--admin` | `#404484` | `#a7abea` | the admin's indigo, as text |
| `--admin-soft` | `#dfe1f1` | `rgba(167, 171, 234, .14)` | its tint (the buttons into a member's account): solid and light, so its text reads the same on any ground |
| `--admin-fill` | `#5d61a3` | `#5d61a3` | the indigo fill |
| `--admin-ink` | `#ffffff` | `#ffffff` | text ON the admin's fill |
| `--shadow` | `0 1px 2px rgba(0, 0, 0, .10), 0 8px 24px rgba(0, 0, 0, .12)` | `0 1px 2px rgba(0, 0, 0, .50), 0 8px 24px rgba(0, 0, 0, .45)` | the soft shadow (cards, menus) |
| `--shadow-btn` | `0 2px 10px rgba(166, 44, 55, .24)` | `0 2px 10px rgba(166, 44, 55, .30)` | the glow under the main red button |
| `--bar-bg` | `rgba(43, 43, 43, .94)` | `rgba(43, 43, 43, .94)` | THE TOP BAR's ground: a dark grey, nearly solid (her layer's .topbar) |
| `--bar-menu-bg` | `rgba(43, 43, 43, .97)` | `rgba(43, 43, 43, .97)` | the bar's drawer on a phone (the ☰'s), the bar's colours |
| `--card-bg` | `#ffffff` | `var(--surface)` | the ground of a CARD, a dialog, a menu: white (its text dark: the inner set below) |
| `--card-radius` | `20px` | `20px` | its corners |
| `--card-line` | `#666666` | `#666666` | its edge's colour: the logo's grey, both themes |
| `--card-edge-w` | `2px` | `2px` | the edge's thickness, every side |
| `--card-edge-top-w` | `2px` | `2px` | …the top's, which may be thicker |
| `--card-edge-style` | `solid` | `solid` | solid, dashed or double |
| `--card-ring` | `0 0 0` | `0 0 0` | a shadow in the edge's colour: "4px 4px 0" offset, "inset 0 0 0 2px" a ring, "0 0 0" none |
| `--card-soft` | `var(--shadow)` | `var(--shadow)` | a soft shadow besides: var(--shadow), or "0 0 #0000" none |
| `--card-scheme` | `light` | `dark` | the color-scheme inside a card (its inputs, sliders, a date field's calendar): light or dark, as its ground is; her layer's card rule sets it (her second round: "dark" was fixed there until then) |
| `--card-text` | `#1f1f1f` | `var(--text)` | the text in a card |
| `--card-title-soft` | `#666666` | `var(--title-soft)` | a grey heading in a card |
| `--card-muted` | `#555555` | `var(--muted)` | secondary text in a card |
| `--card-ground` | `#f5f5f5` | `var(--bg)` | the deepest ground in a card |
| `--card-surface` | `#ffffff` | `var(--surface)` | inputs and secondary buttons in a card: the card's white |
| `--card-surface-2` | `#f0f0f0` | `var(--surface-2)` | chips and rows in a card |
| `--card-divider` | `#d4d4d4` | `var(--line)` | hairlines in a card, an input's edge |
| `--card-accent` | `var(--accent)` | `var(--accent)` | red text in a card: the page's dark red (white on her first round's dark card) |
| `--card-accent-strong` | `var(--accent-strong)` | `var(--accent-strong)` | the stronger red in a card: the page's |
| `--card-accent-tint-ink` | `var(--accent-tint-ink)` | `var(--accent-tint-ink)` | text on the red tint in a card (chips, quiet buttons): the page's |
| `--card-alert-ink` | `var(--alert-ink)` | `var(--alert-ink)` | an error, a lapsed or a full state in a card: the page's strong red, beside the dark-red mark |
| `--card-accent-dim` | `var(--accent-dim)` | `var(--accent-dim)` | the soft red ground in a card: the page's |
| `--card-accent-dim-hover` | `var(--accent-dim-hover)` | `var(--accent-dim-hover)` | that ground under the pointer (a little stronger) |
| `--card-good` | `var(--good)` | `var(--good)` | green as text in a card |
| `--card-good-strong` | `var(--good-strong)` | `var(--good-strong)` | the stronger green in a card |
| `--card-warn` | `var(--warn)` | `var(--warn)` | gold in a card: the page's |
| `--card-warn-soft` | `var(--warn-soft)` | `var(--warn-soft)` | its tint |
| `--card-admin` | `var(--admin)` | `var(--admin)` | indigo as text in a card: the page's |
| `--card-admin-soft` | `var(--admin-soft)` | `var(--admin-soft)` | its tint |

## Fonts and the text's size

- `--font-display`: `"Barlow Condensed", "PT Sans", system-ui, sans-serif`
- `--font-body`: `"Barlow", system-ui, sans-serif`
- `--text-size`: `19px`

## Loaded weights

- Barlow Condensed 600/700/800 (display, uppercase)  ·  Barlow 400/500/600/700/800 (body); the root's size is --text-size (the designer's layer's html rule, 7.12.2026)
