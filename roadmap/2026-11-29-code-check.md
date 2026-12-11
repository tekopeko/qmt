# Code check before the gym members' release — 28–29.11.2026

The owner, 28.11.2026: "We are planning to release this app in 2 weeks for the gym members.
Not for online yet but the gym members will be a trial run. Can you run a code check and
potential code simplifications in the whole repository."

This is the report. STATUS.md says what of it has been fixed and when.

## Where it stands (6.12.2026, night: ready for sign-up to open)

The second security review ran on the evening of 6.12.2026 (STATUS, "the second security
review and its fixes"): its fixes are live (`65cd400`, `c030bff`), QMT has its own Resend
key, the box was restarted onto its new kernel, the domain's SPF and DMARC are strict,
and a Cloudflare rate-limiting rule covers the login, the sign-up and the reset. What is
left is the owner's word for `SIGNUP_MODE=open`. Of the list below, done since: the
Cloudflare rate rule; karton uploads only for members who have had a plan. The Resend
account is on its free plan (100 emails a day, about 50 sign-ups): the owner upgrades if
more come.

## Where it stood (6.12.2026, before the second review)

The security review of 5.12.2026 (STATUS, "the security review's fixes") closed in the
app C4 (the origin check on POSTs), the throttles on verification emails and sign-ups,
the lockout, the body caps and the enumeration; and on the server A7's firewall and
Caddy's body limit (`../webhost` `ec407f2`: 80/443 from Cloudflare alone, QMT's
requests to 100 MB). The legal texts (A9's half) are on the site since 6.12.2026, in
Amir's style, a lawyer still to read them. The owner's decisions of 6.12.2026:

- **A1, sign-up**: opens to everyone once QMT has its own Resend key, most likely the
  morning of 7.12.2026 (`SIGNUP_MODE=open` on the box, the owner's word first).
- **QMT's own Resend key**: the owner makes it (sending only, qmtraining.eu) and puts it
  in `../webhost/env/qmt.env` himself; then a deploy. Until then QMT shares
  mojimakrosi's key.
- **A2, the demo accounts**: stay for now ("Dont delete them, leave them for now").
- **A3, deleting an account**: not now ("Dont build it yet"); a request by email is
  done by hand meanwhile (the privacy notice says so).
- **Later, in the plan** ("These are all good suggestion, lets postpone them for later"):
  a Cloudflare rate-limit rule on POST /login, /signup and /forgot (and Turnstile: kept
  in the plan on 11.12.2026, `roadmap/2026-12-11-turnstile.md`);
  two-step login for the staff accounts; refusing common passwords; karton uploads only
  for members with a plan (or a storage quota an account); also from the review: the
  container as a non-root user, unverified accounts cleaned up after some days (done
  11.12.2026: 7 days, `docs/shell.md`), the
  `?error=` / `?ok=` texts from the session instead of the address (C7), a retention
  rule for the pre-deploy dumps in `/opt/backups` (the privacy notice says such copies
  are kept longer only to recover data), hosting the fonts ourselves (A9).

## Where it stood (29.11.2026, evening)

Everything marked **batch 1**, **batch 2** or **Build 3 / Build 4** below is done on the
dev copy and committed; nothing is deployed. The tables keep their original wording.

| Commit | What |
|---|---|
| `a09e10b` | batch 1: the questionnaire on an iPhone, one send per form, the error pages, the timetable's prune and pause, the held termin, the Stanica's shape, the tick in flight, the image cap, the mail failures, the small ones; the Kružni set's short captions; the audit's "word broken across lines" |
| `5186303` | batch 2: the login's throttle, a reset ends other sessions, the headers, the reminders' hours, the prefetch, the upserts, the exercise deletion and prepared stations, the 400 page, the routes off the event loop, the pool, the lock file and the image's layers, the dead scripts and functions, the seed's guard, the tests deaf to live keys, WebKit as a test flag |
| `0ee05be` | build 3 (D1, D2): "Poništi zadnju uplatu", the confirm before an uplata, Trenutne članarine on a phone, its search, one statement for the trust counts, the corrected sentences |
| this commit | build 4 (simplification 1): CLAUDE.md is 175 lines; each area's rules are in `docs/` |
| `../webhost` `7313831` | A5: the build cache cleared (75 % → 30 %) and kept to 2 GB by `deploy.sh` |

The whole suite: 821 tests. The design audit, every width and both themes: 0 new findings.

**Still open, all the owner's**: A1 (the sign-up mode), A2 (the demo accounts), A3 (a way
to delete an account), A4 (production's keys in the laptop's `.env`), A6 (DMARC), A7 (the
server's firewall, Caddy's body limit, a Cloudflare rate limit), A8's second half (the
laptop's environment on production's versions), A9 (privacy), A10 (the Stop hook), C4
(the origin check on POSTs), D4 (a prepared training when its booking is cancelled), D5,
D6, section E's remaining items, simplifications 2–7. **And the deploy itself**: it will
run one migration (three nullable columns on `payments`) and build the image from
`requirements.lock` for the first time (a failed build leaves the running version as it
is).

