"""Reminders — the owner's ask: "mail podsjetnik i za treninge i za plaćanje",
and since 30.11.2026 the same two as push notifications, for the members who
switched them on in their profile.

Two kinds, one idempotent pass:

- **članarina**: dospijeće falls within staff's days (3 by default) → one
  reminder per plan per cycle (the ref carries the cycle's next_payment
  date, so the next paid month naturally re-arms the reminder); "Uplata
  članarine" since 15.12.2026 ("Članarina uskoro ističe" until then).
- **termini** (a reminder of its own since 5.12.2026, claimed as the
  membership's): of a plan held by termini (30.11.2026: each uplata's last
  a month) the unused ones, staff's days before their last day (7 by
  default), once a date: one that staff move on is a new date. None
  unused, none.
- **istekla** (3.12.2026, a notification alone, no email; its name since
  10.12.2026, the owner: "the 'istekla' is an okay internal name"): on the
  day a plan by the month runs out (its payment day: next_payment, or since
  9.12.2026 the day staff set after it, Membership.pay_day), that the 7 days
  to dospijeće have begun and until when it still books (the owner: "a push
  notification on the day their sub runs out telling them they are in their
  grace period"), once per plan per cycle, at the membership reminders'
  hours.
- **termin**: booked, live sessions happening TOMORROW → one mail per client per
  day listing them (each session is claimed individually, so a booking made
  after today's run still gets picked up by tomorrow morning's).
- **nedjelja** (5.12.2026, a notification alone): on Sundays from the hour
  staff set, "book your termini for the coming week" to every member with a
  gym plan running, but one who has a termin booked in it already (staff's
  choice), once a Sunday (its ref the coming Monday).

Since 5.12.2026 staff switch them on and off on Poruke → Obavijesti
(db.push_settings; the owner: "a section in the "poruke" tab where Amir can
turn on/control the automated push notifications"): each reminder's
notification and, the same evening, its email (the owner: "I feel like that
will be too much spam"), the membership's and the termini's days, the
Sunday one off until switched on, tomorrow's termin email off.

Claim-then-send against the `reminders` unique constraint makes any schedule
safe: hourly ticks, restarts, or two processes racing all collapse into one
email. A failed send releases its claim and the next run retries.

One way a reminder (5.12.2026, the owner's yes to "a member with
notifications on gets only the notification"): a member with a device gets
the notification of a reminder whose notification is on, and no email of
it; every other member its email, while that is on. Each way has its claim
('termin' the email, 'p:termin' the notification), and the one that went
claims the other's too: a member who switches notifications on or off
after one went is not told again the other way. A notification that no
device took hands its claim back, and a device its push service no longer
knows is forgotten, so the next pass emails him instead. A notification is
sent to every device of the member's and counts once any has taken it.
The notifications go without email configured too; one member's failure
stops nothing.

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
from .models import PAY_PLANS, PLAN_LABELS, WEEKDAYS, WEEKDAYS_SHORT, plural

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


def _memberships(days: int) -> list[Due]:
    """The plans whose dospijeće is within `days` (staff's, 5.12.2026). A
    cycle's ref is the same whatever the days, so a change of them never
    sends one twice; it is the cycle's Kraj (next_payment), so neither does
    a payment day staff move after the reminder went (9.12.2026). Since
    15.12.2026 in the member's vocabulary of the three dates (the owner:
    "the 'kraj clanarine' should be the date when the subscription ends,
    not when the end of grace period ends"): "Uplata članarine", pay
    "najkasnije do" dospijeće (until then "Članarina uskoro ističe",
    "vrijedi do" dospijeće); the email says Kraj as where the membership
    was valid until and where an uplata extends it from."""
    found = []
    for user, m in db.memberships_expiring(days):
        label = PLAN_LABELS.get(m.plan, m.plan)
        found.append(Due(
            user.id, f"{m.plan}:{m.next_payment.isoformat()}",
            lambda user=user, m=m, label=label: mailer.send_membership_reminder(
                user.email, label, m.dospijece, plan=m.plan, next_payment=m.next_payment, name=user.name,
                sex=user.sex),
            {"title": "Uplata članarine", "body": f"{label}: uplati najkasnije do {m.dospijece:%-d.%-m.%Y.}",
             "url": f"/uplata/{m.plan}" if m.plan in PAY_PLANS else "/moja-clanarina",
             "tag": f"clanarina-{m.plan}"}))
    return found


def _slots(days: int) -> list[Due]:
    """The bought termini whose last day is within `days` (staff's, 7 by
    default). Their ref is told apart from the membership's (the same
    claims): a plan is held one way at a time, but its reminders are kept."""
    found = []
    for user, m, until, n in db.slots_expiring(days):
        label = PLAN_LABELS.get(m.plan, m.plan)
        found.append(Due(
            user.id, f"{m.plan}:termini:{until.isoformat()}",
            lambda user=user, label=label, n=n, until=until: mailer.send_slots_reminder(
                user.email, label, n, until, name=user.name, sex=user.sex),
            {"title": "Termini uskoro istječu",
             "body": f"{label}: još {n} {plural(n, 'termin', 'termina', 'termina')}, do {until:%-d.%-m.%Y.}",
             "url": "/raspored", "tag": f"termini-{m.plan}"}))
    return found


def _grace(today) -> list[tuple[int, str, dict]]:
    """The notifications of the plans whose grace week begins today, on
    their payment day (since 9.12.2026 the day staff may set after Kraj:
    db.memberships_entering_grace): (whose, the ref, the message). Its ref
    carries the cycle's next_payment, as the membership reminder's does: a
    plan paid and lapsed again is a new one. Its title true from Kraj on
    (the membership "vrijedi do" Kraj); since 15.12.2026 its body says the
    last day to pay as every member's text does, "najkasnije do" dospijeće,
    then that he books and trains until then ("Uplati na vrijeme." with no
    day until then)."""
    found = []
    for user, m in db.memberships_entering_grace(today):
        label = PLAN_LABELS.get(m.plan, m.plan)
        found.append((user.id, f"{m.plan}:{m.next_payment.isoformat()}", {
            "title": "Članarina je istekla",
            "body": f"{label}: uplati najkasnije do {m.dospijece:%-d.%-m.%Y.} Do tada još možeš trenirati i rezervirati.",
            "url": f"/uplata/{m.plan}" if m.plan in PAY_PLANS else "/moja-clanarina", "tag": f"istekla-{m.plan}"}))
    return found


def run_once(now: datetime | None = None, force: bool = False) -> dict[str, int]:
    """One reminder pass; returns counts for logs/tests ("clanarina" the
    emails of the membership and of the termini, "termin" tomorrow's,
    "push" the notifications). No emails without email configured
    (claiming with a dead mailer would eat every reminder and send none),
    no notifications with nobody's device; each kind as staff set it
    (db.push_settings), one way a member. By the Zagreb clock (`now`, the
    moment it is now by default; a test gives one): nothing from QUIET_FROM
    to QUIET_UNTIL, the membership's and the termini's reminders (the grace
    week's notification among them) from MEMBERSHIP_FROM, tomorrow's
    termini (tomorrow of `now`'s day) from TERMIN_FROM. `force`
    (scripts/send_reminders.py) sends them whatever the hour."""
    counts = {"clanarina": 0, "termin": 0, "push": 0, "failed": 0}
    now = (now or datetime.now(config.TZ)).astimezone(config.TZ)
    if not force and (now.hour >= QUIET_FROM or now.hour < QUIET_UNTIL):
        return counts
    mail, devices = config.email_enabled(), db.push_devices()
    if not mail and not devices:
        return counts
    cfg = db.push_settings()
    ways = lambda push_on, email_on: (push_on and bool(devices), email_on and mail)   # noqa: E731
    if force or now.hour >= MEMBERSHIP_FROM:
        for find, days, (push_on, email_on) in (
                (_memberships, cfg.expiring_days, ways(cfg.expiring_on, cfg.expiring_email_on)),
                (_slots, cfg.slots_days, ways(cfg.slots_on, cfg.slots_email_on))):
            if push_on or email_on:
                _reminders(find(days), push_on, email_on, devices, counts)
        if cfg.grace_on and devices:
            for uid, ref, message in _grace(now.date()):
                refs = _claim(uid, "p:istekla", [ref], devices)
                if refs:
                    _deliver(uid, "p:istekla", refs, devices[uid], message, TTL_MEMBERSHIP, counts)
    push_on, email_on = ways(cfg.termin_on, cfg.termin_email_on)
    if (force or now.hour >= TERMIN_FROM) and (push_on or email_on):
        _termini(db.bookings_on(now.date() + timedelta(days=1)), push_on, email_on, devices, counts)
    if cfg.sunday_on and devices and now.weekday() == 6 and (force or now.hour >= cfg.sunday_hour):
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


def _by_user(tomorrow: list) -> dict[int, tuple]:
    """Tomorrow's bookings, each member's: the member and his termini."""
    found: dict[int, tuple] = {}
    for user, sess in tomorrow:
        found.setdefault(user.id, (user, []))[1].append(sess)
    return found


def _reminders(dues: list[Due], push_on: bool, email_on: bool, devices: dict[int, list],
               counts: dict[str, int]) -> None:
    """The membership's or the termini's reminders, each one way (the
    module's docstring): its notification to a member with a device while
    it is on, else its email while that is on."""
    for due in dues:
        if push_on and due.user_id in devices:
            refs = _claim(due.user_id, "p:clanarina", [due.ref], devices)
            if refs:
                _deliver(due.user_id, "p:clanarina", refs, devices[due.user_id], due.push, TTL_MEMBERSHIP, counts,
                         also="clanarina")
        elif email_on and db.claim_reminder(due.user_id, "clanarina", due.ref):
            if due.email():
                counts["clanarina"] += 1
                db.claim_reminder(due.user_id, "p:clanarina", due.ref)
            else:
                db.release_reminder(due.user_id, "clanarina", due.ref)
                counts["failed"] += 1


def _termini(tomorrow: list, push_on: bool, email_on: bool, devices: dict[int, list], counts: dict[str, int]) -> None:
    """Tomorrow's booked termini, one reminder a member listing them, one
    way as _reminders (each termin claimed on its own, so one booked after
    a pass is told by the next)."""
    for uid, (user, sessions) in _by_user(tomorrow).items():
        if push_on and uid in devices:
            refs = _claim(uid, "p:termin", [str(s.id) for s in sessions], devices)
            if refs:
                lines = [f"{s.title[:60]}, {_when(s)}" for s in sessions if str(s.id) in refs]
                _deliver(uid, "p:termin", refs, devices[uid], {
                    "title": "Sutra imaš trening", "body": "\n".join(lines[:8]), "url": "/raspored",
                    "tag": "termin"}, TTL_TERMIN, counts, also="termin")
        elif email_on:
            claimed = [s for s in sessions if db.claim_reminder(uid, "termin", str(s.id))]
            if not claimed:
                continue
            if mailer.send_termin_reminder(user.email, [(s.title, _when(s)) for s in claimed], name=user.name,
                                           sex=user.sex):
                counts["termin"] += 1
                for s in claimed:
                    db.claim_reminder(uid, "p:termin", str(s.id))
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


# ---------- a termin staff put a member on, removed or brought back (15.12.2026) ----------
#
# The owner (15.12.2026), of a termin removed for one date: booked members
# get a notification ("Yes, notification"); and a member staff put on a
# termin still ahead ("Dodaj člana") is told so. No reminder of a date: each
# goes once, when staff change the termin, from the route's background task
# after its answer, to the members the write itself named (db.Removed: two
# staff at once, one changes the termin and its members are told, the other
# changes nothing), so nothing is claimed, and a send that failed is a log
# line, not tried again. A removal or a return: each member ONE notification
# to his devices and ONE email (a day closed: his termini of that day in
# both); the add a notification alone. Their words are code, as the
# reminders' are; the termin's title is the trainer's text.

def termin_line(title: str, starts_at: datetime) -> str:
    """A termin as these say it: "Grupni trening, srijeda 16.12. u 18:00."."""
    at = starts_at.astimezone(config.TZ)
    return f"{title[:60]}, {WEEKDAYS[at.weekday()]} {at:%-d.%-m.} u {at:%H:%M}."


def _day_url(starts_at: datetime) -> str:
    """Where a tap on one of these opens: the raspored's month on that day
    (its termini under it)."""
    return f"/raspored?view=month&day={starts_at.astimezone(config.TZ).date().isoformat()}"


def tell_added(user_id: int, session_id: int, title: str, starts_at: datetime) -> None:
    """A member staff booked on a termin still ahead ("Dodaj člana",
    db.add_ahead): a notification to his devices, "Novi termin u tvom
    rasporedu", the termin's line, its tag the termin's (a later word of the
    same termin takes its place); none without a device. Never raises."""
    devices = db.push_devices_of(user_id)
    if not devices:
        return
    try:
        notify(devices, {"title": "Novi termin u tvom rasporedu", "body": termin_line(title, starts_at),
                         "url": _day_url(starts_at), "tag": f"termin-{session_id}"}, TTL_MEMBERSHIP)
    except Exception as e:                               # noqa: BLE001 — a notification never fails the add
        print(f"[push] {type(e).__name__}")


def tell_changed(told: dict[int, list[tuple[int, str, datetime]]], removed: bool, tag: str) -> None:
    """Termini removed for their date (`removed`; one, or a day closed) or
    brought back: each member of `told` (db.Removed.told: his termini among
    them, by start) ONE notification to his devices (the email's heading,
    mailer.changed_words, his termini's lines, `tag`: the termin's, or the
    day's) and ONE email (mailer.send_termini_changed) while his address is
    confirmed. One member's failure stops nothing; never raises."""
    users = db.users_by_id(told)
    for uid, termini in told.items():
        user = users.get(uid)
        if user is None:
            continue
        devices = db.push_devices_of(uid)
        if devices:
            try:
                notify(devices, {"title": mailer.changed_words(len(termini), removed),
                                 "body": "\n".join(termin_line(title, at) for _, title, at in termini[:8]),
                                 "url": _day_url(termini[0][2]), "tag": tag}, TTL_MEMBERSHIP)
            except Exception as e:                       # noqa: BLE001 — one member never stops the rest
                print(f"[push] {type(e).__name__}")
        if user.email_verified:
            try:
                mailer.send_termini_changed(user.email, [(title, _when_at(at)) for _, title, at in termini], removed,
                                            name=user.name, sex=user.sex)
            except Exception as e:                       # noqa: BLE001
                print(f"[mail] {type(e).__name__}")


def _when_at(starts_at: datetime) -> str:
    """_when's words for a start: "uto 1.12. 18:00"."""
    at = starts_at.astimezone(config.TZ)
    return f"{WEEKDAYS_SHORT[at.weekday()]} {at:%-d.%-m. %H:%M}"


def _claim(uid: int, kind: str, refs: list[str], devices: dict[int, list]) -> list[str]:
    """The refs this pass may notify `uid` of: none without a device (his
    claims stay free for when he has one)."""
    return [ref for ref in refs if db.claim_reminder(uid, kind, ref)] if uid in devices else []


def _deliver(uid: int, kind: str, refs: list[str], devices: list, message: dict, ttl: int,
             counts: dict[str, int], also: str | None = None) -> None:
    """Notify of the claimed `refs`; when no device took it, hand them back.
    Taken, the email's claims too (`also`, its kind): the reminder went."""
    try:
        taken = notify(devices, message, ttl)
    except Exception as e:                               # noqa: BLE001 — one member never stops the rest
        print(f"[push] {type(e).__name__}")
        taken = False
    for ref in refs:
        if not taken:
            db.release_reminder(uid, kind, ref)
        elif also:
            db.claim_reminder(uid, also, ref)
    counts["push" if taken else "failed"] += 1
