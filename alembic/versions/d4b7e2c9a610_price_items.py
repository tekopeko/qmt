"""price_items; users.upitnik_remind_on

1.12.2026. The gym owner sent his price list (a PDF, "radna verzija"), and
the owner asked for /cjenik to follow it.

1. price_items: the lines of that list that are no plan of the app, which
   staff then add, retype and delete on the page: its section (the CHECK),
   its order, its name, a note, its price, the price's bazna cijena and the
   words before that, which name its day. The eight lines of the list go in
   here, in its order. Their bazna cijena is the same price on 10.9.2026:
   they were all offered then at these prices (the owner's answer). Not from
   the app's own table of them (copy.PRICE_ITEM_EXAMPLES), which may change.
2. users.upitnik_remind_on: the day the raspored asks a member of the gym
   to fill the questionnaire again, a month after he put it off ("an option
   to postpone the notification for a month"); NULL for never put off.

Downgrade drops both: the list's own lines go, and everyone who put the
questionnaire off is asked again.

Revision ID: d4b7e2c9a610
Revises: a9d4e1c7b356
Create Date: 2026-12-01 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd4b7e2c9a610'
down_revision: Union[str, Sequence[str], None] = 'a9d4e1c7b356'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# section, name, note, price: the gym owner's list of 1.12.2026
LINES = (
    ("terapije", "Tecar tretman", "Cijena po tretmanu", "30"),
    ("terapije", "Limfna drenaža", "Cijena po tretmanu", "15"),
    ("terapije", "Paket 10 tretmana leđa", "Paket za problem s leđima", "500"),
    ("procjena", "Analiza posture i procjena stanja", "Polazna procjena prije programa", "60"),
    ("abc", "ABC of Fitness", "Osnove treninga", "150"),
    ("abc", "ABC of Nutrition", "Osnove prehrane", "200"),
    ("abc", "ABC of Spine", "Zdravlje leđa", "200"),
    ("eknjige", "E-book: Bolna leđa", "Digitalno izdanje", "29"),
)


def upgrade() -> None:
    """Upgrade schema: the list's lines, the eight in, and the reminder's day."""
    items = op.create_table(
        "price_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("section", sa.String(16), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("note", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("price", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("base_price", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("base_label", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.UniqueConstraint("position", name="uq_price_items_position"),
        sa.CheckConstraint("section IN ('individualni', 'terapije', 'procjena', 'abc', 'eknjige')",
                           name="ck_price_items_section"),
    )
    op.bulk_insert(items, [
        {"section": section, "position": n, "name": name, "note": note, "price": price, "base_price": price,
         "base_label": "Bazna cijena na 10.9.2026."}
        for n, (section, name, note, price) in enumerate(LINES, start=1)])
    op.add_column("users", sa.Column("upitnik_remind_on", sa.Date(), nullable=True))


def downgrade() -> None:
    """Downgrade schema: no lines of its own, no day."""
    op.drop_column("users", "upitnik_remind_on")
    op.drop_table("price_items")
