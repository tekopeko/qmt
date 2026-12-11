"""users: calendar_token goes, with the calendar link it was the secret of

8.12.2026. The owner tried the link of 7.12.2026 (c41e7d0a92b3): Google showed
his bookings a day late and his phone not at all. Asked whether it should
shrink to one quiet line in Profil or go: "I prefer google only, remove it
completely and put the google sync option for people who are eligible for
that on the raspored tab". So GET /kalendar/<token>.ics and the profile's three
writes are gone, and the column with them: a token left in it would be a
secret that opens nothing. Production held three, all test accounts'.

Shipped on 11.12.2026, one release after the model's line went (01de89c):
a deploy that fails rolls back to the image before it, and that image must
not name a column the database no longer has.

Upgrade drops the column; its unique rule (uq_users_calendar_token) goes with
it. Downgrade adds the column back as c41e7d0a92b3 made it (64 characters,
NULL, unique), empty: no token comes back, and an old link stays a 404.

Revision ID: f74b0a3dc5e6
Revises: 93ad451b36ea
Create Date: 2026-12-11 08:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f74b0a3dc5e6'
down_revision: Union[str, Sequence[str], None] = '93ad451b36ea'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the column goes, its unique rule with it."""
    op.drop_column("users", "calendar_token")


def downgrade() -> None:
    """Downgrade schema: the column and its unique rule back, NULL for every account."""
    op.add_column("users", sa.Column("calendar_token", sa.String(length=64), nullable=True))
    op.create_unique_constraint("uq_users_calendar_token", "users", ["calendar_token"])
