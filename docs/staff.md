# Staff: the two views, the admin's lists, acting as a member, a member's status

Read this before touching what a trainer or the owner sees differently from a member:
the admin bar, the lists of members, "Gledaj kao član", the guard in front of every
route, or the status colours.

## Who is who

- **The owner** is the `OWNER_EMAIL` account, by env var, never handed over in the app.
  He alone manages roles (on `/korisnici`, which staff see since 7.12.2026), sees
  `/statistika` and the record of acting as a member (`/kao/zapisi`): `_require_owner`.
- **A trainer** is an account with `is_trainer`, granted by the owner on `/korisnici`.
- **Staff** is either (`app._is_staff`; a template asks `can_edit_copy`). Every decision
  about what a viewer sees or may do as staff asks that, never `is_trainer` alone. Staff
  routes go through `_require_trainer`. The owner is never a member
  (`db.memberships_overview` leaves him out).

## Routes

| Route | Who | What |
|---|---|---|
| `POST /pogled` | staff | switches the account between its admin and member view |
| `GET /kao`, `POST /kao/{user_id}` | staff | "Gledaj kao član": the list; into a member's account, the whole app |
| `POST /kao/izlaz`, `GET /kao/izlaz?kamo=…` | anyone | "Izađi"; a bar link out of a tab's view |
| `GET /kao/zapisi` | owner | "Radnje u ime članova", the record |
| `GET /kartoni` | staff | the admin's list of members → one member's karton (`POST /karton/clan`) |
| `GET /dvoranski/clanovi` | staff | the admin's list → one member's Dvoranski treninzi (`POST /dvoranski/clan`); "Predlošci treninga →" |
| `GET /korisnici`, `POST /korisnici/{id}/obrisi` | staff | every account, a search, deleting a member's account (below) |
| `POST /korisnici/{id}/trainer`, `GET /statistika` | owner | the trainer role; `docs/booking.md` |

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
  član, Korisnici, staff's since 7.12.2026, the owner's alone until then), **Treninzi** (Raspored, Termini,
  Dvoranski treninzi, Online treninzi, Vježbe), **Sadržaj** (Tekstovi, Cjenik, Upitnik, Vodič),
  and the owner's **Statistika**. **The member view's bar** is a member's with every plan
  (staff count as holding every plan and book none).
- No tab opens its page in edit mode: every page opens in normal mode, the ✎ pill there
  to press (`docs/copy.md`).

## The admin's lists of members

`/kao`, `/kartoni` and `/dvoranski/clanovi` are one template (`kao.html`, the other two
with their own words) over one list (`app._kao_members`: every account that is neither a
trainer nor the owner, the newest first, read in one batch whatever its size) and
one route body (`app._members_list`). A row: the name in his status's colour, the email,
his running plans ("bez članarine" for none), and its entry, a small form.

- A search filters as it is typed (name or email, folded; `?q=` followed).
- **Four chips**, one chosen: Svi · Dvorana · Online · Bez članarine, each with the whole
  list's count. The groups are derived, never stored (`app._member_groups`, the same rule
  the two tabs ask): Dvorana while a plan of `SESSION_KINDS` runs, Online while the
  online plan runs, both when both, Bez članarine when neither. `?grupa=` in the address;
  `/kao` and Kartoni open on Svi, Dvoranski treninzi on Dvorana. Without JS each chip is
  a link and the server draws the group.

## Korisnici: every account, and deleting one

Since 7.12.2026 staff's (the owner: "He should be able to delete a user from the app
completely. Lets allow him to use the Korisnici tab where he can delete a user and all
of its content completely" … "Lets implement a search bar as well on the Korisnici tab";
the owner's alone, a wide table, until then): `GET /korisnici` is `_require_trainer`'s.

- **The list**: every account, unverified ones too, the newest first (as the page always was: who
  registered is what the owner opens it for; the search finds a name), the admin's
  lists' rows (one card, a hairline between them): the name in its status's colour (a staff
  account's the admin's), the email, one muted line of its role (vlasnik, trener,
  polaznik), a member's plans (the running ones, then the lapsed ones with "(istekla)";
  "bez članarine" for none), "čeka potvrdu" while not verified, and "račun od 7.12.2026."
  (its Zagreb day); at its end a member's "Karton →" (his read-only karton), the owner's
  role button, and a member's "Obriši". Nothing scrolls sideways; no inline style.
