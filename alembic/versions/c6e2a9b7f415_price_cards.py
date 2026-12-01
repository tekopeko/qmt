"""price_items.unit and its two sections; a base never says "od"

1.12.2026, the evening. The owner, of the price list as lines: "can we go
back to the previous layout … I only wanted you to take the new info from
Amir's pdf, not use his design", and of the bazna cijena: "I never want to
have things like "od 30€"".

1. price_items gets `unit`, what its price is for ("/ tretman"), and its
   five sections become the two groups of cards: the individual ones, the
   therapies and the assessment are "dvorana", the ABC packages and the
   e-books "edukacija". The order stays: the list's positions already have
   the first before the second. A note that still says just "Cijena po
   tretmanu" becomes the unit; one staff retyped is theirs and stays.
2. Every bazna cijena saved with "od" before its number loses it
   (copy.as_base, its own copy here): the slots, the landing's gym cards and
   these services. The prices keep theirs.

Downgrade: "/ tretman" beside an empty note is that note again, the
services go back to a section of the old five ("terapije", "abc"), and the
column goes. No "od" comes back.

Revision ID: c6e2a9b7f415
Revises: a3f7c1e9d584
Create Date: 2026-12-01 20:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c6e2a9b7f415'
down_revision: Union[str, Sequence[str], None] = 'a3f7c1e9d584'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NOTE, UNIT = "Cijena po tretmanu", "/ tretman"
# where a bazna cijena is kept: (table, column, which rows)
BASES = (
    ("site_copy", "text", r"key ~ '(\.|_)base$'"),
    ("gym_cards", "base_price", "true"),
    ("gym_cards", "base_year_price", "true"),
    ("price_items", "base_price", "true"),
)
FROM = r"\mod\s*(?=[0-9])"


def upgrade() -> None:
    """Upgrade schema: a unit, two sections, and no base that says "od"."""
    op.add_column("price_items", sa.Column("unit", sa.Text(), server_default=sa.text("''"), nullable=False))
    op.drop_constraint("ck_price_items_section", "price_items", type_="check")
    op.execute("UPDATE price_items SET section = CASE WHEN section IN ('abc', 'eknjige') THEN 'edukacija' ELSE 'dvorana' END")
    op.create_check_constraint("ck_price_items_section", "price_items", "section IN ('dvorana', 'edukacija')")
    op.execute(sa.text("UPDATE price_items SET unit = :unit, note = '' WHERE note = :note").bindparams(unit=UNIT, note=NOTE))
    for table, column, rows in BASES:
        op.execute(sa.text(f"UPDATE {table} SET {column} = regexp_replace({column}, :od, '', 'gi') "
                           f"WHERE {rows} AND {column} ~* :od").bindparams(od=FROM))


def downgrade() -> None:
    """Downgrade schema: no unit, a section of the old five."""
    op.execute(sa.text("UPDATE price_items SET note = :note WHERE unit = :unit AND note = ''").bindparams(unit=UNIT, note=NOTE))
    op.drop_constraint("ck_price_items_section", "price_items", type_="check")
    op.execute("UPDATE price_items SET section = CASE WHEN section = 'edukacija' THEN 'abc' ELSE 'terapije' END")
    op.create_check_constraint("ck_price_items_section", "price_items",
                               "section IN ('individualni', 'terapije', 'procjena', 'abc', 'eknjige')")
    op.drop_column("price_items", "unit")
