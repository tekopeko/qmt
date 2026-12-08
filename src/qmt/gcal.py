"""A member's booked termini as the events of his Google Calendar, and what
to change there to make it so.

8.12.2026, docs/booking.md's "His termini in his own calendar". The owner,
who added the first step's link to Google Calendar and booked three termini
that were not there ("I booked 3 slots but still not there": Google reads a
link when it wants, up to a day later), had expected "do the users then need
to just click this toggle somewhere and allow the app to add events to their
calendar"; then "Lets start with step B then". So the app writes into a
calendar of its own in his Google account, one way only, the app to Google:
one approval, and every booking, cancellation and change of a termin is
there within seconds. The same day the link went (the owner: "I prefer
google only, remove it completely"): its module, kalendar.py, with it, and
what the events still use of it is here (Termin, one_line, _address,
TIMEZONE).

Pure: no database, no request, no clock. gcal_sync.py reads his termini and
the texts and hands them here; google.py talks to Google.

- An event's id is OURS and the same at every write (event_id): "qmt" and
  the termin's id in base 32hex (Google's rule for an id a client gives:
  the letters a to v and the digits, 5 to 1024 characters), ten digits, so
  writing a termin twice is one event and no id is stored. An event whose
  id has another shape is not the app's (one he added by hand): never
  touched.
- Each event says of a termin its title, its start and end (Europe/Zagreb's
  time, the end its start plus its minutes counted in UTC), the studio's
  address (none when the slot is empty) and the line about the app with the
  raspored's address; each text one line. Nothing of the member.
- What to change (diff) is decided by state, not by a queue: the termini he
  should have against what the calendar holds now. Missing: inserted. One
  that differs in its title, start, end, address or line, or that is not
  confirmed: written back as the app has it (an event he moved or renamed
  by hand comes back). One of the app's that should not be there: deleted,
  but never one that starts before `since` (today's start: his past termini
  stay in his calendar as they were). So a write the app missed heals at
  the next sync.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

TIMEZONE = "Europe/Zagreb"
ZONE = ZoneInfo(TIMEZONE)
PREFIX = "qmt"
DIGITS = 10                      # 32 ** 10, about 10 ** 15: every termin's id there will ever be
_B32HEX = "0123456789abcdefghijklmnopqrstuv"
_OURS = re.compile(rf"{PREFIX}[0-9a-v]{{{DIGITS}}}")


@dataclass(frozen=True)
class Termin:
    """One booked termin as an event needs it: the session's id, its title
    as the raspored shows it, its start (aware) and its minutes."""

    id: int
    title: str
    starts_at: datetime
    minutes: int


# every control character but the tab and the line feed, which one_line
# makes a space with the rest of the whitespace
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def one_line(text: str) -> str:
    """A text as one line: its whitespace, line breaks too, one space
    between words, no control character (an event's title, address and
    line carry none)."""
    return " ".join(_CONTROL.sub(" ", text or "").split())


def _address(base_url: str, path: str) -> str:
    """An address of the app's (config.PUBLIC_BASE_URL, its own path kept
    before `path`): "https://qmtraining.eu/raspored"."""
    parts = urlsplit(base_url)
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}{path}"


def event_id(session_id: int) -> str:
    """The event's id of a termin: PREFIX and its id in base 32hex, DIGITS
    digits ("qmt000000001c" for termin 44). A termin's id is a positive
    number: anything else is a ValueError, never an id Google would refuse."""
    if isinstance(session_id, bool) or not isinstance(session_id, int) or not 0 < session_id < 32 ** DIGITS:
        raise ValueError("a termin's id")
    digits, n = [], session_id
    while n:
        n, r = divmod(n, 32)
        digits.append(_B32HEX[r])
    return PREFIX + "".join(reversed(digits)).rjust(DIGITS, "0")


def is_ours(value) -> bool:
    """Whether an event's id is one event_id makes."""
    return isinstance(value, str) and _OURS.fullmatch(value) is not None


