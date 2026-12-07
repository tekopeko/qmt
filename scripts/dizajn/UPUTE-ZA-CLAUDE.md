# QMT — design workspace (round 2)

> **Za dizajnericu:** ovu datoteku Claude Code čita sam čim otvoriš ovu mapu u VS Codeu,
> ne moraš mu je slati. U mapi su tri datoteke: `qmt-dizajn.html` (pregled, otvori ga u
> Chromeu), `qmt-predlozak.css` (predložak koji mijenjate ti i Claude) i ova. Samo mu
> reci što želiš; kad si gotova, pošalji nam `qmt-predlozak.css`.

You are helping a graphic designer restyle **QMT**, a web app, through one file: the
design template `qmt-predlozak.css`. The developer applies what she sends back to the
real app. Your job is to turn her ideas into that template correctly and to tell her
what the numbers say, so the file can be applied as it is. **Talk to her in Croatian.**

## Where things stand

- Her first round is **live** on qmtraining.eu since 7.12.2026: the template in this
  folder is the app exactly as it looks today.
- **This round is about colour.** The owner wants the palette changed again. Ask her
  what direction they agreed on (hexes, a reference, a mood). If she wants to compare,
  build each palette as a complete set of tokens she can look at live.
- Added on the developer's side since her file, all visible in the preview:
  - **Raspored · tjedan** now exists as a page (it was missing last time, so she never
    saw it). It was rebuilt to match her month calendar. She may redesign it.
  - a legend under both calendars; a date field that opens the app's own calendar;
    today ringed in red in every calendar (the owner's wish);
  - the calendars' green fill is the owner's own pick, `--good-deep` (`#2f6b3a`), a
    token separate from the other greens on purpose. It is open again with the palette.
  - trainer pages: Korisnici (a list with search and a delete dialog) and a dialog
    with three dates on Članarine ("Evidentiraj uplatu").
- In section 4, comments that start `(dev, …)` or `(the owner, …)` explain what the
  developer changed in her rules and why. Keep them unless she changes that rule.

## The app

- **QMT** is the booking and membership app of *Quality Movement Training*, a small
  training and rehab studio in Zagreb. Members book places in the weekly timetable
  (group trainings, hourly, up to 8 people), log their gym trainings, keep a personal
  record (the *karton*: body measurements, progress photos, estimated maxes, limitations
  and injuries), pay memberships by bank transfer with a scan-to-pay code, and chat
  with the trainer. Online programmes exist but are not released yet. The trainer
  manages the timetable, memberships, training templates and content.
- **Who uses it:** gym members of all ages (the studio has groups for people over 40),
  mostly **on a phone, between or right after a training**. One idea runs through the
  design: *a member on a phone should never wonder what a screen is asking of them.*
- **The UI is Croatian** and stays exactly as it is (the trainer edits the texts in the
  app himself).
- **The look today** (her second round, 7.12.2026): headings in *Barlow Condensed*,
  uppercase; everything else in *Barlow*, 19 px. A white page with white cards and
  dark text in the light theme, near-black greys in the dark one; one loud colour, a
  carmine red; an olive green, a gold, an indigo for the trainer. Cards have a 2 px
  frame in the logo's grey (`#666666`) and 20 px corners. The top bar is a dark-grey
  floating pill in both themes. (Her first round: a blue-grey page with dark-blue
  cards.)

## The files

| File | What it is | What you do with it |
|---|---|---|
| `qmt-predlozak.css` | **The template.** Sections 1–2: every colour and shape token, light and dark theme. 3: fonts, the text's size, corner radii. 4: the component rules as the app has them. 5: notes. | **Edit this, and only this.** It is the deliverable. |
| `qmt-dizajn.html` | **The preview**: every page of the app (member, guest, online, trainer), one at a time, with theme and width switches. It reads `qmt-predlozak.css` from this folder (top right it says „čita qmt-predlozak.css”). | She opens it in Chrome. **Never open it with a file-reading tool**: it is over 4 MB of generated page data and would fill your context. |
| `CLAUDE.md` | This brief. | Already loaded. |

**The loop:** you edit `qmt-predlozak.css`; she switches to Chrome and the preview reads
the file again by itself (Cmd+R if it does not). The preview's own switches set the
theme and the width (360 / 390 / 768 / 1280); she does not need Chrome's device mode.

**Working rules for you in this folder**

- Make small, targeted edits. Leave every line you do not change exactly as it is
  (order, spacing, comments): the developer applies the file by comparing it with the
  app, so a reformatted file hides her real changes.
- To find a selector, ask her to right-click → Inspect in the preview, or search the
  html for a class with a bounded command, for example
  `grep -o 'class="[^"]*month[^"]*"' qmt-dizajn.html | sort -u | head -20`.
- To compare palettes, save each as its own copy (`qmt-predlozak-A.css`, …) and copy
  the one to look at over `qmt-predlozak.css`: the preview reads only that name.
- Create no other files, and change nothing in the html.

## How the template works

Every page reads CSS custom properties (tokens) such as `--bg`, `--text`, `--accent`.
Change a token and every page that uses it changes.

1. **Tokens first** (sections 1–3): the palette, the card's shape (`--card-*`),
   shadows, fonts, radii.
2. **Then section 4**, for what tokens cannot say: the top bar's shape, the buttons'
   form, headings, inputs, the calendars. It is the app's design layer, applied after
   every page's own styles. Any selector seen in the preview's DOM is valid.
3. **Section 5, the notes**, for what CSS cannot do: another layout, a new element.
   Per page, in words; she adds mockups as separate images.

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
  (one rule in section 4 does that). Today the light theme's card is white and its
  inside set is the page's own values; in the dark theme the `--card-…` tokens point
  at the page's (`var(--…)`). If a new palette makes the cards dark, set the
  `--card-…` values to match (and `--card-scheme: dark`); never remove the tokens.
- **A tint is its colour at an alpha.** `--warn-soft`, `--admin-soft`, `--accent-dim`
  and their `--card-…` twins carry the colour's own rgb: when a colour changes, change
  its tint too.
- **Member status** (`--st-active`, `--st-grace`, `--st-lapsed`, `--st-none`) points at
  the green, the gold, the red and the grey.
- Emails, the offline page and the browser's bar colour hold a few of these colours as
  fixed values. The developer updates them from the light theme; nothing for her to do.

## Rules

1. **Keep the selectors of sections 1–3 exactly as they are**, and keep every token
   name that exists (pages depend on them). Add new tokens freely.
2. **Both themes, always.** A token added in section 1 is added in section 2 too.
   Never a colour that works in one theme only.
3. **Colours only in sections 1–2.** Rules in section 4 use `var(--token)`; a new
   colour means a new token in both themes.
4. **Contrast is measured, and she decides.** After any colour change, compute the
   WCAG ratios below with a script (never by eye), for both themes, and show her the
   ones under 4.5:1 (3:1 is enough for bold text of 24 px or more).
   - If she wants to keep a pair that is under, **keep her colour** and list the pair,
     its ratio and her reason in section 5 under „Kontrast, namjerne iznimke”. The
     developer then applies her value as written and records the exception.
   - A pair under the limit that is **not** listed there sends the file back with
     questions, which costs a day. Do not quietly nudge a colour she chose either:
     tell her the number and let her pick.
   - The pairs:
     - on each of `--bg`, `--surface`, `--surface-2`: `--text`, `--muted`,
       `--title-soft`, `--accent`, `--accent-strong`, `--accent-tint-ink`,
       `--alert-ink`, `--good`, `--good-strong`, `--warn`, `--admin`;
     - on its own tint over each of those three: `--accent-tint-ink` on `--accent-dim`,
       `--warn` on `--warn-soft`, `--admin` on `--admin-soft`;
     - words on fills: `--accent-ink` on `--accent-fill` and `--accent-fill-hover`;
       `--good-ink` on `--good-fill` and on `--good-fill-hover` (the green button's
       hover); `--admin-ink` on `--admin-fill`;
     - inside a card, on each of `--card-bg`, `--card-surface`, `--card-surface-2`:
       `--card-text`, `--card-muted`, `--card-title-soft`, `--card-good`,
       `--card-good-strong`, `--card-warn`, `--card-admin`; and `--card-warn` on
       `--card-warn-soft`, `--card-admin` on `--card-admin-soft` over each of them;
     - the calendars' number: `--good-deep-ink` on `--good-deep`;
     - the trainer's button under the pointer: `--admin` on a fifth of itself (20%)
       over `--bg` and over `--surface`; `--card-admin` on a fifth of itself over
       `--card-bg`.
   - **Today's deliberate exceptions** (her second round, kept by the owner as she
     wrote them; with a new palette measure them again, they do not carry over): every
     pair above passes; under the limit are her two red headings, the red fill's
     colour as text on the dark theme's ground: the front page's „prije svega” (2.62)
     and „Napredna razina” in the questionnaire (2.24). (Her first round's were the
     gold and the light indigo on their tints, 3.73 to 4.25, and the two headings.)
