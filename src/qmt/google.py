"""Logging in with Google: the only file that talks to Google.

7.12.2026. The owner: "I would implement google prijava now as well, yes".
The Google Cloud project and its OAuth client are his: its id and secret are
config's (GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, the box's env file), and the
one redirect address registered for it at Google is PUBLIC_BASE_URL +
REDIRECT_PATH. Without both values the feature is dormant (config.google_login).

OpenID Connect's authorization-code flow, server side, as Google's own
documentation describes it (developers.google.com/identity/openid-connect):
app.py sends the browser to Google's page (auth_url) with a `state`, kept in
the session (no other site can finish a sign-in in it), and a `nonce`, which
Google writes into the token it issues; Google sends the browser back to the
redirect address with a code; exchange() trades the code for the tokens at
Google's token endpoint; claims() reads the id_token and checks it.

The id_token's signature is not verified, on purpose: the token comes
straight from Google's token endpoint, over TLS, as the answer to a request
our client secret authenticated, never through the browser. Google's
documentation says so of exactly this flow: "Normally, it is critical that
you validate an ID token before you use it, but since you are communicating
directly with Google over an intermediary-free HTTPS channel and using your
client secret to authenticate yourself to Google, you can be confident that
the token you receive really comes from Google and is valid." Its claims are
checked all the same (claims). So no Google SDK and no JWT library: httpx,
which the app has, and the standard library.

Since 8.12.2026 it also writes a member's booked termini into his own Google
Calendar (the owner: "Lets start with step B then"; gcal_sync.py decides
what and when, gcal.py what the events are). The consent has a page of its
own (calendar_auth_url): one Calendar scope, the narrowest, CALENDAR_SCOPE
("calendar.app.created": the app makes a secondary calendar of its own in
his Google account and sees and changes only that calendar and its events;
his other calendars it cannot read), with a refresh token; it comes back to
the same address as the login. Then the code traded for its tokens
(exchange_calendar), an access token from the refresh token (refresh), the
refresh token revoked (revoke), and the Calendar API's calls the sync needs:
a calendar made and deleted, its events listed, inserted, updated, deleted.
Google's reference (developers.google.com/workspace/calendar/api/v3/
reference, read 8.12.2026) lists calendar.app.created in the Authorization
of each of them: calendars.insert, .get, .delete; events.list, .insert,
.update, .patch, .delete.

It calls Google's three hosts alone (HOSTS), over https, on no port of its
own, following no redirect, each request within a few seconds (_send, the
one function that sends one). Nothing here prints or logs the client's id
or secret, a code or a token: a failure is a GoogleError (a TokenError from
the exchange, a ClaimsError from the token's claims, a CalendarError of one
of its kinds from the calendar's calls) whose words say what failed, never a
value, and the callers log its type, and at most these words.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote, urlencode, urlsplit

from . import config

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
# the only hosts this module may call, over https (AUTH_ENDPOINT is the
# browser's, which the app only redirects to): the token endpoint and the
# revocation's, and since 8.12.2026 the Calendar API's
HOSTS = ("accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com")
REDIRECT_PATH = "/prijava/google/povratak"
SCOPE = "openid email profile"
# an id_token's issuer (Google's documentation: "Always https://accounts.google.com
# or accounts.google.com for Google ID tokens")
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
TIMEOUT = 8                      # seconds, for the token endpoint's answer
SUB_MAX = 64                     # a subject's characters: users.google_sub's column (Google's are 21 digits)

# the member's Google Calendar (8.12.2026): the one Calendar scope the app
# asks for (Google's words on its consent page: "Make secondary Google
# calendars, and see, create, change, and delete events on them"; the
# owner's Cloud console lists it under "Your non-sensitive scopes", with no
# verification required, on 8.12.2026: never widen it, a wider calendar
# scope needs Google's review), the API, the revocation's endpoint, and how
# long one of these calls may take (a sync never waits longer on one: a
# booking never waits on any)
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.app.created"
CALENDAR_API = "https://www.googleapis.com/calendar/v3"
REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
CALENDAR_TIMEOUT = 5             # seconds
# calendars.insert alone waits longer (11.12.2026). Google takes longer to
# MAKE a calendar than to do anything else with one: 5.6, 6.3, 7.2 and 7.5
# seconds measured on production that day. Within CALENDAR_TIMEOUT the answer
# of four members' first sync was never read, so the calendar's id was never
# stored and every pass asked for another calendar, which Google very likely
# made each time it did not refuse (it let two an hour through and answered
# 403 to the rest). A calendar has no id of the app's own, unlike an event,
# so a making whose answer is lost cannot be found again or taken back: the
# answer must be read (gcal_sync._make holds back the next try too).
CALENDAR_MAKE_TIMEOUT = 30       # seconds
CALENDAR_TIMEZONE = "Europe/Zagreb"
LIST_MAX = 2500                  # events a page of events.list (Google's largest)
LIST_PAGES = 20                  # pages read at most: 50,000 events, far past a member's termini


class GoogleError(Exception):
    """A call to Google that did not succeed (a sign-in, since 8.12.2026
    the calendar's too): its words say what failed, never a value (no
    secret, no code, no token)."""


class TokenError(GoogleError):
    """The code was not traded for an id_token: no answer, another status
    than 200, or an answer without one."""


class ClaimsError(GoogleError):
    """The id_token is no token of this sign-in: unreadable, or a claim
    refused (claims)."""


class CalendarError(GoogleError):
    """A call for the member's calendar (the refresh, the revocation, the
    Calendar API) that did not succeed, for any other reason than its kinds
    below: its words say which status came back, never a value."""


class AccessRevoked(CalendarError):
    """Google refused the refresh token ("invalid_grant"): the member took
    the access away in his Google account (or it expired). It never comes
    back by itself: the connection is broken until he connects again."""


class NotFound(CalendarError):
    """404 or 410: no such calendar (he deleted it in Google) or event."""


class Conflict(CalendarError):
    """409: an event of that id is in the calendar already. Google keeps a
    deleted event as "cancelled", so an id the app made once and he deleted
    answers this to an insert."""


class Unavailable(CalendarError):
    """No answer in time, no connection, 429 or a 5xx: it may work at the
    next pass."""


class NoAnswer(Unavailable):
    """No answer at all (a timeout, no connection). Unlike a status it does
    not say whether Google did what was asked: for a call that is not
    repeatable (calendars.insert) the caller must not simply ask again."""


def redirect_uri() -> str:
    """Where Google sends the browser back: the one address registered for
    the client at Google, PUBLIC_BASE_URL + REDIRECT_PATH."""
    return config.PUBLIC_BASE_URL + REDIRECT_PATH


def auth_url(state: str, nonce: str) -> str:
    """Google's page that asks the browser's user to sign in (or pick one of
    his Google accounts: prompt=select_account), for our client, asking for
    his id, his verified address and his name (openid email profile), back
    to redirect_uri with a code and `state`; `nonce` comes back inside the
    id_token."""
    params = {"response_type": "code", "client_id": config.GOOGLE_CLIENT_ID, "redirect_uri": redirect_uri(),
              "scope": SCOPE, "state": state, "nonce": nonce, "prompt": "select_account"}
    return AUTH_ENDPOINT + "?" + urlencode(params, quote_via=quote)


def calendar_auth_url(state: str, nonce: str) -> str:
    """Google's page that asks the member to let the app write his termini
    into his Google Calendar (8.12.2026): our client, his id and address
    (openid email: which Google account he connects, shown to him), the one
    Calendar scope (CALENDAR_SCOPE), a refresh token (access_type=offline,
    and prompt=consent, so Google gives one at every consent, not only the
    first; with select_account, so one signed in to several Google accounts
    picks whose calendar it is), the scopes he gave the client before kept
    with it (include_granted_scopes), back to the login's own redirect_uri
    with a code and `state`; `nonce` comes back inside the id_token. No
    language is forced (no hl): Google's page speaks the browser's."""
    params = {"response_type": "code", "client_id": config.GOOGLE_CLIENT_ID, "redirect_uri": redirect_uri(),
              "scope": f"openid email {CALENDAR_SCOPE}", "state": state, "nonce": nonce,
              "access_type": "offline", "prompt": "consent select_account", "include_granted_scopes": "true"}
    return AUTH_ENDPOINT + "?" + urlencode(params, quote_via=quote)


def _send(method: str, url: str, *, form: dict | None = None, body: dict | None = None, params: dict | None = None,
          token: str | None = None, timeout: float = TIMEOUT) -> tuple[int, bytes]:
    """The one function that sends a request to Google (8.12.2026; _post's
    alone until then): to one of HOSTS, over https, on no port of its own,
    following no redirect, within `timeout` seconds; a form (`form`) or JSON
    (`body`), the query's `params`, an access token as the bearer
    (`token`). (The status, the body.) The suite never lets it out
    (tests/conftest.py refuses it; tests/test_gcal.py puts an in-memory
    calendar in its place)."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in HOSTS or parts.port is not None:
        raise GoogleError("not one of Google's hosts")
    import httpx

    headers = {"Accept": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    with httpx.Client(follow_redirects=False, timeout=timeout) as client:
        answer = client.request(method, url, data=form, json=body, params=params, headers=headers)
        return answer.status_code, answer.content


def _post(url: str, data: dict[str, str]) -> tuple[int, bytes]:
    """A form posted to one of HOSTS over https, no redirect followed; (the
    status, the body): the sign-in's request (since 8.12.2026 _send sends
    it). tests/test_google.py refuses it, and puts exchange's place."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in HOSTS:
        raise TokenError("not one of Google's hosts")
    return _send("POST", url, form=data, timeout=TIMEOUT)


def _trade(code: str) -> dict:
    """The code Google sent the browser back with, traded at the token
    endpoint (our client's id and secret authenticate the request): its
    answer, which holds an id_token. TokenError for anything else, its
    words never a value."""
    data = {"grant_type": "authorization_code", "code": code, "client_id": config.GOOGLE_CLIENT_ID,
            "client_secret": config.GOOGLE_CLIENT_SECRET, "redirect_uri": redirect_uri()}
    try:
        status, body = _post(TOKEN_ENDPOINT, data)
    except TokenError:
        raise
    except Exception as e:                               # noqa: BLE001 — a timeout, a refused connection
        raise TokenError(f"no answer ({type(e).__name__})") from None
    if status != 200:
        raise TokenError(f"the token endpoint answered {status}")
    try:
        answer = json.loads(body)
        token = answer["id_token"]
    except (ValueError, KeyError, TypeError):
        raise TokenError("no id_token in the answer") from None
    if not isinstance(token, str) or not token:
        raise TokenError("no id_token in the answer")
    return answer


def exchange(code: str) -> str:
    """The sign-in's code traded for its tokens (_trade): the id_token."""
    return _trade(code)["id_token"]


@dataclass(frozen=True)
class Grant:
    """What the calendar's consent gave (exchange_calendar): the id_token
    (whose Google account: claims), the refresh token ("" for none) and the
    scopes Google granted (the member may untick the calendar's on Google's
    page). The access token that came with them is not kept: every sync
    asks for its own (refresh)."""

    id_token: str
    refresh_token: str
    scopes: frozenset[str]

    def __repr__(self) -> str:                           # never a token in a log or a traceback
        return f"Grant(scopes={sorted(self.scopes)!r}, refresh_token={'yes' if self.refresh_token else 'no'})"


def exchange_calendar(code: str) -> Grant:
    """The calendar's code traded for its tokens (_trade, as a sign-in's):
    the Grant. TokenError as a sign-in's exchange."""
    answer = _trade(code)
    refresh_token = answer.get("refresh_token")
    scope = answer.get("scope")
    return Grant(answer["id_token"], refresh_token if isinstance(refresh_token, str) else "",
                 frozenset(scope.split()) if isinstance(scope, str) else frozenset())


def _json_object(raw: bytes) -> dict:
    """An answer's body read as a JSON object; {} for anything else."""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _reason(raw: bytes) -> str:
    """Google's own word for why the Calendar API refused, in brackets
    after a space (error.errors[0].reason: " (rateLimitExceeded)",
    " (insufficientPermissions)"), "" when the answer has none. A word of
    letters alone, 40 at most: it names Google's rule, never a value
    (11.12.2026: the log said "403" for two and a half days, which was
    Google refusing to make more calendars, and nothing said so)."""
    errors = (_json_object(raw).get("error") or {}) if raw else {}
    first = (errors.get("errors") or [None])[0] if isinstance(errors, dict) else None
    reason = first.get("reason") if isinstance(first, dict) else None
    if isinstance(reason, str) and reason.isascii() and reason.isalpha() and len(reason) <= 40:
        return f" ({reason})"
    return ""


def _calendar_send(method: str, url: str, *, timeout: float = CALENDAR_TIMEOUT, **kwargs) -> tuple[int, bytes]:
    """_send for the calendar's calls, within `timeout` seconds
    (CALENDAR_TIMEOUT; the making of a calendar its own longer one): a
    timeout, a refused connection, any failure to get an answer is NoAnswer
    (an Unavailable; its words the failure's type alone)."""
    try:
        return _send(method, url, timeout=timeout, **kwargs)
    except GoogleError:
        raise
    except Exception as e:                               # noqa: BLE001 — a timeout, a refused connection
        raise NoAnswer(f"no answer ({type(e).__name__})") from None


def refresh(refresh_token: str) -> str:
    """An access token for the calendar's calls (good for an hour; kept for
    one sync alone, never stored), from the member's refresh token and our
    client's id and secret. AccessRevoked when Google answers
    "invalid_grant" (the access taken away); Unavailable as _calendar_send
    says, and for 429 or a 5xx; CalendarError for anything else."""
    data = {"grant_type": "refresh_token", "refresh_token": refresh_token,
            "client_id": config.GOOGLE_CLIENT_ID, "client_secret": config.GOOGLE_CLIENT_SECRET}
    status, raw = _calendar_send("POST", TOKEN_ENDPOINT, form=data)
    answer = _json_object(raw)
    if status == 200:
        token = answer.get("access_token")
        if isinstance(token, str) and token:
            return token
        raise CalendarError("no access_token in the answer")
    if status in (400, 401) and answer.get("error") == "invalid_grant":
        raise AccessRevoked("invalid_grant")
    if status == 429 or status >= 500:
        raise Unavailable(f"the token endpoint answered {status}")
    raise CalendarError(f"the token endpoint answered {status}")


def revoke(token: str) -> None:
    """The member's access revoked at Google (his refresh token: the whole
    grant goes with it), as Google's revocation endpoint takes it.
    Unavailable as _calendar_send says; CalendarError for any status but
    200 (a token already revoked answers 400)."""
    status, _ = _calendar_send("POST", REVOKE_ENDPOINT, form={"token": token})
    if status != 200:
        raise CalendarError(f"the revocation answered {status}")


def _api(method: str, path: str, access: str, *, body: dict | None = None, params: dict | None = None,
         timeout: float = CALENDAR_TIMEOUT):
    """One call of the Calendar API (`path` under CALENDAR_API, its ids
    already quoted), with the access token, within `timeout` seconds: the
    answer's JSON, None for an empty one. NotFound (404, 410), Conflict
    (409), Unavailable (429, a 5xx; no answer: its NoAnswer), else
    CalendarError, each saying the status and, for a refusal, Google's word
    for its reason (_reason), never a value."""
    status, raw = _calendar_send(method, CALENDAR_API + path, body=body, params=params, token=access, timeout=timeout)
    if 200 <= status < 300:
        if not raw:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            raise CalendarError("an answer that is no JSON") from None
    if status in (404, 410):
        raise NotFound(f"the calendar API answered {status}")
    if status == 409:
        raise Conflict("the calendar API answered 409")
    if status == 429 or status >= 500:
        raise Unavailable(f"the calendar API answered {status}{_reason(raw)}")
    raise CalendarError(f"the calendar API answered {status}{_reason(raw)}")


def _part_of(value: str) -> str:
    """A calendar's or an event's id as a path's part (a calendar's holds
    an "@")."""
    return quote(value, safe="")


def calendar_insert(access: str, name: str) -> str:
    """calendars.insert: a secondary calendar of the app's in his Google
    account, named `name`, in Europe/Zagreb's time: its id. Within
    CALENDAR_MAKE_TIMEOUT, the one call with a longer wait (the constant's
    comment says why). NoAnswer: a calendar may have been made all the same,
    and nothing can find it (the app's scope lists no calendars)."""
    made = _api("POST", "/calendars", access, body={"summary": name, "timeZone": CALENDAR_TIMEZONE},
                timeout=CALENDAR_MAKE_TIMEOUT)
    calendar_id = made.get("id") if isinstance(made, dict) else None
    if not isinstance(calendar_id, str) or not calendar_id:
        raise CalendarError("no calendar id in the answer")
    return calendar_id


def calendar_delete(access: str, calendar_id: str) -> None:
    """calendars.delete: the app's calendar and every event in it."""
    _api("DELETE", f"/calendars/{_part_of(calendar_id)}", access)


def events_list(access: str, calendar_id: str, time_min: datetime) -> list[dict]:
    """events.list: the calendar's events that end after `time_min`
    (Google's timeMin bounds an event's end), none deleted, every page
    (LIST_PAGES at most: more is a CalendarError). NotFound when the
    calendar is gone."""
    items: list[dict] = []
    page_token = None
    for _ in range(LIST_PAGES):
        params = {"timeMin": time_min.isoformat(), "maxResults": str(LIST_MAX), "showDeleted": "false"}
        if page_token:
            params["pageToken"] = page_token
        page = _api("GET", f"/calendars/{_part_of(calendar_id)}/events", access, params=params)
        if not isinstance(page, dict):
            raise CalendarError("a list that is no object")
        items += [e for e in page.get("items") or [] if isinstance(e, dict)]
        page_token = page.get("nextPageToken")
        if not isinstance(page_token, str) or not page_token:
            return items
    raise CalendarError("more pages than LIST_PAGES")


def event_insert(access: str, calendar_id: str, event: dict) -> None:
    """events.insert: `event` (its id the app's own, gcal.event_id)."""
    _api("POST", f"/calendars/{_part_of(calendar_id)}/events", access, body=event)


def event_update(access: str, calendar_id: str, event_id: str, event: dict) -> None:
    """events.update: the event replaced by `event` as a whole, a deleted
    one ("cancelled") confirmed again with it."""
    _api("PUT", f"/calendars/{_part_of(calendar_id)}/events/{_part_of(event_id)}", access, body=event)


def event_delete(access: str, calendar_id: str, event_id: str) -> None:
    """events.delete."""
    _api("DELETE", f"/calendars/{_part_of(calendar_id)}/events/{_part_of(event_id)}", access)


def _part(text: str) -> dict:
    """One base64url part of a token, read as the JSON object it holds."""
    data = json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def _text(value) -> str:
    """A claim that should be a text: stripped, "" for anything else."""
    return value.strip() if isinstance(value, str) else ""


def claims(id_token: str, nonce: str, now: datetime) -> dict[str, str]:
    """The id_token's payload (the signature not verified: the module's
    docstring says why), checked: `iss` Google's (ISSUERS), `aud` our
    client's id, `exp` after `now`, `nonce` the one this sign-in sent, `sub`
    a text of SUB_MAX characters at most, `email` there and `email_verified`
    true (the JSON true or the text "true"). Anything else: ClaimsError,
    which names the claim, never its value. {"sub", "email" (stripped and
    lower-cased, as the app keeps an address), "given_name", "family_name"
    ("" for none)}."""
    try:
        _header, payload, _signature = id_token.split(".")
        data = _part(payload)
    except (ValueError, TypeError, AttributeError, binascii.Error, UnicodeDecodeError):
        raise ClaimsError("unreadable") from None
    if data.get("iss") not in ISSUERS:
        raise ClaimsError("iss")
    if not config.GOOGLE_CLIENT_ID or data.get("aud") != config.GOOGLE_CLIENT_ID:
        raise ClaimsError("aud")
    exp = data.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or exp <= now.timestamp():
        raise ClaimsError("exp")
    said = data.get("nonce")
    if not isinstance(said, str) or not nonce or not hmac.compare_digest(said.encode(), nonce.encode()):
        raise ClaimsError("nonce")
    sub = data.get("sub")
    if not isinstance(sub, str) or not sub.strip() or len(sub) > SUB_MAX:
        raise ClaimsError("sub")
    email = _text(data.get("email")).lower()
    if not email:
        raise ClaimsError("email")
    if data.get("email_verified") not in (True, "true"):
        raise ClaimsError("email_verified")
    return {"sub": sub, "email": email, "given_name": _text(data.get("given_name")),
            "family_name": _text(data.get("family_name"))}
