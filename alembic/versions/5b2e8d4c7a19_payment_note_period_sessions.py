"""payments.note and memberships.period_sessions: an uplata's note, a period's trainings

10.12.2026. Two of the owner's, after "Sljedeća uplata":

- "I would add a note on uplata feature" … "Yes, the note for the staff is
  okay": `payments.note`, staff's own words on an uplata (db.clean_note: one
  line, at most 200 characters, the column's length), NULL for none. Staff's
  alone: no page of the member's prints it.
- A group plan's paket in a typed period longer than a month counted once
  for the whole period (12 trainings for 45 days). The owner: "proportional
  scaling by days … Then a new box appears where he can enter the number of
  trainings the user paid for. The default in that box is scaled as we
  agreed, but he can change it whenever." `memberships.period_sessions`, a
  JSON object {"<a period's first day>": n}: the number of trainings that
  paid period allows in the paket's place (Membership.quota_on), NULL for
  none. Nothing is scaled here: every row already there is NULL, so every
  period recorded until now keeps counting its paket once, as it did, until
  staff set its number on /clanarine.

Downgrade drops both: every period counts its paket again, the notes go.

Revision ID: 5b2e8d4c7a19
Revises: a0e23ad136d0
Create Date: 2026-12-10 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5b2e8d4c7a19'
down_revision: Union[str, Sequence[str], None] = 'a0e23ad136d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the two columns, NULL on every row."""
    op.add_column("payments", sa.Column("note", sa.String(length=200), nullable=True))
    op.add_column("memberships", sa.Column("period_sessions", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema: the two columns go."""
    op.drop_column("memberships", "period_sessions")
    op.drop_column("payments", "note")
