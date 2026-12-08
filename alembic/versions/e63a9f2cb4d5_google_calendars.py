"""google_calendars: a member's Google Calendar, connected from his profile

8.12.2026. The owner: "Lets start with step B then": one approval on
Google's page, and from then on every booking of his is in his Google
Calendar within seconds (docs/booking.md, "His termini in his own
calendar"; gcal_sync.py writes it). One row a member at most (unique,
CASCADE with the account): the Google account he connected (its subject and
address), the refresh token Google gave the app ENCRYPTED (never the token
itself; NULL once Google refused it), the id of the calendar the app made in
his Google account (NULL until the first sync makes it), when he connected
it, and when it broke (NULL while it works). Empty after this: nobody has
connected.

Downgrade drops the table: the app forgets every connection. The calendars
it made stay in the members' Google accounts, and their access stays granted
at Google until each member removes it there (nothing here can revoke it
once the keys are gone).

Revision ID: e63a9f2cb4d5
Revises: d52f8e1ba3c4
Create Date: 2026-12-08 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e63a9f2cb4d5'
down_revision: Union[str, Sequence[str], None] = 'd52f8e1ba3c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the connections' table, no row."""
    op.create_table(
        "google_calendars",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("google_sub", sa.String(64), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("refresh_sealed", sa.Text(), nullable=True),
        sa.Column("calendar_id", sa.String(255), nullable=True),
        sa.Column("connected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("broken_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("user_id", name="uq_google_calendars_user"),
    )


def downgrade() -> None:
    """Downgrade schema: the table goes, every connection with it."""
    op.drop_table("google_calendars")
