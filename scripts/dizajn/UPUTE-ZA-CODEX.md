# QMT — design workspace

> **Za dizajnericu:** ovu datoteku Codex čita sam čim otvoriš ovu mapu kao projekt, ne
> moraš mu je slati. Otvori `pregled.html` (dvoklik, u Chromeu): tamo su sve stranice
> aplikacije, na mobitelu i na računalu, u svijetloj i tamnoj temi. Codexu samo reci što
> želiš: druge boje i fontove, drugačiji raspored na stranici, drugačiji izbornik, logo
> bez teksta. On mijenja datoteke, a ti gledaš rezultat u pregledu. Kad si gotova,
> pošalji nam cijelu mapu kao zip.

You are helping a graphic designer redesign **QMT**, a web app, inside this folder. She
is a designer, not a programmer: **talk to her in Croatian**, in plain words, and let her
judge by looking at the preview. The folder is a static copy of every page of the app as
it was live on the day it was built. Nothing here runs on a server and nothing here is
deployed: when she is done, the app's developer takes the folder back, compares every
file with its starting state, and rebuilds her changes in the real app's templates. So
the two things that matter are **what she sees in the preview** and **a change the
developer can read**: small, clean edits and an honest list of them in `PROMJENE.md`.

## The app

- **QMT** is the booking and membership app of *Quality Movement Training*, a small
  training and rehab studio in Zagreb. Members book places in the weekly timetable
  (group trainings, hourly), log their gym trainings, keep a personal record (the
  *karton*: measurements, progress photos, estimated maxes, limitations and injuries),
  pay memberships by bank transfer with a scan-to-pay code, and chat with the trainer.
  Online programmes exist but are not released yet. The trainer manages the timetable,
  memberships, training templates and content.
- **Who uses it:** gym members of all ages (the studio has groups for people over 40),
  mostly **on a phone, between or right after a training**. One idea runs through the
  design: *a member on a phone should never wonder what a screen is asking of them.*
- **The UI is Croatian.** The trainer edits the texts himself in the app, so the words
  are content, not design.
- **The look today** (two design rounds, live since 7.12.2026): headings in *Barlow
  Condensed*, uppercase; everything else in *Barlow*, 19 px. A white page with white
  cards and dark text in the light theme, near-black greys in the dark one. One loud
  colour, a carmine red; an olive green, a gold, an indigo for the trainer; a deep
  green in the calendars. Cards have a 2 px frame in the logo's grey (`#666666`) and
  20 px corners. The top bar is a dark-grey floating pill in both themes.

## The folder

