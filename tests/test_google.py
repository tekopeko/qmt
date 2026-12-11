"""Logging in with Google (7.12.2026, the owner: "I would implement google
prijava now as well, yes").

Google is never called: google._post refuses (no request leaves the suite)
and google.exchange is replaced, its id_tokens built here by hand
(header.payload.signature, any signature: google.claims does not verify it,
its docstring says why). The feature is dormant in the suite (conftest blanks
both values) and switched on here by setting config's.

What is held: dormant without both values (no button, the routes 404); the
redirect to Google and its state bound to the session; every failure of the
answer one sentence, nobody signed in, the log saying the kind alone; whose
account it is (the subject's; the address's, a verified one keeping its
password, an unverified one losing it; another Google account's refused);
a new address by the sign-up's own rules in each mode, the completion page
asking what /signup asks, the account it makes, two posts at once; the
pending identity's 15 minutes; `next`; staff and the owner; an account with
no password on /login, the reset and the profile; the account deleted; the
migration; google.py's own checks; in a browser, the button on a phone.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import pathlib
import re
import threading
import time
from datetime import date, datetime, timedelta
from html import unescape
from urllib.parse import parse_qsl, quote, unquote, urlsplit

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import inspect as sa_inspect, text as sa_text
from sqlalchemy.exc import IntegrityError

from qmt import auth, config, copy, db, google, mailer
from qmt.models import Base, User
from qmt.web import app as web
from qmt.web.app import app

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8130    # test_copy's server is 8111, the others' 8112 to 8129
CLIENT_ID = "1234-test.apps.googleusercontent.com"
FAILED = copy.SLOTS["auth.google.failed"].default
SUB = "108374651209847561234"


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


@pytest.fixture(autouse=True)
def _no_request_leaves(monkeypatch):
    """No test reaches Google: its one request refused."""
    def refused(url, data):
        raise AssertionError("the suite calls no Google")

    monkeypatch.setattr(google, "_post", refused)
    yield


@pytest.fixture
def on(monkeypatch):
    """The feature switched on: the client's two values set."""
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setattr(config, "GOOGLE_CLIENT_SECRET", "test-secret-value")
    yield


@pytest.fixture
def notices(monkeypatch):
    """The owner's "new member" emails and any verification email, recorded."""
    sent = {"new": [], "verify": []}
    monkeypatch.setattr(mailer, "send_new_user_notice", lambda owner, email, name: sent["new"].append(email) or True)
    monkeypatch.setattr(mailer, "send_verification_email", lambda *a, **k: sent["verify"].append(a[0]) or True)
    return sent


def make_user(email: str, first: str = "", is_trainer: bool = False, plans: tuple[str, ...] = (),
              verified: bool = True, password: str = "lozinka123") -> int:
    first = first or email.split("@")[0]
    u = db.create_user(email, first, auth.hash_password(password))
    if verified:
        db.mark_email_verified(email)
    db.update_profile(u.id, first, "Test", date(1990, 1, 1), "")
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def user(uid: int) -> User:
    with db.session_scope() as s:
        return s.get(User, uid)


def location(r) -> str:
    return unquote(r.headers["location"]).replace("+", " ")


def who_is_in(c: TestClient) -> str | None:
    """The account a client's session is in, by its email; None for a guest."""
    page = c.get("/profil", follow_redirects=False)
    if page.status_code != 200:
        return None
    return re.search(r'<p class="mail">([^<]+)</p>', page.text).group(1)


def b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def id_token(nonce: str, **claims) -> str:
    """An id_token as Google's token endpoint would give it, its signature
    any bytes. Every claim a sign-in needs, `claims` over them (None: left out)."""
    payload = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": SUB, "email": "ivan@test.local",
               "email_verified": True, "nonce": nonce, "given_name": "Ivan", "family_name": "Horvat",
               "iat": int(time.time()), "exp": int(time.time()) + 3600}
    payload.update(claims)
    payload = {k: v for k, v in payload.items() if v is not None}
    return f"{b64({'alg': 'RS256', 'kid': 'x', 'typ': 'JWT'})}.{b64(payload)}.c2lnbmF0dXJl"


def start(c: TestClient, nxt: str | None = None) -> dict[str, str]:
    """GET /prijava/google: Google's address, its parameters."""
    r = c.get("/prijava/google" + (f"?next={quote(nxt, safe='')}" if nxt is not None else ""), follow_redirects=False)
    assert r.status_code == 303, r.status_code
    assert r.headers["location"].startswith(google.AUTH_ENDPOINT + "?")
    return dict(parse_qsl(urlsplit(r.headers["location"]).query))


