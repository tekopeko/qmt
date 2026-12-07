"""users: calendar_token, the secret of a member's calendar link

7.12.2026. The owner: "can we plan out an implementation to sync the google
calendar with our "raspored" so that clients who logged in via gmail can have
synced calendars?" Of the two steps offered, a private link every calendar
app can subscribe to (Google, iPhone, Outlook) and a direct Google
connection: "A first, B later, yes"; "It goes in now".

A member turns his calendar on on /profil (db.calendar_on) and gets a link,
GET /kalendar/<token>.ics, that gives his booked termini to the calendar app
he adds it to, no login asked: the token is the whole secret. It is made
then (secrets.token_urlsafe, 43 characters), replaced by "Novi link", NULL
while the calendar is off, as on every account until now: nothing is
backfilled. Unique, so one token names one account.

Downgrade drops the column and its constraint: every link answers 404.

Revision ID: c41e7d0a92b3
Revises: b981ce74a23b
Create Date: 2026-12-07 17:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c41e7d0a92b3'
down_revision: Union[str, Sequence[str], None] = 'b981ce74a23b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the token's column, NULL for every account, and its unique rule."""
    op.add_column("users", sa.Column("calendar_token", sa.String(length=64), nullable=True))
    op.create_unique_constraint("uq_users_calendar_token", "users", ["calendar_token"])


def downgrade() -> None:
    """Downgrade schema: the rule and the column go."""
    op.drop_constraint("uq_users_calendar_token", "users", type_="unique")
    op.drop_column("users", "calendar_token")
