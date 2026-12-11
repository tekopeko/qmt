# Dropping `users.calendar_token`: one more release

The calendar link went on 8.12.2026 (99606fb); its column is still in the
database, unused. It cannot go in one step: `deploy.sh` rolls back to the
previous image when a new one is unhealthy, and an image whose `User` still
has the column cannot start on a database without it.

1. **Done in the release of 11.12.2026:** the `calendar_token` line is out of
   `models.User` (and the scan's allowance for it out of `tests/test_gcal.py`).
   No migration: the column stays in the database, and both that image and
   the one before it run on it.
2. **The next release:** add the migration (`f74b0a3dc5e6`, the file
   beside this one, to `alembic/versions/` as `.py`; `down_revision`
   `93ad451b36ea`, `bookings.added_by` of 10.12.2026, unless another migration came in between) and its test (the
   snippet beside this one, into `tests/test_gcal.py`). A rollback of that
   release finds an image that no longer names the column.

Delete this folder when step 2 is live.
