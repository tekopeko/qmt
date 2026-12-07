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

It calls Google's two hosts alone (HOSTS), over https, following no
redirect. Nothing here prints or logs the client's id or secret, a code or a
token: a failure is a GoogleError (a TokenError from the exchange, a
ClaimsError from the token's claims) whose words say what failed, never a
value, and app.py logs its type alone.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
from datetime import datetime
from urllib.parse import quote, urlencode, urlsplit

from . import config

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
# the only hosts this module may call, over https (AUTH_ENDPOINT is the
# browser's, which the app only redirects to)
HOSTS = ("accounts.google.com", "oauth2.googleapis.com")
REDIRECT_PATH = "/prijava/google/povratak"
SCOPE = "openid email profile"
# an id_token's issuer (Google's documentation: "Always https://accounts.google.com
# or accounts.google.com for Google ID tokens")
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
TIMEOUT = 8                      # seconds, for the token endpoint's answer
SUB_MAX = 64                     # a subject's characters: users.google_sub's column (Google's are 21 digits)


class GoogleError(Exception):
    """A sign-in with Google that did not succeed: its words say what
    failed, never a value (no secret, no code, no token)."""


class TokenError(GoogleError):
    """The code was not traded for an id_token: no answer, another status
    than 200, or an answer without one."""


class ClaimsError(GoogleError):
    """The id_token is no token of this sign-in: unreadable, or a claim
    refused (claims)."""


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


def _post(url: str, data: dict[str, str]) -> tuple[int, bytes]:
    """The one request this module makes: a form posted to one of HOSTS
    over https, no redirect followed; (the status, the body). The suite
    never lets it out (tests/test_google.py refuses it, and puts exchange's
    place)."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in HOSTS:
        raise TokenError("not one of Google's hosts")
    import httpx

    with httpx.Client(follow_redirects=False, timeout=TIMEOUT) as client:
        answer = client.post(url, data=data, headers={"Accept": "application/json"})
        return answer.status_code, answer.content


def exchange(code: str) -> str:
    """The code Google sent the browser back with, traded at the token
    endpoint for the tokens (our client's id and secret authenticate the
    request): the id_token. TokenError for anything else, its words never a
    value."""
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
        token = json.loads(body)["id_token"]
    except (ValueError, KeyError, TypeError):
        raise TokenError("no id_token in the answer") from None
    if not isinstance(token, str) or not token:
        raise TokenError("no id_token in the answer")
    return token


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
