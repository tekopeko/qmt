# CLAUDE.md

Guidance for working in this repo. Short on purpose: it is loaded into every session.
**The rules of each area live in `docs/`; read the file of the area you touch before you
change it.** What changed when is in `roadmap/STATUS.md`. The long version of this file,
with every rule's history and the owner's words, is the one before 29.11.2026:
`git show 0ee05be:CLAUDE.md`.

## What this is

**QMT**: the booking and membership app of Quality Movement Training, a Croatian training
and rehab studio run by the owner's friend. Members reserve spots in the weekly timetable,
write their gym trainings, keep a personal karton and (later) follow online programmes;
the trainer manages the timetable, the memberships and the content. Croatian UI
throughout. FastAPI + Jinja2 + SQLAlchemy + Postgres + Alembic, on one Scaleway box:
deliberately the same stack and conventions as its sibling `../macro_tracker`
(mojimakrosi.com), a separate entity (own repo, database, deploy, domain). Nothing here
may import from macro_tracker or touch its database.

**Who is who.** Four levels since 15.12.2026. `OWNER_EMAIL` is the app's owner, by env var,
never handed over in the app: he alone makes an admin and sees the statistics. The
studio's account is an **admin** (`users.is_admin`) and runs the gym day to day:
memberships and uplate, the accounts, every text. A **Trener** (`is_trainer` alone, made by
an admin or the owner) runs trainings: the timetable, kartons, gym trainings, the chat;
no memberships, no accounts, no in-place editor. Staff is any of the three
(`app._is_staff`), an admin the first two (`app._is_admin`). Details: `docs/staff.md`.

## Where the rules are

| Before touching … | read |
|---|---|
| the calendar, booking, the timetable, memberships, uplate, the account and its payment window, reminders, push, Stripe | `docs/booking.md` |
| the karton, the profile, uploads, `/media` | `docs/karton.md` |
| a member's training in the gym, its blocks, the templates, `/dvoranski` | `docs/gym-training.md` |
| programmes, the library of exercises, the player, the questionnaire, the guide | `docs/online.md` |
| the admin bar and its lists, the two views, staff acting as a member, status colours | `docs/staff.md` |
| the chat with the trainer: the bubble, `/poruke`, the inbox | `docs/chat.md` |
| any text a member reads, a price, the landing page, the in-place editor | `docs/copy.md` |
| `base.html`, the top bar, login and sessions, error pages, headers, the PWA, the phone rule | `docs/shell.md` |
| the look of anything | the `qmt-design` skill (`.claude/skills/qmt-design/`) |
| a deploy, the server, env vars | `DEPLOY.md`, `../webhost/README.md` |
| what is open before the release | `roadmap/2026-11-29-code-check.md` |

## Commands

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
createdb qmt && alembic upgrade head       # schema (Alembic = source of truth)
python scripts/seed_demo.py                # dev RESET: users, timetable, plans, content
python serve.py [--reload] [--port 8100]   # 8100; 8000 is mojimakrosi's local port

