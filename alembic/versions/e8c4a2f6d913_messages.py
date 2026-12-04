"""messages: a member's chat with the trainer

3.12.2026. The owner: "a chat in the app which will be a chat with the
trainer Amir. Amir will see messages in his inbox … Users will have a limit
of one message per day sent to Amir via the app".

One table (models.Message): each message of a member's one thread, who wrote
it, its text, the Zagreb day it was sent and when the other side read it. A
member's one message a day is a partial unique index on (member_id, day), so
two sends at once never both pass. The thread goes with the account.

Downgrade drops the table, and every message with it.

Revision ID: e8c4a2f6d913
Revises: b5d1f3a7c902
Create Date: 2026-12-03 02:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e8c4a2f6d913'
down_revision: Union[str, Sequence[str], None] = 'b5d1f3a7c902'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the messages."""
    op.create_table(
        "messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("member_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sender_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("from_staff", sa.Boolean(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("char_length(body) BETWEEN 1 AND 1000", name="ck_messages_body"),
    )
    op.create_index("ix_messages_member", "messages", ["member_id", "id"])
    op.create_index("uq_messages_member_day", "messages", ["member_id", "day"], unique=True,
                    postgresql_where=sa.text("NOT from_staff"))


def downgrade() -> None:
    """Downgrade schema: no messages."""
    op.drop_table("messages")
