"""memberships.pay_shift_days: "Sljedeća uplata", a plan's payment day after Kraj

9.12.2026. The owner: "I would have four dates tied to each user. We have
'datum uplate' when the user paid, 'početak' and 'kraj' which denote the
period of the subscription and a new date called 'datum iduceg placanja'
when the dospijece period of 7 days starts ticking for that particular user.
The default for 'datum iduceg placanja' for each user is the same as 'kraj',
but he can change it for some users like the ones paying on the 15. of the
month." A plan held by the month kept one date for two things, where its
paid period ends (next_payment, Kraj) and the day the next payment is
expected; this column parts them: how many days after Kraj the payment is
expected (Membership.pay_day), 1 to 20 (Membership.PAY_SHIFT_MAX, the
CHECK; the setter stores the same day as Kraj as NULL). Kept as the
distance, not the date, so that it follows every later Kraj by itself. Every
row already there is NULL: every date stays as it was.

Downgrade drops the CHECK and the column: every plan's payment day back on
its Kraj, a member whose day was later due (or locked out) at once.

Revision ID: a0e23ad136d0
Revises: e63a9f2cb4d5
Create Date: 2026-12-09 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a0e23ad136d0'
down_revision: Union[str, Sequence[str], None] = 'e63a9f2cb4d5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the column, NULL on every row, and its CHECK."""
    op.add_column("memberships", sa.Column("pay_shift_days", sa.SmallInteger(), nullable=True))
    op.create_check_constraint("ck_memberships_pay_shift_days", "memberships",
                               "pay_shift_days IS NULL OR pay_shift_days BETWEEN 1 AND 20")


def downgrade() -> None:
    """Downgrade schema: the CHECK and the column go."""
    op.drop_constraint("ck_memberships_pay_shift_days", "memberships", type_="check")
    op.drop_column("memberships", "pay_shift_days")