- **An account nobody confirmed goes by itself** (11.12.2026, `db.delete_unverified`:
  `docs/shell.md`, "Since 11.12.2026"): the page's hint says so to the owner and to a
  trainer, "Račun koji 7 dana čeka potvrdu emaila, a na njemu nema ničega, briše se sam."
  (the number is `db.UNVERIFIED_DAYS`). While it waits, its "račun od" is the day of its
  last sign-up or link, the day the 7 are counted from.
- **The roles stay the owner's**: `POST /korisnici/{id}/trainer` is `_require_owner`'s,
  and only the owner's page shows its buttons, its sentence about roles and the record's
  link.
- **The search** is `/clanarine`'s: the same field (name or email, folded, base.html's
  `qmtFilter` as it is typed, "Traži" sending `?q=` to the server's filter without the
  script), kept after a write (`app._back_with_search`, the Referer's `?q=`).
- **Deleting an account** (`POST /korisnici/{id}/obrisi`, `db.delete_account`): a
  member's alone. Refused, each with its sentence: one's own account, the owner's (never),
  a trainer's (the owner takes the role away first), one whose plan a card subscription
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

**Two ways in:**

1. **The whole app** (`app._enter_member`): Članovi → Gledaj kao član; a termin's
   roster's "Kao član →" (landing on his gym training of that termin); the read-only
   karton's "Otvori kao član". A termin still ahead is booked for him this way, by every
   rule of a booking; one that has begun is not (`book()` refuses it): since 10.12.2026
   the roster itself adds him to that one, "Dodaj člana", and marks the row it added
   ("dodano naknadno · <who>", its "Ukloni"), staff as themselves, never while acting
   (`docs/booking.md`, Booking).
2. **One tab's view** (`as_scope`): from Kartoni ("Otvori karton →") and the admin's
   Dvoranski treninzi ("Otvori treninge →"). The request is the member's on his two areas
   alone (`/karton…`, `/dvoranski…`, `/media/…`; `app._in_member_tab`), read and write.
   Any other request ends the view before it runs: a page asked for is sent on to its own
   address with one flash ("Izašao/la si iz pregleda člana."); a write that still carries
   the member's marker runs nothing. A browser's prefetch ends nothing (a 503, the
   session untouched). The bar over a tab's view is the staff account's own admin bar,
   and each of its links leaves the view first (`GET /kao/izlaz?kamo=…`).

**What holds either way:**

- **The strip** (`.kao-bar`) over every page: "Gledaš kao: Ivan Horvat" (the name in his
  status's colour) and "Izađi", back to where the view was entered.
- **It ends** at "Izađi", at logout, and after `ACT_AS_IDLE_MINUTES` (30) with no
  request: the first request after that, GET or POST, runs NOTHING and goes back to the
  picker. The same when the member is gone or has become staff.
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
  status. Writing it never fails the request. The owner reads it on `/kao/zapisi`.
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
  outside a termin (rule 15).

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

`models.py`: `User.is_trainer`, `ActingLog`, `member_status`. `db.py`: "staff acting as a
member: the record", `member_statuses`, `memberships_overview`. `app.py`: "the two views
of a staff account", "staff act as a member" (`_ActingGuard`, `_acting_guard`,
`_acting_check`, `_enter_member`, `_find_member`, `_kao_members`, `_member_groups`,
`_members_list`), `_ctx` (`bar_*`, `kao`, `kao_tab`), "korisnici" (`users_page`,
`delete_user`, `_deletion_lines`). `db.py`: "korisnici: deleting an account". Templates:
`kao.html`, `kartoni.html`, `dvoranski_clanovi.html`, `kao_zapisi.html`, `korisnici.html`,
`_status.html`, base.html's bar and strip. Tests: `tests/test_kao.py`, `test_nav.py`,
`test_status.py`, `test_korisnici.py`.
