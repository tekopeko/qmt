"""memberships by the number of termini; payments.slots

30.11.2026. The owner: "Individualni, rehabilitacija and reformer should be
allowed to be bought per slot not per subscription i.e. a fixed number of
time slots bought"; asked whether they expire: never.

A membership is held either by the month (next_payment, as every one was) or
by termini: how many were bought in all (memberships.slots) since when
(slots_since); what is used is counted from the bookings, never stored
(db.fill_slots). So:

- memberships.next_payment may be NULL, and slots (integer) and slots_since
  (timestamptz) are added, NULL on every row there;
- the CHECK ck_memberships_month_or_slots: exactly one of the two;
- payments.slots (integer, NULL on every row there): how many termini an
  uplata bought, NULL for a month's.

No row changes. A member who holds one of the three plans by the month keeps
it so, dates and all, until his next uplata of it buys termini.

Downgrade: a plan held by termini becomes one by the month, from its last
uplata (paid_on) to a month later, its termini gone; the columns go.

Revision ID: e7b3a9c15d42
Revises: c4e8b1d7a290
Create Date: 2026-11-30 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e7b3a9c15d42'
down_revision: Union[str, Sequence[str], None] = 'c4e8b1d7a290'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CK = "ck_memberships_month_or_slots"


def upgrade() -> None:
    """Upgrade schema: a plan may be held by termini; none is yet."""
    op.alter_column("memberships", "next_payment", existing_type=sa.Date(), nullable=True)
    op.add_column("memberships", sa.Column("slots", sa.Integer(), nullable=True))
    op.add_column("memberships", sa.Column("slots_since", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        CK, "memberships", "(slots IS NULL) = (slots_since IS NULL) AND (slots IS NULL) = (next_payment IS NOT NULL)")
    op.add_column("payments", sa.Column("slots", sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema: every plan by the month."""
    op.drop_column("payments", "slots")
    op.drop_constraint(CK, "memberships", type_="check")
    op.execute("UPDATE memberships SET next_payment = paid_on + INTERVAL '1 month' WHERE next_payment IS NULL")
    op.drop_column("memberships", "slots_since")
    op.drop_column("memberships", "slots")
    op.alter_column("memberships", "next_payment", existing_type=sa.Date(), nullable=False)
