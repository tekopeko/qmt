"""Email verification + password reset flows; since 29.11.2026 the login's
throttle (auth.THROTTLE: failed logins and reset emails counted in memory,
past a limit refused) and a session's password marker (a reset ends every
other session of the account: app._session_user)."""

from __future__ import annotations

import base64
import json
import os
import threading
from urllib.parse import unquote

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest
from fastapi.testclient import TestClient

from qmt import auth, config, db
from qmt.models import Base
from qmt.web.app import app


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


def signup(c, email="ivan@test.local"):
    return c.post("/signup", data={"name": "Ivan", "email": email,
                                   "password": "lozinka123", "sex": "f"}, follow_redirects=False)


def verify_token(email: str) -> str:
    """The token of the link a sign-up sends: the email alone (the morning
    of 6.12.2026 it named the password too; the second batch went back)."""
    return auth.make_verify_token(email)


def verify(c: TestClient, email: str, password: str = "lozinka123"):
    """A verification link clicked and its page posted with `password`,
    not followed. Since 6.12.2026 (the second security review, its second
    batch) the link's GET changes nothing: its page asks for the account's
    password, and the two together verify it and log in (app.auth_verify,
    auth_verify_post). The tests that verified by a GET of the link post
    the page now."""
    token = verify_token(email)
    assert c.get(f"/auth/verify?token={token}", follow_redirects=False).status_code == 200
    return c.post("/auth/verify", data={"token": token, "password": password}, follow_redirects=False)


def member(email: str, password: str = "lozinka123") -> int:
    """A verified account with a complete profile (a login lands where it
    was going, not on /profil)."""
    from datetime import date

    u = db.create_user(email, "Ivan", auth.hash_password(password))
    db.mark_email_verified(email)
    db.update_profile(u.id, "Ivan", "Horvat", date(1990, 1, 1), "")
    return u.id


def log_in(c, email: str, password: str = "lozinka123", addr: str | None = None, next: str = "/raspored"):
    """POST /login, not followed; `addr` as Cloudflare's CF-Connecting-IP."""
    headers = {"CF-Connecting-IP": addr} if addr else {}
    return c.post("/login", data={"email": email, "password": password, "next": next}, headers=headers,
                  follow_redirects=False)


def said(r) -> str:
    """What a login's redirect says: "ok" (where it was going), "wrong" or
    "throttled"."""
    where = unquote(r.headers["location"])
    if "Previše neuspjelih pokušaja. Pokušaj ponovno za 15 minuta ili postavi novu lozinku." in where:
        assert where.endswith("&next=/raspored"), where             # the next kept, as for a wrong password
        return "throttled"
    if "Pogrešan+email+ili+lozinka." in where:
        assert where.endswith("&next=/raspored"), where
        return "wrong"
    assert where == "/raspored", where
    return "ok"


@pytest.fixture
def clock(monkeypatch):
    """The throttle's clock, moved by hand: [seconds]. Since 6.12.2026 the
    auth emails' two counts' clocks too (auth.THROTTLE_MAIL, THROTTLE_DAY)."""
    now = [1000.0]
    for throttle in (auth.THROTTLE, auth.THROTTLE_MAIL, auth.THROTTLE_DAY):
        monkeypatch.setattr(throttle, "clock", lambda: now[0])
    return now


def session_of(c: TestClient) -> dict:
    """The client's session as the app keeps it (Starlette's signed cookie)."""
    from itsdangerous import TimestampSigner

    raw = c.cookies.get("session")
    if not raw:
        return {}
    return json.loads(base64.b64decode(TimestampSigner(str(config.SECRET_KEY)).unsign(raw.encode())))


