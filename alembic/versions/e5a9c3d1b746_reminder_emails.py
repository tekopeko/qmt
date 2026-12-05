"""push_settings: each reminder's email switch, the termini's own reminder and days

5.12.2026. The owner, asked which reminder emails go: "I feel like that will
be too much spam", then yes to: a member with notifications switched on gets
the notification alone, no email of the same reminder; staff switch each
email on the same card as its notification; "Sutra imaš trening" by email
off by default, the two membership emails on; and of "Termini uskoro
istječu": "the 3 days … seems quite short since there wont be enough time
to even use them up": 7 days before, staff's to change (3–14).

Each column gets its default here, so the row staff may have saved already
gets the agreed defaults: the membership's email on, the termini's
notification and email on and 7 days, tomorrow's termin email off.
Downgrade drops the columns: every email goes as before this revision.

Revision ID: e5a9c3d1b746
Revises: d6b2f8c4e715
Create Date: 2026-12-05 23:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5a9c3d1b746'
down_revision: Union[str, Sequence[str], None] = 'd6b2f8c4e715'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the emails' switches, the termini's reminder."""
    op.add_column("push_settings", sa.Column("expiring_email_on", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("push_settings", sa.Column("slots_on", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("push_settings", sa.Column("slots_email_on", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("push_settings", sa.Column("slots_days", sa.SmallInteger(), server_default="7", nullable=False))
    op.add_column("push_settings", sa.Column("termin_email_on", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_check_constraint("ck_push_settings_slots_days", "push_settings", "slots_days BETWEEN 3 AND 14")


def downgrade() -> None:
    """Downgrade schema: the columns go, every email as before."""
    op.drop_constraint("ck_push_settings_slots_days", "push_settings", type_="check")
    for column in ("termin_email_on", "slots_days", "slots_email_on", "slots_on", "expiring_email_on"):
        op.drop_column("push_settings", column)
