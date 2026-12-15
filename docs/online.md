# The online side: programmes, the library, the player, the questionnaire

Read this before touching `/treninzi`, `/programi`, the library of exercises, the player,
`/upitnik` or `/vodic`. Not released to members yet; the trainer builds programmes and
exercises on the live site.

## Routes

| Route | Who | What |
|---|---|---|
| `GET /treninzi` | a member with a running online plan and a filled questionnaire; staff | his programmes; staff: every online programme by razina |
| `GET /treninzi/{id}`, `GET /treninzi/{id}/dan/{did}` | as above (matched); staff | a programme, a day |
| `POST …/dan/{did}/kreni`, `GET/POST …/vjezba/{k}`, `POST …/vjezba/{k}/zamjena`, `GET/POST …/kraj`, `POST …/odustani` | as above | the player: start, a step, a swap, the finish screen, discard |
| `GET /programi`, `POST /treninzi` | staff | the admin's table of programmes; a new programme |
| `GET /treninzi/{id}/uredi`, `POST …/edit`, `…/delete`, `…/dani` | staff | a programme's editor |
| `GET …/dan/{did}/uredi`, `POST …/dan/{did}`, `…/pomak`, `…/obrisi`, `…/video`, `…/video/ukloni`, `…/stavke`, `…/stavke/{iid}`, `…/pomak`, `…/obrisi`, `…/vjezba`, `…/mjesto`, `…/dio/{section}/krug`, `…/dio/{section}/naziv` | staff | a day's editor |
| `GET /treninzi/vjezbe`, `GET/POST …/nova`, `GET/POST …/{id}`, `POST …/{id}/video`, `…/video/ukloni`, `…/obrisi` | staff | the library |
| `GET/POST /upitnik`, `POST /upitnik/pitanje/nova`, `…/{id}`, `…/{id}/pomak`, `…/{id}/obrisi` | member with a running online or gym plan; an admin edits (since 15.12.2026, `docs/staff.md`: a Trener reads it as a member does and never sends it) | the questionnaire and its questions |
| `POST /upitnik/odgodi` | member alone | puts off the raspored's card that asks for it, a month (`docs/booking.md`) |
| `GET /vodic` | member, staff (an admin edits it, a Trener reads it as a member) | the guide through the training |

The gates stack: a running `online` plan → a filled questionnaire → the matched
programmes. Staff may open and run everything; their passes are their own.

## Matching is the access

- The questionnaire (`upitnik.py`) puts a member in a **razina**: pocetna, srednja,
  napredna. A programme carries a razina (`Program.level`) and a type (`Program.goal`,
  "Tip programa": `upitnik.GOALS`: cijelo, gornji, donji, core).
- A member sees **every online programme of his razina, whatever its type**, grouped by
  type (`db.programs_for_level`, `db.client_can_view`; the pages, the player and `/media`
  follow). Nothing is handed out by hand.
- **Nothing makes, fills or refills a programme but the trainer.** A programme with no
  day, or a day with no exercise, stays so; the member is told ("Programi za tvoju razinu
  još se pripremaju.", "Program još nema treninga.", "Trening još nema vježbi.").
- `Program.venue` is `online` or `dvorana`. A dvoranski programme is the trainer's own:
  no member sees it (403), no form makes a new one, the ones there are listed with a
  "dvoranski" chip, edited and deleted. Only its days may hold **empty slots** (an item
  with no exercise, a `hint`); a slot is no step of the player, not counted in "7
  vježbi"; a programme cannot become online while it holds one.

## A programme's shape

`Program` → `ProgramDay` ("Trening 1 … Trening N": `position` dense, an optional `title`,
a suggested `weekday`, never a gate; an `intro`, an `intro_video`) → `ProgramDayItem` (the
library exercise, CASCADE: a deleted exercise leaves every day that held it; its
`section`; its place; `sets`, `reps` and/or `seconds`, `kg` the planned weight,
`rest_seconds` between sets, `rest_after_seconds` after the exercise, `note`).

- **Parts** (`SECTIONS`): zagrijavanje, trening ("Glavni dio A"), trening_b, trening_c,
  istezanje. A part may carry its own name on a day (`ProgramDayPart`,
  `ProgramDay.part_label`).
- **A part can be a circuit** (`ProgramDayCircuit`: `rounds` 2–20, `rest_seconds` after a
  round): its exercises go back to back, each once a round, with no pause between them;
  an item's sets and rests do not apply there and apply again when the circuit is
  switched off.
- Every write to a programme's days or items locks the programme's row, then the day's
  (`db._day_locked`). Positions are unique and deferred, so ↑ / ↓ swap two in one commit.
- The numbers' limits are `db.ITEM_LIMITS` (sets 1–99, reps 1–999, seconds 1–3600, rests
  0–3600, kg 0.5–500 in halves, a note of 500); a programme's title 160 characters.

