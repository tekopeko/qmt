"""Reminders — the owner's ask: "mail podsjetnik i za treninge i za plaćanje",
and since 30.11.2026 the same two as push notifications, for the members who
switched them on in their profile.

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

The notifications come at the emails' hours and beside them (the owner: the
emails keep going out): each reminder is claimed for each way on its own
('termin' the email, 'p:termin' the notification), so one that failed, or a
member who switches them on after the email went, changes nothing about the
other, and they go without email configured too. A notification is sent to
every device of the member's and counts once any has taken it; none, and its
claim is released. They come after the emails of a pass, one's failure
stopping nothing.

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

from . import config, db, mailer, push
from .models import PAY_PLANS, PLAN_LABELS, WEEKDAYS_SHORT

# the hours of the Zagreb clock (29.11.2026, the owner's: "termin reminders
# from 17:00 the day before and none between 21:00 and 08:00", membership
# reminders from 09:00); no env var
QUIET_FROM = 21          # from 21:00 …
QUIET_UNTIL = 8          # … until 08:00: no email at all, of either kind
MEMBERSHIP_FROM = 9      # the membership's "dospijeva" from 09:00
TERMIN_FROM = 17         # "Sutra imaš trening", for tomorrow's termini, from 17:00
TICK_SECONDS = 3600      # the app's loop: a pass every hour (app._lifespan)


def run_once(now: datetime | None = None, force: bool = False) -> dict[str, int]:
    """One reminder pass; returns counts for logs/tests ("push": how many
    notifications). No emails without email configured (claiming with a
    dead mailer would eat every reminder and send none), no notifications
    with nobody's device. By
    the Zagreb clock (`now`, the moment it is now by default; a test gives
    one): nothing from QUIET_FROM to QUIET_UNTIL, the membership reminders
    from MEMBERSHIP_FROM, tomorrow's termini (tomorrow of `now`'s day) from
    TERMIN_FROM. `force` (scripts/send_reminders.py) sends both whatever
    the hour."""
    counts = {"clanarina": 0, "termin": 0, "push": 0, "failed": 0}
    now = (now or datetime.now(config.TZ)).astimezone(config.TZ)
    if not force and (now.hour >= QUIET_FROM or now.hour < QUIET_UNTIL):
        return counts
    mail, devices = config.email_enabled(), db.push_devices()
    if not mail and not devices:
        return counts
    expiring = (db.memberships_expiring(config.REMINDER_DAYS_BEFORE)
                if force or now.hour >= MEMBERSHIP_FROM else [])
    tomorrow = (db.bookings_on(now.date() + timedelta(days=1)) if force or now.hour >= TERMIN_FROM else [])
    if mail:
        _emails(expiring, tomorrow, counts)
    if devices:
        _notifications(expiring, tomorrow, devices, counts)
    return counts


def _when(session) -> str:
    """"uto 1.12. 18:00", in the studio's time zone."""
    at = session.starts_at.astimezone(config.TZ)
    return f"{WEEKDAYS_SHORT[at.weekday()]} {at:%-d.%-m. %H:%M}"


def _by_user(tomorrow: list) -> dict[int, tuple[str, list]]:
    """Tomorrow's bookings, each member's: his email and his termini."""
    found: dict[int, tuple[str, list]] = {}
    for user, sess in tomorrow:
        found.setdefault(user.id, (user.email, []))[1].append(sess)
    return found


def _emails(expiring: list, tomorrow: list, counts: dict[str, int]) -> None:
    # --- članarina: dospijeće approaching ---
    for user, m in expiring:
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
    for uid, (email, sessions) in _by_user(tomorrow).items():
        claimed = [s for s in sessions if db.claim_reminder(uid, "termin", str(s.id))]
        if not claimed:
            continue
        if mailer.send_termin_reminder(email, [(s.title, _when(s)) for s in claimed]):
            counts["termin"] += 1
        else:
            for s in claimed:
                db.release_reminder(uid, "termin", str(s.id))
            counts["failed"] += 1


# how long a notification may wait for a phone that is off: until after
# tomorrow's first termini, a day, a minute
TTL_TERMIN, TTL_MEMBERSHIP, TTL_TEST = 14 * 3600, 24 * 3600, 60


def _subject() -> str:
    """Who sends, for the push services: the app's own address (the
    studio's public email where that is not an https one, on a laptop)."""
    return config.PUBLIC_BASE_URL if config.PUBLIC_BASE_URL.startswith("https://") else f"mailto:{config.STUDIO_EMAIL}"


def notify(devices: list, message: dict, ttl: int) -> bool:
    """Send `message` to each device, forget those their push service no
    longer knows; whether any took it."""
    keys, subject = db.push_keys(), _subject()
    results = [(d, push.send(d, message, ttl, keys, subject)) for d in devices]
    db.forget_push_devices([d for d, result in results if result == "gone"])
    return any(result == "sent" for _, result in results)


def trial() -> dict:
    """"Pošalji probnu" (app.py, POST /profil/obavijesti/proba)."""
    return {"title": "Obavijesti su uključene", "body": "Ovako ćeš dobiti podsjetnike za treninge i članarinu.",
            "url": "/profil", "tag": "proba"}


def _notifications(expiring: list, tomorrow: list, devices: dict[int, list], counts: dict[str, int]) -> None:
    """The same reminders, for the members with a device (the module's
    docstring). Their words are the emails', short; the membership's leads
    where its email does."""
    for user, m in expiring:
        refs = _claim(user.id, "p:clanarina", [f"{m.plan}:{m.next_payment.isoformat()}"], devices)
        if refs:
            _deliver(user.id, "p:clanarina", refs, devices[user.id], {
                "title": "Članarina uskoro ističe",
                "body": f"{PLAN_LABELS.get(m.plan, m.plan)}: vrijedi do {m.dospijece:%-d.%-m.%Y.}",
                "url": f"/uplata/{m.plan}" if m.plan in PAY_PLANS else "/moja-clanarina",
                "tag": f"clanarina-{m.plan}"}, TTL_MEMBERSHIP, counts)
    for uid, (_, sessions) in _by_user(tomorrow).items():
        refs = _claim(uid, "p:termin", [str(s.id) for s in sessions], devices)
        if refs:
            lines = [f"{s.title[:60]}, {_when(s)}" for s in sessions if str(s.id) in refs]
            _deliver(uid, "p:termin", refs, devices[uid], {
                "title": "Sutra imaš trening", "body": "\n".join(lines[:8]), "url": "/raspored",
                "tag": "termin"}, TTL_TERMIN, counts)


def _claim(uid: int, kind: str, refs: list[str], devices: dict[int, list]) -> list[str]:
    """The refs this pass may notify `uid` of: none without a device (his
    claims stay free for when he has one)."""
    return [ref for ref in refs if db.claim_reminder(uid, kind, ref)] if uid in devices else []


def _deliver(uid: int, kind: str, refs: list[str], devices: list, message: dict, ttl: int,
             counts: dict[str, int]) -> None:
    """Notify of the claimed `refs`; when no device took it, hand them back."""
    try:
        taken = notify(devices, message, ttl)
    except Exception as e:                               # noqa: BLE001 — one member never stops the rest
        print(f"[push] {type(e).__name__}")
        taken = False
    if not taken:
        for ref in refs:
            db.release_reminder(uid, kind, ref)
    counts["push" if taken else "failed"] += 1
