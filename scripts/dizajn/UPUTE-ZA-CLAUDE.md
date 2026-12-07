# QMT — design brief for Claude

> **Za dizajnericu:** ovu datoteku daj svom Claudeu na početku razgovora, zajedno s
> `qmt-predlozak.css` (i `qmt-dizajn.html` ako radiš u Claude Codeu). Napiši mu npr.
> „Pročitaj UPUTE-ZA-CLAUDE.md i pomozi mi s dizajnom.” Ti mu govoriš što želiš; on
> pazi na pravila ispod.

You are helping a graphic designer restyle **QMT**, a web app, through one file: the
design template `qmt-predlozak.css`. The developer applies what she sends back to the
real app. Your job is to turn her design ideas into that template correctly, and to
keep it within the rules below, so it can be applied as is.

## The app

- **QMT** is the booking and membership app of *Quality Movement Training*, a small
  training and rehab studio in Zagreb. Members book places in the weekly timetable
  (group trainings, hourly, up to 8 people), log their gym trainings, keep a personal
  record (the *karton*: body measurements, progress photos, estimated maxes, limitations
  and injuries), pay memberships by bank transfer with a scan-to-pay code, and chat
  with the trainer. Online programmes with a workout player exist but are not released
  yet. The trainer manages the timetable, memberships, training templates and content.
- **Who uses it:** gym members of all ages (the studio has groups for people over 40),
  mostly **on a phone, between or right after a training**. One idea runs through the
  whole design: *a member on a phone should never wonder what a screen is asking of
  them.*
- **The UI is Croatian** and stays exactly as it is (the trainer edits the texts in the
  app himself).
- **The brand:** the logo is red on near-black. Today (the designer's first round,
  7.12.2026): headings in *Barlow Condensed*, always uppercase; everything else in
  *Barlow*, 19 px; Sanzo Wada's combination 245 (a dark blue, a slate, an olive green,
  the carmine red): a blue-grey page with dark-blue cards in the light theme, a deep
  blue in the dark one; **one** loud colour, the red. Cards have a 2 px frame and
  20 px corners. The top bar is a dark-blue floating pill in both themes.

## The files

| File | What it is | What you do with it |
|---|---|---|
| `qmt-predlozak.css` | **The template.** Sections 1–2: every colour and shape token, light and dark theme. 3: fonts, the text's size and corner radii. 4: the component rules, the app's design layer as it is (her rules of the round before). 5: notes. | **Edit this, and only this.** It is the deliverable. |
| `qmt-dizajn.html` | **The preview**: every page of the app (member, guest, online, trainer), one at a time, theme and width switches. When `qmt-predlozak.css` lies in the same folder, the preview reads it from there (top right it says „čita qmt-predlozak.css”). | She opens it in Chrome. **Never edit or read it**: it is megabytes of generated page data. |
| `UPUTE-ZA-CLAUDE.md` | This brief. | Read it first. |

**The loop (VS Code / Claude Code, the three files in one folder):** you edit
`qmt-predlozak.css`; she switches to Chrome and the preview reads the file again by itself
(Cmd+R if it does not). Nothing else to copy or sync.

**Without file access** (a chat): reply with the **whole** template each round, in one
code block. With `qmt-predlozak.css` next to the preview, she saves your text into that
file; with the preview alone, she pastes it over everything in its **Predložak** panel.

## How the template works

Every page reads CSS custom properties (tokens) such as `--bg`, `--text`, `--accent`.
Change a token and every page that uses it changes. So:

1. **Start with the tokens** (sections 1–3). Most of a new look is here: the palette,
   the card's shape (`--card-*`), shadows, fonts, radii.
2. **Then section 4**, for what tokens cannot say: the top bar's shape, the buttons'
   form, headings' size or case, inputs. It holds the rules of the round before as the
   app has them (the app's design layer, applied after every page's own styles, as the
   preview applies it): change, add or remove rules there. Use the app's real
   selectors (the table below names the main ones; any selector seen in the preview's
   DOM is valid: right-click → Inspect).
3. **Section 5, the notes**, for what CSS cannot do: a different layout, a new element,
   a component that should work differently. Per page, in words; she adds mockups as
   separate images.

## Rules (the developer applies the template as is only if these hold)

1. **Keep the selectors of sections 1–3 exactly as they are**, and keep every token
   name that exists (pages depend on them). Add new tokens freely.
2. **Both themes, always.** A token added in section 1 is added in section 2 too, with
   a value that works on the dark ground. Never a colour that works in one theme only.
3. **Colours only in sections 1–2.** Rules in section 4 use `var(--token)`; a new
   colour means a new token in both themes.
