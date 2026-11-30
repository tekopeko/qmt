# Texts edited in place, the landing page, prices

Read this before adding or changing any text a member or a guest reads, a price, the
landing page, or the editor. The rule in one line: **every member-facing text is a slot
the trainer and the owner edit in place**, and a test fails for a literal that is not.

## Routes

| Route | Who | What |
|---|---|---|
| `GET /` | public | the landing page |
| `GET /prehrana` (`/nutricionizam` 301s to it) | public | the MojiMakrosi link page |
| `POST /copy/{key}` | staff | saves one text (JSON); `reset=1` restores the default |
| `POST /copy/{key}/slika` | staff | an announcement's photo |
| `POST /aktualno/nova`, `/aktualno/{id}/obrisi`, `/aktualno/{id}/pomak` | staff | announcements: add, delete, move |
| `POST /dvorana/nova`, `/dvorana/{id}/obrisi` | staff | the gym's cards: add, delete |
| `GET /tekstovi` | staff | every plain slot on one page |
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
  staff pick a plan in edit mode ("Gumb otvara", `buys`, `POST /dvorana/{id}/gumb`), that
  plan's payment window (`docs/booking.md`).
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
which leads back to it. Any other plan: a member → its card on `/cjenik`, a guest →
"Registriraj se" when sign-up is open, else "Javi nam se".

- `PUBLIC_PRICES=off` hides every price from guests. `SIGNUP_MODE` is `closed` (the
  default, also when unset or mistyped), `invite` (the owner + `ALLOWED_EMAILS`, matched
  exactly) or `open`; closed hides every "Registriraj se". Existing accounts always log
  in.

## Prices

- **Every displayed price is the owner's text**, a slot, the only source of a price on
  the site: per plan `price.<plan>.amount` / `.unit` (and `.year_amount` / `.year_unit`);
  the tiers' `offer.online*.price` / `.unit` / `.year_price` / `.year_unit`; the
  MojiMakrosi add-on's `addon.online` / `addon.dvorana`. The amount prints as typed, with
  " €" after a bare number. The same slot prints on the landing, on `/cjenik` and on
  `/moja-clanarina`.
- **Every price has its bazna cijena** (Croatia's rule on showing a base price: beside
  each price, the one applied on 10.9.2026 or when first offered): a slot beside each
  price slot (`copy.BASE_OF`; a gym card's `base_price` / `base_year_price`), printed by
  `_plan_price.html`'s `base()` as a muted line under a price that holds a number ("Bazna
  cijena na 10.9.2026.: 50 €"; nothing under "na upit"). A price's first number is stored
  as its base too.
- **Plan names** on `/cjenik`'s and `/moja-clanarina`'s cards are slots (`plan.<plan>.name`); everywhere
  else `PLAN_LABELS` are the app's own names for its records. A card of `/cjenik` is one
  text (`cjenik.<plan>.text`, `cjenik.online.<tier>.text`).

- **The exact prices the payment window adds up** are not these texts but numbers staff
  keep on `/clanarine/podaci` (`docs/booking.md`): "od 40 €" cannot be added up. A price
  that changes is changed in both.

## The two legal texts

`/uvjeti-koristenja` and `/ugovor-o-pretplati`, open to everyone and linked from the
online confirmation, hold **the owner's own text** (`pravno.uvjeti.*`,
`pravno.ugovor.*`), each up to `CAP_LEGAL` (40,000 characters), "Tekst je u pripremi."
until it is written. Never write binding legal text for them, nor copy another site's.

## Every member-facing text

- The slots are grouped by page in the registry: `raspored.*`, `karton.*`, `gym.*`,
  `treninzi.*`, `program.*`, `dan.*`, `player.*`, `kraj.*`, `leave.*`, `profil.*`,
  `auth.*`, `app.*` (base.html's own pieces: a plan's door, the install banner, the phone
  reminder, the confirm dialog's default words), `period.*`, `landing.*`, `clanarina.*`,
  `prehrana.*`, `upitnik.*`, `vodic.*`. Where the same words do the same job in two
  places, ONE slot prints in both.
- **What stays code**: a sentence built around a value ("3 od 8 mjesta zauzeto", "Krug
  2"); what a model prints (`PLAN_LABELS`, `SECTIONS`, the weekdays and months); the
  routes' flashes and refusals; the emails; every aria-label, alt and `<title>`; the nav
  and the crumbs; the editor's own controls; staff's own chrome (the strip, "Otvori kao
  član", "Vidi samo trener"); the studio's address, phone and email. Staff-only templates
  are literals.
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

## Data, code, tests

`copy.py` (the registry, `clean`, the slot types, `TEXT_PAGES`, `BASE_OF`,
`ANNOUNCEMENT_*`, `GYM_CARD_*`, `UPITNIK_*`, `VODIC_SECTIONS`, `GYM_TEMPLATES`),
`grammar.py`. `models.py`: `SiteCopy`, `Announcement`, `GymCard`. `db.py`: "editable
copy", "the landing's announcements", "the landing's gym cards". `app.py`: "editable
copy", `_shown`, the Jinja globals (`COPY`, `copy_text`, `copy_on`, the filter
`gendered`). Templates: `_copy.html`, `_plan_price.html`, `_period.html`, `_tiers.html`,
`landing.html`, `tekstovi.html`, `prehrana.html`, base.html's editor. Tests:
`tests/test_copy.py`, `test_copy_rule.py`, `test_spol.py`, `test_upserts.py`.