def answer(c: TestClient, monkeypatch, q: dict[str, str], **claims):
    """Google's answer to the sign-in `q` started: the code traded for a token
    of `claims` (its nonce the one sent, unless given)."""
    token = id_token(claims.pop("nonce", q["nonce"]), **claims)
    monkeypatch.setattr(google, "exchange", lambda code: token)
    return c.get(f"/prijava/google/povratak?code=4%2F0Ab-code&state={q['state']}", follow_redirects=False)


def sign_in(c: TestClient, monkeypatch, nxt: str | None = None, **claims):
    return answer(c, monkeypatch, start(c, nxt), **claims)


def session_of(c: TestClient) -> dict:
    from itsdangerous import TimestampSigner

    raw = c.cookies.get("session")
    if not raw:
        return {}
    return json.loads(base64.b64decode(TimestampSigner(str(config.SECRET_KEY)).unsign(raw.encode())))


# ---------- dormant ----------

def test_dormant_without_both_values_no_button_and_the_routes_404(monkeypatch):
    """The suite's own environment has neither; with one alone it stays off.
    Off: no "Nastavi s Googleom" on /login, /signup nor the window, and every
    route of it a 404, its page's."""
    assert os.environ["GOOGLE_CLIENT_ID"] == os.environ["GOOGLE_CLIENT_SECRET"] == ""
    assert (config.GOOGLE_CLIENT_ID, config.GOOGLE_CLIENT_SECRET) == ("", "") and config.google_login() is False
    for one in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
        monkeypatch.setattr(config, one, "set")
        assert config.google_login() is False
        monkeypatch.setattr(config, one, "")
    guest = TestClient(app)
    for path in ("/login", "/signup", "/"):
        page = guest.get(path).text
        assert 'class="g-btn"' not in page and "/prijava/google" not in page, path
    for path in ("/prijava/google", "/prijava/google/povratak?code=x&state=y", "/prijava/google/dovrsi"):
        r = guest.get(path, follow_redirects=False)
        assert r.status_code == 404 and "Stranica ne postoji." in r.text, path
    assert guest.post("/prijava/google/dovrsi", data={"sex": "m"}, follow_redirects=False).status_code == 404


def test_the_button_on_the_login_its_window_and_the_signup(on):
    """On: under the login's form on /login (to `next`), in the window on
    every guest page (to that page), and on /signup while a sign-up may be
    made; the word "ili" over it, Google's gradient G (its 20px view of
    Google's own button SVG), its words a slot. The page's button and the
    window's stand in one document on /login and /signup: the G's ids (its
    mask, its clip, its seven blurs) are each use's own, and no id of the
    page repeats. Closed sign-up: /signup offers none."""
    guest = TestClient(app)
    login = guest.get("/login?next=/raspored").text
    assert login.count('<a class="g-btn" href="/prijava/google?next=/raspored">') == 1
    assert '<div class="g-or"><span class="t">ili</span></div>' in login
    assert '<span class="t">Nastavi s Googleom</span>' in login
    assert login.count('<svg class="g-mark" viewBox="10 10 20 20" width="20" height="20"') == 2
    assert 'style="background:conic-gradient(from 90deg,' in login and 'fill="#FF5B8B"' in login
    landing = guest.get("/").text
    window = landing.split('<dialog id="authDlg"', 1)[1].split("</dialog>", 1)[0]
    assert '<a class="g-btn" href="/prijava/google?next=/">' in window
    assert 'google.href = "/prijava/google?next=" + encodeURIComponent(next.value)' in landing
    signup = guest.get("/signup").text
    assert signup.count('<a class="g-btn" href="/prijava/google">') == 1
    for page, uses in ((login, ("p", "w")), (signup, ("s", "w")), (landing, ("w",))):
        ids = re.findall(r'\sid="([^"]+)"', page)
        assert len(ids) == len(set(ids)), [i for i in ids if ids.count(i) > 1]
        assert {i for i in ids if re.fullmatch(r"g[a-z]\d", i)} == {f"g{u}{n}" for u in uses for n in range(9)}
        for use in uses:
            assert page.count(f'url(#g{use}0)') == 1 and page.count(f'url(#g{use}2)') == 1


def test_signup_closed_offers_no_button_there(on, monkeypatch):
    monkeypatch.setattr(config, "signup_mode", lambda: "closed")
    page = TestClient(app).get("/signup").text
    assert 'class="g-btn"' not in page.split('<dialog id="authDlg"', 1)[0]