createdb qmt_test                          # once
pytest -q                                  # 1331 tests, must stay green (25 to 45 min)
PYTHONPATH=tests pytest -q -p qmt_webkit tests/test_raspored_ui.py   # a UI file in Safari's engine
python .claude/skills/qmt-design/scripts/audit.py [--phone]         # the design audit (dev server on 8100)
sh scripts/dizajn/kopija.sh <ip> && python scripts/dizajn/build.py   # the designer's bundle (qmt-design skill)
python scripts/dizajn/mapa.py --zip        # her folder for the Codex app: every page a file, the template, the logo (after kopija.sh)
sh scripts/live_copy.sh pull <ip> && sh scripts/live_copy.sh serve   # production's data under this checkout, localhost:8101 (real members: dropdb qmt_kopija after)
```

**Demo logins** (the seed's; all dates relative to the day it ran, so reseed before an
audit): `trener@qmt.local` / `trener123` (trainer and, locally, owner: `OWNER_EMAIL` in
`.env`); `ivan@qmt.local` (every kind of plan, a filled questionnaire, online passes, gym
trainings in every state), `ana@qmt.local`, `sara@qmt.local` (no plan: the booking gate),
`luka@qmt.local` (in his grace week), `marko@qmt.local` (lapsed); all `lozinka123`. The
seed refuses any database but the local dev one (`QMT_ALLOW_RESET=1` around it).

**Deploy.** `../webhost/deploy.sh <ip> qmt` from the laptop (it refuses a dirty tree,
waits for healthy, rolls back to the previous image); a push deploys nothing. The image
installs `requirements.lock` (production's own versions), then the app; `start.sh` runs
`python -m qmt.migrate` (`alembic upgrade head`, or nothing on a database a newer release
migrated, so a rollback can start: `DEPLOY.md`), then uvicorn; `/healthz` is the
healthcheck. Dump the database on the box before every deploy. Production actions stay
with the main model.

## The code

| Path | Role |
|---|---|
| `src/qmt/config.py` | `.env`, `OWNER_EMAIL`, sign-up mode, the knobs (env vars), production guards |
| `src/qmt/models.py` | every table and its helpers; `PLAN_*`, `SECTIONS`, `member_status` |
| `src/qmt/db.py` | queries and rules; every lock lives here |
| `src/qmt/auth.py` | bcrypt, signed email tokens, the login's throttle |
| `src/qmt/copy.py`, `grammar.py` | the registry of editable texts; the slash forms by the reader's sex |
| `src/qmt/upitnik.py` | what stays code of the questionnaire: steps, scoring, safety rules |
| `src/qmt/mailer.py`, `reminders.py` | the only importer of the email service; the reminder passes |
| `src/qmt/push.py` | push notifications: their keys, encryption and sending (pure); the hosts it may post to |
| `src/qmt/uplatnica.py` | a transfer to the studio's account and its scan-to-pay code (pure) |
| `src/qmt/google.py` | the only file that talks to Google: logging in with Google (OpenID Connect's code flow, the token's claims checked); a member's Google Calendar (its consent, the token, the Calendar API's calls) |
| `src/qmt/gcal.py`, `gcal_sync.py` | his termini as his Google Calendar's events and what to change (pure); writing them: the sync by state, the pool after a write, the 10-minute pass, connecting, "Odspoji", the token encrypted |
| `src/qmt/storage.py`, `payments.py` | media on disk or Cloudflare R2; Stripe (dormant) |
| `src/qmt/migrate.py` | the image's migration step (`start.sh`): the upgrade, or none on a database a newer release migrated |
| `src/qmt/web/app.py` | every route; `current_user()`, `_ctx`, the middlewares |
| `src/qmt/web/templates/` | Jinja2; `base.html` is the shell (tokens, bar, shared scripts); `_dizajn.css` the designer's layer, the head's last style |
| `alembic/versions/` | the migrations, one linear chain |
| `tests/` | one file an area; `conftest.py` blanks every live key before the app is imported |

## Conventions (they bind every change)

- **Croatian everywhere** in the UI. A refusal is a user-facing sentence raised as
  `db.BookingError` (or a `ValueError` with the sentence), shown where the user was.
- **Every member-facing text is a slot** the trainer and the owner edit in place
  (`docs/copy.md`); `tests/test_copy_rule.py` fails for a literal. Prices are the owner's
  text slots, never code, never Stripe's.
- **Design changes go through the `qmt-design` skill**: tokens only, both themes, the
  measured audit, and one 390 px screenshot looked at. Never a raw hex that works in one
  theme.
- **Every screen works on every device.** Phones are the primary device: verify at 390
  and 360 px. A Stop hook runs the audit's phone pass when UI files changed
  (`docs/shell.md`).
- **Every schema change is an Alembic migration.**
- **Tests must stay green** (`pytest -q`). A new rule gets a test, above all one that
  must hold under concurrency (two connections; see `test_capacity_race_no_overbooking`).
  Never assert a bare number or a short word that a date, a time or an id can print; a
  test must hold at any hour and on any weekday.
- **Staff routes** go through `_require_trainer`, an admin's through `_require_admin`
  (`app._ADMIN_ROUTES`; `tests/test_uloge.py` fails for a staff route nobody classed),
  owner-only ones through `_require_owner`. A member only ever sees his own rows: every route that takes an id
  matches it to the caller.
- **Locks have one order.** The session row before the membership row; an exercise
  before a programme or a training; a table's lock before its rows. READ COMMITTED is
  pinned on the engine. Say the order in the function's docstring.
- **Uploads**: the server names the file, checks its content, and serves it only through
  `/media` (`docs/karton.md`).
- **Comments and commits say why.** The code's docstrings carry each rule's reason;
  keep that when you change one.
- **Jinja + dicts**: never key a template dict `items` (Jinja resolves `d.items` to the
  builtin method).
- **The service worker**: bump its `VERSION` when a cached asset changes.

## Models: Fable designs, briefs, reviews and ships; Opus implements

**Fable is the main model**: it talks to the owner, decides what to build, writes the
brief, reviews the result and deploys. **Opus at maximum reasoning effort implements**
(the `opus-worker` agent, `.claude/agents/opus-worker.md`). Delegated work is a draft
until Fable has read its diff and re-run the tests and the audit.

**The flag is `QMT_DELEGATE`** = `on` | `off`, under `env` in
`.claude/settings.local.json` (untracked, per machine). Missing, mistyped or unreadable
means off. A SessionStart hook prints the value into every session. The owner's word in
the conversation beats the flag.

- **On**: every implementation goes to `opus-worker`: features, fixes, tests, migrations,
  docs.
  - **Keep on Fable**: the design and UX decisions (they go into the brief), merge
    conflicts, anything that touches production, the final report, and an edit that is
    quicker to make than to brief.
  - **Brief** the worker as someone with no context: the goal in the owner's words, the
    decisions already made, the exact files, what done looks like, what to leave alone.
    Start from a clean tree, so its work is exactly `git diff`.
  - **Who runs what**: only one pytest may run on this Mac at a time (the suite's
    database is shared, and so is the memory). The worker runs the test files it touched
    (not `tests/test_copy.py` unless the brief says so) and the audit's phone pass; the
    whole suite and the whole audit are Fable's, once, after the diff is read. A brief
    asks for the worker's timing log.
  - **Review** means reading the diff, not the summary, then re-running the checks. Fix
    small things directly, send bigger ones back. The worker never commits, pushes or
    deploys.
  - If the worker stops on a usage limit, resume it with a message, or do the work
    directly.
- **Off**, or a session on another model: do the work directly.

## Gotchas

- `.env` is optional in dev; set `OWNER_EMAIL=trener@qmt.local` or the owner's pages are
  unreachable locally. Keep production's keys out of it: the dev server would write to the
  production bucket.
- Sessions are tz-aware (Europe/Zagreb): compare against `datetime.now(config.TZ)`;
  "today" is `config.today()`.
- Allowlist matching is exact: Gmail dot and plus variants are other addresses.
- The demo seed's data is dated relative to the day it ran; a day later the audit cannot
  find "yesterday's training": reseed.
- No browser probes while a suite runs: its UI tests time out under load.
- Screenshots: one per message; oversized images earlier in a session can break every
  later image request.
- Real studio facts: open pon/sri/čet/pet 07:00–20:00, Virovska ulica 1, 10040 Zagreb;
  group trainings hourly. How many a group takes is set on Termini, in one place
  (`docs/booking.md`).

## Roadmap

1. Done: booking, memberships and uplate by hand, the karton, gym trainings, the admin
   view, the online programmes and player (built, not released), paying to the account
   with a scan-to-pay code, push notifications, card payments (built, dormant:
   `docs/booking.md`).
2. **Now: the gym members' trial release (about 12.12.2026).** What is open is in
   `roadmap/2026-11-29-code-check.md` (sections A and D).
3. Later: the online side's release, the owner's exercise videos, card payments live,
   WhatsApp reminders, logging in with Google,
   a mini-cookbook and a deeper MojiMakrosi link-up; Cloudflare's human check on
   sign-up (`roadmap/2026-12-11-turnstile.md`).

See `roadmap/2026-09-03-owner-voice-note.md` for the owner's wish list.
