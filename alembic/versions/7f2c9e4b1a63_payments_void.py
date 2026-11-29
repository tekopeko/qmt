"""payments: an uplata can be undone (voided_at, voided_by, before)

29.11.2026. The owner, of the code check's finding ("A wrong payment cannot
be corrected. I recommend a 'Poništi zadnju uplatu' button plus a confirm
step."): "the 'Poništi zadnju uplatu' is a button for the admins only
right?" Yes: staff alone, on /clanarine. Until now the only tool for a
mistaken uplata was "Ukloni", which deletes the membership (its dates lost),
while the payment stayed in the member's "Računi" and in /statistika's
counts for ever.

Adds three columns to payments, every one NULL on every row there:

- voided_at (timestamptz): when the uplata was undone; a void uplata counts
  nowhere (db.payments_for, db.payment_stats). The row itself stays: the
  ledger is never deleted or rewritten, a mistaken uplata is marked void.
- voided_by (users.id, ON DELETE SET NULL): the staff member who undid it.
- before (text): a JSON object written when a manual uplata (gotovina or
  kartica) is recorded, the membership as it was just before it:
  {"existed": false} for a plan the member did not hold, else
  {"existed": true, "paid_on", "next_payment" (ISO dates),
  "sessions_per_cycle", "tier", "stripe_subscription_id",
  "cancel_at_period_end"}; what an undo restores (db.void_last_payment).
  NULL on every row there: an uplata recorded before this revision cannot
  be undone, nothing says what was before it. A Stripe payment writes none.

Downgrade drops the three columns. A void uplata then reads as a live one
again (in Računi and /statistika: the app before this revision has no void),
while its membership keeps the dates the undo gave it back; nothing is
deleted. (The app before this revision, run on this schema, reads it so too:
it selects none of the three.)

Revision ID: 7f2c9e4b1a63
Revises: a3f6c1e8d47b
Create Date: 2026-11-29 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7f2c9e4b1a63'
down_revision: Union[str, Sequence[str], None] = 'a3f6c1e8d47b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: an uplata may be marked void, and a new manual one keeps what was before it."""
    op.add_column("payments", sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("payments", sa.Column("voided_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"),
                                        nullable=True))
    op.add_column("payments", sa.Column("before", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema: no uplata is void, none says what was before it."""
    op.drop_column("payments", "before")
    op.drop_column("payments", "voided_by")
    op.drop_column("payments", "voided_at")
