"""payments: period_start and period_end, the dates a typed uplata set

7.12.2026. The trainer: "treba mi ovlast da sve sve datume mogu rucno
stavljati. Tipa ja ak danas stavim da osobi produzujem clanarinu
automataski ide mj dana. A ljudi su platili 1.12 za 12. mj. Znaci trebalp
bi mi da ja mogu staviti pocetak clanarine, zavrsetak i datum placanja." The
owner: "when approving and starting a subscription, he should be able to
change all dates manually what means start, end … and date of payment".

An uplata on /clanarine may now carry its dates as staff typed them
(db.record_payment): the day it was paid (`paid_on`, as before), the first
day it covers and its end (by the month the next payment; by termini their
last day). The two new columns keep the period such an uplata set; they are
NULL where the app's own rule set it (db.next_cycle, a month of termini),
as on every row until now, so nothing is backfilled. db.paid_spans replays
the ledger by the rule that set each row's dates: a row's typed period
where it has one.

Downgrade drops them: a typed period's row then reads as the app's rule.

Revision ID: b981ce74a23b
Revises: e5a9c3d1b746
Create Date: 2026-12-07 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b981ce74a23b'
down_revision: Union[str, Sequence[str], None] = 'e5a9c3d1b746'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: the typed period's two dates, NULL for the rule's."""
    op.add_column("payments", sa.Column("period_start", sa.Date(), nullable=True))
    op.add_column("payments", sa.Column("period_end", sa.Date(), nullable=True))


def downgrade() -> None:
    """Downgrade schema: the two columns go."""
    op.drop_column("payments", "period_end")
    op.drop_column("payments", "period_start")
