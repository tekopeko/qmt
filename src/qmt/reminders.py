"""Reminders — the owner's ask: "mail podsjetnik i za treninge i za plaćanje",
and since 30.11.2026 the same two as push notifications, for the members who
switched them on in their profile.

Two kinds, one idempotent pass:

- **članarina**: dospijeće falls within REMINDER_DAYS_BEFORE days → one mail per
  plan per cycle (the ref carries the cycle's next_payment date, so the next
  paid month naturally re-arms the reminder).
  Of a plan held by termini (30.11.2026: each uplata's last a month) the
  same for the unused ones, as many days before their last day, once a date:
  one that staff move on is a new date. None unused, none.
- **poček** (3.12.2026, a notification alone, no email): on the day a plan
  by the month runs out (its next_payment), that the grace week has begun
  and until when it still books (the owner: "a push notification on the
  day their sub runs out telling them they are in their grace period"),
  once per plan per cycle, at the membership reminders' hours.
- **termin**: booked, live sessions happening TOMORROW → one mail per client per
  day listing them (each session is claimed individually, so a booking made
  after today's run still gets picked up by tomorrow morning's).
- **nedjelja** (5.12.2026, a notification alone): on Sundays from the hour
  staff set, "book your termini for the coming week" to every member with a
  gym plan running, but one who has a termin booked in it already (staff's
  choice), once a Sunday (its ref the coming Monday).

Since 5.12.2026 staff switch the notifications on and off on Poruke →
Obavijesti (db.push_settings; the owner: "a section in the "poruke" tab
where Amir can turn on/control the automated push notifications"): each of
the three above on or off, the membership's its own days before the
dospijeće, the Sunday one off until switched on. The emails are not these
settings': they go as before (REMINDER_DAYS_BEFORE).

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
from typing import Callable, NamedTuple

from . import config, db, mailer, push
from .models import PAY_PLANS, PLAN_LABELS, WEEKDAYS_SHORT, plural

# the hours of the Zagreb clock (29.11.2026, the owner's: "termin reminders
# from 17:00 the day before and none between 21:00 and 08:00", membership
# reminders from 09:00); no env var
QUIET_FROM = 21          # from 21:00 …
QUIET_UNTIL = 8          # … until 08:00: no email at all, of either kind
MEMBERSHIP_FROM = 9      # the membership's "dospijeva" from 09:00
TERMIN_FROM = 17         # "Sutra imaš trening", for tomorrow's termini, from 17:00
TICK_SECONDS = 3600      # the app's loop: a pass every hour (app._lifespan)


class Due(NamedTuple):
    """One "uskoro ističe": whose, what it is about (the plan and its date,
    so a new date is a new reminder), its email (sends it; whether it went)
    and its notification."""

    user_id: int
    ref: str
    email: Callable[[], bool]
    push: dict


def _due(days: int | None = None) -> list[Due]:
    """The plans whose dospijeće is near (within `days`, REMINDER_DAYS_BEFORE
    by default: the emails'; the notifications' are staff's, 5.12.2026), then
    the bought termini whose last day is. Each ref is told apart from the
    other kind's: a plan is held one way at a time, but its reminders are
    kept; a cycle's ref is the same whatever the days, so a change of them
    never sends one twice."""
    days = config.REMINDER_DAYS_BEFORE if days is None else days
    found = []
    for user, m in db.memberships_expiring(days):
        label = PLAN_LABELS.get(m.plan, m.plan)
        found.append(Due(
            user.id, f"{m.plan}:{m.next_payment.isoformat()}",
            lambda user=user, m=m, label=label: mailer.send_membership_reminder(
                user.email, label, m.dospijece, plan=m.plan, next_payment=m.next_payment),
            {"title": "Članarina uskoro ističe", "body": f"{label}: vrijedi do {m.dospijece:%-d.%-m.%Y.}",
             "url": f"/uplata/{m.plan}" if m.plan in PAY_PLANS else "/moja-clanarina",
             "tag": f"clanarina-{m.plan}"}))
    for user, m, until, n in db.slots_expiring(days):
        label = PLAN_LABELS.get(m.plan, m.plan)
        found.append(Due(
            user.id, f"{m.plan}:termini:{until.isoformat()}",
            lambda user=user, label=label, n=n, until=until: mailer.send_slots_reminder(user.email, label, n, until),
            {"title": "Termini uskoro istječu",
             "body": f"{label}: još {n} {plural(n, 'termin', 'termina', 'termina')}, do {until:%-d.%-m.%Y.}",
             "url": "/raspored", "tag": f"termini-{m.plan}"}))
    return found


def _grace(today) -> list[tuple[int, str, dict]]:
    """The notifications of the plans whose grace week begins today: (whose,
    the ref, the message). Its ref carries the cycle's next_payment, as the
    membership reminder's does: a plan paid and lapsed again is a new one."""
    found = []
    for user, m in db.memberships_entering_grace(today):
        label = PLAN_LABELS.get(m.plan, m.plan)
        found.append((user.id, f"{m.plan}:{m.next_payment.isoformat()}", {
            "title": "Članarina je istekla",
            "body": f"{label}: do {m.dospijece:%-d.%-m.} još možeš trenirati i rezervirati. Uplati na vrijeme.",
            "url": f"/uplata/{m.plan}" if m.plan in PAY_PLANS else "/moja-clanarina", "tag": f"pocek-{m.plan}"}))
    return found


def run_once(now: datetime | None = None, force: bool = False) -> dict[str, int]:
    """One reminder pass; returns counts for logs/tests ("push": how many
    notifications). No emails without email configured (claiming with a
    dead mailer would eat every reminder and send none), no notifications
    with nobody's device. By
    the Zagreb clock (`now`, the moment it is now by default; a test gives
    one): nothing from QUIET_FROM to QUIET_UNTIL, the membership reminders
    (the grace week's notification among them) from MEMBERSHIP_FROM, tomorrow's termini (tomorrow of `now`'s day) from
    TERMIN_FROM. `force` (scripts/send_reminders.py) sends both whatever
    the hour."""
    counts = {"clanarina": 0, "termin": 0, "push": 0, "failed": 0}
    now = (now or datetime.now(config.TZ)).astimezone(config.TZ)
    if not force and (now.hour >= QUIET_FROM or now.hour < QUIET_UNTIL):
        return counts
    mail, devices = config.email_enabled(), db.push_devices()
    if not mail and not devices:
        return counts
    expiring = _due() if force or now.hour >= MEMBERSHIP_FROM else []
    tomorrow = (db.bookings_on(now.date() + timedelta(days=1)) if force or now.hour >= TERMIN_FROM else [])
    if mail:
        _emails(expiring, tomorrow, counts)
    if devices:
        cfg = db.push_settings()
        soon = []
        if cfg.expiring_on and (force or now.hour >= MEMBERSHIP_FROM):
            soon = expiring if cfg.expiring_days == config.REMINDER_DAYS_BEFORE else _due(cfg.expiring_days)
        _notifications(soon, tomorrow if cfg.termin_on else [], devices, counts)
        if cfg.grace_on and (force or now.hour >= MEMBERSHIP_FROM):
            for uid, ref, message in _grace(now.date()):
                refs = _claim(uid, "p:pocek", [ref], devices)
                if refs:
                    _deliver(uid, "p:pocek", refs, devices[uid], message, TTL_MEMBERSHIP, counts)
        if cfg.sunday_on and now.weekday() == 6 and (force or now.hour >= cfg.sunday_hour):
            _sunday(now, cfg, devices, counts)
    return counts


def sunday_message(title: str, body: str) -> dict:
    """The Sunday reminder as a notification: staff's words, opening the
    raspored (its month: the week to book)."""
    return {"title": title, "body": body, "url": "/raspored", "tag": "nedjelja"}


def _sunday(now: datetime, cfg, devices: dict[int, list], counts: dict[str, int]) -> None:
    """The Sunday reminder (5.12.2026, the owner: "a second one on Sundays as
    a reminder to everyone to remember to book their training time
    slots"): to every member with a device and a gym plan running
    (db.gym_members: no staff, no online plan alone: they book nothing),
    but, as staff choose, one with a termin booked in the coming week
    already; once a Sunday (ref: the coming Monday)."""
    monday = now.date() + timedelta(days=1)
    members = db.gym_members(devices)
    skip = db.booked_between(members, monday, monday + timedelta(days=6)) if cfg.sunday_skip_booked else set()
    message = sunday_message(cfg.sunday_title, cfg.sunday_body)
    for uid in members:
        if uid in skip:
            continue
        refs = _claim(uid, "p:nedjelja", [monday.isoformat()], devices)
        if refs:
            _deliver(uid, "p:nedjelja", refs, devices[uid], message, TTL_SUNDAY, counts)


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
    # --- članarina: a plan's dospijeće, bought termini's last day ---
    for due in expiring:
        if not db.claim_reminder(due.user_id, "clanarina", due.ref):
            continue
        if due.email():
            counts["clanarina"] += 1
        else:
            db.release_reminder(due.user_id, "clanarina", due.ref)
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
TTL_SUNDAY = 12 * 3600       # the Sunday reminder: that evening and the next morning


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


def staff_trial() -> dict:
    """The same for a staff account (5.12.2026, Poruke → Postavke): what it
    gets is a member's message in the chat's working hours."""
    return {"title": "Obavijesti su uključene", "body": "Ovako ćeš dobiti obavijest kad ti član napiše poruku.",
            "url": "/poruke/clanovi", "tag": "proba"}


def _notifications(expiring: list, tomorrow: list, devices: dict[int, list], counts: dict[str, int]) -> None:
    """The same reminders, for the members with a device (the module's
    docstring). Their words are the emails', short; the membership's leads
    where its email does."""
    for due in expiring:
        refs = _claim(due.user_id, "p:clanarina", [due.ref], devices)
        if refs:
            _deliver(due.user_id, "p:clanarina", refs, devices[due.user_id], due.push, TTL_MEMBERSHIP, counts)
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
