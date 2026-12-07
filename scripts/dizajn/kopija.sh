#!/bin/sh
# The designer's bundle shows the app as it is LIVE (6.12.2026, the owner, of
# the first bundle, built from the dev seed: "the "pilates za cure" does not
# exist on the current deploy of the page … What is going on"): its texts,
# announcements, prices, cards, timetable, exercises and programmes are
# production's; its people are only the demo accounts.
#
#     sh scripts/dizajn/kopija.sh 78.232.63.3     # then: python scripts/dizajn/build.py
#
# It copies the newest dump on the box (/opt/backups/qmt-*.sql.gz; the box
# itself is only read), restores it into a LOCAL database qmt_dizajn
# (replaced), and at once, in one transaction, removes every person but the
# staff and the @example.com demo accounts (anonimiziraj.sql: the staff
# renamed, every password, message, push device, action log and broadcast
# gone, the bank account the test one), then deletes the dump's copy. The
# owner's account is found on the box by OWNER_EMAIL without printing it.
set -eu
HOST="${1:?usage: kopija.sh <box ip>}"
HERE="$(cd "$(dirname "$0")" && pwd)"
SSH="ssh -o IPQoS=none root@$HOST"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

DUMP="$($SSH 'ls -t /opt/backups/qmt-*.sql.gz | head -1')"
OWNER="$($SSH 'cd /opt/webhost && E=$(docker compose exec -T qmt printenv OWNER_EMAIL | tr -d "\r\n"); docker compose exec -T db psql -U qmt -d qmt -At -c "select id from users where email = '"'"'$E'"'"'"')"
case "$OWNER" in ''|*[!0-9]*) echo "the owner's account was not found" >&2; exit 1 ;; esac
scp -q -o IPQoS=none "root@$HOST:$DUMP" "$TMP/dump.sql.gz"
gzip -t "$TMP/dump.sql.gz"

dropdb --if-exists qmt_dizajn
createdb qmt_dizajn
# the dump is Postgres 18's; its \restrict lines are a newer psql's
gunzip -c "$TMP/dump.sql.gz" | grep -v '^\\restrict\|^\\unrestrict' | psql -q -X qmt_dizajn >/dev/null 2>"$TMP/restore.log" || true
psql -X -q -v ON_ERROR_STOP=1 -v owner="$OWNER" qmt_dizajn -f "$HERE/anonimiziraj.sql"
# the newest dump may be older than the code (7.12.2026: taken before a
# deploy's migration): the copy is brought to this checkout's schema, or
# build.py's pages would ask for a column it lacks
(cd "$HERE/../.." && DATABASE_URL="postgresql+psycopg:///qmt_dizajn" R2_ACCOUNT_ID= R2_ACCESS_KEY_ID= R2_SECRET_ACCESS_KEY= R2_BUCKET= RESEND_API_KEY= .venv/bin/alembic upgrade head >/dev/null 2>&1) \
    || { echo "the copy could not be brought to the code's schema (alembic upgrade head)" >&2; exit 1; }
psql -X -q qmt_dizajn -c 'vacuum full'
echo "qmt_dizajn: $(psql -At qmt_dizajn -c 'select count(*) from users') accounts, from $(basename "$DUMP")"
