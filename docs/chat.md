# The chat with the trainer

Read this before touching the bubble, its window, `/poruke`, the trainer's inbox, the
messages to many, the chat's working hours or the `messages`, `broadcasts` and
`chat_hours` tables. The owner, 3.12.2026: "a chat in the app which will be a chat with
the trainer Amir. Amir will see messages in his inbox, the chat box for users will be a
bubble in the lower part of the screen … Users will have a limit of one message per day
sent to Amir via the app." The second build, 5.12.2026 (his words below): the owner's
mirror, a member's edit, the working hours and their automatic reply, messages to many,
the bubble while staff act as a member.

## Routes

| Route | Who | What |
|---|---|---|
| `GET /poruke` | a member (staff → `/poruke/clanovi`, a guest → login) | his thread as a page: the window without a script, a notification's way in |
| `GET /poruke/nit` | a member | the window's insides (`_chat_panel.html`), fetched as it opens |
| `POST /poruke` | a member, not while staff act as him | his message; `X-Chat: 1` (the window) is answered JSON, the page's form a redirect |
| `POST /poruke/uredi` | a member, not while staff act as him | today's message changed, until the trainer reads it; answered as `POST /poruke` |
| `GET /poruke/clanovi` | staff | Razgovori, the inbox: every conversation, the newest first, each its unread count; "Nova poruka", every member a way into his thread |
| `GET`/`POST /poruke/clan/{member_id}` | staff | one thread, read as it opens (not by the owner); a reply (no limit); 404 for staff or nobody |
| `GET`/`POST /poruke/obavijesti` | admin (staff's until 15.12.2026) | Obavijesti: a message to many (the form), the automatic notifications' card (5.12.2026, `docs/booking.md`) and the ones sent |
| `POST /poruke/automatske`, `…/proba` | admin (staff's until 15.12.2026) | the automatic notifications' settings; the Sunday reminder as typed to the sender's own devices |
| `POST /poruke/obavijesti/proba` | admin (staff's until 15.12.2026) | that message as a notification to the sender's own devices; `X-Proba: 1` is JSON |
| `GET`/`POST /poruke/postavke` | staff | Postavke: the working hours, the automatic reply's text (edited in place: an admin's since 15.12.2026), this device's notifications |

Članovi ▾ → Poruke opens Razgovori; the three pages are chips under their title
(`_poruke_nav.html`), Razgovori's with the unread count. **Obavijesti is an admin's**
(15.12.2026, the roles, `docs/staff.md`: its form counts the members a message reaches,
and a Trener sees no number of members), its card of the automatic notifications with
it: a Trener's chips are Razgovori and Postavke, the rest of the chat his as any staff's.

## Rules

- **A member sends one message a Zagreb day** (`db.send_member_message`). The partial
  unique index `uq_messages_member_day` (`member_id`, `day`, `NOT from_staff`) holds it,
  so sends at once never both pass, with no lock (`tests/test_poruke.py`). A message is
  cleaned as a copy text (line breaks kept) and is 1 to `MESSAGE_MAX` (1000) characters
  (the CHECK too). Staff reply without a limit, any staff account. **The member reads who
  of the staff wrote** (15.12.2026, the owner: "it should be said if its Amir sending the
  message or the Trainer and which Trainer"; `app._writer`, the thread's `writers`): an
  admin's or the owner's message by the writer's first name alone ("Amir"), a Trener's by
  the word and his first name ("Trener Marko", the word the slot `poruke.trainer`), by
  the writer's role now (no column on the message); a message to many by its writer's
  the same; the automatic reply, a writer whose account went and one with no name by the
  word alone ("Trener", "Trener · automatska poruka"). Never a last name nor an address.
  Staff see each writer's full name.
- **He edits it until the trainer reads it** (5.12.2026, the owner: "lets allow them to
  edit the message so that the accidental sends have a remedy"; `db.edit_member_message`):
  today's only, as often as he likes; "uređeno" beside it on both sides (`edited_at`);
  nobody is told of an edit. One UPDATE whose WHERE asks `read_at IS NULL`: the trainer's
  reading takes the same row, so the later of the two waits and reads it anew, and an edit
  never lands after the reading (two connections in the tests). In the window "Uredi
  poruku" is a `details` under the day's limit (it opens without a script).
- **Read**: the member's messages are read when the trainer opens the thread; the
  trainer's when the member opens the window or the page, never while staff act as him.
  **The owner's opening marks nothing** (5.12.2026, his: "can you mirror the inbox Amir
  sees so that I can see it on my owner account as well … at least for this development
  phase"): the count, "Pročitano" and the member's edit stay as they were until the
  trainer opens it; the owner's pages say so. The owner is `OWNER_EMAIL`, whatever his
  trainer flag. The member's last message says "Pročitano" once read; a trainer's reply on
  staff's side "pročitano".
- **The working hours** (`chat_hours`, a row a weekday, its "from" and "until" or none;
  Postavke): until staff first save them, `db.CHAT_HOURS_DEFAULT`, the studio's (pon,
  sri, čet, pet 07:00–20:00). **Up to two shifts a day** (that evening, the owner: "two
  shifts like 7-11 and 15-20"; `opens2`, `closes2`, migration `c3f8e1a6b527`), the second
  starting when the first ends or later (the CHECK too); "+ druga smjena" shows its
  fields. Open in a shift from its "from" up to, not at, its "until", by the Zagreb clock
  (`db.chat_open`). A save writes all seven rows in one upsert (no lock).
- **Staff write to any member, any time** (that evening, the owner: "Amir … should be able
  to send a message to anyone at any time"): Razgovori's "Nova poruka" lists every member,
  searchable, each a way into his thread, where staff write first. The member's
  notification names the writer as his thread does, in words that decline no name and
  give no verb a gender: "Odgovor: Amir" / "Odgovor: Trener Marko" after his own message,
  else "Nova poruka: Amir" / "Nova poruka: Trener Marko" (15.12.2026); for a writer with
  no name, "Trener ti je odgovorio" and "Poruka od trenera", as before.
- **In the hours** a member's message is a notification to **every staff device switched
  on** (`db.staff_push_devices`: the trainer's, the owner's; "Nova poruka: <name>", his
  first words, opening the thread). **Outside them** it goes in all the same, nobody is
  told, and his thread has the **automatic reply** at once, in the same transaction
  (`Message.auto`, no writer): the slot `poruke.away` as he reads it (the owner's words,
  the trainer's voice, "vi"; an emptied text sends none). A refused message gets none.
- **Staff's notifications**: a staff account switches its own on in Postavke (the
  profile's routes and script, `_push_script.html`), and since 16.12.2026 on its own
  profile too, in the member's card "Obavijesti" with Postavke's words for its lead (the
  owner: "Why dont I see the ukljuci obavijesti when I login as an admin on the my
  profil? It should be the same for me and for the users, I want to have that option as
  well"; `push_staff`). Its test speaks of a member's message. Never while staff act as
  a member. Each device is switched on for itself: on 16.12.2026 the studio's account
  had one device on and its phone showed nothing.
- **One notification a message, and the number on the app's icon** (10.12.2026, the
  owner: "can we have a notification on the app when downloaded to show the number of
  notifications which were not read. The number of messages that are unread for now";
  "yes one notification per message is fine"). Each chat notification has a tag of its
  own, so a second no longer takes the first's place: a member's message to staff
  `poruka-<member id>-<message id>` (`app._tell_staff`), a staff message to the member
  `poruka-<message id>` (`_tell_member`), a message to many to each member
  `poruka-<his copy's id>` (`_push_broadcast`, `db.broadcast_copies`). Each carries
  `badge`, the receiver's unread messages with it in: the member's own
  (`db.member_unread`, the bubble's dot), for staff the members' (`db.staff_unread`, the
  count on Članovi ▾ and Poruke). `sw.js` sets the app's number from it as it shows the
  notification (0 clears); no other kind of notification carries one or touches it.
  Every page of a logged-in account sets the number as it loads (`_ctx`'s `app_badge`,
  base.html's `qmtBadge`): a member's unread, a staff account's the members' in either of
  its views; a guest's page clears it (logged out); **while staff act as a member nothing
  is set or closed**: the browser and its icon are theirs. **Reading clears**: the
  bubble's window and `/poruke` close this app's waiting `poruka-` notifications
  (`qmtCloseNotes`) and set the number to what is left (the panel's `data-unread`, the
  page's own count); staff opening one member's thread close his alone
  (`poruka-<his id>-…`) and set what is left, the owner too (his opening marks nothing
  read, so his number stays). What each phone shows: `docs/shell.md`, the PWA.
- **Messages to many** (`broadcasts`, and a copy in each member's thread with
  `broadcast_id`; the owner: "an option to send a message via a push notification to all
  registered users … The same message they can read in their own chat as well … to only a
  selected group or a manually selected users. The user groups are the same ones we
  defined before for the search pills filter"). The form: a chip ticks its group
  (`MEMBER_GROUPS`, `_member_groups`' rule, judged at the moment it is sent), a name is
  ticked by hand, a search narrows the rows; the send asks first, naming how many ("Poslanu
  obavijest ne možeš povući"). Only members receive it (staff and unknown ids passed
  over). Each member's devices are told after the answer ("Poruka od trenera", the first
  words, opening `/poruke`); the row keeps on how many members' phones it landed
  (`pushed`). The member reads it in his chat as from "Trener", marked "obavijest"; his
  reply is his day's one. **The inbox lists none of it**, nor the automatic replies
  (`db.inbox`): a message to all would lift every thread over the real conversations.
  Obavijesti lists the sent ones: when, who, to whom (a whole group's word, else
  "Odabrani"), how many got it, on how many phones it landed, how many have read it.
  "Pošalji meni probno" sends it to the sender's own devices, nothing stored.
- **The bubble** (base.html, `#chatFab`): on a member's pages but a one-task page
  (`solo_page`: the player, the questionnaire), a page with its own foot (`no_nudges`:
  the gym training) and `/poruke`; never on a staff account's pages, in either view (its
  chat would be with itself). **While staff act as a member it is his** (5.12.2026, the
  owner: "so that Amir can fully see how the users see it on their page"): his dot, his
  window, its box and buttons disabled, a line saying why; nothing sent, nothing read.
  56px, 16px from the window's corner, under the install and phone cards (z 70); a page
  that has it keeps 96px free under its last line. Without a script it is a link to
  `/poruke`. The window is a sheet from the bottom on a phone (to 699px) and sits above
  the bubble on a computer.
- A thread goes with the member's account (CASCADE); a reply whose writer's account went
  stays, its writer unnamed (SET NULL). The newest `CHAT_SHOWN` (200) are shown.
- **Staff see whose address a thread is** (6.12.2026, the owner: "sure, lets add an
  email"): the member's email, muted and small, under his name in Razgovori's row (a line
  of its own, `.ib-mail`; none for a member with no name, titled by it) and in his
  thread's head (`.chat-mail`), the owner's mirror of both too; it wraps anywhere, so a
  long one never widens a phone's page (a thread's title too). Never on a member's own
  chat.
- The member's words are slots (`poruke.*`, `docs/copy.md`); staff's pages are literals.

## Data, code, tests

`models.Message` (migrations `e8c4a2f6d913`, `a7e2c5f9d318`: `edited_at`, `auto`,
`broadcast_id`), `models.Broadcast`, `models.ChatHours` (`c3f8e1a6b527`: the second shift); `db.py`: the section "the chat
with the trainer"; `app.py`: the section of the same name; templates `_chat.html` (a
thread, both sides), `_chat_panel.html`, `poruke.html`, `poruke_clanovi.html`,
`poruke_clan.html`, `poruke_obavijesti.html`, `poruke_postavke.html`, `_poruke_nav.html`,
`_push_script.html`, and base.html's bubble, window, script and `.chat-*` look (since
10.12.2026 `qmtBadge` and `qmtCloseNotes`, the app's number). The demo seed's
`seed_chat`. `tests/test_poruke.py` (since 10.12.2026 the number set and cleared in a
browser, the badge's calls and the notifications stubbed); the notifications' tags and
numbers `tests/test_push.py`.

## The owner's decisions

- 4.12.2026: **messages are kept** as long as the member's account is (they go with it).
  They hold what members write about their health: the privacy text must say so (a
  question for the lawyer). **No attachments or photos, no deleting a message**, "for
  now". Amir was then told nothing of a new message ("only when he opens the app").
- 5.12.2026: the owner mirrors the inbox, reading without marking; a member edits until
  the trainer reads it, on its day; Amir is told of a message in the working hours only;
  the hours per weekday, no "away" switch; the automatic reply in the owner's words
  ("when Amir talks to them its "vi", when app talks to them its "ti"", "Poruka" left
  out); messages to all, a group or chosen members; their list apart from the inbox.
