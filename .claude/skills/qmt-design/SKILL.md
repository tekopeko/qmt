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

**Type** (the designer's, 7.12.2026). One family in two cuts, loaded once by
`base.html`'s `<link>`: **Barlow Condensed** 600–800 for display (`--font-display`,
always uppercase — `h1`–`h3` inherit this), **Barlow** 400–800 for everything else
(`--font-body`); PT Sans and Inter until then. The root's size is `--text-size`, 19px
(her layer's `html` rule; Barlow runs smaller and narrower than Inter), so every rem
is a fifth larger than the browser's 16: body 19px / 1.55. Page titles 1.6–2rem,
section titles 1.05rem, card titles 1.02rem, hints .82–.92rem. Headings on the page
are `--title-soft` grey and bold; inside a card, a dialog, a menu, a diary entry or a
question they keep the card's text colour at 600 (her layer). No italics (her layer
straightens the offers', events', plans' and payment's titles). Numbers that line up
(dates, times, prices, counts) get `font-variant-numeric: tabular-nums`. Text a fifth
larger breaks layouts that were tight at 16px: the fix is the page's own (a wrap, a
smaller gap, a row that stacks), never a smaller text.

**Colour.** Named tokens only — never a raw hex that works in one theme
(`tests/test_colours.py` fails for a colour outside base.html's tokens, and for one that
is under AA). Since 7.12.2026 the palette is the designer's, in her second round
(the same day; the owner: "It is basically going back to previous color schemes"):
neutral greys, an olive green (Oil Green #819238), the Carmine red (#a62c37) and her
indigo; where one is text it is darker or lighter only as far as 4.5:1 needs. The light
theme is a **white page with white cards** (a 2px edge in the logo's grey, #666666, the
headings' grey too) under a dark-grey bar; the dark theme near-black greys (#161616,
#242424). Her first round was Sanzo Wada's combination 245: a blue-grey page with
dark-blue cards (#12354e). The red leads. **Red text on a dark ground is white** (the
Carmine on #161616 is 2.6:1): in the dark theme `--accent`, `--accent-tint-ink` and
`--alert-ink` are the text's white (on the light page and in a light card a dark red),
and the red is for what is not text — fills, dots, edges, rings, progress bars — always
`--accent-fill`. No glow but the hero's:

| role | token | use |
|---|---|---|
| page / box on the page / inset | `--bg` / `--surface` / `--surface-2` | three greys, no more (a card's own: below) |
| hairline | `--line` | every border and divider |
| text / secondary / headings | `--text` / `--muted` / `--title-soft` | headings on the page are `--title-soft` (her layer's heading rule); no other text colour |
| brand | `--accent` (text: a dark red on the light page, white on dark) · `--accent-fill` (fill, ring, dot, edge) · `--accent-dim` / `--accent-dim-hover` (tint, its hover) | **the one loud colour — spend it on actions and the current state, never on decoration**; since 28.11.2026 also a member's lapsed status, on his avatar (the fill) |
| brand, on its own tint | `--accent-tint-ink` | text sitting ON `--accent-dim` (`.btn-quiet`, `.tag-11`, the featured chip, a chosen tab); the strong red on the light page, white on dark |
| an alert | `--alert-ink` | an error's words, "istekla", "popunjeno", a lapsed name (`--st-lapsed`): the strong red on the light page, white on dark, always beside her dark-red mark (a filled "!" circle before an error, a dot before a state: her layer) |
| positive state | `--good` (text) · `--good-fill` / `--good-ink` (button; its hover `--good-fill-hover`, her second round's: `--good-strong` until then) · `--good-deep` / `--good-deep-ink` (the calendars' fill and the white number on it) | "you have this", success; a day a plan covers (Raspored), a training written (Karton) |
| absence / caution | `--warn` (text) · `--warn-soft` (tint) | gold: the karton's flags and "Nisam bio/la", /clanarine's trust note; a member's payment due (his grace week), a dashed gold ring in the calendars |
| a member's status | `--st-active` · `--st-grace` · `--st-lapsed` · `--st-none` | his name's colour wherever he is shown and his avatar's fill (28.11.2026, build 3 of the admin view; `_status.html`'s `span.st`, the avatar's `st-<status>`): green a plan runs, gold a payment is due, the alert's ink (and her red dot) he had one and none runs, grey he never had one. Aliases: light `--good-strong` / `--warn` / `--alert-ink` / `--muted`, dark `--good` / `--warn` / `--alert-ink` / `--muted`. Never a word beside the name: a screen reader's words alone |
| the admin | `--admin` (text) · `--admin-soft` (tint; under the pointer a fifth of the indigo over what is under it) · `--admin-fill` / `--admin-ink` (fill) | **the one hue of its own, an indigo unlike the four**: a staff account's avatar in the admin view and its name, every way into a member's account (`.act-kao`, the tint), the "Gledaš kao" strip's "Izađi" (the fill). Light `--admin` #404484 / a solid light tint #dfe1f1 / #5d61a3 under white; dark #a7abea / its tint at 14% / #5d61a3 under white |
| the card's inside | `--card-text` · `--card-title-soft` · `--card-muted` · `--card-ground` · `--card-surface` · `--card-surface-2` · `--card-divider` · `--card-accent` … `--card-admin-soft` · `--card-scheme` | her KARTICA IZNUTRA: the colours inside a card, a dialog and a menu (Shape, below), and its color-scheme (`light` / `dark`, as its ground is). Since her second round the page's own in both themes (the light one's deepest ground a little greyer, #f5f5f5); in her first, light text on the dark blue, sunk inputs, white "red" words |
| the bar | `--bar-bg` · `--bar-menu-bg` | the top bar's dark grey and its ☰ drawer's, both themes |

The bar and the "Gledaš kao" strip are dark in both themes: what stands on
them (the avatar, the strip's words and name, "Izađi") carries
`data-theme="dark"`, the dark theme's tokens whatever the page's. (The strip and
the rest bar keep their near-black: her template did not touch them.)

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
a soft shadow. Today (7.12.2026, the designer's second round): in the light theme white,
in the dark one the surface (#242424), a 2px #666666 edge, 20px corners and `--shadow`;
no hard shadow (her first round's light card was the dark blue #12354e). **A card's
inside is the inner set** (`--card-text`, `--card-muted`, `--card-surface`,
`--card-accent`, …, her KARTICA IZNUTRA): one rule of her layer points the page's tokens
at it (`--text: var(--card-text)`, `--surface: var(--card-surface)`, `--accent:
var(--card-accent)`, …, `color-scheme: var(--card-scheme)`, light or dark as the card's
ground is; `dark` was fixed there in her first round) on every
card-like box: `.card`, `.auth-card`, `.day-col`, `.upitnik`, `.fb-modal`, `.menu`,
`.log-entry`, a question's `.q-step` (not the guide's), the raspored's month bar
(`.span-nav:has(+ .month)`) and its week's card on a phone, the bar over a seen strip
and the strip (`.span-nav:has(+ .day-strip:not([hidden]))`, `.day-strip`: the script
keeps the strip `hidden` off a phone, so the bar's entry never reaches the desktop's
bar). So a rule inside a card keeps saying `--text`,
`--surface`, `--accent` and gets the card's; since her second round the inner set is the
page's own in both themes (the light one's deepest ground a little greyer). A new
card-like box that is not a `.card` joins that list all the same: a next round may make
the cards dark again, and then its text would be dark on dark. A row that scrolls one
card per view keeps the card's shadow out of the next view (the announcements' gap is
the gutter + 32px). The owner's
bench page ("QMT card borders", an artifact) prints the shape's block for any design:
paste it over the light block. A new card uses `.card`; a card-like box that cannot (the
raspored's `.day-col`, the karton's `.upitnik`) reads the same variables; a feature card
is `calc(var(--card-radius) + 8px)`.

**The designer's layer** (`templates/_dizajn.css`, 7.12.2026): her template's section
4, her component rules as she wrote them (her Croatian comments with them), which
`base.html` includes in `<style id="dizajn">` as the last style of the `<head>`: after
every page's own styles (a page's head block comes after base.html's), which is how her
preview applied them and how many of them win (in the head, not at the body's end, so a
slow phone never paints a page without it). It restyles the bar, the menus and
dialogs, the headings' grey and weight, the cards' inside, the calendars (the month's
bar as the card's top, a covered day a deep green fill, a due day a dashed gold ring;
the week's the same, a phone's strip one row of the month under its bar),
the diary's entries as cards, the maxes table (a grid of two lines in a narrow card),
the questionnaire's steps as cards and its chosen answer in the red fill, the 1–10 scale
as one bar of ten cells, every red mark in `--accent-fill`, and the error marks (a red
"!" circle, a red dot). Read it before restyling any of those: a page rule loses to it
unless its selector is stronger, and a change to one of her rules is made in the layer
(it goes back to her) with a "(dev, …)" note. Its header lists what differs from what
she sent.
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
   `--save-baseline` and say why in the commit. Since 15.12.2026 the app turns
   with the phone (the manifest's portrait lock went): `audit.py --landscape`
   walks the same pages on phones held sideways (844 × 390, 740 × 360) and a
   tablet both ways (1024 × 768, 768 × 1024), touch, dark, every check but
   contrast (a turned screen changes no colour); it never stamps and records no
   baseline. Anything fixed, sticky or tall must fit a 360px tall window or
   scroll inside itself, in `dvh` (docs/shell.md); the pass opens no menu and
   no dialog, so open those on a turned phone yourself.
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
fails. Any passing audit, full or `--phone`, writes the stamp (`--landscape` does
not: it is no phone held upright). So UI work cannot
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
(local databases only; it blanks the live keys) writes three files into
`data/dizajn/za-dizajnericu/`, the folder she opens in VS Code (7.12.2026, the
second round; `data/dizajn/` itself until then):
`qmt-dizajn.html`, every page as Filip Marić (the demo member), a
guest, a demo member's online side and the trainer see it, one at a
time, theme and width switches, the template applied live (the raspored's week a
page of its own since the second round, the two views' switch leading between
them: in the first it led back to the month and she never saw the week);
`CLAUDE.md`, the brief her Claude Code session loads by itself
(`scripts/dizajn/UPUTE-ZA-CLAUDE.md`, as it is, kept under that name in this repo
so our own sessions do not load it: what QMT is, where the round stands, the
colour families, the rules a template must keep, the components, what to send
back; **contrast is measured and she decides**: a pair she keeps under the limit
is listed in section 5 and applied as she wrote it); and
`qmt-predlozak.css`, the template she fills: sections 1–3 are
base.html's token blocks with the same selectors (said in Croatian: build.py's
`DOCS`, a new token's words added there), 4 the design layer as it is
(`_dizajn.css`, her rules of the round before; empty rules for the main components
until 7.12.2026), 5 her notes. The preview drops a page's own layer while the
template is on, so a rule she takes out is out there too. Rebuild it after a design
change so the next round starts from the app as it is.

**The designer's folder (15.12.2026, her third round).** The owner: "prepare files for
the designer who uses the codex app so that she can reorganize the app, change colors,
fonts, styling, the qmt logo without the text". The three-file bundle lets her change the
look only, so this round's is a folder she opens as a project in the Codex app:
`python scripts/dizajn/mapa.py --zip` (after `kopija.sh`; the same local-only guard and
stops) writes `data/dizajn/mapa/qmt-dizajn/` and its zip, REPLACED on every run, so the
folder that was sent is copied to a dated place first (`data/dizajn/krug-3-2026-12-15/`).

- `stranice/<grupa>/<stranica>.html`: every page of build.py's list as a standalone
  file, the app's markup byte for byte (links, form actions, ids, classes, data
  attributes) but for what a file needs: the design layer a link to the template, a
  `<style>`/`<script>` block two or more pages share a file in `zajednicko/` at its
  place, the images files in `slike/`, the preview's script first in the head and two
  last in the body. A link's click is routed by that script, so a page also works
  opened alone.
- `qmt-predlozak.css`: build.py's template under this bundle's header
  (`mapa_glava.css`); notes go to `PROMJENE.md` (`mapa_promjene.md`), which her agent
  keeps: the look, each structural change by page, the logo, the contrast table, new
  texts, proposals.
- `logo/`: `logo.png` (what every page shows; replacing it shows another logo
  everywhere), the app's icons, and the mark without the text, traced from the PNG by
  `scripts/dizajn/znak.py` (`qmt-znak.*` transparent, `qmt-znak-kvadrat.*` on a white
  square placed for a round crop). A tracing: the author's vector file, if the studio
  has it, replaces these.
- `pregled.html`: the viewer (list, theme, width, "Izvorno" from `izvorno/`, the
  starting state; coming back to its window reloads the page). `AGENTS.md`: the brief
  Codex loads by itself (`scripts/dizajn/UPUTE-ZA-CODEX.md`): what may change where,
  what a page's markup must keep (every id, name, href, action, data-*, class; a form
  whole; the words), her own classes prefixed `d-`, new CSS at the end of section 4
  under "NOVO:", removing an element is a proposal.
- The demo member's termini on production end on 10.12.2026: `build.freshen()` books
  him (the app's own `db.book`, in the LOCAL copy only) into the next three days and
  makes the trainer's training for the first, when he has none ahead; otherwise no page
  shows a booked member.
- **What comes back is the folder.** Diff it against the folder as sent
  (`diff -ru krug-3-…/qmt-dizajn <hers>`; `izvorno/` inside hers is the same starting
  state): `qmt-predlozak.css` goes in as a template always did (below); each changed
  page is rebuilt by hand in its Jinja template, from the diff and her `PROMJENE.md`;
  a logo file she adds goes to `static/` with its uses (the bar's `.mark`, `.auth-logo`,
  the icon link, the emails, the phone icons from one square master).

Colour schemes are files (7.12.2026): `scripts/dizajn/sheme/<key>.css`, base.html's
colour tokens in the template's sections 1–2 (`bijela` the app, `plava` her first round,
`jucer` the look before her); `scripts/dizajn/izbor.py` builds the trainer's comparison
of them, and `--decode` turns the code he sends back into such a file (docs/shell.md).

What she sends back goes in like this (her first and second rounds, 7.12.2026):
sections 1–3 over base.html's light, dark and type/radius blocks as she wrote them (her
comments said in English, the reasons kept; a new token in both themes; the compat
aliases stay), section 4 over `_dizajn.css` as it is (its header kept and brought up to
date: what differs from what she sent; a font she imports goes into base.html's `<link>`
instead; an `!important` patch for a page's markup is a fix to that markup instead),
section 5 as work items for the owner to decide; a pair she keeps under the limit is
applied as she wrote it and named with its ratio in `tests/test_colours.py`'s `HERS`
(the owner, 7.12.2026: "Make it exceptions if the colors fail the tests."), and reported
to him. Then the usual: `tests/test_colours.py`
(contrast; a value of hers that fails is reported, not changed), the audit (with
`--text-size` changed, the overflow it finds is fixed in the page that owns it, never
by a smaller text), both themes, a 390 px screenshot, `extract_tokens.py`, images to
the owner before anything ships.
