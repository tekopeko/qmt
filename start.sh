#!/bin/sh
# Migrate, then serve. $PORT is the env file's (8000 on the box: compose maps
# 127.0.0.1:8001 to it, the healthcheck probes it).
#
# The migration step is qmt.migrate (10.12.2026), not a bare
# `alembic upgrade head`: the same upgrade, except that on a database a NEWER
# release already migrated (deploy.sh rolling back to this image) it runs
# none and serves, where the bare command stopped on the unknown revision and
# the rollback never started. tests/test_scripts.py holds this line.
set -e
python -m qmt.migrate
exec uvicorn qmt.web.app:app --host 0.0.0.0 --port "${PORT:-8000}"