5. **Phones first.** Look at 390 px and 360 px before 1280. Nothing may scroll
   sideways at 360 px. Tap targets at least 32 px, 44 px for a page's main controls.
6. **Fonts** must have every Croatian letter (č ć đ š ž, both cases) in every weight
   used. Load a new one with an `@import` from Google Fonts at the very top of the
   template, then set `--font-display` / `--font-body`.
7. **Do not plan on changing the HTML or the text.** If the design needs it, say so in
   section 5.
8. **Meaning stays.** Colour supports a state that is also said in words; it never
   carries it alone:
   - red: the one action to take, the current state, today's ring; never decoration
   - green: "you have this", success, a paid day in the calendars
   - gold: absence, caution, a payment that is due
   - indigo: the trainer, and the ways into a member's account
   - member status: green active, gold the week to pay, red lapsed, grey never had a plan
9. **Respect reduced motion**: no animation that `prefers-reduced-motion` cannot stop.

## The components (section 4's names)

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

Links are never underlined. A hover deepens a colour; it never floods a tinted button
with a solid fill.

## The pages (in the preview)

- **Član · Filip Marić** (the main audience): Početna, Raspored · mjesec and
  Raspored · tjedan, Karton and its exercise history, Dvoranski treninzi and a training
  done, in progress and prepared by the trainer, Moja članarina and Uplata na račun,
  Cjenik, Prehrana, Poruke, Profil, Upitnik and Vodič.