4. **Contrast (WCAG AA, 4.5:1)**, in both themes, checked, not guessed: compute the
   ratios and list them in your summary.
   - Text tokens `--text`, `--muted`, `--accent`, `--accent-strong`, `--good`,
     `--good-strong`, `--warn`, `--st-active`, `--st-grace`, `--st-lapsed`, `--st-none`,
     `--admin` on each of `--bg`, `--surface`, `--surface-2`.
   - Inks on their fills: `--accent-ink` on `--accent-fill` (and `--accent-fill-hover`),
     `--good-ink` on `--good-fill`, `--admin-ink` on `--admin-fill`.
   - Tinted pairs: `--accent-tint-ink` on `--accent-dim` over `--surface-2`.
   The app's tests check these; a template that fails them cannot be applied.
5. **Phones first.** Look at 390 px and 360 px before 1280. Nothing may scroll
   sideways at 360 px. Tap targets at least 32 px, 44 px for a page's main controls.
6. **Fonts** must have every Croatian letter (č ć đ š ž, both cases) in every weight
   used. Load a new one with an `@import` from Google Fonts at the very top of the
   template, then set `--font-display` / `--font-body`.
7. **Do not plan on changing the HTML or the text.** If the design needs it, say so in
   section 5.
8. **Meaning stays.** Colour supports a state that is also said in words; it never
   carries it alone. Keep the meanings:
   - red (`--accent`): the one action to take, the current state; never decoration
   - green (`--good`): "you have this", success, a place you hold
   - gold (`--warn`): absence, caution ("Nisam bio/la", pain)
   - indigo (`--admin`): the trainer, and the ways into a member's account
   - member status: green active, gold the grace week to pay, red lapsed, grey never had
     a plan
9. **Respect reduced motion**: no animation that cannot be turned off by
   `prefers-reduced-motion`.

## The components (section 4's names)

| Selector | What it is | Used for |
|---|---|---|
| `button, .btn` | filled red, glow | **the** primary action of a page; one per screen |
| `.btn-sm` | filled, smaller, no glow | the primary action inside a card ("Rezerviraj", "Spremi") |
| `.btn-ghost` | surface and a hairline | a secondary action beside a primary |
| `.btn-quiet` | red tint, red text | a quiet action in a table row |
| `.act` | grey pill | a row's action: Uredi, Otvori, Ispuni osvrt |
| `.act.act-quiet` | text-only pill | the least important: Obriši, Poništi |
| `.tlink` | red text, no underline | a link inside a sentence |
| `.card` | the card (its look is `--card-*`) | almost every block of content |
| `.chip` | a small label | a state on a card or row |
| `.hint` | muted smaller text | explanations, dates |
| `.alert`, `.alert.ok` | a message | an error; a success |
| `.fb-modal` | the dialog | every "are you sure?" and prompt |
| `.topbar`, `.nav`, `.avatar` | the floating bar, its tabs, the initials | on every page |

Links are never underlined. A hover deepens a colour; it never floods a tinted button
with a solid fill.

## The pages (in the preview)

- **Član · Filip Marić** (the main audience): Početna (home, logged in), Raspored
  (timetable and booking), Karton (his record) and its exercise history, Dvoranski
  treninzi (his gym trainings) and a training done, in progress and prepared by the
  trainer, Moja članarina and Uplata na račun (membership, paying by transfer with a
  scan-to-pay code), Cjenik (prices), Prehrana (nutrition), Poruke (chat), Profil,
  Upitnik and Vodič (the questionnaire and its guide).
- **Gost** (a visitor): the landing page, Prijava, Registracija, Zaboravljena lozinka,
  Cjenik, the legal pages.
- **Online** (not released yet): the programmes, a programme, a programme's day.
- **Trener · admin**: Termini, a termin, Kartoni, a member's record, gym training
  members and templates, Članarine, Korisnici, Statistika, the chat inbox and a
  conversation, Programi, the exercise library, Tekstovi, the log of actions taken as a
  member.
- **Trener u ime člana**: the member's own pages under the trainer's strip, and a
  training the trainer prepares for him.

The content (texts, announcements, prices, the timetable, exercises, programmes) is the
live site's as it was on the day the preview was built; every person in it is a demo
account. Some live texts carry the trainer's own typos (a stray "q" at the start of a
few announcement titles): content, not design, and not hers to fix.

## What to send back

1. **`qmt-predlozak.css`**, filled (the preview's **Preuzmi predložak** button saves it
   from the panel). One file, sections 1–5.
2. **A short summary** of what changed and why, with the contrast table from rule 4.
3. **Mockups** (images) for anything in section 5, named by page.

Not needed: the html (unless she edited the template inside it, then that file
instead), screenshots of the preview, any change to texts.

## Out of scope

The texts and their language, new features, the logo itself, the emails the app
sends. Ideas about any of these go in section 5 as notes.