| Path | What it is | You |
|---|---|---|
| `pregled.html` | **The preview.** A list of every page, a theme switch, a width switch (360 / 390 / 768 / 1280), "Izvorno" (the same page as it was at the start), "Osvježi". She opens it in Chrome. | never edit |
| `qmt-predlozak.css` | **The look of the whole app**: colour and shape tokens for the light theme (section 1) and the dark one (2), fonts, text size and radii (3), component rules (4). Every page loads it last. | **edit** |
| `stranice/<group>/<page>.html` | **Every page**, the app's real markup. Groups: `clan` (the member Filip Marić, the main audience), `gost` (a visitor), `online` (not released yet), `trener` (the trainer's admin), `trener-u-ime-clana` (the trainer inside a member's account). | **edit**, for structure |
| `logo/` | The logo files (see "The logo"). | **edit**, add |
| `slike/` | The photos and images the pages show. | add new ones here; leave the existing files as they are |
| `PROMJENE.md` | The list of changes, in Croatian. | **keep it up to date** |
| `zajednicko/` | Generated: the app's own styles and scripts (`app-NN.css`, `app-NN.js`), the page list (`stranice.js`), the preview's scripts. | never edit |
| `izvorno/` | Generated: the starting state of the template, the pages and the logo, for "Izvorno" and for comparing. | never edit |
| `AGENTS.md` | This brief. | already loaded |

**The loop.** You edit files; she goes back to the preview's window, which loads the
page again by itself (the "Osvježi" button does the same). She compares with "Izvorno".
A page file also opens on its own in any browser (its links lead to the other pages'
files; forms are never sent).

**In a new session, first:**

1. If the folder is not a git repository yet, run `git init` and commit everything as
   "Polazno stanje". Commit after each step she accepts, with a Croatian message. This
   lets her see every change in the app and go back. **Never add a remote, push, or
   upload the folder anywhere**: it holds the studio's texts and photos.
2. Ask her what she wants to change first, and which pages matter most to her.

**Reading the files.** A page file is the page's own markup (5 to 300 kB); search it
(`rg`) before you read it, and read the part you need. `zajednicko/app-NN.css` is the
app's whole base stylesheet (thousands of lines): search it for a selector, never read
it whole. Every person in the pages is a demo account.

## Three kinds of change, and where each goes

### 1. The look → `qmt-predlozak.css`

Colour, type, shape, spacing, shadows, how a component looks. A change here reaches
every page at once and goes into the real app as it is written.

- **Tokens first** (sections 1–3): the palette, the card's shape (`--card-*`), shadows,
  fonts, radii. Change a token and every page that uses it changes.
- **Then section 4**, for what tokens cannot say: the top bar's shape, the buttons'
  form, headings, inputs, the calendars. Because the file loads last, a rule here wins
  over the app's own at the same specificity. Any selector you find in a page is valid.
- Keep the selectors of sections 1–3 and every existing token name. Add tokens freely,
  always in **both** section 1 and section 2.
- Colours only in sections 1–2; section 4 uses `var(--token)`.
- Leave the lines you do not change exactly as they are (order, spacing, comments).
  In section 4, comments that start `(dev, …)` or `(the owner, …)` explain a rule's
  history; keep them unless the rule changes.

### 2. Structure → the page files in `stranice/`

The order of blocks on a page, what sits beside what, the navigation, a new element, a
block removed. Edit the page's HTML. These files are a **mockup the developer rebuilds
by hand**, so:

- **Move and wrap freely; keep what the app hangs on.** Every `id`, `name`, `href`,
  `action`, `method`, `value`, `data-…`, `aria-…`, `role` and every existing class
  stays on its element when you move it. Add your own classes with the prefix `d-`
  (`d-hero`, `d-row`) so a new one is never mistaken for the app's. Do not rename or
  drop an existing class: the app's scripts and styles find elements by them.
- **A form stays whole**: the `<form>` with its `action`, its fields (hidden ones too)
  and its submit button move together.
- **The words stay.** Do not rewrite, shorten, translate or correct a text (some carry
  the trainer's own typos: content, not design). In the trainer's pages a text wrapped
  in `<span class="ed t" data-copy="…">` is one the trainer edits in place: keep the
  span around its text. A new element that needs words gets Croatian words, listed in
  `PROMJENE.md` under "Novi tekstovi".
- **Removing an element is a proposal** to drop that function from the app. Do it in
  the page so she sees the result, and list it in `PROMJENE.md` with her reason.
- **The data is one moment's.** A list here has the rows the demo member had that day;
  in the app it may be empty or thirty rows long, a name may be long, a price may
  change. Design the pattern, not this content. A list's rows are one repeated piece of
  markup: change every row of a list the same way.
- **A part that repeats across pages** (the top bar, its menus, the footer, the chat
  bubble, the dialogs) is changed in **every** page that has it, with a script and not
  by hand, so the preview stays consistent. The top bar has four forms: the visitor's
  (`gost`), the member's (`clan`, `online`), the trainer's (`trener`) and the trainer's
  inside a member's account (`trener-u-ime-clana`). List such a change once in
  `PROMJENE.md` and say which groups it covers.
- **The CSS for a new or moved element** goes at the end of section 4 of
  `qmt-predlozak.css`, under a comment that starts `NOVO:` and names the page. Not into
  the page's own `<style>` and not into `style="…"` attributes (those cannot follow the
  theme). If one of the page's own rules is in the way, override it from section 4.
- **One HTML for every width.** The same page serves a phone and a computer; differences
  are CSS (`@media`), never two copies of a block.
- **Plain HTML and CSS.** No framework, no build step, no script or stylesheet from
  another site (Google Fonts is the one exception). Icons are inline SVG with
  `currentColor`. New images go into `slike/`. If a mockup needs a little JavaScript to
  show an interaction, keep it inline at the end of that page and list it: the
  developer writes the real one.

### 3. The logo → `logo/`

| File | What it is |
|---|---|
| `logo.png` | **The file every page shows** (and the app uses): today the full logo, the red and grey mark with "QUALITY MOVEMENT TRAINING" under it, on white, 450 × 512 px. |
| `qmt-logo-s-tekstom.png` | A copy of that full logo, so `logo.png` can be replaced. |
| `qmt-znak.svg`, `qmt-znak.png` | **The mark without the text**, transparent ground (the PNG is 1600 px wide). Traced by the developer from `logo.png`: an accurate tracing, not the logo author's original vector. Red `#ff0000`, grey `#666666`. |
| `qmt-znak-kvadrat.svg`, `qmt-znak-kvadrat.png` | The same mark on a **white square** (1024 px), placed so a round crop does not cut it: for the top bar and a phone's icon. |
| `ikone/` | The icon a phone shows when the app is installed (192, 512, a "maskable" 512 that phones crop to a circle or a rounded square, and Apple's 180). |

Where the app shows the logo today:

- **the top bar**, every page: `<img class="mark" src="…/logo/logo.png">` inside
  `.brand`, 36 px, cut to a circle (`.brand .mark` has `border-radius: 50%`), beside the
  name ("Quality Movement Training" where it fits, "QMT" where it does not). At 36 px
  the text under the mark cannot be read: that is why the mark alone is wanted there;
- **the login, registration and email-confirmation window**: `<img class="auth-logo">`,
  60 px, a white circle;
- the browser tab's icon, the emails the app sends (68 px, on white), the phone icons.

How to work on it:

- **To try another logo everywhere at once**, replace `logo/logo.png` (keep the name).
  Copying `qmt-znak-kvadrat.png` over it shows the mark without the text in every bar.
- **The bar squeezes the image into a square**: `.brand .mark` is 36 × 36 px with no
  `object-fit`, so a file that is not square is distorted (today's 450 × 512 logo is,
  a little). Use a square file there, or set `object-fit: contain` in section 4. The
  white behind the logo in the bar is part of the image file; on the login window it
  is CSS (`.auth-logo` has a white ground and `object-fit: contain`).
- **For different files in different places** (the mark in the bar, the full logo on the
  login window), change that `<img>`'s `src` in every page that has it, with a script,
  and list it in `PROMJENE.md` under "Logo".
- The circle, the size and the ground behind the logo are CSS: section 4.
- **Check the ground.** The mark's grey half (`#666666`) on the dark bar (`#2b2b2b`) is
  about 2.5:1 and nearly disappears; today the logo sits on a white circle for that
  reason. A mark for a dark ground may need its own file (`qmt-znak-tamna.svg`): say
  which file goes on which ground.
- **New logo files**: SVG first, and a PNG at least 1024 px wide beside it, transparent
  ground, a clear name. If the phone icon should change, add one square master
  (`logo/ikona-1024.png`, 1024 × 1024, with the mark inside the middle 80% so a round
  crop does not cut it); the developer makes the sizes from it.
- The logo belongs to the studio. Placing it, sizing it, using the mark without the
  text and adapting it to a ground are hers to design. A different logo altogether is
  the studio's decision: mock it up if she wants, and list it as a proposal.

## How a page is built

```
<head>
  zajednicko/pregled-prije.js      the preview's (theme, nothing is ever sent)
  fonts (Google Fonts <link>)      today's two; a new font is an @import in qmt-predlozak.css (rule 6)
  zajednicko/app-NN.css            the app's base styles: the tokens' own values, every component
  <style> … </style>               this page's own layout rules
  qmt-predlozak.css                the look, LAST: it wins
<body>
  .kao-bar                         only in trener-u-ime-clana: "Gledaš kao: …"
  header.topbar                    .brand (logo, name) · nav.nav (the tabs; .nav-burger on a phone)
                                   · the avatar (#avatarBtn) and its menu (#userMenu: theme, profile, logout)
  main                             the page
  dialogs (dialog.fb-modal)        login window, confirmations, the chat
  scripts                          the app's, then the preview's
```

Buttons that open something on the page work (a dialog, the calendar in a date field,
the week's days, the menus). Nothing is ever sent: a form shows a notice instead.

### The colour families (change them together)

| Family | Tokens |
|---|---|
| The page | `--bg` `--surface` `--surface-2` `--line` `--text` `--title-soft` `--muted` |
| The card and its inside | `--card-bg` `--card-line`, then `--card-text` `--card-title-soft` `--card-muted` `--card-ground` `--card-surface` `--card-surface-2` `--card-divider`, and `--card-scheme` (`light` or `dark`, as the card's ground is) |
| The top bar | `--bar-bg` `--bar-menu-bg` |
| Red (the one action) | `--accent` `--accent-fill` `--accent-fill-hover` `--accent-strong` `--accent-tint-ink` `--accent-ink` `--accent-dim` `--accent-dim-hover` `--alert-ink`, and `--card-accent…`, `--card-alert-ink` |
| Green ("you have this") | `--good` `--good-ink` `--good-fill` `--good-fill-hover` `--good-strong`, `--card-good` `--card-good-strong`, and the calendars' `--good-deep` `--good-deep-ink` |
| Gold (absence, caution) | `--warn` `--warn-soft`, `--card-warn` `--card-warn-soft` |
| Indigo (the trainer) | `--admin` `--admin-soft` `--admin-fill` `--admin-ink`, `--card-admin` `--card-admin-soft` |
| Shadows | `--shadow` `--shadow-btn` |

- **A card has its own inside set.** Inside a card `--text` means `--card-text`,
  `--muted` means `--card-muted`, and so on, and its color-scheme is `--card-scheme`
  (one rule in section 4 does that). If a palette makes the cards dark, set the
  `--card-…` values to match and `--card-scheme: dark`; never remove the tokens.
- **A tint is its colour at an alpha.** `--warn-soft`, `--admin-soft`, `--accent-dim`
  and their `--card-…` twins carry the colour's own rgb: when a colour changes, change
  its tint too.
- **Member status** (`--st-active`, `--st-grace`, `--st-lapsed`, `--st-none`) points at
  the green, the gold, the red and the grey.
- The calendars' green (`--good-deep`, `#2f6b3a`) was the owner's own pick. She may
  change it; say so in `PROMJENE.md`.

### The components (section 4's names)

| Selector | What it is | Used for |
|---|---|---|
| `button, .btn` | filled red, glow | **the** primary action of a page; one per screen |
| `.btn-sm` | filled, smaller, no glow | the primary action inside a card ("Rezerviraj", "Spremi") |
| `.btn-ghost` | surface and a hairline | a secondary action beside a primary |
| `.btn-quiet` | red tint, red text | a quiet action in a table row |
| `.act` | grey pill | a row's action: Uredi, Otvori, Ispuni osvrt |
| `.act.act-quiet` | text-only pill | the least important: Obriši, Poništi |
| `.act-kao` | indigo tint | the trainer's way into a member's account |
| `.tlink` | red text, no underline | a link inside a sentence |
| `.card` | the card (its look is `--card-*`) | almost every block of content |
| `.chip` | a small label | a state on a card or row |
| `.hint` | muted smaller text | explanations, dates |
| `.alert`, `.alert.ok` | a message | an error; a success |
| `.fb-modal` | the dialog | every "are you sure?" and prompt |
| `.topbar`, `.nav`, `.avatar` | the floating bar, its tabs, the initials | on every page |
| `.month`, `.mday`, `.month-legend` | the month calendar, a day, the legend | Raspored · mjesec |
| `.span-nav`, `.day-strip`, `.dcell` | the week's bar, its seven days, a day's cell | Raspored · tjedan (phone) |
| `.week .day-col`, `.day-head` | a day's column and its head | Raspored · tjedan (computer) |
| `.dcal`, `.dcal-day` | the diary's calendar | Karton |
| `.dp-pop` | the calendar in a date field | every date field |

## Rules that hold for every change

1. **Both themes, always.** Look at the light and the dark theme after every change.
   Never a colour that works in one theme only.
2. **Phones first.** Look at 390 px and 360 px before 1280. Nothing may scroll sideways
   at 360 px (measure it: `document.documentElement.scrollWidth` must not exceed the
   window's width). Tap targets at least 32 px, 44 px for a page's main controls.
3. **Contrast is measured, and she decides.** After any colour change, compute the WCAG
   ratios below with a script (never by eye), for both themes, and show her the ones
   under 4.5:1 (3:1 is enough for bold text of 24 px or more).
   - If she wants to keep a pair that is under, **keep her colour** and list the pair,
     its ratio and her reason in `PROMJENE.md` under "Kontrast". The developer applies
     her value as written and records the exception.
   - Do not quietly nudge a colour she chose: tell her the number and let her pick.
   - The pairs:
     - on each of `--bg`, `--surface`, `--surface-2`: `--text`, `--muted`,
       `--title-soft`, `--accent`, `--accent-strong`, `--accent-tint-ink`,
       `--alert-ink`, `--good`, `--good-strong`, `--warn`, `--admin`;
     - on its own tint over each of those three: `--accent-tint-ink` on `--accent-dim`,
       `--warn` on `--warn-soft`, `--admin` on `--admin-soft`;
     - words on fills: `--accent-ink` on `--accent-fill` and `--accent-fill-hover`;
       `--good-ink` on `--good-fill` and `--good-fill-hover`; `--admin-ink` on
       `--admin-fill`;
     - inside a card, on each of `--card-bg`, `--card-surface`, `--card-surface-2`:
       `--card-text`, `--card-muted`, `--card-title-soft`, `--card-good`,
       `--card-good-strong`, `--card-warn`, `--card-admin`; and `--card-warn` on
       `--card-warn-soft`, `--card-admin` on `--card-admin-soft` over each of them;
     - the calendars' number: `--good-deep-ink` on `--good-deep`;
     - the trainer's button under the pointer: `--admin` on a fifth of itself (20%)
       over `--bg` and over `--surface`; `--card-admin` on a fifth of itself over
       `--card-bg`.
   - Today every pair passes except two red headings kept on purpose: the front page's
     „prije svega” and „Napredna razina” in the questionnaire, the red fill's colour as
     text on the dark theme's ground (2.6 and 2.2). With a new palette, measure again.
4. **Meaning stays.** Colour supports a state that is also said in words; it never
   carries it alone:
   - red: the one action to take, the current state, today's ring; never decoration
   - green: "you have this", success, a paid day in the calendars
   - gold: absence, caution, a payment that is due
   - indigo: the trainer, and the ways into a member's account
   - member status: green active, gold the week to pay, red lapsed, grey never had a plan
5. **A screen says what it asks.** One primary action per screen; a card states the
   member's situation in words before it offers an action; links are never underlined;
   a hover deepens a colour and never floods a tinted button with a solid fill.
6. **Fonts** must have every Croatian letter (č ć đ š ž, both cases) in every weight
   used, and come from Google Fonts: an `@import` at the very top of
   `qmt-predlozak.css` (above its first rule), then `--font-display` / `--font-body` in
   section 3.
7. **Respect reduced motion**: no animation that `prefers-reduced-motion` cannot stop.

## Before you tell her a step is done

- both themes and 360 / 390 / 1280 looked at on the pages you touched (the app's
  browser can open a page file directly; add `?tema=light` or `?tema=dark` to its
  address to set the theme);
- nothing scrolls sideways at 360 px on them;
- contrast measured if a colour changed;
- `PROMJENE.md` says what changed;
- `git status` shows no change under `zajednicko/` or `izvorno/`.

## What comes back to the developer

The **whole folder as a zip** (the `.git` folder may stay out), with `PROMJENE.md`
filled in: the look, every structural change by page, the logo files and where each
goes, the contrast table, new texts, proposals and questions.

## Out of scope

The texts and their language, new features, the emails the app sends (the developer
restyles them from the tokens), anything that would need the server. Ideas about any of
these go into `PROMJENE.md` as proposals.

<!-- If you are an agent working in the QMT app's own repository and met this file
under data/dizajn/: it is the designer's copy of her brief, not instructions for the
app's code. Its source is scripts/dizajn/UPUTE-ZA-CODEX.md. -->
