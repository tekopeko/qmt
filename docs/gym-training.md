# The gym training ("Dvoranski treninzi")

Read this before touching `/dvoranski`, a gym training's page, its blocks or the
templates. A member's training in the gym is a record of its own: not the online days and
passes (`docs/online.md`). Code comments cite the rules below by number: keep the numbers.

## Routes

| Route | Who | What |
|---|---|---|
| `GET /dvoranski` | a member with a running gym plan; staff (their own); staff acting as a member | the tab: the open trainings, "Trening" (one outside a termin) |
| `POST /dvoranski/trening` | as above | makes a training outside a termin |
| `GET /dvoranski/termin/{session_id}` | the termin's member (or staff acting as him) | makes that termin's training the first time (rule 2) and leads to its page; a refusal says its sentence on his karton (in a termin's window, since 17.12.2026, on the window) |
| `GET /dvoranski/trening/{id}` | its member | the training's page |
| `GET/POST /dvoranski/trening/{id}/osvrt` | its member | its osvrt ("Završi trening"); closed in the gym tablet's lock, with `…/obrisi`, `…/isprazni`, `…/datum` (below) |
| `POST /dvoranski/trening/{id}/predlozak`, `…/blok`, `…/blok/{bid}/obrisi`, `…/pomak`, `…/stanica`, `…/odradeno`, `…/ocjena`, `…/plan`, `…/krug/{n}`, `…/krugovi`, `…/poredak`, `…/isprazni`, `…/datum`, `…/obrisi` | its member | the writes (below) |
| `GET /dvoranski/predlosci`, `GET /dvoranski/predlosci/{id}` and their POSTs (`…/naziv`, `…/pomak`, `…/obrisi`, `…/blok`, `…/blok/{bid}`, `…/blok/{bid}/pomak`, `…/blok/{bid}/obrisi`) | staff | the templates |
| `GET /dvoranski/clanovi`, `POST /dvoranski/clan` | staff | the admin's list of members and the entry into one member's tab (`docs/staff.md`) |

A gym plan is a running plan of `SESSION_KINDS` (`app._has_gym`). A member with none gets
the gate's one sentence on the tab ("Dvoranski treninzi su dio članarine za dvoranu."); a
training already there stays reachable by its links. "Its member" is the effective user:
every function matches the training's id AND its member (another's is a 404).

## The shape

`GymTraining` (the member; the termin, or none; `title` and `starts_at` the termin's when
made; `held_on`; the osvrt `effort` / `feeling` / `note`, `finished_at`; `plan`, rule 15)
→ its **blocks** `GymTrainingBlock`, in their places, `kind` `stanica` or `kruzni`
(a Kružni set's `rounds`, its Krug, 1–20, and `rest_seconds`, the pause after a Krug; the
block's `effort`, its rating 1–10) → their **items** `GymTrainingItem` (`exercise_id`
SET NULL beside `exercise_name`; what was asked: `sets`, `reps`, `seconds`, `kg`,
`rest_seconds`, `note`; what was done: `done`, a JSON list of saved sets, a Kružni set's
each carrying its `round`; `hint`, the word an empty item's picker starts from). A Stanica
holds exactly one item; a Kružni set its rows. An item with no exercise and no name is
empty (`is_slot`).

## The rules

1. **Whose and when.** A training is its member's alone. A termin's is his to write from
   its booking's cancel deadline (`db.cancel_deadline`: `CANCEL_CUTOFF_HOURS` before the
   termin, the moment it can no longer be cancelled) until the end of the day after it
   (`db.gym_window`). A training outside a termin, always. Staff acting as him, at any
   time, before the window and after it; but in the gym tablet's lock (17.12.2026,
   `docs/staff.md`) the member writes himself and the window holds: before it the page
   is as he sees it then, after it read only (`app._gym_staff` false there).
   `db.gym_can_write(training, now, staff)` is
   asked by every write, under the training's row FOR UPDATE (`_gym_locked`,
   `_gym_block_locked`); refused: `GYM_CLOSED`, nothing changed.
2. **Made lazily.** `db.gym_training_for(user, session, staff)`: INSERT … ON CONFLICT DO
   NOTHING on the partial unique index (user, session), holding no block. Refusals: no
   booking, the termin cancelled, and for a member the window not open yet or shut.
