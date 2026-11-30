"""the Reformer type, a plan's extensions, and no way of paying named

30.11.2026, three of the owner's eight changes of that day.

1. "We need a new training type alongside group, individual etc called
   reformer. Amir already manually change the schedule with REFORMER time
   slots. Please align the schedule". The CHECK ck_gym_trainings_plan admits
   "reformer" (models.SESSION_KINDS), and the termini Amir entered before
   there was such a type take it: every weekly slot and every termin whose
   title names the reformer, whatever type it was given (32 slots, 30 of
   them individualni and two, Monday's 17:00 and 19:00, grupni by mistake;
   no booking on any). Their titles stay his. A booking of such a termin,
   had there been one, would stay a booking; only the plan that admits a new
   one changes.
   With them, as the owner agreed ("Yes, fix it too"), the other slot of
   the wrong type: one called "Individualni trening", for one person, saved
   as grupni (Wednesday 11:00). Since members now see only their own plans'
   termini it would have been the group's to see, and not theirs. It and
   its termini become individualni; a past termin keeps its type (what it
   counted as then), and so does one with a booking.

2. "Amir and admins should be able to extend the training plan of any user
   at any given time for a certain amount of days." Adds memberships.extended
   (text, NULL for every plan there: none was extended) and the table
   plan_extensions, one row per extension (models.PlanExtension), empty.

3. "There shouldnt be for now any mention of 'gotovina' or 'kartica'". An
   uplata staff record is "dvorana" from now on: the column's default
   changes, every row there keeps what it was recorded with. The one edited
   text that names a way of paying, the second sentence of the card for a
   member with no plan ("... plaćanje na račun ili karticom."), goes, so
   its new default shows, which names none; a text of it that names neither
   word stays as typed. No other edited text is touched.

And one row of no use any more: "profil.form.sex_hint", the line under the
profile's "Spol" that the owner asked to remove with its slot.

Downgrade drops what was added and narrows the CHECK again: a "reformer"
termin, slot, plan or uplata becomes individualni (the type most of them
had), where the member does not hold individualni already, else the
reformer plan goes. The slots that were grupni by mistake and the edited
text deleted do not come back, and an uplata recorded as "dvorana" reads
as gotovina, the old default.

Revision ID: c4e8b1d7a290
Revises: 7f2c9e4b1a63
Create Date: 2026-11-30 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4e8b1d7a290'
down_revision: Union[str, Sequence[str], None] = '7f2c9e4b1a63'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CK = "ck_gym_trainings_plan"
PLANS = ("grupni", "individualni", "poluindividualni", "rehabilitacija")   # a3f6c1e8d47b's


def _check(plans) -> None:
    op.create_check_constraint(CK, "gym_trainings", "plan IN (" + ", ".join(f"'{p}'" for p in plans) + ")")


def upgrade() -> None:
    """Upgrade schema: the reformer type and its termini, the extensions, the uplata's new default."""
    op.drop_constraint(CK, "gym_trainings", type_="check")
    _check(PLANS + ("reformer",))
    for table in ("session_templates", "training_sessions"):
        op.execute(f"UPDATE {table} SET kind = 'reformer' WHERE title ILIKE '%reformer%'")
    wrong = "kind = 'grupni' AND capacity = 1 AND lower(trim(title)) = 'individualni trening'"
    op.execute(f"UPDATE session_templates SET kind = 'individualni' WHERE {wrong}")
    op.execute(f"UPDATE training_sessions SET kind = 'individualni' WHERE {wrong} AND starts_at > now() "
               "AND NOT EXISTS (SELECT 1 FROM bookings b WHERE b.session_id = training_sessions.id)")

    op.add_column("memberships", sa.Column("extended", sa.Text(), nullable=True))
    op.create_table(
        "plan_extensions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan", sa.String(20), nullable=False),
        sa.Column("days", sa.SmallInteger(), nullable=False),
        sa.Column("extra_sessions", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("payment_id", sa.Integer(), nullable=True),
        sa.Column("before", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_plan_extensions_user_id", "plan_extensions", ["user_id"])

    op.alter_column("payments", "method", server_default=sa.text("'dvorana'"))
    op.execute("DELETE FROM site_copy WHERE key = 'clanarina.none.text' "
               "AND (text ILIKE '%gotovin%' OR text ILIKE '%kartic%')")
    op.execute("DELETE FROM site_copy WHERE key = 'profil.form.sex_hint'")


def downgrade() -> None:
    """Downgrade schema: no reformer type, no extensions, gotovina the uplata's default."""
    op.alter_column("payments", "method", server_default=sa.text("'gotovina'"))
    op.execute("UPDATE payments SET method = 'gotovina' WHERE method = 'dvorana'")
    op.drop_index("ix_plan_extensions_user_id", "plan_extensions")
    op.drop_table("plan_extensions")
    op.drop_column("memberships", "extended")

    for table in ("session_templates", "training_sessions"):
        op.execute(f"UPDATE {table} SET kind = 'individualni' WHERE kind = 'reformer'")
    op.execute("DELETE FROM memberships m WHERE plan = 'reformer' AND EXISTS "
               "(SELECT 1 FROM memberships o WHERE o.user_id = m.user_id AND o.plan = 'individualni')")
    for table in ("memberships", "payments", "gym_trainings"):
        op.execute(f"UPDATE {table} SET plan = 'individualni' WHERE plan = 'reformer'")
    op.drop_constraint(CK, "gym_trainings", type_="check")
    _check(PLANS)
