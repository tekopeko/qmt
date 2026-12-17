# Staff: the two views, the admin's lists, acting as a member, a member's status

Read this before touching what a trainer or the owner sees differently from a member:
the admin bar, the lists of members, "Gledaj kao član", a termin's window and the gym
tablet's lock, the guard in front of every route, or the status colours.

## Who is who

Four levels since 15.12.2026 (the owner: "I … am the owner and the highest in the
hierarchy on the app. Then comes Amir who is the admin, then a trainer i.e. a member of
the staff and then finally the users. The trainer is allowed to do everything Amir can do
except changing the subscriptions, shouldnt have a view in the number of users, the
revenue of the gym etc."; "Its okay if a Trener sees cjenik and a bank account they pay
to. Everything the user sees should be seen by the trainer as well."; "Me and Amir appoint
a Trainer"; "The trainer shouldnt be allowed to change any text with the "uredi tekst"
button.."):

- **The owner** is the `OWNER_EMAIL` account, by env var, never handed over in the app.
  Every right is his, his flags or not; his alone: `/statistika`, the record of acting as
  a member (`/kao/zapisi`) and the admin's role (`POST /korisnici/{id}/admin`):
  `_require_owner`, the routes of `app._OWNER_ROUTES`.
- **An admin** (Amir) is an account with `users.is_admin`, always staff too (the CHECK
  `ck_users_admin_staff`: `NOT is_admin OR is_trainer`); `app._is_admin` (the owner too).
  An admin's alone (`_require_admin`, the routes of `app._ADMIN_ROUTES`): memberships and
  uplate with the payment details (`/clanarine…`), Korisnici and the Trener's role, the
  messages to many and the automatic notifications' card (Obavijesti), and **the in-place
  editor whole**: every text and its reset, a photo, the announcements, the gym's cards,
  the price list's rows, the questionnaire's questions, Tekstovi (`_can_edit_texts`, the
  templates' `can_edit_texts`; its two fetches' JSON guard `_admin_fetch`).
- **A Trener** is staff without them (`is_trainer` alone): every other staff route
  (`_require_trainer`: the timetable, its termini and rosters, "Dodaj člana", "Veličina
  grupe", since 15.12.2026 the admin's raspored whole (a termin removed for its date, a
  day closed and opened, "Dodaj custom termin", and since 17.12.2026 its edit mode, the
  weekly timetable's grid, Termini's content until then: `docs/booking.md`; a refusal of "Dodaj
  člana" whose way out is an uplata or Članarine tells him "javi adminu da …" since
  16.12.2026), the members' kartons, gym trainings and their templates, the library
  and the programmes, the chat but Obavijesti, acting as a member). He sees a member's
  pages as a member does (no ✎, no editable text; /cjenik, the plan cards, the payment
  page, the questionnaire and the guide as a member reads them: he never sends the
  questionnaire), and on staff's pages no count of members (the lists' chips) and no way
  to an admin's page (the bar, Poruke's chips).
- **Staff** is any of the three (`app._is_staff`; a template asks `can_edit_copy`, which
  since 15.12.2026 says staff and nothing else: whether a viewer edits texts is
  `can_edit_texts`). Every decision about what a viewer sees or may do as staff asks
  that, never `is_trainer` alone. The owner is never a member
  (`db.memberships_overview` leaves him out).
- **Every staff route is classed**: an admin's (`app._ADMIN_ROUTES`), the owner's
  (`app._OWNER_ROUTES`), any staff's (`_require_trainer`, listed in `tests/test_uloge.py`).
  The test walks every route of the app and fails for one that calls a guard and is in
  no list, or in the wrong one: a route added later is classed there.

## Routes