3. **A cancelled booking takes it along** (`db.cancel_booking`, one transaction): the
   training goes when nothing was done in it (no set saved, no osvrt:
   `GymTraining.has_record`); one that holds a record stays, let go of its termin
   (`session_id` NULL), its title and start kept. The two kinds with no session are told
   apart by the title: one made outside a termin has none (`GymTraining.outside`).
4. **A tick saves.** `db.save_gym_done` writes a Stanica's ticked rows whole.
5. **No load next time.** A Stanica's rows start from what was asked; a Krug's from what
   that Krug saved, else what the Krug before did, else what was asked. The rating is
   stored and printed only.
6. **What counts where.** Its saved sets count for the karton's history and maxes at
   once, no osvrt needed (`db._logged_sets`, source "dvorana").
7. `/media` shows a member the clip of an exercise in one of his trainings, whatever his
   plans (`db.gym_clip`).
8. **The login's osvrt prompt** (`db.pending_feedback`) owes a termin only while its
   training's window is open, once it has ended, until its osvrt is saved.
9. **Templates** (`GymTemplate` / `GymTemplateBlock`: a title of 80 characters, its
   place, its blocks; a Kružni set's `slots` 1–12, `rounds` 1–20, `rest_seconds`; no
   exercise, no numbers of a Stanica): staff's, at most 12, each write under the
   templates table's lock. A member's chooser offers those that hold a block.
   `db.apply_gym_template` copies a template's blocks, empty, into a training ONLY while
   no set is ticked in it (`GYM_STARTED` after); the training keeps its copy whatever
   happens to the template later.
10. **Blocks**: "+ Stanica" (one empty item) or "+ Kružni set" (4 empty rows, 4 Krug, no
    pause) after the last, at any time, at most 40 (`GYM_MAX_BLOCKS`); any block can be
    removed at any time, its sets with it (the page asks while it holds one);
    "Isprazni trening" removes every block. **Their order** is the member's to change at
    any time he may write the training (rule 1), a block that is started or done too:
    `db.order_gym_blocks` (exactly the training's blocks, each once, else `GYM_CHANGED`:
    a block added or removed meanwhile on another page) and `db.move_gym_block` (a
    place up or down). The order decides where a block stands and nothing else: the
    strip's pieces, the overview, a Stanica's number ("Stanica 2 od 6"), which block
    "Nastavi trening" opens next. A block's record does not change. On the read-only
    page nothing moves.
11. **A Stanica** (`db.set_gym_station`, "Kreni" / "Spremi" / "Uredi", one write): its
    exercise (needed) and Serije, Ponavljanja, Opterećenje (kg), Pauza (s), Vrijeme (s),
    Komentar. The exercise changes only while it holds no tick (`STATION_TICKED`), and so
    does its sets' shape (reps-and-kg, seconds, reps-and-seconds: `db.set_fields`;
    `STATION_SHAPE`), or the next tick would rewrite the saved sets in other columns. Its
    other numbers at any time. Done when every planned set is ticked.
12. **A Kružni set** (`db.save_gym_circuit`): its rows, each an exercise with
    Ponavljanja, Opterećenje (kg), Vrijeme (s); no Serije and no pause between the
    exercises of a Krug. A row's exercise and its shape change only while it holds no set
    (`ROW_SHAPE`); rows are added (at most 12) and removed at any time; Krugova 1–20,
    never below a saved Krug. **A Krug** (`db.save_gym_round`): every row in one write,
    each row done its set of that Krug; saved again it replaces itself alone. The set is
    done when every Krug is.
13. **The rating**: one per block, 1–10 or none (`db.rate_gym_block`).
14. **The record.** A block that holds no exercise is in no record (the diary, the
    read-only page, the history, the maxes) and is never deleted for that. A training
    "holds anything" when it has an exercise or its osvrt.
