"""gym_settings: the group's size, in one place

1.12.2026. The front page said a group takes 8 in one place and 10 in
another, and the number stood on each of 119 rows besides. The owner: "it
should be 8 everywhere. Lets store this number at only one place to avoid
this mistake in the future", and no exceptions for a single termin.

1. gym_settings: one row (id 1) with group_size, 8, which staff change on
   Termini ("Veličina grupe").
2. session_templates.capacity and training_sessions.capacity lose their
   default of 8 and may be NULL, "the group's size". Every weekly group slot
   and every group termin that has not started gives its number up, whatever
   it was; one that has started keeps the number it had. The CHECKs: a
   weekly slot has none exactly when it is a group's, and a termin of every
   other kind has one.

Downgrade writes the size back on every row without a number, then drops
the table. The code of before this migration cannot read a termin without
one: after a rollback to it, run the downgrade.

Revision ID: a3f7c1e9d584
Revises: d4b7e2c9a610
Create Date: 2026-12-01 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3f7c1e9d584'
down_revision: Union[str, Sequence[str], None] = 'd4b7e2c9a610'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("session_templates", "training_sessions")


def upgrade() -> None:
    """Upgrade schema: the one size, and no number on what takes it."""
    settings = op.create_table(
        "gym_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("group_size", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_gym_settings_one"),
        sa.CheckConstraint("group_size BETWEEN 2 AND 40", name="ck_gym_settings_group_size"),
    )
    op.bulk_insert(settings, [{"id": 1, "group_size": 8}])
    for table in TABLES:
        op.alter_column(table, "capacity", existing_type=sa.Integer(), nullable=True, server_default=None)
    op.execute("UPDATE session_templates SET capacity = NULL WHERE kind = 'grupni'")
    op.execute("UPDATE training_sessions SET capacity = NULL WHERE kind = 'grupni' AND starts_at > now()")
    op.create_check_constraint("ck_session_templates_capacity", "session_templates",
                               "(kind = 'grupni') = (capacity IS NULL)")
    op.create_check_constraint("ck_training_sessions_capacity", "training_sessions",
                               "kind = 'grupni' OR capacity IS NOT NULL")


def downgrade() -> None:
    """Downgrade schema: the size on every row again."""
    op.drop_constraint("ck_training_sessions_capacity", "training_sessions", type_="check")
    op.drop_constraint("ck_session_templates_capacity", "session_templates", type_="check")
    for table in TABLES:
        op.execute(f"UPDATE {table} SET capacity = coalesce((SELECT group_size FROM gym_settings WHERE id = 1), 8) "
                   "WHERE capacity IS NULL")
        op.alter_column(table, "capacity", existing_type=sa.Integer(), nullable=False, server_default=sa.text("8"))
    op.drop_table("gym_settings")
