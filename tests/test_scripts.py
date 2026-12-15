"""The scripts' own rules. scripts/seed_demo.py is a dev RESET (it wipes the
timetable, the bookings, the plans, the trainings): since 29.11.2026 its
guard, reset_refused, a pure function, refuses any database but the local
dev one, `qmt` reached through the socket or localhost with no password,
QMT_ALLOW_RESET=1 the one way around it, and production always. The
script's main is never run here.

start.sh's migration step (qmt.migrate, 10.12.2026): `alembic upgrade head`,
except on a database a newer release already migrated, where it runs none
and the image serves, so deploy.sh's rollback to the previous image can
start. The upgrade itself is never run here (its command is replaced).

The design audit's landscape pass (.claude/skills/qmt-design/scripts/audit.py,
15.12.2026): its screens, read from the script, which is never run here."""

from __future__ import annotations

import importlib.util
import os
import pathlib
import sys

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


# ---------- start.sh's migration step (qmt.migrate, 10.12.2026) ----------

NOT_OURS = "f" * 12              # a revision no migration of this checkout carries


def _migrations():
    from alembic.script import ScriptDirectory

    from qmt import migrate

    return ScriptDirectory.from_config(migrate.alembic_config())


def test_only_a_revision_this_checkout_has_no_migration_for_is_unknown():
    """What "the database is newer" means: a revision in its alembic_version
    that alembic/versions holds no file for. Every revision of the chain is
    known, the head too; a database no migration has touched has none."""
    from qmt import migrate

    script = _migrations()
    ours = [r.revision for r in script.walk_revisions()]
    assert len(ours) > 1 and NOT_OURS not in ours
    assert migrate.unknown_revisions(ours, script) == []
    assert migrate.unknown_revisions(script.get_heads(), script) == []
    assert migrate.unknown_revisions((), script) == []
    assert migrate.unknown_revisions((NOT_OURS,), script) == [NOT_OURS]
    assert migrate.unknown_revisions((ours[-1], NOT_OURS, ours[0]), script) == [NOT_OURS]


def _run(monkeypatch, heads, upgrade=None):
    """qmt.migrate.main() with the database at `heads`; the upgrades it
    asked for (the command replaced: no migration runs in the suite)."""
    from qmt import migrate

    asked = []

    def record(cfg, revision):
        asked.append(revision)
        if upgrade is not None:
            raise upgrade

    monkeypatch.setattr(migrate, "database_heads", lambda: tuple(heads))
    monkeypatch.setattr(migrate.command, "upgrade", record)
    return migrate.main(), asked


def test_a_database_newer_than_the_image_gets_no_migration_and_the_start_goes_on(monkeypatch, capsys):
    """The rollback's case (the owner, 10.12.2026: "yes, add the rollback fix
    too"): a newer release migrated the database and failed, deploy.sh
    starts the previous image. It runs no migration, says so in one line
    that names the revision, and ends well, so start.sh goes on to uvicorn.
    Before, `alembic upgrade head` stopped on the unknown revision and the
    previous image never started either."""
    status, asked = _run(monkeypatch, (NOT_OURS,))
    assert status == 0 and asked == []
    said = capsys.readouterr().out
    assert "[migrate] THE DATABASE IS NEWER THAN THIS IMAGE" in said and NOT_OURS in said
    assert "No migration is run" in said


def test_a_database_the_image_knows_is_upgraded_to_its_head_as_before(monkeypatch, capsys):
    """Every other start is `alembic upgrade head`: a fresh database, one
    behind this image, one at its head. Nothing is said."""
    script = _migrations()
    head = script.get_heads()[0]
    behind = script.get_revision(head).down_revision
    assert behind and behind != head
    for heads in ((), (behind,), (head,)):
        status, asked = _run(monkeypatch, heads)
        assert status == 0 and asked == ["head"], heads
    assert "[migrate]" not in capsys.readouterr().out


def test_an_upgrade_that_fails_still_ends_the_start(monkeypatch):
    """A migration that fails is fatal as it was (start.sh's `set -e`): the
    exception is not swallowed, only the newer database is let through."""
    with pytest.raises(RuntimeError):
        _run(monkeypatch, (), upgrade=RuntimeError("the migration failed"))


def test_the_database_s_revisions_are_read_from_the_app_s_own_database():
    """database_heads asks the database config names (here the suite's): a
    tuple of revision ids, empty where no migration made the schema."""
    from qmt import migrate

    heads = migrate.database_heads()
    assert isinstance(heads, tuple) and all(isinstance(h, str) and h for h in heads)


def test_start_sh_migrates_through_the_step_that_lets_a_newer_database_through():
    """The image's start: `set -e`, then qmt.migrate, then uvicorn, and no
    bare `alembic upgrade` (which would bring the dead rollback back)."""
    lines = [ln.strip() for ln in (ROOT / "start.sh").read_text(encoding="utf-8").splitlines()]
    code = [ln for ln in lines if ln and not ln.startswith("#")]
    assert code.index("set -e") < code.index("python -m qmt.migrate") < next(
        i for i, ln in enumerate(code) if ln.startswith("exec uvicorn "))
    assert not any(ln.startswith("alembic ") for ln in code)
    assert (ROOT / "start.sh").stat().st_mode & 0o111, "start.sh must stay executable (the image's CMD)"


def test_the_design_audit_has_a_pass_for_screens_on_their_side(monkeypatch):
    """--landscape (15.12.2026, the owner: "The app should have a vertical
    and a horizontal mode on phones, tablets etc") walks two phones on their
    side, 844 x 390 and 740 x 360, and a tablet both ways, 1024 x 768 and
    768 x 1024, each a touch device, in the dark theme; the phone pass (the
    Stop hook's) and the full run walk what they walked, 900px tall, touch
    below 500px; --landscape with --phone or --save-baseline is refused."""
    pytest.importorskip("playwright")
    path = ROOT / ".claude" / "skills" / "qmt-design" / "scripts" / "audit.py"

    def views(*flags):
        monkeypatch.setattr(sys, "argv", ["audit.py", *flags])
        spec = importlib.util.spec_from_file_location("qmt_design_audit", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return [(theme, w, h, touch) for theme, w, h, touch, _ in mod.VIEWS]

    assert views("--landscape") == [("dark", 844, 390, True), ("dark", 740, 360, True),
                                    ("dark", 1024, 768, True), ("dark", 768, 1024, True)]
    assert views("--phone") == [("dark", 390, 900, True), ("dark", 360, 900, True)]
    assert views() == [("dark", 1280, 900, False), ("dark", 390, 900, True), ("dark", 360, 900, True),
                       ("light", 1280, 900, False), ("light", 390, 900, True)]
    for refused in (("--landscape", "--phone"), ("--landscape", "--save-baseline")):
        with pytest.raises(SystemExit):
            views(*refused)
