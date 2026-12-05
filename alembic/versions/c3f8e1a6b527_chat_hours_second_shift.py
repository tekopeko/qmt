"""chat_hours: a second shift a day

5.12.2026, the evening. The owner: "in the settings of worknig hours, he
should have an option to set working time in two shifts like 7-11 and 15-20
for example in a day". Two columns, `opens2` and `closes2`, both or neither,
the second shift only after the first has ended (ck_chat_hours_second).

Downgrade drops them: a day keeps its first shift.

Revision ID: c3f8e1a6b527
Revises: a7e2c5f9d318
Create Date: 2026-12-05 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3f8e1a6b527'
down_revision: Union[str, Sequence[str], None] = 'a7e2c5f9d318'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: a day's second shift."""
    op.add_column("chat_hours", sa.Column("opens2", sa.Time(), nullable=True))
    op.add_column("chat_hours", sa.Column("closes2", sa.Time(), nullable=True))
    op.create_check_constraint(
        "ck_chat_hours_second", "chat_hours",
        "(opens2 IS NULL) = (closes2 IS NULL) AND "
        "(opens2 IS NULL OR (opens IS NOT NULL AND closes <= opens2 AND opens2 < closes2))")


def downgrade() -> None:
    """Downgrade schema: one shift a day."""
    op.drop_constraint("ck_chat_hours_second", "chat_hours", type_="check")
    op.drop_column("chat_hours", "closes2")
    op.drop_column("chat_hours", "opens2")
