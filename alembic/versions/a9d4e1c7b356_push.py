"""push_keys; push_devices

30.11.2026. The owner asked for "app push notifications"; a member switches
them on in his profile (his answers: "Push now, WhatsApp later", the emails
keep going out).

1. push_keys, one row (its CHECK: id 1): the app's own key pair, base64url,
   made by the app the first time it is needed (db.push_keys) and kept, for
   every device is tied to the pair it subscribed with. Empty after this.
2. push_devices: a browser a member switched them on in: the address its
   maker's push service gave it (one row each, whoever is logged in there),
   its public key and its secret (qmt/push.py), when, and when a test was
   last sent to it. Goes with the member's account.

Downgrade drops both: every device is off, and is switched on anew.

Revision ID: a9d4e1c7b356
Revises: f1c6d8e2b074
Create Date: 2026-11-30 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a9d4e1c7b356'
down_revision: Union[str, Sequence[str], None] = 'f1c6d8e2b074'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the pair's one row (none yet) and the devices."""
    op.create_table(
        "push_keys",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("private", sa.String(64), nullable=False),
        sa.Column("public", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_push_keys_one"),
    )
    op.create_table(
        "push_devices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("p256dh", sa.String(128), nullable=False),
        sa.Column("secret", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("endpoint", name="uq_push_device"),
    )
    op.create_index("ix_push_devices_user_id", "push_devices", ["user_id"])


def downgrade() -> None:
    """Downgrade schema: no device, no pair."""
    op.drop_index("ix_push_devices_user_id", table_name="push_devices")
    op.drop_table("push_devices")
    op.drop_table("push_keys")
