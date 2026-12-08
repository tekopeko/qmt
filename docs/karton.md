# The karton, the profile, a member's files

Read this before touching `/karton`, `/profil`, the uploads or `/media`. The gym
training's own pages and rules are in `docs/gym-training.md`; the questionnaire itself in
`docs/online.md`; how staff reach a member's karton in `docs/staff.md`.

## Routes

| Route | Who | What |
|---|---|---|
| `GET /karton` | any logged-in account | his own karton (a staff account's too: its own diary, maxes, body card, photos) |
| `GET /karton/{user_id}` | staff | the read-only karton of a member (an admin page under Članovi → Kartoni), with "Otvori kao član" |
| `POST /karton/clan` | staff | a row of the admin's Kartoni list: enters a tab's view of the member (`docs/staff.md`); `GET /karton/clan` leads to `/karton` |
| `POST /karton/masa`, `POST /karton/masa/{id}/obrisi` | own | "Tjelesna kompozicija": the height and an entry (multipart) |
| `POST /karton/ogranicenja`, `…/ogranicenja/dokument`, `…/dokument/{id}/obrisi` | own | limitations: the text, a document |
| `POST /karton/slika`, `POST /karton/slika/{id}/obrisi` | own | the month's photo |
| `POST /karton/absent/{session_id}` | own | "Nisam bio/la" for a termin |
| `POST /karton/log/{id}/edit`, `…/delete` | own | an old `TrainingLog` row's napor, osjećaj, komentar (and date, outside a termin) |
| `GET /karton/termin/{id}/trening`, `/karton/trening/{id}`, `…/osvrt` | anyone | the gym training's first addresses: each 303s to its `/dvoranski` one |
| `GET/POST /profil` | any | the basic data |
| `POST /profil/kalendar`, `…/novi`, `…/iskljuci` | any, not while acting | his calendar's link: on, a new one, off (`docs/booking.md`) |
| `GET /profil/kalendar/google`, `POST …/google/odspoji` | any, not while acting; 404 while the connection is off | his Google Calendar written by the app: Google's consent, "Odspoji" (`docs/booking.md`) |
| `GET /media/{name}` | by the file | stored files, never public |

"Own" is the effective user: the member himself, or the member staff act as (every write
then recorded: `docs/staff.md`). A member never reaches another member's karton.

## The page

One column: the cards, then the diary last. From 1000 px the cards above the diary flow
in two equal columns (`.k-cards`); the questionnaire's block, "Povijest vježbe" and the
termini span both. Its cards, in order:

1. **The head**: "Moj karton" (while staff act as the member, and on the read-only
   karton, "Karton — Ivan Horvat", the name in his status's colour), no lead since
   6.12.2026 (the owner: "Lets remove useless text like "Dnevnik treninga, upitnik i
   termini na jednom mjestu." in the Karton"; the diary's three leads and the empty photos
   card's hint went with it), then the body, a row each, the number bold: "Visina **178 cm**", "Masa **82,5 kg** (12.11.)", each only when known
   (`app._body_rows`; the trainer's view under the email, the age and the phone).
2. **The questionnaire's block** (not on a staff account's own karton: staff never fill
   it): the razina ramp, part 1's answers as chips, the score "6,4 / 10", the pain
   sentence when `pain_high`. Staff see more, on the read-only karton and on the member's
   own karton while they act as him (there under the small caption "Vidi samo trener"):
   a red "Zahtijeva pregled" (`needs_review`), an amber "Bolovi N/10 · where"
   (`pain_level` ≥ `PAIN_ASK` 4), and under "Odgovori" every answer the response holds,
   under its question as worded now, a conditional one indented, a deleted question's
   under "(pitanje uklonjeno)". Nothing is pruned. A version-1 response keeps its own
   reading (`QUESTIONS_V1`) and says "Stari upitnik — ispuni novi.".
3. **"Ograničenja i bolovi"**: the member's own text (`User.limitations`, 2000
   characters, `db.set_limitations`), and its **documents**: at most ten
   (`db.MAX_LIMITATION_FILES`, held under the member's row lock), each a PDF or an image
   up to 15 MB with an optional name (80 characters; else the upload's own file name).
   Staff read both; the card's head carries an amber "Ograničenja" for them while it
   holds anything.
4. **"Tjelesna kompozicija"** (`#masa`): the height and the newest mass side by side,
   alike big under their labels ("Visina", "Masa"; "Još nije upisana." for one not
   known), then one form behind the card's button (since 6.12.2026, the owner: "height
   should be input on the press of the same button as weight"): "Visina (cm)" filled with
   the stored one (100–250 cm, emptied to clear it), then an entry, one a day: a mass
   (20–300 kg, "82,5" or "82.5"), a document, or both (`db.set_weight`: a second save that
   day replaces what it gives and keeps what it does not). The height alone is a save; the
   height as stored and nothing else is "Upiši masu ili dodaj dokument."; every field is
   read before anything is saved. Not in the future, not before 2020-01-01. The newest twelve, the rest under
   "prikaži sve". At most sixty of his entries hold a document (`db.MAX_WEIGHT_FILES`,
   6.12.2026, the second security review: an entry a day back to 2020 with 15 MB each was
   about 37 GB an account), counted under his row lock as the limitations' are: a document
   for a day whose entry holds none, past them, is refused before a byte is stored, the
   whole save with it ("Najviše 60 dokumenata — obriši neki stariji pa dodaj novi."); a
   day's document replaced, a mass alone and the height alone never.
5. **"Napredak — fotografije"**: one photo a month (`ProgressPhoto`,
   `uq_progress_photos_user_month`); the month it is OF is chosen among this one and the
   eleven before; a month's new photo replaces its old (the form's rule says so; the
   empty card says "Još nema fotografija." alone).
6. **"Procijenjeni maksimumi"** (`db.estimated_maxes`; no explaining line under the
   heading since 6.12.2026, none yet: "Još nema upisanih vježbi."): per exercise the best estimated
   one-rep max by Epley's formula (kg × (1 + reps / 30)) for 1–12 reps, to the nearest
   0.5 kg; an exercise with no weight shows its most reps ("15 reps", "1 rep" since
   6.12.2026, the owner: "Instead of "ponavljanja" lets use "reps""); a set that holds
   seconds never counts. From gym trainings, old logs and finished online passes alike.
   "Iz" is the set and its date with no dot between ("45 kg × 6 4.12.2026.", the date
   on the next line when they do not fit one), "online" after them only for a pass: the
   gym is the rule (6.12.2026, the owner: "remove the "dvorana" explanation"). A row's
   name links to its history. An exercise's name is never cut, split or abbreviated on a
   page: it is Amir's, as he wrote it (the owner, 6.12.2026: "I wouldnt change any name
   of the exercise in the database, only bugfix things like typos"; the one rule his
   names follow since is a space before and after each dash). Its layout is the
   designer's (7.12.2026, her layer): fixed columns, the set and the date side by side,
   the dates one under the other; in a card narrower than 32rem (a phone, half a wide
   screen) a row is two lines, the name the card's width and under it the estimate and
   "Iz"; the headings hidden but for the editor. Each element says its role, so a screen
   reader still reads a table where the rows are a grid.
7. **"Povijest vježbe"** (`#povijest-vjezbe`): a picker over the exercises this karton
   holds (`db.logged_exercises`), and with `?vjezba=<id>` every time it was done, newest
   first (`db.exercise_history`: the newest ten, `app.HISTORY_SHOWN`, the rest folded).
   An exercise deleted from the library is kept by name under a negative key
   (`db.gone_key`). An id the karton does not hold: "Ta vježba nije u ovom kartonu.".
   The picker's ✕ (6.12.2026, the owner: "There has to be an x here to remove the
   selected exercise and remove the current view"): at the box's right end while it
   holds a text; a link to the karton with no `?vjezba`, which the script does in place
   (the box and the value emptied, the view gone, the address without `?vjezba`).
8. **"Nadolazeći termini"** (a member's own and the read-only karton; a staff account
   books none).
9. **"Dnevnik treninga"** (`app._diary_rows`), newest first, under **its month calendar**
   (5.12.2026, the owner: "make it easier to scan and search for a date … a similar monthly
   view with marks when a training was done? If there is something missing then its a
   different color"): `#dcal`, drawn by its script from `app._diary_marks` (each day: green
   a training written, red one owed, amber "Nisam bio/la", a dot a termin ahead; a day of
   several the owed first), opening on this month or the month of the row the address
   names; the rows under it are the month's (`data-day`), a tap on a marked day that day's
   alone, "Cijeli mjesec" the month again; its arrows from the earliest month with a row
   to this month or the latest termin ahead. Without a script, no calendar and every row.
   Since 7.12.2026 (the designer's layer) the marks are fills: a training written the
   deep green under a white number, one owed the red, "Nisam bio/la" a dashed gold ring;
   today is ringed in the red used everywhere, 2px (the owner: "In the calendar "danas"
   should be encircled in a dark red color which is used everywhere instead of white").
   From 1000px the rows stand right of it, narrower under it, the calendar centred (the
   owner: "We can put the list of training to the right of the calendar. If it doesnt
   fit lets at least center the calendar"). The trainer's view of a karton has it too.
   The rows:
   - a termin's **gym training** that holds anything: its title, day and time, napor and
     osjećaj, its comment, "3 vježbe" and "Serije" folded block by block
     (`GymTraining.lines`), and "Otvori trening" while he may write it;
   - a booked termin that has ended with none: "Trening još nije upisan." with "Upiši
     trening" and "Nisam bio/la" inside its window, "Trening nije upisan." after it;
   - **for staff acting as him alone** (since 7.12.2026; never his own view, never the
     trainer's read-only karton), every booked termin of his still ahead whose training
     is not his to write yet (`db.gym_later_termini`: the days the calendar marks with
     the dot), a row on its day (the owner: "The admin can open the training only through
     the karton calendar and change it there."; a card of his tab from 27.11.2026 until
     then): the ended termin's row in shape, its day, title and time, its way in,
     "Pripremi trening" (staff's own words, `/dvoranski/termin/<id>`, which makes it)
     while its training holds no block, "Otvori trening" once it does, and under it when
     it opens for him ("Članu se otvara u petak 28.11. u 14:00.", code:
     `app._gym_opens_for`); no "Nisam bio/la". One whose training holds anything is that
     training's row, which says the same line. A row ahead stands at its termin's start
     like every row, so the order holds: newest first, a month's rows ahead above its
     past ones. Its day, marked with the dot, is a tap of the calendar like any marked
     day (`data-ahead`); the marks are his. The training's "← Natrag" and its osvrt's
     save lead staff back to this row (`docs/gym-training.md`, the training's page);
   - a training outside a termin, a row of its own;
   - every finished **online pass** ("Online trening", "6 od 8 vježbi · 38 min", its sets
     folded); a pass in progress is not there, and nothing here edits a pass;
   - every old **`TrainingLog`** row (the osvrt of a termin from before the gym training
     existed, an absence): listed with its "Serije", its napor, osjećaj and komentar
     edited in place, deletable. Nothing writes a new one but "Nisam bio/la"
     (`db.mark_session_absent`).

The member's sets are read once per view (`db._logged_sets`, handed to the maxes, the
picker and the history), and his plans once per request (`app._member_plans`).

## Uploads

- **Who may upload** (6.12.2026, the owner: "1) yes"; sign-up opening to anyone): staff
  on their own karton and on a member's while they act as him, whatever his plans, and a
  member who has had a plan, running or lapsed (`db.may_upload`; `app._may_upload` the
  one rule). An account that never had one is refused by the three routes before
  anything is stored ("Dokumente i fotografije možeš dodavati kad imaš članarinu.",
  `db.UPLOADS_NEED_PLAN`); a mass or the height alone stays open to everyone. His karton
  offers no upload: no "Dodaj dokument" nor its block, no "Dodaj fotografiju" nor its
  form, no file field in the body card nor its hint; one muted line in their place
  (`karton.limits.no_plan`), in the limitations card and under the photos card's empty
  line. The body guard gives the karton's room to such an account alone
  (`docs/shell.md`, the request guard).
- Spooled to disk up to the cap (`_spool_upload`, `IMAGE_MB` 15), then:
  - **a photo** (`_shrink_image`): must be JPEG, PNG or WebP by what Pillow finds, not
    by its name (only those decoders ever open an upload: `_IMAGE_DECODERS`); refused
    before anything decodes it over `IMAGE_MAX_PIXELS` (40 MP) for a JPEG ("Slika je
    prevelika — najviše 40 megapiksela."), since 6.12.2026 over `IMAGE_MAX_PIXELS_PNG`
    (16 MP) for a PNG, which no draft shrinks ("Slika je prevelika — PNG najviše 16
    megapiksela."), and over `IMAGE_MAX_PIXELS_WEBP` (8 MP) for a WebP, whose decoder in
    Pillow holds full-size buffers of its own beside the image (255 MB measured at 16 MP;
    "Slika je prevelika — WebP najviše 8 megapiksela."); turned upright, shrunk to 1600 px
    on its long side, saved
    as a progressive JPEG with no EXIF. Since the same day (the second security review:
    a one-colour PNG of just under 40 MP, a few hundred kB, took about 480 MB of the
    container's 512) it is decoded once and made small first (`_small`; an RGBA image's
    colour shrunk band by band, a palette or 1-bit image converted first), then turned
    upright and converted, and one image is decoded at a time in the process
    (`_IMAGE_LOCK`). What is stored looks as before.
  - **a document** (`_store_document`): a PDF by its name AND its first bytes (`%PDF-`),
    stored as it came; an image as above but at `DOC_PX` 2400, so a photographed printout
    stays legible. Anything else: "Nepodržan format — dozvoljeno: pdf, jpg, png, webp.".
- Stored names are the server's: `napredak-<user id>-<YYYYMM>-<hex>.jpg`,
  `nalaz-<user id>-<hex>.<ext>`, `sastav-<user id>-<YYYYMMDD>-<hex>.<ext>`. No flash and
  no log line names a file. A replaced or deleted row's file is deleted after the row;
  since 7.12.2026 an account staff delete on Korisnici takes every file of his after its
  transaction (`docs/staff.md`).
- Storage is local disk, or Cloudflare R2 when the four `R2_*` variables are set
  (production: on; `storage.py`).
- Every save or refusal comes back to its card (`#masa`, `#ogranicenja`, `#napredak`),
  never to the page's top.

## `/media/{name}`

The only way to a stored file; nothing is served from a public folder (the landing's
announcement photos are the exception: `/slika/{name}`, `docs/copy.md`).

- **A member's files** (photos, limitation documents, composition documents): the member
  whose file it is and staff, nobody else, whatever his plans (`db.file_owner`; 403
  "Ovo nije tvoj sadržaj."). `Cache-Control: private`, typed by the stored name's
  extension, `X-Content-Type-Options: nosniff`, a PDF `Content-Disposition: inline` under
  its stored name.
- **An exercise's clip or a day's intro video**: staff any; a member one whose exercise
  is in a day of a programme matched to him (or a swap target of one), or in one of his
  gym trainings whatever his plans (`db.gym_clip`).
- With R2 the answer is a 307 to a presigned link.

## `/profil`

Ime, Prezime (120 characters each), Datum rođenja (1900 to today), **Spol**,
Mobitel (40 characters; the phone reminder's link focuses it:
`#p-phone`). Under it the Račun card (the email, "Registriran/a od …"; since 7.12.2026,
for an account with no password, made by a sign-in with Google or cancelled by its
first one, "Prijavljuješ se Googleom. Lozinku možeš postaviti preko „Zaboravljena
lozinka“ na stranici za prijavu.", `profil.account.google`: `docs/shell.md`) and a
member's link to `/moja-clanarina`. The email and the password are not changed here (a
password: "forgot password"). The height is the karton's.

**The install steps** (`#install`, 7.12.2026, the owner: "I would use 2. and 3. from your
suggested changes for an installation popup", 3. being "Put the install steps on Profil as
well, so a member who closed the popup, or Amir helping one, can find them any time.
Today they exist only in the popup."): a card after "Obavijesti" (after Račun on a
profile with none), in their look, with the install banner's title, lead and steps (its
slots, `app.install.*`; the steps and the button one partial, `_install.html`). Drawn
hidden; base.html's script shows it on a phone in a browser tab alone (a coarse pointer,
not the app on the home screen; nothing without JavaScript): iOS's steps on an iPhone or
an iPad, else Android's, the browser's install button in their place while it offers
its prompt. Always there then: no ✕, and the banner's dismissal and its week do not
hide it. Installed from it (the prompt accepted, or the browser's `appinstalled`), it
goes and the banner counts as installed; the prompt declined is the banner's dismissal,
and the card's manual steps come back. For every account with a profile, staff too (no
banner for them: here the trainer installs the app himself and shows a member where the
steps are); never while staff act as a member (it is about the device, theirs).

**"Kalendar"** (`#kalendar`, 7.12.2026, the owner: "A first, B later": a private link
every calendar app subscribes to; its rules and the feed are `docs/booking.md`'s, "His
termini in his own calendar"): the card after the install steps, Obavijesti's look. Off:
a lead and "Uključi kalendar". On: "Dodaj u Google kalendar", "Dodaj u kalendar na ovom
uređaju", "Kopiraj link" (the script's), the hint, and the quiet "Novi link" and
"Isključi", each asking first. Its words `profil.kalendar.*`. For every account, staff
too; never while staff act as a member (the link is his secret and its consent his).
The raspored's "Termini u tvom kalendaru →" leads here while it is off.
**Since 8.12.2026 two blocks in the card** while the direct Google connection is offered
to him or works (`app._google_block`; its rules `docs/booking.md`, "The direct Google
connection"): first **"Google kalendar"**: not connected, its lead and the card's one
filled button, "Poveži Google kalendar" (`.btn.btn-sm`, an `<a>` to the consent; a
plain button, not Google's sign-in button); connected, "Povezano s računom <address>."
(the Google account's, which need not be the login's) and the quiet "Odspoji", asking
first; broken (Google refused the token), "Veza s Google kalendarom je prekinuta.
Poveži ga ponovno." and "Poveži ponovno". Then the link under the caption "Drugi
kalendari (iPhone, Outlook)", its lead (off) and its hint (on) its own, which say
nothing of Google (`profil.kalendar.other_lead`, `.other_hint`), without its "Dodaj u
Google kalendar" (one way to Google, not two), its "Uključi kalendar" a grey `.act`
(one filled button a card). An
account the test mode's list leaves out sees its working connection and "Odspoji",
never "Poveži" (a broken one, no block). With the connection off the card is exactly
the link's. Its words `profil.kalendar.g_*`, `.other`, `.other_lead`, `.other_hint`.
Never while staff act as a member.

**Spol is asked of everyone** since 3.12.2026 (the owner: "lets make the "Spol" mandatory
on signup with a third option for users which dont want to give that info"):
`users.sex` is `f`, `m`, `x` ("Ne želim navesti": `SEX_UNSAID`, its words the slot
`profil.form.sex_none`) or NULL, never asked. One field, three places (`_sex_field.html`):
the sign-up's page and window (an account is refused without it, `db.NO_SEX`), the profile
(a required select; "Odaberi…" stands in it while none is stored; a save without one is
refused) and, for an account made before, **the step before the questionnaire**, while a
question is asked of no man (`docs/online.md`). The app's grammar reads `f` and `m`, `x`
as not said (`docs/copy.md`); the questionnaire asks a man none of its questions marked
"Ne pita se muškarce". Shown to nobody else.

## Texts

Every static text of the karton is a slot, `karton.<area>.<name>`, on a member's own
karton, a staff account's own and the read-only karton (their variants `karton.staff.*`).
At the bottom of a staff account's own karton, in edit mode only, the panel "Svi tekstovi
kartona" lists them all, so the texts only a member sees are in reach. The rules of slots:
`docs/copy.md`. Staff's own chrome stays code (`tests/test_copy_rule.py`'s allowlist):
"Otvori kao član", "Vidi samo trener", and since 7.12.2026 a termin ahead's "Pripremi
trening" and its line of when it opens for the member, which only staff acting as him
read.

## Data and code

`models.py`: `User` (`height_cm`, `limitations`, `sex`), `Weight`, `LimitationFile`,
`ProgressPhoto`, `TrainingLog`, `OnboardingResponse`. `db.py`: the sections "karton",
"the estimated maxes", "an exercise's history on the karton", "the karton's body facts
and photos". `app.py`: `_render_karton`, `_diary_rows`, "the karton's body and photos",
`/media`. Templates: `karton.html`, `profil.html`, `_install.html` (the install steps,
the banner's too).

## Tests

`tests/test_karton.py`, `test_spol.py` (the profile's "Spol" and the grammar),
`test_kao.py` (the install card, with the banner's order), `test_kalendar.py` (the card
"Kalendar"), `test_gcal.py` (its Google block, in each state on a phone).
