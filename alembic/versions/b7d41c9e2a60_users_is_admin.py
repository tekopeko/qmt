"""users.is_admin: the admin's rights beside staff's, a second staff role

15.12.2026. The owner: "We need a new role for a trainer who is not an
admin. I (the owner's address) am the owner and the highest in the hierarchy
on the app. Then comes Amir who is the admin, then a trainer i.e. a member
of the staff and then finally the users. The trainer is allowed to do
everything Amir can do except changing the subscriptions, shouldnt have a
view in the number of users, the revenue of the gym etc." Four levels: the
owner (OWNER_EMAIL, as before), Admin, Trener, Član. is_trainer keeps
meaning staff; is_admin is staff with the admin's rights (app._is_admin):
memberships and uplate, the accounts, the messages to many, and the
in-place editor whole (the owner, the same day: "The trainer shouldnt be
allowed to change any text with the "uredi tekst" button..").

Upgrade adds the column (NOT NULL, false by default), makes every account
that is staff today an admin, so at the deploy nobody loses a right (the
owner then makes one of them a Trener by hand, on /korisnici), and adds the
rule that an admin is always staff (ck_users_admin_staff: NOT is_admin OR
is_trainer).

The previous release's image keeps running on the migrated database (a
rollback: DEPLOY.md, src/qmt/migrate.py): it never names the column, and
the server's default covers its inserts. Its one write that the rule
refuses is taking the trainer role from an admin (its
db.set_trainer_id(…, False), the script's --revoke): that click is a 500
until the release is back, which a rollback may leave.

Downgrade drops the rule and the column: every admin is a trainer again,
staff with every right, as before this release.

Revision ID: b7d41c9e2a60
Revises: f74b0a3dc5e6
Create Date: 2026-12-15 19:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7d41c9e2a60'
down_revision: Union[str, Sequence[str], None] = 'f74b0a3dc5e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the column, today's staff its admins, then the rule."""
    op.add_column("users", sa.Column("is_admin", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.execute("UPDATE users SET is_admin = true WHERE is_trainer")
    op.create_check_constraint("ck_users_admin_staff", "users", "NOT is_admin OR is_trainer")


def downgrade() -> None:
    """Downgrade schema: the rule and the column go."""
    op.drop_constraint("ck_users_admin_staff", "users", type_="check")
    op.drop_column("users", "is_admin")
