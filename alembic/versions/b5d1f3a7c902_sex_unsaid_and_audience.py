"""users.sex "x"; upitnik_questions.audience

3.12.2026. The owner: "lets make the "Spol" mandatory on signup with a third
option for users which dont want to give that info … Then if a user is male,
avoid the pregnancy questions in the questionaire. Also for users who fill the
questionaire in the gym, lets avoid questions "gdje treniras" and "which
equipment you use" etc which only refer to online training plan users."

1. users.sex may be "x" too, one who would rather not say (models.SEXES),
   told apart from NULL, one never asked. Nothing is filled.
2. upitnik_questions.audience, whom a question is asked: "" everyone,
   "online" a member with an online plan running alone, "not_m" no man
   (qmt.upitnik.AUDIENCES). Every question starts at "": which ones are not
   for everyone is set after it (a script on production, the editor's
   "Kome" in edit mode), not guessed from their words here.

Downgrade: an "x" is NULL again (not said, as before), and the column goes.

Revision ID: b5d1f3a7c902
Revises: c6e2a9b7f415
Create Date: 2026-12-03 01:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b5d1f3a7c902'
down_revision: Union[str, Sequence[str], None] = 'c6e2a9b7f415'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SEXES = ("f", "m", "x")          # models.SEXES' keys, this revision's
AUDIENCES = ("", "online", "not_m")


def upgrade() -> None:
    """Upgrade schema: a third answer to "Spol", and whom a question is asked."""
    op.drop_constraint("ck_users_sex", "users", type_="check")
    op.create_check_constraint("ck_users_sex", "users", "sex IN (" + ", ".join(f"'{s}'" for s in SEXES) + ")")
    op.add_column("upitnik_questions", sa.Column("audience", sa.String(8), server_default=sa.text("''"), nullable=False))
    op.create_check_constraint("ck_upitnik_questions_audience", "upitnik_questions",
                               "audience IN (" + ", ".join(f"'{a}'" for a in AUDIENCES) + ")")


def downgrade() -> None:
    """Downgrade schema: "x" is not said again; every question asked of everyone."""
    op.drop_constraint("ck_upitnik_questions_audience", "upitnik_questions", type_="check")
    op.drop_column("upitnik_questions", "audience")
    op.execute("UPDATE users SET sex = NULL WHERE sex = 'x'")
    op.drop_constraint("ck_users_sex", "users", type_="check")
    op.create_check_constraint("ck_users_sex", "users", "sex IN ('f', 'm')")
