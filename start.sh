#!/bin/sh
# Migrate, then serve. $PORT is the env file's (8000 on the box: compose maps
# 127.0.0.1:8001 to it, the healthcheck probes it).
set -e
alembic upgrade head
exec uvicorn qmt.web.app:app --host 0.0.0.0 --port "${PORT:-8000}"