def test_unverified_cannot_log_in_and_verify_link_fixes_it():
    c = TestClient(app)
    r = signup(c)
    assert "Link (dev)" in r.text or "Provjeri email" in r.text

    # correct password, unverified -> bounced back to the verify page, no session
    r = c.post("/login", data={"email": "ivan@test.local", "password": "lozinka123"},
               follow_redirects=False)
    assert r.status_code == 200 and ("Provjeri" in r.text or "Link (dev)" in r.text)
    assert TestClient(app).get("/raspored", follow_redirects=False).status_code == 303

    # the link and the password together verify and log in (6.12.2026): a fresh sign-up completes its profile first
    r = verify(c, "ivan@test.local")
    assert r.status_code == 303 and r.headers["location"] == "/profil?dopuni=1" and session_of(c).get("user_id")

    r = TestClient(app).post("/login", data={"email": "ivan@test.local", "password": "lozinka123"},
                             follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/profil?dopuni=1"  # fresh signup -> complete the profile first


def test_garbage_verify_token_is_rejected():
    c = TestClient(app)
    r = c.get("/auth/verify?token=nije-token", follow_redirects=False)
    assert "error" in r.headers["location"]


def test_password_reset_roundtrip_and_single_use():
    c = TestClient(app)
    signup(c)
    db.mark_email_verified("ivan@test.local")
    u = db.get_user_by_email("ivan@test.local")
    token = auth.make_reset_token(u.email, u.password_hash)

    from urllib.parse import unquote
    r = c.post("/reset", data={"token": token, "password": "novalozinka1"},
               follow_redirects=False)
    assert "promijenjena" in unquote(r.headers["location"])

    # old password dead, new one works
    r = c.post("/login", data={"email": "ivan@test.local", "password": "lozinka123"},
               follow_redirects=False)
    assert "error" in r.headers["location"]
    r = c.post("/login", data={"email": "ivan@test.local", "password": "novalozinka1"},
               follow_redirects=False)
    assert r.headers["location"] == "/profil?dopuni=1"  # signup-fresh account, profile not yet filled

    # the SAME token again must be dead (marker changed with the hash)
    r = c.post("/reset", data={"token": token, "password": "trecalozinka2"},
               follow_redirects=False)
    from urllib.parse import unquote as _uq
    assert "iskorišten" in _uq(r.headers["location"]) or "error" in r.headers["location"]


def test_forgot_does_not_reveal_whether_account_exists(monkeypatch):
    """The page for an email with an account and for one with none is the
    same page, the address it names aside (the account's email as sent:
    the dev page's own link is the dev server's, never production's)."""
    from qmt import mailer

    monkeypatch.setattr(mailer, "send_password_reset_email", lambda to, link, sex=None, name=None: True)
    c = TestClient(app)
    signup(c)
    assert db.get_user_by_email("ivan@test.local") is not None
    a = c.post("/forgot", data={"email": "nepostoji@test.local"})
    b_resp = c.post("/forgot", data={"email": "ivan@test.local"})
    assert a.status_code == b_resp.status_code == 200
    assert a.text.replace("nepostoji@test.local", "@") == b_resp.text.replace("ivan@test.local", "@")


def test_signup_refuses_a_name_past_its_column_and_says_so():
    """/signup (29.11.2026): a name over 120 characters, the column's (as
    /profil), comes back saying so, "Najviše 120 znakova.", no account made
    (it fell into the route's broad except until then and said "Račun već
    postoji"); 120 goes. An email past its column (320) is no address at all
    (auth.email_ok), as before. The page's and the login window's name
    fields carry the maxlength."""
    c = TestClient(app)
    r = c.post("/signup", data={"name": " " + "I" * 121, "email": "ivan@test.local", "password": "lozinka123", "sex": "f"},
               follow_redirects=False)
    assert unquote(r.headers["location"]).replace("+", " ") == "/signup?error=Najviše 120 znakova."
    assert db.get_user_by_email("ivan@test.local") is None
    r = c.post("/signup", data={"name": "x", "email": "i" * 310 + "@test.local", "password": "lozinka123", "sex": "f"},
               follow_redirects=False)
    assert unquote(r.headers["location"]).replace("+", " ") == "/signup?error=Neispravna email adresa."
    r = c.post("/signup", data={"name": "I" * 120, "email": "ivan@test.local", "password": "lozinka123", "sex": "f"},
               follow_redirects=False)
    assert r.status_code == 200 and db.get_user_by_email("ivan@test.local").name == "I" * 120
    assert 'id="name" type="text" name="name" autocomplete="name" maxlength="120"' in c.get("/signup").text
    assert 'id="as-name" type="text" name="name" autocomplete="name" maxlength="120"' in TestClient(app).get("/").text


NAME_REFUSED = "Ime i prezime ne mogu sadržavati poveznicu ni znakove < i >."


def test_a_name_holds_no_link_and_no_markup_wherever_it_is_typed():
    """10.12.2026: a bot's account on production, its name an advert with a
    link (the owner: "yes, add both guards"). auth.name_ok refuses a name
    with "<", ">", "://" or "www." in it, whatever the case, and nothing
    else: people's names keep every alphabet, hyphens, apostrophes, dots and
    whatever a member already wrote. The sign-up says so and makes no
    account; the profile says so and keeps the names it had."""
    from html import unescape

    for name in ('* * * <a href="https://x.example/">OGLAS 24/7</a> * * *', "Ana <b>", "ana>", "vidi https://x.example",
                 "HTTP://X.EXAMPLE", "www.x.example", "Ana WWW.X.EXAMPLE", "ftp://x.example"):
        assert not auth.name_ok(name), name
    for name in ("Ana-Marija", "D'Ana", "O’Neil", "Ivan ml.", "Željka Čović", "Анна", "李", "Ivan (Ivo)", "Ana 2", "", None):
        assert auth.name_ok(name), name
    c = TestClient(app)
    for name in ('<a href="https://x.example/">X</a>', "Ivan www.x.example"):
        r = c.post("/signup", data={"name": name, "email": "ivan@test.local", "password": "lozinka123", "sex": "f"},
                   follow_redirects=False)
        assert unquote(r.headers["location"]) == "/signup?error=" + NAME_REFUSED, name
        assert db.get_user_by_email("ivan@test.local") is None
        assert NAME_REFUSED in unescape(c.get(r.headers["location"]).text)
    # the profile: either name refused, said on the page, the stored ones kept
    uid = member("ana@test.local")
    assert said(log_in(c, "ana@test.local")) == "ok"
    for names in ({"name": "Ivan", "last_name": "<b>Horvat</b>"}, {"name": "https://x.example", "last_name": "Horvat"}):
        r = c.post("/profil", data=dict(names, birth_date="1990-01-01", phone="", sex="m"), follow_redirects=False)
        assert unquote(r.headers["location"]) == "/profil?error=" + NAME_REFUSED, names
        assert NAME_REFUSED in unescape(c.get(r.headers["location"]).text)
    u = db.get_user(uid)
    assert (u.name, u.last_name) == ("Ivan", "Horvat")


def test_a_sign_up_with_the_hidden_field_filled_makes_no_account_and_sends_nothing(monkeypatch, capsys):
    """The sign-up forms' trap (10.12.2026): both forms carry `comment`, a
    field in a box of no size that clips it, out of the tab order and of a
    screen reader, which no browser or password manager fills. A form that comes with it
    filled is a program's: no account, no email, the per-address count
    untouched, and the answer is the page a real sign-up gets (the address
    it names aside), so the program learns nothing. The log says so in one
    line without the address. Left empty, the sign-up is a sign-up."""
    from qmt import mailer

    sent = []
    monkeypatch.setattr(mailer, "send_verification_email", lambda to, link, name=None, sex=None: sent.append(to) or True)
    monkeypatch.setattr(config, "signup_mode", lambda: "open")
    form = {"name": "Ivan", "password": "lozinka123", "sex": "f"}
    c = TestClient(app)
    trapped = c.post("/signup", data=dict(form, email="bot@test.local", comment="Kupi odmah"), follow_redirects=False)
    assert trapped.status_code == 200 and db.get_user_by_email("bot@test.local") is None and sent == []
    log = capsys.readouterr().out
    assert "[signup] the hidden field came filled" in log and "bot@test.local" not in log
    real = c.post("/signup", data=dict(form, email="novi@test.local", comment="  "), follow_redirects=False)
    assert real.status_code == 200 and db.get_user_by_email("novi@test.local") is not None and sent == ["novi@test.local"]
    assert trapped.text.replace("bot@test.local", "@") == real.text.replace("novi@test.local", "@")
    # the field itself, in the page's form and in the login window's: clipped to nothing, unreachable, unannounced
    field = ('<div class="hp-field" aria-hidden="true"><input type="text" name="comment" tabindex="-1" '
             'autocomplete="off" aria-label="Ostavi prazno" data-1p-ignore data-lpignore="true" data-bwignore></div>')
    page = TestClient(app).get("/signup").text
    assert page.count(field) == 2                                   # the page's form and the window's
    for sign_up_form in page.split('action="/signup"')[1:]:
        body = sign_up_form.split("</form>", 1)[0]
        assert body.index('type="password"') < body.index('name="comment"') < body.index('type="submit"')
    assert ".hp-field { position: absolute; width: 0; height: 0; overflow: hidden; }" in page
    assert TestClient(app).get("/").text.count(field) == 1          # the window's alone


def test_owner_notified_once_on_first_verification(monkeypatch):
    from qmt import mailer

    sent = []
    monkeypatch.setattr(mailer, "send_new_user_notice",
                        lambda owner, email, name: sent.append((owner, email, name)) or True)

    c = TestClient(app)
    signup(c)
    verify(c, "ivan@test.local")                                # the link's page posted (6.12.2026)
    assert sent == [("trener@test.local", "ivan@test.local", "Ivan")]

    # a re-clicked link verifies nothing new -> no second notice
    token = verify_token("ivan@test.local")
    c.get(f"/auth/verify?token={token}", follow_redirects=False)
    c.post("/auth/verify", data={"token": token, "password": "lozinka123"}, follow_redirects=False)
    assert len(sent) == 1


def test_owner_verifying_own_account_sends_no_notice(monkeypatch):
    from qmt import mailer

    sent = []
    monkeypatch.setattr(mailer, "send_new_user_notice",
                        lambda *a: sent.append(a) or True)

    # the owner's address bypasses the allowlist by design
    c = TestClient(app)
    c.post("/signup", data={"name": "T", "email": "trener@test.local",
                            "password": "lozinka123", "sex": "f"}, follow_redirects=False)
    verify(c, "trener@test.local")                              # the link's page posted (6.12.2026)
    assert sent == [] and db.get_user_by_email("trener@test.local").email_verified


def test_notice_failure_never_blocks_verification(monkeypatch):
    from qmt import mailer

    def boom(*a):
        raise RuntimeError("resend down")

    monkeypatch.setattr(mailer, "send_new_user_notice", boom)
    c = TestClient(app)
    signup(c)
    r = verify(c, "ivan@test.local")                            # the link's page posted (6.12.2026)
    assert r.headers["location"] == "/profil?dopuni=1"   # verified and in, regardless
    assert db.get_user_by_email("ivan@test.local").email_verified


# ---------- the suite's own environment ----------

def test_the_suite_sees_no_live_key():
    """tests/conftest.py (29.11.2026) sets each live key of the dev .env to
    empty before anything imports qmt, and load_dotenv never overrides a
    variable that is set: no email goes through Resend (a signup's would
    have, at every run), the media is the local disk (never production's
    R2 bucket), and Stripe is off, whatever the laptop's .env holds."""
    from qmt import storage

    for key in ("RESEND_API_KEY", "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET",
                "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET"):
        assert os.environ[key] == "" and getattr(config, key) == "", key
    assert config.email_enabled() is False and storage.r2_enabled() is False and config.stripe_enabled() is False
    from dotenv import load_dotenv
    import tempfile

    with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as f:
        f.write("RESEND_API_KEY=re_live_key\n")
    load_dotenv(f.name)                                           # as config.py loads the dev .env
    os.unlink(f.name)
    assert os.environ["RESEND_API_KEY"] == ""


# ---------- the cost of a password's hash ----------

def test_a_password_is_hashed_at_full_cost_outside_the_suite():
    """The live site hashes a password at bcrypt's 2**12 rounds: the
    constant auth.BCRYPT_ROUNDS as the FILE says it, which hash_password
    passes to gensalt, and which no setting reaches (config.py knows nothing
    of it, auth.py reads no environment). The suite lowers the module's
    value in its own process (tests/conftest.py, 27.11.2026: making and
    logging in a test member cost half a second), so a hash made here says
    cost 4; one made at full cost says 12 and is checked as any."""
    import re
    from pathlib import Path

    import bcrypt

    from qmt import config

    source = Path(auth.__file__).read_text()
    assert re.findall(r"^BCRYPT_ROUNDS = (\d+)$", source, re.M) == ["12"]
    assert "bcrypt.gensalt(rounds=BCRYPT_ROUNDS)" in source and "bcrypt.gensalt()" not in source
    assert "environ" not in source and "BCRYPT" not in Path(config.__file__).read_text()
    assert auth.BCRYPT_ROUNDS == 4                                      # the suite's own
    cheap = auth.hash_password("lozinka123")
    assert cheap.startswith("$2b$04$") and auth.verify_password("lozinka123", cheap)
    full = bcrypt.hashpw(b"lozinka123", bcrypt.gensalt(rounds=12)).decode("utf-8")
    assert full.startswith("$2b$12$") and auth.verify_password("lozinka123", full)
    assert not auth.verify_password("lozinka124", full)


# ---------- the login's throttle (29.11.2026) ----------

def test_five_failures_of_one_email_from_one_address_and_the_next_is_refused_before_its_password(clock, monkeypatch):
    """At most 5 failed logins for one email from one address in a sliding
    15 minutes: the sixth attempt, the right password too, is refused
    before its password is checked ("Previše neuspjelih pokušaja. Pokušaj
    ponovno za 15 minuta ili postavi novu lozinku.", the next kept); each
    failure leaves the count 15 minutes after it was made, one at a time."""
    member("ivan@test.local")
    checked = []
    real = auth.verify_password
    monkeypatch.setattr(auth, "verify_password", lambda pw, h: checked.append(pw) or real(pw, h))
    c = TestClient(app)
    for _ in range(5):
        assert said(log_in(c, "ivan@test.local", "kriva")) == "wrong"
        clock[0] += 60
    assert len(checked) == 5
    assert said(log_in(c, "ivan@test.local")) == "throttled" and len(checked) == 5       # never checked
    assert said(log_in(c, "IVAN@test.local ")) == "throttled"                           # the email as stored
    clock[0] = 1000.0 + 15 * 60                                                         # the first failure out
    assert said(log_in(c, "ivan@test.local", "kriva")) == "wrong"                       # four, then this one
    assert said(log_in(c, "ivan@test.local")) == "throttled"
    clock[0] = 1000.0 + 15 * 60 + 60                                                    # the second out
    assert said(log_in(c, "ivan@test.local")) == "ok" and session_of(c)["user_id"] == db.get_user_by_email(
        "ivan@test.local").id


def test_twenty_failures_of_one_email_from_anywhere_and_fifty_from_one_address(clock):
    """One email from anywhere: 20 failures (here from five addresses, four
    each, Cloudflare's CF-Connecting-IP), then refused from a sixth address
    too, another email from it not. One address for any emails: 50
    failures (here one for each of 50 emails), then refused for a 51st
    email, which another address may still try."""
    member("ivan@test.local")
    c = TestClient(app)
    for n in range(20):
        assert said(log_in(c, "ivan@test.local", "kriva", addr=f"203.0.113.{n // 4}")) == "wrong"
    assert said(log_in(c, "ivan@test.local", addr="203.0.113.99")) == "throttled"
    assert said(log_in(c, "ana@test.local", "kriva", addr="203.0.113.99")) == "wrong"
    for n in range(50):
        assert said(log_in(c, f"m{n}@test.local", "kriva", addr="198.51.100.7")) == "wrong", n
    assert said(log_in(c, "m50@test.local", "kriva", addr="198.51.100.7")) == "throttled"
    assert said(log_in(c, "m50@test.local", "kriva", addr="198.51.100.8")) == "wrong"
    clock[0] += 15 * 60
    member("m50@test.local")
    assert said(log_in(c, "m50@test.local", addr="198.51.100.7")) == "ok"                # the window gone


def test_a_login_forgets_its_emails_failures_from_its_address(clock):
    """A successful login forgets that email's failures from that address:
    four wrong, the right one, then five more wrong before a refusal (the
    four before it no longer count there). The right password counts no
    failure itself (a member who logs in never comes closer to a limit)."""
    member("ivan@test.local")
    c = TestClient(app)
    for _ in range(4):
        assert said(log_in(c, "ivan@test.local", "kriva")) == "wrong"
    assert said(log_in(c, "ivan@test.local")) == "ok"
    for _ in range(10):
        assert said(log_in(TestClient(app), "ivan@test.local")) == "ok"                 # right ones: nothing counted
    for _ in range(5):
        assert said(log_in(c, "ivan@test.local", "kriva")) == "wrong"
    assert said(log_in(c, "ivan@test.local", "kriva")) == "throttled"
    assert auth.THROTTLE.count(("login-email", "ivan@test.local")) == 9                 # the email's, still all nine


def test_a_refused_attempt_counts_nothing(clock):
    """At the limit every attempt is refused, and none of them counts: once
    the five failures have left the window, the next attempt goes, however
    many were refused meanwhile."""
    member("ivan@test.local")
    c = TestClient(app)
    for _ in range(5):
        assert said(log_in(c, "ivan@test.local", "kriva")) == "wrong"
    for _ in range(8):
        clock[0] += 100
        assert said(log_in(c, "ivan@test.local", "kriva")) == "throttled"
    clock[0] = 1000.0 + 15 * 60
    assert said(log_in(c, "ivan@test.local")) == "ok"


def test_the_address_is_cloudflares_when_the_request_carries_it(clock):
    """The address the throttle counts by is CF-Connecting-IP when present
    (production sits behind Cloudflare), else the connection's own (the
    test client's "testclient"): five failures under one header refuse
    that header, not another one nor the bare connection; five with no
    header refuse the bare connection."""
    member("ivan@test.local")
    c = TestClient(app)
    for _ in range(5):
        assert said(log_in(c, "ivan@test.local", "kriva", addr="203.0.113.5")) == "wrong"
    assert said(log_in(c, "ivan@test.local", "kriva", addr="203.0.113.5")) == "throttled"
    assert said(log_in(c, "ivan@test.local", "kriva", addr="203.0.113.6")) == "wrong"
    for _ in range(5):
        assert said(log_in(c, "ivan@test.local", "kriva")) == "wrong"
    assert said(log_in(c, "ivan@test.local")) == "throttled"
    assert auth.THROTTLE.count(("login", "ivan@test.local", "testclient")) == 5


def test_an_email_with_no_account_has_its_password_checked_against_a_dummy_hash(monkeypatch):
    """So the answer for an email with no account takes as long as one for
    an account: the password checker runs, against auth.dummy_hash (made
    once, at the module's cost), and the answer is the wrong password's."""
    checked = []
    real = auth.verify_password
    monkeypatch.setattr(auth, "verify_password", lambda pw, h: checked.append(h) or real(pw, h))
    r = log_in(TestClient(app), "nitko@test.local")
    assert said(r) == "wrong" and checked == [auth.dummy_hash()]
    assert auth.dummy_hash() == checked[0] and checked[0].startswith(f"$2b${auth.BCRYPT_ROUNDS:02d}$")


def test_forgot_sends_three_emails_for_one_email_and_ten_from_one_address_then_says_the_same(clock, monkeypatch):
    """/forgot: at most 3 reset emails for one email in 15 minutes and 10
    from one address; past either no email goes, and the page is exactly
    the one a sent email gets (it never says which). The window over, they
    go again."""
    from qmt import mailer

    sent = []
    monkeypatch.setattr(mailer, "send_password_reset_email", lambda to, link, sex=None, name=None: sent.append(to) or True)
    member("ivan@test.local")
    c = TestClient(app)
    pages = [c.post("/forgot", data={"email": "ivan@test.local"}) for _ in range(4)]
    assert sent == ["ivan@test.local"] * 3
    assert [p.status_code for p in pages] == [200] * 4 and pages[3].text == pages[2].text == pages[0].text
    clock[0] += 15 * 60
    assert c.post("/forgot", data={"email": "ivan@test.local"}).text == pages[0].text and len(sent) == 4
    for n in range(11):
        member(f"m{n}@test.local")
    answers = [c.post("/forgot", data={"email": f"m{n}@test.local"}, headers={"CF-Connecting-IP": "203.0.113.9"})
               for n in range(11)]
    assert sent[4:] == [f"m{n}@test.local" for n in range(10)]                       # the eleventh: none
    assert "m10@test.local" in answers[10].text
    assert answers[10].text.replace("m10@", "m9@") == answers[9].text                 # as for one sent
    c.post("/forgot", data={"email": "m10@test.local"}, headers={"CF-Connecting-IP": "203.0.113.10"})
    assert sent[-1] == "m10@test.local" and len(sent) == 15                           # another address may


def test_the_throttle_counts_all_or_nothing_under_threads_and_keeps_at_most_its_keys():
    """auth.Throttle: take() counts an event on every key or on none (one
    at its limit refuses them all); twenty threads at once at a limit of 5
    get 5; drop() takes an event back; past max_keys the key used least
    recently goes; a key's events older than the window are no longer
    counted (an event exactly 15 minutes old included)."""
    t = auth.Throttle(max_keys=3)
    now = [0.0]
    t.clock = lambda: now[0]
    assert t.take({("a",): 1, ("b",): 5}) == 0.0
    assert t.take({("a",): 1, ("b",): 5}) is None and t.count(("b",)) == 1
    at = t.take({("b",): 5})
    t.drop([("b",)], at)
    assert t.count(("b",)) == 1
    now[0] = auth.THROTTLE_WINDOW_S
    assert t.count(("a",)) == t.count(("b",)) == 0 and t._hits == {}
    for key in ("k1", "k2", "k3", "k1", "k4"):
        t.take({(key,): 5})
    assert [t.count((k,)) for k in ("k1", "k2", "k3", "k4")] == [2, 0, 1, 1]          # k2 the least recently used

    many = auth.Throttle()
    start, got = threading.Barrier(20), []

    def one():
        start.wait()
        got.append(many.take({("x",): 5, ("y",): 50}))

    threads = [threading.Thread(target=one) for _ in range(20)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert sum(g is not None for g in got) == 5 and many.count(("x",)) == 5 == many.count(("y",))
    assert auth.THROTTLE_MAX_KEYS == 10_000 and auth.Throttle().max_keys == 10_000


# ---------- a session's password marker (29.11.2026) ----------

def test_a_reset_ends_every_other_session_of_the_account():
    """Two other browsers logged in as one member and a third that resets
    his password: the third stays logged in as before (its marker the new
    password's), and each of the other two is a guest at its next request,
    its session cleared: a page leads to the login, a POST runs nothing."""
    ivan = member("ivan@test.local")
    resetter, poster, viewer = TestClient(app), TestClient(app), TestClient(app)
    for c in (resetter, poster, viewer):
        assert said(log_in(c, "ivan@test.local")) == "ok"
        assert c.get("/karton").status_code == 200
    assert session_of(viewer)["pw"] == auth.pw_marker(db.get_user(ivan).password_hash)
    u = db.get_user(ivan)
    r = resetter.post("/reset", data={"token": auth.make_reset_token(u.email, u.password_hash),
                                      "password": "novalozinka1"}, follow_redirects=False)
    assert "promijenjena" in unquote(r.headers["location"])
    assert resetter.get("/karton").status_code == 200
    assert session_of(resetter)["pw"] == auth.pw_marker(db.get_user(ivan).password_hash)
    r = poster.post("/karton/ogranicenja", data={"text": "Leđa."}, follow_redirects=False)
    assert r.headers["location"] == "/login" and db.get_user(ivan).limitations == "" and session_of(poster) == {}
    r = viewer.get("/karton", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login") and session_of(viewer) == {}
    assert said(log_in(viewer, "ivan@test.local", "novalozinka1")) == "ok"           # and logs in again
    assert viewer.get("/karton").status_code == 200


def test_a_session_from_before_the_marker_is_taken_and_stamped():
    """A session with no marker (every session alive at the deploy): taken,
    so nobody is logged out by the deploy, and stamped with the password's
    marker at its first request; a reset after that ends it as any."""
    from itsdangerous import TimestampSigner

    ivan = member("ivan@test.local")
    c = TestClient(app)
    old = base64.b64encode(json.dumps({"user_id": ivan}).encode())
    # the cookie as the jar keeps the app's own (the test client's host is "testserver.local" to it)
    c.cookies.set("session", TimestampSigner(str(config.SECRET_KEY)).sign(old).decode(), domain="testserver.local")
    assert c.get("/karton").status_code == 200
    u = db.get_user(ivan)
    assert session_of(c) == {"user_id": ivan, "pw": auth.pw_marker(u.password_hash)}
    assert db.reset_password(u.email, auth.hash_password("novalozinka1"), auth.pw_marker(u.password_hash))
    assert c.get("/karton", follow_redirects=False).headers["location"].startswith("/login")


# ---------- the security review before sign-up opens (5.12.2026) ----------

def test_an_unverified_login_resends_its_link_twice_in_fifteen_minutes_at_most(clock, monkeypatch):
    """The right password of an unverified account sent a new verification
    email at every post, with no limit: anyone's inbox could be flooded.
    Now two to one address in 15 minutes (auth.VERIFY_EMAIL), the page the
    same for the third; the window over, again."""
    from qmt import mailer

    sent = []
    monkeypatch.setattr(mailer, "send_verification_email", lambda to, link, name=None, sex=None: sent.append(to) or True)
    db.create_user("zrtva@test.local", "Zrtva", auth.hash_password("lozinka123"))
    c = TestClient(app)
    pages = [c.post("/login", data={"email": "zrtva@test.local", "password": "lozinka123"}) for _ in range(5)]
    assert sent == ["zrtva@test.local"] * 2 and {p.status_code for p in pages} == {200}
    assert pages[4].text == pages[0].text
    clock[0] += 15 * 60
    c.post("/login", data={"email": "zrtva@test.local", "password": "lozinka123"})
    assert len(sent) == 3


def test_an_address_signs_up_twenty_times_in_fifteen_minutes_at_most(clock, monkeypatch):
    """Twenty sign-ups from one address in 15 minutes (auth.SIGNUPS_ADDR; 5
    until 7.12.2026: members sign up together on the studio's Wi-Fi, one
    address), each with its verification email: the emails' count from one
    address (auth.VERIFY_ADDR) is above the sign-ups', or an account would
    be made whose email never goes. The next sign-up is refused with its
    sentence, no account made; another address may."""
    from qmt import mailer

    sent = []
    monkeypatch.setattr(mailer, "send_verification_email", lambda to, link, name=None, sex=None: sent.append(to) or True)
    monkeypatch.setattr(config, "signup_mode", lambda: "open")               # as it is
    assert auth.SIGNUPS_ADDR == 20 < auth.VERIFY_ADDR
    c = TestClient(app)
    for n in range(auth.SIGNUPS_ADDR):
        assert signup(c, f"m{n}@test.local").status_code == 200
    assert sent == [f"m{n}@test.local" for n in range(auth.SIGNUPS_ADDR)]    # every one of them has its link
    r = signup(c, "jos-jedan@test.local")
    assert r.status_code == 303 and "Previše pokušaja registracije" in unquote(r.headers["location"])
    assert db.get_user_by_email("jos-jedan@test.local") is None and len(sent) == auth.SIGNUPS_ADDR
    other = c.post("/signup", data={"name": "Ivan", "email": "jos-jedan@test.local", "password": "lozinka123", "sex": "f"},
                   headers={"CF-Connecting-IP": "203.0.113.7"}, follow_redirects=False)
    assert other.status_code == 200 and db.get_user_by_email("jos-jedan@test.local") is not None
    assert sent[-1] == "jos-jedan@test.local"


def test_a_sign_up_with_an_address_that_has_an_account_is_answered_as_any(monkeypatch):
    """No "Račun već postoji" any more (anyone could test whether an address
    is a member): the page a new account gets, the address it names aside;
    the account's owner gets "Već imaš račun" by email (a verified one) or
    his link again (an unverified one); his password is not changed."""
    from qmt import mailer

    exists, links = [], []
    monkeypatch.setattr(mailer, "send_account_exists",
                        lambda to, login, reset, name=None, sex=None: exists.append((to, login, reset)) or True)
    monkeypatch.setattr(mailer, "send_verification_email", lambda to, link, name=None, sex=None: links.append(to) or True)
    monkeypatch.setattr(config, "signup_mode", lambda: "open")
    member("ivan@test.local")
    c = TestClient(app)
    new = signup(c, "novi@test.local")
    old = signup(c, "ivan@test.local")
    assert new.status_code == old.status_code == 200
    assert new.text.replace("novi@test.local", "@") == old.text.replace("ivan@test.local", "@")
    assert exists == [("ivan@test.local", f"{config.PUBLIC_BASE_URL}/login", f"{config.PUBLIC_BASE_URL}/forgot")]
    assert said(log_in(TestClient(app), "ivan@test.local")) == "ok"                     # his password as it was
    signup(c, "novi@test.local")                                                       # unverified: its link again
    assert links == ["novi@test.local", "novi@test.local"]


def test_the_account_exists_email_says_how_in_and_escapes_nothing_it_did_not_write(monkeypatch):
    from qmt import mailer

    got = []
    monkeypatch.setattr(mailer, "_send", lambda to, subject, html, text=None: got.append((subject, html, text)) or True)
    assert mailer.send_account_exists("ivan@test.local", "https://x/login", "https://x/forgot", "Ivan", "m")
    (subject, html, text), = got
    assert subject == "Već imaš QMT račun" and "Bok, Ivan!" in html and "Ako si to bio ti" in html
    assert 'href="https://x/login"' in html and 'href="https://x/forgot"' in html and "Prijavi se: https://x/login" in text


def test_a_known_device_logs_in_however_full_its_accounts_count_from_everywhere(clock):
    """20 wrong passwords for one email from anywhere refused its owner too,
    and anyone could keep it so. A device that has logged in as the
    account before (auth.KNOWN_COOKIE) is not refused by that count (it
    still counts); a new device is; a new password forgets the count."""
    member("ivan@test.local")
    phone = TestClient(app)
    assert said(log_in(phone, "ivan@test.local")) == "ok" and phone.cookies.get(auth.KNOWN_COOKIE)
    for n in range(20):
        assert said(log_in(TestClient(app), "ivan@test.local", "kriva", addr=f"203.0.113.{n // 4}")) == "wrong"
    assert said(log_in(TestClient(app), "ivan@test.local", addr="198.51.100.1")) == "throttled"
    assert said(log_in(phone, "ivan@test.local")) == "ok"
    other = TestClient(app)
    other.cookies.set(auth.KNOWN_COOKIE, phone.cookies.get(auth.KNOWN_COOKIE))
    assert said(log_in(other, "ana@test.local", addr="198.51.100.2")) == "wrong"        # another email: no help
    forged = TestClient(app)
    forged.cookies.set(auth.KNOWN_COOKIE, auth.make_known("ivan@test.local") + "x")
    assert said(log_in(forged, "ivan@test.local", addr="198.51.100.3")) == "throttled"
    token = auth.make_reset_token("ivan@test.local", db.get_user_by_email("ivan@test.local").password_hash)
    TestClient(app).post("/reset", data={"token": token, "password": "nova-lozinka"})
    assert said(log_in(TestClient(app), "ivan@test.local", "nova-lozinka", addr="198.51.100.4")) == "ok"
    assert "ivan" not in auth.make_known("ivan@test.local")


def test_an_ipv6_address_counts_by_its_64():
    """One home or one server holds a whole /64: two of its addresses are
    one to the throttle; another /64 is another."""
    from starlette.requests import Request as R

    from qmt.web.app import _client_addr

    def addr(ip: str) -> str:
        return _client_addr(R({"type": "http", "headers": [(b"cf-connecting-ip", ip.encode())], "client": ("x", 1)}))

    assert addr("2001:db8:1:2::1") == addr("2001:db8:1:2:ffff::9") == "2001:db8:1:2::/64"
    assert addr("2001:db8:1:3::1") != addr("2001:db8:1:2::1")
    assert addr("203.0.113.9") == "203.0.113.9"


def test_forgot_in_production_answers_before_its_email_whatever_becomes_of_it(monkeypatch):
    """In production the reset email goes after the answer, so a send that
    fails (or takes its time) no longer tells an address with an account
    from one without: the two pages are one."""
    from qmt import mailer

    tried = []
    monkeypatch.setattr(mailer, "send_password_reset_email", lambda *a, **k: tried.append(a[0]) or False)
    monkeypatch.setattr(config, "IS_PROD", True)
    member("ivan@test.local")
    c = TestClient(app)
    a = c.post("/forgot", data={"email": "nepostoji@test.local"})
    b = c.post("/forgot", data={"email": "ivan@test.local"})
    assert a.status_code == b.status_code == 200 and tried == ["ivan@test.local"]
    assert a.text.replace("nepostoji@test.local", "@") == b.text.replace("ivan@test.local", "@")


def test_an_unverified_account_stands_in_no_staff_list():
    """Anyone could sign up as "Ana Horvat" without verifying and stand in
    every staff list beside the real one: the lists hold verified accounts
    alone (db.memberships_overview), and a message to many skips one."""
    member("ivan@test.local")
    fake = db.create_user("ana.lazna@test.local", "Ana", auth.hash_password("lozinka123")).id
    assert [row["user"].email for row in db.memberships_overview()] == ["ivan@test.local"]
    with pytest.raises(ValueError):
        db.send_broadcast(None, "Pozdrav", [fake], "odabrani")


# ---------- the second security review (6.12.2026) ----------

def test_an_email_past_320_characters_is_kept_as_its_hash_and_never_looked_up(monkeypatch):
    """A login took an email of any length (a field may be a megabyte) and
    every key of the throttle kept it whole, a key dropped only when it was read
    again: forty logins with a megabyte each held hundreds of MB of the
    container's 512. A key holds an email as auth.email_key does (stripped
    and lower-cased; past 320 characters, which no account's address is,
    "#" and its SHA-256), and such an email is never looked up: its login
    is an unknown email's (the throttle taken, the dummy hash checked,
    "Pogrešan email ili lozinka."), counted on its hash. /forgot answers
    at once with its usual page, no lookup, and says 320 characters of it
    at most."""
    import hashlib

    member("ivan@test.local")
    looked, checked = [], []
    real_lookup, real_check = db.get_user_by_email, auth.verify_password
    monkeypatch.setattr(db, "get_user_by_email", lambda e: looked.append(e) or real_lookup(e))
    monkeypatch.setattr(auth, "verify_password", lambda pw, h: checked.append(h) or real_check(pw, h))
    huge = "a" * 1_000_000 + "@test.local"                    # just under the 1024 KB Starlette takes for a field
    c = TestClient(app)
    for n in range(3):
        assert said(log_in(c, f"{n}{huge}", "kriva")) == "wrong"
    assert said(log_in(c, " 0" + huge.upper() + " ", "kriva")) == "wrong"          # the same email, as its key holds it
    assert looked == [] and checked == [auth.dummy_hash()] * 4
    held = [part for key in auth.THROTTLE._hits for part in key if isinstance(part, str)]
    assert max(len(part) for part in held) <= 320
    assert auth.THROTTLE.count(("login-email", auth.email_key("0" + huge))) == 2
    assert auth.email_key("0" + huge) == "#" + hashlib.sha256(("0" + huge).encode()).hexdigest()
    assert auth.email_key("  IVAN@Test.local ") == "ivan@test.local" and auth.email_key("i" * 320) == "i" * 320
    assert auth.email_key("i" * 321).startswith("#") and len(auth.email_key("i" * 321)) == 65
    assert said(log_in(c, "ivan@test.local")) == "ok" and looked == ["ivan@test.local"]
    page = c.post("/forgot", data={"email": "b" * 400 + "@test.local"})
    assert page.status_code == 200 and looked == ["ivan@test.local"]                # never looked up
    assert "b" * 320 in page.text and "b" * 321 not in page.text


def test_the_throttle_drops_a_key_nobody_asks_about_again():
    """A key was dropped only when it was read again, so one nobody asked
    about again stayed until ten thousand others pushed it out. take()
    sweeps at most once a minute by the throttle's clock: every key whose
    newest time has left the window goes, the lock and the LRU cap as they
    were. The window is the throttle's own (THROTTLE_DAY's a day)."""
    t = auth.Throttle()
    now = [0.0]
    t.clock = lambda: now[0]
    t.take({("a",): 5})                                     # the first sweep: nothing to drop
    now[0] = 10.0
    t.take({("b",): 5})
    now[0] = auth.THROTTLE_WINDOW_S + 5.0                   # a's time has left the window, b's not
    t.take({("c",): 5})
    assert list(t._hits) == [("b",), ("c",)]
    now[0] = auth.THROTTLE_WINDOW_S + 30.0                  # b's has too, but no minute since the sweep
    t.take({("d",): 5})
    assert list(t._hits) == [("b",), ("c",), ("d",)]
    now[0] = auth.THROTTLE_WINDOW_S + 65.0
    t.take({("e",): 5})
    assert list(t._hits) == [("c",), ("d",), ("e",)] and auth.THROTTLE_SWEEP_S == 60
    day = auth.Throttle(window=auth.DAY_S)
    day.clock = lambda: now[0]
    day.take({("x",): 5})
    now[0] += 10 * auth.THROTTLE_WINDOW_S
    assert day.count(("x",)) == 1
    now[0] += auth.DAY_S
    assert day.count(("x",)) == 0
    assert auth.THROTTLE.window == auth.THROTTLE_WINDOW_S and auth.THROTTLE_DAY.window == auth.DAY_S == 24 * 60 * 60


def test_a_used_reset_link_is_refused_before_anything_is_hashed(monkeypatch):
    """A used link's signature stays good for its hour, and every post of
    it cost a password's hash (a quarter of a second of the CPU): a plain
    read finds the account's password is no longer the link's
    (db.reset_link_live) and the answer is "Link je već iskorišten —
    zatraži novi." before anything is hashed. A good link is hashed once."""
    member("ivan@test.local")
    hashed = []
    real = auth.hash_password
    monkeypatch.setattr(auth, "hash_password", lambda pw: hashed.append(pw) or real(pw))
    u = db.get_user_by_email("ivan@test.local")
    token = auth.make_reset_token(u.email, u.password_hash)
    c = TestClient(app)
    r = c.post("/reset", data={"token": token, "password": "novalozinka1"}, follow_redirects=False)
    assert "promijenjena" in unquote(r.headers["location"]) and hashed == ["novalozinka1"]
    for _ in range(3):
        r = c.post("/reset", data={"token": token, "password": "trecalozinka2"}, follow_redirects=False)
        assert unquote(r.headers["location"]).replace("+", " ") == "/forgot?error=Link je već iskorišten — zatraži novi."
    assert hashed == ["novalozinka1"]
    now = db.get_user_by_email("ivan@test.local").password_hash
    assert db.reset_link_live("IVAN@test.local", auth.pw_marker(now))
    assert not db.reset_link_live("ivan@test.local", auth.pw_marker(u.password_hash))
    assert not db.reset_link_live("nitko@test.local", auth.pw_marker(None))


def test_ten_new_passwords_from_one_address_then_refused_before_anything(clock, monkeypatch):
    """POST /reset from one address: ten in 15 minutes
    (auth.RESET_POSTS_ADDR), whatever their links; the eleventh, a good
    link too, goes back to /forgot saying "Previše pokušaja. Pokušaj
    ponovno za 15 minuta.", nothing hashed nor changed. Another address
    may, and the window over, this one again."""
    member("ivan@test.local")
    hashed = []
    real = auth.hash_password
    monkeypatch.setattr(auth, "hash_password", lambda pw: hashed.append(pw) or real(pw))
    u = db.get_user_by_email("ivan@test.local")
    good = auth.make_reset_token(u.email, u.password_hash)
    c = TestClient(app)
    assert auth.RESET_POSTS_ADDR == 10
    for _ in range(10):
        r = c.post("/reset", data={"token": "nije-token", "password": "novalozinka1"}, follow_redirects=False)
        assert "nije+valjan" in r.headers["location"]
    r = c.post("/reset", data={"token": good, "password": "novalozinka1"}, follow_redirects=False)
    assert unquote(r.headers["location"]) == "/forgot?error=Previše pokušaja. Pokušaj ponovno za 15 minuta."
    assert hashed == [] and db.get_user_by_email("ivan@test.local").password_hash == u.password_hash
    r = c.post("/reset", data={"token": good, "password": "novalozinka1"}, headers={"CF-Connecting-IP": "203.0.113.4"},
               follow_redirects=False)
    assert "promijenjena" in unquote(r.headers["location"]) and hashed == ["novalozinka1"]
    clock[0] += 15 * 60
    r = c.post("/reset", data={"token": "nije-token", "password": "novalozinka1"}, follow_redirects=False)
    assert "nije+valjan" in r.headers["location"]


def test_the_emails_a_stranger_can_make_the_app_send_have_a_cap_over_them_all(clock, monkeypatch, capsys):
    """Each limit holds one inbox or one address, and a thousand addresses
    asking for a thousand inboxes passed them all. Over every
    verification, "you have an account" and reset email together:
    auth.AUTH_EMAILS_WINDOW (100) in 15 minutes and auth.AUTH_EMAILS_DAY
    (500) in a day (here 5 and 7: the rule the same). Past either none
    goes and the page is the one a sent email gets; the log says "[mail]
    auth emails capped (window)" or "(day)", once a minute at most. An
    email the inbox's limit refuses never asks the cap, and one the day's
    cap refuses gives the window's count back."""
    from qmt import mailer

    assert (auth.AUTH_EMAILS_WINDOW, auth.AUTH_EMAILS_DAY) == (100, 500)
    monkeypatch.setattr(auth, "AUTH_EMAILS_WINDOW", 5)
    monkeypatch.setattr(auth, "AUTH_EMAILS_DAY", 7)
    monkeypatch.setattr(auth, "_capped_said", [None])
    monkeypatch.setattr(config, "signup_mode", lambda: "open")
    sent = []
    monkeypatch.setattr(mailer, "send_password_reset_email",
                        lambda to, link, sex=None, name=None: sent.append(("reset", to)) or True)
    monkeypatch.setattr(mailer, "send_verification_email",
                        lambda to, link, name=None, sex=None: sent.append(("verify", to)) or True)
    monkeypatch.setattr(mailer, "send_account_exists",
                        lambda to, login, reset, name=None, sex=None: sent.append(("exists", to)) or True)
    for n in range(12):
        member(f"m{n}@test.local")
    db.create_user("novi@test.local", "Novi", auth.hash_password("lozinka123"))             # unverified
    c = TestClient(app)

    def forgot(n: int, addr: str = "203.0.113.1"):
        return c.post("/forgot", data={"email": f"m{n}@test.local"}, headers={"CF-Connecting-IP": addr})

    def used() -> int:                          # the window's count: its own instance (6.12.2026, the second batch)
        return auth.THROTTLE_MAIL.count(("auth-emails",))

    def logged() -> list[str]:
        return [line for line in capsys.readouterr().out.splitlines() if line.startswith("[mail]")]

    log_in(c, "novi@test.local", addr="198.51.100.1")                    # an unverified login: its link
    signup(c, "m11@test.local")                                           # a verified address: "Već imaš račun"
    pages = [forgot(0) for _ in range(4)]                                 # the inbox's limit: three, then none
    assert sent == [("verify", "novi@test.local"), ("exists", "m11@test.local")] + [("reset", "m0@test.local")] * 3
    assert used() == 5 and logged() == []                                 # the fourth never asked the cap
    capped = forgot(1, "203.0.113.2")                                     # a sixth: past the window's cap
    assert len(sent) == 5 and capped.status_code == 200
    assert capped.text.replace("m1@", "m0@") == pages[0].text             # the page as for one sent
    assert logged() == ["[mail] auth emails capped (window)"]
    forgot(2, "203.0.113.3")
    signup(c, "m10@test.local")
    assert len(sent) == 5 and logged() == []                              # the log once a minute at most
    clock[0] += 15 * 60                                                   # the window over, the day's five stay
    forgot(3, "203.0.113.4")
    forgot(4, "203.0.113.5")
    assert sent[5:] == [("reset", "m3@test.local"), ("reset", "m4@test.local")] and used() == 2
    forgot(5, "203.0.113.6")                                              # past the day's seven
    assert len(sent) == 7 and used() == 2                                 # the window's count given back
    assert logged() == ["[mail] auth emails capped (day)"]
    clock[0] += auth.DAY_S
    forgot(5, "203.0.113.7")
    assert sent[-1] == ("reset", "m5@test.local")


def test_the_counts_of_one_inbox_count_the_inbox_not_its_spelling(monkeypatch):
    """"ivan+1@", "ivan+2@" … and Gmail's "i.van@" were each a count of
    their own, all of them one inbox flooded: the counts of the emails to
    one inbox (VERIFY_EMAIL, RESETS_EMAIL) key it by auth.inbox_key
    (lower-cased, the local part cut at its first "+", at Gmail its dots
    gone and the domain gmail.com; past 320 characters email_key's).
    Accounts stay exact: each spelling is an account of its own."""
    from qmt import mailer

    for raw, inbox in (("Ivan+promo@Gmail.com", "ivan@gmail.com"), ("i.v.a.n@googlemail.com", "ivan@gmail.com"),
                       ("ana.k+x+y@test.local", "ana.k@test.local"), ("ana.k@test.local", "ana.k@test.local")):
        assert auth.inbox_key(raw) == inbox, raw
    assert auth.inbox_key("i" * 321 + "@test.local") == auth.email_key("i" * 321 + "@test.local")
    monkeypatch.setattr(config, "signup_mode", lambda: "open")
    sent = []
    monkeypatch.setattr(mailer, "send_verification_email", lambda to, link, name=None, sex=None: sent.append(to) or True)
    monkeypatch.setattr(mailer, "send_password_reset_email", lambda to, link, sex=None, name=None: sent.append(to) or True)
    c = TestClient(app)
    spellings = ("ana@gmail.com", "a.na@gmail.com", "ana+1@googlemail.com")
    for n, email in enumerate(spellings):
        r = c.post("/signup", data={"name": "Ana", "email": email, "password": "lozinka123", "sex": "f"},
                   headers={"CF-Connecting-IP": f"203.0.113.{n}"}, follow_redirects=False)
        assert r.status_code == 200, email
    assert sent == ["ana@gmail.com", "a.na@gmail.com"]                     # VERIFY_EMAIL: two to one inbox
    assert all(db.get_user_by_email(email).email == email for email in spellings)      # three accounts, exact
    for email in spellings:
        db.mark_email_verified(email)
    sent.clear()
    for n, email in enumerate(spellings + ("ANA@gmail.com",)):
        c.post("/forgot", data={"email": email}, headers={"CF-Connecting-IP": f"198.51.100.{n}"})
    assert sent == list(spellings)                                         # RESETS_EMAIL: three to one inbox


def test_an_address_holds_no_display_name_list_or_control_character():
    """auth.email_ok let `"x"<victim@gmail.com>` through, and the mail
    service read an address out of it: none of < > ( ) [ ] \\ , ; : " nor
    a control character anywhere, otherwise as loose as before."""
    for bad in ('"x"<victim@gmail.com>', "x <victim@gmail.com>", "a,b@test.local", "a;b@test.local",
                "a:b@test.local", "a(b)@test.local", "a[b]@test.local", "a\\b@test.local", 'a"b@test.local',
                "a>b@test.local", "a\x00b@test.local", "a\x1fb@test.local", "a\x7fb@test.local", "a\x85b@test.local",
                "ivan@test.local\r\nBcc: x@test.local"):
        assert not auth.email_ok(bad), repr(bad)
    for good in ("ivan@test.local", " Ivan.Horvat+qmt@Gmail.com ", "žana@test.hr", "o'neil@test.local",
                 "a_b-c@sub.test.local"):
        assert auth.email_ok(good), good
    r = TestClient(app).post("/signup", data={"name": "x", "email": '"x"<ivan@test.local>', "password": "lozinka123",
                                              "sex": "f"}, follow_redirects=False)
    assert unquote(r.headers["location"]).replace("+", " ") == "/signup?error=Neispravna email adresa."
    assert db.get_user_by_email('"x"<ivan@test.local>') is None


def test_the_greeting_says_a_first_name_of_letters_alone(monkeypatch):
    """mailer._first put any first word of a sign-up's name into a properly
    signed QMT email to whatever inbox the sign-up named, a web address
    too. Only one of at most 30 characters, letters alone (str.isalpha)
    with a "-" or "'" between two of them; anything else greets "Bok!"."""
    from qmt import mailer

    for name, first in (("Ivan Horvat", "Ivan"), ("Ana-Marija", "Ana-Marija"), ("D'Ana", "D'Ana"),
                        ("Čedomir", "Čedomir"), ("A" * 30, "A" * 30), ("A" * 31, None), ("www.zlo.example", None),
                        ("zlo.example/x", None), ("Ivan1", None), ("-Ana", None), ("Ana-", None),
                        ("Ana--Marija", None), ("<b>Ana</b>", None), ("Ana_", None), ("", None), (None, None),
                        ("   ", None),
                        # the apostrophe a phone types (6.12.2026, the second batch), as "'"
                        ("O’Neil", "O’Neil"), ("O’", None), ("’Neil", None)):
        assert mailer._first(name) == first, name
    got = []
    monkeypatch.setattr(mailer, "_send", lambda to, subject, html, text=None: got.append((html, text)) or True)
    mailer.send_verification_email("zrtva@test.local", "https://x/verify", "https://zlo.example Pozdrav", "m")
    (html, text), = got
    assert "Bok!" in html and "zlo.example" not in html and "zlo.example" not in text and "\nBok!\n" in text


def test_a_sign_up_hashes_its_password_before_it_looks_the_address_up(monkeypatch):
    """The answer for an address with an account cost no hash and one
    without did: its time told them apart. The password is hashed first,
    whatever the address; a verified account's password stays its own."""
    monkeypatch.setattr(config, "signup_mode", lambda: "open")
    member("ivan@test.local")
    before = db.get_user_by_email("ivan@test.local").password_hash
    order = []
    real_hash, real_lookup = auth.hash_password, db.get_user_by_email
    monkeypatch.setattr(auth, "hash_password", lambda pw: order.append("hash") or real_hash(pw))
    monkeypatch.setattr(db, "get_user_by_email", lambda e: order.append("lookup") or real_lookup(e))
    c = TestClient(app)
    for email in ("ivan@test.local", "novi@test.local"):
        order.clear()
        assert signup(c, email).status_code == 200, email
        assert order[:2] == ["hash", "lookup"] and order.count("hash") == 1, (email, order)
    assert db.get_user_by_email("ivan@test.local").password_hash == before


# ---------- a verification link asks for the password (6.12.2026, the second batch) ----------

def test_a_verification_link_opens_a_page_that_asks_for_the_password_and_changes_nothing(monkeypatch):
    """Someone signs up a member's address, she gets "potvrdi email" from
    her own gym and clicks it, and the account was verified with the
    stranger's password; a mail scanner that opens links did the same with
    nobody clicking. The link's GET changes nothing now: a good token for
    an account not yet verified is a page (verify.html): its title and
    lead, the account's email as plain text, one password field with its
    eye, the token hidden, one button, and under the form a link to
    /forgot with no address in it. An account verified already goes to
    the login saying so; a bad or expired token, or an account not there,
    says VERIFY_LINK_BAD there, as does a post of such a token."""
    import re

    db.create_user("ana@test.local", "Ana", auth.hash_password("lozinka123"))
    token = verify_token("ana@test.local")
    c = TestClient(app)
    for _ in range(3):                                                  # a scanner, a click, another
        page = c.get(f"/auth/verify?token={token}", follow_redirects=False)
        assert page.status_code == 200
    assert db.get_user_by_email("ana@test.local").email_verified is False and session_of(c) == {}
    html = page.text
    assert '<h1><span class="t">Potvrdi email</span></h1>' in html
    assert '<p class="fb-lead auth-lead"><span class="t">Upiši lozinku iz registracije i potvrdi email.</span></p>' in html
    assert '<p class="auth-for">ana@test.local</p>' in html
    form = html.split('<form method="post" action="/auth/verify">')[1].split("</form>")[0]
    assert f'<input type="hidden" name="token" value="{token}">' in form
    assert ('<input id="verify-pass" type="password" name="password" autocomplete="current-password" required autofocus>'
            in form and 'class="pw-eye"' in form and '<label for="verify-pass"><span class="t">Lozinka</span></label>' in form)
    assert form.count("<input") == 2 and form.count("<button") == 2 and form.count('type="submit"') == 1
    assert '<span class="t">Potvrdi i prijavi se</span></button>' in form
    assert ('<p class="auth-foot"><span><span class="t">Ne znaš lozinku?</span> <a class="tlink" href="/forgot">'
            '<span class="t">Postavi novu</span></a></span></p>') in html
    assert not re.search(r'href="[^"]*ana@', html)                      # the address in no link
    bad = "/login?error=Link nije valjan ili je istekao — prijavi se za novi."
    assert unquote(c.get("/auth/verify?token=nije-token", follow_redirects=False).headers["location"]) == bad
    assert unquote(c.get(f"/auth/verify?token={verify_token('nitko@test.local')}",
                         follow_redirects=False).headers["location"]) == bad
    r = c.post("/auth/verify", data={"token": "nije-token", "password": "lozinka123"}, follow_redirects=False)
    assert unquote(r.headers["location"]) == bad
    age = auth.VERIFY_MAX_AGE_SECONDS
    monkeypatch.setattr(auth, "VERIFY_MAX_AGE_SECONDS", -1)            # every link expired
    assert unquote(c.get(f"/auth/verify?token={token}", follow_redirects=False).headers["location"]) == bad
    monkeypatch.setattr(auth, "VERIFY_MAX_AGE_SECONDS", age)
    db.mark_email_verified("ana@test.local")
    r = c.get(f"/auth/verify?token={token}", follow_redirects=False)
    assert unquote(r.headers["location"]) == "/login?ok=Email+je+već+potvrđen+—+prijavi+se."


def test_the_link_and_the_password_verify_together_and_log_in(clock, monkeypatch):
    """POST /auth/verify: the token read again, the password checked as a
    login checks it, under the login's own throttle for that email and
    this address. A wrong one comes back to the page ("Pogrešna
    lozinka."), nothing verified, a failed login counted: five from one
    address, then the sixth, the right password too, is refused on /login
    (LOGIN_THROTTLED) before it is checked. From another address the right
    one verifies the account (the owner told once), takes its attempt back
    and logs the member in at once, the known device's cookie set, where a
    login lands (/profil?dopuni=1, a fresh account). A login with the right
    password of an unverified account still only sends the link again."""
    from qmt import mailer

    notices, links = [], []
    monkeypatch.setattr(mailer, "send_new_user_notice", lambda owner, email, name: notices.append(email) or True)
    monkeypatch.setattr(mailer, "send_verification_email", lambda to, link, name=None, sex=None: links.append(to) or True)
    db.create_user("ana@test.local", "Ana", auth.hash_password("lozinka123"))
    r = log_in(TestClient(app), "ana@test.local")                       # unverified: the link again, no way in
    assert r.status_code == 200 and links == ["ana@test.local"]
    token = verify_token("ana@test.local")
    c = TestClient(app)

    def post(password: str, client: TestClient = c, addr: str | None = None):
        headers = {"CF-Connecting-IP": addr} if addr else {}
        return client.post("/auth/verify", data={"token": token, "password": password}, headers=headers,
                           follow_redirects=False)

    for _ in range(5):
        r = post("kriva")
        assert unquote(r.headers["location"]) == f"/auth/verify?token={token}&error=Pogrešna lozinka."
    assert auth.THROTTLE.count(("login-email", "ana@test.local")) == 5
    assert "Pogrešna lozinka." in c.get(r.headers["location"]).text                 # the page again, saying so
    r = post("lozinka123")
    assert unquote(r.headers["location"]) == ("/login?error=Previše neuspjelih pokušaja. Pokušaj ponovno za 15 minuta "
                                              "ili postavi novu lozinku.")
    assert db.get_user_by_email("ana@test.local").email_verified is False and notices == []
    other = TestClient(app)
    r = post("lozinka123", other, "203.0.113.5")
    assert r.status_code == 303 and r.headers["location"] == "/profil?dopuni=1"
    ana = db.get_user_by_email("ana@test.local")
    assert ana.email_verified and notices == ["ana@test.local"]
    assert session_of(other)["user_id"] == ana.id and other.cookies.get(auth.KNOWN_COOKIE)
    assert auth.THROTTLE.count(("login", "ana@test.local", "203.0.113.5")) == 0
    assert auth.THROTTLE.count(("login-email", "ana@test.local")) == 5                # the right one taken back
    r = post("lozinka123", TestClient(app), "203.0.113.6")                            # verified now: no second
    assert unquote(r.headers["location"]) == "/login?ok=Email+je+već+potvrđen+—+prijavi+se." and notices == ["ana@test.local"]


def test_a_stranger_who_signs_up_an_address_first_cannot_have_it(monkeypatch):
    """Someone signs up Ana's address with his own password: the link comes
    to her, and opening it changes nothing; she cannot verify with his
    password, which she does not know, and he has no link (his login only
    sends one to her). She signs up herself: the account takes her
    password, name and sex (db.restart_signup), and with it the same link
    verifies the account and logs her in; his password logs no one in."""
    from qmt import mailer

    monkeypatch.setattr(config, "signup_mode", lambda: "open")
    links = []
    monkeypatch.setattr(mailer, "send_verification_email", lambda to, link, name=None, sex=None: links.append(link) or True)
    TestClient(app).post("/signup", data={"name": "Netko", "email": "ana@test.local", "password": "netkova-lozinka",
                                          "sex": "m"}, follow_redirects=False)
    token = links[0].split("token=", 1)[1]
    ana = TestClient(app)
    assert ana.get(f"/auth/verify?token={token}").status_code == 200                  # she opens it: nothing
    r = ana.post("/auth/verify", data={"token": token, "password": "anina-lozinka"}, follow_redirects=False)
    assert "Pogrešna lozinka." in unquote(r.headers["location"])
    assert log_in(TestClient(app), "ana@test.local", "netkova-lozinka", addr="198.51.100.4").status_code == 200
    assert db.get_user_by_email("ana@test.local").email_verified is False
    ana.post("/signup", data={"name": "Ana Horvat", "email": "ana@test.local", "password": "anina-lozinka", "sex": "f"},
             headers={"CF-Connecting-IP": "203.0.113.8"}, follow_redirects=False)
    u = db.get_user_by_email("ana@test.local")
    assert (u.name, u.sex, u.email_verified) == ("Ana Horvat", "f", False)
    r = ana.post("/auth/verify", data={"token": token, "password": "anina-lozinka"},
                 headers={"CF-Connecting-IP": "203.0.113.8"}, follow_redirects=False)
    assert r.headers["location"] == "/profil?dopuni=1" and db.get_user_by_email("ana@test.local").email_verified
    assert said(log_in(TestClient(app), "ana@test.local", "netkova-lozinka", addr="198.51.100.9")) == "wrong"


def test_a_verification_and_a_sign_up_at_once_never_verify_another_password():
    """The page's password is checked (bcrypt's quarter of a second) before
    the account is verified: a sign-up for the address landing in between
    would have had it verified with that sign-up's password. db.verify_email
    verifies only while the hash is still the one checked, under the row
    lock db.restart_signup takes: at once, on two connections, either the
    verification went first (verified, its password; the sign-up changing
    nothing) or the sign-up did (its password, unverified)."""
    first, second = auth.hash_password("prva-lozinka"), auth.hash_password("druga-lozinka")
    for round_ in range(6):
        email = f"ana{round_}@test.local"
        uid = db.create_user(email, "Ana", first).id
        start, out = threading.Barrier(2), {}

        def check():
            start.wait()
            out["verify"] = db.verify_email(email, first)

        def again():
            start.wait()
            out["again"] = db.restart_signup(uid, second, "Ana", "f")

        threads = [threading.Thread(target=check), threading.Thread(target=again)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        u = db.get_user(uid)
        if u.email_verified:
            assert out["verify"] is True and out["again"] is None and u.password_hash == first, round_
        else:
            assert out["verify"] is None and out["again"] is not None and u.password_hash == second, round_
    db.create_user("iva@test.local", "Iva", first)
    assert db.verify_email("iva@test.local", second) is None and db.verify_email("nitko@test.local", first) is None
    assert db.verify_email("iva@test.local", first) is True and db.verify_email("iva@test.local", first) is False
    assert db.mark_email_verified("iva@test.local") is False and db.mark_email_verified("nitko@test.local") is None


def test_the_auth_emails_window_count_is_no_key_of_the_logins_throttle():
    """The window's count of the auth emails lived in THROTTLE, whose LRU
    cap lets ten thousand other keys push a key out: its count started
    again. It has an instance of its own (auth.THROTTLE_MAIL), as the
    day's has (THROTTLE_DAY)."""
    assert auth.take_auth_email() and auth.THROTTLE_MAIL.count(("auth-emails",)) == 1
    for n in range(auth.THROTTLE_MAX_KEYS + 5):
        auth.THROTTLE.take({("login-addr", f"198.51.{n // 256}.{n % 256}"): 50})
    assert len(auth.THROTTLE._hits) == auth.THROTTLE_MAX_KEYS and ("auth-emails",) not in auth.THROTTLE._hits
    assert auth.THROTTLE_MAIL.count(("auth-emails",)) == 1 == auth.THROTTLE_DAY.count(("auth-emails",))


def test_an_address_cloudflare_did_not_give_is_the_connections_own(clock):
    """A CF-Connecting-IP that is no address was the throttle's address as
    it came, any text up to a header's size, each a key of its own: it is
    not used, the connection's own address counts (6.12.2026, the second
    batch): five wrong passwords under five made-up headers are the
    connection's five, and the sixth is refused."""
    from starlette.requests import Request as R

    from qmt.web.app import _client_addr

    def addr(header: str | None, client: str = "198.51.100.3") -> str:
        headers = [(b"cf-connecting-ip", header.encode())] if header is not None else []
        return _client_addr(R({"type": "http", "headers": headers, "client": (client, 1)}))

    assert addr("ne-adresa") == addr("x" * 4000) == addr("") == addr(None) == "198.51.100.3"
    assert addr("ne-adresa", "2001:db8:1:2::7") == "2001:db8:1:2::/64" and addr("203.0.113.9") == "203.0.113.9"
    member("ivan@test.local")
    c = TestClient(app)
    for n in range(5):
        assert said(log_in(c, "ivan@test.local", "kriva", addr=f"ne-adresa-{n}")) == "wrong"
    assert said(log_in(c, "ivan@test.local", addr="jos-jedna")) == "throttled"
    assert auth.THROTTLE.count(("login", "ivan@test.local", "testclient")) == 5
