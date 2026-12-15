# Deploy: Scaleway + qmtraining.eu

**Live since 24.10.2026; on `qmtraining.eu` since 5.12.2026** (Amir's domain;
`qmt.mojimakrosi.com` redirects there, path and query kept). Production runs on the Scaleway box below: the
cutover in [`../webhost/README.md`](../webhost/README.md) ("Cutover from
Railway") restored Railway's final dumps there and switched the DNS; Railway
is retired (the last section here says what it was).

## 1. Where it runs

One Scaleway instance (`webhost`: DEV1-S, Ubuntu 24.04, fr-par-1) runs QMT
**and** mojimakrosi, provisioned the way the trader dashboard is: Terraform +
cloud-init (`../webhost/terraform/`), Docker Compose (`../webhost/compose/`), Caddy in
front, nightly database dumps to Object Storage. Never on the trader's box.

    Cloudflare (proxied, SSL Full (strict))
      -> Caddy on the box (Let's Encrypt, HTTP-01 through the proxy)
           qmtraining.eu -> 127.0.0.1:8001 -> the qmt container (:8000)
           www.qmtraining.eu, qmt.mojimakrosi.com -> 308 to https://qmtraining.eu
      Postgres 18 in the compose service db: database and role qmt

The image is this repo's `Dockerfile`; `start.sh` runs the migration step
(`python -m qmt.migrate`: `alembic upgrade head`, or nothing on a database a
newer release already migrated, below), then uvicorn on `$PORT`; `/healthz`
is the healthcheck. Provisioning, DNS,
the env files, the first deploy, the restore of the Railway dumps and the
cutover: `../webhost/README.md`.

## 2. Deploying a change

Nothing deploys on a push. From the laptop, with the change committed:

    ../webhost/deploy.sh <ip> qmt              # --dry-run prints every step instead

It refuses a dirty tree (`DEPLOY_ALLOW_DIRTY=1` overrides) and an incomplete
env file, rsyncs the repo to `/opt/webhost/qmt/`, copies the env files (mode
600), keeps the running image as `:prev`, builds and starts the new one,
waits up to 4 minutes for `healthy` and rolls back to `:prev` when it never
gets there. A migration ships with its code (`start.sh`); a rollback cannot
undo one. The script does not re-run QMT's suite (the review gate runs
`pytest -q` before each commit; `DEPLOY_QMT_TESTS=1` runs it there too).

### A rollback after a migration

A rollback starts the previous image on the database the failed release
already migrated. Until 10.12.2026 that image stopped there too: its start
ran `alembic upgrade head`, which answers "Can't locate revision identified
by …" for a revision it has no file for (found on 9.12.2026; the site would
have stayed down until a dump was restored or a fix shipped). Since then the
start's step is `qmt.migrate` (`src/qmt/migrate.py`, `tests/test_scripts.py`):
on a database at a revision the image does not have it runs no migration,
prints one line (`[migrate] THE DATABASE IS NEWER THAN THIS IMAGE: …`) and
serves on the newer schema.

- **It protects from the release after the one that first carries it.** An
  image built before 10.12.2026 still stops on a newer database.
- **It works where the newer release only added to the schema** (a column, a
  table), the usual case. A release that drops or renames what the previous
  code reads must be split in two, the code first and the migration one
  release later (as `users.calendar_token` went: the model's line on 10.12.2026,
  migration `f74b0a3dc5e6` on 11.12.2026); where it was not, the dump is the way
  back.
- **A data change is not undone either** (rows a migration rewrote stay
  rewritten): the dump taken before every deploy is still taken.
- After such a rollback the database stays ahead of the code until a fixed
  release ships; the log line says which revision it is at.

### Library versions

The image installs its libraries from `requirements.lock` (since 29.11.2026),
production's own versions: `pip freeze --exclude-editable` from the running
container, the night of 28.11.2026 (fastapi 0.165, starlette 1.10,
SQLAlchemy 2.1.9, Pillow 13.0, on Python 3.12). It installs them before it
copies the code, so a deploy that changes only code reuses that layer and
downloads nothing (until then every deploy fetched every package anew, the
newest `pyproject.toml`'s floors allowed, and left about 200 MB of build
cache on the box); the app itself is then an editable install with no
dependencies. So the next image holds exactly what runs today, and a new
version arrives only when the lock is changed on purpose. The laptop's
`.venv` is not the lock (fastapi 0.141, starlette 1.6, SQLAlchemy 2.0,
Pillow 12.3 on Python 3.10 when the lock came): rebuild it from the lock
before trusting the suite for a library's behaviour.

