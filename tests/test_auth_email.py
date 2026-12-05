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
    """The throttle's clock, moved by hand: [seconds]."""
    now = [1000.0]
    monkeypatch.setattr(auth.THROTTLE, "clock", lambda: now[0])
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

    from urllib.parse import unquote
    token = auth.make_verify_token("ivan@test.local")
    r = c.get(f"/auth/verify?token={token}", follow_redirects=False)
    assert "potvrđen" in unquote(r.headers["location"])

    r = c.post("/login", data={"email": "ivan@test.local", "password": "lozinka123"},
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


def test_owner_notified_once_on_first_verification(monkeypatch):
    from qmt import mailer

    sent = []
    monkeypatch.setattr(mailer, "send_new_user_notice",
                        lambda owner, email, name: sent.append((owner, email, name)) or True)

    c = TestClient(app)
    signup(c)
    token = auth.make_verify_token("ivan@test.local")
    c.get(f"/auth/verify?token={token}", follow_redirects=False)
    assert sent == [("trener@test.local", "ivan@test.local", "Ivan")]

    # a re-clicked link verifies nothing new -> no second notice
    c.get(f"/auth/verify?token={token}", follow_redirects=False)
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
    token = auth.make_verify_token("trener@test.local")
    c.get(f"/auth/verify?token={token}", follow_redirects=False)
    assert sent == []


def test_notice_failure_never_blocks_verification(monkeypatch):
    from qmt import mailer

    def boom(*a):
        raise RuntimeError("resend down")

    monkeypatch.setattr(mailer, "send_new_user_notice", boom)
    c = TestClient(app)
    signup(c)
    token = auth.make_verify_token("ivan@test.local")
    r = c.get(f"/auth/verify?token={token}", follow_redirects=False)
    from urllib.parse import unquote
    assert "potvrđen" in unquote(r.headers["location"])   # verified regardless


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


def test_an_address_signs_up_five_times_in_fifteen_minutes_at_most(clock, monkeypatch):
    """A sixth sign-up from one address is refused with its sentence, no
    account made; another address may."""
    from qmt import mailer

    monkeypatch.setattr(mailer, "send_verification_email", lambda to, link, name=None, sex=None: True)
    monkeypatch.setattr(config, "signup_mode", lambda: "open")               # as it will be
    c = TestClient(app)
    for n in range(5):
        assert signup(c, f"m{n}@test.local").status_code == 200
    r = signup(c, "m5@test.local")
    assert r.status_code == 303 and "Previše pokušaja registracije" in unquote(r.headers["location"])
    assert db.get_user_by_email("m5@test.local") is None
    other = c.post("/signup", data={"name": "Ivan", "email": "m5@test.local", "password": "lozinka123", "sex": "f"},
                   headers={"CF-Connecting-IP": "203.0.113.7"}, follow_redirects=False)
    assert other.status_code == 200 and db.get_user_by_email("m5@test.local") is not None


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