## The library (`/treninzi/vjezbe`)

`Exercise`: a name (unique whatever its case, folded under the table's lock
`_EXERCISES_LOCK`, which every write to an exercise takes first), `instructions`,
`rep_note` (what one rep is), `video`, free `tags`. The list is in the Croatian
alphabet's order (`models.alpha_key`) and filters as it is typed (`models.fold` /
`matches`, base.html's `qmtFold`: every word typed in the name or the tags), with tag
chips for tags at least two exercises carry.

- **Swaps have a direction** (`exercise_alternatives`): a row (A, B) lets someone doing A
  do B instead. An exercise's page ticks its own targets; a mutual pair is two rows.
- **A clip** (`app._save_video`): mp4, mov or webm by extension AND first bytes, at most
  `VIDEO_MAX_MB` (95: Cloudflare refuses a body over 100 MB). The new file is stored, then
  the row names it, then the old file goes.
- **Deleting an exercise** (`db.delete_exercise`) goes whatever holds it: it leaves every
  day that held it (the days and programmes stay), a pass keeps what it saved of it, and
  in gym trainings the items with no saved set become empty ones
  (`docs/gym-training.md`). The confirm names the programmes and counts those items.

## The player

- **A pass** is `WorkoutLog`: one row per time someone goes through a day (snapshots of
  the programme's title and the day's label; `done`, a JSON object keyed by item id: the
  exercise done, its sets, an optional `effort` 1–10; `swaps`; then the osvrt). **One
  pass in progress per person and day** (the partial unique index `uq_workout_logs_open`;
  `db.start_pass` inserts with ON CONFLICT DO NOTHING).
- **Steps** (`app._steps`): an exercise, or in a circuit part one round of it with every
  exercise of the part on one screen. `GET …/vjezba/{k}` is step k; "Kreni" / "Nastavi"
  land on the first step not saved.