| Route | Who | What |
|---|---|---|
| `POST /pogled` | staff | switches the account between its admin and member view |
| `GET /kao`, `POST /kao/{user_id}` | staff | "Gledaj kao član": the list; into a member's account, the whole app |
| `POST /kao/izlaz`, `GET /kao/izlaz?kamo=…` | anyone | "Izađi"; a bar link out of a tab's view |
| `POST /admin/session/{id}/clan/{member}` | staff | since 17.12.2026 a name in a termin's window: his training of it, in the window (below) |
| `POST /admin/session/{id}/zakljucaj`, `POST /admin/session/{id}/pin`, `POST /admin/otkljucaj`, `GET /admin/danas` | staff (the door: the lock's own account) | since 17.12.2026 the gym tablet's lock: "Zaključaj za dvoranu", "Promijeni PIN", "Otključaj", "Termini danas" (below) |
| `GET /kao/zapisi` | owner | "Radnje u ime članova", the record |
| `GET /kartoni` | staff | the admin's list of members → one member's karton (`POST /karton/clan`) |
| `GET /dvoranski/clanovi` | staff | the admin's list → one member's Dvoranski treninzi (`POST /dvoranski/clan`); "Predlošci treninga →" |
| `GET /korisnici`, `POST /korisnici/{id}/obrisi` | admin (staff's from 7.12.2026 until 15.12.2026) | every account, a search, deleting a member's account (below) |
| `POST /korisnici/{id}/trainer` | admin (the owner's until 15.12.2026) | the Trener's role: staff on or off (below) |
| `POST /korisnici/{id}/admin`, `GET /statistika` | owner | the admin's role (below); `docs/booking.md` |

## The two views of a staff account

- A staff account has an **admin view** and a **member view**, kept in its session
  (`view`). After a login it is in the admin view. The avatar's menu switches it
  ("Pogled člana" / "Admin pogled", `POST /pogled`, landing on `/`).
- **The bar follows the page.** Every GET route is classed as an admin page, a member
  page or a shared one (`app._PAGE_KINDS`, read by `_page_kind`; `tests/test_nav.py`
  fails for a route nobody classed). A page of either side that is asked for as a page
  (`_page_asked`: a navigation, not a fetch, not a prefetch) takes the view along
  (`_staff_view`); a shared page (`/`, `/raspored`, `/prehrana`, `/profil`, the login
  pages) keeps the view it was opened in.
- The view decides which bar is drawn and how `/raspored` renders for staff. Nothing
  else: every route keeps who may open it.
- **The admin view's bar**: Početna, then three menus: **Članovi** (Kartoni, Trenutne
  članarine, Poruke since 3.12.2026 with the count of the members' unread messages, which
  Članovi ▾ carries too, and since 5.12.2026 its three pages, Razgovori, Obavijesti
  (messages to many) and Postavke (the chat's working hours): `docs/chat.md`; Gledaj kao
  član, Korisnici, staff's from 7.12.2026, the owner's alone until then), **Treninzi** (Raspored,
  Dvoranski treninzi, Online treninzi, Vježbe; Termini until 15.12.2026, the owner: "the
  Raspored tab is pretty much just a double of the same thing": then `/admin` was the
  weekly template's page, reached from the admin's raspored, "Tjedni predložak i
  postavke", until 17.12.2026, and since a redirect to the raspored's edit mode
  (`/raspored?uredi=grupni`); `/admin/…`, a termin's page and a weekly slot's form,
  lights Raspored), **Sadržaj** (Tekstovi, Cjenik, Upitnik, Vodič),
  and the owner's **Statistika**: an admin's bar, the owner's with Statistika. **A
  Trener's** (since 15.12.2026, base.html's `bar_admin_rights`: the bar's account's
  rights, his own in a tab's view too): Članovi without Trenutne članarine and Korisnici,
  Poruke without Obavijesti (its chips Razgovori and Postavke, `_poruke_nav.html`),
  Treninzi whole, no Sadržaj (its pages are a member's to him: Cjenik in his member
  view; Tekstovi is the editor's) and no Statistika. **The member view's bar** is a
  member's with every plan (staff count as holding every plan and book none).
- No tab opens its page in edit mode: every page opens in normal mode, the ✎ pill there
  to press (`docs/copy.md`), an admin's and the owner's alone since 15.12.2026.

## The admin's lists of members

`/kao`, `/kartoni` and `/dvoranski/clanovi` are one template (`kao.html`, the other two
with their own words) over one list (`app._kao_members`: every account that is neither a
trainer nor the owner, the newest first, read in one batch whatever its size) and
one route body (`app._members_list`). A row: the name in his status's colour, the email,
his running plans ("bez članarine" for none), and its entry, a small form.

- A search filters as it is typed (name or email, folded; `?q=` followed).
- **Four chips**, one chosen: Svi · Dvorana · Online · Bez članarine, each with the whole
  list's count, and "3 od 41 · prikaži sve" while one narrows the list: an admin's and the
  owner's; a Trener's chips and line say no number (15.12.2026, the owner: "shouldnt have a
  view in the number of users"), his rows the same. The groups are derived, never stored (`app._member_groups`, the same rule
  the two tabs ask): Dvorana while a plan of `SESSION_KINDS` runs, Online while the
  online plan runs, both when both, Bez članarine when neither. `?grupa=` in the address;
  `/kao` and Kartoni open on Svi, Dvoranski treninzi on Dvorana. Without JS each chip is
  a link and the server draws the group.

## Korisnici: every account, and deleting one

Staff's from 7.12.2026 (the owner: "He should be able to delete a user from the app
completely. Lets allow him to use the Korisnici tab where he can delete a user and all
of its content completely" … "Lets implement a search bar as well on the Korisnici tab";
the owner's alone, a wide table, until then), an admin's since 15.12.2026 (the roles: the
number of users is no Trener's): `GET /korisnici` and deleting are `_require_admin`'s.

- **The list**: every account, unverified ones too, the newest first (as the page always was: who
  registered is what the owner opens it for; the search finds a name), the admin's
  lists' rows (one card, a hairline between them): the name in its status's colour (a staff
  account's the admin's), the email, one muted line of its role (vlasnik, admin, trener,
  polaznik), a member's plans (the running ones, then the lapsed ones with "(istekla)";
  "bez članarine" for none), "čeka potvrdu" while not verified, and "račun od 7.12.2026."
  (its Zagreb day); at its end a member's "Karton →" (his read-only karton), the role's
  buttons its viewer may press (below), and a member's "Obriši". Nothing scrolls sideways; no inline style.
- **An account nobody confirmed goes by itself** (11.12.2026, `db.delete_unverified`:
  `docs/shell.md`, "Since 11.12.2026"): the page's hint says so to the owner and to a
  trainer, "Račun koji 7 dana čeka potvrdu emaila, a na njemu nema ničega, briše se sam."
  (the number is `db.UNVERIFIED_DAYS`). While it waits, its "račun od" is the day of its
  last sign-up or link, the day the 7 are counted from.
- **The roles** (15.12.2026; the owner: "Me and Amir appoint a Trainer"): a ladder,
  Član ↔ Trener ↔ Admin, one step a button, each asking first (`data-confirm`), each row
  the steps its viewer may press (`app._role_moves`). The owner: a member's "Promoviraj u
  trenera", a Trener's "Promoviraj u admina" and "Ukini trenera", an admin's "Ukini
  admina"; his own row none. An admin: a member's "Promoviraj u trenera" and a Trener's
  "Ukini trenera"; an admin's, the owner's and his own role are the words of the row's
  line alone. `POST /korisnici/{id}/trainer` (`_require_admin`) puts staff on, or off with
  the admin's rights (flashes "… je sada trener.", "… više nije trener."); `POST
  /korisnici/{id}/admin` (`_require_owner`) the admin's rights on, with staff, or off,
  leaving a Trener ("… je sada admin.", "… više nije admin."). Refused: the owner's own
  role taken ("Vlasniku se uloga ne može ukinuti."), an admin's step on an admin, the
  owner or himself ("Ulogu admina i vlasnika mijenja samo vlasnik."). Each is one UPDATE
  that writes both flags as the rule needs (`db.set_trainer_id`, `db.set_admin_id`;
  locks: the account's row alone), an admin's with what he may change in its WHERE, so an
  account made an admin meanwhile is not his: two at once leave the later one's answer,
  never a row against the CHECK (`tests/test_uloge.py`, two connections). Out of band:
  `scripts/make_trainer.py <email>` (a Trener), `--admin`, `--revoke`, `--admin --revoke`.
  The owner's page alone has his sentence about roles and the record's link; an admin's
  says "Trenera postavljaš ti, admina samo vlasnik aplikacije."
- **The search** is `/clanarine`'s: the same field (name or email, folded, base.html's
  `qmtFilter` as it is typed, "Traži" sending `?q=` to the server's filter without the
  script), kept after a write (`app._back_with_search`, the Referer's `?q=`).
- **Deleting an account** (`POST /korisnici/{id}/obrisi`, `db.delete_account`): a
  member's alone. Refused, each with its sentence: one's own account, the owner's (never),
  a staff account's (its role is taken away first), one whose plan a card subscription
  renews ("… prvo otkaži pretplatu"; one cancelling at its period's end may go); no such
  account is a 404. What goes: the account and everything that hangs on it by ON DELETE
  CASCADE (bookings, memberships, plan_extensions, reminders, push_devices,
  onboarding_responses, training_logs, weights, limitation_files, progress_photos,
  workout_logs, gym_trainings with their blocks and items, messages), then his files from
  storage, after the transaction commits (a file with no row is harmless, a row with no
  file is not). What stays, its key to him NULL (SET NULL): the ledger's rows (the
  statistics keep the money, no longer whose it was), the rows where he was only the
  actor (a former trainer's `updated_by`, `created_by`, `voided_by`, since 10.12.2026 a
  booking's `added_by`, a message's `sender_id`), and the acting record's rows of staff
  acting as him (`member_id`): what staff did stays the owner's record, the name the
  record wrote of him does not (`db.DELETED_NAME`,
  "obrisan račun", in its place: "completely" is the owner's word). A deletion that meets a
  deadlock (a write of his that takes its row before his membership's) deletes nothing and
  says "Račun se upravo mijenjao pa nije obrisan — pokušaj ponovno." A place he held frees
  itself (places are counted from the bookings). Locks: his row first
  (FOR UPDATE); everything that writes a row naming him takes his row before his
  membership's (`db._member_held`, `_member_locked`), so a booking or an uplata
  at that moment goes in first and goes with him, or waits and finds no one: no orphan
  row, no 500.
- **The question** (`#delDlg`, the `.fb-modal` idiom): his name and email, what goes in
  numbers, only what he has (`db.account_contents`, one statement for the page; "12
  rezervacija", "Karton: 2 unosa mase, 1 dokument, upitnik", "3 datoteke"), "Uplate ostaju
  u statistici bez imena. Ovo se ne može poništiti.", and "Za potvrdu upiši OBRIŠI": the
  field has the focus, "Obriši račun" waits for the word (any case, the diacritic or not:
  folded). The server asks the same word, so a slip or a replayed form deletes nothing.
  "Obriši" shows with the script alone.
- After: back to `/korisnici` with the search kept, "Korisnik je obrisan."; the log says
  `[korisnici] account <id> deleted by <id>`, ids alone; no email goes. Staff acting as
  him then end at their next request (the acting guard: "Pregled kao član je istekao"),
  his own session is a guest's.

## Staff act as a member

While a staff account is "in" a member's account, `current_user(request)` IS that member,
so every page and route behaves exactly as for him: his plans and gates, his forms, every
staff route refused. The staff account is the actor beside him (`request.state.actor`,
`app._acting` / `_actor`). The session holds `as_user_id`, `as_seen`, `as_back`, and in a
tab's view `as_scope`. Only staff act, only as a member (neither a trainer nor the
owner).

**Three ways in:**

1. **The whole app** (`app._enter_member`): Članovi → Gledaj kao član; a termin's
   roster's "Kao član →" (landing on his gym training of that termin; from 15.12.2026
   its panel on the raspored too, since 17.12.2026 the termin's window, its "Termin",
   "Izađi" back to the window); the read-only karton's "Otvori kao član". A termin still
   ahead was booked for him this way, by every rule of
   a booking, and one that has begun is not (`book()` refuses it): since 10.12.2026 the
   roster itself adds him to that one, "Dodaj člana", and marks the row it added
   ("dodano naknadno · <who>", its "Ukloni"), and since 15.12.2026 the same button books
   him on one ahead too, by every rule of a booking, and tells him; staff as
   themselves, never while acting (`docs/booking.md`, Booking).
2. **One tab's view** (`as_scope`): from Kartoni ("Otvori karton →") and the admin's
   Dvoranski treninzi ("Otvori treninge →"). The request is the member's on his two areas
   alone (`/karton…`, `/dvoranski…`, `/media/…`; `app._in_member_tab`), read and write.
   Any other request ends the view before it runs: a page asked for is sent on to its own
   address with one flash ("Izašao/la si iz pregleda člana."); a write that still carries
   the member's marker runs nothing. A browser's prefetch ends nothing (a 503, the
   session untouched). The bar over a tab's view is the staff account's own admin bar,
   and each of its links leaves the view first (`GET /kao/izlaz?kamo=…`).
3. **A termin's window** (17.12.2026; `as_scope` "termin", `as_termin` the termin): a
   name in the window's strip (`POST /admin/session/{id}/clan/{member}`,
   `app.window_enter`) opens his training of that termin, made the first time as
   `/dvoranski/termin/{id}` makes it, drawn under the window's head and names strip in
   the place of the "Gledaš kao" strip (`docs/booking.md`, "A termin's window"). The
   request is the member's on his training of THAT termin alone (`app._in_termin_view`:
   `/dvoranski/termin/{that id}`, `/dvoranski/trening/{its id}` and its writes,
   `/media/…`; the training's id read with the termin, `db.window_view`). The window's
   own routes (`app._window_route`: another name, "Termin", the lock) are the staff
   account's: they end or move the view before they run, no flash, no marker asked (a
   prefetch of one ends nothing). The page of another training off the view (the
   browser's Back to the name before) goes back to the window, no flash; any other
   request ends the view as a tab's view ends. Its expiry and a stale page's write go
   back to its window (its `as_back`), not to `/kao` or the karton. Unlocked, the rest is
   as acting is: staff's rights on the training (rule 1: at any time), the 30 idle
   minutes, the marker on every write, a row of the record for the entry and each write.
   Locked for the gym: below, "The gym's tablet".

**What holds every way:**

- **The strip** (`.kao-bar`) over every page: "Gledaš kao: Ivan Horvat" (the name in his
  status's colour) and "Izađi", back to where the view was entered. Not in a termin's
  window: its head and its names strip say whose training it is (his name large).
- **It ends** at "Izađi", at logout, and after `ACT_AS_IDLE_MINUTES` (30) with no
  request: the first request after that, GET or POST, runs NOTHING and goes back to the
  picker (a termin's window: back to the window). The same when the member is gone or
  has become staff. Never in the tablet's lock (below).
- **A write goes only to the identity its page was drawn for**: a page drawn while acting
  carries `<body data-kao="<id>">`, and base.html adds `?kao=<id>` to every form that
  posts and `X-QMT-Kao` to every fetch that is no GET. The guard checks it before every
  route (`app._acting_guard`, a pure ASGI middleware inside the session's): acting with
  the marker absent or another member's → nothing runs; not acting with a marker present
  → nothing runs. So acting needs JavaScript; a member's own forms carry no marker.
- **Closed while acting**: the three `/placanje` routes ("Plaćanje karticom pokreće član
  sam."), `POST /pretplata/{tier}` (he ticks its boxes himself), `POST /upitnik` (the
  consent must be his) and `POST /upitnik/odgodi` (so is his reminder), and push notifications: the profile's card is not drawn, for the
  browser is the staff member's and his reminders would come to it. Since 8.12.2026 his
  Google Calendar (`docs/booking.md`, "His termini in his own calendar"): neither its
  card on the profile ("Kalendar") nor its card on the raspored (`#gkal`) is drawn, the
  consent's start (from either) and "Odspoji" refuse ("Kalendar član uključuje sam."),
  and a consent's answer that comes back while acting stores nothing: the consent and
  the key are his. (His calendar link, 7.12.2026, was closed to them the same way until
  it went on 8.12.2026.) A booking staff make or drop as him reaches his Google calendar
  as his own does.
- **The record** (`ActingLog`): a row for the entry and for every write that runs while
  acting (the exit too; none for a GET): when, who, as whom, the method, the path, the
  status. Writing it never fails the request. The owner reads it on `/kao/zapisi`. In
  the tablet's lock none for a write (below): a row when the lock is set and one when it
  is opened, as nobody (`member_id` NULL, "—" in the name's column).
- **The session's password marker** (`pw`, `app._session_user`) is the staff account's:
  a member's own password reset ends no staff view; a reset of the staff account's
  password ends its other sessions, a view with them.
- While staff act as a member the karton's and the tab's titles name him ("Karton — Ivan
  Horvat"), and his karton shows the questionnaire's staff-only parts under "Vidi samo
  trener".
- Staff may prepare any later booked termin's training of his (rule 1 of
  `docs/gym-training.md`): since 7.12.2026 from his karton's diary, a row each on its day
  (`docs/karton.md`, rule 9; the owner: "The admin can open the training only through
  the karton calendar and change it there."; his Dvoranski treninzi listed them for staff
  from 27.11.2026 until then and is exactly his own list since), and a training not his to
  write now leads them back there: its page's "← Natrag" and its osvrt's save go to its
  diary row, not to the tab. On his Dvoranski treninzi they plan a counted training
  outside a termin (rule 15). In a termin's window both go back to the window's own:
  "← Natrag" to the window, the osvrt's save to his training there.

## The gym's tablet: the lock (17.12.2026)

The owner: "the goal is for him to setup a tablet in the middle of the gym and then
people can use the tablet instead of their phones to track their trainings"; asked, "I
want the lock" (logged in as Amir, a tablet left open reaches Članarine, Korisnici and
every karton), "yes that is unavoidable IMO, everyone can see the progress of everyone
else" (anyone at the tablet opens any booked member's training) and "Yes, the feedback
note is private and should be input from their own phone".

- **"Zaključaj za dvoranu"** (`POST /admin/session/{id}/zakljucaj`, `app.tablet_lock`):
  on the window of a termin of today (Zagreb's day) that is not removed; on another
  day's window the button is not drawn and a line says why. The first lock of an
  account sets its **PIN**, typed twice: 4 digits, kept on its row as a password is
  (`users.tablet_pin`, bcrypt, migration `c4e8a1f05b37`); later locks ask nothing, and
  the lock's dialog offers "Promijeni PIN" (`POST …/pin`: a new one twice, no old one
  asked: whoever is there is in the account already). The lock lives in the session,
  signed as the session is: `lock` (the staff account's id) and `lock_termin` (the
  termin the tablet stands on); nothing of the PIN. Any view ends with it.
- **Confined by the guard** (`app._lock_guard`, which `_acting_guard` hands a locked
  session to before anything else). What runs, in this order: `POST /logout`, always;
  the lock's account checked first (gone, no longer staff, its password changed, or
  not the one the lock names: the session is cleared whole, the request to "/"); a
  prefetch runs nothing (503); the PIN's door, `POST /admin/otkljucaj`, with the view as
  it is; the window's pages and a name, the staff account's, the view ended first (`GET
  /admin/session/{id}`: the name picker of a termin of today not removed, which the
  tablet then stands on, any other to `GET /admin/danas`; `POST
  /admin/session/{id}/clan/{member}`); while a name's view holds: his training of the
  view's termin, as him, if he is a member booked on it and the termin is today's and
  not removed (`GET /dvoranski/termin/{that id}`, `GET /dvoranski/trening/{his id}` and
  its writes, `GET /media/…`: there an exercise's clip of one of his gym trainings
  alone, `db.gym_clip`; his karton's files, his own by `/media`'s rule, answer 404 in the
  lock, Fable's review of 17.12.2026), a write only with his marker. **Closed in the lock,
  whoever's** (`app._LOCK_CLOSED`): the osvrt (`…/osvrt`, GET and POST), the training's
  deletion (`…/obrisi`), "Isprazni trening" (`…/isprazni`) and its date (`…/datum`).
  Nothing else: a page asked for goes (303) to the name picker, a form to it with
  `?odbijeno=1` (its sentence, `tablet.refused`), anything else a bare 403. No admin
  page, no karton, no member's other training, no `/dvoranski`, no profile, no chat, no
  raspored, no login, no "Izađi", not the lock's own other writes.
- **The rights are the member's own**: `app._gym_staff` is false in the lock, so rule
  1's window holds (before it the page is as he sees it then; after it, read only) and
  rule 15's staff-only parts stay closed; the training's page is drawn with no actor
  (its buttons in the member's own order).
- **What it shows**: no top bar, no chat bubble, no reminder card, no install banner, no
  "Uredi tekstove"; the head (the day, the time, the title), "Termini danas" (the day's
  termini not removed, each its time, its title and how many are on it; a tap moves the
  tablet there), the names strip without "Termin", "Otključaj" (the PIN's dialog: a
  wrong PIN says so; "Odjava" beside it for a forgotten one). Before a name is tapped,
  and after "Termini danas", the name picker: the termin's names as large buttons and
  the sentence to pick one's own (`tablet.pick`); a termin with nobody says so
  (`tablet.nobody`). **Names are plain**: the first name and the last name's initial
  ("Ana K."; Lj, Nj and Dž one letter; two alike get the whole last name;
  `app._plain_names`), no email, no status colour. On a training the saved osvrt is not
  drawn, and where "Završi trening" stood the page says the osvrt is written on one's
  own phone (`tablet.osvrt`).
- **It never ends by idleness**: only the PIN or a logout ends it. The PIN
  (`app.tablet_unlock`): the lock's own account's; a try is counted before it is
  checked, and five wrong ones in a row make every try refused for a minute, the right
  one too (`auth.pin_try`, the login's throttle's way: in memory, a right PIN forgetting
  the wrong ones); a wrong one changes nothing, back where it was typed with the dialog
  open; the right one ends the lock and any view and lands on that termin's window,
  "Termin", as the staff account. **Ten wrong PINs in a row end the session whole**
  (`auth.PIN_OUT`, `pin_wrong`'s answer; Fable's review, 17.12.2026: five tries a minute
  are every PIN in a day and a half of the gym's hours, and behind the lock is the
  admin's account): the tablet is at the login page, which says why, until its account
  logs in again with its password; the PIN stays as it was.
- **The record**: no row for a write in the lock (the member writes himself, and a day
  of ticks would bury staff's actions the record is for); one row when the lock is set
  and one when it is opened (who, when), as nobody.
- **The browser's Back** shows nothing of before the lock: base.html asks the server
  again for a page Back brings from the back-forward cache or the HTTP cache whose lock
  state is not the session's (`docs/shell.md`).

## A member's status, one colour

`models.member_status` over his membership rows and a day:

- **grace** (amber): a plan of his runs and its payment is due (`Membership.is_due`:
  running and today ≥ its payment day, `Membership.pay_day`: `next_payment`, or since
  9.12.2026 the later day staff set, `docs/booking.md`; the same test as the chip
  "dospijeva" on Moja članarina, so the two never disagree);
- else **active** (green) while one runs;
- else **lapsed** (red) when he holds a row and none runs;
- else **none** (grey): he never had a plan.

A staff account is **admin** (indigo) in the admin view and in a tab's view, and
**active** in its member view (`app._status_of`). It is one class, `st-<status>`: the
avatar's fill, and a member's name wherever he is shown (`_status.html`'s `st.name`, with
an unseen label for a screen reader; never a visible word). A list reads its members'
statuses at once (`db.member_statuses`, or the rows it has already), never a query per
row. The tokens (`--st-*`, `--admin*`) and where a name is coloured: `docs/shell.md`.
Every way into a member's account wears the admin's tint (`.act-kao`). Amber keeps its
other meanings (the karton's flags, "Nisam bio/la", the trust note).

## Data, code, tests

`models.py`: `User.is_trainer`, `User.is_admin` (migration `b7d41c9e2a60`, which made
every account that was staff that day an admin, and the CHECK `ck_users_admin_staff`),
`User.tablet_pin` (migration `c4e8a1f05b37`, 17.12.2026), `ActingLog`, `member_status`.
`auth.py`: "the tablet's PIN" (`pin_ok`, `pin_try`, `pin_right`, `pin_wrong`,
`THROTTLE_PIN`, `THROTTLE_PIN_BLOCK`). `db.py`: "the termin's window and its lock"
(`set_tablet_pin`, `window_view`, `termin_trainings`). app.py: "the termin's window and
its lock: the guard's part" (`_window_route`, `_in_termin_view`, `_lock_guard`,
`_LOCK_CLOSED`) and "the termin's window and its lock" (`_window`, `_plain_names`,
`window_enter`, `tablet_lock`, `tablet_pin`, `tablet_unlock`, `tablet_today`).
Templates: `_tablet.html` (the window's head and strip, the picker, the day's termini,
"Otključaj", the script), `_tablet_admin.html` (staff's unlocked chrome, the lock's
dialog), `roster.html`. Tests: `tests/test_tablet.py`.
`db.py`: "the roles" (`set_trainer_id`, `set_admin_id`,
`set_trainer`), "staff acting as a member: the record", `member_statuses`,
`memberships_overview`. `app.py`: "the roles" (`_is_admin`, `_can_edit_texts`), the
guards (`_require_trainer`, `_require_admin`, `_admin_fetch`, `_require_owner`) and "the
admin's routes" (`_ADMIN_ROUTES`, `_OWNER_ROUTES`), "the two views
of a staff account", "staff act as a member" (`_ActingGuard`, `_acting_guard`,
`_acting_check`, `_enter_member`, `_find_member`, `_kao_members`, `_member_groups`,
`_members_list`), `_ctx` (`bar_*`, `kao`, `kao_tab`, `can_edit_texts`, `is_admin`,
`bar_admin_rights`), "korisnici" (`users_page`, `grant_trainer`, `grant_admin`,
`_role_moves`, `delete_user`, `_deletion_lines`). `db.py`: "korisnici: deleting an
account". Templates: `kao.html`, `kartoni.html`, `dvoranski_clanovi.html`,
`kao_zapisi.html`, `korisnici.html`, `_status.html`, base.html's bar and strip.
`scripts/make_trainer.py`. Tests: `tests/test_uloge.py` (the roles: the routes' walk,
the refusals, a Trener's pages, the bar, the counts, the roles' control, the migration),
`tests/test_kao.py`, `test_nav.py`, `test_status.py`, `test_korisnici.py`.
