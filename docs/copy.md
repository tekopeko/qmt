# Texts edited in place, the landing page, prices

Read this before adding or changing any text a member or a guest reads, a price, the
landing page, or the editor. The rule in one line: **every member-facing text is a slot
an admin and the owner edit in place** (since 15.12.2026: a Trener, staff without the admin's
rights, reads every page as a member does: `docs/staff.md`), and a test fails for a literal that is not.

## Routes

| Route | Who | What |
|---|---|---|
| `GET /` | public | the landing page |
| `GET /prehrana` (`/nutricionizam` 301s to it) | public | the MojiMakrosi link page |
| `POST /copy/{key}` | admin | saves one text (JSON); `reset=1` restores the default |
| `POST /copy/{key}/slika` | admin | an announcement's photo |
| `POST /aktualno/nova`, `/aktualno/{id}/obrisi`, `/aktualno/{id}/pomak` | admin | announcements: add, delete, move |
| `POST /dvorana/nova`, `/dvorana/{id}/obrisi` | admin | the gym's cards: add, delete |
| `POST /cjenik/stavka/nova`, `/cjenik/stavka/{id}/obrisi` | admin | the price list's own services: add, delete |
| `GET /tekstovi` | admin | every plain slot on one page |
| `GET /slika/{name}` | public | an announcement's photo (only names an announcement holds; cached a year) |

## Slots

- A text is a slot in `src/qmt/copy.py` (`SLOTS`: key → default, label, cap 2000
  characters) printed with `{{ c.t("key") }}` (`_copy.html`) inside a `span.t`. Adding a
  text = one registry line + the macro call. Attributes (a placeholder, a confirm's
  words) print with `copy_text`. Never put a slot in an `href`.
- **Edit mode** belongs to the page: every page opens in normal mode with the pill
  "✎ Uredi tekstove"; leaving the page ends it (a one-shot `sessionStorage` flag brings
  it back only after the editor's own forms that reload the page). In it a click on a
  text opens it: Enter is a new line, ⌘/Ctrl+Enter saves, Esc cancels, "Zadano" restores
  the default. A text inside a control is edited without pressing the control. On a touch
  screen in WebKit the editor gives `<body>`'s children an empty click listener (a tap on
  a plain element sends no click to a document-level listener otherwise).
- **An emptied text stays empty**: stored as "", and a visitor gets nothing for it, nor
  the shape around it (`c.opt`, `copy_on`). The editor keeps an empty box to click, in
  edit mode only. **A `required` slot** (a control's words; every price's number)
  emptied gets its default back.
- Line breaks are kept (`copy.clean`; `span.t` is `white-space: pre-line`). A word too
  long for its box breaks anywhere, as the last resort: a label in a column narrower than
  its longest word gets a short caption instead (the audit measures a word cut in two).
- **Lists** (`ListSlot`, `c.points`): up to 12 items, one row holding a JSON array; an
  item saves by `index`. **Extra lines** (`*.extra`, `c.lines`): lists that start empty,
  printed with no bullet, under a card's bullets, the hours, the contact rows, the
  headline. **Rows** (`RowsSlot`, `c.rows`: the opening hours): up to 12 rows of two
  texts, a cell saved by `index` + `part`, `add=1`, `remove=1`.
- `set_copy` is one upsert; a malformed stored list or table falls back to its default.

## Rows that are edited like slots

Through **virtual keys** on the same route, each field edited as its slot type says:

- **Announcements** (`#aktualno`; the `announcements` table, up to 8):
  `aktualno.<id>.<field>` (tag, title, when, text, cta; `show`, a switch; `image`, a
  photo: jpg / png / webp up to 15 MB, shrunk to a 1600 px JPEG). Added with placeholder
  texts, deleted with two taps, moved with ↑ / ↓. A hidden card is never in a visitor's
  markup.
- **The gym's cards** (`#dvorana`; `gym_cards`, up to 8): `dvorana.<id>.<field>`. A card
  with `plans` is priced by its first plan's price slots; a card the gym owner adds has
  none, its own price, and "Javi nam se" for a button, which opens the contact or, when
  an admin picks a plan in edit mode ("Gumb otvara", `buys`, `POST /dvorana/{id}/gumb`), that
  plan's payment window (`docs/booking.md`).
