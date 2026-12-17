# What every page shares: the shell, login, errors, the phone rule

Read this before touching `base.html`, the top bar, the login and its pages, the error
pages, the service worker, or anything that must hold on every screen. The look itself
(tokens, components, the measured audit) is the `qmt-design` skill
(`.claude/skills/qmt-design/`): this file does not repeat it.

## Routes

| Route | Who | What |
|---|---|---|
| `GET/POST /login`, `POST /logout` | guest / any | the login (also a modal on every page) |
| `GET/POST /signup`, `GET/POST /auth/verify` | guest | sign-up; the emailed verification link's page, which asks for the password |
| `GET/POST /forgot`, `GET/POST /reset` | guest | a new password by an emailed link |
| `GET /prijava/google`, `GET /prijava/google/povratak`, `GET/POST /prijava/google/dovrsi` | guest | logging in with Google (below; 404 while it is dormant): its start, Google's answer (since 8.12.2026 the Google Calendar consent's too), a new address's completion page |
| `GET /sw.js`, `GET /healthz` | public | the service worker (root-scoped); the healthcheck |
| `/static/…` | public | the logo, the icons, the manifest, the gallery |

## Login and sessions (`auth.py`, app.py "auth")

- Email + password; bcrypt at cost 12 (`BCRYPT_ROUNDS`, a constant; the test suite alone
  lowers it). An unverified account cannot log in: the verification link is sent again.
  Verification links last 24 h, reset links 1 h and work once (they carry a marker of the
  current password hash). **A verification link verifies only with the account's
  password** (6.12.2026, the second security review: someone signs up a member's address,
  she gets "potvrdi email" from her own gym and clicks it, and the account was verified
  with the stranger's password; a mail scanner that opens links did the same). Its GET
  changes nothing: an unverified account's link is a page (`verify.html`, the login's
  look: the email as plain text, the password with its eye, "Potvrdi i prijavi se", a
  link to `/forgot`; its words `auth.confirm.*`); one verified already goes to the login
  saying so; a bad or expired token, or no such account, "Link nije valjan ili je istekao
  — prijavi se za novi." (`db.VERIFY_LINK_BAD`). Its POST checks the password as a login
  does, under the login's own throttle (a wrong one is a failed login, "Pogrešna
  lozinka." back on the page); a right one verifies the account while its password is
  still the one checked (`db.verify_email`, under the row lock a sign-up takes) and logs
  in at once, where a login lands. The token is the email alone.
- **The session** is a signed cookie (HttpOnly, SameSite=Lax, Secure in production) that
  holds `user_id`, the password's marker `pw`, a staff account's `view`, and the keys of
  acting as a member (`docs/staff.md`). `app._session_user` is the one place the
  session's own account is loaded: a session whose marker is not the account's now is no
  session, so **a password reset ends every other session**.