Four were added by hand on 30.11.2026, nothing else changed: `pdf417gen`
(the payment window's scan-to-pay code), `cryptography` (push
notifications) and the two it needs, `cffi` and `pycparser`. Their ready
builds for the server (Python 3.12, x86_64) were checked with pip's dry
run, so the image compiles nothing. Push needs no variable and no account:
the app makes its key pair on first use and keeps it in the database
(`push_keys`), so it is in every dump; a database restored without it
switches every member's notifications off, and each switches them on anew.

To refresh the lock (a library's new version on purpose):

1. In a clean Python 3.12 (on the box, from `/opt/webhost`:
   `docker run --rm -v "$PWD/qmt:/src:ro" python:3.12-slim sh -c 'cp -r /src /app && cd /app && pip install -q -e . && pip freeze --exclude-editable'`),
   install the project from `pyproject.toml` and freeze what it pulled.
2. Put that list under the lock's comment lines, their date and story
   updated.
3. Run the suite on those versions (a venv made with `pip install -r
   requirements.lock`, then `pip install --no-deps -e .` and the dev tools),
   then commit and deploy as any change.

## 3. Variables: `../webhost/env/qmt.env` → `/opt/webhost/qmt.env`

The template is `../webhost/env/qmt.env.example`. Every secret is a new one:
Railway's variables were read in the October 2026 breach. Compose also sets
`FORWARDED_ALLOW_IPS=*` on the container (uvicorn then trusts Caddy's
`X-Forwarded-Proto`; the port is reachable from the box only).

| var | value |
|---|---|
| `ENV` | `production` (fixed in the template; `deploy.sh` refuses anything else) |
| `PORT` | `8000` (fixed: compose maps 127.0.0.1:8001 to it, the healthcheck probes it) |
| `SECRET_KEY` | `python3 -c "import secrets;print(secrets.token_hex(32))"` |
| `DATABASE_URL` | `postgresql+psycopg://qmt:<QMT_DB_PASSWORD>@db:5432/qmt`: the compose `db` service, the password `../webhost/env/db.env`'s (note the driver, `+psycopg`) |
| `OWNER_EMAIL` | the app owner's address (Tvrtko): controls roles and /korisnici |
| `ALLOWED_EMAILS` | first clients, comma-separated (owner's address too, for testing) |
| `SIGNUP_MODE` | `closed` (the default, also when unset or mistyped): no new accounts, and no page offers one. `invite`: the owner + `ALLOWED_EMAILS`. `open`: anyone. **Leave unset for now**: registration has stayed closed since 28.9.2026 |
| `PUBLIC_PRICES` | leave unset: guests see the offer's prices on the landing (the owner's decision of 5.10.2026). `off` hides every price from guests again — the 28.9. rule, no code change. `/cjenik` is members-only either way |
| `R2_ACCOUNT_ID` + `R2_ACCESS_KEY_ID` + `R2_SECRET_ACCESS_KEY` + `R2_BUCKET` | Cloudflare R2 media storage, all four together. Required on the box: the containers keep nothing across a deploy, so without them every upload is lost at the next one. `/media` serves via presigned URLs. The announcements' photos live in the same bucket (names `aktualno-*`), served publicly by `/slika`, which proxies the bytes |
| `CANCEL_CUTOFF_HOURS` | leave unset: a client may cancel a booking until 4 h before the termin (the default, the owner's call of 25.11.2026: "Instead of 12 hours ahead of training for a cancellation, lets allow 4 hours"; 12 h from 17.10.2026); a number of hours overrides it, so an env file that still sets 12 keeps the old rule. A termin the trainer canceled can always be dropped. Since 27.11.2026 it is also when a termin's gym training opens for its member (the booking confirmed, the training his to write, until the end of the day after the termin; the owner: "connect this 4 hours with the same paremeter which decides when the training slot is confirmed and cant be cancelled anymore"): one number for both, so a change moves both |
| `CLOSE_EMPTY_HOURS` | leave unset: a termin nobody has booked closes 4 h before it starts and the calendar says "zatvoreno" (the default, the owner's call of 29.10.2026); one booking keeps it open to anyone until it starts. A number of hours overrides it |
| `BOOKING_WEEKS` | leave unset: termini can be booked in the running week and three more (4, the default, the owner's call of 29.10.2026), never past the plan's dospijeće; the weekly series ("isti termin svaki tjedan") has the same two bounds. A number of weeks overrides it |
| `PASS_STALE_HOURS` | leave unset: an online pass (a client's way through a day in the player) with no activity for 2 h (since its start or its last saved exercise) can no longer be continued, only finished with its osvrt or discarded, and its length runs to its last save (the default, the owner's call of 31.10.2026: no training left hanging for hours). A number of hours overrides it |
| `ACT_AS_IDLE_MINUTES` | leave unset: a staff member in a member's account ("Gledaj kao član", the admin's Članovi menu, 26.11.2026) leaves it after 30 minutes with no request (the default): the first request after that, a page or a form, runs nothing and goes back to the picker saying the view expired, so a form left open on the member's karton never saves into the staff member's own. "Izađi" and the logout end it at once. A number of minutes overrides it |
| `PROGRESS_UP_PERCENT` | leave unset: an online exercise the client rated 6 or lower (the player's "Koliko je bilo teško?", 1–10) comes back the next time with its weight up 5 % (the default; to the nearest half kilo, half a kilo at least, 500 kg at most): the owner's rule of 25.11.2026 ("if someone gave a feedback on a particular exercise of 7 or harder then the next appearance of that particular exercise does not increase its difficulty"), Fable's numbers. A number of percent overrides it (`db.next_set`) |
| `PROGRESS_DOWN_PERCENT` | leave unset: one rated 9 or 10 comes back 10 % lighter (the default): its weight to the nearest half kilo and half a kilo less at least (never below 0.5 kg), or, done with no weight, its reps rounded down and one less at least (never below 1), or a timed one's seconds the same way, rounded down to a multiple of 5 and 5 less at least (never below 5; since 26.11.2026, the owner: "rounded to a logical number": 30 s gives 25 s, not 27). Rated 7 or 8, or not rated, it comes back as he did it. A number of percent overrides it |
| `PROGRESS_REPS_STEP` | leave unset: an exercise done with no weight and rated 6 or lower comes back with 1 rep more (the default; 999 at most). A number of reps overrides it |
| `PROGRESS_SECONDS_STEP` | leave unset: a timed exercise rated 6 or lower comes back 5 s longer (the default; 3600 at most), its seconds the next multiple of 5 at or past that since 26.11.2026 (27 s gives 35 s). A number of seconds overrides it |
| (reminders) | no env var since 5.12.2026: staff set each reminder's days and ways on Poruke → Obavijesti. Reminders run in-process every hour, by the Zagreb clock (since 29.11.2026, the owner's hours): nothing from 21:00 to 08:00, the članarina emails from 09:00, tomorrow's termini from 17:00; `docker compose exec -T qmt python - < qmt/scripts/send_reminders.py` (in `/opt/webhost`) forces a pass whatever the hour |
| `VIDEO_MAX_MB` | leave unset: an exercise's clip (the library, `/treninzi/vjezbe`) may be up to 95 MB (the default). The owner said 100 MB a video (29.10.2026: "we will change that when we get the actual videos"), but Cloudflare's free plan refuses a request body over 100 MB with its own 413 page, before the app sees it: 95 leaves room for the multipart overhead, so a clip too big meets the app's own sentence ("Video je prevelik — najviše 95 MB."). Raise it past that only with a Cloudflare plan that allows it. A number of MB overrides it. It replaced `MAX_MEDIA_MB` (30.10.2026), the cap of the programme items' own images and videos, which went with them: nothing reads that one any more |
| `STRIPE_SECRET_KEY` + `STRIPE_WEBHOOK_SECRET` | switch card subscriptions on. Test-mode keys work end to end (card `4242 4242 4242 4242`). **18.10.2026: the six test variables were removed from Railway** (the owner's call) so every price on the site is the owner's text (the price slots; the code prints only them since that day, keys or not). Leave them out of `qmt.env` until go-live; adding them switches checkout back on, and the Prices must then be aligned to the slots first: checkout charges the Price, the site shows the slot |
| `STRIPE_PRICE_<PLAN>` | one recurring **monthly** Price id per flat plan (`INDIVIDUALNI`, `POLUINDIVIDUALNI`, `REHABILITACIJA`, `REFORMER`, `ONLINE`, `PREHRANA`). A plan without one keeps the cash-only path. Online is tiered since 20.10.2026 (QMove START / PRO / ELITE, `Membership.tier`), but `STRIPE_PRICE_ONLINE` is one flat Price: a card subscription records START. **Before go-live online needs three Prices, one per tier**, as grupni has three (below), and the code that maps them, as `STRIPE_TIER_PRICES` maps grupni's |
| `STRIPE_PRICE_GRUPNI_8` / `_12` / `_16` | grupni is tiered like the shop — one monthly Price per tier (60/70/80 € as of 6.9.2026). Booking counts against the tier's quota per cycle |
| `GOOGLE_CLIENT_ID` + `GOOGLE_CLIENT_SECRET` | logging in with Google ("Nastavi s Googleom", 7.12.2026; `docs/shell.md`): the OAuth client of the owner's Google Cloud project (a "Web application" client). Both set switch it on; without both the button is nowhere and its routes answer 404. The one **authorized redirect URI** registered for the client at Google is `PUBLIC_BASE_URL` + `/prijava/google/povratak`, so `https://qmtraining.eu/prijava/google/povratak` (a change of the domain is a change there too). Never print, log or echo either value |
| `GOOGLE_CALENDAR` | a member's booked termini written into his own Google Calendar (8.12.2026, `docs/booking.md`, "His termini in his own calendar"), with the two values above. **Unset, or any other word: off** (no card on the profile nor on the raspored, its routes 404, no pass). `test`: staff (the owner, a trainer) and the addresses of `GOOGLE_CALENDAR_TESTERS` alone, the owner's own trial before every member gets it. `on`: every account. Set it only once the owner's Cloud project ("QMT app") has the **Google Calendar API** enabled and the scope `https://www.googleapis.com/auth/calendar.app.created` on its consent screen (both done 8.12.2026; the console listed the scope as non-sensitive, "Verification is not required"): without them Google refuses every call. No new redirect URI: the consent comes back to `/prijava/google/povratak`. Off again, what members connected stays in the database, untouched, until it is on |
| `GOOGLE_CALENDAR_TESTERS` | with `GOOGLE_CALENDAR=test`: the addresses that are offered it, comma-separated, matched as the app matches an address (case and spaces aside; a Gmail dot or "+" is another address). Empty: staff alone. Someone taken off the list stays connected (his syncs go on, and he can disconnect), but is not offered to connect again |
| `PUBLIC_BASE_URL` | `https://qmtraining.eu` (`https://qmt.mojimakrosi.com` until 5.12.2026) |
| `RESEND_API_KEY` | existing Resend account (a new key) |
| `EMAIL_FROM` | `QMT <noreply@qmtraining.eu>` (qmtraining.eu a verified Resend domain since 5.12.2026; `QMT <qmt@mojimakrosi.com>` before) |
| `EMAIL_REPLY_TO` | leave unset: a reply goes to the studio's Gmail (`config.STUDIO_EMAIL`; the sending address has no inbox) |
| `MOJIMAKROSI_URL` | `https://mojimakrosi.com` (the default) |

## 4. DNS (Cloudflare: the qmtraining.eu zone; the mojimakrosi.com zone's `qmt`)

Since 5.12.2026 `qmtraining.eu` (name servers Cloudflare's, the domain
registered at GoDaddy, Amir's): A `@` and `www` to the box's IP, **Proxied**,
and Resend's records, DNS only (`../webhost/README.md`, "Cloudflare:
qmtraining.eu"). The mojimakrosi.com zone keeps `qmt`, an **A** record to the
box's IP, **Proxied**, for the redirect. SSL/TLS mode **Full (strict)**. Caddy gets the certificate itself, with Let's Encrypt's
HTTP-01 challenge through the proxy (details and the fallback:
`../webhost/README.md`, "Cloudflare").

## 5. First boot on an empty database

Only for a fresh install; the cutover restores the existing database instead.

1. Open `https://qmtraining.eu`: the landing should render.
2. Registration is closed by default, the owner's account too: set
   `SIGNUP_MODE=invite` in `qmt.env`, deploy, sign up with `OWNER_EMAIL`,
   click the verification email.
3. Grant the studio's account the admin's rights (signup NEVER grants a role; since
   15.12.2026 the script without `--admin` makes a Trener, staff without memberships,
   accounts and the in-place editor: `docs/staff.md`):
   ```bash
   ssh root@<ip> 'cd /opt/webhost && docker compose exec -T qmt python - --admin <admin email> < qmt/scripts/make_trainer.py'
   ```
4. Trainer builds the real timetable in `/admin` (seed is dev-only and refuses prod).
   The texts on the landing, moja-clanarina and prehrana pages are edited in place: log
   in as the trainer, press "✎ Uredi tekstove" bottom right, click a text.
5. To take invited clients, keep `SIGNUP_MODE=invite` and add their emails to
   `ALLOWED_EMAILS` as they join; `SIGNUP_MODE=open` takes anyone; unset it to
   close again. The signup and login copy follow the switch on their own.

## 6. Backups

On the box, nightly at 03:17 UTC: `../webhost/backup.sh` (installed by every
deploy as `/opt/backups/backup.sh`) dumps both databases with `pg_dump
--no-owner --no-privileges` to `/opt/backups/<db>-<stamp>.sql.gz` (14 days),
refuses a dump under 2 KB, and copies each to the `teko-webhost-backups`
bucket (30 days) when `/opt/backups/s3.env` holds a storage-only key. A
failure is emailed to `OWNER_EMAIL` through QMT's Resend sender.

    ssh root@<ip> 'tail -n 20 /opt/backups/backup.log; ls -lh /opt/backups'
    scp root@<ip>:/opt/backups/qmt-<stamp>.sql.gz .
    ../webhost/restore.sh <ip> qmt qmt-<stamp>.sql.gz --force    # into an empty database; --force empties it first

## 7. Post-deploy smoke test

login → book a session → cancel it → trainer sees roster → trainer puts a
photo on an announcement (the landing's edit mode; programmes hold no media
of their own since 30.10.2026) → a guest sees it → it survives a
**redeploy** (proves the media is in R2: the containers keep nothing).

## 8. Later: handover to the client's account

A Scaleway project (or account) of his → `terraform apply` there with its keys
→ the env files → `../webhost/deploy.sh` → `../webhost/restore.sh` the newest dump →
repoint the DNS (or move to his domain) → copy the R2 bucket if the media moves
too. Half a day, no code changes.

## Stripe setup (card subscriptions)

1. In the Stripe dashboard create the **Products**, each with a **recurring monthly
   Price** in EUR: one Product per flat plan, and for Grupni one Product with three
   Prices (8 / 12 / 16 treninga). Online is tiered as well since 20.10.2026 (QMove
   START / PRO / ELITE, the landing's cards): at go-live it needs one Product with
   three Prices, one per tier, and their mapping in the code (`config.py`,
   `payments._plan_from`); until then its one flat Price records START. Copy each
   Price id (`price_...`) into the matching
   `STRIPE_PRICE_<PLAN>` / `STRIPE_PRICE_GRUPNI_<N>`. Amounts: the price slots, what
   the site shows (the gym owner's text on the landing and `/moja-clanarina`, the one
   truth since 18.10.2026); their defaults are the owner's Shopify shop (grupni
   60/70/80, individualni 35/trening, poluindividualni 25/trening, online 50/mj, rehab
   from 30/tretman).
2. **Developers → Webhooks → Add endpoint**: `https://<domain>/stripe/webhook`, events
   `invoice.paid`, `customer.subscription.updated`, `customer.subscription.deleted`.
   Copy the signing secret into `STRIPE_WEBHOOK_SECRET`.
3. **Settings → Billing → Customer portal**: enable it (cancel subscription, update
   payment method, invoice history) — `/placanje/portal` opens it.
4. Locally, `stripe listen --forward-to 127.0.0.1:8100/stripe/webhook` prints a
   `whsec_...` for `.env`.

Access is granted ONLY by the signed `invoice.paid` webhook (→ `db.record_payment`,
`method="stripe"`), never by the success redirect. Redelivered invoices are no-ops
(unique `payments.stripe_invoice_id`). A cancelled subscription keeps the month already
paid; the plan lapses on dospijeće like a cash one.

Before LIVE keys: the owner's Stripe account for the d.o.o., real prices, and the
accountant's Fiskalizacija 2.0 flow (a fiscalized račun per B2C charge — the `payments`
ledger carries amount, date, and the Stripe invoice id for it).

## Railway, until 24.10.2026

QMT ran on Railway from its first deploy until the cutover: one project with
the app service (built from the `Dockerfile`, auto-deployed on every push to
`master`) and a PostgreSQL 18 service, behind `qmt.mojimakrosi.com` as a
Railway custom domain (a CNAME at Cloudflare). It was left after the October
2026 outage and the breach in which customers' environment variables were
read (the owner's decision of 23.10.2026); every secret it held is replaced
in the new env files. Its laptop backups (a dump through a Railway tunnel)
and its two scripts that reached only Railway (the prod demo seed, the
one-time copy of local media into R2) went from the repo on 29.11.2026: the
nightly dumps are the box's (section 6), the media has been in R2 since the
cutover, and the dumps of before it stay in the media bucket under
`qmt-backups/` as the pre-move history.
