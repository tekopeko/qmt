"""Email reminders — the owner's ask: "mail podsjetnik i za treninge i za plaćanje".

Two kinds, one idempotent pass:

- **članarina**: dospijeće falls within REMINDER_DAYS_BEFORE days → one mail per
  plan per cycle (the ref carries the cycle's next_payment date, so the next
  paid month naturally re-arms the reminder).
- **termin**: booked, live sessions happening TOMORROW → one mail per client per
  day listing them (each session is claimed individually, so a booking made
  after today's run still gets picked up by tomorrow morning's).

Claim-then-send against the `reminders` unique constraint makes any schedule
safe: hourly ticks, restarts, or two processes racing all collapse into one
email. A failed send releases its claim and the next run retries.

When (29.11.2026, the owner's decision): by the Zagreb clock, from QUIET_FROM
(21:00) to QUIET_UNTIL (08:00) nothing is sent at all; the membership
reminders go from MEMBERSHIP_FROM (09:00), tomorrow's termini from TERMIN_FROM
(17:00). Until then a pass ran every six hours counted from the process's
start, so its hours moved with every deploy, and the first pass after
midnight sent "tomorrow's" termin mails at night. A booking for tomorrow made
by 20:59 is reminded the same evening (the next hourly pass); one made later
gets none: it was made hours before its termin.

Driven two ways, same function:
- in-process: the app's loop runs `run_once()` every TICK_SECONDS (an hour),
  the first 30 s after the start (no cron infra)
- manually / external cron: `python scripts/send_reminders.py`, a forced pass
  (`force=True`) that sends whatever the hour
"""

from __future__ import annotations

from datetime import datetime, timedelta

from . import config, db, mailer
from .models import PLAN_LABELS, WEEKDAYS_SHORT

# the hours of the Zagreb clock (29.11.2026, the owner's: "termin reminders
# from 17:00 the day before and none between 21:00 and 08:00", membership
# reminders from 09:00); no env var
QUIET_FROM = 21          # from 21:00 …
QUIET_UNTIL = 8          # … until 08:00: no email at all, of either kind
MEMBERSHIP_FROM = 9      # the membership's "dospijeva" from 09:00
TERMIN_FROM = 17         # "Sutra imaš trening", for tomorrow's termini, from 17:00
TICK_SECONDS = 3600      # the app's loop: a pass every hour (app._lifespan)


def run_once(now: datetime | None = None, force: bool = False) -> dict[str, int]:
    """One reminder pass; returns counts for logs/tests. No-op without email —
    claiming with a dead mailer would eat every reminder and send none. By
    the Zagreb clock (`now`, the moment it is now by default; a test gives
    one): nothing from QUIET_FROM to QUIET_UNTIL, the membership reminders
    from MEMBERSHIP_FROM, tomorrow's termini (tomorrow of `now`'s day) from
    TERMIN_FROM. `force` (scripts/send_reminders.py) sends both whatever
    the hour."""
    counts = {"clanarina": 0, "termin": 0, "failed": 0}
    if not config.email_enabled():
        return counts
    now = (now or datetime.now(config.TZ)).astimezone(config.TZ)
    if not force and (now.hour >= QUIET_FROM or now.hour < QUIET_UNTIL):
        return counts

    # --- članarina: dospijeće approaching ---
    for user, m in (db.memberships_expiring(config.REMINDER_DAYS_BEFORE)
                    if force or now.hour >= MEMBERSHIP_FROM else ()):
        ref = f"{m.plan}:{m.next_payment.isoformat()}"
        if not db.claim_reminder(user.id, "clanarina", ref):
            continue
        if mailer.send_membership_reminder(user.email, PLAN_LABELS.get(m.plan, m.plan),
                                           m.dospijece, plan=m.plan, next_payment=m.next_payment):
            counts["clanarina"] += 1
        else:
            db.release_reminder(user.id, "clanarina", ref)
            counts["failed"] += 1

    # --- termin: tomorrow's booked sessions, one mail per client ---
    if not force and now.hour < TERMIN_FROM:
        return counts
    tomorrow = now.date() + timedelta(days=1)
    per_user: dict[int, tuple[str, list]] = {}
    for user, sess in db.bookings_on(tomorrow):
        per_user.setdefault(user.id, (user.email, []))[1].append(sess)

    for uid, (email, sessions) in per_user.items():
        claimed = [s for s in sessions if db.claim_reminder(uid, "termin", str(s.id))]
        if not claimed:
            continue
        termini = []
        for s in claimed:
            at = s.starts_at.astimezone(config.TZ)
            termini.append((s.title, f"{WEEKDAYS_SHORT[at.weekday()]} {at:%-d.%-m. %H:%M}"))
        if mailer.send_termin_reminder(email, termini):
            counts["termin"] += 1
        else:
            for s in claimed:
                db.release_reminder(uid, "termin", str(s.id))
            counts["failed"] += 1

    return counts