- **The throttle** (`auth.Throttle`, in this one process's memory, a sliding 15
  minutes): 5 failed logins for one email from one address, 20 for one email from
  anywhere, 50 from one address; past a limit the login is refused before its password is
  checked. A login forgets its own failures. An unknown email's password is checked
  against a dummy hash. `/forgot` sends at most 3 reset emails an email and 10 an
  address, then answers the same page and sends none. The address is Cloudflare's
  `CF-Connecting-IP` when the request carries it and it is an address (since 6.12.2026:
  any other text is not used, the connection's own counts), an IPv6 one by its /64.
- **Since 5.12.2026** (the security review before sign-up opens to anyone): a
  verification email (an unverified login's, a sign-up's) at most 2 to one address and
  30 asked from one address, past them the page as for one sent; 20 sign-ups an address
  (10 and 5 until 7.12.2026: the studio's Wi-Fi is one address, and the morning after
  sign-up opened five members came inside ten minutes; the emails' count stays above
  the sign-ups', or an account would be made whose email never goes).
  A login sets **a known device's cookie** (`auth.KNOWN_COOKIE`, signed, half a year,
  naming the account by a hash): from it the account's count from anywhere counts but
  never refuses (nobody can lock its owner out), the reset emails' likewise; a password
  reset forgets the count. **A sign-up with an address that has an account** answers as
  any (no "Račun već postoji"): its owner gets "Već imaš račun" by email, an unverified
  one a link again (since 6.12.2026 this sign-up's, below). In production `/forgot` and a
  sign-up send after the answer.
  Unverified accounts stand in no staff list.
- **Since 6.12.2026** (the second security review, before sign-up opens to anyone):
  - A throttle's key holds an email as `auth.email_key` does (stripped, lower-cased; past
    320 characters, which no account's address is, `#` and its SHA-256), and `take`
    drops every key whose times have all left the window, at most once a minute: a login
    with a megabyte of email no longer stays in memory. Such an email is never looked
    up: its login is an unknown email's, `/forgot` answers its page at once and says 320
    characters of it at most.
  - The counts of the emails to one inbox (verification, reset) key it by
    `auth.inbox_key`: the local part cut at its first `+`, Gmail's dots gone and the
    domain `gmail.com`. Accounts still match exactly.
  - **One cap over every email a stranger can make the app send** (verification, "Već
    imaš račun", reset; never the reminders nor the owner's notices):
    `auth.AUTH_EMAILS_WINDOW` 100 in 15 minutes, `auth.AUTH_EMAILS_DAY` 500 in a day
    (each count a `Throttle` of its own, `auth.THROTTLE_MAIL` and `auth.THROTTLE_DAY`:
    in `THROTTLE` ten thousand other keys could push the count out), asked after an
    email's own limits have
    passed (`auth.take_auth_email`). Past either none goes, the page as for one sent;
    the log says `[mail] auth emails capped (window)` or `(day)`, once a minute at most.
  - `auth.email_ok` refuses `< > ( ) [ ] \ , ; : "` and control characters anywhere.
  - An email's greeting says a first name only of letters (a `-` or `'` between two),
    30 characters at most (`mailer._first`); anything else is "Bok!".
  - A sign-up hashes its password before it looks the address up (both answers cost
    the same). A sign-up for an address whose account is not verified replaces that
    account's password, name and sex (`db.restart_signup`, the row locked) and sends its
    link: nobody has proven the inbox yet, so the last sign-up's values stand, and the
    owner of an address who signs up after a stranger verifies with her own password.
  - `POST /reset`: 10 an address in 15 minutes (`auth.RESET_POSTS_ADDR`; past it "Previše
    pokušaja. Pokušaj ponovno za 15 minuta." on `/forgot`), and nothing is hashed before
    a plain read finds the link still good (`db.reset_link_live`).
- **Since 10.12.2026** (a bot's account on production, made that evening: its name an
  advert with a link, its address a throwaway one, the old trick of making a site's own
  confirmation email carry the advert; here the email said "Bok!" and the account, never
  verified, could not log in and stood on Korisnici alone; the owner: "yes, add both
  guards"):
  - **A name holds no link and no markup** (`auth.name_ok`): one with `<`, `>`, `://` or
    `www.` in it is refused wherever a person types a name, `/signup`, `/profil` and
    `/prijava/google/dovrsi`, each on its own page: "Ime i prezime ne mogu sadržavati
    poveznicu ni znakove < i >." Not a list of what a name is: names keep every
    alphabet, hyphens, apostrophes, dots (two members' names that day held other signs
    still, which a letters-only rule would have refused at their next save).
  - **The sign-up forms' trap**: both forms (the page's and the window's) carry
    `comment`, a text field in a box of no size that clips it (`.hp-field`), out of the tab order
    (`tabindex="-1"`) and of a screen reader (`aria-hidden`), last in the form so no
    password manager takes it for the username, and named for nothing a browser fills.
    A form that comes with it filled is a program's: no account, no email, no count
    taken, and the answer is the page a sign-up gets, so the program learns nothing;
    one log line (`[signup] the hidden field came filled…`), no address in it. Clipped
    and not `display:none`: some of those programs skip a field that is not drawn; and
    where it stands, not at -9999px: thrown off the page it "left" the login window for
    the layout checks (`tests/test_copy.py`, found on 11.12.2026).
  `tests/test_auth_email.py` holds both; `tests/test_google.py` the completion page's.
- **Since 11.12.2026 an account nobody confirmed goes by itself** (offered with the two
  guards: "An account that stays unconfirmed for 7 days and has nothing attached deletes
  itself. Korisnici stays clean without you pressing "Obriši", and a real person can
  simply sign up again"; the owner: "yes, add the automatic clean-up"):
  `db.delete_unverified`, run by the app's hourly loop after the reminders' pass
  (`app._clean_up`; at any hour, it sends nothing).
  - **Which account**: its email not verified, `db.UNVERIFIED_DAYS` (7) after its last
    sign-up or link, not staff (a trainer, the owner's address: never, as
    `db.delete_account`), and named by NO row of the database, in any column that points
    at an account (`db._user_keys`: every foreign key to `users.id`, read off the models,
    so a new table is asked without being listed). An account that never logged in has
    no such row by itself; one that staff touched (acted as it, wrote to it, recorded an
    uplata) stays for an admin to decide with Korisnici's "Obriši".
  - **The days count from the last sign-up or link**: `users.created_at`, which a
    sign-up anew (`db.restart_signup`) and a login with the right password (it sends the
    link again: `db.link_asked`) move to that moment while the account is not verified.
    A link is good for 24 hours, so no account goes while a live link is in the inbox. A
    verified account's `created_at` never moves: the day it registered.
  - **Nobody is told**: the address was never proven. The old link says what a dead one
    says (`db.VERIFY_LINK_BAD`), and the address signs up as any new one.
  - **Locks**: the accounts' rows, `FOR UPDATE SKIP LOCKED`, before anything is read of
    them: a confirmation, a sign-up anew or a link asked at that moment holds the same
    row, so its account is not waited for and is left to the next pass. What names an
    account is read after its row is held, and whoever writes a row that names a member
    takes his row first (`db.delete_account`'s order), so such a write is either seen
    and keeps the account, or waits and finds no one.
  - At most `db.UNVERIFIED_BATCH` (500) a pass, the oldest first. The log:
    `[signup] 2 account(s) not confirmed in 7 days deleted: ids [..]`, ids alone; a
    failure by its kind alone, and the loop goes on. Korisnici's hint says the rule to
    an admin and the owner (`docs/staff.md`). `tests/test_korisnici.py` holds it.
  - **Not built, in the plan** (the owner: "lets keep the turnstile in the plan"):
    Cloudflare's human check on the sign-up forms, `roadmap/2026-12-11-turnstile.md`.
- Emailed links are built from `PUBLIC_BASE_URL`, never from the request. `_safe_next`
  keeps every `next` on this site.
- Guests log in through a modal (`#authDlg`, opened by `data-auth` links); `/login` and
  `/signup` are the no-JS fallback, and where a wrong password comes back to. The texts
  of both are the same slots (`auth.*`), the login's fields one partial
  (`_login_fields.html`) and their look the same: the logo, the title and a line,
  centred, and, while sign-up is closed, whom to ask for an account.
- A link's `data-next` is where that login leads (else the page it is on), its `data-for`
  what the window says he goes on to ("Nastavljaš na: Reformer"). A plan's button comes
  back to `/?plan=<plan>`, which opens its window once and drops out of the address.
- **Never put `position` on a class a `<dialog>` wears**: it replaces the `fixed` of an
  open modal, so the window opens at the document's top and drags a scrolled page up
  with it (30.11.2026, found by a test that scrolls first).
- A password reset and a logout also switch off push notifications (`docs/booking.md`,
  Reminders).
- **A logout lands on the login window** (5.12.2026, the owner: "when I press "odjava" I
  would like the app to land on the same page as when I press "prijava" … they might not
  notice they logged out otherwise"): `/?prijava=1`, the front page with the window open
  (base.html's script), the word then gone from the address.
- **The email of a login or a sign-up is `autocomplete="username"`** (5.12.2026: as
  `email` Chrome offered saved addresses there and the saved logins only on the
  password). The forgotten password's page keeps `email`.
- The login's osvrt prompt (`#fbPrompt`) and what it owes: `docs/gym-training.md`,
  rule 8.

## Logging in with Google (7.12.2026)

The owner: "I would implement google prijava now as well, yes". The Google Cloud
project and its OAuth client are his: `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in
the box's env file (never printed, never logged), and the one redirect address
registered for the client at Google is `PUBLIC_BASE_URL` + `/prijava/google/povratak`
(DEPLOY.md). **Dormant unless both are set** (`config.google_login`), as Stripe is: no
button anywhere, and its routes answer 404.

- **The button**, "Nastavi s Googleom" under the word "ili" (`_google_button.html`, its
  words slots `auth.google.*`): under the login's form on `/login` (to its `next`) and
  in the login window (under both tabs; to the window's `next`, which a plan's button
  sets), and on `/signup` while a sign-up may be made. Google's own button as its
  branding guidelines give it (the skill's components.md, `.g-btn`).
- **The flow**, OpenID Connect's authorization code, server side; `google.py` is the
  only file that talks to Google (its two hosts, `google.HOSTS`; httpx, no SDK, no JWT
  library). `GET /prijava/google` keeps a state and a nonce (`secrets.token_urlsafe`)
  in the session with `next` (`_safe_next`, the login's rule) for 10 minutes, and sends
  the browser to Google (`scope=openid email profile`, `prompt=select_account`); at
  most 60 starts from one address in 15 minutes (`auth.GOOGLE_STARTS_ADDR`). Google
  sends it back to `/prijava/google/povratak`, where the session's sign-in is taken out
  at once (used once), its state compared in constant time, the code traded at the
  token endpoint (`google.exchange`) and the id_token's claims checked
  (`google.claims`: the issuer Google's, the audience our client, not expired, our
  nonce, a subject, an address Google has verified). The token's signature is not
  verified: it comes from Google's token endpoint over TLS, as the answer to a request
  our client secret authenticated, which Google's documentation accepts for this flow.
  **Every failure is one sentence on `/login`** ("Prijava Googleom nije uspjela.
  Pokušaj ponovno.", `auth.google.failed`), nobody signed in; the log says its kind
  (`[google] sign-in failed: ClaimsError`), never a value.
- **Whose account**, in this order (`db.google_account`, under the account's row lock):
  1. the account linked to Google's subject (`users.google_sub`, migration
     `d52f8e1ba3c4`), whatever address Google says now;
  2. else the account of the address, matched exactly as a login matches one (no Gmail
     dots or "+" folded), linked now. **One the app had not verified becomes verified
     and its password is cancelled** (NULL; every session of the old password ends with
     its marker): whoever set that password never proved the address was his, and a
     stranger who signed up a member's address before her would otherwise keep a way
     in. A verified account keeps its password. One already linked to another Google
     account: refused, the one sentence;
  3. else a new address: **`/signup`'s own rules** (`config.signup_mode`: closed, its
     page; invite, `ALLOWED_EMAILS` alone, its sentence; open), answered as `/signup`
     answers. Let in, no account yet: the Google identity waits in the session for 15
     minutes, and `/prijava/google/dovrsi` (the sign-up page's look) says "Prijavljuješ
     se Google računom <email>." and asks what the sign-up asks but the email and the
     password: the first and last name as Google gave them, "Spol", the sign-up's line
     on the legal pages; the server asks what `/signup` asks. Its post makes the account
     (`db.create_google_user`: verified, linked, no password), tells the owner as a
     confirmed sign-up does (no verification email), and signs him in where a confirmed
     sign-up lands (the profile's first step while his date of birth is missing). Two
     posts at once make one account: the second meets the unique rules and signs in to
     it.
- **Signing in** is exactly POST `/login`'s success (`app._sign_in`, one helper for
  both: the session, `next`, the known device's cookie), for members, staff and the
  owner alike: Google has verified the address, the same trust as a password reset by
  email. While staff act as a member it is what the login is: a new identity, the
  view as a member ending with the old one.
- **An account with no password** (made by Google, or cancelled by rule 2): POST
  `/login` refuses any password as a wrong one (no hint that the account is Google's);
  "Zaboravljena lozinka" sets one as for anyone; the profile's Račun card says so
  (`profil.account.google`). It goes with the account when staff delete it.
- The privacy notice says what Google tells us (`docs/copy.md`, the legal texts).
- **The callback's two kinds** (8.12.2026): `/prijava/google/povratak`, the one address
  registered at Google, also answers the consent of a member's Google Calendar
  (`docs/booking.md`, "His termini in his own calendar"), so the owner registers nothing
  new. **The session's flow says which, never the request**: `GET
  /profil/kalendar/google` keeps its `g_flow` with `kind` "kalendar", the member's id
  and where he started (`next`: the raspored or the profile), the sign-in's has no
  kind. The flow is taken out at once either way; a calendar's goes to
  `app._calendar_back` (its user still the session's, no staff acting, its own state
  check, the code traded, the scope and a refresh token asked; every answer a sentence
  where he started, on `/raspored` or on `/profil#kalendar`, nobody signed in, nothing
  linked to the account), every other
  answer is the sign-in's, unchanged. So a sign-in's answer never connects a calendar
  (though Google's grant may carry the calendar's scope from an earlier consent: the
  sign-in reads its id_token alone) and a calendar's never signs anyone in. An answer
  with no flow left (a replay) is the sign-in's failure, on `/login`.

## The top bar

- A floating dark-grey pill (`--bar-bg`, the designer's second round, 7.12.2026; her first
  round's dark blue until then), **one row at every
  width**: brand left, tabs middle, avatar right. None in the gym tablet's lock
  (17.12.2026, `docs/staff.md`): no way out of it but the PIN or a logout. A guest's is
  the small centred one (brand · Prijava · Cjenik · Kontakt; no Cjenik
  while `PUBLIC_PRICES=off`). A one-task page
  (the questionnaire for a member: `solo_page`) gets the brand alone.
- **A member's row**: Početna · Raspored · Karton · Dvoranski treninzi (while a gym plan
  runs: `show_gym`) · Online treninzi (while an online plan runs: `show_online`) · Moja
  članarina · Cjenik · Prehrana, so six to eight. A staff account's bars: `docs/staff.md`.
- **The folds are measured, not guessed.** Tabs tighten at ≤ 1200 px and fold into the ☰
  drawer at ≤ 900 px; seven fit from 901 px. Eight run tight (8 px a side, so the studio's
  name fit beside them until the designer's 19px text, 7.12.2026: since, "QMT" beside
  eight; measured in Chromium and WebKit) and would have 10 px to spare at
  901 px, less than the 24 the bar keeps for other browsers' letter widths, so they fold
  at 960 px (`.nav-8`; `tests/test_nav.py`: `EIGHT_FOLD`, which holds at the 19px text
  too). The wordmark shows
  in full only where the room allows (a container query on `.brand-slot`, 17rem, never a
  window breakpoint), else "QMT".
- **Menus** (`.menu`: the account menu, the admin bar's three; one script): a click opens
  one, another click, a press outside (a `pointerdown`: WebKit on a touch screen sends no
  click for a tap on a plain element) or Escape shuts it. **The drawer** shuts at ☰, at a
  link picked in it, at a press outside the top bar and at Escape; ☰'s `aria-expanded`
  follows every way (`qmtNav`).
- **The avatar's fill is its account's status** (green, amber, red, grey; a staff
  account's indigo in the admin view), the same in both themes because the bar is dark in
  both: what stands on the bar or the strip carries `data-theme="dark"`. Its menu: the
  name over the email, Profil, a staff account's view switch, the theme toggle, Odjava.

## Colour rules that are not in the skill

- The status tokens `--st-active`, `--st-grace`, `--st-lapsed`, `--st-none` and the
  admin's `--admin`, `--admin-soft`, `--admin-fill`, `--admin-ink` are defined in both
  themes, each AA on the three greys. A member's name is coloured in the admin's lists,
  Trenutne članarine, Korisnici, a roster, the acting record, the karton's and the tab's
  titles while staff see them, the strip, the account menu's head; never in an attribute,
  a crumb or a flash.
- Gold means a payment is due, the karton's flags, "Nisam bio/la", the trust note. The
  brand's red stays the brand's (actions, the current state); red = lapsed is the
  avatar's fill alone, the name says it in `--alert-ink` beside the designer's red dot
  (7.12.2026). Every way into a member's account wears the admin's tint.
- **Since 7.12.2026 the palette, the fonts and the text's size are the designer's**
  (her template's sections 1–3 are base.html's three token blocks; Barlow and Barlow
  Condensed by base.html's `<link>`; `--text-size` 19px, so every rem is a fifth larger
  than before). Red text on a dark ground is white. Her second round, the same day (the
  owner: "It is basically going back to previous color schemes"), made the light theme
  a white page with white cards, dialogs and menus (a 2px grey edge, dark text: the
  `--card-*` inner set is the page's own now, `--card-scheme` their color-scheme), the
  bar dark grey and the dark theme's greys neutral; her first round's cards were dark
  blue on a blue-grey page. The skill says how. A colour that cannot be a variable is a
  hex kept equal to its token: mailer.py's (the light theme's), sw.js's offline page
  (the dark theme's, the Carmine's button), the `theme-color` meta and the manifest
  (the bar's grey `#2b2b2b`, the dark ground `#161616`); tests/test_colours.py holds
  each.
- **Colour schemes are files** (7.12.2026, the owner: "Do we have a nice systematic way
  of storing color schemes?"): `scripts/dizajn/sheme/<key>.css`, the designer's template's
  sections 1–2 with every colour token of base.html's two blocks, in their order, under a
  header saying where the scheme comes from. `bijela` is the app as it is
  (`tests/test_sheme.py` holds it equal to base.html), `plava` her first round, `jucer` the
  colours before her on today's token names. A scheme is colours alone: the card's shape
  (`--card-radius`, `--card-edge-*`, `--card-ring`, `--card-soft`) and section 3 stay
  base.html's. A chosen one goes in value by value over the same tokens of base.html's
  two blocks, then the checks of a round of hers (the skill). `scripts/dizajn/izbor.py`
  builds the page the trainer compares them on (`data/dizajn/za-amira-boje/`, "Vlastite
  boje" derived by `izbor_boje.js`); the code in the line he sends back,
  `izbor.py --decode '<kod>'` prints as a scheme file.
- Never style with a raw hex that works in one theme.

## Pieces every page gets from base.html

- **The designer's layer** (`_dizajn.css`, 7.12.2026): her component rules in
  `<style id="dizajn">`, the last style of the `<head>`, after every page's own head
  block (as her preview applied them; in the head, so no page paints once without it).
  A style a page prints in its body comes after the layer: keep such a style clear of
  the layer's selectors. What it restyles and how a next round goes in: the
  `qmt-design` skill.
- **The confirm dialog**: a form with `data-confirm` (and `-title`, `-cta`) asks before
  it posts. Removing anything a user wrote asks first. No native `confirm()`.
- **One send per form**: a form that posts goes once from its page. The first submit
  marks it and dims its submit buttons (after the pressed button's name is in what is
  sent); a second submit, and a second `.submit()`, go nowhere. Undone when the page
  comes back from the browser's cache and after 10 s (an upload: two minutes). A form the
  server refused is sent again from the new page. `data-resend` opts a form out (none
  needs it). Without JavaScript nothing of it.
- **The install banner** (`#a2hs`): clients on phones, from their second visit, again a
  week after each dismissal (its ✕, "U redu", or the browser's prompt declined); iOS's
  steps for an iPhone and an iPad, a real button on Android. Never while staff act as a
  member. **It goes first on a phone** (7.12.2026, the owner: "I would use 2. and 3. from
  your suggested changes for an installation popup"; a member with no phone number had
  the phone reminder on every load, so the banner never came to him, and on an iPhone
  notifications work only in the app on the home screen): a load it is due on (a phone
  in a browser tab, not installed, not dismissed in the last week, the browser's second
  load or later, and not the profile, whose install card holds the same steps: `_a2hsDue`
  in base.html's script) shows no other card; on Android from
  the load's start, though the banner itself waits for the browser's prompt or 2.5 s. Its
  steps and its button are `_install.html`'s, which the profile's install card prints
  too (`docs/karton.md`, `/profil`); the browser's prompt is caught once, for both.
- **The phone reminder** (`#phoneCard`): a member with no phone number; its ✕ keeps it
  away a week; never on a one-task page, `/profil`, or the gym training's pages, nor on a
  load the install banner is due on.
- **The notifications reminder** (`#pushCard`, 5.12.2026, the owner: "ask them to turn on
  notifications every month"): the phone reminder's card for a member whose browser can
  have them and has them not; its "Uključi" switches them on there and then; its ✕, or
  the browser's question closed unanswered, keeps it away a month; the browser's refusal
  for good. Never while staff act as a member nor in a tab's view. One card a load: the
  install banner when it is due (since 7.12.2026), else the phone's, then this one.
  `docs/booking.md`, Reminders.
- **The rest bar** (`_rest_bar.html`, `window.qmtRest`): the player's and the gym
  training's. Since 15.12.2026 its tone is armed by every gesture on the page and its
  pause keeps the screen awake (`docs/gym-training.md`, "When the pause sounds").
- **The pickers and filters**: `qmtCombobox` (the library's picker), `qmtFold` (case and
  Croatian letters folded for every as-you-type filter), `qmtToggleForm`.
- **The date fields** (`qmtDatePicker`, 7.12.2026, the owner: "sync the design with the
  one on raspored and karton"): every `input[type=date]` of a page but a `data-native`
  one is the app's calendar, the Karton diary's look, opened under the field; the real
  input stays in the form, unseen, and is what is sent (its name, the ISO day,
  `required`, `min` / `max`). The profile's birth date is the browser's own
  (`data-native`: a month grid is the wrong tool for a birthday). How it behaves: the
  skill's components.md.
- **The acting marker** on every form and fetch while staff act as a member
  (`docs/staff.md`).
- **A termin's window and the gym tablet's lock** (17.12.2026, `docs/staff.md`,
  `docs/booking.md`): where the context has `tablet` (app's `_window`: the window's own
  page, or a member's training in the window's view) base.html draws `_tablet.html`'s
  head and names strip at the top of `main`, its dialogs and its script at the body's
  end, and marks the body `data-tw`; a member's page there gets no "Gledaš kao"
  strip (the head says whose it is), its marker as ever. In the lock (`locked`: the
  session's `lock`; the body `data-lock`) no top bar, no chat bubble, no phone or
  notifications card, no install banner, no "Uredi tekstove", and the app's icon number
  is left alone.
- **The browser's Back after the lock** (17.12.2026): a page Back or Forward brings
  back asks the server nothing when the back-forward cache restores it, or when the
  browser shows the copy its HTTP cache keeps (a logged-in page is `private, no-cache`,
  which a history navigation does not revalidate; Chromium, measured 17.12.2026, asks
  again for one whose session cookie changed since, by its `Vary: Cookie`, as the lock
  changes it, but no rule makes every browser do so), so the pages of before "Zaključaj
  za dvoranu" (the raspored, Članarine…) would come back whole. Every page says at its load
  whether it was drawn locked (`localStorage` `qmt-lock`, "1" or "0": the last page the
  server drew is the session's state, for the lock and the PIN each end on a page load),
  and a page brought back either way (`pageshow` with `persisted`; the navigation's type
  `back_forward`) whose state is not that one, and every page of a termin's window, is
  hidden and asked of the server again by its address (`location.replace`, a GET: a
  reload would post a POST's page again): the lock's guard then answers it (the name
  picker). The script is the body's first.

## Error pages (app.py "the error pages")

Every error a browser asks a page for is the Croatian page (`error.html`), never raw
JSON: a 403 or 404 a route raises; an unknown address or a missing static file (404); a
method a route does not take (405); a value that fails its type (422); a value the
database refuses, such as a text longer than its column (400); a crash (500, with a bare
page of its own when even `error.html` cannot be drawn; the traceback still reaches the
log). "Asks for a page" is `_wants_page`: a navigation, a form post, or an Accept that
names HTML. A fetch keeps JSON. The handlers are plain `def` (they read the database, and
Starlette runs a sync handler in its thread pool).

Routes that only read a form and then touch the database do that part in the thread pool
(`run_in_threadpool`), never on the event loop.

## Headers

Every response (`_SecurityHeaders`, the outermost middleware; `_secure`):
`X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`,
`X-Frame-Options: DENY`, `Content-Security-Policy: base-uri 'self'; object-src 'none';
frame-ancestors 'none'` (5.12.2026), in production `Strict-Transport-Security`; and a
logged-in account's pages say `Cache-Control: private, no-cache`. A response that set its
own keeps it. No `/docs`, `/redoc` nor `/openapi.json`.

**The request guard** (`_RequestGuard`, 5.12.2026, inside the headers): a POST (any
method that changes something) from another site is refused 403 before any route, by
`Sec-Fetch-Site`, else an `Origin` that is "null" or another host than the request's or
`PUBLIC_BASE_URL`'s (a request with neither passes: no browser sends a cross-site form
without them); a body is held to 2 MB, a route that takes a file to its room
(`UPLOAD_LIMITS`, every such route one of them: a test holds it), counted as it streams,
413. **The room depends on who sends the body** (6.12.2026, the second security review:
anyone could make the container's disk take 30 MB a karton upload and the videos' room,
as many at once as he liked): the size half is `_BodyGuard`, inside the session (it
reads it; the cross-site check stays outside, where its refusal makes no session). No
`user_id` in the session: 2 MB whatever the path. The karton's and the copy image's
room: an account that may upload (staff, acting as a member or not; a member who has
had a plan, `db.may_upload`, since the same day's second batch). The videos' room: a
staff session alone (`_is_staff` of the session's own account, read in the thread pool).

## The PWA

A manifest, icons and a root-scoped service worker (`static/sw.js`, served at `/sw.js`).
The worker never caches HTML or `/media`; it caches `/static/` cache-first, good answers
only. **Bump its `VERSION` when a cached asset changes** (`v7`, 15.12.2026: the
manifest's portrait lock gone; `v6`, 7.12.2026: the manifest's colours and the offline
page's, the designer's second round; `v5` the same day, her first).

**The app turns with the phone** (15.12.2026, the owner: "The app should have a vertical
and a horizontal mode on phones, tablets etc"): the manifest names no orientation. It said
"portrait" until then, which the app installed on an Android phone obeys (an iPhone's
Home Screen app does not read it). The worker serves the manifest from its cache, so the
new file reaches a phone once the worker's new version is in (`v7`); an app already
installed on Android takes it only when Chrome next compares the installed app's
manifest with the site's, which it does at the app's launch, at most once a day, and
then rebuilds the installed app (no step of the member's; until then it stays upright).

Since `v4` (30.11.2026) it also shows the members' notifications (`docs/booking.md`,
Reminders). **Every message shows one**, one it cannot read too: a browser takes the
permission from an app that gets a message and shows nothing. A tap opens a path of this
site alone, in a window already on that page or a new one, and never leads away a window
on another page: a training may be half written there.

**The number on the app's icon** (10.12.2026, the owner: "can we have a notification on
the app when downloaded to show the number of notifications which were not read. The
number of messages that are unread for now"): the account's unread chat messages
(`docs/chat.md`). What each device shows, and why:
- **An iPhone or an iPad** (iOS 16.4 or newer, the app on the Home Screen, notifications
  allowed): the number `navigator.setAppBadge` gives, from two places: every page as it
  loads (`_ctx`'s `app_badge`, base.html's `qmtBadge`), and `sw.js` when a chat
  message's notification arrives with the app closed (its `badge`). Safari in a tab has
  no icon to number.
- **Android**: no web app may set a number there; the phone draws its own from the app's
  notifications still waiting in the notification bar (the owner saw "1" on his). So
  each message is a notification of its own (a tag of its own: one would replace the
  other and the count stay 1), and reading closes them (`qmtCloseNotes`), which lowers
  it.
- **An installed desktop app** (Chrome, Edge): `setAppBadge` as on an iPhone.
- Elsewhere the calls are missing or refused: nothing happens (feature-detected, every
  promise's refusal caught). A guest's page clears it; while staff act as a member
  nothing is set. The worker file changed for this, no cached asset: `VERSION` stays.

## Every screen works on every device

- Phones are the primary device. Verify at 390 px and 360 px before calling UI work done;
  `document.documentElement.scrollWidth - clientWidth` must be 0.
- **A Stop hook enforces the measurable half**: when templates or static files differ
  from the last stamped state, `.claude/hooks/ui-audit-gate.sh` runs the audit's phone
  pass (`audit.py --phone`: 390 and 360 px, touch, guest / member / owner) and blocks the
  stop with its findings. It needs the dev server on 8100 and a fresh seed (the demo data
  is dated relative to the day it was loaded). It measures overflow, contrast, tap size,
  alt text, labels, heading order and a word cut in two; it does not look: one screenshot
  at 390 px is still required.
- **Phones on their side and tablets** (15.12.2026, with the manifest's portrait lock
  gone): `audit.py --landscape` walks the same pages at 844 × 390 and 740 × 360 (phones
  held sideways) and 1024 × 768 and 768 × 1024 (a tablet both ways), each a touch
  device, dark, every check but contrast (a turned screen changes no colour; its findings
  carry the text's size, so the baseline's accepted ones came back at the new sizes). It
  never stamps (the Stop hook's stamp is the phone pass's) and records no baseline. What
  is fixed or sticky fits a 360 px tall window and scrolls inside itself past it, in
  `dvh` (the window as the toolbars leave it): the ☰ drawer and the bar's menus (the room
  under the pill, `calc(100dvh - 96px)`, the "Gledaš kao" strip's height less while it
  shows: `--kao-lift`), every modal (`.fb-modal`, the browser's own limit in dvh; a
  page's own limit wins), the chat window (on a window under 500 px tall it gives back
  the 88 px it keeps over the bubble), the install and phone cards; the rest bar and the
  docks are short. `viewport-fit=cover` is set nowhere, so the browser keeps a turned
  phone's notch out of the page itself and `env(safe-area-inset-left/right)` is 0:
  nothing to add while that holds. Portrait is as it was (the phone pass, the same pages'
  screenshots).
- **Safari's engine**: `PYTHONPATH=tests pytest -q -p qmt_webkit tests/<file>.py` runs a
  UI test file in Playwright's WebKit. Its known artefacts: a test that builds
  `new Touch(...)`, Tab onto links, contrast measures that read the background as
  transparent.
- The pages use `color-mix()`, `:has()`, container queries and `<dialog>`: full on
  iOS 16.2 and later.

## Code and tests

`base.html` (styles, the bar, every shared script; since 17.12.2026 `_tablet.html`'s
window where `tablet` is, and the lock's Back rule), `_dizajn.css` (the designer's
layer), `error.html`, `login.html`,
`signup.html`, `forgot.html`, `reset.html`, `verify_sent.html`, `verify.html`, `static/sw.js`,
`static/manifest.webmanifest`, `_install.html` (the install banner's steps, the profile's
too), `_google_button.html` and `google_dovrsi.html` (logging in with Google). `auth.py`,
`mailer.py`, `google.py`, app.py's "auth", "logging in with Google", "the error
pages", `_SecurityHeaders`, `_ctx`. Tests: `tests/test_auth_email.py`, `test_nav.py`
(since 15.12.2026 also the manifest's missing orientation and a menu on a phone held
sideways), `test_one_send.py`, `test_headers.py`, `test_status.py`, `test_google.py`;
the banner's order and the phone reminder `test_kao.py`, the notifications reminder
`test_push.py`; the callback's calendar kind `test_gcal.py`; the audit's landscape pass
`test_scripts.py`.
