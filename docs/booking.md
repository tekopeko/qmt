# Booking, the timetable, memberships, payments, reminders

Read this before touching the calendar, a booking rule, the trainer's timetable, a
membership or an uplata, the reminder emails or Stripe. The rules as they are now; how
they came to be is in `roadmap/STATUS.md` and git.

## Routes

| Route | Who | What |
|---|---|---|
| `GET /raspored` | member; staff by their view | the week calendar and booking |
| `POST /book/{session_id}` (`series=1` books the weekly repeat too), `POST /book/{session_id}/series` | member | a booking, a weekly series |
| `POST /cancel/{session_id}` | member | drops a booking (its gym training with it: `docs/gym-training.md`, rule 3) |
| `GET /admin`, `POST /admin/templates`, `GET /admin/templates/{id}`, `POST …/edit`, `…/delete`, `…/toggle`, `POST /admin/oneoff` | staff | "Termini": the weekly timetable as an editable grid, one-off termini |
| `GET /admin/session/{id}`, `POST …/cancel` | staff | a termin's roster; cancelling a termin |
| `GET /clanarine`, `POST /clanarine/{user_id}/uplata`, `…/produlji`, `…/ponisti`, `…/ponisti-produljenje`, `…/ukloni` | staff | "Trenutne članarine": uplate recorded by hand, a plan extended by some days, the newest of the two undone, a plan removed |
| `GET /moja-clanarina` (`GET /cjenik` redirects to it, query and `#plan-<key>` kept) | member; staff see it to edit its texts | a member's plans, the plans to add, his "Računi" |
| `POST /placanje/{plan}`, `…/promjena`, `POST /placanje/portal`, `POST /stripe/webhook` | member; Stripe | card subscriptions (dormant: no keys) |
| `GET /korisnici`, `POST /korisnici/{user_id}/trainer` | owner | every account; granting and taking the trainer role |
| `GET /statistika` | owner | uplate per plan and month, from the ledger |

## One booking mechanism

- `TrainingSession.capacity = 8` is a group class, `capacity = 1` an individual termin:
  one table, one `book()`. Every session carries a `kind`, one of `SESSION_KINDS`
  (grupni, individualni, poluindividualni, rehabilitacija, reformer). **The kind, not the
  title, decides** which plan books a termin and who sees it. Termini of one hour stand
  in `SESSION_KINDS`' order everywhere (`db._kind_order`).
- **Concrete sessions come from `SessionTemplate` rows by lazy materialization**: viewing
  a week upserts that week's sessions (`db.materialize_week`, `ON CONFLICT DO NOTHING` on
  `uq_session_template_start`), only inside the booking window. No cron, safe under
  concurrency.
- **The booking window** (`db.booking_window(today)`): this Monday through the Sunday
  `BOOKING_WEEKS` − 1 weeks on (4 weeks in all). Nothing past it is materialized or
  booked; a member's "idući tjedan" stops at its last week and a week past it shows
  "Termini se objavljuju 4 tjedna unaprijed.". Staff walk every week.
- **Editing or deleting a template** prunes its future sessions that nobody booked and
  the trainer did not cancel (`db._prune_future_unbooked`), so they re-materialize from
  the new values. Booked ones are never touched. A cancelled one is never pruned: its row
  is what keeps that date cancelled. The prune first locks the template's future sessions
  FOR UPDATE in `starts_at` order (the order `book_series` locks in), then deletes in a
  second statement those with no booking (`NOT EXISTS`) and not cancelled, so a booking
  being committed at that moment survives.
- **Pauziraj** (`db.set_template_active(id, False)`) prunes the same way, so weeks already
  opened stop offering the slot; booked termini stay. Aktiviraj lets the weeks materialize
  again.
- **An empty termin closes** `CLOSE_EMPTY_HOURS` (4) before it starts (`db.is_closed`:
  derived, never stored). One booking keeps it open to anyone until it starts. The
  calendar says "zatvoreno", dimmed, never crossed out.
- **A cancelled termin stays in the calendar, crossed out**, on purpose; a member may
  always drop a booking of one.
