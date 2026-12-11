"""reminders: the claims of "Članarina je istekla" under its new name, p:istekla

10.12.2026. The owner asked that the word the notification was named by
leave the app, its internal names too ("you can remove it from there as
well"; of the new one: "the 'istekla' is an okay internal name"). The
notification on a plan's payment day (reminders._grace) claims its occasion
in `reminders` under the kind `p:istekla` from now on; the rows it claimed
under its old kind are renamed with it, so a member already told of a cycle
is not told of it again by the pass after the deploy. Their refs stay as
they were (the plan and its cycle's Kraj).

A row that has a twin under the new kind (the same member and ref: possible
only after a downgrade while the image after this one ran) is dropped
instead: the twin says the same. Downgrade renames them back, the same way.

Revision ID: 621e08e48502
Revises: 5b2e8d4c7a19
Create Date: 2026-12-10 23:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '621e08e48502'
down_revision: Union[str, Sequence[str], None] = '5b2e8d4c7a19'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD, NEW = "p:pocek", "p:istekla"


def _rename(old: str, new: str) -> None:
    """Every claim of kind `old` becomes `new`; one whose twin under `new`
    is there already goes (uq_reminder_once would refuse the rename)."""
    op.execute(sa.text(
        "DELETE FROM reminders r USING reminders n "
        "WHERE r.kind = :old AND n.kind = :new AND n.user_id = r.user_id AND n.ref = r.ref"
    ).bindparams(old=old, new=new))
    op.execute(sa.text("UPDATE reminders SET kind = :new WHERE kind = :old").bindparams(old=old, new=new))


def upgrade() -> None:
    """Upgrade: the old kind's claims under the new name."""
    _rename(OLD, NEW)


def downgrade() -> None:
    """Downgrade: back under the old name."""
    _rename(NEW, OLD)
