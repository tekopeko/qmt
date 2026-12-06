---
name: qmt-design
description: >-
  QMT's design system and UI review method — the one source for fonts, colours,
  buttons, cards, spacing, states, modals, and the phone-first verification every
  screen must pass. Use this skill for ANY change that touches what a user sees:
  editing a Jinja template or CSS in src/qmt/web/templates, adding a page, button,
  form, card, banner or modal, restyling anything, reviewing a screenshot the owner
  sent, making something "look more professional / consistent / cleaner", or
  comparing QMT to another app. Trigger even when the request is small ("just move
  this button", "change that colour") — consistency is exactly what small edits
  erode. Also use it when asked to audit, QA or test the UI on phone and desktop.
---

# QMT design

QMT is a small Croatian studio's booking app. Its look comes from the logo — red
on near-black — and from one idea: **a client on a phone, between two trainings,
should never wonder what a screen is asking of them.** Everything below serves
that. The system is already in the code; this skill exists so no change drifts
from it, and so every change is *measured* before it is called done.

Two references live next to this file. Read them when you touch the relevant area:

- `references/tokens.md` — every CSS token with its light and dark value.
  **Generated** from `base.html` by `scripts/extract_tokens.py`; never hand-edit it,
  regenerate it after a token change.
- `references/components.md` — the component catalog: which class to use for what,
  the exact hover/focus behaviour, and the page-level conventions (karton rows,
  pricing cards, calendar). Read before adding any control or card.
- `references/patterns.md` — patterns borrowed from stronger consumer apps
  (shapeclub.app, measured 25.9.2026): floating nav pill, login modal, install
  banner, photo cards with metadata chips, pricing tiers. Read when building
  something the app does not have yet.

## The system in one screen

**Type.** Two families, loaded once in `base.html`: **PT Sans 700** for display
(`--font-display`, always uppercase — `h1`–`h3` inherit this), **Inter** for
everything else (`--font-body`, weights 400–800). Body 16px / 1.55. Page titles
1.7–2rem, section titles 1.05rem, card titles 1.02rem, hints .82–.92rem. Numbers
that line up (dates, times, prices, counts) get `font-variant-numeric: tabular-nums`.

**Colour.** Named tokens only — never a raw hex that works in one theme
(`tests/test_colours.py` fails for a colour outside base.html's tokens, and for one that
is under AA). The palette is deliberately small, and since 1.12.2026 **soft**: the owner
found the old one too bright and chose the calm red (#c8403a) with the gold, green and
indigo that match it (the square on the painter's wheel), all three about half as strong,
so the red leads. No glow but the hero's:

| role | token | use |
|---|---|---|
| page / card / inset | `--bg` / `--surface` / `--surface-2` | three greys, no more |
| hairline | `--line` | every border and divider |
| text / secondary | `--text` / `--muted` | there is no third text colour |
| brand | `--accent` (text) · `--accent-fill` (button fill) · `--accent-dim` (tint) | **the one loud colour — spend it on actions and the current state, never on decoration**; since 28.11.2026 also a member's lapsed status, on his avatar and his name alone (below) |
| brand, on its own tint | `--accent-tint-ink` | accent-coloured text sitting ON `--accent-dim` (`.btn-quiet`, `.tag-11`, the featured chip): plain `--accent` measures 4.0–4.3:1 there, under AA |
| positive state | `--good` (text) · `--good-fill` / `--good-ink` (button) | "you have this", success |
| absence / caution | `--warn` (text) · `--warn-soft` (tint) | gold (until 1.12.2026 amber): the karton's flags and "Nisam bio/la", /clanarine's trust note (base tokens since 29.10.2026); since 28.11.2026 also a member's payment due (his grace week). No longer "someone else's account" (the strip, the buttons into a member's app: the admin's, below) |
| a member's status | `--st-active` · `--st-grace` · `--st-lapsed` · `--st-none` | his name's colour wherever he is shown and his avatar's fill (28.11.2026, build 3 of the admin view; `_status.html`'s `span.st`, the avatar's `st-<status>`): green a plan runs, amber a payment is due, red he had one and none runs, grey he never had one. Aliases, AA on all three greys in both themes: light `--good-strong` / `--warn` / `--accent-strong` / `--muted` (the strong ones clear the inset grey with more room), dark `--good` / `--warn` / `--accent-strong` / `--muted`. Never a word beside the name: a screen reader's words alone |
| the admin | `--admin` (text) · `--admin-soft` (tint) · `--admin-fill` / `--admin-ink` (fill) | **the one hue of its own, an indigo unlike the four**: a staff account's avatar in the admin view and its name, every way into a member's account (`.act-kao`, the tint), the "Gledaš kao" strip's "Izađi" (the fill). Light `--admin` #5a5e9a / its tint at 10% / #6d71af under white; dark #959adb / its tint at 14% / #6d71af under white |

The bar and the "Gledaš kao" strip are dark in both themes: what stands on
them (the avatar, the strip's words and name, "Izađi") carries
`data-theme="dark"`, the dark theme's tokens whatever the page's.

Both themes are first-class: every token has a dark and a light value, the page
pre-paints the saved theme, and a design that only looks right in one is wrong.

**Shape** (the Shape-club language, adopted 25.9.2026). Three radius tokens and
nothing in between: `--r-xl` 28px for hero-grade cards (service cards, pricing
plans, the upitnik block, the photo stage), `--r-lg` 20px for ordinary cards,
modals and the calendar's day columns, `--r-md` 12px for inputs and small rows.
**Every button is a pill** (999px) — `.btn`, `.btn-sm`, `.act`, the auth tabs. The
topbar is a floating dark-glass pill on every screen. **A card's look is the theme's
`--card-*` block in base.html and nothing else** (5.12.2026, the owner: "make it in
the code so that its simple to replace"): its ground, corners, edge colour, edge
widths (the top's apart), edge style, a ring or hard shadow in the edge's colour, and
a soft shadow. Today (6.12.2026, the bench's "Okvir"): a 2px edge, #a9a9a2 light
and #4d4d55 dark, 20px corners and `--shadow`; no hard shadow. A row that scrolls one
card per view keeps the card's shadow out of the next view (the announcements' gap
is the gutter + 32px). The owner's bench page ("QMT card borders", an
artifact) prints the block for any design: paste it over the light block. A new card
uses `.card`; a card-like box that cannot (the raspored's `.day-col`, the karton's
`.upitnik`) reads the same variables; a feature card is `calc(var(--card-radius) + 8px)`.
The red glow (`--shadow-btn`) is the **hero's voice only** — a small button inside
a card or table row carries no glow. State on a card is its **edge recoloured**
(`--card-edge: color-mix(in srgb, var(--good) 45%, var(--card-line))`, so its line and
its hard shadow change together — /moja-clanarina's `.plan-card` of a held plan,
profil `.mcard.active`, `.plan.featured` with the accent), never an inset bar: a
bar curves along a 28px corner and reads as a glitch. The 12px karton rows and the
calendar's `.sess.mine` keep their inset bar; the accent is never a decoration on
a card that carries no state.

**Rhythm.** Page padding `clamp(14px, 4vw, 40px)`, content max-width 1100px,
cards padded 16–24px (hero-grade cards 26px), 8/10/12/14/18/26px gaps. Every page
opens with a bare `<h1>` and one `.hint` sentence; `main > h1` and
`main > h1 + .hint` in `base.html` size them, so a page title never carries an
inline `style`. Related rows share one baseline:
when cards sit in a grid, reserve equal heights for variable text (`min-height`
on the copy block) and pin the footer with `margin-top: auto` so CTAs align across
the row — measured, not eyeballed.

## Buttons — pick by the question the row is asking

| class | shape | when |
|---|---|---|
| `.btn` | filled `--accent-fill` pill, glow | **the** primary action of a page or hero — one per screen |
| `.btn.btn-sm` | filled pill, smaller, **no glow** | the primary action inside a card ("Rezerviraj termin →", "Spremi") |
| `.btn-ghost` | surface + hairline | secondary action beside a primary |
| `.btn-quiet` | `--accent-dim` tint + accent text | a quiet accent action in a table row |
| `.act` | grey pill, 999px | the app's discrete row action — Uredi, Ispuni osvrt, Otvori raspored |
| `.act.act-quiet` | text-only pill | the least important action in a row — Obriši, Poništi, Upravljaj |
| `.tlink` | accent text, no underline | a link **inside a sentence**; never a pill mid-sentence |

Rules that came from real mistakes, keep them:

- **Same class → same look on `<a>` and `<button>`.** The base `button:hover` sets a
  red background; any custom class must declare its own hover background or a
  `<button>` goes red while the `<a>` beside it does not. `a.btn-sm`/`a.act` also
  need `text-decoration: none` explicitly.
- **No underlined links anywhere, resting or hovered.** Underlines read as
  unfinished. Standalone links become `.act` pills; in-sentence links are `.tlink`
  (colour shift on hover, no underline).
- **Hover deepens, never floods.** Tinted buttons get a stronger tint on hover
  (`color-mix`), not a solid fill — the amber "Nisam bio/la" once flooded solid and
  was called ugly within the hour.
- **Hover-only controls must stay reachable on touch.** Hide behind
  `@media (hover: hover)` only, and keep `:focus-within` as the keyboard path.
- **Removing anything a user wrote asks first.** Add `data-confirm`,
  `data-confirm-title`, `data-confirm-cta` to the form; `base.html` turns it into
  the styled dialog. No native `confirm()`.
- **Every row of actions shares one footprint** — same pill height, so right edges
  line up. Mixing a 31px pill with a 22px text button reads as misaligned even when
  the maths is right.
- **A text the owner can retype is a slot with a cap, not a limit (16.10.2026).**
  Public copy goes through `{{ c.t("key") }}`, registered in `src/qmt/copy.py`.
  The owner lifted the per-box limits so the copy is written first: every slot
  takes up to 2000 characters, line breaks included (`span.t`, `white-space:
  pre-line`), and nothing sizes a text to its box any more. The net is what
  remains: `overflow-wrap: anywhere` under every such text, so one long word
  never widens a page, and no `overflow: hidden` around it (the photo card's
  caption is the one clamp, on purpose). `tests/test_copy.py` proves only that,
  with 300-character texts and line breaks. A long text makes a tall box;
  fitting the boxes to the final copy is the design pass still to come.
- **Room that depends on content is a container question, not a window one.** The
  topbar pill is capped at 1100px, so "is the window wide?" says nothing about
  whether eight tabs and the full wordmark fit — the owner's avatar was pushed out
  of the pill on every large screen. Give the flexible part a slot that takes the
  leftover space and let it query that slot (`container-type: inline-size`), or
  count the items (`:has(> a:nth-of-type(7))`). The audit checks the pill: nothing
  in it may leave its padding or overlap.

## States must be said, not implied

A card or row always states which situation the user is in before offering an
action: *"✓ Tvoja pretplata — obnavlja se 4.10."*, *"Članarina vrijedi
do 8.1."*, *"Nemaš ovu članarinu"*, *"Nisam bio/la"*. Colour reinforces the
statement (green = have, grey = open, amber = absence, red = act) but never
carries it alone — a razina badge says "Razina 2 od 3" under its colour ramp.
The one exception is the owner's (28.11.2026): a member's status on his name
and his avatar is the colour alone ("no need for the extra word for the
status"), its words there for a screen reader only (`.st-sr`), and said in
words where it matters (/moja-clanarina's chip, the lists' plans line).
Only offer what the user can actually do: a guest never sees "Rezerviraj termin",
a plan-less client never sees a booking CTA, a subscribed client sees their own
tier named (Paket "12 treninga mjesečno") and only the other tiers offered. A
price is always the owner's text, a subscriber's too (18.10.2026).

## Modals and prompts

One styled `<dialog>` idiom (`.fb-modal`): hairline card, `--r-lg` radius, backdrop
`rgba(0,0,0,.55)`, `margin: auto` restored (the global reset kills it), close ✕
top-right, `autofocus` on the **primary** action so the first thing the user sees
is not a focus ring on the ✕. Two buttons max, primary on the right. Used for the
post-login osvrt prompt and every `data-confirm`.

## Phones are the primary device — verify, don't reason

Before calling any UI work done:

1. Run the dev server with the demo seed and execute
   `python .claude/skills/qmt-design/scripts/audit.py`. It walks every page as
   anon / client / owner, both themes at 1280px and 390px plus 360px in dark (the
   narrowest phone, where overflow shows first), and reports overflow,
   WCAG-AA contrast, tap targets under 32px, unlabelled controls, missing alt,
   order, and since 29.11.2026 a word cut in two (WORD BROKEN ACROSS LINES:
   in `main`, the dialogs and the fixed cards, each word of an element's own
   text, measured part by part at the places a word may break, after a
   hyphen, a slash or a soft hyphen, each part with its separator, so
   "sportsko-" | "medicinski" is no finding and a break inside a part is;
   a URL or an email address not measured, nor text that clamps its lines
   or cuts with an ellipsis, `-webkit-line-clamp` or `text-overflow:
   ellipsis` with `white-space: nowrap`, on it or an ancestor: that cut is
   deliberate and shows "…", the raspored's phone rows). The copy rule's
   `overflow-wrap: anywhere` keeps a long word from widening the page by
   breaking it, which no overflow measure sees: a Kružni set's labels read
   "PONAVLJAN / JA" on every phone until the owner's screenshot. A label in a
   column narrower than its longest word gets the short caption, never a
   broken word. Backgrounds are alpha-composited down to the page, so a chip on a 12%
   tint is measured against what it really sits on. It compares against
   `references/audit-baseline.json` — the findings already reviewed — and
   reports only what is **new**. Overflow must be 0 and new
   findings must be 0: fix them, or, after a deliberate review, re-record with
   `--save-baseline` and say why in the commit.
2. Take **one** Playwright screenshot per message (several large images in one
   session make later images unreadable) at the width that matters — usually
   390px — and look at it. Measure alignment with `getBoundingClientRect`, not by
   eye, when the question is "do these line up".
3. Touch targets: `@media (pointer: coarse)` grows `.btn-sm`/`.act`; keep new
   controls ≥32px on a coarse pointer.
4. Both themes. If a colour only exists in one `[data-theme]` block, it is a bug.
5. Text that sits on a photograph (chips, captions over an image) gets a
   `data-photo` attribute on its container: the audit counts it instead of
   scoring it, because no colour math can see the image. Keep such text white
   over a dark gradient (`.stage::after`) so it reads on any photo.

**The harness enforces the phone half.** A Stop hook
(`.claude/hooks/ui-audit-gate.sh`, wired in `.claude/settings.json`) fingerprints
the templates and static CSS/JS when a turn ends. If they differ from the last
stamped state it runs `audit.py --phone` (390px and 360px, touch, all three
roles, about half a minute) and blocks the stop with the findings when that
fails. Any passing audit, full or `--phone`, writes the stamp. So UI work cannot
be called done on files no phone check has seen. The hook measures; it does not
look, and the screenshot in step 2 is still yours.

## How to make a change

1. Read the relevant reference (tokens / components / patterns).
2. Reuse an existing class; add a page-level rule only for a shape the app does
   not have, and put it in that page's `{% block head %}` with a comment saying
   *why* it exists. Promote to `base.html` when a second page needs it.
3. Run the audit, screenshot 390px, fix, re-run.
4. If a token changed, `python .claude/skills/qmt-design/scripts/extract_tokens.py`.
5. Commit with the reason in the message — the codebase's comments and commits
   explain *why*, and future edits depend on that.

## The designer's bundle (6.12.2026)

The owner hired a graphic designer; she works on her own Claude session.
`sh scripts/dizajn/kopija.sh <box ip>` copies production's newest dump into a
local `qmt_dizajn` with every real person taken out (the live content, demo
people: the first bundle, built from the dev seed, showed texts the live site
never had, and the owner noticed at once); then `python scripts/dizajn/build.py`
(local databases only; it blanks the live keys) writes
`data/dizajn/qmt-dizajn.html`, every page as Filip Marić (the demo member), a
guest, a demo member's online side and the trainer see it, one at a
time, theme and width switches, the template applied live, and
`data/dizajn/UPUTE-ZA-CLAUDE.md`, the brief her Claude session reads first
(`scripts/dizajn/`'s, as it is: what QMT is, the rules a template must keep, the
components, what to send back), and
`data/dizajn/qmt-predlozak.css`, the template she fills: sections 1–3 are
base.html's token blocks with the same selectors (said in Croatian), 4 empty
rules for the main components (the app's selectors), 5 her notes. Rebuild it
after a design change so the next round starts from the app as it is.

What she sends back goes in like this: sections 1–3 over base.html's light,
dark and type/radius blocks (keep the reasons in the comments; a new token in
both themes), section 4's rules into base.html or the page that owns the
selector, section 5 as work items for the owner to decide. Then the usual:
`tests/test_colours.py` (contrast), the audit, both themes, a 390 px
screenshot, `extract_tokens.py`, images to the owner before anything ships.