- **A step's save** (`db.save_sets`, a round's `db.save_circuit_round`), under the pass's
  row FOR UPDATE: rows of reps and kg, seconds, or reps and seconds by the item's shape
  (`db.set_fields`, `db.SET_LIMITS`, at most `db.MAX_SETS` 20). The form names the item
  the page was drawn for; another now is refused ("Trening se u međuvremenu promijenio —
  …").
- **A swap** (`db.swap_exercise`): only to one of the plan exercise's targets.
- **The load next time** (`db.next_load`): from the person's newest saved entry of that
  exercise, by its rating: none or 7–8, as he did it; 6 or lower, a little more (kg +
  `PROGRESS_UP_PERCENT` 5 %, a rep more with no weight, seconds up to the next multiple
  of 5); 9 or 10, a little less (`PROGRESS_DOWN_PERCENT` 10 %). The card says it ("Prošli
  put (23.11.): 10 × 20 kg, težina 5 — malo više: 21 kg.").
- **The rest bar** (`_rest_bar.html`, `window.qmtRest`): after a ticked set the rest
  between sets, after a save the rest after the exercise or the circuit's rest after a
  round; "Preskoči odmor" ends it.
- **The finish screen** (`…/kraj`): Napor (needed), Osjećaj, Komentar; "Spremi trening"
  (`db.finish_pass`); "Odbaci trening" deletes a pass in progress, never a finished one.
- **A pass cannot hang**: with no activity for `PASS_STALE_HOURS` (2) it takes no more
  sets or swaps, every way back into it leads to its finish screen, and its length runs
  to its last save. The player asks before the person leaves (`_pass_leave.html`,
  `#leaveDlg`: finish or discard).
- A day's page says the viewer's state ("odrađen 2×", "u tijeku", "nedovršen") and lists
  his last five passes; the karton lists every finished one.

## The questionnaire (`/upitnik`)

- **Its questions are rows** (`UpitnikQuestion`, at most 40) the admin adds, removes,
  hides, reorders and classifies in edit mode (the editor's, an admin's since 15.12.2026): a `part` (1–4), a `kind` (choice, multi,
  scale 1–10, yesno, text), its words, a `scoring` group (baza, navike: only a scale
  scores), a `role` (pain, a scale; injuries, a yes / no: at most one of each), `shown`.
- **Branching**: a question may be asked only after a given answer to an earlier one
  (`parent_id` + `condition`: "yes" / "no", an option's text, ">=N"). A hidden question
  hides the questions asked after it, down the chain (`Question.muted`); a condition that
  cannot work asks its question always (`Question.void`), and the editor says so in amber.
- **What stays code** (`upitnik.py`): the score = 0,6 × the mean of the baza scales + 0,4
  × the mean of the navike scales (a group with no question gives its weight to the
  other), in exact fractions, to one decimal: up to 4 početna, 4,1–7 srednja, 7,1–10
  napredna. The safety rules: the pain question at 7 or more (`PAIN_HIGH`) is početna
  whatever the score, with a word to see the trainer; at 4 (`PAIN_ASK`) the karton flags
  it; the injuries question's Da flags the profile (`needs_review`).
- **A response** (`OnboardingResponse`, one per member, an upsert): `answers` JSON keyed
  `q<id>`, a choice stored as the option's TEXT, never an index; nothing is pruned when a
  question changes or goes. A version-1 response still counts as filled.
- **The page**: one question per screen for a member (the brand alone at the top); the
  guide first; a choice or a scale goes on about 250 ms after a tap (the last thing
  pressed decides, a pointer or a key: never the click's `detail`, which WebKit gives as
  0); a multi and a free text go on with "Dalje"; the consent last. Without JS the whole
  form with one submit. Staff open it to edit: every step stacked, each question's
  controls and a line saying what they do.
- **Whom a question is asked** (3.12.2026, `audience`, the editor's "Kome": the owner,
  "if a user is male, avoid the pregnancy questions" and "for users who fill the
  questionaire in the gym, lets avoid questions … which only refer to online training plan
  users"): *Svima*; *Samo uz online plan* (a member with an online plan running);
  *Ne pita se muškarce* (`m`: a woman, one who would rather not say and one never asked
  are asked). A question asked after a skipped one is skipped with it
  (`upitnik.for_reader`, which GET and POST both use, `app._asked_of`). A member never
  asked "Spol" says it on a step of its own first (`/upitnik/spol`, `upitnik_spol.html`),
  but only while a question is marked for no man: nothing is asked that changes nothing.
  On production the two pregnancy questions are no man's, and "Gdje ćeš trenirati?" and
  "Koliko minuta imaš za jedan trening?" the online plan's.
- **The gym's members fill it too** since 1.12.2026 (`app._has_upitnik`: the group "online"
  or "dvorana"), and the raspored asks them to (`docs/booking.md`). The questions are the
  online members' until the owner changes them. With no online plan one starts at the
  first question (the guide is the online programmes'), ends on the raspored, and his
  karton promises no programmes.
- The consent, the title, the parts' headings and the buttons are slots (`upitnik.*`).

## The guide (`/vodic`)

The gym owner's text in eleven sections of four slots each (`vodic.<n>.h` / `.text` /
`.points` / `.after`), printed by one partial (`_vodic.html`) on `/vodic` and as the first
step of `/upitnik`.

## Knobs

`VIDEO_MAX_MB` (95), `PASS_STALE_HOURS` (2), `PROGRESS_UP_PERCENT` (5),
`PROGRESS_DOWN_PERCENT` (10), `PROGRESS_REPS_STEP` (1), `PROGRESS_SECONDS_STEP` (5).

## Data, code, tests

`models.py`: `Program`, `ProgramDay`, `ProgramDayItem`, `ProgramDayCircuit`,
`ProgramDayPart`, `Exercise`, `WorkoutLog`, `UpitnikQuestion`, `OnboardingResponse`.
`db.py`: "training programmes", "the library of exercises", "a programme's days",
"empty slots", "a circuit", "a part's name", "a client's passes", "the load next time",
"the upitnik's questions". `app.py`: "treninzi", "the library", "the player", "a
programme's days", the upitnik's routes. Templates: `treninzi.html`,
`treninzi_admin.html`, `trening_view.html`, `trening_day.html`, `trening_edit.html`,
`trening_day_edit.html`, `trening_player.html`, `trening_kraj.html`, `_pass_leave.html`,
`vjezbe.html`, `vjezba.html`, `upitnik.html`, `vodic.html`, `_vodic.html`. Tests:
`tests/test_programs.py`, `test_player.py`, `test_upitnik.py`, `test_upitnik_ui.py`.
