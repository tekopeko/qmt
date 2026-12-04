# The chat with the trainer

Read this before touching the bubble, its window, `/poruke`, the trainer's inbox or the
`messages` table. The owner, 3.12.2026: "a chat in the app which will be a chat with the
trainer Amir. Amir will see messages in his inbox, the chat box for users will be a bubble
in the lower part of the screen … Users will have a limit of one message per day sent to
Amir via the app."

## Routes

| Route | Who | What |
|---|---|---|
| `GET /poruke` | a member (staff → `/poruke/clanovi`, a guest → login) | his thread as a page: the window without a script, a notification's way in |
| `GET /poruke/nit` | a member | the window's insides (`_chat_panel.html`), fetched as it opens |
| `POST /poruke` | a member, not while staff act as him | his message; `X-Chat: 1` (the window) is answered JSON, the page's form a redirect |
| `GET /poruke/clanovi` | staff | the inbox: every thread, the newest first, each its unread count |
| `GET`/`POST /poruke/clan/{member_id}` | staff | one thread, read as it opens; a reply (no limit); 404 for staff or nobody |

## Rules

- **A member sends one message a Zagreb day** (`db.send_member_message`). The partial
  unique index `uq_messages_member_day` (`member_id`, `day`, `NOT from_staff`) holds it,
  so sends at once never both pass, with no lock (`tests/test_poruke.py`). A message is
  cleaned as a copy text (line breaks kept) and is 1 to `MESSAGE_MAX` (1000) characters
  (the CHECK too). Staff reply without a limit, any staff account; the member sees every
  reply as from "Trener" (the slot `poruke.trainer`), staff see who wrote it.
- **Read**: the member's messages are read when staff open the thread; the trainer's when
  the member opens the window or the page, **never while staff act as him** (and then
  there is no box: his messages are his). The member's last message says "Pročitano"
  once read; a trainer's reply on staff's side "pročitano".
- **Who is told**: a reply is a push notification to the member's devices (after the
  answer, `BackgroundTasks`; "Trener ti je odgovorio", the text's first 140 characters,
  opening `/poruke`). Staff have no notification: the admin bar counts the members'
  unread (Članovi ▾ and its Poruke, `db.staff_unread`). The bubble counts the trainer's
  unread replies (`db.member_unread`), and the window's opening clears it.
- **The bubble** (base.html, `#chatFab`): on a member's pages but a one-task page
  (`solo_page`: the player, the questionnaire), a page with its own foot (`no_nudges`:
  the gym training) and `/poruke`; never for staff, in either view, nor while staff act as
  a member. 56px, 16px from the window's corner, under the install and phone cards (z 70);
  a page that has it keeps 96px free under its last line. Without a script it is a link to
  `/poruke`. The window is a sheet from the bottom on a phone (to 699px) and sits above the
  bubble on a computer.
- A thread goes with the member's account (CASCADE); a reply whose writer's account went
  stays, its writer unnamed (SET NULL). The newest `CHAT_SHOWN` (200) are shown.
- The member's words are slots (`poruke.*`, `docs/copy.md`); staff's pages are literals.

## Data, code, tests

`models.Message` (migration `e8c4a2f6d913`); `db.py`: the section "the chat with the
trainer"; `app.py`: the section of the same name; templates `_chat.html` (a thread, both
sides), `_chat_panel.html`, `poruke.html`, `poruke_clanovi.html`, `poruke_clan.html`, and
base.html's bubble, window, script and `.chat-*` look. `tests/test_poruke.py`.

## The owner's decisions (4.12.2026)

- **No notification to staff** for a new message: Amir sees the count when he opens the
  app (Članovi ▾ and Poruke). The owner: "only when he opens the app".
- **Messages are kept** as long as the member's account is (they go with it). They hold
  what members write about their health: the privacy text must say so (a question for the
  lawyer).
- **No attachments or photos, no deleting or editing a message**, "for now".