def _local(moment: datetime) -> str:
    """An aware moment as Zagreb's wall clock with its offset, to the second
    (RFC 3339: "2026-12-09T18:00:00+01:00"; Google keeps and lists seconds,
    so a fraction would differ from what it gives back at every sync). A
    naive one is refused: whose clock it was is unknown."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("an aware time is needed")
    return moment.astimezone(ZONE).replace(microsecond=0).isoformat()


def event(t: Termin, *, base_url: str, location: str, description: str) -> dict:
    """The event of termin `t` as the Calendar API takes it: its id
    (event_id), "summary" its title, "start" and "end" ("dateTime" with
    Zagreb's offset and "timeZone" Europe/Zagreb; the end its start plus
    its minutes counted in UTC, true across the clock's changes), "location"
    `location` (left out when empty), "description" `description` and the
    raspored's address after it (one line), "status" confirmed (which also
    brings back an event Google holds as deleted). Each text one line
    (one_line), nothing of the member. A naive start is refused
    (ValueError), before astimezone could guess its clock."""
    if t.starts_at.tzinfo is None or t.starts_at.utcoffset() is None:
        raise ValueError("an aware time is needed")
    end = t.starts_at.astimezone(timezone.utc) + timedelta(minutes=t.minutes)
    body = {"id": event_id(t.id), "summary": one_line(t.title),
            "start": {"dateTime": _local(t.starts_at), "timeZone": TIMEZONE},
            "end": {"dateTime": _local(end), "timeZone": TIMEZONE},
            "description": one_line(f"{one_line(description)} {_address(base_url, '/raspored')}"),
            "status": "confirmed"}
    where = one_line(location)
    if where:
        body["location"] = where
    return body


def moment(when) -> datetime | None:
    """An event's "start" or "end" as Google gives it, as an aware moment:
    its "dateTime" (RFC 3339; a "Z" read as UTC; one with no offset read in
    its "timeZone"), or an all-day one's "date" from that day's start in
    Zagreb. None for anything unreadable."""
    if not isinstance(when, dict):
        return None
    raw = when.get("dateTime")
    if isinstance(raw, str):
        try:
            found = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw)
        except ValueError:
            return None
        if found.tzinfo is None:
            try:
                found = found.replace(tzinfo=ZoneInfo(when.get("timeZone") or TIMEZONE))
            except (ValueError, KeyError, TypeError):
                return None
        return found
    raw = when.get("date")
    if isinstance(raw, str):
        try:
            day = date.fromisoformat(raw)
        except ValueError:
            return None
        return datetime(day.year, day.month, day.day, tzinfo=ZONE)
    return None


def _differs(wanted: dict, there: dict) -> bool:
    """Whether the event in the calendar is not the termin's as the app
    writes it: its title, start, end (as moments: Google may write them in
    another offset), address, line, or a status other than confirmed. What
    else he set on it (a colour, a reminder of his own) is his."""
    if (there.get("summary") or "") != wanted["summary"] or (there.get("location") or "") != wanted.get("location", ""):
        return True
    if (there.get("description") or "") != wanted["description"] or there.get("status", "confirmed") != "confirmed":
        return True
    if "date" in (there.get("start") or {}) or "date" in (there.get("end") or {}):
        return True                                       # made an all-day event by hand
    return (moment(there.get("start")) != moment(wanted["start"])
            or moment(there.get("end")) != moment(wanted["end"]))


@dataclass(frozen=True)
class Changes:
    """What to change in his calendar: the events to insert and to write
    back as wholes (events.update), and the ids to delete."""

    insert: tuple[dict, ...] = ()
    update: tuple[dict, ...] = ()
    delete: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.insert or self.update or self.delete)


def diff(wanted: list[dict], have: list[dict], since: datetime) -> Changes:
    """What makes `have` (his calendar's events as events.list gives them,
    from `since` on) hold `wanted` (the events of his termini that start at
    `since` or later, each event()'s): each one missing inserted, each one
    there that differs (_differs) written back, and each of the app's ids
    (is_ours) there that is not wanted deleted, unless it starts before
    `since` (his past, never touched) or its start cannot be read. An event
    with another id is his own: not looked at. A deleted one ("cancelled",
    which a list shows only when asked) is not there. In `wanted`'s order,
    the deletions in `have`'s."""
    there: dict[str, dict] = {}
    for e in have:
        eid = e.get("id") if isinstance(e, dict) else None
        if is_ours(eid) and e.get("status") != "cancelled":
            there[eid] = e
    mine = {body["id"]: body for body in wanted}
    insert = tuple(body for eid, body in mine.items() if eid not in there)
    update = tuple(body for eid, body in mine.items() if eid in there and _differs(body, there[eid]))
    delete = []
    for eid, e in there.items():
        starts = moment(e.get("start"))
        if eid not in mine and starts is not None and starts >= since:
            delete.append(eid)
    return Changes(insert, update, tuple(delete))
