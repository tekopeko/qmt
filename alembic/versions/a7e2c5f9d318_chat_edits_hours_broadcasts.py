"""the chat: a member's edit, the working hours and their automatic reply, messages to many

5.12.2026. The owner: "lets allow them to edit the message so that the
accidental sends have a remedy … a place where Amir can define what working
hours are for the chat. Outside the working hours, if users send a message,
the message goes through but Amir does not get a push notification and the
user gets a reply … an option to send a message via a push notification to
all registered users … to only a selected group or a manually selected
users".

- messages.edited_at: when the member last changed his message.
- messages.auto: the automatic reply to a message sent outside the hours.
- broadcasts, and messages.broadcast_id: a message staff sent to many, each
  member's copy in his thread.
- chat_hours: a row a weekday, its hours or none; empty until staff save
  them (the code's default holds: the studio's hours).

Downgrade drops the two tables and the three columns: the automatic replies
and the copies of the messages to many go with them (their rows deleted
first), every other message stays, its edits unmarked.

Revision ID: a7e2c5f9d318
Revises: e8c4a2f6d913
Create Date: 2026-12-05 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a7e2c5f9d318'
down_revision: Union[str, Sequence[str], None] = 'e8c4a2f6d913'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: edits, automatic replies, messages to many, the hours."""
    op.create_table(
        "broadcasts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sender_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("audience", sa.String(40), nullable=False),
        sa.Column("recipients", sa.Integer(), nullable=False),
        sa.Column("pushed", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("char_length(body) BETWEEN 1 AND 1000", name="ck_broadcasts_body"),
    )
    op.add_column("messages", sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("messages", sa.Column("auto", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.add_column("messages", sa.Column("broadcast_id", sa.Integer(),
                                        sa.ForeignKey("broadcasts.id", ondelete="CASCADE"), nullable=True))
    op.create_index("ix_messages_broadcast", "messages", ["broadcast_id"],
                    postgresql_where=sa.text("broadcast_id IS NOT NULL"))
    op.create_check_constraint("ck_messages_staff_kinds", "messages",
                               "from_staff OR (NOT auto AND broadcast_id IS NULL)")
    op.create_check_constraint("ck_messages_edited", "messages", "edited_at IS NULL OR NOT from_staff")
    op.create_table(
        "chat_hours",
        sa.Column("weekday", sa.SmallInteger(), primary_key=True, autoincrement=False),
        sa.Column("opens", sa.Time(), nullable=True),
        sa.Column("closes", sa.Time(), nullable=True),
        sa.CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_chat_hours_weekday"),
        sa.CheckConstraint("(opens IS NULL) = (closes IS NULL) AND (opens IS NULL OR opens < closes)",
                           name="ck_chat_hours_span"),
    )


def downgrade() -> None:
    """Downgrade schema: the chat of 3.12.2026."""
    op.drop_table("chat_hours")
    op.execute("DELETE FROM messages WHERE auto OR broadcast_id IS NOT NULL")
    op.drop_constraint("ck_messages_edited", "messages", type_="check")
    op.drop_constraint("ck_messages_staff_kinds", "messages", type_="check")
    op.drop_index("ix_messages_broadcast", table_name="messages")
    op.drop_column("messages", "broadcast_id")
    op.drop_column("messages", "auto")
    op.drop_column("messages", "edited_at")
    op.drop_table("broadcasts")
