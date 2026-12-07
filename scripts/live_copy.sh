#!/bin/sh
# Production's data on the laptop, to look at a branch with the real state
# before it goes live (7.12.2026, the owner, of the designer's design: "not yet
# live, the page is already being used … pull the remote database to the local
# one and lets locally host the current state of the app").
#
#     sh scripts/live_copy.sh pull 78.232.63.3   # production -> the local database qmt_kopija (replaced)
#     sh scripts/live_copy.sh serve              # this checkout on it: http://localhost:8101
#     dropdb qmt_kopija                          # when the looking is done: it holds real members
#
# pull: a fresh pg_dump streamed from the box (the box is only read; no file
# stays on it, and the laptop's copy of the dump is deleted), restored into a
# LOCAL database of its own. The dev database (qmt, the demo seed the audit and
# the tests' logins live in) is not touched. Then, before anything can run on
# it, every push device and the push key pair are deleted: the keys live in the
# database, so a local server on an untouched copy would send tomorrow's
# termini to the members' phones a second time, signed as production.
#
# serve: this checkout on the copy, with every live key blank whatever .env
# holds (R2: an upload or a delete here would land in production's bucket, so
# the members' photos and files do not show; Resend: no email leaves; Stripe),
# the owner read from the webhost checkout's env file and never printed, its
# own SECRET_KEY and the name localhost, so the dev server's cookie
# (127.0.0.1:8100, other people under the same ids) is not this one's. The
# password is production's own: the owner types his.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DB=qmt_kopija
PORT=8101

case "${1:-}" in
pull)
    HOST="${2:?usage: live_copy.sh pull <box ip>}"
    SSH="ssh -o IPQoS=none root@$HOST"
    TMP="$(mktemp -d)"
    trap 'rm -rf "$TMP"' EXIT
    $SSH 'cd /opt/webhost && docker compose exec -T db pg_dump -U qmt -d qmt | gzip' > "$TMP/dump.sql.gz"
    gzip -t "$TMP/dump.sql.gz"
    gunzip -c "$TMP/dump.sql.gz" | tail -5 | grep -q 'PostgreSQL database dump complete' \
        || { echo "the dump is not whole" >&2; exit 1; }

    dropdb --if-exists --force "$DB"
    createdb "$DB"
    # the dump is Postgres 18's; its \restrict lines are a newer psql's
    gunzip -c "$TMP/dump.sql.gz" | grep -v '^\\restrict\|^\\unrestrict' | psql -q -X "$DB" >/dev/null 2>"$TMP/restore.log" || true
    psql -X -q -v ON_ERROR_STOP=1 "$DB" -c 'begin; delete from push_devices; delete from push_keys; commit;'

    # the copy is whole when its counts are the box's
    COUNTS="select (select count(*) from users) || ' accounts, ' || (select count(*) from bookings) || ' bookings, ' || (select count(*) from memberships) || ' memberships, ' || (select count(*) from exercises) || ' exercises, schema ' || (select version_num from alembic_version)"
    THERE="$($SSH "cd /opt/webhost && docker compose exec -T db psql -U qmt -d qmt -At -c \"$COUNTS\"" | tr -d '\r')"
    HERE="$(psql -X -At "$DB" -c "$COUNTS")"
    [ "$THERE" = "$HERE" ] || { echo "the copy differs from production: here $HERE, there $THERE" >&2; exit 1; }
    echo "$DB: $HERE; push devices and keys removed"
    ;;
serve)
    ENVFILE="${QMT_PROD_ENV:-$ROOT/../webhost/env/qmt.env}"
    OWNER="$(sed -n 's/^OWNER_EMAIL=//p' "$ENVFILE" | tr -d "\"' \r")"
    [ -n "$OWNER" ] || { echo "no OWNER_EMAIL in $ENVFILE" >&2; exit 1; }
    psql -X -At "$DB" -c 'select 1' >/dev/null 2>&1 || { echo "no $DB yet: sh scripts/live_copy.sh pull <box ip>" >&2; exit 1; }
    [ "$(psql -X -At "$DB" -c 'select (select count(*) from push_devices) + (select count(*) from push_keys)')" = 0 ] \
        || { echo "$DB still holds push devices or keys: pull again" >&2; exit 1; }
    cd "$ROOT"
    export DATABASE_URL="postgresql+psycopg:///$DB" OWNER_EMAIL="$OWNER" SECRET_KEY=local-copy-of-production ENV=development
    export R2_ACCOUNT_ID= R2_ACCESS_KEY_ID= R2_SECRET_ACCESS_KEY= R2_BUCKET= RESEND_API_KEY= STRIPE_SECRET_KEY= STRIPE_WEBHOOK_SECRET=
    "$ROOT/.venv/bin/alembic" upgrade head      # a branch with a migration of its own
    exec "$ROOT/.venv/bin/python" serve.py --host "${2:-localhost}" --port "$PORT"
    ;;
*)
    echo "usage: live_copy.sh pull <box ip> | serve [host]" >&2
    exit 2
    ;;
esac
