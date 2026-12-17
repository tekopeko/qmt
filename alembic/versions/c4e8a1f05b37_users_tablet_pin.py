"""users.tablet_pin: a staff account's PIN for the gym's tablet

17.12.2026. The owner: "What we need to implement is a window which opens
when he clicks on a particular training slot … the goal is for him to setup
a tablet in the middle of the gym and then people can use the tablet
instead of their phones to track their trainings", and of the lock that
keeps such a tablet in a termin's window: "I want the lock". The lock opens
with the staff account's own PIN, 4 digits, kept on its row as a password
is (bcrypt): set the first time the account locks a window, changed there
("Promijeni PIN"). NULL for an account that never locked one.

Upgrade adds the column, nullable, and nothing else: the previous release's
image keeps running on the migrated database (a rollback: DEPLOY.md,
src/qmt/migrate.py), for it never names the column.

Downgrade drops it: every PIN goes, and the next lock asks for one again.

Revision ID: c4e8a1f05b37
Revises: b7d41c9e2a60
Create Date: 2026-12-17 16:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4e8a1f05b37'
down_revision: Union[str, Sequence[str], None] = 'b7d41c9e2a60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the column, nullable, no value."""
    op.add_column("users", sa.Column("tablet_pin", sa.String(length=200), nullable=True))


def downgrade() -> None:
    """Downgrade schema: the column goes, every PIN with it."""
    op.drop_column("users", "tablet_pin")