# ---------- the way to Google and back ----------

def test_the_redirect_carries_googles_parameters_and_a_state_bound_to_the_session(on):
    """Google's page with the code flow, our client, the one redirect
    address, openid email profile, select_account, a state and a nonce of
    their own (43 characters each), kept in the session with `next` and the
    time; a second start makes new ones."""
    c = TestClient(app)
    q = start(c, "/raspored")
    assert {k: q[k] for k in ("response_type", "client_id", "redirect_uri", "scope", "prompt")} == {
        "response_type": "code", "client_id": CLIENT_ID,
        "redirect_uri": config.PUBLIC_BASE_URL + "/prijava/google/povratak",
        "scope": "openid email profile", "prompt": "select_account"}
    assert len(q["state"]) == len(q["nonce"]) == 43 and q["state"] != q["nonce"]
    flow = session_of(c)["g_flow"]
    assert (flow["state"], flow["nonce"], flow["next"]) == (q["state"], q["nonce"], "/raspored")
    again = start(c)
    assert again["state"] != q["state"] and session_of(c)["g_flow"]["state"] == again["state"]


def test_every_failed_answer_is_one_sentence_and_signs_nobody_in(on, monkeypatch, capsys):
    """A wrong, missing or replayed state, Google's own error, no code, a
    code the token endpoint does not trade, and each claim refused: the one
    failure sentence on /login, nobody signed in, the session's sign-in used
    up, and the log says the kind of failure, never a value."""
    make_user("ivan@test.local")
    cases = {
        "wrong state": dict(state="x" * 43),
        "no state": dict(state=""),
        "google's error": dict(error="access_denied"),
        "no code": dict(code=""),
        "iss": dict(claims={"iss": "https://evil.example"}),
        "aud": dict(claims={"aud": "someone-else.apps.googleusercontent.com"}),
        "aud list": dict(claims={"aud": [CLIENT_ID]}),
        "exp": dict(claims={"exp": int(time.time()) - 5}),
        "nonce": dict(claims={"nonce": "not-the-one-sent"}),
        "email_verified false": dict(claims={"email_verified": False}),
        "email_verified text": dict(claims={"email_verified": "false"}),
        "email_verified missing": dict(claims={"email_verified": None}),
        "no email": dict(claims={"email": None}),
        "no sub": dict(claims={"sub": None}),
        "a long sub": dict(claims={"sub": "9" * 65}),
    }
    for what, case in cases.items():
        c = TestClient(app)
        q = start(c)
        token = id_token(case.get("claims", {}).pop("nonce", q["nonce"]), **case.get("claims", {}))
        monkeypatch.setattr(google, "exchange", lambda code, token=token: token)
        params = {"code": case.get("code", "4/0Ab-code"), "state": case.get("state", q["state"])}
        if "error" in case:
            params["error"] = case["error"]
        r = c.get("/prijava/google/povratak", params=params, follow_redirects=False)
        assert r.status_code == 303 and location(r) == f"/login?error={FAILED}", what
        assert who_is_in(c) is None and "g_flow" not in session_of(c), what
    # the exchange failing, a token that is no token
    for what, broken in (("exchange", None), ("garbage", "not.a-token")):
        c = TestClient(app)
        q = start(c)

        def trade(code, broken=broken):
            if broken is None:
                raise google.TokenError("the token endpoint answered 400")
            return broken

        monkeypatch.setattr(google, "exchange", trade)
        r = c.get(f"/prijava/google/povratak?code=c0de&state={q['state']}", follow_redirects=False)
        assert location(r) == f"/login?error={FAILED}" and who_is_in(c) is None, what
    # replayed: the same answer a second time, after a good one
    c = TestClient(app)
    q = start(c)
    assert answer(c, monkeypatch, q).headers["location"] == "/"
    c.post("/logout")
    r = c.get(f"/prijava/google/povratak?code=c0de&state={q['state']}", follow_redirects=False)
    assert location(r) == f"/login?error={FAILED}" and who_is_in(c) is None
    printed = capsys.readouterr().out
    lines = [line for line in printed.splitlines() if line.startswith("[google]")]
    assert lines and all(re.fullmatch(r"\[google\] sign-in failed: \w+", line) for line in lines), lines
    for secret in ("c0de", "4/0Ab-code", "test-secret-value", "ivan@test.local", q["state"], SUB):
        assert secret not in printed, secret


