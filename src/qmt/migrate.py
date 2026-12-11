"""The image's migration step (start.sh runs it before uvicorn): `alembic
upgrade head`, except on a database that is NEWER than this image.

Why the exception (10.12.2026, the owner: "yes, add the rollback fix too").
`../webhost/deploy.sh` keeps the running image as `:prev` and starts it again
when a new release never becomes healthy. Until now that way back failed in
exactly the case it is for: a release whose migration had already run left
the database at a revision the previous image does not have, its start ran
`alembic upgrade head`, Alembic answered "Can't locate revision identified
by …", and the previous image never started either (found on 9.12.2026 with
the tree before a0e23ad136d0 on a database at it). The site would then have
stayed down until a dump was restored by hand or a fix shipped.

So: when the database's revision is one this image's `alembic/versions` does
not hold, a newer release migrated it. This image then runs NO migration,
says so in one loud line, and serves on the newer schema. That works where
the newer release only added to the schema (a column, a table, a constraint
the old code satisfies), which is the usual release; a release that removes
or renames what the old code reads is split over two releases for this very
reason (as users.calendar_token went: the model's line on 10.12.2026,
migration f74b0a3dc5e6 a release later), and where it is not, the
dump taken before the deploy stays the way back. The exception protects from
the release AFTER the one that first carries it: an image older than this
file still stops on a newer database.

Every other case is `alembic upgrade head` as before, a failure of it fatal
(start.sh's `set -e`): a fresh database, one behind this image, one at its
head. A database nobody can reach fails here as it did there.
"""

from __future__ import annotations

from typing import Iterable

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from . import config


def alembic_config() -> Config:
    """The repo's alembic.ini (in the image /app/alembic.ini: PROJECT_ROOT),
    wherever the process was started from; env.py puts the app's
    DATABASE_URL in it."""
    return Config(str(config.PROJECT_ROOT / "alembic.ini"))


def database_heads() -> tuple[str, ...]:
    """The revision(s) the database is at: its alembic_version's rows, none
    for a database no migration has touched yet."""
    engine = create_engine(config.DATABASE_URL, poolclass=NullPool)
    try:
        with engine.connect() as conn:
            return tuple(MigrationContext.configure(conn).get_current_heads())
    finally:
        engine.dispose()


def unknown_revisions(heads: Iterable[str], script: ScriptDirectory) -> list[str]:
    """Those of `heads` that `script` (this image's alembic/versions) holds
    no migration for: Alembic's own lookup, so "unknown" here is exactly
    what `upgrade head` would have stopped on."""
    unknown = []
    for rev in heads:
        try:
            script.get_revision(rev)
        except CommandError:
            unknown.append(rev)
    return unknown


def main() -> int:
    """Migrate to this image's head, or leave a newer database alone (the
    module's docstring). Returns the process's exit status; an error of the
    upgrade itself is raised, which ends start.sh."""
    cfg = alembic_config()
    ahead = unknown_revisions(database_heads(), ScriptDirectory.from_config(cfg))
    if ahead:
        print(f"[migrate] THE DATABASE IS NEWER THAN THIS IMAGE: it is at {', '.join(ahead)}, a revision "
              "this image has no migration for (a newer release migrated it; this is a rollback). "
              "No migration is run; serving on the newer schema.", flush=True)
        return 0
    command.upgrade(cfg, "head")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