- **The price list's own services** (`/cjenik`; `price_items`, `models.PriceItem`, up to
  40): `cjenik.<id>.<field>` (name, note, price, `unit` ("/ tretman"), base_price,
  base_label), the services of the gym owner's list that are no plan of the app, a card
  each, in one of `PRICE_SECTIONS` (`dvorana`, after the plans; `edukacija`). Added at a
  group's end ("+ Dodaj uslugu"), deleted with two taps (the gym cards' forms, their
  classes too). Two or four stand two to a row, so no card is left alone. The first number typed into a price is its bazna cijena, and `base_label`
  ("Bazna cijena na 1.12.2026.") names the day the line was added: for a service first
  offered after 10.9.2026 the law's day is that one. A group with no card shows to the
  editor alone, in edit mode.
- **The questionnaire's questions** (`upitnik_questions`, up to 40):
  `upitnik.<id>.<field>` for the words; what a question is and does goes through
  `POST /upitnik/pitanje/{id}` (`docs/online.md`).
- The guide's eleven sections are plain slots (`vodic.*`), registered by a loop.

## The landing page

A guest's small pill (brand · Prijava · Kontakt); the hero (kicker, headline); `#aktualno`,
the announcement cards, one per view, moving on by itself every 5 s (quiet while touched,
hidden or under reduced motion); the photo card that leads to the offer. **The offer
(`#usluge`)** is the online plan's three tiers, QMove START / PRO (featured) / ELITE, with
a Mjesečno / Godišnje switch (yearly first); on phones a swipe row that opens on PRO.
**The gym (`#dvorana`)**: its cards, with their own switch (monthly first); on a computer
as many to a row as there are, up to three, four as two rows of two, a short last row
centred. Gallery,
contact, the opening hours. A card's button follows the visitor: the plan's owner → into
the app; a member → its window, in place: a QMove tier's confirmation, or the payment
window of a plan paid to the account (`docs/booking.md`); a visitor → the login window,
which leads back to it. Any other plan: a member → "Javi nam se", a guest →
"Registriraj se" when sign-up is open, else "Javi nam se".

- `PUBLIC_PRICES=off` hides every price from guests. `SIGNUP_MODE` is `closed` (the
  default, also when unset or mistyped), `invite` (the owner + `ALLOWED_EMAILS`, matched
  exactly) or `open`; closed hides every "Registriraj se". Existing accounts always log
  in.

## Prices

- **Every displayed price is the owner's text**, a slot, the only source of a price on
  the site: per plan `price.<plan>.amount` / `.unit` (and `.year_amount` / `.year_unit`);
  the tiers' `offer.online*.price` / `.unit` / `.year_price` / `.year_unit`; the
  MojiMakrosi add-on's `addon.online` / `addon.dvorana`; the group's pakets on `/cjenik`,
  `cjenik.grupni8/12/16.*` (their name, price, base and "7,50 € po treningu", typed, never
  worked out). The amount prints as typed, with " €" after a bare number. A plan's slot
  prints on the landing, on `/cjenik` and on `/moja-clanarina`; the gym cards of the gym
  owner's own text and the price list's own services have theirs in their rows, so a price
  said there too is changed in each place.
- **Every price has its bazna cijena** (Croatia's rule on showing a base price: beside
  each price, the one applied on 10.9.2026 or when first offered): a slot beside each
  price slot (`copy.BASE_OF`; a gym card's `base_price` / `base_year_price`), printed by
  `_plan_price.html`'s `base()` as a muted line under a price that holds a number ("Bazna
  cijena na 10.9.2026.: 50 €"; nothing under "na upit"). A price's first number is stored
  as its base too. The words before it are `copy.base_label(<price key>)`:
  `price.base_label`, or for QMove's prices **`price.base_label_online`, "Bazna cijena na
  1.12.2026."** (1.12.2026, the owner: "the date when these are released").
- **A base never says "od"** (1.12.2026, the owner: "I never want to have things like
  "od 30€""): `copy.as_base` takes it off whatever is saved as one, typed or copied from a
  price's first number, in all three places (`db.set_copy` for a slot of `BASE_KEYS`, a
  gym card's and a service's base columns). **Nor does a price, but poluindividualni's**:
  none the app starts with, and of production's that one alone, "od 18 €" (the owner:
  "Lets leave the od 18€ only for the poluindividualni"). A price is kept as typed; the
  app takes no "od" off it (asked, "No need"). Grupni's base outside
  Cjenik is its three pakets' own, "60 / 70 / 80 €", beside the range "60–80 €".
