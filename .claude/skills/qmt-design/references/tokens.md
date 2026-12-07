# QMT design tokens (generated from base.html — do not edit by hand)

_Regenerated 2026-12-07 by scripts/extract_tokens.py_

| token | light | dark | note |
|---|---|---|---|
| `--bg` | `#b8c2ca` | `#0e2738` | the page: the dark blue at 30% over white (her softer #c1cad1 is 26%, a stronger #b3bec6 32%; both pass) |
| `--surface` | `#ffffff` | `#163245` | the ground of inputs and of boxes on the page (inside a card: --card-surface) |
| `--surface-2` | `#eef1f3` | `#1f3b4e` | the inset grey: chips, rows, a secondary button's ground |
| `--line` | `#dee3e6` | `#2b475a` | hairlines and edges: dividers, an input's edge |
| `--text` | `#1a272e` | `#eef2f3` | the text: a very dark Slate |
| `--title-soft` | `#34454c` | `#b3c1c7` | the headings' grey, the whole app (the Slate): her layer's heading rule |
| `--muted` | `#3c4a52` | `#a3b2b9` | secondary text: notes, dates, descriptions (Slate) |
| `--accent` | `#8a2330` | `var(--text)` | red as TEXT: links, words picked out (the Carmine darkened for the blue-grey ground) |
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
| `--good-fill-hover` | `#9fb24c` | `#9fb24c` | that fill under the pointer: LIGHTER, its ink is dark (dev, 7.12.2026: the hover was --good-strong, in her set a dark text green, 1.59:1 under the dark ink) |
| `--good-deep` | `#2f6b3a` | `#2f6b3a` | the calendars' deep green FILL (Raspored: a plan runs; Karton: a training written) under a white number (5.67:1). The owner's forest green (7.12.2026, his picker's "Šumska": "the green color in the calendars to šumska … but leave the green color on other uses like the one the designer chose"); her #5f7025 until then |
| `--good-strong` | `#384308` | `#9fb24c` | a stronger green: the active status |
| `--warn` | `#5f3700` | `#e7b166` | gold: absence, caution ("Nisam bio/la", pain); warmer, so it never reads as the olive green (dev, 7.12.2026: her #6e4000 a shade darker, its hue kept: 4.06:1 on its tint over the page, 4.72 now) |
| `--warn-soft` | `rgba(95, 55, 0, .13)` | `rgba(231, 177, 102, .15)` | its tint |
| `--st-active` | `var(--good-strong)` | `var(--good)` | a plan of his runs: green |
| `--st-grace` | `var(--warn)` | `var(--warn)` | a payment of his is due, the grace week: gold |
| `--st-lapsed` | `var(--alert-ink)` | `var(--alert-ink)` | he had a plan and none runs |
| `--st-none` | `var(--muted)` | `var(--muted)` | he never had a plan: grey |
| `--admin` | `#404484` | `#b3b7ed` | the admin's indigo, as text |
| `--admin-soft` | `#dfe1f1` | `rgba(179, 183, 237, .14)` | its tint (the buttons into a member's account): solid and light, so its text passes on the blue page too |
| `--admin-soft-hover` | `#cfd2ea` | `rgba(179, 183, 237, .20)` | that tint under the pointer: solid too (dev, 7.12.2026: a fifth of the indigo over the blue page was 3.73:1) |
| `--admin-fill` | `#5d61a3` | `#5d61a3` | the indigo fill |
| `--admin-ink` | `#ffffff` | `#ffffff` | text ON the admin's fill |
| `--shadow` | `0 1px 2px rgba(18, 53, 78, .10), 0 8px 24px rgba(18, 53, 78, .12)` | `0 1px 2px rgba(2, 9, 14, .45), 0 8px 24px rgba(2, 9, 14, .40)` | the soft shadow (cards, menus), in the dark blue's tone |
| `--shadow-btn` | `0 2px 10px rgba(166, 44, 55, .24)` | `0 2px 10px rgba(166, 44, 55, .30)` | the glow under the main red button |
| `--bar-bg` | `rgba(18, 53, 78, .94)` | `rgba(18, 53, 78, .94)` | THE TOP BAR's ground: the dark blue, nearly solid (her layer's .topbar) |
| `--bar-menu-bg` | `rgba(18, 53, 78, .97)` | `rgba(18, 53, 78, .97)` | the bar's drawer on a phone (the ☰'s), the bar's colours |
| `--card-bg` | `#12354e` | `var(--surface)` | the ground of a CARD, a dialog, a menu: the palette's dark blue (its text light: the inner set below) |
| `--card-radius` | `20px` | `20px` | its corners |
| `--card-line` | `#42596a` | `#42596a` | its edge's colour (the dark theme's) |
| `--card-edge-w` | `2px` | `2px` | the edge's thickness, every side |
| `--card-edge-top-w` | `2px` | `2px` | …the top's, which may be thicker |
| `--card-edge-style` | `solid` | `solid` | solid, dashed or double |
| `--card-ring` | `0 0 0` | `0 0 0` | a shadow in the edge's colour: "4px 4px 0" offset, "inset 0 0 0 2px" a ring, "0 0 0" none |
| `--card-soft` | `var(--shadow)` | `var(--shadow)` | a soft shadow besides: var(--shadow), or "0 0 #0000" none |
| `--card-text` | `#eef2f3` | `var(--text)` | the text in a card |
| `--card-title-soft` | `#b3c1c7` | `var(--title-soft)` | a grey heading in a card |
| `--card-muted` | `#a3b2b9` | `var(--muted)` | secondary text in a card |
| `--card-ground` | `#0e2738` | `var(--bg)` | the deepest ground in a card |
| `--card-surface` | `#0e2738` | `var(--surface)` | inputs and secondary buttons in a card: sunk, darker than the card |
| `--card-surface-2` | `#1f3b4e` | `var(--surface-2)` | chips and rows in a card |
| `--card-divider` | `#2b475a` | `var(--line)` | hairlines in a card, an input's edge |
| `--card-accent` | `var(--card-text)` | `var(--accent)` | "red" text in a card is WHITE: links, small headings (the dark red would not read on the dark card) |
| `--card-accent-strong` | `#ff9ba0` | `var(--accent-strong)` | a light red in a card: no longer used for text (the app has the token, so it stays) |
| `--card-accent-tint-ink` | `var(--card-text)` | `var(--accent-tint-ink)` | text on the dark-red tint in a card (chips, quiet buttons): white |
| `--card-alert-ink` | `var(--card-text)` | `var(--alert-ink)` | an error, a lapsed or a full state in a card: white, beside the dark-red mark |
| `--card-accent-dim` | `rgba(166, 44, 55, .35)` | `var(--accent-dim)` | the soft red ground in a card (a dark Carmine, as the button) |
| `--card-accent-dim-hover` | `rgba(166, 44, 55, .50)` | `var(--accent-dim-hover)` | that ground under the pointer (a little stronger) |
| `--card-good` | `#a9bb57` | `var(--good)` | green as text in a card |
| `--card-good-strong` | `#9fb24c` | `var(--good-strong)` | the stronger green in a card |
| `--card-warn` | `#e7b166` | `var(--warn)` | gold in a card (the dark theme's, as nudged there) |
| `--card-warn-soft` | `rgba(231, 177, 102, .15)` | `var(--warn-soft)` | its tint |
| `--card-admin` | `#b3b7ed` | `var(--admin)` | indigo as text in a card (the dark theme's, as nudged there) |
| `--card-admin-soft` | `rgba(179, 183, 237, .14)` | `var(--admin-soft)` | its tint |
| `--card-admin-soft-hover` | `rgba(179, 183, 237, .18)` | `var(--admin-soft-hover)` | that tint under the pointer (.18: at .20 the indigo was 4.4:1 on the card's blue) |

## Fonts and the text's size

- `--font-display`: `"Barlow Condensed", "PT Sans", system-ui, sans-serif`
- `--font-body`: `"Barlow", system-ui, sans-serif`
- `--text-size`: `19px`

## Loaded weights

- Barlow Condensed 600/700/800 (display, uppercase)  ·  Barlow 400/500/600/700/800 (body); the root's size is --text-size (the designer's layer's html rule, 7.12.2026)
