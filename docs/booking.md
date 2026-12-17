# Booking, the timetable, memberships, payments, reminders

Read this before touching the calendar, a booking rule, the trainer's timetable, a
membership or an uplata, the reminder emails or Stripe. The rules as they are now; how
they came to be is in `roadmap/STATUS.md` and git.

## Routes

| Route | Who | What |
|---|---|---|
| `GET /raspored` | member; staff by their view | the month (a day's termini under it; with `?okvir=1` that zone alone, which a tap swaps in) and the week; booking. Since 15.12.2026 staff's admin view opens on the week, `?tip=<kind>` its kind's filter (`?tip=svi` clears it) (a termin's panel opened at load by `?termin=<id>` from 15.12.2026 until 17.12.2026: a tap on a termin opens its window since); since 17.12.2026 `?uredi=<kind>` (with `day`, where "Gotovo" leads back to) the weekly timetable's edit mode, the admin view's alone (below, "The weekly timetable's edit mode") |
| `POST /raspored/predlozak` | staff | since 17.12.2026 the edit mode's "Spremi promjene": the kind, the cells to open (`otvori`) and to close (`zatvori`), `natrag` |
| `POST /book/{session_id}` (`series=1` books the weekly repeat too), `POST /book/{session_id}/series` | member | a booking, a weekly series; `view=month` (with `month`, `day`) comes back to the month |
| `POST /cancel/{session_id}` | member | drops a booking (its gym training with it: `docs/gym-training.md`, rule 3); `view=month` as a booking |
| `GET /admin` | staff (a member 403) | "Termini", the weekly template's page, until 17.12.2026 (from the bar until 15.12.2026, then the raspored's "Tjedni predložak i postavke"); since then a redirect to `/raspored?uredi=grupni`, where its content went |
| `POST /admin/templates`, `POST /admin/oneoff` | staff | "Dodaj custom termin"'s two ways ("+ Termin" 15.–17.12.2026; Termini's two forms until then): `week` back to that week, since 17.12.2026 `natrag` (the edit mode's address) back to the edit mode; with neither, this week (Termini until then) |
| `GET /admin/templates/{id}`, `POST …/edit`, `…/delete` | staff | a weekly slot's form, "Uredi za svaki tjedan": `natrag` (a termin's panel's, the edit mode's list's) which its edit and "Ukloni za svaki tjedan" carry back; with none, `/raspored`. `…/toggle` ("Pauziraj") went on 17.12.2026: a 404 |
| `POST /admin/grupa` | staff | "Veličina grupe": how many every group termin takes; since 17.12.2026 in the edit mode of the group (on Termini until then), `natrag` back there |
| `GET /admin/session/{id}`, `POST …/cancel`, `POST …/dodaj`, `POST …/ukloni` | staff | a termin's roster; cancelling a termin ("Ukloni samo ovaj termin" / "Vrati termin" since 15.12.2026, its members told); since 10.12.2026 "Dodaj člana", a member added to a termin that has begun, and since 15.12.2026 to one still ahead, and "Ukloni" of a row added late (Booking, below). Since 17.12.2026 the termin's **window** (below, "A termin's window"), every form of it back to it: its panel on the raspored (`?okvir=1`) and the three posts' `natrag` (back to the raspored's week, the panel open again) went, from 15.12.2026 until then |
| `POST /admin/session/{id}/clan/{member}`, `POST …/zakljucaj`, `POST …/pin`, `POST /admin/otkljucaj`, `GET /admin/danas` | staff (the PIN's door: the lock's own account) | since 17.12.2026 the termin's window: a name (his training in the window), the gym tablet's lock and its PIN, its day's termini (`docs/staff.md`) |
| `POST /admin/dan/{day}/zatvori`, `POST /admin/dan/{day}/otvori` | staff | since 15.12.2026 "Zatvori cijeli dan" and "Otvori dan" (below, "A termin removed for its date, a day closed"); `natrag` back to the raspored |
| `GET /clanarine`, `POST /clanarine/{user_id}/uplata`, `…/produlji`, `…/ponisti`, `…/ponisti-produljenje`, `…/odgodi`, `…/treninga`, `…/napomena`, `…/ukloni` | admin | "Trenutne članarine": uplate recorded by hand, a plan extended by some days, the newest of the two undone, a plan's payment day set after its Kraj ("Odgodi uplatu", since 9.12.2026), the number of trainings of the member's own period ("Treninga", since 10.12.2026), staff's note on an uplata ("Napomena", since 10.12.2026), a plan removed |
| `GET /moja-clanarina` | member; staff see it to edit its texts | a member's own plans, his "Računi" |
| `GET /cjenik` | everyone (while `PUBLIC_PRICES=off`, members) | the price list, a card a service: it sells nothing |
| `POST /cjenik/stavka/nova`, `POST /cjenik/stavka/{id}/obrisi` | admin | a service of the price list: add, delete (`docs/copy.md`) |
| `GET /uplata/{plan}`, `…/podaci` (JSON), `…/kod.png` | member (a visitor logs in first) | a plan's payment window: the account, the amount, the reference, the code |
| `GET`/`POST /clanarine/podaci` | admin | "Podaci za uplatu": the account, the contact, the exact prices |
| `GET`/`POST /pretplata/{tier}` | member; the POST closed while staff act as him | an online tier's confirmation before its payment |
| `GET /uvjeti-koristenja`, `GET /ugovor-o-pretplati`, `GET /privatnost` | public | the legal texts (`docs/copy.md`) |
| `POST /profil/obavijesti`, `…/stanje`, `…/iskljuci`, `…/proba`, `…/kljuc` | the account logged in, not while acting (staff since 5.12.2026, from Poruke → Postavke) | push notifications in this browser (JSON); `…/kljuc` the app's key, for the reminder card |
| `GET /profil/kalendar/google?next=…`, `POST /profil/kalendar/google/odspoji` | the account logged in, not while acting; 404 while the connection is off (the start: also for an account it is not for) | his Google Calendar written by the app: Google's consent, from the raspored's card or Profil's and back there (`next`), "Odspoji" on Profil (below, "His termini in his own calendar"); Google answers at `/prijava/google/povratak` (`docs/shell.md`). The calendar link's routes (`GET /kalendar/{token}.ics`, `POST /profil/kalendar`, `…/novi`, `…/iskljuci`, 7.12.2026) went on 8.12.2026: a 404 |
| `POST /placanje/{plan}`, `…/promjena`, `POST /placanje/portal`, `POST /stripe/webhook` | member; Stripe | card subscriptions (dormant: no keys) |
| `GET /korisnici`, `POST /korisnici/{user_id}/obrisi` | staff (the owner's alone until 7.12.2026) | every account, a search; deleting a member's account (`docs/staff.md`) |
| `POST /korisnici/{user_id}/trainer` | owner | granting and taking the trainer role |
| `GET /statistika` | owner | uplate per plan and month, from the ledger |

Who may what among staff since 15.12.2026 (an admin, a Trener; `docs/staff.md`): "admin" above is an admin
or the owner (`_require_admin`), "staff" any staff. The accounts' routes (`/korisnici…`, the roles) are in
`docs/staff.md`.

## One booking mechanism

- A group class (`kind` "grupni") and an individual termin (`capacity = 1`) are one
  table, one `book()`. Every session carries a `kind`, one of `SESSION_KINDS`
  (grupni, individualni, poluindividualni, rehabilitacija, reformer; **`rehabilitacija` reads
  "Kineziterapija"** since 1.12.2026 (`PLAN_LABELS`): the key stays, it is stored, in
  addresses and on people's statements). **The kind, not the
  title, decides** which plan books a termin and who sees it. Termini of one hour stand
  in `SESSION_KINDS`' order everywhere (`db._kind_order`).
- **How many a group takes is kept in one place** (1.12.2026, the owner: "it should be 8
  everywhere. Lets store this number at only one place", and no exceptions):
  `gym_settings.group_size`, which he and the gym owner change in the raspored's edit
  mode of the group since 17.12.2026, on Termini until then ("Veličina grupe", 2 to 40,
  `db.set_group_size`). `models.GROUP_SIZE` is only what it starts as. A
  weekly group slot and a group termin keep no number of their own (`capacity` NULL: the
  CHECKs, `db.own_places`, which leaves out one a form sends); every other kind has one.
  **Read a termin's places with `db.places(row, db.group_size())`**, or a
  `sessions_between` row's `places`, never `capacity` by itself.
  - A change reaches every group termin that has not started, booked or not. **It takes
    nobody's booking**: a termin that holds more is full until enough cancel, and the
    flash says how many there are. A started termin keeps the size it had: the change
    writes it on those rows first.
  - Texts say the size as `{grupa}` (`docs/copy.md`). `tests/test_grupa.py` fails for a
    number anywhere else.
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
  being committed at that moment survives. A deletion ("Ukloni za svaki tjedan", a closed
  hour of the edit mode: `db._remove_slot`) takes the table `session_templates` first
  since 17.12.2026 (`db._SLOTS_LOCK`, SHARE ROW EXCLUSIVE), the edit mode's save's lock,
  then the termini, then the row.
- **"Pauziraj" went on 17.12.2026** (the owner: "I would remove the "pauziraj" option
  completely, this just makes things complicated"): its route, `POST
  /admin/templates/{id}/toggle`, and `db.set_template_active`. The column
  `session_templates.active` stays, so the release before this one still runs on the
  database (`DEPLOY.md`, a rollback; none is paused on production): a paused slot makes
  no termini (the materializations, a day's closing, a series read it), and opening its
  hour in the edit mode runs it again instead of making a second one. Until then a pause
  pruned as an edit does and "Aktiviraj" let the weeks materialize again.
- **An empty termin closes** `CLOSE_EMPTY_HOURS` (4) before it starts (`db.is_closed`:
  derived, never stored). One booking keeps it open to anyone until it starts. The
  calendar says "zatvoreno", dimmed, never crossed out.
- **A cancelled termin stays in the calendar, crossed out**, on purpose; a member may
  always drop a booking of one. Since 15.12.2026 ("removed" in the admin's words: below,
  "A termin removed for its date, a day closed") only in the calendar of a member who
  holds it; no other member sees it at all.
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
  **termini** (a plan held by termini has none for that day: none left, the ones left end
  before it, or unused ones have ended, each said so; a `MembershipRequired` too, so the
  page offers the way to more), **paket** (a tiered plan's cycle is spent), **popunjen**.
- The paket and the bought termini are counted under the member's membership row FOR
  UPDATE, taken after the session row. Everywhere both are taken, the session row comes first.
- **The group's size is last**: a booking of a group termin holds its row FOR SHARE until
  it is in (bookings never wait on each other), and a change of the size takes the started
  termini's rows first and the size's FOR UPDATE after them, the same order. So a change
  waits for the bookings under way and counts them, and the ones after it meet the new size.
- **Cancelling** is allowed until `CANCEL_CUTOFF_HOURS` (4) before the termin: one rule,
  `db.cancel_deadline`, asked by `cancel_booking` and by both calendar buttons; its
  number is printed from config in every sentence and in the reminder email. A booking
  inside the cutoff stays on the calendar with "Otkazivanje do 4 h prije termina" in
  place of its ✕. The same moment opens the termin's gym training for its member.
- **A weekly series** (`db.book_series`, offered after booking a templated session, or at
  once with `series=1`): the same slot on every later week of the window, cut at the
  plan's dospijeće (a plan held by termini: at the last day of the last of them, and no
  more weeks than it has termini for). Each date is materialized and judged by `book()`'s own rules; full,
  cancelled, closed and already-held dates are skipped and reported, a spent paket stops
  the run. A run that left a date out opens the dialog `#seriesDlg` (the redirect carries
  `booked=`, `skipped=`, `paket=`).
- **"Dodaj člana": staff add a member to a termin that has begun** (10.12.2026, the
  trainer through the owner: "Dodati mogucnost da ja mogu prijaviti osobu koja je dosla
  naknadno u termin. Samo admin. Npr netko dodje jer misli da je prijavio ili zaboravi
  prijaviti da ga mogu prijaviti ja"; the owner agreed each rule below the same day).
  Until then nobody, staff included, could book a termin that had started.
  - **Where and who**: the termin's roster, `POST /admin/session/{id}/dodaj` (`user_id`),
    staff alone (`_require_trainer`; while acting as a member the request is the
    member's: refused). A termin still ahead was booked as the member ("Gledaj kao član"),
    by every rule of `book()`, until 15.12.2026; since then the same button books him
    there (below, "Dodaj člana" on a termin still ahead).
  - **Which termini** (`db.late_refusal`): one that has begun or passed (`starts_at` ≤
    now), at most `db.LATE_DAYS` (7) Zagreb days back, not cancelled. Else, each its
    sentence: "Termin još nije počeo — rezerviraj ga kao član (Članovi → Gledaj kao
    član).", "Termin je stariji od 7 dana.", "Termin ne postoji ili je otkazan."; no such
    termin, 404.
  - **Waived**, because he stood in the hall: the start itself, a closed termin
    (`is_closed`), the booking window and the places (the roster may then read 9/8).
  - **What still holds** (`db.add_late`, in this order, each its sentence): an account
    that is gone ("Član više nema račun."); a member's account alone, never staff's or the
    owner's ("U termin se dodaje samo član."); not on the roster already ("Član je već na
    popisu."); a plan of the termin's kind that covers that day, whatever its state today:
    by the month a day his calendar tints as paid or due (`models.covered_days` over
    `db.paid_spans`: the paid time and the 7 days to dospijeće; a day after dospijeće or
    before the plan began is not covered: "Član nema članarinu „Grupni trening” koja
    pokriva taj dan — evidentiraj uplatu s početkom na taj dan ili ranije."); by termini
    one of his bought termini for that day (`Membership.takes`, booking's rule), which the
    add then uses as his own booking would ("Član nema termin za taj dan — evidentiraj
    uplatu s početkom na taj dan ili ranije."; both sentences name the way out since the
    review of 11.12.2026: an uplata recorded after the termin's day, or termini bought
    after it began, start too late to cover it unless staff type its Početak back); and a
    place in his paket in
    the cycle that holds the day (`_cycle_used` against `quota_on`: "Paket je iskorišten (8
    od 8) — povećaj „Treninga u razdoblju” na Članarinama pa ga dodaj.").
  - **For him it is an ordinary `Booking`**: his history, his count and his gym training
    of that termin follow by themselves. **Nobody is told**: no notification, no email.
    His Google Calendar is left as it would be had he booked it himself before it began
    (`gcal_sync.soon_termin`, "His termini in his own calendar" below).
  - **The trace**: `bookings.added_by`, the staff account (SET NULL with it; migration
    `93ad451b36ea`), set by this add alone. The roster marks such a row ("dodano naknadno ·
    Amir Trener") and gives it alone "Ukloni" (`POST …/ukloni`, `db.remove_late`, asking
    first): the booking goes, so its place in the paket, or his bought termin, is his
    again, and its gym training goes as a cancelled booking's does (`docs/gym-training.md`,
    rule 3). A member's own booking is never removed there ("Ukloniti se može samo član
    dodan naknadno."). A staff account deleted takes its key with it: the row then reads
    as his own. The flashes: "Dodano u termin: Ivan Horvat." / "Uklonjeno iz termina: Ivan
    Horvat."; the log one line each, ids alone (`[roster] member 12 added to termin 345 by
    3`).
  - **Locks**, `book()`'s order: the session row FOR UPDATE (two adds of one member take
    turns: the second finds him on the roster), his row as `_refusal` holds it
    (`_member_held`), then his membership row of the termin's kind FOR UPDATE before his
    paket or his termini are counted: an add and his own booking of another termin for
    the paket's last place take turns on it, and one goes in. "Ukloni": the booking row FOR
    UPDATE, then its training's.
  - **The page**: on a termin that qualifies, "Dodaj člana" above the roster (Razgovori's
    "Nova poruka": a details whose summary is the button; open, a card with one line on
    what the add does, the search shown by the script, every member not on the roster,
    each name one submit); from 15.12.2026 in the termin's panel on the raspored too,
    since 17.12.2026 its window's "Termin" (`_roster.html`, the two share it).
- **"Dodaj člana" on a termin still ahead** (15.12.2026; the owner: "Dodaj člana" may work
  for a termin still ahead too). The same button, search and route (`POST …/dodaj`), the
  route choosing by the termin's start: one that has begun is `add_late`'s, above, its
  rules and sentences unchanged (`late_refusal`'s "Termin još nije počeo — …" stays its
  own, no longer reached from the page); one ahead is **`db.add_ahead`'s: booked by every
  rule of `book()`** (`_refusal` as it is: the window, a running plan of the kind, its
  dospijeće, his bought termini, the paket, the places, a closed termin), offered on every
  termin ahead that is not removed. Its lead says which it is ("Rezervira termin u ime
  člana, po svim pravilima rezervacije: broji mu se u članarinu, a član dobiva obavijest
  da je upisan."; the late one's "Za člana koji je došao, …").
  - **Refused**, nothing written, in `_refusal`'s order: the termin's own as `book()` says
    them ("Termin ne postoji ili je otkazan.", "Termin je već počeo ili prošao.", "Termin
    je zatvoren.", "Rezervacije su moguće do …"); then the account, as `add_late` says it
    ("Član više nema račun.", "U termin se dodaje samo član."); then the member's in the
    words staff read for a late add where there are some (`db._ahead_refusal`): "Član je
    već na popisu.", `LATE_NO_PLAN` (no plan of the kind running), `LATE_NO_SLOT` (none of
    his bought termini for that day), `LATE_PAKET` with its count, and after the plan's
    dospijeće the training's add's "Uplata člana najkasnije do 8.5. — za kasniji dan
    članarinu treba produljiti." (`gym_after_due`); "Termin je popunjen." as it is.
  - **A Trener reads three of them otherwise** (16.12.2026, here and on a termin that has
    begun; the owner, of the paket's sentence that sent a Trener to a page he cannot
    open: "Yes, reword it"): uplate and Članarine are an admin's alone, so `LATE_NO_PLAN`,
    `LATE_NO_SLOT` and `LATE_PAKET` end "… — javi adminu da evidentira uplatu s početkom
    na taj dan ili ranije." and "… — javi adminu da poveća „Treninga u razdoblju” pa ga
    dodaj." (`db._late_words`; the route passes `_is_admin`, `add_late` and `add_ahead`
    take `admin`). The rules are the same.
  - **For him an ordinary booking with no `added_by`**: the mark "dodano naknadno" and
    its "Ukloni" are a late arrival's; this one he drops himself like any of his (until
    the cutoff), or staff as him. His Google Calendar follows as after any booking
    (`gcal_sync.soon`), and **he is told**: a push notification, "Novi termin u tvom
    rasporedu", "Grupni trening, srijeda 16.12. u 18:00." (`reminders.tell_added`; its tag
    the termin's, `termin-<id>`; it opens that day of his month); no email. The flash and
    the log line are the late add's.
  - **Locks**: `book()`'s, the session row FOR UPDATE first, then `_refusal`'s.

## `/raspored`

- **A member sees the termini of his running gym plans alone**, and any he holds already
  (so he can always drop it). With no gym plan running he sees all of them, none to book
  (the owner's choice, 30.11.2026). The list hides, it never admits: `book()` asks for the
  plan. Staff see everything in both views; staff acting as a member see his.
- **A member**: the week with "Moje rezervacije"; "Tvoj sljedeći termin" under the week's
  head (the soonest booking, its ✕, "Upiši trening →" while its gym training is open),
  and since 8.12.2026 his Google Calendar's card right under it, in its place when he has
  none (`#gkal`, while the connection is offered to him and not working: below, "His
  termini in his own calendar"). With no running plan that books termini, one line under the termini: "Nemaš
  aktivnu članarinu — bez nje rezervacija nije moguća." with "Odaberi plan →", which leads
  to the gym's cards on the front page (`/#dvorana`: `/cjenik` sells nothing). A
  termin after his dospijeće offers nothing; the week says once, with the plan's two
  dates in a member's words (Memberships, "What a member reads"), "Članarina vrijedi do
  1.5.2026. Uplata najkasnije do 8.5.2026. — za kasnije termine produlji članarinu."
  ("Članarina vrijedi do 8.5. — …", dospijeće alone, until 15.12.2026).
- **"Ispuni upitnik prije treninga"** (1.12.2026, the owner: "optional with an option to
  postpone the notification for a month, but it never goes away until the user fills it
  out"): a card above the week and the month for a member with a gym plan running who
  never filled the questionnaire (`db.upitnik_due`). It stops no booking and has no ✕:
  "Podsjeti me za mjesec dana" (`POST /upitnik/odgodi`, the member's own, refused while
  staff act as him) puts it away until `User.upitnik_remind_on`, the same day next month,
  as often as he likes; only the filled questionnaire ends it.
- **On phones (≤ 860 px) one day at a time**: a day strip (the chosen day filled, today
  ringed, a dot on days with his booking), `?day=` kept through every reload and form, a
  sideways swipe moves a day; each termin is one 56 px row whose title is clamped to one
  line; a row with an action opens the bottom sheet `#sheet` ("Rezerviraj", with the
  weekly-repeat checkbox on templated slots, or "Otkaži rezervaciju"). Without JS the
  phone keeps the agenda of cards. **Since 7.12.2026 the week looks like the month**
  (the owner: "we can adjust it to the deisgn of the calendar in the monthly layout"):
  the interval's line and the strip are one card, the line its top, the strip one row
  of the month (each day its weekday over the month's cell), the chosen day the red
  fill. The script shows the strip on a phone alone and hides it as the width grows,
  so the line is the card's top only while the strip is seen; without JS, in an empty
  week and from 861 px the line stays on the page as before.
  **The legend** (the month's, a swatch a word, each word a slot) is every reader's since
  7.12.2026, staff's too, whose own month has no tint and no dot (the owner: "Can we add
  the same legend from this image, even if the user does not have a subscription"), and
  the week has it as well ("Lets also add a legend under the week view"): under the
  days in the phone's card, and from 861 px a line under the interval, both without the
  bar's word.
- **One head at every width** (30.11.2026): the title with two icons at its right end
  (the week, the month; no words, their names are aria-labels), then, under a member's
  next-termin card and right above the days, the interval centred between its two arrows
  ("30.11. – 6.12.2026."), in the same place in both views. No "danas": the tab leads to
  it. **The month** (`?view=month&month=YYYY-MM`, for staff too; bigger from 861 px): a
  tap on a day opens that day's termini under it (below; its week until 15.12.2026); its
  own days are in full ink, other months' muted. **Since 5.12.2026 the month opens
  `/raspored`** (the owner: "on raspored the monthly view like this is the default view
  opened"); the week when one is asked for (`?view=week`, `?week=`, a `?day=` without
  `view=month`, or what a booking made in the week comes back with). The week is reached
  from the month by its icon alone; the icon leads to the open day's week.
- **The month's day** (15.12.2026, the owner: "In the raspored then on the monthly view,
  when pressing a certain day, I shouldnt be sent to the weekly layout, but I should be
  shown the slots only for that day similarly how the calendar in the Karton works. The
  user should be able to see something changes when he presses on a certain day … My
  first guess is to put the slots just below the calendar because they dont fit next to
  the calendar on the phone layout"). The zone under the month's card (`#dan`,
  `_raspored_dan.html`'s `zone`, at every width, as wide as the card):
  - **The panel**: a heading naming the day ("Srijeda 16.12.2026."), then its termini as
    the phone's week has them (the same 56 px rows, `_raspored_dan.html`'s `row`, in the
    week's card; the rows' look is the week's, shown at every width here), the same
    `#sheet` behind a row with something to do ("Rezerviraj" with the weekly repeat,
    "Otkaži rezervaciju"). Its termini are the week's rule (`app._termini_days`, which the
    week uses too): a member's own gym plans' and any he holds, all of them with none; staff
    every one, the admin view's rows leading to the roster, the member view's booking
    nothing. Under them the week's sentences for a day: "Nema termina"; past the booking
    window "Termini se objavljuju 4 tjedna unaprijed." and no termin; staff's member view
    "Admin račun ne rezervira termine."; no running plan the gate ("Nemaš aktivnu
    članarinu — bez nje rezervacija nije moguća." and "Odaberi plan →"); termini after his
    dospijeće the plan's dates and the way to renew (the week's line). Then the month's own
    line, the plan's two dates or, with no plan, "Nemaš aktivnu članarinu za treninge u
    dvorani." and "Odaberi plan →", unless the panel just said the same (no plan, a day
    after dospijeće): it is in the zone so a day's swap takes it along.
  - **Which day is open**: `?view=month&day=YYYY-MM-DD`, in the month `month=` names when
    that month's grid holds the day (another month's day tapped in it keeps the grid),
    else the day's own month (`app._month_day`); with none named (or none that is a date
    of 2020–2100) today when the month shown is today's, else none, and one muted line
    asks for one (`raspored.month.pick`). The arrows lead to another month with no day,
    but today in today's month.
  - **The mark**: the open day is pressed (`aria-pressed`, the days are `role="button"`
    links), the strip's chosen day: the red fill drawn in from the cell's edge (the
    designer's layer), the number and a booking's dot white, the busy bar in that ink; a
    paid day's green under it as the strip's, a due day's dashed gold edge and today's ring
    (`aria-current="date"`) around it.
  - **Without the script** a day is a link, `?view=month&day=…#mjesec` (`month=` for
    another month's day): the page with that day, at the card's top (`#mjesec`'s
    `scroll-margin-top`, just under the top bar). **With it** a tap loads no page: the day
    is pressed at once, its zone is fetched (the same address with `?okvir=1`: the zone
    alone, the page's own guards, a member's own view) and swapped in, the address follows
    (`history.replaceState`, so a reload and the back button keep the day), and so do the
    forms that carry the shown day and the week's icon; only the newest answer counts, and
    a failed one (or a login page) follows the link. Space presses a day as Enter does.
  - **Seen on a phone**: when the panel's heading is not on the screen after the tap (the
    month fills a 390 × 844 screen), the month's card's top scrolls up just under the top
    bar, so the calendar and the heading with its first rows are seen; smooth, instant
    under reduced motion; no scroll when the heading is seen already.
  - **What a booking comes back to**: the month's forms (its day's sheet, the ✕ of "Tvoj
    sljedeći termin" and "Moje rezervacije" on the month, the repeat offered after a booking
    made there) send `view=month`, `month` (the grid shown) and `day` (the open day), and
    `app._redirect_back` comes back to `?view=month&month=…&day=…` with the flash; the
    week's forms send no view and come back to the week, as ever.
- **A day's busy bar** (5.12.2026, the owner's choice "Busy bar"; `app._month_load`): a
  thin bar under a day's number that fills with the share of its places taken; a track
  alone, termini all free; none, no termin that day. The termini counted are the ones the
  viewer's week shows (a member's own gym plans' and any he holds, all of them with none,
  every one for staff), never a canceled one, and for a member none past the booking
  window. No words under it (its "N termina" / "N slobodnih" lines went the same
  evening, the owner: "Please remove "7 termina 7 slobodnih" text from here
  completely"). A past day's bar is fainter. The month makes the window's termini with
  `db.materialize_weeks`, one statement for its weeks (its day's zone alone, `?okvir=1`,
  its day's week, one statement too).
- **The plan's colours**, in the month (other months' days too, lighter), on the phone's
  strip and on the desktop's columns: green on each day a gym
  plan of his has paid for, amber where only a grace week covers it
  (`models.covered_days`); his bookings are dotted. Staff's are the days alone. Since
  7.12.2026 (the designer's layer) the month's covered day is a deep green fill under a
  white number and a grace day a dashed gold ring, the strip's days the same (they are
  the month's cells); today, in the month too, is ringed in the red used everywhere, 2px
  (the owner: "In the calendar "danas" should be encircled in a dark red color"), on the
  strip whether chosen or not. The desktop's columns: a covered day's head the deep
  green, a grace day's column a dashed gold edge, today's column a red edge (no longer
  a red head; "Moje rezervacije" keeps its red head); a phone's card of the chosen
  day, whose head the strip replaces, takes its column's edge.
  **Every paid month keeps its colour** after a renewal: `db.paid_spans` works out the
  past from the live uplate and extensions recorded since the membership's row was made,
  each by the rule that set the real dates (an uplata by `next_cycle` on the day it was
  recorded; since 7.12.2026 one whose period staff typed by its typed dates, which end
  what was paid before at its Početak), and **only where they end exactly on today's
  `next_payment`**. Otherwise the running period alone is coloured, never a guess. A plan
  removed and added again is a new row.
- **A staff account follows its view** (`docs/staff.md`): in the admin view the week with
  its rosters (each termin leads to `/admin/session/<id>`; since 17.12.2026 its window,
  its panel from 15.12.2026, below); in the member view the member's calendar with nothing to book and "Admin račun
  ne rezervira termine.". In both: every termin, every week, no window, no gate, no
  series.
- `?week=` outside 2020–2100, or garbage, is today's week.
- Every text is a slot (`raspored.*`); a sentence around a value stays code. Staff's own
  chrome of the admin view is fixed text (`_raspored_admin.html`, `_roster.html`: staff
  templates for `tests/test_copy_rule.py`).

## The admin's raspored (15.12.2026)

The owner: "When a trainer selects a certain timeslot in the "raspored" he should see who
is currently on this training time slot and then he should be able to enter their profile
… i.e. "vidi kao clan" opens up"; "When editing the "raspored", Amir can only change the
template which is then fixed for all weeks … We need to allow the change of the fixed
template week by week. For example, an option to remove certain training slots only for
that particular week. In the termini tab, we should also have a dropdown which then
selects which "tip termina" is shown. I'm thinking if we could actually have all this in
the raspored tab with the weekly view by default of the Admin view instead of even having
the Termini tab … I would keep the look of the current Raspored tab with the colored
number showing the number of "Polaznici" of each time slot." For staff in the **admin
view** alone (`app._admin_view`), any staff (a Trener too: `_require_trainer` routes); a
member's raspored and the member view are as they were, but for a removed termin (next
section).

- **It opens on the week**, today's (`/raspored` with nothing asked); the month is its
  icon's, as ever. A member's, and staff's member view, open on the month.
- **The bar above the week and the month** (`_raspored_admin.html`'s `toolbar`): "Tip
  termina", a labelled select ("Svi tipovi", then each of `SESSION_KINDS` by its
  `PLAN_LABELS` name; with the script a choice shows at once, without it "Prikaži"),
  "Uredi tjedni raspored" (since 17.12.2026: a form to the edit mode of the kind shown,
  the group's while every kind is, with the day shown, `data-shown-day`; next section)
  and "Dodaj custom termin" (the week's). One wrapping row: under each other on a phone.
  "+ Termin" and "Tjedni predložak i postavke" (`/admin`, Termini) until 17.12.2026 (the
  owner: "why did we keep the "tjedni predlozak i postavke" button. Can't he edit
  everything from the raspored tab now? … I would remove the "tjedni predlozak i
  postavke" button completely").
- **"Tip termina"** is kept in the staff account's session (`tip`): set by `?tip=<kind>`,
  cleared by `?tip=svi` (or any value that is no kind), so it holds across the week's
  arrows, the two views, a day's tap, a form's way back and with no script (the select's
  form carries the shown week and day, or the month and its open day, `data-shown-day`).
  It narrows the admin view alone: the week's termini, the month's day panel (its zone
  too) and the month's busy bars (`_termini_days`' and `_month_load`'s `kind`); never a
  member's raspored, nor staff's member view (the choice stays for the next admin view).
  A narrowed page says so under the bar: "Prikazani su samo termini tipa **Reformer**."
  and "Prikaži sve". A day's tools count every kind whatever is shown.
- **A tap on a termin opens its window** (since 17.12.2026, the owner: "a window which
  opens when he clicks on a particular training slot … We would replace the current
  popup we currently have with that"): the week's rows and cards ("Polaznici n/8", whose
  look stays) and the month's day's rows lead to `/admin/session/<id>` and simply go
  there, a page (below, "A termin's window"). From 15.12.2026 until then the tap opened
  the termin's panel in place (`#terminDlg`, filled from that route with `?okvir=1`), whose
  forms came back to the raspored's week with it open again (`natrag`,
  `?termin=<id>`): the dialog, its script, the `?okvir=1` answer and that way back went
  with it.
- **A day's tools** (`app._day_tools`, `_raspored_admin.html`'s `day_tools`), under the
  head of each column of the week (from 861px "Zatvori dan", the full words on a phone,
  the head's long and short words' switch) and under the month's day's heading:
  "Zatvori cijeli dan" while the day has a termin ahead that is not removed (or, past
  the booking window, a weekly slot it does not hold yet); on a closed day, one with
  nothing ahead left to remove and something removed, "zatvoreno" (the alert's ink
  beside her red dot) and "Otvori dan". Each asks first with its counts: the termini it
  removes or brings back (every kind) and the members it tells (`db.holders`, one
  statement for the page).
- **"Dodaj custom termin"** (`#noviDlg`, `_raspored_admin.html`'s `novi_dialog`; "+
  Termin" until 17.12.2026, the owner: "If there is a special kind of training which is
  longer or shorter than 60 minutes. He can still add it via the +Termin which we ill
  rename to "Dodaj custom termin""): one dialog with the fields of Termini's two forms
  (Naziv, Tip termina, Datum or Dan, Početak, Trajanje, the places where the kind has its
  own, Napomena) and one choice, "Samo ovaj datum" or "Svaki tjedan": the script sets the
  form's action, `/admin/oneoff` or `/admin/templates`, and disables the other's day
  field. It opens on the day the week shows (its date, its weekday) and the filter's
  kind. Back to the week of that date on that day, with a flash ("Termin je dodan." /
  "Termin je dodan u tjedni raspored: ponavlja se svaki tjedan."), a refusal back to the
  week it was opened on; from the edit mode (next section) back to the edit mode. Its
  dialog needs the script, so its ways in are drawn `hidden` and the script shows them
  (its way without one was Termini's forms, `/admin#nova`, until 17.12.2026). The empty
  week's "Dodaj ih u rasporedu →" opens the dialog too.

## The weekly timetable's edit mode (17.12.2026)

The owner: "Can we make this editing of the raspored user friendly in the sense that not
every termin has to be entered manually but I choose "tip termina" on the raspored, go to
edit mode and then I can see every hourly time slot which is not yet selected as open and
then he can change the template just by clicking to activate or not activate a certain
timeslot. Similar for all other "tip termina""; the same day "Dont put the grid on
weekends please". `/raspored?uredi=<kind>` (`app._weekly_edit`, `raspored_uredi.html`):
the admin view's alone, any staff (a Trener too); any other value, a member, staff's
member view: the raspored as it is. No week's arrows, no day's tools, no termini: the
weekly timetable is no week's.

- **The head**: "Uređivanje tjednog rasporeda", then the kind's name and how it works
  ("Dodirni sat da ga otvoriš ili zatvoriš. Vrijedi za svaki tjedan, a sprema se tek na
  „Spremi promjene”."). **The bar**: the kind's select (the toolbar's "Tip termina"
  without "Svi tipovi"; with the script another kind shows at once, without it
  "Prikaži"; the session's filter is not touched), "Dodaj custom termin" and "Gotovo",
  back to the week of `day` (the day the raspored showed; with none, `/raspored`).
- **The grid**: five columns, Monday to Friday (no Saturday, no Sunday, whatever the kind
  holds), a row for every hour's start from 06:00 to 21:00 (`app.GRID_HOURS`) and for any
  other hour where an open cell stands. A cell is a weekday and an hour of the kind
  (`db.grid_cell`): **open** while a plain weekly slot of the kind stands there (60
  minutes, on the hour, running), else **closed**; an open one knows how many of its
  termini ahead hold a booking and are not removed (`data-booked`, `db.weekly_hours`).
  A tap marks a cell to be opened or closed, a second takes the mark back; nothing is
  written by a tap. Its four looks differ by more than colour: closed the inset grey, no
  sign; open the calendars' deep green under a white ✓; to be opened a light green
  inside a dashed red edge under a red +; to be closed the grey inside the dashed red
  edge under a red −; a legend above the grid names them. A screen reader hears
  "ponedjeljak 07:00, otvoren" (", zatvara se" while marked); with the script a cell is
  a button (`aria-pressed`). Five columns fit a 360px phone with no sideways scroll, a
  cell 44px tall.
- **The bar at the window's foot** (`.ud-bar`, sticky in the form; over the editor's ✎
  for an admin), while a cell is marked: what a save does in words ("3 termina se
  otvaraju, 2 se zatvaraju"), "Odbaci" (the form's reset) and "Spremi promjene".
- **Questions** (base.html's styled confirm, never a native one): a save that closes
  hours whose termini ahead hold bookings asks first with their number and the way to
  them ("Rezervirani termini zatvorenih sati ostaju u rasporedu: 4. Ukloni ih
  pojedinačno, „Ukloni samo ovaj termin”, pa članovi dobivaju obavijest."); while marks
  wait, another kind, "Gotovo", any link and any form of the page ask "Odbaciti označene
  promjene?" first (a dialog's ✕ does not).
- **Without the script** each cell is a checkbox of the one form (its name `otvori` on a
  closed cell, `zatvori` on an open one), its mark's look by `:checked`, the bar by
  `:has`, "Odbaci" the form's reset: the save works the same, with no count in words and
  no question. "Dodaj custom termin" needs the script (not drawn without it).
- **Saving** (`POST /raspored/predlozak`, `db.set_weekly_hours`, one transaction): the
  marks alone, never the whole grid, so a page drawn before another account's save never
  undoes it. A cell to open with no slot gets a new weekly slot of 60 minutes, its title
  the one most of the kind's running slots carry (a tie: the oldest slot's; none, the
  kind's `PLAN_LABELS` name), its places for every kind but the group the number most of
  them carry (none: 1), a group's none (the one size), no note; a cell that holds a
  paused slot ("Pauziraj"'s leftover) gets it running again instead. A cell to close:
  each running slot in it goes as "Ukloni za svaki tjedan" takes one (its termini ahead
  nobody booked go; the booked, the removed and the past stay, no longer the slot's). A
  mark another account answered first (a cell to open that is open, to close that is
  closed) is skipped. Back to the edit mode with a flash that counts and says what
  stayed: "Tjedni raspored je promijenjen: otvoreno 3, zatvoreno 2. Rezervirani termini
  zatvorenih sati ostaju u rasporedu: 4." (a zero part left out; the last sentence only
  with such termini; "Ništa nije promijenjeno: tjedni raspored je već takav." for none).
  Refused, nothing written: a mark of a Saturday or a Sunday (`db.WEEKEND_REFUSAL`:
  "Subota i nedjelja nisu u tjednoj mreži: termin za vikend dodaj s „Dodaj custom
  termin”, Svaki tjedan."), a cell that is no weekday's hour, one marked both ways, a kind
  that is none (`db.CELL_REFUSAL`). One log line, counts and ids alone: `[raspored]
  weekly grupni by 3: opened 2, closed 1, kept 4`.
- **Locks**: the table `session_templates` first (`db._SLOTS_LOCK`, SHARE ROW EXCLUSIVE:
  no other save, slot's add, edit or deletion shares it; a week's materialization, which
  reads the slots, never waits on it), so a second save waits for the first and reads
  what it wrote: two saves at once never make two slots for one cell
  (`tests/test_raspored_uredi.py`, two connections). Then each closing slot's termini
  (FOR UPDATE in `starts_at` order), then its row.
- **Under the grid**: "Posebni termini u tjednom rasporedu", the kind's running slots
  that are no cell (another length, another minute, a Saturday's or a Sunday's), each
  its day and time, its title and "Uredi" (its form, which comes back here); none, no
  list. A weekend's slot or one of another length is added with "Dodaj custom termin"
  ("Svaki tjedan"). Then for the group "Veličina grupe" (`id="grupa"`, Termini's form
  until that day: its number, 2 to 40, "Spremi"), back here with its flash; the places'
  hint in the dialog and the slot's form leads to `/raspored?uredi=grupni#grupa`.
- **The weekly slot's form** (`template_edit.html`, "Uredi za svaki tjedan"): its crumb
  "Raspored / <title>", to `natrag` or `/raspored`; "Obriši stavku" is "Ukloni za svaki
  tjedan" since that day, asking "„Grupni trening”, ponedjeljak 07:00–08:00. Budući
  termini koje nitko nije rezervirao nestaju iz rasporeda; rezervirani ostaju na svojim
  datumima (…)"; its flashes "Promjena je spremljena u tjednom rasporedu. …" and "Termin
  je uklonjen iz tjednog rasporeda. …".

## A termin's window (17.12.2026)

The owner: "we built a feature where Amir can choose a particular timeslot and see who
booked the training on that time slot. What we need to implement is a window which opens
when he clicks on a particular training slot … the goal is for him to setup a tablet in
the middle of the gym and then people can use the tablet instead of their phones to
track their trainings … On one swipe to the left or right or by selecting their names
they go to their own training". The termin's page, `/admin/session/{id}`
(`app.session_roster`, staff: `_require_trainer`, a Trener too), drawn by `roster.html`
under the window's head (`_tablet.html`, from base.html's `tablet`):

- **The head**: unlocked "← Raspored" (the termin's week, on its day: `?week=…&day=…`);
  the day (its kicker), the time and the title (the page's h1), its facts (the kind, the
  duration, the places taken and all, "uklonjen" when removed) and its note (a templated
  termin's slot's); on a termin of today that is not removed "Zaključaj za dvoranu" (the
  gym tablet's lock, `docs/staff.md`), on another a line saying the lock is a termin of
  today's.
- **The names strip**: first the chip "Termin", then a chip for every member booked on
  the termin (staff booked on it have none), in the alphabet's order of their names,
  folded as `qmtFold` folds them (`models.fold`: Čedo before Cvita); each the whole name
  in its status's colour, its training's mark ("2/6", "✓") and its pause counting
  (`docs/gym-training.md`); the one on screen marked (`aria-current`, a ring in the
  red). With many names the strip scrolls sideways inside itself, never the page; a chip
  is 44px tall. Each name is a form (`POST /admin/session/{id}/clan/{member}`): his
  training of the termin in the window, by acting's third way (`docs/staff.md`).
- **"Termin"** is what the panel was: "Dodaj člana" (Booking, above), who is on it, each
  the name in its status colour and "Kao član →" (his WHOLE app, `POST /kao/{id}`,
  "Izađi" back to the window), a late arrival marked with its "Ukloni"; "Ukloni samo ovaj
  termin" (a quiet pill; its question carries the red), for a removed one "Vrati
  termin"; "Uredi za svaki tjedan" for a termin of the weekly template, to its slot's
  form (`/admin/templates/{id}?natrag=…`), which comes back to the raspored's week of that
  termin after a save or a delete. Every form of it comes back to the window.
- **Locked for the gym** the window is the tablet's (`docs/staff.md`, "The gym's
  tablet"): the name picker, "Termini danas" (`GET /admin/danas`), "Otključaj".

## A termin removed for its date, a day closed (15.12.2026)

The owner: "an option to remove certain training slots only for that particular week";
asked, booked members are told ("Yes, notification"), removing one date and adding
another is enough ("Yes, that is enough": no moving of a single date), and "Zatvori
cijeli dan" for holidays ("Yes"). The route and the flag are the cancel's of before (`POST
/admin/session/{id}/cancel`, `TrainingSession.canceled`); the admin's word is "ukloni" /
"uklonjen", a member's "otkazan".

- **Removed** ("Ukloni samo ovaj termin", `db.set_session_canceled`): asks first
  (`data-confirm`): the date and time, how many hold it ("Na njemu su 3 člana: dobivaju
  obavijest i email da je otkazan.", "Nitko ga nije rezervirao.", for one that has begun
  "Termin je već počeo, pa nitko ne dobiva obavijest.") and that no other member sees it.
  The weeks after it stay as the weekly slot has them.
- **Who is told**: every member who holds a booking on it, after the response
  (`reminders.tell_changed`, a background task), **a push notification and an email**,
  whatever the reminders' switches: "Termin je otkazan", "Grupni trening, srijeda 16.12. u
  18:00." (its tag the termin's, `termin-<id>`, opening that day of his month); the email
  in the reminders' layout (`mailer.send_termini_changed`: kicker "Raspored", the termin's
  row as the day-before reminder lists it, "Drugi termin možeš rezervirati u
  rasporedu."). "Vrati termin" tells the members who hold it then: "Termin se ipak
  održava", the email "… ipak se održava, a tvoja rezervacija vrijedi" and the cutoff's
  note (one who dropped it meanwhile holds nothing and is not told). **Nobody for a termin
  that has begun** (removed and restored as ever). One log line, ids alone: `[raspored]
  termin 345 removed by 3; members told: [12, 15]`. Nothing is claimed: the write itself
  decides who is told (below), and a send that failed is a log line, not tried again.
- **Who sees it**: a member who holds a booking on it sees it crossed out, as before, and
  may drop it ("Tvoj sljedeći termin", "Moje rezervacije", his week and day); **no other
  member sees it at all** (`_termini_days`: not in the week, not in the month's day
  panel; the busy bars never counted one); staff see it "uklonjen" (the week's card and
  row, the window) with "Vrati termin". Staff's member view shows it as a member who holds
  it would.
- **Closing a day** ("Zatvori cijeli dan", `POST /admin/dan/{day}/zatvori`,
  `db.set_day_removed`): every termin of that date that has not begun and is not removed,
  removed by the rule above; each member who holds one of them gets **one** notification
  and **one** email listing his termini of that day ("Termini su otkazani" for two or
  more; tag `dan-<date>`). A date past the booking window has no termini yet: closing it
  makes its weekly slots' termini first (`_materialize`, the active slots of that
  weekday), removed, so the date stays closed when the window reaches it (a removed
  termin's row is what keeps its date removed: a week's materialization makes nothing
  where one stands). **"Otvori dan"** (`…/otvori`) brings back every removed termin of
  that date that has not begun, the ones removed one by one too, and tells their members
  as "Vrati termin" does, one notification and one email each listing his. The flashes
  say how many termini and how many members ("Dan je zatvoren: 5 termina je uklonjeno. 3
  člana dobivaju obavijest i email."); one log line each, ids alone. A slot added later
  on that weekday, or one paused and run again, makes a live termin on a closed date;
  so does an edit of its slot's time.
- **Locks** (`db._set_removed`): the termini's rows FOR UPDATE in (starts_at, id) order
  (the order `book_series` and `_prune_future_unbooked` lock a template's dates in), then
  one UPDATE that turns only a flag that is still the other way (a day: only a termin that
  has not begun), RETURNING what it turned; whose bookings those hold is read after it.
  A booking at that moment holds its termin's row: it goes in first and its member is
  told, or it waits and meets a removed termin ("otkazan"). Two staff removing or closing
  at once: the second waits on the rows and turns nothing, so it tells nobody; each
  member is told once (`tests/test_raspored_admin.py`, two connections). Closing a day
  materializes first, in the slots' id order (a week view's).
- **A booking on a removed termin and the paket** (found on 15.12.2026, unchanged): it
  counts nowhere while the termin is removed. `_cycle_used` (the paket's one count:
  `book()`, the series, "n od N", staff's adds) and `trust_counts` / `cycle_counts`
  (`/clanarine`) leave cancelled termini out, and for a plan held by termini
  `fill_slots` does, so his bought termin is his again; the day-before reminder, the
  Sunday one and his Google Calendar leave it out too. Brought back, the booking counts
  again, with no check against the paket: a member who booked another termin meanwhile
  may then be over it ("9 od 8").

## Memberships

- Seven `PLAN_TYPES`: the five `SESSION_KINDS`, `online`, `prehrana`. `book()` refuses
  unless the member has a running plan of the termin's kind.
- **A plan is held in one of two ways** (the CHECK `ck_memberships_month_or_slots`):
  **by the month** (`next_payment`: everything below about cycles, dospijeće, grace and
  pakets) or **by termini** (`packs`).
- **By termini** (`models.SLOT_PLANS`: individualni, rehabilitacija, reformer; the owner,
  30.11.2026; poluindividualni is by the month, on `/moja-clanarina`, **never on the front
  page**). An uplata buys 1 to `SLOTS_MAX` (100).
  - **Each uplata's termini last a month** (the gym owner, the evening of 30.11.2026:
    "an expiry date of one month, unless Amir prolongs them manually"; until then they
    never expired): `Pack`, its last day (`until`) the same day next month, that day
    included, with no grace week. **Only "Produlji" moves a date, never another uplata**,
    so a member may hold several, each with its own. Unused after its last day, they are
    gone unless staff prolong them; a booking already made stays.
  - **What is used is read from the bookings, never stored** (`db.fill_slots`, one
    statement a list, under the row's lock where it decides): the live bookings of the
    kind from the first uplata on, and the trainings staff count against the plan (one
    held when there were none uses one of the day it was recorded). So a booking dropped
    in time, or a termin the trainer cancels, gives its termin back by itself. A row
    nobody read raises: never ask one past `fill_slots`.
  - **`models.share_out`** gives each use a termin of the uplata that ends first among
    those that hold its day, so as many are covered as can be (checked against every way
    there is). **`Membership.takes`** is the one rule for booking, the series and staff's
    trainings: one is booked only when every use, it included, is covered. Never compare
    `slots_left` with a day: a termin left may end before it.
  - **"Produlji"** asks which uplata's unused termini (the last three ended ones too) and
    adds the days to their last day, or to today once that has passed. Its undo shares
    one order with the uplate's.
  - The plan runs while a termin is left that has not ended, and then until the end of
    the day after the last one booked (its training is still the member's to write);
    never amber. The tint is green from an uplata to its last day, or, once all are used,
    to the last of them.
  - How many are left and until when is on `/moja-clanarina`, under the raspored and on
    `/clanarine`; unused ones are reminded of before they end (Reminders).
  - An uplata undone may leave uses nothing covers: staff read "2 termina bez uplate",
    and the next uplata starts with them. A member who holds one of the three by the month
    from before keeps it so until his next uplata of it (its undo brings the month back).
    No card subscription sells them (`payments.sellable_plans`).
- **`Membership` by the month holds only the current cycle**: `paid_on`, `next_payment`, and
  `dospijece` = `pay_day` + `GRACE_DAYS` (7). The plan admits booking until
  dospijeće passes, termini up to dospijeće.
- **Four dates a plan, "Sljedeća uplata" the fourth** (9.12.2026, the owner: "I would
  have four dates tied to each user. We have 'datum uplate' when the user paid, 'početak'
  and 'kraj' which denote the period of the subscription and a new date called 'datum
  iduceg placanja' when the dospijece period of 7 days starts ticking for that particular
  user. The default for 'datum iduceg placanja' for each user is the same as 'kraj', but he
  can change it for some users like the ones paying on the 15. of the month").
  `next_payment` meant two things at once; they are parted:
  - **Kraj** (`next_payment`): where the paid period ends. The cycles, the paket and what
    the next uplata buys read it: `cycle_bounds`, `quota_on`, `last_paid_day`,
    `_cycle_start` / `next_cycle`'s anchor (an uplata in January buys the month from 1.1.,
    whatever the payment day), `/moja-clanarina`'s "Nova uplata počinje od …" (and a card's
    renewal), `paid_spans`, the start of `trust_counts`' window, the reminders' refs,
    Stripe, the uplata dialog's Početak and Kraj and `Payment.period_*`.
  - **"Sljedeća uplata"** (`Membership.pay_day`): the day the next payment is expected,
    from which the 7 days to dospijeće count. Kraj itself unless staff set it later, at most
    `PAY_SHIFT_MAX` (20) days, never earlier. Due-ness reads it: `is_due` (amber from it,
    not from Kraj), the status, the chip "dospijeva", `/moja-clanarina`'s "Sljedeća
    uplata" (named where it is not Kraj) and its grace week's sentence ("Uplata je
    dospjela …", from that day itself since 15.12.2026, the chip's day: from the day after
    it until then), `/clanarine`'s columns, staff's sentences, the push "Članarina je
    istekla" (on that day), the reminder by dospijeće, `online_tier`. Between Kraj and it
    the plan simply runs: active, green, bookable, nothing due; the raspored tints those
    days green, covered by arrangement, not paid (`models.covered_days`), amber from it
    through dospijeće.
  - **What a member reads** (15.12.2026, the owner, of `/moja-clanarina` showing "Sljedeća
    uplata 22.12.2026." and "Vrijedi do 29.12.2026.": "In the raspored for users the 'kraj
    clanarine' should be the date when the subscription ends, not when the end of grace
    period ends. Similarly on the 'moje clanarine', the clanarina should be until 22.12. …
    and 'sljedeca uplata' should say 'najkasnije do 29.12.2026.' i.e. the end of grace
    period"). One vocabulary, words only (no rule, status or timing moved): **"vrijedi do"
    is Kraj** alone, "je vrijedila do" from Kraj's day on (the paid period [Početak, Kraj)
    is over then; where the payment day is Kraj, its first amber day); **dospijeće is
    "najkasnije do"**, the
    last day to pay, with the next payment; the payment day is named only where staff set
    it after Kraj. The word "poček" is never used. Until then "vrijedi do" carried
    dospijeće. Where it shows:
    - `/moja-clanarina`: the facts "Vrijedi do" Kraj and "Sljedeća uplata" "najkasnije do
      29.12.2026." ("15.1.2027., najkasnije do 22.1.2027." with a later payment day); the
      sentence while it runs "Članarina vrijedi do 22.12.2026. Sljedeću uplatu obavi
      najkasnije do 29.12.2026. — na račun." ("je vrijedila do" between Kraj and a later
      payment day, `clanarina.status.was`), from the payment day through dospijeće "Uplata
      je dospjela 22.12.2026. Još možeš rezervirati i trenirati do 29.12.2026. Uplati na
      račun.", lapsed "Članarina je vrijedila do 22.12.2026. Nova uplata počinje od …" (a
      cancelled card subscription's "vrijedi do" its dospijeće, as before: dormant).
      `/pretplata`'s "Vrijedi do" a held online plan's Kraj.
    - The raspored, under the month and in the week's line (`_raspored_dan.html`'s
      `plan_line`): "Članarina vrijedi do 22.12.2026. Uplata najkasnije do 29.12.2026."
      ("Članarina je vrijedila do …" from Kraj's day on).
    - The notification three days before dospijeće "Uplata članarine", "Grupni trening:
      uplati najkasnije do 29.12.2026."; its email (Reminders); the payment day's
      "Članarina je istekla": "Grupni trening: uplati najkasnije do 29.12.2026. Do tada još
      možeš trenirati i rezervirati.".
    - Staff's pages the same since that day (the owner: "Yes, they should switch to the same
      wording"): `/clanarine` and its dialogs and flashes ("The ledger and an uplata",
      below); its columns "Sljedeća uplata" and "Dospijeće" and "Razdoblje do" Kraj stay.
    - The two refusals that name dospijeće say it the same way: `db._refusal`'s "Uplata
      najkasnije do 8.5. — za kasnije termine treba nova uplata." and `db.gym_after_due`'s
      "Uplata člana najkasnije do 8.5. — za kasniji dan članarinu treba produljiti."
  - **Stored as the distance, shown and typed as a date**: `memberships.pay_shift_days`,
    1 to 20 (a CHECK), NULL the same day as Kraj (migration `a0e23ad136d0`). It is a standing
    arrangement ("the ones paying on the 15. of the month"): every later uplata (typed or
    by the rule, staff's or Stripe's) and every "Produlji" moves Kraj, and the payment day
    follows by itself (Kraj 1.2., payment 15.2.) with nobody typing it each month. One
    place computes the dates: `Membership.pay_day_for(kraj)` / `dospijece_for(kraj)`, the
    properties `pay_day` and `dospijece`, and their SQL twins `pay_day_sql()` /
    `dospijece_sql()` for the statements (`online_tier`, `memberships_expiring`,
    `memberships_entering_grace`).
  - **Why 20**: dospijeće (that day + 7) must fall inside the month that began at Kraj (the
    shortest has 28 days), because `next_cycle` / `_cycle_start` start an uplata afresh from
    today once that whole month has passed unpaid; a later lock would let a member train a
    month unpaid and then be offered a fresh one.
  - **What keeps it**: an uplata that does not type it, "Produlji", "Poništi zadnju uplatu"
    and "Poništi produljenje" never change the distance (`before` does not hold it, and an
    undo does not bring back an older distance, not even one the undone uplata typed). It
    goes only with the row: "Ukloni", or an undo that removes the plan. Set it with
    "Odgodi uplatu" (`db.set_pay_day`, below) or as an uplata's fourth date.
  - With no distance every reading gives the dates of before it, to the letter.
- **The membership month is fixed** (`db.next_cycle`): it runs from due date to due date
  and never moves while the member keeps paying. Paying early, in the grace week, or after
  dospijeće while that month still runs all buy the month that began at the due date;
  only after a whole month unpaid does an uplata start afresh from today (so nobody pays
  on the last grace day every month and gets five weeks for four).
- **The grace week is on trust**: due 1.5., the member books and trains through 8.5.
  unpaid, and is locked out after it. `/clanarine` counts a lapsed plan's termini of that
  week in amber (since 9.12.2026 from Kraj through dospijeće: the days before a later
  payment day are unpaid too, and belong to the month that began at Kraj).
- **Grupni is tiered**, 8 / 12 / 16 treninga a month (`Membership.sessions_per_cycle`,
  NULL = unlimited). ONE count, `db._cycle_used`, read by `book()`, the series,
  `cycle_usage` ("n od N u ovom ciklusu"), the trust count and staff's add: the cycle's
  live bookings of that kind plus the trainings staff made the member outside a termin
  against that plan (`GymTraining.plan`, by `held_on`). Cycles are anchored on
  `next_payment` (`Membership.cycle_bounds`), so an early renewal never mixes two months.
  How many a cycle allows is `Membership.quota_on(day)`, never `sessions_per_cycle`
  itself: an extended cycle may hold more (below), and a period may have a number of its own.
- **A period's own number of trainings, "Treninga u razdoblju"** (10.12.2026). Since
  7.12.2026 staff type an uplata's period, and a paket counted once for the whole period
  however long it was (12 trainings for 45 days). The owner: "we will need to adjust the 8
  and 12 to more trainings i.e. scale it somehow or Amir should have a button to choose
  the number of trainings I guess since that is a custom pacekt"; "Yes, proportional
  scaling by days … Then a new box appears where he can enter the number of trainings the
  user paid for. The default in that box is scaled as we agreed, but he can change it
  whenever"; "not the 1. but if its not an exact integer number of months. I also wouldnt
  show the box is its 1.12. - 1.2. since its obvious what the number of trainings should
  be. Can Amir edit then number of trainings of each user? That way he can edit the
  trainings for those four running plans"; asked "Is 24 as one count for two months
  right?": "yes".
  - **It belongs to one paid period** `[Početak, Kraj)` of one plan with a paket, one
    cycle (`cycle_bounds`; two months typed are one cycle, one count), and replaces the
    paket for it alone; the next period counts the paket again. `quota_on` stays the one
    rule every reader asks (booking, the series, a training staff add, every "n od N",
    the refusal's sentence): the period's number where it has one
    (`Membership.period_number`), else the paket, and an extension's `extra` on top of
    either. A plan without a paket ("neograničeno") and one held by termini have none,
    ever.
  - **The rule** (`db.sessions_for_period(paket, start, end)` over `db.whole_months`): `k`,
    the whole months, the most times Početak moves by `add_month` chained as k monthly
    uplate in a row move Kraj (31.1. → 28.2. → 28.3.) without passing Kraj, and `rest`, the
    days from there to Kraj. Nothing left and k 1: a plain month, nothing stored (the
    uplata is exactly the rule's). Nothing left, k from 2 on: `paket × k`, stored, no box
    (1.12.–1.2. with 12: 24). Days left: `paket × (k + rest / 30)`, rounded half up, at
    least 1 (12 for 1.12.–15.1.: 18; 15.12.–1.1.: 7). The uplata's dialog has its own copy
    of it (`clanarine.html`, `periodN`), held to the same answers by a browser test.
  - **Stored** in `memberships.period_sessions` (migration `5b2e8d4c7a19`), a JSON object
    `{"<the period's first day>": n}` read by `Membership.period_numbers`, NULL for none.
    A column of its own, not a key of `extended`: every rebuild of the marks (a typed
    uplata, "Produlji", both undos restoring their `before`, an uplata that starts afresh,
    Stripe's too) would have had to carry it; only the writes its rules name touch it. An
    image from before the column ignores it.
  - **What keeps it and what drops it.** An uplata gives its own period the number (or,
    where it is the paket or a plain month, nothing) and leaves every other period's as
    it is: a renewal recorded early keeps the running period's. "Poništi zadnju uplatu"
    takes the number of the period that uplata bought away with it (or puts back what
    `before` held for that first day, where an older period began on it) and leaves the
    earlier periods' as they are now, one staff changed after that uplata too.
    "Produlji" keeps the number (quota = number + extra); a month paid ahead takes its own
    along to its new first day. "Poništi produljenje" leaves the number as it is at that
    moment, also one staff changed after the extension, and the month paid ahead takes its
    own back. "Ukloni" drops it with the row. Stripe's path never sets one and never
    clears one.
  - **Nothing is rewritten at the release**: the periods typed before it have no number
    and count their paket once, as they did, until staff set theirs with "Treninga"
    (`/clanarine`, below). Lowering a number below what is booked cancels nothing: no
    booking moves, he books no more in that period.
  - The member's side has no text of its own: "Iskorišteno n od N u ovom ciklusu", the
    booking refusal ("Iskoristio/la si svih 18 treninga u ciklusu …") and staff's count
    of the gym trainings read `quota_on`; his card's "Paket 12 treninga mjesečno" stays
    the plan's paket.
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
  Stripe invoice id already in the ledger is a redelivered webhook: nothing changes. An
  account deleted meanwhile (`docs/staff.md`, Korisnici) is "Član više nema račun.".
- **An uplata's dates typed by staff** (7.12.2026, the trainer: "Tipa ja ak danas stavim
  da osobi produzujem clanarinu automataski ide mj dana. A ljudi su platili 1.12 za 12.
  mj. Znaci trebalp bi mi da ja mogu staviti pocetak clanarine, zavrsetak i datum
  placanja"): `record_payment`'s `paid_on` (**Datum uplate**), `start` (**Početak**, the
  first day it covers) and `end` (**Kraj**: by the month the next payment, the day the
  paid time ends and, unless the plan's payment day is later, the next uplata is due,
  dospijeće a week after the payment day as always; by
  termini the last day they can be used, that day included). The dialog on `/clanarine`
  offers them as the rule would set them today (`db.uplata_dates`): today; by the month
  what `next_cycle` starts from (the due date while the month that began there still
  runs, else today), by termini today; the next payment, or the same day next month.
  - **Left as the rule sets them, the uplata is exactly the rule's**: the same rows, the
    same `before`, nothing new set. A form sent without the script carries no dates: the
    rule's. Stripe's path never takes dates (a ValueError).
  - **Refused**, each its sentence (`db._typed_refusal`, in this order; the dialog says
    the same sentence as the dates are picked, "Evidentiraj" waiting): Datum uplate after
    today or more than 366 days back; Početak more than 366 days back, or after today but
    for the running plan's own next payment (a renewal paid early; the sentence names
    that day "(sljedeća uplata)", and "(kraj razdoblja)" where the plan's payment day is
    after it); Kraj not after Početak
    (by termini: before it; the same day is one day), more than 400 days after it, or
    before today; last, by the month, the fourth date below. A date that is no date:
    "Datum nije ispravan — odaberi ga u kalendaru.".
    Checked under the locks against the plan as it is then, so a typed uplata racing
    another takes turns with it like any.
  - **The fourth date, "Sljedeća uplata"** (9.12.2026, Memberships above): by the month
    alone, `record_payment`'s `pay_day` (the form's `pay_day`). The dialog offers the
    uplata's Kraj and the plan's days after it (Kraj itself for a plan without, and for a
    new plan), and follows Kraj as Kraj changes until it is picked by hand (as Kraj follows
    Početak); its calendar offers Kraj to Kraj + 20. Left as offered, nothing about the
    uplata changes (the same rows, the same `before`). Typed, the plan's days become it
    minus the uplata's Kraj (0 is NULL), whether or not the other three were typed; it
    types no period. Refused after the three, each its sentence: before Kraj "Sljedeća
    uplata ne može biti prije kraja razdoblja."; more than 20 days after it "Sljedeća
    uplata može biti najviše 20 dana nakon kraja razdoblja.". By termini the dialog hides
    it and sends none; the route does not read one sent for a plan by termini (as
    `sessions` and `tier` where they do not fit), and `record_payment` refuses it with a
    ValueError for termini and on Stripe's path, as it refuses typed dates there. The
    dialog's line names it where it is not Kraj: "Uplata produljuje do 1.1.2027., sljedeća
    uplata 15.1.2027., najkasnije do 22.1.2027." (on Kraj "Uplata produljuje do 1.1.2027.
    (sljedeća uplata najkasnije do 8.1.2027.)"; "(vrijedi do 22.1.2027.)" until
    15.12.2026), and the same in "Nova članarina od … do …". An undo of the uplata does not
    bring back the days it replaced.
  - **"Treninga u razdoblju"** (10.12.2026, Memberships above): for grupni with a paket
    (the one chosen in the row's select at that moment, the add form's too), a number
    field the dialog shows only while Početak to Kraj is no whole number of months. It
    shows the rule's number and follows it as the dates change until staff type in it
    (as "Sljedeća uplata" follows Kraj); any whole number from 1 to
    `db.PERIOD_SESSIONS_MAX` (300). Hidden and unsent for "neograničeno", for termini and
    for whole months (from two on the server stores `paket × k` by itself). The line says
    it after the dates wherever the period has one of its own: "Uplata produljuje do
    15.1.2027. (sljedeća uplata najkasnije do 22.1.2027.), 18 treninga u razdoblju". A form without the
    script or without the field gets the rule's number; one out of range is refused after
    the dates' refusals, the dialog and the server saying the same sentence: "Upiši od 1
    do 300 treninga.". The form's field is `period_sessions`, `record_payment`'s
    `period_sessions`; the route reads it for grupni with a paket alone (a ValueError on
    Stripe's path, for termini and without a paket). A number equal to the paket stores
    nothing.
  - **"Napomena"** (10.12.2026; the owner: "I would add a note on uplata feature", "Yes,
    the note for the staff is okay"): an optional text field under the dates, any plan,
    at most 200 characters, empty at every opening; `record_payment`'s `note`, the form's
    `note`, kept on the ledger's row (`payments.note`, migration `5b2e8d4c7a19`) as one
    line, its spaces single (`db.clean_note`, a slot hint's cleaning), NULL for none. An
    uplata without a note is exactly as before. Stripe's path writes none (a ValueError).
    **Staff's alone**: no page of the member's prints it (not `/moja-clanarina`'s
    "Računi", not the payment window), nor an email or a notification. The app has no
    export of a member's data.
  - **What is stored.** Datum uplate alone typed: the membership's and the ledger's
    `paid_on`, the period the rule's. Početak or Kraj typed, **by the month**: `paid_on`,
    `next_payment` = Kraj, and **the cycle [Početak, Kraj) in `Membership.extended`'s
    marks** (`db._typed_marks`): the boundaries `cycle_bounds` keeps, so it answers
    [Početak, Kraj) for those days, runs on by months from Kraj, and leaves the cycles
    before Početak as they were from the one that holds his last paid day on (a renewal
    paid early still counts this month's paket in this month's days; a Početak inside a
    cycle ends that cycle there, and the trainings already booked from Početak on count in
    the new one). A plan new or after a gap: [Početak, Kraj) alone. Marks a month grid
    gives anyway are left out (none at all when the cycle is the month back from Kraj). The
    marks carry `days` 0: **a typed cycle is no extension** (`extended_on` answers None),
    so nothing says "Produljeno za", "Poništi produljenje" is not offered for it, and a
    later "Produlji" of it works as on any cycle; an extension under way whose cycle stays
    whole and first keeps its days and trainings. **By termini**: the uplata's `Pack` runs
    from the start of Početak's day to Kraj (Početak left as the rule's: from now, or from
    the first use no uplata covers, as the rule's). **The ledger**: `Payment.paid_on` =
    Datum uplate, and `period_start` / `period_end` the period a typed uplata set (NULL
    where the rule set it, as on every row before; migration `b981ce74a23b`).
  - Reminders, the status, dospijeće, the tint and `/moja-clanarina` read the
    membership's dates and have no rule of their own for it.
- **"Poništi zadnju uplatu"** (staff only; `db.void_last_payment`): the newest payment of
  that member and plan that is not void, when it is a manual one with a `before` and the
  membership still stands. The membership goes back to `before` (or is deleted when the
  plan did not exist before), the payment gets `voided_at` and `voided_by`. Bookings and
  trainings made meanwhile stay. A void payment is in neither the member's "Računi" nor
  `/statistika`. The form posts the payment's id, so two requests at once, or a page
  drawn before a newer uplata, undo one uplata and the right one. An uplata recorded
  before 29.11.2026 has no `before` and cannot be undone. The periods' numbers of
  trainings (10.12.2026) are not put back whole: the undone uplata's period's goes with
  it, every other period's stays as it is (Memberships above); `before` holds them
  (`period_sessions`) where the plan had some, and no key where it had none.
- **"Produlji"** (staff only, any plan, any time, 1 to 180 days;
  `db.extend_membership`): for extraordinary circumstances. The next payment moves on by
  the days typed, and everything read from it with it: the payment day (its days after
  Kraj kept), dospijeće, what he may book, the grace week, the reminder, his status.
  **The trainings stay the ones he paid for**: the
  cycle that holds today (in the grace week and after it the last paid one) keeps its
  start and its paket and ends that much later, so what is used stays used. Nothing is
  scaled. Staff may add trainings on purpose ("Dodatni treninzi", 0 to 16, a plan with a
  paket only), for that cycle alone. A month paid ahead moves on whole by the same days.
  A second extension of the same cycle adds to the first; an uplata keeps it, one that
  starts afresh drops it. No booking moves, no uplata is written. A period's own number
  of trainings (10.12.2026) stays with it, the added trainings on top; a month paid ahead
  takes its own along, and the undo takes it back, leaving the number as it is then.
- **How an extension is stored**: `Membership.extended` (`{"marks", "days", "extra"}`)
  keeps the moved cycle boundaries, because an extended cycle is longer than a month and a
  month counted back from its end would drop its first days' trainings out of the count.
  Since 7.12.2026 the same marks keep a typed uplata's cycle too (above), with `days` 0:
  no extension. Never compute a cycle but by `cycle_bounds`. Each extension also has its
  own row in `plan_extensions` (who, when, how much, `before`), never deleted.
- **One undo a plan, of its newest change** (`db.undoable`): "Poništi zadnju uplatu" or
  "Poništi produljenje" (`db.void_last_extension`), so the changes come off in the order
  they went on. While an extension stands on an uplata, that uplata is refused with "…
  prvo poništi produljenje" (its `before` is from before the extension). The order of the
  two is `PlanExtension.payment_id`, the plan's newest live uplata when it was extended
  (`db._extension_on_top`). Both take the member's row, then the membership's.
- **`/clanarine`**: a card per member in the alphabet's order (his name in his status's
  colour), a search over them (kept after a write), and per plan: its dates (for one held
  by termini "Preostalo 3 od 5 termina" and until when; its form takes how many an uplata buys), what an
  uplata recorded now buys ("Uplata produljuje do 1.6. (sljedeća uplata najkasnije do 8.6.)";
  "(vrijedi do 8.6.)" until 15.12.2026), "Evidentiraj
  uplatu" (asks first: since 7.12.2026 one dialog for the page, `#uplDlg`, which names
  the member and the plan, offers the three dates as the rule sets them, each the app's
  calendar, says where they land in the row's words as they change and the first rule they
  break; a new Početak moves Kraj a month after it until Kraj is picked by hand; it carries
  the row's form, paket, tier and termini, and posts it; the add form's too; by the month a
  fourth date, "Sljedeća uplata", above), "Produlji" (one dialog
  for every plan, `#extDlg`, which says where the dates land as the days are typed and is
  the question itself; its pill is shown by the script), "Produljeno za 10 dana i 2
  treninga" while that cycle is his, the undo of the newest change where there is one,
  "Ukloni" (deletes the membership; the ledger keeps its
  rows), and in amber the termini trained on trust (`db.trust_counts`, one statement for
  the page).
  **"Sljedeća uplata" on the page** (9.12.2026): the column "Sljedeća uplata" is the
  plan's payment day and "Dospijeće" its 7th day after; while the payment day is after
  Kraj, a line under the plan says where the paid period ends ("Razdoblje do 1.1.2027.");
  "Uplata produljuje do … (sljedeća uplata najkasnije do …)" keeps meaning the Kraj and
  dospijeće of the cycle an uplata would buy, the days in it, and names the payment day
  where it differs ("Uplata produljuje do 1.2., sljedeća uplata 15.2., najkasnije do
  22.2."). **Staff's sentences say the three dates in a member's words** (15.12.2026,
  Memberships, "What a member reads"; the owner: "Yes, they should switch to the same
  wording"): an uplata's flash, "Produlji"'s and its dialog's line, both undos' flashes
  and questions say "vrijedi do {Kraj}, sljedeća uplata najkasnije do {dospijeće}", the
  payment day before "najkasnije" where it differs from Kraj ("vrijedi do 1.1.2027.,
  sljedeća uplata 15.1.2027., najkasnije do 22.1.2027."; `app._pay_said`,
  `app._next_said`): "Grupni trening (8 treninga/mj): uplata evidentirana — vrijedi do
  1.1.2027., sljedeća uplata najkasnije do 8.1.2027.", "… produljeno za 10 dana — vrijedi
  do …", "Članarina se vraća na: vrijedi do …". Until then "sljedeća uplata {payment day}
  (vrijedi do {dospijeće})", ", razdoblje do {Kraj}" after it where the two parted.
  Where a sentence names Kraj another way ("produljuje do", "od … do …", "na kraju
  razdoblja"), it is not said twice. **"Odgodi uplatu"** (a plan held by
  the month, after "Produlji" among the quiet actions, its pill shown by the script):
  one dialog for the page, `#odgDlg` (`#extDlg`'s idiom), the kicker "Odgodi uplatu",
  the plan, the member, one date "Sljedeća uplata" (the app's calendar, from Kraj to 20
  days after it, set to the day in force), a line ("Razdoblje do 1.1.2027., sljedeća uplata
  15.1.2027., najkasnije do 22.1.2027. Tako svaki mjesec dok ne promijeniš."; on Kraj:
  "Sljedeća uplata na kraju razdoblja, 1.1.2027., najkasnije do 8.1.2027."), "Odustani" /
  "Spremi"; `POST /clanarine/{user_id}/odgodi` (`plan`, `date`), `db.set_pay_day`: the
  member's row, then the membership's; any time, a lapsed plan too (set to a day whose
  dospijeće is today or later, it runs again: the intended use); no booking moves, no
  uplata is written, `next_payment` stays. Refused, each its sentence: the two of the
  fourth date, "Datum nije ispravan — odaberi ga u kalendaru.", "Član više nema račun.",
  "Član više nema ovu članarinu.", and for a plan by termini "Plan po terminima nema datum
  sljedeće uplate.". Done: "Grupni trening: vrijedi do 1.1.2027., sljedeća uplata
  15.1.2027., najkasnije do 22.1.2027.", back on Kraj "Grupni trening: sljedeća uplata
  opet na kraju razdoblja, 1.1.2027., najkasnije do 8.1.2027.".
  **"Treninga"** (10.12.2026, Memberships above; a plan with a paket, after "Odgodi
  uplatu", its pill shown by the script, its `aria-label` "Treninga: Grupni trening, Ivan
  Horvat"): one dialog for the page, `#trnDlg` (`#odgDlg`'s idiom), the kicker "Treninga
  u razdoblju", the plan, the member, "Razdoblje od 1.12.2026. do 15.1.2027." (the
  member's own period now: the cycle of his last paid day, the one "Produlji"
  lengthens), one field "Broj treninga" (the number in force: the period's own, else the
  paket; 1 to 300), a line "Iskorišteno 5 od 18." (an extension's trainings apart: "(16 +
  2 iz produljenja)"; under what is used: "Ništa se ne otkazuje, ali do kraja razdoblja
  član ne može rezervirati nove treninge."), "Odustani" / "Spremi"; `POST
  /clanarine/{user_id}/treninga` (`plan`, `n`), `db.set_period_sessions`: the member's
  row, then the membership's; also a plain month (a custom paket for this month); the
  paket itself stores nothing. Refused, each its sentence: "Upiši od 1 do 300 treninga.",
  "Član više nema račun.", "Član više nema ovu članarinu.", "Plan po terminima nema broj
  treninga u razdoblju.", "Plan bez paketa nema broj treninga u razdoblju.". Done:
  "Grupni trening: 18 treninga u razdoblju do 15.1.2027.". While the period has a number
  of its own, a line under the plan: "Treninga u razdoblju: 5 od 18" (used of what it
  allows). What is used is counted for the page in one statement (`db.cycle_counts`).
  **"Napomena"** (10.12.2026; a plan with a live uplata, its pill shown by the script):
  one dialog, `#napDlg`, the kicker "Napomena", the plan, the member, "Uplata od
  10.12.2026." (the uplata the plan stands on, its newest live one: `db.newest_payments`,
  one statement for the page), one text field with its note, "Odustani" / "Spremi";
  `POST /clanarine/{user_id}/napomena` (`plan`, `payment` the uplata the page showed,
  `note`; empty clears it), `db.set_payment_note`: the member's row, then the uplata's;
  the same text twice changes nothing more. Refused: "Uplata nije pronađena ili je
  poništena." (another member's, another plan's, one undone, none). Done: "Grupni
  trening: napomena uz uplatu od 10.12.2026. je spremljena." (or "… je obrisana."). The
  note under the plan: "Napomena: …" (escaped, breaking anywhere on a phone).
  Where the card is narrower than the table needs (a container query: under
  about a 745 px window) a plan is a stacked block; nothing scrolls sideways. A styled
  select takes `height`, never `min-height` (Safari's engine ignores the latter). The add
  form's `sessions` and `tier` selects show only for their plan. The page reads the same
  number of statements for 5 members as for 500.
- **`/moja-clanarina`** (members only) is a member's own: a card per plan held (no heading over them since 7.12.2026: the owner had "Tvoji planovi" removed) (a chip that
  says its state: aktivna / dospijeva za N dana / istekla / otkazana, its facts with
  "Produljeno za" while an extended cycle is his, its door into the app, a card
  subscriber's portal); "Računi", the ledger newest first.
- **`/cjenik`** (a tab of its own since the night of 30.11.2026, for **everyone**, a guest's
  bar too; the owner: "Visitors too") is **a card a service**, with what the gym owner's
  price list of 1.12.2026 says (a PDF, whose own look lasted a day: "I only wanted you to
  take the new info from Amir's pdf, not use his design"). Three groups: **Online
  treninzi** first, as on the front page (QMove's three, with their Mjesečno / Godišnje
  switch); **Usluge u dvorani** (the five plans that book termini, then his other
  services; no switch, every yearly price is "na upit"); **Edukacija i e-knjige**. The
  group is one card with its three pakets' prices, each with its own bazna cijena. The
  notes are small, at the bottom. **Nothing of MojiMakrosi** (no prehrana card) until it
  is connected (the owner); elsewhere it stays as it is for now.
- **It sells nothing** (the gym owner's decision; "lets remove the payment buttons from
  the cjenik tab completely"): no button that buys, form or window, Stripe or not; one
  line leads to the plans on the front page (`/#usluge`, QMove's) and to the contact. A member's running plan
  says "✓ Tvoj plan" on its card. Poluindividualni is bought nowhere in the app (never on
  the front page), and with Stripe on, a plan with no window and no card (prehrana) has no
  way to be bought either: owed before that. The plan gate's alert, "Pogledaj cjenik →",
  leads to the plan's card (`#plan-<key>`). Staff open it at Sadržaj → Cjenik too, and it
  keeps the view they are in. Services, prices and texts: `docs/copy.md`.

## Paying to the account

The gym's services are paid to the studio's account for now (the owner, 30.11.2026); what
members agree with the gym owner in person is named nowhere. A transfer is recorded by
hand, as every uplata: nothing reads the bank.

- **The plans with a window** are `PAY_PLANS`: grupni by its paket (`PAKETI`), the three
  `SLOT_PLANS` by the number of termini. **Poluindividualni has none** until the owner has
  asked the gym owner whether it stays. A gym card's button opens its plan's window
  (`GymCard.pay_plan`: the first such plan it stands for, else `buys`, which staff pick in
  edit mode, "Gumb otvara"); `/moja-clanarina` has "Dokupi termine →" and "Podaci za
  uplatu →". The payment reminder leads there too.
- **Members alone see the account.** A visitor's button opens the login window, which
  leads back to the same window (`?plan=`, `docs/shell.md`). Every answer is
  `private, no-store`.
- **`PaymentDetails`**, one row, is staff's to edit on `/clanarine/podaci`: the recipient,
  its address, the IBAN, the phone, and each price of `PRICE_KEYS` with its bazna cijena.
  These are the only prices that are numbers; what members read elsewhere ("60–80 €")
  stays the owner's text slots, and the two are changed apart. With no IBAN or recipient,
  or no price for a service, its window shows the contact alone.
- **The IBAN**: Croatian, its control digits asked (`uplatnica.read_iban`), and **every
  change of it is emailed to `OWNER_EMAIL`**, the last four digits only, whoever made it:
  anyone who got into a staff account could otherwise send the members' money to himself
  unseen. Read under the row's lock, so two saves at once are two emails.
- **The server does the sums** (`app._pay_view`). The script asks `/podaci` for each new
  number, takes only the newest answer, and while one is on its way, or after one failed,
  dims the old amounts and lets nothing be copied.
- **The reference** is `HR00 <member>-<plan>-<how many>` ("28-5-10"): the member's id (on
  his card on `/clanarine`), `uplatnica.PLAN_NO`, the termini or the paket. `PLAN_NO` is
  fixed for good: it is on people's statements.
- **The code** is what Croatian bank apps read off a payment slip: the HUB-3A slip's
  PDF417 barcode, **not a QR code**, by the Croatian Banking Association's specification
  (`uplatnica.py` names it): 14 fields, only its characters, binary encoding, 9 columns,
  error correction 4. Nobody can scan their own screen, so a phone offers the copy
  buttons and "Spremi sliku koda". Decoded byte for byte in development, but **not yet
  tried in a bank's app**: try one with the real account before members use it.
- The only IBAN in the code, the seed and the tests is the specification's example. The
  real one is typed on `/clanarine/podaci` alone.

## An online tier's confirmation

"Odaberi plan →" on a QMove card opens `/pretplata/<tier>` in a window: what the member
has, the new tier with its price slots for the chosen period (yearly unless
`razdoblje=month`), the period's two dates, two boxes, "Nastavi na plaćanje". The server
asks for both boxes too. **Until Stripe sells the online plan it says online payment is
coming, charges nothing and keeps nothing**; after that it goes on to
`POST /placanje/online`. A price that is no number has the contact in place of the form,
and the tier a member holds is not sold to him again.

Owed before live payments, beside the section on card payments: a Stripe Price for each
tier **and period** (the checkout ignores the period today), a stored record of what a
member agreed to and when (nothing is stored now), whether the yearly price ("15 € /
mjesečno") is charged monthly or once a year (the text says it renews every year), the
two legal texts, and a lawyer's look at the second box's sentence, which is a neutral
draft.

## Reminders

They are **emails**, and since 30.11.2026 **push notifications** too (the last part of
this section). `mailer.py` is the only file that talks to Resend, `push.py` the only one
that posts to a push service; `reminders.py` decides. (What staff's changes to a termin
tell its members since 15.12.2026, once, when they make them, is not a reminder: "A
termin removed for its date, a day closed" and "Dodaj člana" on a termin still ahead,
above; `reminders.tell_changed`, `tell_added`.) Three kinds: "Sutra imaš trening" (one a member, listing tomorrow's
booked termini), the membership's "Uplata članarine" ("Članarina uskoro ističe" until
15.12.2026; staff's days before the dospijeće, 3 by default) and "Termini uskoro istječu" (since 5.12.2026 its own: unused
bought termini, staff's days before their last day, 7 by default; once a date, so one
staff move on is reminded of anew). **One way a reminder** (5.12.2026, the owner: "I
feel like that will be too much spam"): a member with a device gets its notification
while that is on and no email of it; every other member its email while that is on.
Each is claimed in the `reminders` table before it is sent, so restarts and
two processes never send one twice; a failed send (a refusal, a timeout, a network error)
releases its claim. The app's loop runs a pass every hour (`TICK_SECONDS`), and
`reminders.run_once(now, force)` decides by the Zagreb clock: nothing from 21:00 to 08:00,
the membership's from 09:00, tomorrow's termini from 17:00 (a booking made after 20:59 for
tomorrow gets none). `scripts/send_reminders.py` forces a pass whatever the hour. Verifying
an email notifies the owner, once (`send_new_user_notice`); a failed send never blocks a
verification.

**A payment day after Kraj** (9.12.2026, Memberships above): "Uplata članarine" goes by
the plan's own dospijeće, a week after its payment day (`db.memberships_expiring`);
"Članarina je istekla" goes on the payment day, not on Kraj
(`db.memberships_entering_grace`). Both refs stay the cycle's Kraj (`next_payment`), so a
payment day staff move after a reminder went sends no second one of that cycle.

**Their words** (15.12.2026, a member's words for the three dates: Memberships, "What a
member reads"): the notification "Uplata članarine", "Grupni trening: uplati najkasnije do
29.12.2026." (dospijeće; "Članarina uskoro ističe", "… vrijedi do" dospijeće, until
then); its email the same title and heading, "Tvoja članarina Grupni trening vrijedila je
do 22.12.2026. Uplatu obavi najkasnije do 29.12.2026. — nakon toga rezervacije za taj tip
termina više ne prolaze." (Kraj, past: the reminder goes from the payment day on, Kraj or
later), its preheader the notification's line, and "Uplata na račun produžuje članarinu
za mjesec dana od 22.12.2026.", from Kraj, `db.next_cycle`'s month whatever the payment
day (until then "od datuma sljedeće uplate" and the payment day, which with a payment day
after Kraj named a day the month does not start on). Staff's settings name it "Uplata
članarine", its days "Dana prije roka za uplatu".

**The emails' look** (5.12.2026, the owner: "With a QMT logo, a friendly form saying Bok
"name", dobrodošao!"): one layout, `mailer._page`: the logo over a white card in the app's
light look (its colours the light tokens' values, `tests/test_colours.py`), a kicker, the
heading, "Bok, Ivan!" by the first name (`User.name`; "Bok!" without one), the text, one
button, a note under a rule, the studio's line; a plain-text copy beside it. Its slash
forms as the reader's sex (`grammar.gendered`): the sign-up's welcome ("Dobrodošao/la u
QMT") as the sex chosen at sign-up. Every value someone typed is escaped.

**Push** (the owner: "Push now, WhatsApp later"). A member
switches it on in each browser by itself, on his profile's card "Obavijesti", or since
5.12.2026 from the reminder card on his pages (`#pushCard`, a month between asks:
`docs/shell.md`). No browser lets a web app ask at its installation: the question comes
only from a press. While staff act as him the profile's card is a preview, its button
disabled.

- **"Članarina je istekla"** (3.12.2026, the owner: "a push notification on the day their
  sub runs out telling them they are in their grace period"): a notification alone, no
  email, on a plan's payment day (`Membership.pay_day`: its `next_payment`, or the day staff
  set after it, 9.12.2026; the grace week's first, amber day), from 09:00,
  once per plan per cycle (`p:istekla`, its tag `istekla-<plan>`, since 10.12.2026 by
  that name, migration `621e08e48502` renaming the claims already made;
  `db.memberships_entering_grace`): the last day to pay and that he books and trains
  until then ("Grupni trening: uplati najkasnije do 29.12.2026. Do tada još možeš trenirati
  i rezervirati.", since 15.12.2026; "do 29.12. još možeš trenirati i rezervirati. Uplati
  na vrijeme." until then), and the way to its payment window. Plans by the month only.
- **Staff switch them** (5.12.2026, the owner: "a section in the "poruke" tab where Amir can
  turn on/control the automated push notifications"; `db.push_settings`, one row, Poruke →
  Obavijesti → "Automatske obavijesti"): each reminder's notification and email on or off
  (two checkboxes a row, since the same evening; migration `e5a9c3d1b746`), "Uplata
  članarine" ("Članarina uskoro ističe" until 15.12.2026) its days before the dospijeće
  (1–7, both ways), "Termini uskoro
  istječu" its days before their last day (3–14), "Članarina je istekla" a notification
  alone. Defaults: every notification on but the Sunday one; the emails of the membership
  and of the termini on, "Sutra imaš trening" by email off; 3 and 7 days.
- **The Sunday reminder** (the owner: "a second one on Sundays as a reminder to everyone
  to remember to book their training time slots"; `reminders._sunday`): off until staff
  switch it on; on a Sunday from staff's hour (8–20) their title and text, opening
  `/raspored`, to every member with a device and a gym plan running (`db.gym_members`:
  not staff, not the online plan alone), but, by default, one with a termin booked in the
  coming week already (`db.booked_between`); once a Sunday (`p:nedjelja`, the coming
  Monday). "Pošalji meni probno" sends the words as typed to the sender's own devices.
- The same reminders, at the same hours, **one way a member**. Each way has its claim
  (`termin` the email, `p:termin` the notification, `p:clanarina` likewise), and the one
  that went claims the other's too: a member who switches notifications on or off after
  one went is not told again. They go without email configured. No device took one: its
  claim is released and the next pass tries again; a device its service no longer knows
  is forgotten, so the next pass emails him.
- **What a notification carries** (`push.send`; `sw.js` reads it): `title`, `body`, `url`
  (a tap opens it), `tag` (a newer one with the same tag takes the older's place: a
  reminder's its kind and plan, `clanarina-<plan>`, `termini-<plan>`, `istekla-<plan>`,
  `termin`, `nedjelja`; a test `proba`), and since 10.12.2026 a chat message's `badge`,
  the receiver's unread messages with it, and a tag of its own per message
  (`docs/chat.md`). A reminder carries no number and leaves the app's icon as it is.
- **The server posts only to the browser makers' push services** (`push.HOSTS`), over
  https, with no port, asked when an address is stored and again before every send, and
  follows no redirect: the address comes from anyone logged in. No log line names one.
- The key pair is made once and kept (`PushKeys`); a device subscribed with another is
  switched on anew. A browser belongs to whoever switched it on there last; a member has
  at most ten (`PUSH_DEVICES_MAX`), the newest.
- A device goes when it is switched off, at a logout in that browser (`/logout`'s
  `uredaj`, which base.html's script fills in), **with every device of the account at a
  password reset**, when its push service answers 404 or 410, and with the account.
- Staff have no reminders and their profile no card. Since 5.12.2026 a staff account
  switches its own on in Poruke → Postavke, for a member's message in the chat's working
  hours (`docs/chat.md`); messages to many reach the members' devices. While staff act
  as a member the card is not drawn and its routes refuse: the browser is theirs, so his
  reminders would reach their phone.
- An iPhone has push only in the app on its home screen (iOS 16.4 or newer), and the card
  says how to put it there. The suite never posts (`tests/conftest.py`).
- **WhatsApp** comes after the trial: it needs a Meta business account, a phone number
  for it, approved templates and each member's opt-in, and it is paid by the message.

## His termini in his own calendar: Google Calendar (8.12.2026)

**Google Calendar only, one way, the app to Google: one approval on Google's page, then
every booking, cancellation and change of a termin is in his Google Calendar within
seconds**, nothing to press per booking; nothing a calendar does comes back. Connecting
is offered on the raspored (and on Profil), disconnecting is on Profil.

How it came to be. 7.12.2026, the owner: "can we plan out an implementation to sync
the google calendar with our "raspored" so that clients who logged in via gmail can
have synced calendars?"; of a private link every calendar app subscribes to and a
direct Google connection, "A first, B later, yes". The link went live that day
(`GET /kalendar/<token>.ics`, its token `users.calendar_token`, `kalendar.py`'s
iCalendar text). The owner tried it: Google showed his bookings a day late ("I booked
3 slots but still not there": Google had read the link 23 seconds before his first
booking and reads when it wants) and his phone not at all; he had expected "do the
users then need to just click this toggle somewhere and allow the app to add events to
their calendar"; 8.12.2026: "Lets start with step B then". Asked the same day whether
the link should shrink to one quiet line in Profil or go: "I prefer google only, remove
it completely and put the google sync option for people who are eligible for that on
the raspored tab"; of disconnecting: "can we implement a desync option in the "profil"
tab instead?". So the link went: its routes are a 404, `kalendar.py` with it (what the
events use of it is `gcal.py`'s), its texts and the raspored's "Termini u tvom kalendaru
→" too. Its column went in two releases, so that a deploy that failed always rolled
back to an image that ran on the database: the model's line on 10.12.2026
(`models.User`), the column itself on 11.12.2026 (migration `f74b0a3dc5e6`; production
held three tokens, test accounts').

- **One Calendar scope, the narrowest**: `calendar.app.created` (`google.CALENDAR_SCOPE`;
  Google's words: "Make secondary Google calendars, and see, create, change, and
  delete events on them"). The app makes a calendar of its own in his Google account
  and sees and changes only it and its events; his other calendars it cannot read.
  Google's reference (read 8.12.2026) lists it in the Authorization of every method
  the app calls: calendars.insert, .get, .delete; events.list, .insert, .update,
  .patch, .delete. On 8.12.2026 the owner's Cloud console ("QMT app": the Calendar API
  enabled, the scope added) listed it under "Your non-sensitive scopes", and its
  Verification Center said "Verification is not required since your app is not
  requesting any sensitive or restricted scopes": the console's word, not a promise.
  **Never widen the scope**: a wider calendar scope needs Google's review.
- **The switch**: `GOOGLE_CALENDAR` (`config.google_calendar_mode`), with Google's two
  client values: unset or anything else **off** (no UI of it anywhere, its routes 404,
  no pass, no sync: a row from before stays as it is); **`on`** every account;
  **`test`** staff (the owner, a trainer) and the addresses in
  `GOOGLE_CALENDAR_TESTERS` (comma-separated, matched as the app matches an address:
  case and surrounding spaces aside, a Gmail dot or "+" another address; an empty list
  is staff alone). `config.google_calendar_for(email, staff)` is the one question:
  whether a card offers "Poveži", whether the start and Google's answer answer (404
  for an account it is not for). `test` is the owner's own trial (Fable's addition,
  8.12.2026), before every member is offered it; it was meant to wait for Google's
  review, which the console says this scope does not need. **What a member connected
  stays synced whatever the list says later**: the pass and the syncs follow the rows;
  a tester taken off the list keeps Profil's connected card and "Odspoji", and is
  offered no "Poveži" (a broken connection of his: no card).
- **The consent** (a member logged in, from the raspored's card or Profil's; never
  while staff act as a member: the consent and the key are his, no card is drawn and
  the routes refuse, "Kalendar član uključuje sam.", on `/profil`): `GET
  /profil/kalendar/google?next=…` keeps a state and a nonce in the session as the
  login's `g_flow`, with `kind` "kalendar", his id and **where he started**, `next`:
  `/raspored` or `/profil` exactly, anything else (none, another site's address,
  `//host`, a scheme, another page, a query) `/profil` (`app._calendar_next`); and
  sends the browser to Google: `scope=openid email
  https://www.googleapis.com/auth/calendar.app.created`, `access_type=offline`,
  `prompt=consent select_account` (a refresh token at every consent; one signed in to
  several Google accounts picks whose calendar), `include_granted_scopes=true`, no
  language forced (no `hl`). One whose connection works goes back where he started
  ("Odspoji", on Profil, first). Google comes back to **the login's own address**,
  `/prijava/google/povratak` (the one registered: the owner registers nothing new),
  where the session's flow says which kind it is (`docs/shell.md`). The calendar's:
  the session's user still the member who started it and no staff acting, the state
  the session's (once, 10 minutes), Google's `error` ("access_denied": he said no) or
  no code, the code traded and the id_token's claims checked as the login's (which
  Google account: its `sub` and address, **not necessarily the one he logs in with**),
  the calendar's scope among those granted (Google lets him untick it: "Nisi
  dopustio/la pristup kalendaru, pa ništa nije povezano.", nothing stored) and a
  refresh token. Any other failure: "Povezivanje s Google kalendarom nije uspjelo.
  Pokušaj ponovno.", the log the failure's kind alone. Connected: "Google kalendar je
  povezan." and his first sync after the response. **Every answer lands where he
  started**: on the raspored in its own alerts (`/raspored?ok=…`, `?error=…`), on
  Profil at its card (`#kalendar`). A state used twice finds no flow: it is the
  login's failure (`/login`).
- **What is stored** (`models.GoogleCalendar`, `google_calendars`, migration
  `e63a9f2cb4d5`; one row a member, CASCADE with the account): the Google account's
  `sub` and address (Profil: "Povezano s računom …"), **the refresh token encrypted**
  (`gcal_sync.seal`: Fernet, its key derived from `SECRET_KEY` by HKDF-SHA256 with a
  fixed info string; **a rotated `SECRET_KEY` reads none**: each connection breaks at
  its next sync and the members connect again), the id of the calendar the app made,
  when it was connected, when it broke (NULL while it works). **Never the access
  token** (one a sync, in memory). No token, code or key in a log, a flash, an address
  or an error's words. Connected again: the row replaced; the same Google account keeps
  its calendar, another gets a new one.
- **What is written** (`gcal.py`, pure): in the app's calendar (its name the slot
  `profil.kalendar.name`, Europe/Zagreb), one event per termin he has booked that
  starts today or later and that the trainer has not cancelled: the title, start and
  end (`dateTime` with Zagreb's offset and `timeZone`, the end the start plus its
  minutes in UTC, true across the clock's changes), `profil.kalendar.location` (none
  when empty) and `profil.kalendar.description` with the raspored's address, each one
  line, as a guest reads them (no slash form resolved by his sex, `{grupa}` the size).
  **Nothing of him**: no name, no email, no plan, nothing of the karton; the event's
  id is the termin's. **The event's id is the app's own**, "qmt" and
  the termin's id in base 32hex, ten digits (`gcal.event_id`; Google's rule: a to v
  and digits, 5 to 1024), so a write twice is one event and no id is stored; an event
  with another id is his own and never touched. **Past termini stay as they are** (his
  history): nothing before today's start is changed or deleted. No reminders are set:
  the calendar's own defaults apply.
- **How it stays right: by state, not by a queue** (`gcal_sync.sync`): his termini
  (the database) against the calendar (events.list from today's start, which bounds by
  an event's end; only ids of the app's shape): the missing inserted (a 409 on the
  app's id means Google holds it as deleted: written back, confirmed, by
  events.update), one that differs in its title, start, end, address or line, or is no
  longer confirmed or became all-day, written back whole, the unwanted deleted. So an
  event he deleted or moved by hand comes back at the next sync, and a missed trigger
  heals itself. No calendar yet: the first sync makes it. **The calendar gone** (he
  deleted it: 404 on the list): a new one, its id stored, the sync again, once.
  **`invalid_grant`** (he took the access away at Google): the row marked broken and its
  token deleted (the privacy notice says the key is deleted then), nothing calls Google
  for him again, Profil says "Veza s Google kalendarom je prekinuta. Poveži ga
  ponovno." with "Poveži ponovno", and the raspored's card is back, whatever his device
  hid. A timeout, 429 or a 5xx: the next pass.
- **Making the calendar is the one call that is not repeated blindly** (11.12.2026,
  `gcal_sync._make`). What happened: Google takes 5.6 to 7.5 seconds to make a calendar
  (measured on production that day), every call waited 5 (`CALENDAR_TIMEOUT`), so for
  four of the seven connected accounts the first sync never read the answer, stored no
  id, and every pass (and every booking's sync) asked for another calendar, for up to
  two and a half days. Google let two an hour through for each (no answer in 5 seconds)
  and refused the rest (403); those two were very likely made, as empty calendars named
  like the app's, which the app can neither list (`calendar.app.created` lists none:
  403 `insufficientPermissions`) nor delete (no id). The three other accounts' first
  making had answered in time. Found in production's log on 11.12.2026; the four were
  given their calendar by hand that morning (the app's own step with a long wait, the id
  stored as `_made` stores it). The rule since:
  - `calendars.insert` waits `google.CALENDAR_MAKE_TIMEOUT` (30 seconds), every other
    call its 5.
  - A making that failed, whatever the failure, is not tried again for that member for
    `MAKE_GAP_SECONDS` (an hour): the syncs in between ask Google nothing for a member
    with no calendar and print nothing.
  - A failure with an answer (403, a 5xx) made nothing and is only waited out. One with
    no answer (`google.NoAnswer`, an `Unavailable`) may have made a calendar: counted,
    and at the third (`MAKE_TRIES`) the connection is broken as `invalid_grant` breaks
    it ("Poveži ponovno"), so nothing asks for another until he connects again.
  - The counts are the process's (`_MAKES`): a restart forgets them, and so does his
    connecting again (he asked himself: the next sync tries at once).
  - The log: `[gcal] member N: its calendar was not made (one may exist in his Google
    account that the app cannot see), no new try for 60 minutes: NoAnswer (…)`, once a
    failure, never per pass. A refusal's line says Google's own word for it after the
    status, `the calendar API answered 403 (rateLimitExceeded)` (`google._reason`:
    letters alone, never a value); until then the log said "403" and nothing more.
- **When it runs** (`gcal_sync`):
  1. **After the response of every write that changes whose termini are whose**, a
     background task that hands the member to a pool of its own (two threads): the
     booking never waits on Google and never fails because of it. The writes (app.py):
     `POST /book/{id}` (and its `series=1`), `POST /book/{id}/series`, `POST
     /cancel/{id}` (each a member's, staff acting as him the same routes), `POST
     /admin/session/{id}/cancel` (cancel and restore: every connected member who
     holds it, `gcal_sync.soon_holders`), since 10.12.2026 `POST
     /admin/session/{id}/dodaj` and `…/ukloni` (3. below; since 15.12.2026 an add to a
     termin still ahead is a booking's sync, `gcal_sync.soon`), since 15.12.2026 `POST
     /admin/dan/{day}/zatvori` and `…/otvori` (each termin it turned, `soon_holders`),
     the consent's answer (the first sync), and `POST /korisnici/{id}/obrisi` (below). No route moves, renames,
     shortens or deletes a booked termin (a weekly slot's edit, deletion or pause
     prunes unbooked termini alone; "Ukloni" of a plan drops no booking): a change of
     one, were it made, reaches its holders at the next pass.
  2. **A pass every 10 minutes** (`PASS_SECONDS`, app._lifespan beside the reminders'
     loop, started only while the switch is on): every connected member whose
     connection works, through the same pool; it heals whatever a write's sync missed.
  3. **A termin staff add him to after it began, or take him off** (10.12.2026,
     `gcal_sync.soon_termin`, from the pool under his lock): his calendar is left as it
     would be had he booked it himself before it began (or never). One that starts
     today is the sync's, by state. One of an earlier day the sync never looks at (his
     past stays as it was), so its one event alone is written (the app's id; a 409:
     written back, confirmed) or deleted, nothing else of his past touched; no calendar
     made yet: nothing; Google failing: left so (the pass looks from today on). A
     member connected only after that day gets the event all the same, where his own
     bookings of that time are not in his calendar.
  Two syncs of one member at once are harmless (the ids are the app's) and take turns
  on a lock of his in this process; asked for while one runs, one more runs after it,
  never more.
- **Disconnecting** ("Odspoji", asking first: "Odspojiti Google kalendar?" /
  "Kalendar s tvojim terminima uklanja se iz tvog Google kalendara."): the app's
  calendar deleted at Google, the token revoked (`oauth2.googleapis.com/revoke`), the
  row deleted, each best effort, **the row always goes** ("Google kalendar je
  odspojen."). Any account with a connection, the testers' list or not. **An account
  deleted** (Korisnici): its row is read before the deletion, goes with the account,
  and after the answer the same two at Google from the pool (with Google's client
  values, whatever the switch): the deletion never waits on Google.
- **Only `google.py` talks to Google**: its `HOSTS` (`accounts.google.com`,
  `oauth2.googleapis.com`, `www.googleapis.com`), over https, no port, no redirect
  followed, a timeout of 5 seconds a calendar's call (`CALENDAR_TIMEOUT`; the
  making of a calendar 30, `CALENDAR_MAKE_TIMEOUT`, above; the
  sign-in's exchange 8), all through `_send`, the one function that sends;
  failures are `GoogleError` kinds that carry no value (`AccessRevoked`, `NotFound`,
  `Conflict`, `Unavailable` and its `NoAnswer`, `CalendarError`).
- **The raspored's card** (`#gkal`, calendar.html; the owner: "put the google sync
  option for people who are eligible for that on the raspored tab"): a member's own
  raspored, the month and the week alike, right under "Tvoj sljedeći termin" (in its
  place when he has none), for whom the connection is offered (`app._google_block`, the
  profile's state of it); **never staff's** in either view (they book no termini),
  **never while staff act as him** (the consent is his), never a guest's. Not connected:
  the caption "Google kalendar", one muted sentence, one line on a phone ("Termini odmah
  u tvom kalendaru.") and "Poveži Google kalendar", a
  grey pill (the page's filled button is booking's), to the consent with
  `next=/raspored`; its ✕ ("Sakrij") **hides it on this device**: `localStorage`
  `qmt-gkal` (when), read by a small script just before the card and said on `<html>`
  (`data-gkal`, "hidden" or "shown"), so a hidden card is never painted (the theme's
  way: base.html's head sets `data-theme` before the first paint); the ✕ is the
  script's (none without one), and no ✕ where the storage cannot be read. Profil still
  offers the connection, so hiding it loses nothing. Connected: nothing (his calendar is
  the proof). Broken: the card again, whatever the device hid, "Veza s Google
  kalendarom je prekinuta." and "Poveži ponovno", no ✕. Its texts `raspored.gkal.*`, its
  two buttons' words Profil's (`profil.kalendar.g_connect`, `.g_again`).
- **Profil's card "Kalendar"** (`#kalendar`, `docs/karton.md`): the connection alone.
  Not connected, its lead and "Poveži Google kalendar", the card's one filled button
  (`next=/profil`: a member who hid the raspored's card finds it here); connected, which
  Google account and the quiet "Odspoji" (the owner's "desync option"); broken, the
  sentence and "Poveži ponovno". Drawn while the connection is offered to him or works;
  else no card at all. Never while staff act as him.
- **The privacy notice** says what connecting does, before the sign-in with Google's
  sentence (`docs/copy.md`).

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

`CANCEL_CUTOFF_HOURS` (4), `CLOSE_EMPTY_HOURS` (4), `BOOKING_WEEKS` (4). The reminders'
days are staff's since 5.12.2026 (`REMINDER_DAYS_BEFORE` went). Because the cutoff and the closing are both 4 h, a test that
needs a booking inside the cutoff makes the booking row directly.

## Data and code

`models.py`: `SessionTemplate`, `TrainingSession`, `Booking` (`added_by` since
10.12.2026, migration `93ad451b36ea`: "Dodaj člana"), `Membership` (`is_active`,
`is_due`, `dospijece`, `pay_day`, `pay_day_for`, `dospijece_for`, `pay_day_sql`,
`dospijece_sql`, `pay_shift_days` and `PAY_SHIFT_MAX` since 9.12.2026, migration
`a0e23ad136d0`; `cycle_bounds`, `extension`, `extended_on`, `quota_on`,
`last_paid_day`; since 10.12.2026 `period_sessions`, `read_periods`, `period_numbers`,
`period_number`, migration `5b2e8d4c7a19`), `Payment` (`period_start`, `period_end`;
`note` and `PAYMENT_NOTE_MAX` since 10.12.2026, the same migration), `PlanExtension`, `ReminderLog`, `PaymentDetails`, `PushKeys`,
`PushDevice`, `GoogleCalendar`; `PAY_PLANS`, `PAKETI`, `PRICE_KEYS`, `PLAN_TYPES`,
`SESSION_KINDS`, `PLAN_LABELS`, `ONLINE_TIERS`, `PAYMENT_METHODS`, `member_status`.
`db.py`: the sections "timetable" (since 17.12.2026 `_SLOTS_LOCK`, `_remove_slot`),
"the weekly timetable's grid" (since 17.12.2026: `GRID_DAYS`, `GRID_MINUTES`,
`grid_cell`, `WeeklyHours`, `weekly_hours`, `WeeklyChange`, `set_weekly_hours`, `_most`,
`WEEKEND_REFUSAL`, `CELL_REFUSAL`), "a termin removed for one date, a day closed" (since
15.12.2026: `Removed`, `_set_removed`, `set_session_canceled`, `set_day_removed`,
`day_bounds`, `holders`), "booking", "staff add a member to a termin that has
begun" (since 10.12.2026: `late_refusal`, `add_late`, `remove_late`, `added_late`,
`LATE_DAYS` and the sentences; since 15.12.2026 `add_ahead`, `_ahead_refusal`,
`_TERMIN_REFUSALS`), "a member's Google calendar", "weekly series",
"memberships" (since 10.12.2026 `whole_months`, `sessions_for_period`,
`set_period_sessions`, `cycle_counts`, `clean_note`, `set_payment_note`,
`newest_payments`, `PERIOD_SESSIONS_MAX`), "push notifications". `uplatnica.py` (a transfer and its code),
`push.py` and `gcal.py` (his termini as Google Calendar's events, and what to change;
since 8.12.2026 also what the events took from `kalendar.py`, which went with the
link) are pure; `gcal_sync.py` writes his Google calendar (the sync, the pool after a
write, the pass, connecting and disconnecting, the token's encryption) and `google.py`
is the one that talks to Google. `reminders.py` since 15.12.2026 also "a termin staff put
a member on, removed or brought back" (`termin_line`, `tell_added`, `tell_changed`),
`mailer.py` `changed_words` and `send_termini_changed`. `app.py`: "calendar" (since
15.12.2026 `_termini_days`, the week's and the month's day's termini; `_month_day`,
`_month_zone`; `_day_tools`, `_admin_view`; since 17.12.2026 `GRID_HOURS`,
`_weekly_edit`, the edit mode), "trainer admin" (since 15.12.2026
`_raspored_path`, `_flashed`, `_week_of`, `_termin_back`, `_told`, `_day_change`; since
17.12.2026 "the weekly timetable's grid": `_GRID_MARK`, `save_weekly_hours`),
"članarine" (`_pay_said`, `_next_said`: a plan's dates in staff's sentences),
"korisnici", "paying to the account", "push notifications", "his termini in his Google
Calendar". Templates: `_uplata.html` / `uplata.html`, `_pretplata.html` /
`pretplata.html` (each a page, and its inside in `_window.html`'s dialog with
`?okvir=1`), `_pay_style.html`, `_pay_script.html`, `uplata_podaci.html`, `calendar.html`
and `_raspored_dan.html` (since 15.12.2026: the month's day under it, `?okvir=1` alone, and
the termin's row, the plan's dates and the lines the week shares with it),
`_raspored_admin.html` (since 15.12.2026: the admin view's bar, a day's tools, the two
dialogs, their styles and script; since 17.12.2026 `novi_dialog` and `novi_script`, the
edit mode's too), `_roster.html` (since 15.12.2026: a termin's inside, its
window's "Termin" since 17.12.2026, its panel's until then), `_tablet.html` and
`_tablet_admin.html` (since 17.12.2026: a termin's window's head, names strip, picker
and lock), `raspored_uredi.html` (since 17.12.2026: the edit mode;
`admin.html`, Termini, went that day),
`template_edit.html`, `roster.html`, `clanarine.html`,
`moja_clanarina.html`, `korisnici.html`, `statistika.html`.

## Tests

`tests/test_booking.py` (since 15.12.2026, after the month view's, the month's day: its link,
the panel for the named day, today's by default, none in a month without today, the
pressed day, the zone alone, a member's day the termini of his week, the week's
sentences for a day, staff's rows, what a booking and a cancellation come back to),
`test_termini.py` (the plans held by termini),
`test_raspored_admin.py` (since 15.12.2026 the admin's raspored: the week it opens on,
"Tip termina", a termin's window (its panel until 17.12.2026) and its guard, "Kao član"
from it, "Dodaj člana" ahead with each refusal and begun, a termin removed and back with who is told and who sees it,
a day closed and opened, one past the window, "+ Termin" ("Dodaj custom termin" since 17.12.2026) both ways and the slot's form
back, a Trener, two connections at once, and in a browser a tap on a termin opening its
window on a phone and from 861px, its form back there, the filter, a day's question,
360px), `test_tablet.py` (since 17.12.2026 the termin's window and the gym tablet's lock:
`docs/staff.md`),
`test_raspored_uredi.py` (since 17.12.2026 the edit mode: who gets it and for which
kinds, the grid from the template, a save's opens and closes by the rule, a mark
answered first, a paused slot run again, what a closing keeps, the flashes, a weekend's
mark refused, two connections at once, a week opened while its hour is closed, "Pauziraj"
gone and `/admin` a redirect, "Veličina grupe" there and back, the slot's form's words,
the toolbar and "Dodaj custom termin" back, and in a browser at 390 px the taps, the
bar, the questions and a save, 360 px),
`test_uplata.py` (the account, the windows, the confirmation, the login window),
`test_push.py` (the notifications; since 10.12.2026 the istekla claims' migration and a
chat message's tag and number), `test_dodaj_clana.py` ("Dodaj člana", 10.12.2026: which
termini, what is waived and what holds with each sentence, the count up and back,
"Ukloni", who reaches the routes, nobody told, the page, two connections at once, the
migration, a name searched and tapped on a phone),
`test_raspored_ui.py` (since 15.12.2026 a tap on a month's day in a browser: no page
loaded, the day pressed at once, the address, the scroll rule at 390 × 844, a second
day, the sheet booking from it, reduced motion, 360 px, no script),
`test_clanarina.py` (since 15.12.2026 a member's words for the three dates in each state,
and staff's sentences in them; an uplata's typed dates; since 9.12.2026 at
its end "Sljedeća uplata": its migration, `set_pay_day` and its refusals, what keeps the
days and what drops them, the uplata's fourth date, the termini on trust, the two
connections, the page and staff's sentences, `#uplDlg`'s fourth field and `#odgDlg` in a
browser; since 10.12.2026 after them "Treninga u razdoblju" and "Napomena": the
migration, the rule and its examples, the uplata's number, what booking and every count
read, each thing that keeps or drops a number, a number below what is booked, the
setter and a booking at once, the routes and the page, the note staff's alone, and the
box, `#trnDlg` and `#napDlg` in a browser, the script's rule against the server's),
`test_payments.py`,
`test_reminders.py`, `test_one_send.py` (double taps on the forms here), `test_korisnici.py`
(Korisnici, deleting an account), `test_gcal.py` (his Google Calendar, with an in-memory
Google in `google._send`'s place: the switch and its modes, the consent and where it
comes back to, the sync by state, the triggers, the pass, "Odspoji", the pure module,
the raspored's card for each reader and its ✕ in a browser, Profil's card on a phone,
the link's routes gone; since 10.12.2026 a termin staff add him to after it began;
`test_kalendar.py`, the link's, went with it on 8.12.2026).
