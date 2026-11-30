"""payment_details; gym_cards.buys

30.11.2026. The owner: "When clicking on a 'odaberi plan' in the 'grupa' of
gym trainings or 'javi nam se' in the individual, rehab and reformer, the user
should be redirected to a popup contact window which will disply Amir's
contact number and the account info with the IBAN etc to which the users will
transfer the money", the total following the number of termini picked.

1. The table payment_details, one row (its CHECK: id 1): the recipient, its
   address and the IBAN, all empty until staff enter them on
   /clanarine/podaci (the window shows the contact alone until then); the
   number to ask at, the one the site's own contact already prints; and the
   exact prices with each one's bazna cijena, which the owner gave that day:
   a paket of the group's 8, 12 or 16 trainings 60, 70 and 80 €, a termin of
   individualni and rehabilitacija 35 €, of reformer 40 €.
2. gym_cards.buys (varchar 20, "" for none): the plan whose window a card's
   button opens, for the cards the gym owner made himself, which stand for no
   plan. Those named after one of the three plans sold by termini get it, by
   their title (production's three: individualni, rehabilitacija, REFORMER);
   a card that stands for a plan, and any other, keeps "".

Downgrade drops both, the account and the prices with them.

Revision ID: f1c6d8e2b074
Revises: e7b3a9c15d42
Create Date: 2026-11-30 15:00:00.000000

"""
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f1c6d8e2b074'
down_revision: Union[str, Sequence[str], None] = 'e7b3a9c15d42'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PHONE = "+385 91 442 4418"
PRICES = {"grupni:8": "60.00", "grupni:12": "70.00", "grupni:16": "80.00",
          "individualni": "35.00", "rehabilitacija": "35.00", "reformer": "40.00"}
TITLES = (("individualn%", "individualni"), ("rehabilitacij%", "rehabilitacija"), ("reformer%", "reformer"))


def upgrade() -> None:
    """Upgrade schema: the account's one row (no account yet) and the cards' windows."""
    empty = {name: sa.Column(name, sa.String(size), server_default=sa.text("''"), nullable=False)
             for name, size in (("recipient", 70), ("street", 70), ("place", 70), ("iban", 21), ("phone", 40))}
    table = op.create_table(
        "payment_details",
        sa.Column("id", sa.Integer(), primary_key=True),
        *empty.values(),
        sa.Column("prices", sa.Text(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_payment_details_one"),
    )
    op.bulk_insert(table, [{"id": 1, "phone": PHONE,
                            "prices": json.dumps({k: [v, v] for k, v in PRICES.items()})}])
    op.add_column("gym_cards", sa.Column("buys", sa.String(20), server_default=sa.text("''"), nullable=False))
    for title, plan in TITLES:
        op.execute(sa.text("UPDATE gym_cards SET buys = :plan WHERE plans = '' AND trim(title) ILIKE :title")
                   .bindparams(plan=plan, title=title))


def downgrade() -> None:
    """Downgrade schema: no account, no prices to add up, no card's window."""
    op.drop_column("gym_cards", "buys")
    op.drop_table("payment_details")