def test_a_state_older_than_ten_minutes_fails(on, monkeypatch):
    make_user("ivan@test.local")
    c = TestClient(app)
    q = start(c)
    later = time.time() + web.GOOGLE_FLOW_SECONDS + 5
    monkeypatch.setattr(web, "_clock", lambda: later)
    r = answer(c, monkeypatch, q)
    assert location(r) == f"/login?error={FAILED}" and who_is_in(c) is None


def test_the_starts_from_one_address_are_counted(on):
    """auth.GOOGLE_STARTS_ADDR (60) in 15 minutes from one address, then the
    failure sentence and no state kept."""
    c = TestClient(app)
    for _ in range(auth.GOOGLE_STARTS_ADDR):
        start(c)
    r = c.get("/prijava/google", follow_redirects=False)
    assert location(r) == f"/login?error={FAILED}"


# ---------- whose account ----------

def test_rule_1_the_account_of_the_google_subject(on, monkeypatch, notices):
    """The account linked to the subject signs in, whatever address Google
    says now (a Google account's address may change); no notice."""
    uid = make_user("ivan@test.local")
    with db.session_scope() as s:
        s.get(User, uid).google_sub = SUB
    c = TestClient(app)
    r = sign_in(c, monkeypatch, email="ivan.novi@gmail.com")
    assert r.headers["location"] == "/" and who_is_in(c) == "ivan@test.local"
    assert notices["new"] == []
    assert r.cookies.get(auth.KNOWN_COOKIE) or c.cookies.get(auth.KNOWN_COOKIE)        # what a login records


def test_rule_2_a_verified_account_is_linked_and_keeps_its_password(on, monkeypatch, notices):
    uid = make_user("ivan@test.local")
    before = user(uid).password_hash
    c = TestClient(app)
    r = sign_in(c, monkeypatch, email="Ivan@Test.local")
    assert r.headers["location"] == "/" and who_is_in(c) == "ivan@test.local"
    u = user(uid)
    assert (u.google_sub, u.password_hash, u.email_verified) == (SUB, before, True) and notices["new"] == []
    other = TestClient(app)
    assert other.post("/login", data={"email": "ivan@test.local", "password": "lozinka123"},
                      follow_redirects=False).headers["location"] == "/"


def test_rule_2_an_unverified_account_is_verified_and_loses_the_password_set_for_it(on, monkeypatch, notices):
    """Someone signed up a member's address with his own password and never
    verified it: Google has verified the address, so the account is hers,
    its password cancelled (the stranger's no longer logs in; nor would a
    session of it, its marker the old password's), the owner told of a new
    member."""
    uid = make_user("ana@test.local", verified=False, password="strancev-pass")
    c = TestClient(app)
    r = sign_in(c, monkeypatch, sub="2" * 21, email="ana@test.local")
    assert r.headers["location"] == "/" and who_is_in(c) == "ana@test.local"
    u = user(uid)
    assert (u.email_verified, u.password_hash, u.google_sub) == (True, None, "2" * 21)
    assert notices["new"] == ["ana@test.local"] and notices["verify"] == []
    r = TestClient(app).post("/login", data={"email": "ana@test.local", "password": "strancev-pass"},
                             follow_redirects=False)
    assert location(r).startswith("/login?error=Pogrešan email ili lozinka.")


def test_rule_2_refuses_an_account_linked_to_another_google_account(on, monkeypatch):
    uid = make_user("ivan@test.local")
    with db.session_scope() as s:
        s.get(User, uid).google_sub = "1" * 21
    c = TestClient(app)
    r = sign_in(c, monkeypatch, sub="3" * 21, email="ivan@test.local")
    assert location(r) == f"/login?error={FAILED}" and who_is_in(c) is None
    assert user(uid).google_sub == "1" * 21


@pytest.mark.parametrize("mode, email, where", [
    ("closed", "ivan@test.local", "/signup"),
    ("invite", "neznanac@test.local", "/signup?error=Registracija je samo uz poziv trenera."),
    ("invite", "ivan@test.local", "/prijava/google/dovrsi"),
    ("open", "neznanac@test.local", "/prijava/google/dovrsi"),
])
def test_rule_3_a_new_address_by_the_signups_own_rules(on, monkeypatch, mode, email, where):
    """No account: /signup's rules, its own answers (closed: its page, which
    says so; invite: ALLOWED_EMAILS alone, its sentence); let in, the
    completion page, nothing made yet."""
    monkeypatch.setattr(config, "signup_mode", lambda: mode)
    c = TestClient(app)
    r = sign_in(c, monkeypatch, email=email)
    assert location(r) == where and who_is_in(c) is None
    assert db.get_user_by_email(email) is None
    assert ("g_pending" in session_of(c)) == (where == "/prijava/google/dovrsi")


