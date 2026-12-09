# Dropping `users.calendar_token`: two more releases, in this order

The calendar link went on 8.12.2026 (99606fb); its column is still in the
database and in `models.User`, unused. It cannot go in one step: `deploy.sh`
rolls back to the previous image when a new one is unhealthy, and an image
whose `User` still has the column cannot start on a database without it.

1. **Next release:** remove the `calendar_token` line from `models.User`
   (and the scan's allowance for it in `tests/test_gcal.py`). No migration:
   the column stays in the database, and both this image and the one before
   run on it.
2. **The release after that:** add the migration (`f74b0a3dc5e6`, the file
   beside this one, to `alembic/versions/` as `.py`; `down_revision`
   `a0e23ad136d0`, the payment day's of 9.12.2026, unless another migration came in between) and its test (the
   snippet beside this one, into `tests/test_gcal.py`). A rollback of that
   release finds an image that no longer names the column.

Delete this folder when step 2 is live.
