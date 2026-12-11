"""bookings.added_by: the staff account that added a member to a termin after it began

10.12.2026. The trainer, through the owner: "Dodati mogucnost da ja mogu
prijaviti osobu koja je dosla naknadno u termin. Samo admin. Npr netko
dodje jer misli da je prijavio ili zaboravi prijaviti da ga mogu prijaviti
ja". The roster's "Dodaj člana" (db.add_late) books a member into a termin
that has begun; this column says it was staff and which staff account, so
the roster marks that row and offers "Ukloni" on it alone (db.remove_late).
NULL on every booking a member made himself, so on every row already here.
A deleted staff account takes no booking with it (ON DELETE SET NULL).

Downgrade drops the column: bookings staff added stay, as ordinary ones.

Revision ID: 93ad451b36ea
Revises: 621e08e48502
Create Date: 2026-12-10 23:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '93ad451b36ea'
down_revision: Union[str, Sequence[str], None] = '621e08e48502'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the column with its key to users, NULL on every row."""
    op.add_column("bookings", sa.Column("added_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"),
                                        nullable=True))


def downgrade() -> None:
    """Downgrade schema: the column goes (its key with it)."""
    op.drop_column("bookings", "added_by")