def test_the_completion_page_asks_what_the_signup_asks_and_makes_the_account(on, monkeypatch, notices):
    """Its page: "Prijavljuješ se Google računom <email>.", the names as
    Google gave them, "Spol" required, the sign-up's button and its line on
    the legal pages, no email field, no password. Sent without "Spol":
    db.NO_SEX; a name past 120 characters: the sign-up's sentence. Then the
    account: verified, linked, no password, his names and sex; the owner
    told, no verification email; signed in where a confirmed sign-up lands
    (no date of birth yet: the profile's first step)."""
    c = TestClient(app)
    assert location(sign_in(c, monkeypatch, email="ivan@test.local")) == "/prijava/google/dovrsi"
    page = unescape(c.get("/prijava/google/dovrsi").text)
    assert '<span class="t">Prijavljuješ se Google računom</span> <strong>ivan@test.local</strong>.' in page
    assert 'name="name" autocomplete="given-name" maxlength="120" value="Ivan"' in page
    assert 'name="last_name" autocomplete="family-name" maxlength="120" value="Horvat"' in page
    assert '<select id="g-sex" name="sex" required>' in page and "Otvori račun" in page
    assert 'href="/uvjeti-koristenja"' in page and 'href="/privatnost"' in page
    main = page.split("<main", 1)[1].split("</main>", 1)[0]
    assert 'type="password"' not in main and 'name="email"' not in main
    r = c.post("/prijava/google/dovrsi", data={"name": "Ivan", "last_name": "Horvat"}, follow_redirects=False)
    assert location(r) == f"/prijava/google/dovrsi?error={db.NO_SEX}"
    r = c.post("/prijava/google/dovrsi", data={"name": "x" * 121, "sex": "m"}, follow_redirects=False)
    assert location(r) == "/prijava/google/dovrsi?error=Najviše 120 znakova."
    # a name with a link or markup in it (10.12.2026, auth.name_ok): the sign-up's sentence
    for names in ({"name": "<b>Ivo</b>", "last_name": "Horvat"}, {"name": "Ivo", "last_name": "www.x.example"}):
        r = c.post("/prijava/google/dovrsi", data=dict(names, sex="m"), follow_redirects=False)
        assert location(r) == "/prijava/google/dovrsi?error=Ime i prezime ne mogu sadržavati poveznicu ni znakove < i >."
    assert db.get_user_by_email("ivan@test.local") is None
    r = c.post("/prijava/google/dovrsi", data={"name": "Ivo", "last_name": "Horvat", "sex": "m"}, follow_redirects=False)
    assert r.headers["location"] == "/profil?dopuni=1" and who_is_in(c) == "ivan@test.local"
    u = db.get_user_by_email("ivan@test.local")
    assert (u.email_verified, u.google_sub, u.password_hash, u.name, u.last_name, u.sex, u.is_trainer) == (
        True, SUB, None, "Ivo", "Horvat", "m", False)
    assert notices["new"] == ["ivan@test.local"] and notices["verify"] == []
    assert "g_pending" not in session_of(c)


def test_the_completion_rechecks_the_signups_rules(on, monkeypatch):
    """Closed meanwhile: /signup, the identity dropped, nothing made."""
    c = TestClient(app)
    sign_in(c, monkeypatch, email="ivan@test.local")
    monkeypatch.setattr(config, "signup_mode", lambda: "closed")
    r = c.post("/prijava/google/dovrsi", data={"sex": "f"}, follow_redirects=False)
    assert location(r) == "/signup" and db.get_user_by_email("ivan@test.local") is None
    assert "g_pending" not in session_of(c)


