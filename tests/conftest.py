"""Suite-wide environment, set before any test module imports the app."""
import os

# The suite never sees the laptop's live keys (29.11.2026): the dev .env holds
# a live Resend key and production's R2 bucket, and config.py loads it. Set
# here, before anything imports qmt, each to empty: load_dotenv never
# overrides a variable that is set, even to "" (tests/test_auth_email.py's
# test_the_suite_sees_no_live_key holds it). The modules' own R2 fixtures
# stay as they were. Since 7.12.2026 Google's two too: the login with
# Google is dormant in the suite, and a test switches it on by setting
# config's values (tests/test_google.py). Since 8.12.2026 the Google
# Calendar connection's switch and its testers' list: off in the suite, a
# test switches it on with its own environment (tests/test_gcal.py).
for _key in ("RESEND_API_KEY", "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET",
             "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
             "GOOGLE_CALENDAR", "GOOGLE_CALENDAR_TESTERS"):
    os.environ[_key] = ""

import pytest

# The suite opens accounts through /signup, the way invited members did before
# registration closed on 28.9.2026. Production runs with SIGNUP_MODE unset,
# which means closed; test_signup_is_closed_by_default_and_members_still_log_in
# covers that state.
os.environ.setdefault("SIGNUP_MODE", "invite")


@pytest.fixture(scope="session", autouse=True)
def _cheap_password_hashes():
    """The suite's passwords are hashed at bcrypt's lowest cost (27.11.2026;
    the owner agreed: measured that day, a test member cost 0.24 s to make
    and 0.24 s to log in, minutes of every run). The live site's cost is the
    constant in auth.py, which no setting reaches: this fixture changes the
    module's value in the suite's own process alone (the browser tests'
    server is a thread of it). A check costs what the hash says, so logging
    in a member made here is cheap too.
    test_a_password_is_hashed_at_full_cost_outside_the_suite holds the
    constant."""
    from qmt import auth

    auth.BCRYPT_ROUNDS = 4
    yield


@pytest.fixture(autouse=True)
def _no_notification_leaves_the_suite(monkeypatch):
    """No test posts to a push service (30.11.2026): the one request
    push.py makes fails here unless a test puts its own in place."""
    from qmt import push

    def refused(url, body, headers):
        raise AssertionError("the suite sends no notification")

    monkeypatch.setattr(push, "_post", refused)
    yield


@pytest.fixture(autouse=True)
def _no_request_reaches_google(monkeypatch):
    """No test calls Google (8.12.2026): the one function google.py sends a
    request with refuses here, unless a test puts its own in place
    (tests/test_gcal.py's in-memory calendar; tests/test_google.py replaces
    the sign-in's _post above it)."""
    from qmt import google

    def refused(method, url, **kwargs):
        raise AssertionError("the suite calls no Google")

    monkeypatch.setattr(google, "_send", refused)
    yield


@pytest.fixture(autouse=True)
def _no_held_calendar_between_tests():
    """A making of a member's Google calendar that failed is held back in
    this process's memory, by his id (gcal_sync._make, 11.12.2026), and
    every test's accounts start at id 1 again: emptied before every test, so
    none finds its member held by another's failure."""
    from qmt import gcal_sync

    gcal_sync._MAKES.clear()
    yield


@pytest.fixture(autouse=True)
def _no_login_throttle_between_tests():
    """The login's throttle (auth.THROTTLE, 29.11.2026) counts in this
    process's memory, the browser tests' server threads' too, and the suite
    logs in thousands of times from one address ("testclient", 127.0.0.1):
    emptied before every test, so no test meets another's counts. Within a
    test only a wrong password (or an email with no account) counts, a right
    one taking its count back, and no test fails five logins of one email
    but the throttle's own (tests/test_auth_email.py). Since 6.12.2026 the
    counts of the emails a stranger can make the app send too, the
    window's and the day's (auth.THROTTLE_MAIL, THROTTLE_DAY): the suite
    signs up thousands of accounts a run, and their caps would refuse a
    later test's email."""
    from qmt import auth

    auth.THROTTLE.clear()
    auth.THROTTLE_MAIL.clear()
    auth.THROTTLE_DAY.clear()
    yield


@pytest.fixture(scope="session", autouse=True)
def _no_table_the_models_dropped():
    """The test database outlives a checkout, and a table a migration
    dropped stays in it with its foreign keys to tables the models keep,
    which stops every module's Base.metadata.drop_all. program_items went
    on 30.10.2026 (migration 7c3bf996c983, the programmes' days), and
    gym_training_parts on 27.11.2026 (migration 9b4e2d7f1c58, a gym
    training's blocks; its key points at gym_trainings): dropped once,
    before the first test, from the database the suite uses (every module
    points qmt at qmt_test before it imports it)."""
    from sqlalchemy import text

    from qmt import db

    with db.engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS program_items CASCADE"))
        conn.execute(text("DROP TABLE IF EXISTS gym_training_parts CASCADE"))
    yield
