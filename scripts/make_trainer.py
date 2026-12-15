"""Grant (or revoke) the trainer role or the admin's — out of band, beside /korisnici.

Sign-up never grants it: without email verification, deriving admin from a
self-asserted address would hand the studio to whoever registers the trainer's
email first.

Since 15.12.2026 (the roles: docs/staff.md) a trainer is staff without the
admin's rights (a Trener), and --admin grants those rights too (an admin is
always staff). --revoke takes the trainer role away, the admin's rights with
it; --admin --revoke takes the admin's rights alone, leaving a Trener.

    python scripts/make_trainer.py trener@example.com
    python scripts/make_trainer.py trener@example.com --admin
    python scripts/make_trainer.py trener@example.com --revoke
    python scripts/make_trainer.py trener@example.com --admin --revoke
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from qmt import db  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("email")
    ap.add_argument("--revoke", action="store_true")
    ap.add_argument("--admin", action="store_true", help="the admin's rights (and staff with them)")
    a = ap.parse_args()
    if db.set_trainer(a.email, not a.revoke, admin=a.admin):
        said = {(False, False): "trainer", (False, True): "revoked", (True, False): "admin", (True, True): "admin revoked"}
        print(f"{said[(a.admin, a.revoke)]}: {a.email}")
    else:
        sys.exit(f"no user with email {a.email!r} — they must sign up first")