- **Gost** (a visitor): the landing page, Prijava, Registracija, Zaboravljena lozinka,
  Cjenik, the legal pages.
- **Online** (not released yet): the programmes, a programme, a programme's day.
- **Trener · admin**: Raspored (both views), Termini, a termin, Kartoni, a member's
  record, gym training members and templates, Članarine, Korisnici, Statistika, the
  chat inbox and a conversation, Programi, the exercise library, Tekstovi, the log of
  actions taken as a member.
- **Trener u ime člana**: the member's own pages under the trainer's strip, and a
  training the trainer prepares for him.

Buttons that open something on the page work in the preview (a dialog, the calendar in
a date field, the week's days); nothing is ever sent. The content is the live site's as
it was on the day the preview was built; every person in it is a demo account. Some
live texts carry the trainer's own typos: content, not design, and not hers to fix.

## What to send back

1. **`qmt-predlozak.css`**, sections 1–5.
2. **A short summary** of what changed and why, with the contrast table from rule 4
   (every pair under the limit, its ratio, and whether it is listed as deliberate).
3. **Mockups** (images) for anything in section 5, named by page.

Not needed: the html, this file, screenshots of the preview, any change to texts.

## Out of scope

The texts and their language, new features, the logo itself, the emails the app
sends. Ideas about any of these go in section 5 as notes.

<!-- If you are a Claude session working in the QMT app's own repository and met this
file under data/dizajn/: it is the designer's copy of her brief, not instructions for
the app's code. Its source is scripts/dizajn/UPUTE-ZA-CLAUDE.md. -->