def test_two_posts_at_once_make_one_account(on, monkeypatch, notices):
    """The same completion sent twice (a second tab, a double tap past the
    page's guard): one account, the second post signed in to it; and two
    accounts made at once in the database: one, the other refused."""
    c = TestClient(app)
    sign_in(c, monkeypatch, email="ivan@test.local")
    twin = TestClient(app)
    twin.cookies.update(c.cookies)
    first = c.post("/prijava/google/dovrsi", data={"sex": "m"}, follow_redirects=False)
    second = twin.post("/prijava/google/dovrsi", data={"sex": "m"}, follow_redirects=False)
    assert first.headers["location"] == second.headers["location"] == "/profil?dopuni=1"
    assert who_is_in(c) == who_is_in(twin) == "ivan@test.local"
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT count(*) FROM users")).scalar() == 1
    assert notices["new"] == ["ivan@test.local"]
    made, refused = [], []
    go = threading.Barrier(2)

    def create(n):
        go.wait()
        try:
            made.append(db.create_google_user("ana@test.local", "7" * 21, "Ana", "", "f"))
        except IntegrityError:
            refused.append(n)

    threads = [threading.Thread(target=create, args=(n,)) for n in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert len(made) == len(refused) == 1


def test_the_pending_identity_lasts_15_minutes(on, monkeypatch):
    c = TestClient(app)
    sign_in(c, monkeypatch, email="ivan@test.local")
    later = time.time() + web.GOOGLE_PENDING_SECONDS + 5
    monkeypatch.setattr(web, "_clock", lambda: later)
    assert location(c.get("/prijava/google/dovrsi", follow_redirects=False)) == f"/login?error={FAILED}"
    r = c.post("/prijava/google/dovrsi", data={"sex": "m"}, follow_redirects=False)
    assert location(r) == f"/login?error={FAILED}" and db.get_user_by_email("ivan@test.local") is None


def test_next_is_kept_and_an_outside_one_dropped(on, monkeypatch):
    make_user("ivan@test.local")
    for asked, lands in (("/raspored?view=week", "/raspored?view=week"), ("https://evil.example/x", "/"),
                         ("//evil.example", "/"), ("/\\evil.example", "/")):
        c = TestClient(app)
        assert sign_in(c, monkeypatch, asked).headers["location"] == lands, asked


def test_staff_and_the_owner_sign_in_with_google(on, monkeypatch):
    """Google has verified the address: the owner (OWNER_EMAIL) and a
    trainer sign in as POST /login signs them in, in the admin view."""
    make_user("trener@test.local")
    make_user("coach@test.local", is_trainer=True)
    for n, email in enumerate(("trener@test.local", "coach@test.local")):
        c = TestClient(app)
        r = sign_in(c, monkeypatch, sub=str(n) * 21, email=email)
        assert r.headers["location"] == "/" and who_is_in(c) == email and session_of(c)["view"] == "admin"


def test_staff_acting_as_a_member_who_sign_in_with_google_end_the_view(on, monkeypatch):
    """As the login page does: the sign-in is a new identity, the view as a
    member ends with the old one."""
    make_user("trener@test.local")
    ivan = make_user("ivan@test.local")
    c = TestClient(app)
    c.post("/login", data={"email": "trener@test.local", "password": "lozinka123"})
    c.post(f"/kao/{ivan}")
    assert session_of(c)["as_user_id"] == ivan
    r = sign_in(c, monkeypatch, sub="5" * 21, email="trener@test.local")
    assert r.headers["location"] == "/" and "as_user_id" not in session_of(c)
    assert who_is_in(c) == "trener@test.local"


def test_an_account_without_a_password(on, monkeypatch):
    """Made by Google: /login refuses any password as a wrong one, the
    profile says how he sets one, "Zaboravljena lozinka" sets it (and then
    the profile says nothing of it)."""
    c = TestClient(app)
    sign_in(c, monkeypatch, email="ivan@test.local")
    c.post("/prijava/google/dovrsi", data={"sex": "m"})
    note = copy.SLOTS["profil.account.google"].default
    assert note in unescape(c.get("/profil").text)
    for password in ("x", "lozinka123", "x" * 8):
        r = TestClient(app).post("/login", data={"email": "ivan@test.local", "password": password},
                                 follow_redirects=False)
        assert location(r).startswith("/login?error=Pogrešan email ili lozinka."), password
    u = db.get_user_by_email("ivan@test.local")
    token = auth.make_reset_token(u.email, u.password_hash)
    r = TestClient(app).post("/reset", data={"token": token, "password": "nova-lozinka"}, follow_redirects=False)
    assert location(r) == "/login?ok=Lozinka je promijenjena — prijavi se."
    r = TestClient(app).post("/login", data={"email": "ivan@test.local", "password": "nova-lozinka"},
                             follow_redirects=False)
    assert r.headers["location"] in ("/", "/profil?dopuni=1")
    assert note not in unescape(c.post("/login", data={"email": "ivan@test.local", "password": "nova-lozinka"}).text)


def test_a_deleted_account_takes_its_google_link_with_it(on, monkeypatch):
    make_user("trener@test.local")
    ivan = make_user("ivan@test.local")
    with db.session_scope() as s:
        s.get(User, ivan).google_sub = SUB
    t = TestClient(app)
    t.post("/login", data={"email": "trener@test.local", "password": "lozinka123"})
    t.post(f"/korisnici/{ivan}/obrisi", data={"potvrda": "OBRIŠI"})
    assert db.get_user(ivan) is None
    c = TestClient(app)
    assert location(sign_in(c, monkeypatch, email="ivan@test.local")) == "/prijava/google/dovrsi"


def test_the_completion_post_is_guarded_from_another_site(on, monkeypatch):
    c = TestClient(app)
    sign_in(c, monkeypatch, email="ivan@test.local")
    r = c.post("/prijava/google/dovrsi", data={"sex": "m"}, headers={"sec-fetch-site": "cross-site"},
               follow_redirects=False)
    assert r.status_code == 403 and db.get_user_by_email("ivan@test.local") is None


def test_the_privacy_notice_says_what_google_tells(on):
    sentence = ("Ako se prijaviš Google računom, Google nam javlja tvoju e-adresu i ime i saznaje da koristiš ovu "
                "aplikaciju; tvoju Google lozinku nikad ne vidimo.")
    text = copy.SLOTS["pravno.privatnost.text"].default
    line = next(line for line in text.splitlines() if sentence in line)
    # (the paragraph began with the calendar link's sentence until the link went, 8.12.2026)
    assert line.startswith("Ako povežeš Google kalendar,") and line.endswith(sentence)
    assert sentence in unescape(TestClient(app).get("/privatnost").text)


# ---------- google.py's own checks ----------

def test_claims_reads_and_checks_the_token(on):
    """Its sub, its address lower-cased and its names; "true" as a text
    taken; each refusal a ClaimsError naming the claim, never its value."""
    now = datetime.now(config.TZ)
    got = google.claims(id_token("n0nce", email=" Ivan@Gmail.COM ", email_verified="true"), "n0nce", now)
    assert got == {"sub": SUB, "email": "ivan@gmail.com", "given_name": "Ivan", "family_name": "Horvat"}
    assert google.claims(id_token("n0nce", iss="accounts.google.com", given_name=None), "n0nce", now)["given_name"] == ""
    for bad in ({"iss": "https://accounts.google.com.evil"}, {"aud": "x"}, {"exp": int(now.timestamp())},
                {"exp": True}, {"sub": ""}, {"sub": 12}, {"email": ""}, {"email_verified": "yes"}):
        with pytest.raises(google.ClaimsError) as e:
            google.claims(id_token("n0nce", **bad), "n0nce", now)
        assert all(str(v) not in str(e.value) for v in bad.values() if v not in ("", True)), bad
    with pytest.raises(google.ClaimsError):
        google.claims(id_token("n0nce"), "another", now)
    for garbage in ("", "a.b", "a.b.c.d", "x.!!!.y", f"x.{b64(['a'])}.y"):
        with pytest.raises(google.ClaimsError):
            google.claims(garbage, "n0nce", now)


def test_exchange_posts_to_google_alone_and_fails_as_one_kind(on, monkeypatch):
    """The token endpoint over https with the code, our client's id and
    secret and the redirect address; any failure a TokenError whose words
    carry neither the code nor the secret; a host not Google's refused."""
    posted = []

    def endpoint(answer):
        def post(url, data):
            posted.append((url, data))
            if isinstance(answer, Exception):
                raise answer
            return answer
        return post

    monkeypatch.setattr(google, "_post", endpoint((200, json.dumps({"id_token": "a.b.c"}).encode())))
    assert google.exchange("4/0Ab-code") == "a.b.c"
    assert posted[0] == (google.TOKEN_ENDPOINT, {
        "grant_type": "authorization_code", "code": "4/0Ab-code", "client_id": CLIENT_ID,
        "client_secret": "test-secret-value", "redirect_uri": config.PUBLIC_BASE_URL + "/prijava/google/povratak"})
    for answer in ((400, b'{"error": "invalid_grant"}'), (200, b"{}"), (200, b"not json"),
                   httpx.ConnectTimeout("timed out")):
        monkeypatch.setattr(google, "_post", endpoint(answer))
        with pytest.raises(google.TokenError) as e:
            google.exchange("4/0Ab-code")
        assert "4/0Ab-code" not in str(e.value) and "test-secret-value" not in str(e.value)
    monkeypatch.undo()
    with pytest.raises(google.TokenError):
        google._post("https://example.com/token", {})
    with pytest.raises(google.TokenError):
        google._post("http://oauth2.googleapis.com/token", {})
    # since 8.12.2026 the Calendar API's host too (the member's Google calendar: tests/test_gcal.py)
    assert google.HOSTS == ("accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com")


# ---------- the migration ----------

def _migration(file: str):
    path = ROOT / "alembic" / "versions" / file
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(step) -> None:
    with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        step()


def test_the_migration_adds_the_subject_and_takes_it_away():
    """d52f8e1ba3c4, run on qmt_test as before it: the column as the model
    has it (64 characters, NULL), NULL on the account there, unique (two
    accounts never share one); downgrade drops it, the account staying; a
    second upgrade makes it again."""
    from alembic.autogenerate import compare_metadata

    mig = _migration("d52f8e1ba3c4_google_sub.py")
    assert (mig.revision, mig.down_revision) == ("d52f8e1ba3c4", "c41e7d0a92b3")
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    with db.engine.begin() as conn:
        conn.execute(sa_text("ALTER TABLE users DROP COLUMN google_sub"))
    _run(mig.upgrade)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if "google_sub" in repr(d)] == []
    col = {c["name"]: c for c in sa_inspect(db.engine).get_columns("users")}["google_sub"]
    assert col["nullable"] and str(col["type"]) == "VARCHAR(64)" and user(ivan).google_sub is None
    assert {"name": "uq_users_google_sub", "column_names": ["google_sub"]} in [
        {k: u[k] for k in ("name", "column_names")} for u in sa_inspect(db.engine).get_unique_constraints("users")]
    with pytest.raises(IntegrityError):
        with db.engine.begin() as conn:
            conn.execute(sa_text("UPDATE users SET google_sub = 'x' WHERE id IN (:i, :a)"), {"i": ivan, "a": ana})
    _run(mig.downgrade)
    assert "google_sub" not in {c["name"] for c in sa_inspect(db.engine).get_columns("users")}
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT count(*) FROM users")).scalar() == 2
    _run(mig.upgrade)
    assert "google_sub" in {c["name"] for c in sa_inspect(db.engine).get_columns("users")}