- **Plan names** on `/cjenik` and `/moja-clanarina` are slots (`plan.<plan>.name`, starting
  as `copy.PLAN_NAMES`); everywhere else `PLAN_LABELS` are the app's own names for its
  records. On `/cjenik` a card has one text: `cjenik.<plan>.text`, a QMove programme's
  `cjenik.online.<tier>.text` (`copy.PLAN_TEXTS`).

- **The exact prices the payment window adds up** are not these texts but numbers staff
  keep on `/clanarine/podaci` (`docs/booking.md`): "60–80 €" cannot be added up. A price
  that changes is changed in both.

## The legal texts

`/uvjeti-koristenja`, `/ugovor-o-pretplati` and (since 6.12.2026) `/privatnost`, open
to everyone, hold `pravno.uvjeti.*`, `pravno.ugovor.*` and `pravno.privatnost.*`, each up
to `CAP_LEGAL` (40,000 characters), plain text with its line breaks kept. "Tekst je u
pripremi." until 6.12.2026, when the owner asked for them ("I sent you the documents from
Amir which he used earlier, can you create something yourself in that style and change
what is needed and put it there on the page?"): their defaults (`copy.PRAVNO_*`) are
Amir's Opći uvjeti, Pravila korištenja teretane and privacy form, in his articles, as the
app works (`data/amir/Nacrt-za-pravnika.docx` lists where the papers and the app
differ). A lawyer is still to read them. **What they state about the app must stay
true**: the 4 h cancellation, the 4 weeks ahead, the grace week, termini lasting a month,
the processors (Scaleway, Cloudflare, Resend, the push services, Google's fonts,
Stripe), the backups, and since 8.12.2026 what connecting his Google Calendar does (a
calendar of the app's own in his Google account with his termini in it, his other
calendars neither read nor changed, what is kept (the encrypted key, that account's
address and id, the calendar's id), shared with nobody, the key deleted at "Odspoji" or
when he takes the access away at Google: its own sentences before the sign-in's,
`docs/booking.md`; the calendar link's sentence of 7.12.2026, what the calendar service
he added it to could read, went with the link the same day) and what a sign-in
with Google tells us and Google (his address and
name; that he uses the app; never his Google password: `docs/shell.md`); a change to
any of these changes the text (a test reads the
numbers from config). Never the account number nor an OIB in them. The confirmation of
an online tier links the first two; the sign-up (page and window, `auth.signup.legal_*`)
the first and the third; the landing's foot (`footer.terms`, `footer.privacy`) and the
questionnaire's health consent (`upitnik.privacy_*`) link them too.

## Every member-facing text

- The slots are grouped by page in the registry: `raspored.*`, `karton.*`, `gym.*`,
  `treninzi.*`, `program.*`, `dan.*`, `player.*`, `kraj.*`, `leave.*`, `profil.*`,
  `auth.*`, `app.*` (base.html's own pieces: a plan's door, the install banner, the phone
  reminder, the confirm dialog's default words), `period.*`, `landing.*`, `clanarina.*`,
  `prehrana.*`, `upitnik.*`, `vodic.*`, and since 17.12.2026 `tablet.*` (what a member
  reads on the gym's locked tablet: the name picker's sentence, a termin with nobody, a
  day with no termini, the osvrt's place on a training, a refused write's sentence; on
  `/tekstovi` under "Trening u dvorani", "Tablet u dvorani"; `tablet.*` and not
  `gym.*`, so the training page's own count stays). Where the same words do the same
  job in two places, ONE slot prints in both (since 8.12.2026 the raspored's Google calendar card,
  `raspored.gkal.*`, prints the profile's "Poveži Google kalendar" and "Poveži ponovno",
  `profil.kalendar.g_connect` and `.g_again`).
- **What stays code**: a sentence built around a value ("3 od 8 mjesta zauzeto", "Krug
  2"); what a model prints (`PLAN_LABELS`, `SECTIONS`, the weekdays and months); the
  routes' flashes and refusals; the emails; every aria-label, alt and `<title>`; the nav
  and the crumbs; the editor's own controls; staff's own chrome (the strip, "Otvori kao
  član", "Vidi samo trener"; since 17.12.2026 a termin's window and the gym tablet's
  lock: "Termin", "Termini danas", "Otključaj" and the PIN's dialog, which a member at
  the tablet sees, in `_tablet.html` and allowed in `tests/test_copy_rule.py`; the lock's
  own dialog and "← Raspored", which only staff see, in `_tablet_admin.html`, a staff
  template); the studio's address, phone and email (but the address a
  member's Google Calendar shows with each termin, a slot since 7.12.2026,
  `profil.kalendar.location`: an event has no page to print code on, and its words are
  all the trainer's to edit, on `/tekstovi`). Staff-only templates are literals.
- **A plan's three dates have one vocabulary** (15.12.2026; `docs/booking.md`,
  Memberships, "What a member reads"): "vrijedi do" is Kraj alone ("je vrijedila do" from
  its day on), "najkasnije do" is dospijeće, the last day to pay; staff's sentences too.
  A slot printed before one of the dates names it in its label ("prije datuma kraja
  razdoblja", "prije datuma dospijeća"), so whoever retypes it keeps the date's meaning.
- **`/tekstovi`** lists every plain slot by page and area (`copy.text_pages`; the card
  payments' own, `copy.CARD_TEXTS`, only with Stripe's keys), with a search, so the texts
  only a member or a guest sees are in the editor's reach.
- **The rule is tested**: `tests/test_copy_rule.py` scans every member-facing template
  for literal text; each must be a slot or in its allowlist with the reason.
  `tests/test_copy.py` checks every slot is on a page and, in a real browser at 360 /
  390 / 900 / 1280 px, that long texts and line breaks never widen a page.

## The slash forms

A text that does not know its reader says both forms ("bio/la", "sam/a", "siguran/na").
A member who gave his sex on `/profil` reads each as his, wherever a text prints:
`grammar.gendered(text, sex)` (its rules and its tables of whole words are in
`src/qmt/grammar.py`; a form the rules do not cover is left as it is). Whose sex: the
template context's `rod` (the effective user's; on the read-only karton the member's).
What is stored, and what the editor edits, is always the text with its slashes: in edit
mode a span shows the stored text (`data-raw`), outside it the resolved one. A reader who
has not said, and every guest, gets every page as before.

## The group's size in a text

How many a group takes is one number, changed in the raspored's edit mode of the group
(Termini until 17.12.2026; `docs/booking.md`), and **a text
says it as `{grupa}`** (`copy.GROUP_TOKEN`, 1.12.2026). Every text of this page prints it
as the number (`app._with_group`, in the filter `gendered` and in `copy_text`), and the
editor sees and types the word, as with the slash forms (`data-raw`, and `shown` in a
save's answer). A number typed with people or places after it ("do 8 polaznika", "6
osoba"), or with "u grupi", is **saved, with a reminder in the bar** (`copy.typed_size`,
the answer's `note`): another service's may be its own. "8 treninga" is a paket, never
this. No default text may type one (`tests/test_grupa.py`).

## Data, code, tests

`copy.py` (the registry, `clean`, the slot types, `TEXT_PAGES`, `BASE_OF`,
`ANNOUNCEMENT_*`, `GYM_CARD_*`, `UPITNIK_*`, `VODIC_SECTIONS`, `GYM_TEMPLATES`),
`grammar.py`. `models.py`: `SiteCopy`, `Announcement`, `GymCard`. `db.py`: "editable
copy", "the landing's announcements", "the landing's gym cards". `app.py`: "editable
copy", `_shown`, the Jinja globals (`COPY`, `copy_text`, `copy_on`, the filter
`gendered`). Templates: `_copy.html`, `_plan_price.html`, `_period.html`, `_tiers.html`,
`landing.html`, `tekstovi.html`, `prehrana.html`, base.html's editor. Tests:
`tests/test_copy.py`, `test_copy_rule.py`, `test_spol.py`, `test_upserts.py`.
