# The night of 2.–3.12.2026: grace push, Spol, the questionnaire's audiences, the chat

The owner, going to sleep: "Can we now build the push notification feature we planned?
The users should get a push notification on the day their sub runs out telling them they
are in their grace period. Also, lets make the "Spol" mandatory on signup with a third
option for users which dont want to give that info … Then if a user is male, avoid the
pregnancy questions in the questionaire. Also for users who fill the questionaire in the
gym, lets avoid questions "gdje treniras" and "which equipment you use" etc which only
refer to online training plan users. Lets also plan out an implementation for a chat in
the app which will be a chat with the trainer Amir. Amir will see messages in his inbox,
the chat box for users will be a bubble in the lower part of the screen or give me a your
suggestion. Users will have a limit of one message per day sent to Amir via the app. I am
going to sleep so you have freedom to build it and give me a report in the morning with
the decisions you took and the design you chose."

**Built locally only. Nothing is committed, pushed or deployed** (a deploy needs his word;
memory `qmt-deploy-needs-explicit-word`). The report at the end says what is done.

## 1. "Članarina je istekla": a push on the day the paid month ends

- **When**: on the day of `next_payment`, the first day of the grace week (the amber days),
  from 09:00 (the membership reminders' hour, none 21:00–08:00), once per plan per
  cycle (claimed `p:istekla`, `<plan>:<next_payment>`). A plan paid before 09:00 that day
  moves its date and gets none. Plans by the month only (grupni, poluindividualni,
  online, prehrana): plans held by termini have no grace week.
- **Push only**, as asked; the email reminder three days before dospijeće stays as it is.
- **Words** (code, as every reminder's): "Članarina je istekla" / "Grupni trening: do
  10.12. još možeš trenirati i rezervirati. Uplati na vrijeme." It opens the plan's
  payment window (`/uplata/<plan>`) or `/moja-clanarina` for a plan without one.

## 2. "Spol": asked of everyone, with "Ne želim navesti"

- `SEXES` gets a third value, `"x"`: **"Ne želim navesti"** (the words the profile already used for "not said"). NULL stays "never asked".
  The grammar reads `x` as a reader who has not said (both slash forms).
- **Sign-up** (the page and the window): "Spol" is required, a select that starts on
  "Odaberi…". Refused without it.
- **The profile**: "Spol" is required; "Odaberi…" stands in it only while none is stored.
- **Existing members** (all six have none): asked on a one-tap step right before the
  questionnaire, and only while a question is marked "Ne pita se muškarce". Not at login
  (first planned): that would send every member to his profile once, for nothing he
  needs, and change how every account logs in.

## 3. The questionnaire: who is asked what

- A question has a new setting, **"Kome"** (in edit mode, beside the others): *Svima*,
  *Samo uz online plan*, *Ne pita se muškarce*. Amir can change it on any question.
- A man (`m`) skips the questions marked "Ne pita se muškarce"; a woman, "Ne želim reći"
  and not answered are asked them.
- A member without an online plan running (the gym's) skips "Samo uz online plan".
  A member with both plans is asked everything.
- A question asked after a skipped one (its condition) is skipped with it.
- **Which questions on production** (set by a script after the deploy, his to change):
  "Jeste li rodili unazad godinu dana?" and "koliko ste poroda imali …" → *Ne pita se
  muškarce*; "Gdje ćeš trenirati?" (place and equipment) and "Koliko minuta imaš za jedan
  trening?" (a gym termin is an hour) → *Samo uz online plan*. "Koliko dana tjedno" and
  "na koji dio tijela" stay for everyone: they say something about a gym member too.

## 4. The chat with the trainer (`docs/chat.md`)

- **The member's side: the bubble he asked for**, bottom right, 56px, the brand's red, on
  every member page but the one-task pages (the player, the questionnaire), the gym
  training (its own foot) and the chat's page. A tap opens a window: a sheet from the
  bottom on a phone, a panel above the bubble on a computer; the thread (his at the right
  in the red tint, the trainer's at the left), the box and "Pošalji". A dot on the bubble
  counts the trainer's unread replies. Without a script the bubble is a link to
  `/poruke`, the same as a page, which a notification opens too.
- **One message a day** (a Zagreb calendar day): after it, the box becomes "Danas si već
  poslao/la poruku. Sljedeću možeš poslati sutra." Held by the database itself (a partial
  unique index), so two taps at once never send two. Up to 1000 characters, text only.
- **Amir's side: Članovi → Poruke**, with the count of unread on Članovi ▾. Every thread,
  the newest first, each its unread count and its first line; a thread opens read, with
  the reply's box (no limit) and the way to the member's karton.
- **Replies reach the member as a push notification** ("Trener ti je odgovorio", the
  reply's first words) when he has them on. The member sees replies as from "Trener" (a
  text Amir can retype, e.g. to "Amir"); staff see who wrote each.
- "Pročitano" under the member's last message once Amir opened it.
- Staff acting as a member see his thread read-only and mark nothing read.
- **Left for the owner**: a notification to Amir for a new message (staff have no push
  today; an email to the studio is the simple way), photos or files, deleting a message,
  and how long messages are kept (they may hold health details: for the lawyer).
- **His answers (4.12.2026)**: no notification, Amir sees the count when he opens the app;
  messages are kept (with the account); no photos, files or deleting for now. "We can
  redeploy."
