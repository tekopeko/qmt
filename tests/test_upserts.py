"""Two first saves of one row at once (29.11.2026): an edited text
(db.set_copy, site_copy's key) and a member's questionnaire
(db.save_onboarding, onboarding_responses' unique user_id). Each read the
row and inserted when there was none, so two first saves at once both
inserted and the second broke on the key, a 500; each is one INSERT … ON
CONFLICT DO UPDATE now, the later save's values standing.

Each race is made exact: a first save is held open on its own connection,
its row inserted and not yet committed, while the function under test runs
in a thread and waits on the key (counted in pg_stat_activity); then the
first commits, and the second must answer as any save does."""

from __future__ import annotations

import json
import os
import threading
import time

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest
from sqlalchemy import select, text as sa_text

from qmt import auth, db
from qmt.models import Base, OnboardingResponse, SiteCopy


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


def _lock_waiters() -> int:
    """How many client connections to the test database wait on a lock now
    (tests/test_booking.py's), asked afresh."""
    with db.engine.connect() as conn:
        return conn.execute(sa_text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                                    "AND backend_type = 'client backend' AND wait_event_type = 'Lock'")).scalar_one()


def _second_save_waits_then_answers(first_sql: str, params: dict, second) -> list:
    """The first save held open (`first_sql` run, not committed) while
    `second` runs in a thread and waits on the key; then the first commits.
    The exceptions `second` raised ([] for none)."""
    errors: list = []

    def run():
        try:
            second()
        except Exception as e:                                       # pragma: no cover - asserted below
            errors.append(e)

    conn = db.engine.connect()
    tx = conn.begin()
    conn.execute(sa_text(first_sql), params)
    th = threading.Thread(target=run)
    th.start()
    try:
        for _ in range(100):
            if _lock_waiters():
                break
            time.sleep(0.05)
        assert _lock_waiters() == 1                                  # the second waits on the first's key
    finally:
        tx.commit()
        conn.close()
    th.join(timeout=10)
    assert not th.is_alive()
    return errors


def test_two_first_saves_of_one_text_at_once_both_answer():
    """Two editors' first save of one text: both fine, the row holds one of
    the two texts (the later one's), one row."""
    errors = _second_save_waits_then_answers(
        "INSERT INTO site_copy (key, text) VALUES ('hero.kicker', 'Prvi urednik')", {},
        lambda: db.set_copy("hero.kicker", "Drugi urednik", None))
    assert errors == []
    with db.session_scope() as s:
        rows = list(s.scalars(select(SiteCopy)))
    assert [(r.key, r.text) for r in rows] == [("hero.kicker", "Drugi urednik")]
    db.set_copy("hero.kicker", "", None)                              # an emptied text stays a row, as ever
    assert db.copy_texts() == {"hero.kicker": ""}


def test_two_first_submits_of_the_questionnaire_at_once_both_answer():
    """A member's two first submits of the upitnik: both fine, one row, its
    fields every one the later submit's."""
    u = db.create_user("ivan@test.local", "Ivan", auth.hash_password("lozinka123"))
    errors = _second_save_waits_then_answers(
        "INSERT INTO onboarding_responses (user_id, answers, score, level, goal, version, pain_high, needs_review) "
        "VALUES (:u, '{}', 3.0, 'pocetna', 'cijelo', 2, false, false)", {"u": u.id},
        lambda: db.save_onboarding(u.id, json.dumps({"q1": "Snaga"}), 6.4, "srednja", "cijelo", pain_level=4,
                                   pain_high=False, needs_review=True, consented_at=None))
    assert errors == []
    with db.session_scope() as s:
        rows = list(s.scalars(select(OnboardingResponse)))
    assert [(r.user_id, json.loads(r.answers), r.score, r.level, r.pain_level, r.needs_review) for r in rows] == [
        (u.id, {"q1": "Snaga"}, 6.4, "srednja", 4, True)]
    db.save_onboarding(u.id, json.dumps({"q1": "Pokretljivost"}), 2.0, "pocetna", "cijelo", version=1,
                       pain_level=None, pain_high=True, needs_review=False, consented_at=None)
    r = db.get_onboarding(u.id)                                     # a refill replaces every field, as before
    assert (json.loads(r.answers), r.score, r.level, r.version, r.pain_level, r.pain_high, r.needs_review) == (
        {"q1": "Pokretljivost"}, 2.0, "pocetna", 1, None, True, False)
