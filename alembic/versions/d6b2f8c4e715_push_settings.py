"""push_settings: the automatic notifications, as staff set them

5.12.2026. The owner: "Can we have a section in the "poruke" tab where Amir
can turn on/control the automated push notifications. He needs one going to
users for which the subscription is running out and a second one on Sundays
as a reminder to everyone to remember to book their training time slots".

One row at most (id 1), written by the first save on Poruke → Obavijesti;
with none the code's defaults hold (the three that were always sent on, the
Sunday reminder off). Downgrade drops it: every notification is sent as
before this revision, the Sunday one never.

Revision ID: d6b2f8c4e715
Revises: c3f8e1a6b527
Create Date: 2026-12-05 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd6b2f8c4e715'
down_revision: Union[str, Sequence[str], None] = 'c3f8e1a6b527'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the settings of the automatic notifications."""
    op.create_table(
        "push_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("expiring_on", sa.Boolean(), nullable=False),
        sa.Column("expiring_days", sa.SmallInteger(), nullable=False),
        sa.Column("grace_on", sa.Boolean(), nullable=False),
        sa.Column("termin_on", sa.Boolean(), nullable=False),
        sa.Column("sunday_on", sa.Boolean(), nullable=False),
        sa.Column("sunday_hour", sa.SmallInteger(), nullable=False),
        sa.Column("sunday_title", sa.String(80), nullable=False),
        sa.Column("sunday_body", sa.Text(), nullable=False),
        sa.Column("sunday_skip_booked", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_push_settings_one"),
        sa.CheckConstraint("expiring_days BETWEEN 1 AND 7", name="ck_push_settings_days"),
        sa.CheckConstraint("sunday_hour BETWEEN 8 AND 20", name="ck_push_settings_hour"),
        sa.CheckConstraint("char_length(sunday_title) BETWEEN 1 AND 80 AND char_length(sunday_body) BETWEEN 1 AND 200",
                           name="ck_push_settings_words"),
    )


def downgrade() -> None:
    """Downgrade schema: no settings, every notification as before."""
    op.drop_table("push_settings")