# ---------- in a browser ----------

@pytest.fixture(scope="module")
def server():
    import uvicorn
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning", lifespan="off"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{PORT}/healthz", timeout=1).status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{PORT}"
    srv.should_exit = True
    th.join(timeout=5)


# the button against its column and the screen, its G, and where it was at the load
MEASURE = """() => { const b = document.querySelector('main a.g-btn'), r = b.getBoundingClientRect();
  const col = document.querySelector('main form').getBoundingClientRect(), g = b.querySelector('svg').getBoundingClientRect();
  const s = getComputedStyle(b);
  return {over: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          w: r.width, colW: col.width, left: r.left - col.left, h: r.height, gw: g.width, gh: g.height,
          top: r.top + scrollY, bg: s.backgroundColor, border: s.borderTopColor, ink: s.color}; }"""


def test_the_login_with_the_button_on_a_phone(server, on):
    """/login at 390 and 360px, a touch phone, both themes: nothing scrolls
    sideways, the button as wide as the form's column, 44px tall at least,
    its G 20px, Google's colours of the theme, and it stays where the load
    put it (no shift once the fonts are in)."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    colours = {"light": ("rgb(255, 255, 255)", "rgb(116, 119, 117)", "rgb(31, 31, 31)"),
               "dark": ("rgb(19, 19, 20)", "rgb(142, 145, 143)", "rgb(227, 227, 227)")}
    problems = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in (390, 360):
            for theme in ("light", "dark"):
                ctx = browser.new_context(viewport={"width": width, "height": 844}, has_touch=True, is_mobile=True)
                pg = ctx.new_page()
                errors = []
                pg.on("pageerror", lambda e: errors.append(str(e)))
                pg.goto(server + "/login")
                pg.evaluate("t => { localStorage.setItem('qmt-theme', t); localStorage.setItem('qmt-a2hs', 'installed'); }",
                            theme)
                pg.goto(server + "/login")
                pg.wait_for_load_state("load")
                first = pg.evaluate(MEASURE)
                pg.evaluate("document.fonts.ready")
                pg.wait_for_timeout(300)
                m = pg.evaluate(MEASURE)
                if m["over"] or abs(m["w"] - m["colW"]) > 1 or abs(m["left"]) > 1 or m["h"] < 44:
                    problems.append(f"{width} {theme}: its box {m}")
                if (m["gw"], m["gh"]) != (20, 20) or (m["bg"], m["border"], m["ink"]) != colours[theme]:
                    problems.append(f"{width} {theme}: its look {m}")
                if abs(first["top"] - m["top"]) > 1:
                    problems.append(f"{width} {theme}: it moved {first['top']} -> {m['top']}")
                problems += errors
                ctx.close()
        browser.close()
    assert problems == []
