"""The scripts' own rules. scripts/seed_demo.py is a dev RESET (it wipes the
timetable, the bookings, the plans, the trainings): since 29.11.2026 its
guard, reset_refused, a pure function, refuses any database but the local
dev one, `qmt` reached through the socket or localhost with no password,
QMT_ALLOW_RESET=1 the one way around it, and production always. The
script's main is never run here."""

from __future__ import annotations

import importlib.util
import os
import pathlib

# the seed imports qmt: never the dev database (every module points qmt at
# qmt_test before anything imports it)
os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def seed():
    path = ROOT / "scripts" / "seed_demo.py"
    spec = importlib.util.spec_from_file_location("seed_demo_guard", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_dev_seed_resets_the_local_dev_database_alone(seed):
    """Allowed: the dev database as config's default names it (the local
    socket), on localhost or 127.0.0.1, with a user and no password.
    Refused: another database's name (the test database, a tunnel to
    another), another host (the box's compose service, a public address), a
    URL with a password (a tunnel to production's own qmt carries the qmt
    role's), garbage; QMT_ALLOW_RESET=1 lets any of those through, but never
    production (ENV=production, or a Railway URL)."""
    ok = ("postgresql+psycopg:///qmt", "postgresql+psycopg://localhost/qmt", "postgresql+psycopg://127.0.0.1:5432/qmt",
          "postgresql+psycopg://tvrtko@localhost/qmt", "postgresql+psycopg://localhost:5433/qmt")
    for url in ok:
        assert seed.reset_refused(url, False, None) is None, url
    not_dev = ("postgresql+psycopg:///qmt_test", "postgresql+psycopg://localhost/qmt2",
               "postgresql+psycopg://qmt:tajna@localhost:15432/qmt", "postgresql+psycopg://qmt:tajna@127.0.0.1/qmt",
               "postgresql+psycopg://qmt:tajna@db:5432/qmt", "postgresql+psycopg://203.0.113.9/qmt",
               "postgresql+psycopg://localhost.evil.example/qmt", "nije url")
    for url in not_dev:
        assert seed.reset_refused(url, False, None) == seed.REFUSED_NOT_DEV, url
        assert seed.reset_refused(url, False, "1") is None, url                 # the one way around it
        assert seed.reset_refused(url, False, "yes") == seed.REFUSED_NOT_DEV, url
    for url in ok + not_dev:
        assert seed.reset_refused(url, True, "1") == seed.REFUSED_PROD, url     # production: never
    for url in ("postgresql+psycopg://u:p@x.railway.internal:5432/railway", "postgresql://u@h.rlwy.net:1/qmt"):
        assert seed.reset_refused(url, False, "1") == seed.REFUSED_PROD, url
    assert "QMT_ALLOW_RESET=1" in seed.REFUSED_NOT_DEV and "produkciju" in seed.REFUSED_PROD