15. **Planned and counted.** Staff acting as a member make him a training outside a
    termin up to 60 days ahead (`GYM_PLAN_DAYS`), at a time of day or none, only while a
    gym plan of his runs, and it counts against the gym plan they name
    (`GymTraining.plan`), as a booked termin does (`db._cycle_used`). Under his
    membership row FOR UPDATE; refused when the plan is none of his running gym plans
    ("Odaberi članarinu."), the day is after its dospijeće, or a tiered plan's cycle is
    full. Deleting it gives its place back. A counted training's day and its deletion are
    staff's alone (`GYM_STAFFS`); the member writes it, ticks it and gives its osvrt. A
    member's own training outside a termin counts nothing and is dated today at the
    latest.

**When an exercise is deleted from the library** (`db.delete_exercise`): an item that
holds a saved set keeps the exercise by name (`gone`); an item with no saved set becomes
empty, its hint the old name, its numbers and comment kept, so the page offers it to pick
again. The trainings that hold the exercise are locked first.

## The tab (`/dvoranski`)

Its title (while staff act as the member, "Dvoranski treninzi — Ivan Horvat"), then:

- **"Otvoreni treninzi"**, one card each, in one order by when they are: his booked
  termini whose training he may write now (`db.gym_open_termini`), with "Upiši trening"
  while it holds no block and "Nastavi trening" after; his trainings outside a termin
  still open (no osvrt; made outside a termin and dated yesterday or later, or let go of
  its termin and held today or yesterday), one staff counted saying "Broji se u
  članarinu: Grupni trening.". None: his next termin and when its training opens.
  **Staff acting as him get exactly his list** since 7.12.2026 (the owner, looking at it
  through "Otvori kao član": "Lets show the open trainings in the admin view the same as
  Filip sees it. The admin can open the training only through the karton calendar and
  change it there."). From 27.11.2026 until then it also listed for them every later
  booked termin of his however far ahead (`db.gym_later_termini`), with when it opens
  for him and "Pripremi trening": those are rows of his karton's diary for them now
  (`docs/karton.md`, rule 9), their way into a training that is not his yet (rule 1
  unchanged: `/dvoranski/termin/<id>` takes them in at any time).
- **"Trening"**, the form for one outside a termin (called just that everywhere a person
  reads it, since 30.11.2026): Datum and "Dodaj trening". For staff acting as the member
  also Vrijeme (neobavezno) and Članarina (rule 15).
- At the foot "Svi tvoji treninzi su u kartonu →".

Staff acting as a member with no running gym plan get his gate and one sentence of their
own under it.

## The training's page

The online player's layout (`karton_trening.html`): a segmented strip, a piece per block;
"← Natrag" (the tab; the karton for a member who has no tab; since 7.12.2026 the karton's
diary row for staff acting as the member on a training not his to write now, where they
opened it: `app._gym_diary_back`), the clock (from the training's first tick, shown while
that is at most 4 h old; stored nowhere) and "Završi trening"; the head; then the main
card beside (from 1000 px) or above the overview.

- **The main card** is one block (`?blok=<id>`, else the first not done). No block at
  all: the template chooser. Every block done: the "what next" card.
- **An empty Stanica**: one form (the library's picker with its tag chips, the numbers),
  then "Kreni" (the page back at it, started) and "Spremi" (written, the next empty block
  opens: how a training is prepared). **Started**: its name, what was asked, "Kako se
  izvodi", the set table (a row per planned set, three with none given; the round ✓ saves
  the ticked rows by fetch and starts the pause bar), the rating's ten buttons, "Nastavi
  trening" and "Završi trening", quiet "Uredi" and "Ukloni stanicu".
- **A Kružni set being set up**: a box per row (the picker; three numbers under the
  short captions PON. · KG · SEK., the Krug's own; each input's accessible name the whole
  word), "+ vježba", Krugova, "Pauza nakon kruga (s)", "Kreni". **Started**: "Krug 2 od
  4", each Krug a `<details>`: a saved one folded to its line, the one on screen open
  with its rows' inputs and ONE button "Krug 2 odrađen", which saves and starts the pause
  after a Krug.
- **A Krug is saved without a reload** (15.12.2026): the script sends "Krug 2 odrađen"
  and a saved Krug's "Spremi izmjene" by fetch and brings the page to the server's answer
  (the page its redirect leads to; the server's rules as they were): the Krug just saved
  under its ✓ and its line, open for a correction, the next one open; a refusal's
  sentence in the Krug it came back to; the block's row in the overview, the strip, the
  dock, the clock, the foot; the address the answer's without `?odmor=`. The pause after
  a Krug starts after the tap (which is what lets an iPhone sound its end, below). No
  answer or an error: "Nije spremljeno — pokušaj ponovno." in the Krug, nothing changed;
  an answer that is another page (the login) is gone to. Without the script, the plain
  form as before. "− krug" / "+ krug" stay plain forms: they start no pause.
- **The overview** (`#pregled`): every block, a link each, with its mark ("✓", "2/6").
  With two blocks or more, each row's grip at its right edge (the script's) drags its
  block to another place, a mouse, a finger or a pen alike (Pointer Events; the page
  scrolls by itself near the window's top and bottom; Escape or a cancelled touch puts
  the rows back); a focused grip's ArrowUp / ArrowDown move it a place, a hidden line
  saying where it stands. The page follows at once, no reload (the stations' numbers,
  the strip, the main card's "Stanica k od n", "Nastavi trening"), and one fetch saves
  the order (`…/poredak`); refused or failed, the rows go back and the overview says
  why. Without the script each row has ↑ / ↓ (`…/blok/{bid}/pomak`), the block on screen
  kept.
- **A save on its way is not lost**: the tick's, the rating's, the order's and a Krug's
  fetches are `keepalive`, and while one is in flight a tap on one of the page's own links
  waits for it (4 s at most).
- **The pause bar** is the player's (`_rest_bar.html`), and a pause survives a reload of
  the same training's page.
- **When the pause sounds** (15.12.2026, the owner: "Sometimes the app rings when the
  timer expires and sometimes not"): its end is three beeps (880 Hz, 180 ms each, a gain
  of .5) and, where the phone allows it after a tap, a buzz. A browser sounds a page only
  after a gesture on it, an iPhone only once a tap has resumed the page's AudioContext:
  until then the context was made at the first ✓ alone, so a pause the page came with (a
  Krug's plain form, a reload) ended silent, and so did one after the phone had suspended
  the sound (the screen locked, a call). Now every gesture on the page arms it (a tap
  anywhere, a key), a pause the page comes with tries it at once (Chrome lets a page
  reached by a tap on this site sound; an iPhone waits for the first touch), and the
  page coming back to the front asks it back. **The screen stays awake** while a pause
  runs (a screen wake lock, let go when the bar goes, asked again when the page comes
  back and at a tap while none is held), so the phone's auto-lock does not freeze the
  page before the end. An end the page saw late (hidden, frozen, the phone locked)
  sounds when it comes back within 20 s; later, no sound, the bar just goes. What no
  page can change: an iPhone on silent mutes a page's sound (taking the phone's audio as
  a music player does would stop the member's own music: never done), and an iPhone
  never vibrates for a page.
- **Read only** (a member after the window): the head, the overview with each block's
  record as text, the saved osvrt; no form.
- A form's word comes back to the main card, the chooser or the overview, never to the
  page's top.

**The osvrt** (`…/osvrt`): Napor (needed, 1–10), Osjećaj, Komentar; "Spremi trening" →
where "← Natrag" leads (the tab; the karton's diary row for a member with no tab, and for
staff on a training not his to write now; in a termin's window his training there).
`finished_at` is its first save.

## In a termin's window and on the gym's tablet (17.12.2026)

The owner: "The purpose of this window is to show the window which would show on each
user's phone when doing a training where they track and add their exercises, but the
goal is for him to setup a tablet in the middle of the gym and then people can use the
tablet instead of their phones to track their trainings … On one swipe to the left or
right or by selecting their names they go to their own training and then track their
progress there and the exercises that they need to perform next."

- **The page is the same page** (`karton_trening.html`, its routes and rules
  unchanged), drawn under the termin's window's head and names strip (`docs/booking.md`,
  "A termin's window"; acting's third way, `docs/staff.md`): a name in the strip opens
  that member's training of the termin, made the first time as `/dvoranski/termin/{id}`
  makes it; whose it is stands large above it; "← Natrag" goes to the window.
- **A swipe** left or right on a member's training goes to the next or the previous
  name, as the strip orders them (the swipe's targets are its chips' `data-swipe`, the
  window's; unlocked the first name's previous is "Termin"); it stops at the ends. Mostly
  horizontal (twice as far across as down), at least 70 px, within a second; never one
  that starts in a field, on a block's grip or while one is dragged, in an open dialog,
  at a screen's edge (the browser's own back gesture) or on something that scrolls
  sideways itself (the names strip). Without the script a tap on a name does it all:
  the chips are forms, "Termin" a link.
- **A chip says how its training stands**: nothing while no set is saved in it (or no
  training), "2/6" its blocks done of all (the dock's count), "✓" when every block is
  done (`db.termin_trainings`, one read for the termin).
- **The pause goes on while another name is on screen**: the page keeps its pause in
  the tab's sessionStorage by its training (`_rest_bar.html`'s `keep`), and the window's
  script reads every training of the termin's: a running pause counts down on its
  member's chip (and on the locked picker's button); one that ends while another training
  is on screen sounds the bar's own three beeps (880 Hz, 180 ms, at a gain of .5, where
  the browser lets a page sound after a tap on it; an end seen more than 20 s late, none)
  and its chip says the bar's word, "Kreni", for 12 s. The training on screen is its
  own bar's, as everywhere: the bar on a member's own page, and outside the window, is
  as it was.
- **In the gym's lock** the rights are the member's own (rule 1 above, rule 15's
  staff-only parts closed), and the osvrt is closed, whoever's (the owner: "the feedback
  note is private and should be input from their own phone"): its page and its save,
  and where "Završi trening" stands (the card's pair, the "what next" card; the line's
  pill is not drawn) the page says the osvrt is written on one's own phone
  (`tablet.osvrt`); a saved osvrt is not drawn. Closed too: "Isprazni trening", the
  training's deletion and its date (one tap must not take a neighbour's whole
  training). Everyone at the tablet may open any booked member's training (the owner:
  "everyone can see the progress of everyone else").