- Sessions are tz-aware (Europe/Zagreb): compare against `datetime.now(config.TZ)`,
  never a naive clock.

## Booking

- `db.book(user_id, session_id)` locks the session row FOR UPDATE and counts inside the
  lock, so the last place is sold once (`test_capacity_race_no_overbooking`). READ
  COMMITTED is pinned on the engine for this.
- `db._refusal`, which `book()` and the series share, says no in this order: **otkazan**
  ("Termin ne postoji ili je otkazan."), **prošao**, **zatvoren**, **prozor** (past the
  window), **članarina** (no running plan of the termin's kind: `MembershipRequired`),
  **razdoblje** (the termin is after the plan's dospijeće), **već rezervirano** (he holds
  it already, asked before the three below so a second POST never says "popunjen"),
  **termini** (a plan held by termini has none left: a `MembershipRequired` too, so the
  page offers the way to more), **paket** (a tiered plan's cycle is spent), **popunjen**.
- The paket and the termini left are counted under the member's membership row FOR
  UPDATE, taken after the session row. Everywhere both are taken, the session row comes first.
- **Cancelling** is allowed until `CANCEL_CUTOFF_HOURS` (4) before the termin: one rule,
  `db.cancel_deadline`, asked by `cancel_booking` and by both calendar buttons; its
  number is printed from config in every sentence and in the reminder email. A booking
  inside the cutoff stays on the calendar with "Otkazivanje do 4 h prije termina" in
  place of its ✕. The same moment opens the termin's gym training for its member.
- **A weekly series** (`db.book_series`, offered after booking a templated session, or at
  once with `series=1`): the same slot on every later week of the window, cut at the
  plan's dospijeće (a plan held by termini: at the window, and no more weeks than it has
  termini left). Each date is materialized and judged by `book()`'s own rules; full,
  cancelled, closed and already-held dates are skipped and reported, a spent paket stops
  the run. A run that left a date out opens the dialog `#seriesDlg` (the redirect carries
  `booked=`, `skipped=`, `paket=`).

## `/raspored`

- **A member sees the termini of his running gym plans alone**, and any he holds already
  (so he can always drop it). With no gym plan running he sees all of them, none to book
  (the owner's choice, 30.11.2026). The list hides, it never admits: `book()` asks for the
  plan. Staff see everything in both views; staff acting as a member see his.
- **A member**: the week with "Moje rezervacije"; "Tvoj sljedeći termin" under the week's
  head (the soonest booking, its ✕, and "Upiši trening →" while its gym training is
  open). With no running plan that books termini, one line under the termini: "Nemaš
  aktivnu članarinu — bez nje rezervacija nije moguća." with "Pogledaj cjenik →". A
  termin after his dospijeće offers nothing; the week says once "Članarina vrijedi do
  8.5. — za kasnije termine produlji članarinu.".
- **On phones (≤ 860 px) one day at a time**: a day strip (the chosen day filled, today
  ringed, a dot on days with his booking), `?day=` kept through every reload and form, a
  sideways swipe moves a day; each termin is one 56 px row whose title is clamped to one
  line; a row with an action opens the bottom sheet `#sheet` ("Rezerviraj", with the
  weekly-repeat checkbox on templated slots, or "Otkaži rezervaciju"). Without JS the
  phone keeps the agenda of cards.
- **A phone's head**: the title with two icons at its right end (the week, the month; no
  words, their names are aria-labels), then, under a member's next-termin card and right
  above the days, the interval centred between its two arrows ("30.11. – 6.12.2026.").
  The desktop keeps its range and its three buttons, and no icons. **The month**
  (`?view=month&month=YYYY-MM`, for staff too): the same line over the grid, a tap on a
  day opens its week on that day; its own days are in full ink, other months' muted. A
  member's days, in the month and on the week's strip, are tinted by his gym plans
  (`models.covered_days`): green while any has paid for the day, amber where only a grace
  week covers it; his bookings are dotted. Staff's are the days alone.
- **A staff account follows its view** (`docs/staff.md`): in the admin view the week with
  its rosters (each termin leads to `/admin/session/<id>`); in the member view the
  member's calendar with nothing to book and "Admin račun ne rezervira termine.". In both:
  every termin, every week, no window, no gate, no series.
- `?week=` outside 2020–2100, or garbage, is today's week.
- Every text is a slot (`raspored.*`); a sentence around a value stays code.

## Memberships

- Seven `PLAN_TYPES`: the five `SESSION_KINDS`, `online`, `prehrana`. `book()` refuses
  unless the member has a running plan of the termin's kind.
- **A plan is held in one of two ways** (the CHECK `ck_memberships_month_or_slots`):
  **by the month** (`next_payment`: everything below about cycles, dospijeće, grace and
  pakets) or **by termini** (`slots`, `slots_since`).
- **By termini** (`models.SLOT_PLANS`: individualni, rehabilitacija, reformer; the owner,
  30.11.2026; poluindividualni stays monthly until he says otherwise). An uplata buys 1 to
  `SLOTS_MAX` (100), added to what was bought; they **never expire**, so there is no next
  payment, dospijeće, grace week, trust, reminder, tint or "Produlji". **What is used is
  counted, never stored** (`db.fill_slots`, one statement a list, under the row's lock
  where it decides): the live bookings of the kind from `slots_since` on, and the
  trainings staff count against the plan. So a booking dropped in time, or a termin the
  trainer cancels, gives its termin back by itself. A row nobody counted raises
  (`Membership.slots_used`): never read one past `fill_slots`. The plan runs while one is
  left, and with none left until the end of the day after the last one booked (that
  termin's training is still the member's to write); never amber. With none left its
  termini say "nema više termina"; what is left is said under the week and the month.
  An uplata undone may leave more used than bought: the member reads 0, staff "2 termina
  bez uplate". A member who holds one of the three by the month from before keeps it so
  until his next uplata of it (the undo brings the month back). No card subscription sells
  them (`payments.sellable_plans`).
- **`Membership` by the month holds only the current cycle**: `paid_on`, `next_payment`, and
  `dospijece` = `next_payment` + `GRACE_DAYS` (7). The plan admits booking until
  dospijeće passes, termini up to dospijeće.
- **The membership month is fixed** (`db.next_cycle`): it runs from due date to due date
  and never moves while the member keeps paying. Paying early, in the grace week, or after
  dospijeće while that month still runs all buy the month that began at the due date;
  only after a whole month unpaid does an uplata start afresh from today (so nobody pays
  on the last grace day every month and gets five weeks for four).
- **The grace week is on trust**: due 1.5., the member books and trains through 8.5.
  unpaid, and is locked out after it. `/clanarine` counts a lapsed plan's termini of that
  week in amber.
- **Grupni is tiered**, 8 / 12 / 16 treninga a month (`Membership.sessions_per_cycle`,
  NULL = unlimited). ONE count, `db._cycle_used`, read by `book()`, the series,
  `cycle_usage` ("n od N u ovom ciklusu"), the trust count and staff's add: the cycle's
  live bookings of that kind plus the trainings staff made the member outside a termin
  against that plan (`GymTraining.plan`, by `held_on`). Cycles are anchored on
  `next_payment` (`Membership.cycle_bounds`), so an early renewal never mixes two months.
  How many a cycle allows is `Membership.quota_on(day)`, never `sessions_per_cycle`
  itself: an extended cycle may hold more (below).
- **Online is tiered**, QMove START / PRO / ELITE (`models.ONLINE_TIERS`,
  `Membership.tier`, NULL for every other plan). A tier's name is its landing card's title
  slot (`copy.online_tier_names`). Each uplata restates the tier; none named keeps the
  row's (so the Stripe webhook never demotes a member). The app's gates are per plan, not
  per tier.
- **A member's status** (the avatar's and his name's colour) comes from these rows:
  `Membership.is_due`, `models.member_status` (`docs/staff.md`).

## The ledger and an uplata

- Every uplata appends a row to `payments` (user, plan, method, date, amount when known).
  Memberships answer "who is active", the ledger "how much traffic". A row is never
  deleted or rewritten; a mistaken one is marked void.
- **No page names gotovina or kartica** (the owner, 30.11.2026, "for now": only staff
  activate a plan, on `/clanarine`), and none asks or says how an uplata was paid: staff's
  are stored as `dvorana`, older rows keep theirs. The card payments' own texts
  (`copy.CARD_TEXTS`) print, and `/tekstovi` lists them, only with Stripe's keys.
- **`db.record_payment`** starts the plan or extends it by a month (`next_cycle`), under
  the member's row (FOR NO KEY UPDATE, `_member_locked`), then the membership's; so two
  first uplate of a plan at once take turns. A manual uplata (any but Stripe's) also
  stores `before`, the membership as it was just before (JSON on the payment row). A
  Stripe invoice id already in the ledger is a redelivered webhook: nothing changes.
- **"Poništi zadnju uplatu"** (staff only; `db.void_last_payment`): the newest payment of
  that member and plan that is not void, when it is a manual one with a `before` and the
  membership still stands. The membership goes back to `before` (or is deleted when the
  plan did not exist before), the payment gets `voided_at` and `voided_by`. Bookings and
  trainings made meanwhile stay. A void payment is in neither the member's "Računi" nor
  `/statistika`. The form posts the payment's id, so two requests at once, or a page
  drawn before a newer uplata, undo one uplata and the right one. An uplata recorded
  before 29.11.2026 has no `before` and cannot be undone.
- **"Produlji"** (staff only, any plan, any time, 1 to 180 days;
  `db.extend_membership`): for extraordinary circumstances. The next payment moves on by
  the days typed, and everything read from it with it: dospijeće, what he may book, the
  grace week, the reminder, his status. **The trainings stay the ones he paid for**: the
  cycle that holds today (in the grace week and after it the last paid one) keeps its
  start and its paket and ends that much later, so what is used stays used. Nothing is
  scaled. Staff may add trainings on purpose ("Dodatni treninzi", 0 to 16, a plan with a
  paket only), for that cycle alone. A month paid ahead moves on whole by the same days.
  A second extension of the same cycle adds to the first; an uplata keeps it, one that
  starts afresh drops it. No booking moves, no uplata is written.
- **How an extension is stored**: `Membership.extended` (`{"marks", "days", "extra"}`)
  keeps the moved cycle boundaries, because an extended cycle is longer than a month and a
  month counted back from its end would drop its first days' trainings out of the count.
  Never compute a cycle but by `cycle_bounds`. Each extension also has its own row in
  `plan_extensions` (who, when, how much, `before`), never deleted.
- **One undo a plan, of its newest change** (`db.undoable`): "Poništi zadnju uplatu" or
  "Poništi produljenje" (`db.void_last_extension`), so the changes come off in the order
  they went on. While an extension stands on an uplata, that uplata is refused with "…
  prvo poništi produljenje" (its `before` is from before the extension). The order of the
  two is `PlanExtension.payment_id`, the plan's newest live uplata when it was extended
  (`db._extension_on_top`). Both take the member's row, then the membership's.
- **`/clanarine`**: a card per member in the alphabet's order (his name in his status's
  colour), a search over them (kept after a write), and per plan: its dates (for one held
  by termini "Preostalo 3 od 5 termina"; its form takes how many an uplata buys), what an
  uplata recorded now buys ("Uplata produljuje do 1.6. (vrijedi do 8.6.)"), "Evidentiraj
  uplatu" (asks first, naming the member, the plan and the dates), "Produlji" (one dialog
  for every plan, `#extDlg`, which says where the dates land as the days are typed and is
  the question itself; its pill is shown by the script), "Produljeno za 10 dana i 2
  treninga" while that cycle is his, the undo of the newest change where there is one,
  "Ukloni" (deletes the membership; the ledger keeps its
  rows), and in amber the termini trained on trust (`db.trust_counts`, one statement for
  the page). Where the card is narrower than the table needs (a container query: under
  about a 745 px window) a plan is a stacked block; nothing scrolls sideways. A styled
  select takes `height`, never `min-height` (Safari's engine ignores the latter). The add
  form's `sessions` and `tier` selects show only for their plan. The page reads the same
  number of statements for 5 members as for 500.
- **`/moja-clanarina`** (members only): "Tvoji planovi", a card per plan held (a chip that
  says its state: aktivna / dospijeva za N dana / istekla / otkazana, its facts with
  "Produljeno za" while an extended cycle is his, its door into the app, a card
  subscriber's portal); "Dodaj plan" in two groups, each with
  its own Mjesečno / Godišnje switch (Online treninzi opens on Godišnje, Treninzi u
  dvorani on Mjesečno); "Računi", the ledger newest first. Prices and texts:
  `docs/copy.md`.

## Reminders

They are **emails**, nothing else (`mailer.py`, the only file that talks to Resend;
`reminders.py`). Two kinds: "Sutra imaš trening" (one mail a member, listing tomorrow's
booked termini) and the membership's "dospijeva" (`REMINDER_DAYS_BEFORE`, 3, days before
dospijeće). Each is claimed in the `reminders` table before it is sent, so restarts and
two processes never send one twice; a failed send (a refusal, a timeout, a network error)
releases its claim. The app's loop runs a pass every hour (`TICK_SECONDS`), and
`reminders.run_once(now, force)` decides by the Zagreb clock: nothing from 21:00 to 08:00,
the membership's from 09:00, tomorrow's termini from 17:00 (a booking made after 20:59 for
tomorrow gets none). `scripts/send_reminders.py` forces a pass whatever the hour. Verifying
an email notifies the owner, once (`send_new_user_notice`); a failed send never blocks a
verification.

## Card payments (built, dormant)

Stripe subscriptions, monthly, switched on only by `STRIPE_SECRET_KEY` and
`STRIPE_WEBHOOK_SECRET` (`payments.py`): `/moja-clanarina` → `POST /placanje/{plan}` →
Checkout; the signed `invoice.paid` webhook → `record_payment(method="stripe")`; the
portal at `/placanje/portal`. Without keys every route answers a Croatian sentence and the
webhook 503. The site's prices are the owner's text slots, never Stripe's; only the
checkout's tier picker shows a Stripe amount. Owed before live keys: the d.o.o.'s Stripe
account, Prices aligned by hand to the price slots, three online Prices (one a QMove
tier), the accountant's fiscalization flow, and one rule: whether a card subscription
starts a fresh month from checkout day (Stripe's cycle) where the fixed month would
continue the old one. The routes are closed while staff act as a member.

## Knobs (env vars, `config.py`, DEPLOY.md)

`CANCEL_CUTOFF_HOURS` (4), `CLOSE_EMPTY_HOURS` (4), `BOOKING_WEEKS` (4),
`REMINDER_DAYS_BEFORE` (3). Because the cutoff and the closing are both 4 h, a test that
needs a booking inside the cutoff makes the booking row directly.

## Data and code

`models.py`: `SessionTemplate`, `TrainingSession`, `Booking`, `Membership` (`is_active`,
`is_due`, `dospijece`, `cycle_bounds`, `extension`, `extended_on`, `quota_on`,
`last_paid_day`), `Payment`, `PlanExtension`, `ReminderLog`; `PLAN_TYPES`,
`SESSION_KINDS`, `PLAN_LABELS`, `ONLINE_TIERS`, `PAYMENT_METHODS`, `member_status`.
`db.py`: the sections "timetable", "booking", "weekly series", "memberships". `app.py`:
"calendar", "trainer admin", "članarine", "korisnici". Templates: `calendar.html`,
`admin.html`, `template_edit.html`, `roster.html`, `clanarine.html`,
`moja_clanarina.html`, `korisnici.html`, `statistika.html`.

## Tests

`tests/test_booking.py`, `test_termini.py` (the plans held by termini),
`test_raspored_ui.py`, `test_clanarina.py`, `test_payments.py`,
`test_reminders.py`, `test_one_send.py` (double taps on the forms here).