## Verdict

The foundations are sound. Six reviewers read the whole repository and none found a way for
a member to see or change another member's data, to overbook a termin, to book past a
membership's rules, or to reach a staff page. Time zones, daylight-saving days, the
membership dates and the locks under concurrent bookings hold.

The app is not ready for members as it stands, for reasons that are each small:

1. The questionnaire cannot be filled on an iPhone (section 2, B1).
2. A double tap sends any form twice; on "Evidentiraj uplatu" that is two payments and two
   months, and a payment cannot be undone (B2, D1).
3. The login accepts unlimited password guesses, and the trainer's login email is the
   contact address on the public front page (C1).
4. Production holds five demo accounts with a documented password, 55 bookings in real
   termini and 14 of the 15 payment records (A2).
5. Sign-up is closed on production (A1).
6. An unknown address shows raw English JSON instead of the Croatian error page (B3).

## 1. How it was checked

- **Six area reviews**, each reading its code whole: security and login; booking,
  memberships and reminders; karton and gym trainings; the page shell, the texts and the
  two views; the online side; migrations, scripts, container and tests. A first pass over
  the newest code (the gym training's counting, the status colours) gave nine more
  findings. Every finding below was then checked by Fable in the code, on the dev server
  or on production (read-only). Findings that did not hold are not here.
- **The browser tests in Safari's engine**, for the first time (Playwright's WebKit,
  installed with the owner's OK): 478 passed, 10 failed. Two of the failures are real bugs
  (B1 and B6); the others come from the test code (a synthetic swipe WebKit refuses,
  Safari's rule that Tab skips links, a contrast measure that misreads the background).
  The design audit's phone pass in WebKit: no page and no element overflows at 390 and
  360 px.
- **Mechanical scans** for unused functions, templates, static files and settings.
- **Production, read-only**: settings (names and non-secret values only), response
  headers, disk, backups, the last three days of logs, library versions, the mail domain's
  DNS records, and counts of the data old code paths still serve.

**Not checked**: a real iPhone (WebKit on a Mac with touch emulated is the nearest thing
here); iOS 15 and older (the pages use iOS 16.2+ features for tints and borders only, so
an iPhone 7 should lose decoration, not function: untested); Cloudflare's own settings;
behaviour under load.

## 2. What was found

Severity: **must** = fix before members arrive; **should** = a real bug with a narrow
trigger or a workaround; **minor**. Status: **batch 1** / **batch 2** = being fixed on the
dev copy (see STATUS.md); **yours** = needs the owner's decision or hands; **later**.

### A. Production set-up (the owner's decisions and hands)

| # | Finding | Severity | Status |
|---|---|---|---|
| A1 | **Sign-up is closed on production** (`SIGNUP_MODE` unset; four emails on the allowlist). `invite` needs every member's email typed into `ALLOWED_EMAILS` (an exact match: a Gmail dot or plus variant is another address) and a restart for each change. `open` lets anyone with a working email register; an account can book nothing until Amir records a membership, but it can upload to its karton (a photo a month, ten documents of 15 MB). | must | yours |
| A2 | **Five demo accounts on production** (`*.demo@example.com`, verified, password in CLAUDE.md): 55 bookings in real termini, 14 of the 15 payment records (so /statistika shows invented income), 5 of the 12 gym trainings, and one membership that still carries a Stripe test subscription. They will sit in Amir's lists among real members. | must | yours |
| A3 | **No account can be deleted**, by anyone: no function exists. A member who leaves, or who asks for his data to be erased, cannot be removed, and his health documents and photos stay in storage. Deleting the row by hand would leave the payment records (their user set to nobody) and the stored files. | should | yours |
| A4 | **The laptop's `.env` holds production's storage keys and the live email key.** The dev server therefore uploads to, and deletes from, the production bucket (`qmt-media`); a plain `pytest` posts to the email service at every sign-up test. Batch 2 makes the tests ignore the keys whatever `.env` says; the file itself is the owner's. | should | yours + batch 2 |
| A5 | **The server's disk is 75 % full**, 8.3 GB of 17 GB is Docker's build cache, and each deploy adds about 200 MB (yesterday's six deploys: 68 % → 75 %). A full disk stops Postgres for QMT and mojimakrosi alike. `docker builder prune -f` frees it; `deploy.sh` should run it after a successful deploy. | should | **done 29.11.** (the owner: "yes"): cleared, 75 % → 30 %; `../webhost/deploy.sh` keeps the cache to 2 GB after every deploy |
| A6 | **No DMARC record** for mojimakrosi.com (SPF and DKIM are in place). Gmail is likelier to put the verification emails in spam without one. One TXT record in Cloudflare: `_dmarc` = `v=DMARC1; p=none; rua=mailto:<an inbox>`. | should | yours |
| A7 | **The server answers anyone who knows its address**, not only Cloudflare (the firewall opens 443 to the world), and Caddy has no request-size limit: Cloudflare's 100 MB cap and any rate limit there can be bypassed, and a guest can stream gigabytes into the container's disk (uploads are read whole before a route checks who is asking). Fixes in `../webhost`: 443 only from Cloudflare's ranges, `request_body max_size 100MB` in Caddy, and a Cloudflare rate-limit rule on `POST /login` and `POST /forgot`. | should | yours |
| A8 | **Production runs library versions the tests have never run on.** `pyproject.toml` names floors and every deploy installs the newest: production has fastapi 0.165 / starlette 1.10 / SQLAlchemy 2.1.9 / Pillow 13.0 on Python 3.12; the laptop tests on 0.141 / 1.6 / 2.0.52 / 12.3 on Python 3.10. Batch 2 pins the image to exactly what runs today. Testing on the same versions needs the laptop's environment rebuilt (about 40 packages from PyPI; Python 3.11 is the nearest installed). | should | batch 2 + yours |
| A9 | **Privacy, for the owner and a lawyer**: every page loads its fonts from Google (each view sends the visitor's IP to Google; a German court found that unlawful without consent; the fix is to serve the two font families from the site, which needs the font files downloaded); limitations, health documents and photos are stored with no consent record (only the questionnaire asks for one); the texts for "Spol" and medical documents are still owed. | should | yours |
| A10 | **The Stop hook that runs the phone audit** starts a browser while a test suite runs (the owner's rule says not to), and a training left open in the dev app for two hours makes it fail every session until reseeded. It is a hook that gates the assistant's own work, so it is the owner's to change. | minor | yours |

### B. Bugs members or the trainer will meet

| # | Finding | Severity | Status |
|---|---|---|---|
| B1 | **The questionnaire cannot be filled on an iPhone.** A choice or a scale goes on only when the click on its radio button reports `detail > 0`; in Safari's engine the click a label hands to its input reports 0. Measured: a tapped answer is marked and the step never moves, and a choice step has no "Dalje". Every iPhone browser is Safari's engine. (`upitnik.html`) | must | batch 1 |
| B2 | **A double tap sends any form twice.** Verified: "Evidentiraj uplatu" records two payments and two months; "Dodaj u raspored" makes two identical weekly slots; staff's "Dodaj trening" for a member makes two trainings that both count in his paket; "Rezerviraj" on a last place shows "Termin je popunjen." although the booking went in. One guard in the page shell for every form. | must | batch 1 |
| B3 | **Unknown addresses, wrong methods and bad ids show raw English JSON** (`{"detail":"Not Found"}`), and a crash shows "Internal Server Error": the Croatian error page was registered for the wrong exception class and only answers errors the app raises itself. | must | batch 1 |
| B4 | **Editing a weekly slot brings back termini the trainer cancelled.** The edit removes the slot's future unbooked termini so they are rebuilt, the cancelled ones too, and they come back live and bookable. (`db._prune_future_unbooked`) | should | batch 1 |
| B5 | **"Pauziraj" half-pauses a slot**: weeks someone already opened keep the termin, bookable; weeks nobody opened get none. | should | batch 1 |
| B6 | **In Safari's engine on a touch screen, a tap on a text in edit mode opens nothing**, and the account menu does not close on a tap outside it. One cause: a tap on a plain element sends no click to the page-wide listener. Staff's editor on an iPhone or iPad; the menu for everyone. | should | batch 1 |
| B7 | **A termin the member already holds answers "popunjen" or "paket"** on a second request, because "already booked" is asked last. | should | batch 1 |
| B8 | **Editing a started Stanica can rewrite the sets already saved**: adding or removing "Vrijeme (s)" changes the set table's columns, and the next tick saves the earlier rows in the new shape: "10 × 20 kg" becomes "10 × 0 s", its kilograms gone. | should | batch 1 |
| B9 | **A tick still on its way is lost when the member taps on** ("Nastavi trening", an overview row): the save is queued and the page leaves before it is sent. | should | batch 1 |
| B10 | **A small image can decode to hundreds of megabytes**: a 13 000 × 13 000 one-colour PNG is a few hundred KB, passes the 15 MB cap and is decoded whole; the container has 512 MB. Any member can stop the app for everyone, repeatedly. | should | batch 1 |
| B11 | **The email service being slow or down is a crash** on sign-up, on "forgot password" and on an unverified login (the prepared sentence "Slanje emaila nije uspjelo" is never reached), and a reminder that failed that way is lost for good. | should | batch 1 |
| B12 | **Deleting an exercise from the library kills the stations members were given with it**: the station shows only "Odrađeno: —" and "Ukloni stanicu", so a training Amir prepared can only be thrown away, and the delete's confirm does not mention it. | should | batch 2 |
| B13 | Small ones, each a line or a few: `/raspored?week=0001-01-01` and `?paket=²` crash; a member with only prehrana or online never gets the booking gate's line; "Registriran" on Korisnici shows the UTC date; `/profil` crashes on a name over 120 or a phone over 40 characters; a programme's title over 160 characters crashes; the reminder email prints a termin's title unescaped; the service worker keeps a failed static file for ever; the installed app's shortcut "Treninzi" leads gym members to the online gate; an iPad gets the Android install steps; the ☰ drawer closes only from its own button. | minor | batch 1 / 2 |
| B14 | **A template edit can delete a booking made at that very moment** (the edit's delete does not see the booking a member is committing). A narrow window; fixed with B4. | minor | batch 1 |
| B15 | **Labels cut in the middle of a word on a phone** (the owner's screenshot, 29.11: "PONAVLJAN / JA", "OPTEREĆEN / JE (KG)" in a Kružni set's setup). Measured at 320, 360, 366 and 390 px: three fields share a row, each label has 69–92 px, and an eleven-letter word in the label's style needs about 100. The design audit never saw it: it measured overflow, contrast and tap size, not a broken word. The three fields get the short captions the Krug's own inputs carry (PON. · KG · SEK.), and the audit gets a check for a word broken across lines, on every page. | should | batch 1 |

### C. Security

| # | Finding | Severity | Status |
|---|---|---|---|
| C1 | **`/login` has no limit on password guesses** and `/forgot` sends an email at every request. The trainer's account opens every member's questionnaire, limitations, health documents and photos, and its email is public. The minimum password is eight characters. | must | batch 2 |
| C2 | **A password reset leaves every other session valid**: the session holds only the account's id and is renewed for 14 days at every request, so a lost phone stays logged in. | should | batch 2 |
| C3 | **No security headers** (HSTS, nosniff, framing, referrer policy), and members' pages do not say they are private to a cache. | minor | batch 2 |
| C4 | **Cross-site request protection is the cookie's `SameSite=Lax` alone.** That stops other sites, but QMT is `qmt.mojimakrosi.com`, and to a browser every `*.mojimakrosi.com` page is the same site: a script on any of them could post as a logged-in user (grant itself the trainer role while the owner is logged in, record a payment, rewrite the front page). A 15-line check of the request's origin on every POST closes it. Held back because a mistake there blocks every form for someone. | should | yours |
| C5 | A tab's view of a member is ended by a browser's own page preloading (Chrome's and Safari's address bar), so staff's next save in it is refused. | minor | batch 2 |
| C6 | An open redirect in a tab's view (`//evil.com/…` asked while in it lands on the other site). | minor | batch 1 |
| C7 | Any text can be shown in the site's own alert through a link (`?error=…`): escaped, so no script runs, but it reads as the app's message. Account existence can be told from the login's timing (fixed with C1). | minor | later |

### D. Decisions about how the app should behave

| # | Finding | Recommendation |
|---|---|---|
| D1 | **A wrong uplata cannot be corrected.** The only tool is "Ukloni", which deletes the membership (its dates are lost; the payment record stays for ever). A paket or a tier can only be changed by recording another payment, which adds a month. Amir will mis-tap. | "Poništi zadnju uplatu" (the dates before it restored, the record marked void), a confirm step that names the member, the plan and the dates, and a way to change paket or tier without a payment. **The owner, 29.11.: "fix the 'evidentiraj uplatu' problem"; the undo is staff's alone. Build 3** (the undo, the confirm, the phone layout, a search; not the paket change). |
| D2 | **Trenutne članarine on a phone**: the plan table is wider than its card, so "Evidentiraj uplatu" and "Ukloni" are off-screen to the right; every member is on one page with no search; the page makes three queries for every lapsed plan. | A phone layout for the plan rows, the Kartoni search and chips, one grouped query. Best built together with D1. |
| D3 | **Reminders go out at night.** The pass runs every six hours counted from the last deploy; the first pass after midnight already sends "Sutra imaš trening" for the next day. Yesterday's last deploy puts it at 00:22. | An hourly pass; termin reminders from 17:00 the day before, membership reminders from 09:00, nothing between 21:00 and 08:00. **The owner, 29.11.: "yes". Batch 2.** (They are emails; the app has no push notifications.) |
| D4 | **A training Amir prepared for a later termin is deleted, silently, when the member cancels that booking.** The rule is from 26.11, a day before preparing ahead existed. | The cancel dialog says a prepared training goes with it; or the training is kept, let go of its termin. |
| D5 | **A due date on the 31st becomes the 28th after February and stays there**, and paying early at a month's end moves the cycle's bounds by a day (a booking on the 30th can land in the next month's paket). | Keep the day of the month the membership began on. Rare; can wait. |
| D6 | From the first pass (the newest code): the paket's refusal tells a member to "cancel a termin" though trainings Amir added may fill his cycle; /clanarine's "N termina na povjerenje" counts those trainings as termini; staff's form shows today's cycle count though the day chosen may be in the next cycle; a counted training may be dated before the membership began; a termin with a blank title makes its let-go training look like one made outside a termin (production has none). | Wording and small rules; none urgent. |

### E. Scale and speed (fine at a few hundred members; grows with history)

- Every page a member loads is 120–175 KB of HTML (35–50 KB compressed), and **more than
  half of it is code comments** in the shared page shell (measured: /raspored 43 KB → 20 KB
  without them). Stripping them when the template loads is about 20 lines.
- /raspored runs one INSERT per weekly slot on every view of a bookable week (about 45 on
  production's timetable); one statement would do.
- A member's membership rows are read four or five times per page (batch 2 makes it once);
  the karton reads his whole set history twice (batch 2: once) and lists every diary row
  with no limit; /dvoranski reads every training he ever had.
- Nine routes (the gym tick among them) do their database work on the one event loop, so
  a wait on a lock or a connection stalls every other request (batch 2).
- The database connection pool is the default (15 connections, no check that a pooled
  connection is alive: the first requests after Postgres restarts fail) (batch 2).
- Two foreign keys have no index (`gym_trainings.session_id`, `workout_logs.program_id`).
- The migrations and the models disagree in harmless places (four `created_at` columns
  nullable on production, some constraint names), and no test builds the schema from the
  migrations: a real difference would pass the suite and appear only on production.

## 3. Simplifications

**Applied in batch 2** (each checked: nothing uses what goes): the three dead scripts
(`backup_db.py`, `seed_prod_demo.py`, `migrate_media_to_r2.py`: 384 lines that only work
against Railway), the stale Railway instructions in `Dockerfile`, `start.sh`,
`.env.example`, DEPLOY.md (whose opening still says the box is "drafted, not live") and
four comments, five dead functions, the leftovers of the member search in the page shell's
picker, small duplicates, the dev RESET's guard (it only refused Railway: pointed at
production through a tunnel it would have wiped everything), the tests made deaf to the
laptop's live keys, and the browser tests runnable in Safari's engine with one flag.

**Proposed, not done** (the owner's call; in order of what they give):

1. **CLAUDE.md is 1 565 lines** and every session and every helper agent reads it whole
   (about 100 000 tokens each time). Most rows carry their history ("until 27.11 …, since
   28.11 …"). Cutting it to the rules as they are now, with the history left to STATUS.md
   and git, is the single biggest saving in cost and time for all later work. **The owner,
   29.11.: "I agree lets simplify CLAUDE.md". Build 4**: CLAUDE.md at most 250 lines, each
   area's rules in a file of its own under `docs/`, read when that area is touched.
2. **The test suite** (31 800 lines for 17 200 lines of code; 15 minutes): the same helpers
   are copied into up to 18 files (about 650 lines that would be about 100 in one place);
   the browser is started in 47 places; every test drops and rebuilds all 33 tables, where
   emptying them would do (minutes per run); 193 waits for "network idle" at half a second
   each.
3. **The page shell's comments** (section E): half of every page's weight.
4. **The dvoranski programmes' empty-slot machinery**: about 300–350 lines and nine tests
   that nothing can reach any more except through the one dvoranski programme on
   production (Amir's, of 27.11, with no slot in it). Needs that programme deleted and a
   migration; after the release.
5. **Old code kept for data that barely exists**: the first questionnaire's reader
   (production holds one such response), the redirects for addresses that lived two days
   in November, the switch and photo slot types no text uses.
6. **`app.py` is 6 421 lines with 152 routes, `db.py` 4 823, the page shell 2 736 with its
   styles and scripts inline.** Splitting them by area, and serving the shell's styles and
   scripts as cached files, is mechanical and worth doing, after the release.
7. **41 MB of another company's app screenshots** (`data/design-reference`) are tracked in
   git.

## 4. Read and found sound

- **Access**: all 152 routes were listed with who may call each and how it is enforced.
  Every staff route asks for staff, every owner route for the owner; every route that
  takes an id matches the row to the caller (bookings, karton rows, weights, documents,
  photos, gym trainings and their blocks, programme days). Media files go only to their
  owner and to staff.
- **Passwords and tokens**: bcrypt at cost 12, constant-time checks; verification and
  reset links signed, expiring, the reset link single-use; emailed links built from the
  configured address, never from the request. No secret in the repository, in a log line
  or on an error page.
- **Booking**: the session row is locked and recounted, so the last place is sold once;
  the series, the paket's count and the gym training's count take their locks in one order
  (no deadlock found); a crafted request cannot book without a plan, past dospijeće, past
  the window, or a closed or cancelled termin; cancelling follows one deadline.
- **Time**: no naive clock anywhere; a 07:00 slot stays at 07:00 across both
  daylight-saving changes; week, cycle and window bounds are computed in Zagreb's time.
- **Membership dates**: the fixed month, the grace week and a fresh start after a month
  unpaid behave as documented; the status colours agree with the chip on Moja članarina.
- **Reminders**: each is claimed before it is sent, so two processes or a restart loop
  cannot send one twice.
- **The gym training**: every write is the member's own row, asked under the training's
  lock and its window; the caps hold under races; the window's edges are right at midnight
  and on daylight-saving days.
- **Uploads**: stored names are the server's; images are re-encoded (no EXIF, no script
  can ride in); PDFs and clips are checked by their first bytes.
- **Scripting in pages**: every text prints escaped; no stored text can run as script.
- **Card payments** (dormant): with no keys every route is safely off, and the webhook
  cannot be forged with an empty secret.
- **Backups**: nightly at 03:17 UTC, a copy off the server, sixteen nights kept; restoring
  was rehearsed earlier.
- **Production's logs**: no error in the last three days.