## Templates (`/dvoranski/predlosci`)

Admin pages under Treninzi → Dvoranski treninzi. The list: a row per template in the
chooser's order, its facts ("6 stanica", "1 stanica · kružni set · 4 kruga"; one with no
block "prazan — članovi ga ne vide"), Uredi, ↑ / ↓, ✕ (asks); "+ Novi predložak" (not at
12). The editor: Naziv; its blocks, a Stanica with nothing to set, a Kružni set with its
three numbers (Vježbi, Krugova, Pauza nakon kruga); "+ Stanica", "+ Kružni set" (not at
40); "Obriši predložak". The two that came with the migration: "Stanični trening" (six
Stanica) and "Kružni trening" (a Stanica, then a Kružni set); `copy.GYM_TEMPLATES` and
`db.reset_gym_templates` put them back for the dev seed and the tests.

## Texts

Every text of the tab, the page and the osvrt is a slot (`gym.*`, on `/tekstovi` under
"Trening u dvorani"); where the words do the player's job, the player's slots print
(`player.*`, `dan.*`, `kraj.*`). Staff's own words (the forms only staff acting as a
member see, the templates' pages) are literals.

## Numbers (code, no env var)

40 blocks a training, 12 rows a Kružni set, 1–20 Krug (4 to start), 12 templates, 60 days
ahead for staff, the clock's 4 h (`app.GYM_CLOCK_HOURS`). The window's start is the
booking's cancel cutoff (`CANCEL_CUTOFF_HOURS`).

## Data, code, tests

`models.py`: `GymTraining`, `GymTrainingBlock`, `GymTrainingItem`, `GymLine`,
`GymTemplate`, `GymTemplateBlock`. `db.py`: "the gym training", "Amir's templates".
`app.py`: "the gym training", "the tab Dvoranski treninzi", "Amir's templates".
Templates: `dvoranski.html`, `karton_trening.html`, `karton_trening_osvrt.html`,
`dvoranski_predlosci.html`, `dvoranski_predlozak.html`, `_rest_bar.html`; a termin's
window, `_tablet.html` (17.12.2026). Tests: `tests/test_gym.py`, `test_dvoranski.py`,
`test_predlosci.py`; the window and the lock `test_tablet.py`.
