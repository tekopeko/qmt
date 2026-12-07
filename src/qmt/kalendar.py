"""A member's booked termini as a calendar his calendar app subscribes to.

7.12.2026. The owner: "can we plan out an implementation to sync the google
calendar with our "raspored" so that clients who logged in via gmail can have
synced calendars?" Of the two steps offered, a private link every calendar
app can subscribe to (Google, iPhone, Outlook) and a direct Google
connection: "A first, B later, yes"; "It goes in now"; a link with the whole
timetable for the trainer: "No need". So one way, the app to the calendar,
a member's own bookings alone: nothing a calendar does comes back.

This writes the calendar, RFC 5545's iCalendar text, that GET
/kalendar/<token>.ics answers (app.py), and the profile's three ways to it.
Pure, as uplatnica.py and push.py are: no database, no request, no clock.
The route reads his termini and the texts (copy slots) and hands them here as
plain values. What is in the feed is his termini alone, each its title, its
time, the studio's address and a line about the app: nothing of him, no name,
no email, no plan, nothing of the karton (docs/booking.md).

The format, as calendar apps read it:
- every line ends in CRLF, and one longer than 75 octets is folded (3.1):
  cut at 75 octets, each further piece on a line of its own after one space,
  never inside a character (č, ć, š, ž, đ are two octets in UTF-8);
- a TEXT value escapes the backslash, the semicolon, the comma and a line
  break (3.3.11); the texts here are one line each (one_line), and carry no
  control character;
- every time is UTC ("…Z", 3.3.5's second form): a termin's start, and its
  end its start plus its minutes counted in UTC, so both hold across the
  clock's change in March and October with no VTIMEZONE (an aware time plus
  a timedelta counts the wall's clock: an hour off across a change);
- each termin one VEVENT, its UID the session's and the member's, the same
  at every read, so a calendar updates the event in place; a termin no
  longer in the feed (his booking dropped, or the trainer cancelled it) is
  dropped at the calendar's next read;
- REFRESH-INTERVAL (RFC 7986) and X-PUBLISHED-TTL ask for a read every hour;
  Google takes its own time (the profile's hint says so);
- no VALARM: the reminders are the app's own (docs/booking.md, Reminders).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlsplit

PRODID = "-//QMT//Raspored//HR"
TIMEZONE = "Europe/Zagreb"
# how often a calendar is asked to read the feed again (a DURATION)
TTL = "PT1H"
# the feed holds every termin he has booked ahead and those of the last
# PAST_DAYS days (the brief of 7.12.2026: "from 60 days back to as far
# ahead as he has booked")
PAST_DAYS = 60
# a content line's octets, its CRLF not counted, before it is folded (3.1)
LINE_OCTETS = 75


@dataclass(frozen=True)
class Termin:
    """One booked termin as the feed needs it: the session's id, its title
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
    between words, no control character (a feed's line must carry none)."""
    return " ".join(_CONTROL.sub(" ", text or "").split())


def escape(text: str) -> str:
    """A TEXT value (3.3.11): the backslash, the semicolon and the comma
    escaped, a line break written \\n. The backslash first, so no escape is
    escaped twice."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold(line: str) -> str:
    """A content line folded at LINE_OCTETS octets (3.1): each further piece
    on a line of its own after one space (the space is that line's first
    octet), and no cut inside a character: a cut that falls on a UTF-8
    continuation octet (10xxxxxx) moves back to the character's first."""
    raw = line.encode("utf-8")
    pieces, start, room = [], 0, LINE_OCTETS
    while len(raw) - start > room:
        cut = start + room
        while raw[cut] & 0xC0 == 0x80:
            cut -= 1
        pieces.append(raw[start:cut])
        start, room = cut, LINE_OCTETS - 1
    pieces.append(raw[start:])
    return b"\r\n ".join(pieces).decode("utf-8")


def utc(moment: datetime) -> str:
    """A moment as a UTC DATE-TIME (3.3.5, its second form),
    "20261207T170000Z". Never a naive time: whose clock it was is unknown."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("an aware time is needed")
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _address(base_url: str, path: str) -> str:
    """An address of the app's (config.PUBLIC_BASE_URL, its own path kept
    before `path`): "https://qmtraining.eu/raspored"."""
    parts = urlsplit(base_url)
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}{path}"


def links(base_url: str, token: str) -> dict[str, str]:
    """The profile's ways to a member's feed, by the app's address and his
    token: "https", the address itself (the one "Kopiraj link" copies);
    "webcal", the same with the scheme calendar apps subscribe by (an
    iPhone or a Mac offers to subscribe to it); "google", Google Calendar's
    page that adds a calendar by its address (cid: the webcal address,
    URL-encoded)."""
    https = _address(base_url, f"/kalendar/{token}.ics")
    webcal = "webcal" + https[https.index("://"):]
    return {"https": https, "webcal": webcal,
            "google": "https://calendar.google.com/calendar/r?cid=" + quote(webcal, safe="")}


def feed(termini, *, user_id: int, base_url: str, name: str, location: str, description: str,
         now: datetime) -> str:
    """The calendar of `termini` (Termin, in their order), every line folded
    and ended in CRLF. `name` is the calendar's (X-WR-CALNAME); each termin
    is a VEVENT: UID "termin-<session id>-<user id>@<the app's host>",
    DTSTAMP `now`, DTSTART and DTEND in UTC, SUMMARY its title, LOCATION
    `location` (none when empty), DESCRIPTION `description` and the
    raspored's address after it (one line), URL the raspored. Nothing else
    of the member: `user_id` is in the UID alone, where it keeps one
    member's event apart from another's of the same termin."""
    host = urlsplit(base_url).hostname or "localhost"
    raspored = _address(base_url, "/raspored")
    where, about = one_line(location), one_line(f"{one_line(description)} {raspored}")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
             f"X-WR-CALNAME:{escape(one_line(name))}", f"X-WR-TIMEZONE:{TIMEZONE}",
             f"REFRESH-INTERVAL;VALUE=DURATION:{TTL}", f"X-PUBLISHED-TTL:{TTL}"]
    stamp = utc(now)
    for t in termini:
        begin = utc(t.starts_at)                     # a naive start raises here, before astimezone guesses
        end = utc(t.starts_at.astimezone(timezone.utc) + timedelta(minutes=t.minutes))
        lines += ["BEGIN:VEVENT", f"UID:termin-{t.id}-{user_id}@{host}", f"DTSTAMP:{stamp}",
                  f"DTSTART:{begin}", f"DTEND:{end}", f"SUMMARY:{escape(one_line(t.title))}"]
        if where:
            lines.append(f"LOCATION:{escape(where)}")
        lines += [f"DESCRIPTION:{escape(about)}", f"URL:{raspored}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "".join(fold(line) + "\r\n" for line in lines)
