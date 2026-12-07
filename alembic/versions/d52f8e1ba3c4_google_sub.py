"""users: google_sub, the Google account an account signs in with

7.12.2026. The owner: "I would implement google prijava now as well, yes".
"Nastavi s Googleom" on the login and the sign-up (app.py, google.py): Google
says who signed in by its subject, `sub`, an id that stays when the Google
account's address changes. It is kept on the account it signed in to
(db.google_account: the account linked to it, else the account of its
verified address, linked now) or made it (db.create_google_user). NULL for
every account until then: nothing is backfilled. Unique, so one Google
account is one account here.

Downgrade drops the column and its constraint: every account signs in with
its password again (one made by Google sets one through "Zaboravljena
lozinka").

Revision ID: d52f8e1ba3c4
Revises: c41e7d0a92b3
Create Date: 2026-12-07 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd52f8e1ba3c4'
down_revision: Union[str, Sequence[str], None] = 'c41e7d0a92b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the subject's column, NULL for every account, and its unique rule."""
    op.add_column("users", sa.Column("google_sub", sa.String(length=64), nullable=True))
    op.create_unique_constraint("uq_users_google_sub", "users", ["google_sub"])


def downgrade() -> None:
    """Downgrade schema: the rule and the column go."""
    op.drop_constraint("uq_users_google_sub", "users", type_="unique")
    op.drop_column("users", "google_sub")
