"""SQLAlchemy ORM. One booking mechanism for everything QMT runs:

a `TrainingSession` of kind "grupni" takes the group (GROUP_SIZE), with `capacity=1` it is a
1:1 termin (personal training, rehab) — no separate appointment system. Sessions
are either generated from a weekly `SessionTemplate` (the standing timetable) or
created one-off.
"""

from __future__ import annotations

import json
from datetime import date as SADate, datetime, time as SATime, timedelta
from decimal import Decimal
from typing import NamedTuple

from sqlalchemy import (
    Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, SmallInteger, String,
    Table, Text, Time, UniqueConstraint, func, text, text as sql_text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Session kinds double as the bookable membership plans; "online" and "prehrana"
# are plans without sessions (course access / nutrition tracking, billed apart).
# "reformer" (30.11.2026, migration c4e8b1d7a290) is the 1:1 training on the
# reformer, its own plan beside individualni (the owner: "We need a new
# training type alongside group, individual etc called reformer").
# "rehabilitacija" reads "Kineziterapija" since 1.12.2026 (PLAN_LABELS; the
# owner: "The rehabilitacija will then be renamed to kineziterapija"): the
# key stays, for it is stored, in addresses and in the order of PLAN_NO.
SESSION_KINDS = ("grupni", "individualni", "poluindividualni", "rehabilitacija", "reformer")
PLAN_TYPES = SESSION_KINDS + ("online", "prehrana")
# How many a group termin takes (1.12.2026, the owner: "it should be 8
# everywhere. Lets store this number at only one place to avoid this mistake
# in the future"). The one place is GymSettings.group_size, which staff
# change in the raspored's edit mode ("Veličina grupe", db.set_group_size; on /admin until 17.12.2026); GROUP_SIZE is what
# it starts as, where no row says otherwise. No group termin or weekly slot
# keeps a number of its own (capacity NULL; his "7A": no exceptions) but one
# that has started, which keeps the size it had once the size changes
# (db.places); texts say it as {grupa} (copy.GROUP_TOKEN). 1 would be a 1:1
# termin, so a group has at least GROUP_MIN.
GROUP_KIND = "grupni"
GROUP_SIZE = 8
GROUP_MIN, GROUP_MAX = 2, 40
# The plans sold by the number of termini, not by the month (30.11.2026, the
# owner: "Individualni, rehabilitacija and reformer should be allowed to be
# bought per slot not per subscription i.e. a fixed number of time slots
# bought"; each uplata's termini last a month unless staff extend them, the
# gym owner's rule of that evening; poluindividualni stays monthly, on
# /moja-clanarina and never on the front page). What a member holds is said by his row
# (Membership.per_slot), not by this list: one who holds such a plan by the
# month from before keeps it so until his next uplata.
SLOT_PLANS = ("individualni", "rehabilitacija", "reformer")
SLOTS_MAX = 100                  # the most termini one uplata may buy
# The plans paid to the studio's account (30.11.2026, the owner: "For now the
# gym memberships and all services in that section will be paid via the
# account"): each has a payment window (/uplata/<plan>), the group's by its
# paket (PAKETI, the trainings a month), the others by the number of termini.
# Poluindividualni has none: it is arranged with the gym owner.
PAY_PLANS = ("grupni",) + SLOT_PLANS
PAKETI = (8, 12, 16)
# the prices that window needs, PaymentDetails.prices' keys: each paket's and
# a termin's of each of the others
PRICE_KEYS = tuple(f"grupni:{n}" for n in PAKETI) + SLOT_PLANS


def price_key(plan: str, n: int) -> str:
    """The key of the price that `n` of `plan` costs: its paket's, or one
    termin's."""
    return f"{plan}:{n}" if plan == "grupni" else plan
PLAN_LABELS = {
    "grupni": "Grupni trening",
    "individualni": "Individualni trening",
    "poluindividualni": "Poluindividualni trening",
    "rehabilitacija": "Kineziterapija",
    "reformer": "Reformer",
    "online": "Online trening",
    "prehrana": "Prehrana",
}
# The online plan is sold in three tiers (20.10.2026), the landing's three
# QMove cards: Membership.tier holds one of them for an online membership.
# A tier's name everywhere in the app is its card's title slot,
# "<slot>.title" in src/qmt/copy.py ("QMove START" by default), as the gym
# owner typed it: renaming a card renames the tier on every page.
ONLINE_TIERS = ("start", "pro", "elite")
ONLINE_TIER_SLOTS = {"start": "offer.online", "pro": "offer.online2", "elite": "offer.online3"}

# Post-training feedback (the Strava pattern): RPE number + how it felt.
FEELING_LABELS = {"slabo": "Slabo", "dobro": "Dobro", "odlicno": "Odlično"}

# A member's sex, as "Spol" offers it (27.11.2026; User.sex), in this order.
# Since 3.12.2026 asked of everyone (the owner: "lets make the "Spol"
# mandatory on signup with a third option for users which dont want to give
# that info"): "x" is one who would rather not say, its words the
# profil.form.sex_none slot (SEX_UNSAID), and NULL one never asked. The
# grammar reads "f" and "m" alone (a text's slash forms, "bio/la", as his:
# grammar.gendered), "x" as not said; the questionnaire asks no man the
# questions marked so (qmt.upitnik.AUDIENCES).
SEXES = {"f": "Žensko", "m": "Muško", "x": "Ne želim navesti"}
SEX_UNSAID = "x"

# An online programme's day (30.10.2026, ProgramDay): its sections, in the
# day's order (the dict's order), each item in one of them; and the weekday
# a day suggests, 0 = ponedjeljak (a suggestion, never a gate). The main
# section's key stays `trening` (the CHECK, the stored value); since
# 2.11.2026 it read "Glavni dio", the coaching term for a session's main
# part: a day is "Trening 1" now, and "Trening 1" holding a section called
# "Trening" is the confusion Amir asked to remove. Since 23.11.2026 a day
# has two main parts (the owner, for Amir: "an option to add 'glavni dio A'
# and 'glavni dio B', so two separate main parts of a training"):
# `trening` reads "Glavni dio A", every item and pass already there in it,
# and `trening_b` is "Glavni dio B" (migration dc22ce1ed7e6, the CHECK).
# Since 26.11.2026 a third, `trening_c`, "Glavni dio C" (the owner: "Lets
# have Glavni dio A, B and C but lets also allow Amir to rename them.";
# migration a7d3c5e9f214, the CHECK), and any part of a day may carry a
# name of its own (ProgramDayPart): these are the default names.
SECTIONS = {"zagrijavanje": "Zagrijavanje", "trening": "Glavni dio A", "trening_b": "Glavni dio B",
            "trening_c": "Glavni dio C", "istezanje": "Istezanje"}
WEEKDAYS = ("ponedjeljak", "utorak", "srijeda", "četvrtak", "petak", "subota", "nedjelja")
# the days short, "pon 8.9. 18:00": the app's pages (app.py, the templates'
# weekdays_short) and the day-before email (reminders.py), one table since
# 29.11.2026
WEEKDAYS_SHORT = ["pon", "uto", "sri", "čet", "pet", "sub", "ned"]
# What a programme is (24.11.2026, the owner: "A training can be of online
# training class or gym training class ('dvoranski' or 'online') and he would
# like to create trainings which are only aimed for a gym training"): an
# online one is matched to its razina's clients, a dvoranski one is the
# trainer's own plan for the gym, which no client sees (Program.venue; the
# forms' "Vrsta").
VENUES = {"online": "Online", "dvorana": "Dvoranski"}


def plural(n: int, one: str, few: str, many: str) -> str:
    """The noun after a count, as Croatian says it: `one` after 1, 21, 31 …
    (not 11), `few` after 2–4, 22–24 … (not 12–14), `many` after the rest
    ("1 dan", "3 dana", "5 dana"; "1 vježba", "2 vježbe", "7 vježbi")."""
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


# Two-letter badges for tight tables (korisnici); legend renders from this.
PLAN_ABBR = {
    "grupni": "GT",
    "individualni": "IT",
    "poluindividualni": "PI",
    "rehabilitacija": "KT",
    "reformer": "RF",
    "online": "OT",
    "prehrana": "PR",
}


def add_month(d: SADate) -> SADate:
    """Same day next month, clamped to month length (31.1. → 28.2.)."""
    import calendar
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return SADate(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def sub_month(d: SADate) -> SADate:
    """Same day previous month, clamped (31.3. → 28.2.)."""
    import calendar
    y, m = (d.year - 1, 12) if d.month == 1 else (d.year, d.month - 1)
    return SADate(y, m, min(d.day, calendar.monthrange(y, m)[1]))


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    # the sex the member gave (27.11.2026, migration 3d9a6f2c8b51): SEXES' keys or NULL;
    # an admin is always staff (15.12.2026, migration b7d41c9e2a60: is_admin below)
    __table_args__ = (CheckConstraint("sex IN ('f', 'm', 'x')", name="ck_users_sex"),
                      CheckConstraint("NOT is_admin OR is_trainer", name="ck_users_admin_staff"))

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    # `name` predates the profile and holds the FIRST name; the rest of the
    # basic info (profil page) lives in the columns below, all optional at
    # signup — login nudges clients to /profil until prezime + datum are in.
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    birth_date: Mapped[SADate | None] = mapped_column(Date, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # The karton's body facts (23.11.2026, Amir: "tjelesna visina, tjelesna
    # masa … ograničenja koja će se on napisati, bolovi itd."; migration
    # 0401f7fb9861): the height, one number with no history (the owner:
    # "Height not needing a history"), typed on the karton's "Tjelesna
    # kompozicija" since 26.11.2026 (on /profil until then), 100–250 cm
    # (db.read_height, db.set_height), NULL for none; and the member's own free text of his
    # limitations and pains, on the karton, cleaned as copy is (copy.clean,
    # db.set_limitations), "" for none. His weight is a dated history of its
    # own (Weight), his monthly photos too (ProgressPhoto).
    height_cm: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    limitations: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    # His sex (27.11.2026, "Spol"; db.read_sex, db.update_profile): "f",
    # "m" or "x" for one who would rather not say (SEXES), NULL for never
    # asked, which an account made before 3.12.2026 is until he answers
    # (the sign-up, the profile, the step before the questionnaire). The
    # grammar reads it (grammar.gendered) and the questionnaire (no
    # pregnancy questions for a man); shown to nobody.
    sex: Mapped[str | None] = mapped_column(String(1), nullable=True)
    # The day the raspored asks him to fill the questionnaire again
    # (1.12.2026, db.postpone_upitnik; the owner: "an option to postpone the
    # notification for a month, but it never goes away until the user fills
    # it out"): a month after he put it off, NULL for never.
    upitnik_remind_on: Mapped[SADate | None] = mapped_column(Date, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # The trainer runs the timetable and sees rosters; clients only see their own
    # bookings. Same one-owner shape as mojimakrosi's is_admin.
    is_trainer: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    # The admin's rights beside staff's (15.12.2026, migration b7d41c9e2a60;
    # the owner: "a new role for a trainer who is not an admin … The trainer
    # is allowed to do everything Amir can do except changing the
    # subscriptions, shouldnt have a view in the number of users, the revenue
    # of the gym"): memberships and uplate, the accounts, the messages to
    # many, and the in-place editor whole ("The trainer shouldnt be allowed
    # to change any text with the "uredi tekst" button.."; app._is_admin,
    # _require_admin, _can_edit_texts). is_trainer still
    # means staff, so an admin is staff too (ck_users_admin_staff); staff
    # without it is a Trener. The owner holds every right by his email, the
    # flag or not; docs/staff.md.
    is_admin: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    # A staff account's PIN for the gym's tablet (17.12.2026, migration
    # c4e8a1f05b37; the owner: "the goal is for him to setup a tablet in the
    # middle of the gym and then people can use the tablet instead of their
    # phones to track their trainings", and of the lock: "I want the lock"):
    # 4 digits, kept as a password is (auth.hash_password, bcrypt), set the
    # first time the account locks a termin's window and changed there
    # ("Promijeni PIN"); NULL for an account that never locked one
    # (app.tablet_lock, docs/staff.md). Never in a session, never logged.
    tablet_pin: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Sign-up proves nothing about inbox ownership until this is true; login
    # refuses unverified accounts (same contract as mojimakrosi).
    email_verified: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    # One Stripe Customer per account, created on the first checkout and reused
    # for every subscription and the billing portal after that.
    stripe_customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    # His Google account, by its subject (7.12.2026, migration d52f8e1ba3c4;
    # the owner: "I would implement google prijava now as well, yes"): the
    # id Google gives the account in every sign-in, which never changes when
    # its address does. Set when he first signs in with Google (an account
    # of his address linked, or one made by it: db.google_account,
    # db.create_google_user), NULL for an account that never did. One
    # account a Google account (unique). An account made by Google has no
    # password (password_hash NULL) until "Zaboravljena lozinka" sets one.
    google_sub: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    # The moment the account registered. While its email is not verified:
    # the moment of its last sign-up or link asked (db.restart_signup,
    # db.link_asked, 11.12.2026), from which the days are counted after
    # which an account nobody confirmed goes (db.delete_unverified).
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def full_name(self) -> str | None:
        return " ".join(p for p in (self.name, self.last_name) if p) or None

    @property
    def profile_complete(self) -> bool:
        return bool(self.name and self.last_name and self.birth_date)


class SessionTemplate(Base):
    """A standing weekly timetable entry ("Grupni trening, pon 18:00").

    Concrete sessions are materialized from templates lazily when a week is first
    viewed — no cron needed, and editing a template only affects weeks nobody has
    opened yet (already-materialized sessions keep their own row and bookings).

    `capacity` is how many one of its termini takes; a group's has none
    (the CHECK): every group termin takes the one size (GROUP_SIZE above).
    """

    __tablename__ = "session_templates"
    __table_args__ = (CheckConstraint("(kind = 'grupni') = (capacity IS NULL)", name="ck_session_templates_capacity"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20), server_default=text("'grupni'"), default="grupni")
    weekday: Mapped[int] = mapped_column(Integer)          # 0 = ponedjeljak
    start_min: Mapped[int] = mapped_column(Integer)        # minutes from midnight, local
    duration_min: Mapped[int] = mapped_column(Integer, server_default=text("60"), default=60)
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TrainingSession(Base):
    """One termin. `capacity` is how many it takes; a group's is NULL, the
    one size (GROUP_SIZE above), until that size changes after it has
    started: then it keeps the size it had (db.set_group_size). Read it with
    db.places, never by itself; every other kind has a number (the CHECK)."""

    __tablename__ = "training_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int | None] = mapped_column(
        ForeignKey("session_templates.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20), server_default=text("'grupni'"), default="grupni")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    duration_min: Mapped[int] = mapped_column(Integer, server_default=text("60"), default=60)
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Cancelled sessions stay visible (crossed out) rather than vanishing — people
    # remember "there was a training here" and an empty gap looks like a bug.
    canceled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # A template must generate a given occurrence at most once (the lazy
    # materializer runs on every week view, possibly concurrently).
    __table_args__ = (UniqueConstraint("template_id", "starts_at", name="uq_session_template_start"),
                      CheckConstraint("kind = 'grupni' OR capacity IS NOT NULL", name="ck_training_sessions_capacity"))

    bookings: Mapped[list["Booking"]] = relationship(back_populates="session")


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("training_sessions.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # The staff account that added him after the termin began (10.12.2026,
    # migration 93ad451b36ea; the roster's "Dodaj člana", db.add_late), set
    # by that add alone: NULL for every booking a member made himself. The
    # roster marks such a row and offers "Ukloni" on it alone. SET NULL: a
    # deleted staff account takes no booking with it (the row then reads as
    # one he made himself).
    added_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (UniqueConstraint("user_id", "session_id", name="uq_booking_user_session"),)

    session: Mapped[TrainingSession] = relationship(back_populates="bookings")
    # two keys to users since added_by: the member's is user_id
    user: Mapped[User] = relationship(foreign_keys=[user_id])


class Extension(NamedTuple):
    """Membership.extended read: the cycle boundaries as the extension moved
    them (`marks`, ascending: the extended cycle is [marks[0], marks[1]),
    the last mark is the next_payment of that moment), and what that cycle
    got in all: `days` and, for a plan with a paket, `extra` trainings.

    Since 7.12.2026 the same marks also keep the boundaries of a cycle whose
    dates staff typed with its uplata (db.record_payment: [Početak, Kraj),
    which need not be a month), with `days` 0 and `extra` 0 where no
    extension stands on the first of them: a typed cycle is no extension
    (Membership.extended_on answers None for it), only boundaries that
    cycle_bounds keeps."""

    marks: tuple[SADate, ...]
    days: int
    extra: int


class Pack(NamedTuple):
    """The termini one uplata bought (30.11.2026; Membership.packs): `id` the
    uplata's, `n` how many, `since` the moment from which a termin may use
    them, `until` the last day one may. That is a month after the uplata,
    and staff's "Produlji" alone moves it (the gym owner's rule: "an expiry
    date of one month, unless Amir prolongs them manually"), never another
    uplata: each uplata's termini have a date of their own."""

    id: int
    n: int
    since: datetime
    until: SADate

    def holds(self, use: "SlotUse") -> bool:
        return self.since <= use.at and use.day <= self.until


class SlotUse(NamedTuple):
    """One thing that uses a bought termin (db.fill_slots reads them, never
    stored, so they cannot drift from the bookings): a live booking of the
    plan's kind, or a training staff made outside a termin against the plan
    (`training`, its id). `at` its moment, `day` that moment's day in
    Zagreb."""

    at: datetime
    day: SADate
    training: int | None = None


def share_out(packs, uses) -> tuple[list[list[SlotUse]], list[SlotUse]]:
    """Which uplata's termini each use takes: the uses in the order of their
    moments, each from the pack that ends first among those that hold it and
    have one left. As many uses as can have a termin get one, whatever order
    they were booked in (each pack is one stretch of time, so no other
    choice leaves room for more), and what ends soonest is used first.
    Returns each pack's uses, in the packs' order, and the uses no pack has
    room for."""
    shares: list[list[SlotUse]] = [[] for _ in packs]
    without = []
    for use in sorted(uses, key=lambda u: u.at):
        room = [i for i, p in enumerate(packs) if len(shares[i]) < p.n and p.holds(use)]
        (shares[min(room, key=lambda i: (packs[i].until, packs[i].id))] if room else without).append(use)
    return shares, without


class Membership(Base):
    """One plan one client holds, in one of two ways (30.11.2026, the CHECK
    ck_memberships_month_or_slots: exactly one of them).

    **By the month** (`next_payment`): the trainer records each uplata by
    hand, in the gym; dates do the gating. `next_payment` lands a month
    after a payment: it is Kraj, where the paid period ends (its cycles,
    its paket, what the next uplata buys). The day the next payment is
    expected, "Sljedeća uplata" (`pay_day`), is Kraj itself unless staff
    set it later for this member (9.12.2026, `pay_shift_days`); dospijeće
    (the grace deadline) is a week after it, and the plan admits booking of
    its session kind until dospijeće passes. Staff may push Kraj on by some
    days ("Produlji": db.extend_membership, `extended`), the payment day
    with it.

    **By termini** (`packs`, SLOT_PLANS): what each uplata bought, with a
    date of its own, a month after it (Pack; staff's "Produlji" moves one).
    Each live booking of its kind uses one, a cancelled one gives it back
    (both by reading the bookings themselves: SlotUse), and what is unused
    after its date is gone. No cycle, no dospijeće, no grace week.
    """

    __tablename__ = "memberships"

    GRACE_DAYS = 7
    # the most days "Sljedeća uplata" may be after Kraj (9.12.2026;
    # db.set_pay_day says why 20)
    PAY_SHIFT_MAX = 20

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan: Mapped[str] = mapped_column(String(20))          # one of PLAN_TYPES
    paid_on: Mapped[SADate] = mapped_column(Date)
    next_payment: Mapped[SADate | None] = mapped_column(Date, nullable=True)      # NULL: by termini
    # by termini (migration e7b3a9c15d42): what each uplata bought, a JSON
    # array `bought` reads: [{"id", "n", "since" (ISO, Zagreb), "until"}]
    packs: Mapped[str | None] = mapped_column(Text, nullable=True)
    # what uses them: put on the rows read by db.fill_slots, no column
    slot_uses = None
    # Set while a Stripe subscription renews this plan; cleared when Stripe
    # reports it deleted. The DATES still gate access — a cancelled
    # subscription just stops extending them, and the plan lapses on its own.
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    # The shop sells grupni as 8/12/16 treninga a month; NULL means unlimited
    # (every other plan, and an uplata recorded without a tier). What one
    # cycle allows is quota_on's answer, not this number alone.
    sessions_per_cycle: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The online plan's tier (20.10.2026): one of ONLINE_TIERS, the
    # landing's QMove card that is the member's, for an online membership;
    # NULL for every other plan. Each uplata restates it (db.record_payment);
    # a NULL on an online row reads as "start", the base tier.
    tier: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # The extension of a cycle (30.11.2026, migration c4e8b1d7a290), a JSON
    # object {"marks": [ISO dates], "days", "extra"} that `extension` reads;
    # NULL for a plan never extended, and again once an uplata starts afresh
    # (db.record_payment). Kept on this row, not read off the extensions'
    # own (PlanExtension), because every count of a cycle reads it. Since
    # 7.12.2026 it also keeps the boundaries of a cycle an uplata with typed
    # dates set ("days" 0 and "extra" 0 where no extension stands on its
    # first cycle: Extension), for the same reason: a cycle that is not a
    # month cannot be counted back from its end.
    extended: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "Sljedeća uplata" after Kraj (9.12.2026, migration a0e23ad136d0; the
    # owner: "I would have four dates tied to each user. We have 'datum
    # uplate' when the user paid, 'početak' and 'kraj' which denote the
    # period of the subscription and a new date called 'datum iduceg
    # placanja' when the dospijece period of 7 days starts ticking for that
    # particular user. The default for 'datum iduceg placanja' for each user
    # is the same as 'kraj', but he can change it for some users like the
    # ones paying on the 15. of the month"): how many days after Kraj
    # (next_payment) his next payment is expected, 1 to PAY_SHIFT_MAX; NULL
    # the same day as Kraj. Kept as the distance, not as a date: it is a
    # standing arrangement, and every later uplata (typed or by the rule,
    # staff's or Stripe's) and every "Produlji" moves Kraj, which the
    # payment day follows by itself (Kraj 1.2., payment 15.2.) with nobody
    # typing it each month. Read through pay_day, never alone.
    pay_shift_days: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # "Treninga u razdoblju" (10.12.2026, migration 5b2e8d4c7a19; the owner:
    # "proportional scaling by days … The default in that box is scaled as we
    # agreed, but he can change it whenever"): the number of trainings a paid
    # period of a plan with a paket allows in its paket's place, a JSON
    # object {"<the period's first day, ISO>": n} that period_numbers reads;
    # NULL for none (every period counts the paket). Keyed by the cycle's
    # first day (cycle_bounds), because a period is one cycle, also one of
    # two months ("Is 24 as one count for two months right?": "yes"). A
    # column of its own, not in `extended`: every rebuild of the marks (a
    # typed uplata, "Produlji", both undos, an uplata that starts afresh,
    # Stripe's too) would have to carry it; only what the number's rules
    # name touches it (db.record_payment, void_last_payment,
    # extend_membership, void_last_extension, set_period_sessions).
    period_sessions: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("user_id", "plan", name="uq_membership_user_plan"),
        CheckConstraint("(packs IS NULL) = (next_payment IS NOT NULL)", name="ck_memberships_month_or_slots"),
        CheckConstraint(f"pay_shift_days IS NULL OR pay_shift_days BETWEEN 1 AND {PAY_SHIFT_MAX}",
                        name="ck_memberships_pay_shift_days"),
    )

    @property
    def per_slot(self) -> bool:
        """Held by termini, not by the month."""
        return self.packs is not None

    @property
    def bought(self) -> tuple[Pack, ...]:
        """`packs` read; () for none, or for text that is no such array (no
        termini: nothing is booked on what cannot be read)."""
        try:
            return tuple(Pack(int(p["id"]), int(p["n"]), datetime.fromisoformat(p["since"]),
                              SADate.fromisoformat(p["until"])) for p in json.loads(self.packs or "[]"))
        except (ValueError, KeyError, TypeError):
            return ()

    def _shared(self) -> tuple[list[list[SlotUse]], list[SlotUse]]:
        """share_out of this row's. One db.fill_slots has not read the uses
        of is a mistake of the code: an error, never "none used", which
        would sell the termini again."""
        if self.slot_uses is None:
            raise RuntimeError("the membership's termini were not counted (db.fill_slots)")
        return share_out(self.bought, self.slot_uses)

    @property
    def unpaid_uses(self) -> list[SlotUse]:
        """The uses no uplata's termini cover (one undone after they were
        booked); the next uplata covers them first."""
        return self._shared()[1]

    def unused_packs(self, today: SADate) -> list[tuple[Pack, int]]:
        """Each uplata that still has unused termini, and how many: the ones
        that still run first (the soonest to end first), then the ended ones
        (the latest first). The ended ones' are gone unless staff extend
        them."""
        found = [(p, p.n - len(used)) for p, used in zip(self.bought, self._shared()[0]) if len(used) < p.n]
        return (sorted((x for x in found if today <= x[0].until), key=lambda x: (x[0].until, x[0].id))
                + sorted((x for x in found if x[0].until < today), key=lambda x: (x[0].until, x[0].id), reverse=True))

    def open_packs(self, today: SADate) -> list[tuple[Pack, int]]:
        """unused_packs' running ones: what can still be booked, and until when."""
        return [x for x in self.unused_packs(today) if today <= x[0].until]

    def ended_unused(self, today: SADate) -> SADate | None:
        """The day his newest termini ended with some unused, when none is
        left to book; None otherwise (older ones that ended are not why
        there is none, once later ones were bought and used)."""
        unused = self.unused_packs(today)
        if not unused or today <= unused[0][0].until:
            return None
        day = unused[0][0].until
        return day if day == max(p.until for p in self.bought) else None

    def slots_left(self, today: SADate) -> int:
        """The termini left to book."""
        return sum(left for _, left in self.open_packs(today))

    def takes(self, uses, without: int | None = None) -> int:
        """How many of `uses` there are termini for, taken in their order up
        to the first there is none for, beside all that is booked: ONE rule
        for booking, its series and a training staff add. Counting what is
        left would not do: a termin left may have ended by that day.
        `without`: a training being moved, which keeps its own."""
        packs, held = self.bought, [u for u in self.slot_uses or () if without is None or u.training != without]
        owed, n = len(self._shared()[1] if without is None else share_out(packs, held)[1]), 0
        for use in uses:
            held.append(use)
            if len(share_out(packs, held)[1]) > owed:
                break
            n += 1
        return n

    @property
    def auto_renew(self) -> bool:
        return bool(self.stripe_subscription_id) and not self.cancel_at_period_end

    @property
    def extension(self) -> Extension | None:
        """`extended` read; None for none, or for text that is no such object."""
        if not self.extended:
            return None
        try:
            data = json.loads(self.extended)
            marks = tuple(SADate.fromisoformat(d) for d in data["marks"])
            days, extra = int(data["days"]), int(data["extra"])
        except (ValueError, KeyError, TypeError):
            return None
        return Extension(marks, days, extra) if len(marks) > 1 and list(marks) == sorted(set(marks)) else None

    def cycle_bounds(self, on: SADate) -> tuple[SADate, SADate]:
        """[start, end) of the monthly cycle containing `on`.

        Anchored on `next_payment`, not `paid_on`: paying early moves paid_on
        but keeps the cycle grid, so the paid month is always exactly
        [next_payment − 1 mj, next_payment) and quotas never smear across an
        early renewal. Dates beyond next_payment fall into the following
        window — booking ahead spends next month's quota, not this month's.

        An extended cycle (30.11.2026) is longer than a month, so a month
        back from its end is not its start: its first days' trainings would
        fall out of the count and come back to the member as free ones. Its
        boundaries are therefore kept (`extension`'s marks); before the first
        the months run back from it, after the last they run on from it (the
        dates each later uplata buys). A cycle whose dates staff typed with
        its uplata (7.12.2026, [Početak, Kraj)) is kept the same way, in the
        same marks: this stays the one place a cycle is computed.
        """
        ext = self.extension
        marks = ext.marks if ext is not None else (sub_month(self.next_payment), self.next_payment)
        for start, end in zip(marks, marks[1:]):
            if start <= on < end:
                return start, end
        start, end = (sub_month(marks[0]), marks[0]) if on < marks[0] else (marks[-1], add_month(marks[-1]))
        while on >= end:
            start, end = end, add_month(end)
        while on < start:
            start, end = sub_month(start), start
        return start, end

    def extended_on(self, on: SADate) -> Extension | None:
        """The extension, when the cycle that holds `on` is the one it
        lengthened; else None (a month before it, or one paid after it).
        Marks that only keep a typed uplata's cycle (`days` 0: no
        "Produlji" made them, 7.12.2026) are no extension: None, so nothing
        says "Produljeno za" of that cycle, its paket is the paket and a
        later "Produlji" of it starts from nothing."""
        ext = self.extension
        return ext if ext is not None and ext.days and ext.marks[0] <= on < ext.marks[1] else None

    @staticmethod
    def read_periods(text: str | None) -> dict[SADate, int]:
        """A `period_sessions` text read (the row's, or the one a
        Payment.before kept): each paid period's own number of trainings, by
        its first day; {} for none, or for text that is no such object."""
        if not text:
            return {}
        try:
            found = {SADate.fromisoformat(day): int(n) for day, n in json.loads(text).items()}
        except (ValueError, TypeError, AttributeError):
            return {}
        return {day: n for day, n in found.items() if n >= 1}

    @property
    def period_numbers(self) -> dict[SADate, int]:
        """`period_sessions` read (read_periods): a new dict, the caller's to change."""
        return self.read_periods(self.period_sessions)

    def period_number(self, on: SADate) -> int | None:
        """The number of trainings the cycle that holds `on` has of its own
        (10.12.2026, "Treninga u razdoblju"); None where it counts the paket.
        A plan without a paket and one held by termini have none."""
        if not self.sessions_per_cycle or not self.period_sessions:
            return None
        return self.period_numbers.get(self.cycle_bounds(on)[0])

    def quota_on(self, on: SADate) -> int | None:
        """The trainings the cycle that holds `on` allows: the paket, or
        since 10.12.2026 the number that period has of its own
        (period_number: a period longer or shorter than a month, scaled or
        typed by staff), and in an extended cycle what staff added to it
        (`Extension.extra`) on top of either; None for a plan without a
        paket. ONE rule (30.11.2026) for booking, the series, a training
        staff add and every "n od N"."""
        if not self.sessions_per_cycle:
            return None
        ext = self.extended_on(on)
        own = self.period_number(on)
        return (own if own is not None else self.sessions_per_cycle) + (ext.extra if ext is not None else 0)

    def last_paid_day(self, today: SADate) -> SADate:
        """`today`, or once next_payment has come (the days to a later
        payment day, the grace week, a lapsed plan) the last paid day, the
        one before it: the day whose cycle is the member's own now (its
        extension, its tint in the month view). A plan held by termini has
        no cycle: `today`."""
        return today if self.per_slot else min(today, self.next_payment - timedelta(days=1))

    user: Mapped[User] = relationship()

    def pay_day_for(self, end: SADate) -> SADate:
        """The payment day of a period of this plan that ends on `end` (a
        Kraj): `end` itself, or the days staff set after it
        (pay_shift_days, 9.12.2026). ONE place for the date: pay_day,
        dospijeće, what an uplata or an undo would leave (db.next_cycle,
        /clanarine's words), and in SQL pay_day_sql."""
        return end + timedelta(days=self.pay_shift_days or 0)

    def dospijece_for(self, end: SADate) -> SADate:
        """The dospijeće of a period that ends on `end`: the last of the 7
        days (GRACE_DAYS) that begin on its payment day."""
        return self.pay_day_for(end) + timedelta(days=self.GRACE_DAYS)

    @property
    def pay_day(self) -> SADate | None:
        """"Sljedeća uplata" (9.12.2026): the day his next payment is
        expected, from which the 7 days to dospijeće count. Kraj
        (next_payment) unless staff set it later (db.set_pay_day, or the
        uplata's fourth date): between the two the plan simply runs, nothing
        due. Due-ness reads it (is_due, the chip, the status's amber, the
        reminders, his page's "Sljedeća uplata"); the paid period and its
        cycles read next_payment. None for a plan held by termini."""
        return None if self.per_slot else self.pay_day_for(self.next_payment)

    @property
    def dospijece(self) -> SADate | None:
        """The last day of the grace week, the 7th after pay_day; None for a
        plan held by termini, which has none."""
        return None if self.per_slot else self.dospijece_for(self.next_payment)

    @classmethod
    def pay_day_sql(cls):
        """pay_day as a statement reads it beside each row (9.12.2026:
        db.memberships_entering_grace): next_payment and the row's own days
        after it (Postgres adds them to the date); NULL for a plan held by
        termini, whose next_payment is NULL."""
        return cls.next_payment + func.coalesce(cls.pay_shift_days, 0)

    @classmethod
    def dospijece_sql(cls):
        """dospijece in a statement (db.online_tier,
        db.memberships_expiring): pay_day_sql and the grace week."""
        return cls.pay_day_sql() + cls.GRACE_DAYS

    def is_active(self, today: SADate) -> bool:
        """Does the plan run? By the month until dospijeće passes; by termini
        while one is left that has not ended, and then until the end of the
        day after the last one booked (or staff's counted training): until
        then its member still comes, and that termin's training is his to
        write (docs/gym-training.md, rule 1)."""
        if self.per_slot:
            last = max((u.day for u in self.slot_uses or ()), default=None)
            return self.slots_left(today) > 0 or (last is not None and today <= last + timedelta(days=1))
        return today <= self.dospijece

    def is_due(self, today: SADate) -> bool:
        """Its payment is due: the plan runs (is_active) and today is its
        payment day or later, the grace week (pay_day through dospijeće;
        since 9.12.2026 pay_day, which staff may set after Kraj: from Kraj
        to it the plan runs and nothing is due). ONE test (28.11.2026, build 3 of
        roadmap/2026-11-28-admin-view-plan.md), asked by /moja-clanarina's
        chip ("dospijeva", within GRACE_DAYS of dospijeće) and by a member's
        status (member_status: amber), so the two never disagree. Termini
        are paid before they are booked: a plan held by them is never due."""
        return not self.per_slot and self.is_active(today) and today >= self.pay_day


# A member's status (28.11.2026, build 3 of roadmap/2026-11-28-admin-view-plan.md;
# the owner: "a user's logo is in a different color depending on his
# subscription status (green->active, amber -> grace period, red->inactive
# subscription)" … "Whenever a user is displayed, his name should also be
# colored in green, amber or red"; one who never had a plan: "neutral grey is
# fine"): grace, active, lapsed or none, asked in that order. A staff account
# has no membership of its own: it is "admin" in the admin view and "active"
# in the member view, where it counts as holding every plan (app._status_of).
def member_status(memberships, today: SADate) -> str:
    """A member's status from his membership rows (any of PLAN_TYPES,
    prehrana too) on `today`, pure: "grace" when any plan runs and its
    payment is due (Membership.is_due, the grace week: /moja-clanarina's
    "dospijeva"), else "active" when any plan runs (is_active, until
    dospijeće), else "lapsed" when he holds a row and none runs, else "none"
    (he never had a plan). The avatar's class, a name's class (its colour,
    base.html's --st-*) and the chip all come from these tests."""
    plans = [m for m in memberships if m.plan in PLAN_TYPES]
    if any(m.is_due(today) for m in plans):
        return "grace"
    if any(m.is_active(today) for m in plans):
        return "active"
    return "lapsed" if plans else "none"


def covered_days(memberships, first: SADate, last: SADate, today: SADate,
                 spans: dict[int, list[tuple[SADate, SADate]]] | None = None) -> dict[SADate, str]:
    """The days in [first, last] that a member's gym plans cover, each
    "active" (paid: green) or "grace" (the grace week, its payment due:
    amber), pure: what /raspored's month and, since 30.11.2026, its week's
    days are tinted by (the owner: "lightly color in some transperent green
    color the dates for which the subscription plan is active and in amber
    … for the grace period").

    Only the plans that book termini count (SESSION_KINDS); online and
    prehrana hold no termin. Termini bought by number cover, each uplata's
    on its own, the days from it to their last one, and once all are used to
    the day of the last of them: never a grace week. A plan held by the
    month covers its paid period, from the start of its cycle (Membership.cycle_bounds,
    anchored on next_payment, an extended cycle whole) to next_payment, then
    since 9.12.2026 the days from Kraj to a later payment day staff set
    (Membership.pay_day) "active" too: covered by arrangement, not paid,
    the plan simply running; then its grace week from the payment day
    through dospijeće (is_due's days), inclusive: it books until dospijeće
    passes (is_active). The cycle is the
    one today falls in, cycle_usage's "ovaj ciklus", so a member who paid a
    month ahead is covered from the cycle he is in now; once next_payment
    has passed (the grace week, a lapsed plan) it is the last paid cycle.
    Days of the period already behind count too. A lapsed plan keeps its
    last period and covers nothing after dospijeće.

    `spans` (the night of 30.11.2026, the owner: "Why are the previous dates
    not in green?"): by a membership's id, every stretch it was paid for
    (db.paid_spans), each [start, end), its days to the payment day and its
    grace week after it (the plan's days after Kraj as they are now: none
    of before is kept); a renewal no longer takes the colour off the months
    before it. A plan
    without (its records do not add up to its dates) is its running period
    alone, as above. A day any plan has paid
    for is "active", "grace" only where none has: with the due one first
    (a status's order), two plans due a week apart read amber, green,
    amber."""
    days: dict[SADate, str] = {}
    for m in memberships:
        if m.plan not in SESSION_KINDS:
            continue
        if m.per_slot:
            for pack, used in zip(m.bought, m._shared()[0]):
                stop = min(pack.until if len(used) < pack.n else used[-1].day, last)
                day = max(pack.since.date(), first)
                while day <= stop:
                    days[day] = "active"
                    day += timedelta(days=1)
            continue
        for start, end in ((spans or {}).get(m.id)
                           or [(m.cycle_bounds(m.last_paid_day(today))[0], m.next_payment)]):
            pay = m.pay_day_for(end)                     # Kraj, or the payment day staff set after it
            day, stop = max(start, first), min(m.dospijece_for(end), last)
            while day <= stop:
                if day < pay:
                    days[day] = "active"
                else:
                    days.setdefault(day, "grace")
                day += timedelta(days=1)
    return days


# How an uplata came, as the ledger keeps it. No page names it (30.11.2026,
# the owner: "There shouldnt be for now any mention of 'gotovina' or
# 'kartica' … Only Amir activates their subscritpion"): an uplata staff
# record is "dvorana", and one recorded before that day keeps the gotovina
# or kartica it was recorded with.
PAYMENT_METHODS = ("dvorana", "gotovina", "kartica", "stripe")
# the most characters of staff's note on an uplata (10.12.2026, Payment.note;
# its column is that long)
PAYMENT_NOTE_MAX = 200


class SiteCopy(Base):
    """A text the trainer or owner edited in place. One row per edited slot;
    no row means the template's default (src/qmt/copy.py). The key is the
    slot name, the text is already cleaned (copy.clean)."""

    __tablename__ = "site_copy"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class Announcement(Base):
    """One of the landing's announcements (#aktualno, in the hero: a new
    group, a course). Since 18.10.2026 a row the trainer or owner adds,
    hides and deletes in edit mode, at most db.MAX_ANNOUNCEMENTS of them;
    before, two fixed sets of copy slots (event1.* / event2.*, which
    migration b48179fcf538 turned into the first two rows). Its texts are
    edited in place like copy, through virtual keys aktualno.<id>.<field>
    (app.py, copy_save), cleaned as copy is (copy.clean); an emptied one
    stays empty since 20.10.2026, and Zadano puts its placeholder back
    (copy.ANNOUNCEMENT_BLANK).
    `position` is the editor's order, 1-based: the order the landing shows
    them in. A new card comes last, and since 29.10.2026 his ↑ / ↓ swap a
    card with its neighbour (db.move_announcement; the owner: "Lets make it
    so that Amir can change the order of these announcement pages"), which
    is why the constraint is deferred, as the upitnik's: a swap is checked
    when it commits, whole (migration b18ebed39701). A deleted card leaves a
    gap. `shown` is the switch: a hidden card is on an editor's page only.
    `image` is the stored photo's file name (served by /slika), or NULL: a
    plain card."""

    __tablename__ = "announcements"

    id: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    shown: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    tag: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    title: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    # "when" is a keyword in too many places (SQL's CASE among them)
    when_text: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    body: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    cta: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    image: Mapped[str | None] = mapped_column(String(128), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # deferred: ↑ / ↓ swap two positions, checked when the swap commits
    __table_args__ = (UniqueConstraint("position", name="uq_announcements_position", deferrable=True,
                                       initially="DEFERRED"),)


class GymCard(Base):
    """One of the landing's gym cards (#dvorana, the section under the online
    tiers: Dvorana, Individualno, and what the gym owner adds beside them,
    "Treninzi za penziće", "Pilates za cure"). Since 20.10.2026 a row the
    trainer or owner adds, hides and deletes in edit mode, at most
    db.MAX_GYM_CARDS of them, as he does the announcements; before, two
    fixed sets of copy slots (offer.dvorana.* / offer.individualno.*, which
    migration 78d539161185 turned into the first two rows). Its texts are
    edited in place like copy, through virtual keys dvorana.<id>.<field>
    (app.py, copy_save), cleaned as copy is (copy.clean); an emptied one
    stays empty since 20.10.2026, and Zadano puts its placeholder back
    (copy.GYM_CARD_BLANK). `points`
    is its bullets, a JSON array of strings, as a ListSlot's site_copy row
    holds them, and `extra` its extra lines under them the same way
    (20.10.2026: plain lines, none until the editor adds one; migration
    c138157ff6bb). `plans` is the plans the card stands for, comma-separated
    ("grupni", "individualni,poluindividualni,rehabilitacija"), "" for
    none: the first prices the card (its price.<plan>.* slots, the ones
    /moja-clanarina prints), the others are the muted line under that
    price, and the button follows them. A card with none (every card the
    owner adds: nothing edits `plans` in place) is his text alone, `price`
    and `unit` its monthly price, `year_price` / `year_unit` its yearly
    one, its button the contact. A card with plans prints its first plan's
    yearly slots too since 21.10.2026 (price.<plan>.year_amount /
    .year_unit, migration 6e2b9d41c7a3), so its own yearly columns are not
    read. `base_price` / `base_year_price` (23.11.2026, migration
    8a67c43d0bb4) are the bazna cijena of its own `price` / `year_price`,
    printed under them (copy.GYM_CARD_BASE_OF). `position` is creation
    order, 1-based; `shown` the switch: a hidden card is on an editor's
    page only."""

    __tablename__ = "gym_cards"

    id: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    shown: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    title: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    lead: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    points: Mapped[str] = mapped_column(Text, server_default=text("'[]'"), default="[]")
    extra: Mapped[str] = mapped_column(Text, server_default=text("'[]'"), default="[]")
    price: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    unit: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    year_price: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    year_unit: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    base_price: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    base_year_price: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    plans: Mapped[str] = mapped_column(String(80), server_default=text("''"), default="")
    # the plan whose payment window the card's button opens (30.11.2026,
    # pay_plan), one of PAY_PLANS, for a card that stands for no plan; ""
    # for none: its button is the contact
    buys: Mapped[str] = mapped_column(String(20), server_default=text("''"), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (UniqueConstraint("position", name="uq_gym_cards_position"),)

    @property
    def plan_keys(self) -> list[str]:
        """The plans, in order: the first prices the card. [] for a card
        that stands for none; a key that is no plan is left out."""
        return [p for p in (k.strip() for k in (self.plans or "").split(",")) if p in PLAN_TYPES]

    @property
    def pay_plan(self) -> str:
        """The plan whose payment window its button opens (one of
        PAY_PLANS): the first of those it stands for that has one, else the
        one set for it (`buys`); "" for neither."""
        own = next((p for p in self.plan_keys if p in PAY_PLANS), "")
        return own or (self.buys if self.buys in PAY_PLANS else "")

    @property
    def point_items(self) -> list[str]:
        """The bullets: the points column read (list_items)."""
        return self.list_items("points")

    @property
    def extra_items(self) -> list[str]:
        """The extra lines under the bullets: the extra column read (list_items)."""
        return self.list_items("extra")

    def list_items(self, column: str) -> list[str]:
        """A list column read, points or extra: a JSON array of strings
        (copy.dump_items writes it); [] when it holds none, or none that
        can be read."""
        try:
            data = json.loads(getattr(self, column) or "[]")
        except ValueError:
            return []
        return [x for x in data if isinstance(x, str) and x] if isinstance(data, list) else []



# The sections of the price list (/cjenik) that hold staff's own lines
# (PriceItem), in the page's order; their headings are the cjenik.h.* slots.
# The group's pakets, QMove and Prehrana are the app's own plans alone.
PRICE_SECTIONS = ("dvorana", "edukacija")


class PriceItem(Base):
    """A service of the price list (/cjenik) that is no plan of the app (the
    gym owner's price list of 1.12.2026: Tecar, the ABC packages, the
    e-book …), a card of its own there: its name, its price with what it is
    for beside it (`unit`, "/ tretman"), the price's bazna cijena and a note
    under them. A row staff add and delete in edit mode, at most
    db.MAX_PRICE_ITEMS of them, for the list he sent is "podložna dopunama".
    Its texts are edited in place through virtual keys cjenik.<id>.<field>
    (app.py, copy_save; copy.PRICE_ITEM_SLOTS), cleaned as copy is
    (copy.clean); an emptied one stays empty. A plan's card is not here: it
    prints its own price slots, so one number is one slot on every page.

    `section` is one of PRICE_SECTIONS, `position` the order of them all,
    1-based (a deleted row leaves a gap). `base_label` is the words before
    its bazna cijena, the day among them: for a service the law's day is
    10.9.2026, but for one first offered after it the day it was offered, so
    each says its own (a new one's is the day it is added)."""

    __tablename__ = "price_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    section: Mapped[str] = mapped_column(String(16))
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    note: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    price: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    unit: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    base_price: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    base_label: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (UniqueConstraint("position", name="uq_price_items_position"),
                      CheckConstraint("section IN ('dvorana', 'edukacija')", name="ck_price_items_section"))


class UpitnikQuestion(Base):
    """One question of the online-trening upitnik (/upitnik). Since
    26.10.2026 a row the trainer or owner adds, removes, hides, reorders and
    classifies in edit mode, at most db.MAX_UPITNIK_QUESTIONS of them (the
    owner: "so that Amir can also add or remove questions from the
    questionnaire"); until then the gym owner's fifteen were fixed in code
    (qmt.upitnik) and only their words were copy slots (upitnik.q<n>.*,
    which migration 3f8a6c2d9b71 turned into rows 1–15, their ids kept).

    The id is the answers' key: a client's answer is stored as "q<id>"
    (OnboardingResponse.answers), so ids come from a sequence and are never
    reused, and a question deleted or hidden since still names its old
    answers on the karton (qmt.upitnik.answer_rows).
    Its texts are edited in place like copy, through virtual keys
    upitnik.<id>.<field> (app.py, copy_save; copy.UPITNIK_QUESTION_SLOTS),
    cleaned as copy is (copy.clean); an emptied one stays empty, and Zadano
    puts a new question's placeholder back (copy.UPITNIK_BLANK). Its
    settings go through POST /upitnik/pitanje/{id} (qmt.upitnik.settings
    holds their rules).

    `position` is the order on the page, 1-based (a deleted row leaves a
    gap; ↑ / ↓ swap two rows, which is why the constraint is deferred: a
    swap is checked when it commits, whole). `part` is 1–4, the heading
    above it (the upitnik.part<n>.h slots). `kind` is what it asks: choice
    (one option), multi (several), scale (1–10), yesno or text. `options`
    are a choice's (and a multi's), a JSON array as a list slot's row holds
    them; `low` / `high` a scale's two ends. `scoring` is the group a
    scale's answer joins in the score, "" (none), "baza" or "navike"; only
    a scale scores. `role` makes it one of the two safety questions, ""
    (none), "pain" (a scale) or "injuries" (a yes / no), at most one row of
    each (the partial unique index). `shown` is the switch: a hidden
    question is asked of nobody and scores nothing, and stays on the
    editor's page.

    Since 27.10.2026 any question may be asked only after a given answer
    to an earlier one (the owner: "if the answer is yes, he would like to
    again ask if she had it in the last year and then if she says yes …
    if it was C-section or not"): `parent_id` is the question it depends
    on and `condition` that question's answer which asks it, "" when it is
    asked always: "yes" / "no" for a yes / no, an option's text for a
    choice or a multi (asked when it is among the answers), ">=N" for a
    scale (N 1–10). Chains are questions whose parent depends on another.
    A parent deleted nulls parent_id (ON DELETE SET NULL) and leaves the
    condition, so the editor's line can say the condition no longer holds:
    such a question, and one whose parent is placed after it or cannot be
    given that answer any more, is asked always; one whose parent is
    hidden (or under a hidden one) is asked of nobody (qmt.upitnik.steps:
    void, muted). The two roles' follow-ups ("Gdje te boli?",
    "Opiši ukratko.", a followup_text column until then) became such
    questions that day (migration 5c1e7a9d2b48)."""

    __tablename__ = "upitnik_questions"
    # `text` is a column of this class: SQLAlchemy's text() is sql_text in its body

    id: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    part: Mapped[int] = mapped_column(Integer, server_default=sql_text("2"), default=2)
    kind: Mapped[str] = mapped_column(String(8), server_default=sql_text("'scale'"), default="scale")
    text: Mapped[str] = mapped_column(Text, server_default=sql_text("''"), default="")
    options: Mapped[str] = mapped_column(Text, server_default=sql_text("'[]'"), default="[]")
    low: Mapped[str] = mapped_column(Text, server_default=sql_text("''"), default="")
    high: Mapped[str] = mapped_column(Text, server_default=sql_text("''"), default="")
    scoring: Mapped[str] = mapped_column(String(8), server_default=sql_text("''"), default="")
    role: Mapped[str] = mapped_column(String(10), server_default=sql_text("''"), default="")
    shown: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("true"), default=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("upitnik_questions.id", ondelete="SET NULL"),
                                                  nullable=True)
    condition: Mapped[str] = mapped_column(String(80), server_default=sql_text("''"), default="")
    # whom it is asked (3.12.2026, qmt.upitnik.AUDIENCES; the owner: no
    # pregnancy questions for a man, no online questions for the gym's
    # members): "" everyone, "online" a member with an online plan running,
    # "not_m" no man
    audience: Mapped[str] = mapped_column(String(8), server_default=sql_text("''"), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (
        UniqueConstraint("position", name="uq_upitnik_questions_position", deferrable=True, initially="DEFERRED"),
        Index("uq_upitnik_questions_role", "role", unique=True, postgresql_where=sql_text("role <> ''")),
        CheckConstraint("audience IN ('', 'online', 'not_m')", name="ck_upitnik_questions_audience"),
    )

    @property
    def option_items(self) -> list[str]:
        """The options: the options column read, a JSON array of strings
        (copy.dump_items writes it); [] when it holds none, or none that can
        be read."""
        try:
            data = json.loads(self.options or "[]")
        except ValueError:
            return []
        return [x for x in data if isinstance(x, str) and x] if isinstance(data, list) else []


class Message(Base):
    """One message of a member's chat with the trainer (3.12.2026, the
    owner: "a chat in the app which will be a chat with the trainer Amir.
    Amir will see messages in his inbox … Users will have a limit of one
    message per day sent to Amir via the app"). A member has one thread,
    `member_id`; `from_staff` says which side wrote it, `sender_id` who
    (a staff member's name shows on his replies; SET NULL keeps a message
    whose writer's account went). `body` is its text as cleaned
    (copy.clean), at most db.MESSAGE_MAX characters. `day` is the Zagreb
    day it was sent: a member's ONE a day is the partial unique index, so
    two sends at once never both pass. `read_at`, when the other side
    opened the thread with it: the trainer's inbox counts the member's
    unread, the member's bubble the trainer's. The whole thread goes with
    the member's account.

    Since 5.12.2026 (the owner): `edited_at`, when the member last changed
    his message ("allow them to edit the message so that the accidental
    sends have a remedy": until the trainer has read it, on its day);
    `auto`, the automatic reply to a message sent outside the chat's
    working hours (ChatHours; no writer); `broadcast_id`, a copy of a
    message staff sent to many members at once (Broadcast). The last two
    are staff's alone, and only a member's message is edited (the CHECKs)."""

    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    sender_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    from_staff: Mapped[bool] = mapped_column(Boolean)
    body: Mapped[str] = mapped_column(Text)
    day: Mapped[SADate] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    auto: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sql_text("false"))
    broadcast_id: Mapped[int | None] = mapped_column(ForeignKey("broadcasts.id", ondelete="CASCADE"), nullable=True)

    __table_args__ = (
        Index("ix_messages_member", "member_id", "id"),
        Index("uq_messages_member_day", "member_id", "day", unique=True, postgresql_where=sql_text("NOT from_staff")),
        Index("ix_messages_broadcast", "broadcast_id", postgresql_where=sql_text("broadcast_id IS NOT NULL")),
        CheckConstraint("char_length(body) BETWEEN 1 AND 1000", name="ck_messages_body"),
        CheckConstraint("from_staff OR (NOT auto AND broadcast_id IS NULL)", name="ck_messages_staff_kinds"),
        CheckConstraint("edited_at IS NULL OR NOT from_staff", name="ck_messages_edited"),
    )


class Broadcast(Base):
    """A message staff sent to many members at once (5.12.2026, the owner:
    "an option to send a message via a push notification to all registered
    users so that they get a notification message. The same message they
    can read in their own chat as well … to only a selected group or a
    manually selected users"). Each member it went to has his copy in his
    thread (Message.broadcast_id); this row is what staff's list of sent
    ones reads: who sent it, its text, to whom (`audience`: the group's
    word when the chosen were exactly one group, else "Odabrani"), to how
    many (`recipients`), and on how many members' phones a notification
    landed (`pushed`: NULL until the sending is done)."""

    __tablename__ = "broadcasts"
    __table_args__ = (CheckConstraint("char_length(body) BETWEEN 1 AND 1000", name="ck_broadcasts_body"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    sender_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    audience: Mapped[str] = mapped_column(String(40))
    recipients: Mapped[int] = mapped_column(Integer)
    pushed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatHours(Base):
    """The chat's working hours, a row a weekday (5.12.2026, the owner: "a
    place where Amir can define what working hours are for the chat.
    Outside the working hours, if users send a message, the message goes
    through but Amir does not get a push notification and the user gets a
    reply"). `weekday` 0 = ponedjeljak … 6 = nedjelja; `opens` and
    `closes` by the Zagreb clock, the hour from `opens` up to `closes`; a
    day without them (both NULL) has none. Since the same evening a second
    shift, `opens2` to `closes2` (the owner: "set working time in two
    shifts like 7-11 and 15-20"), only after the first has ended. Until
    staff first save them the table is empty and db.CHAT_HOURS_DEFAULT
    holds: the studio's own hours."""

    __tablename__ = "chat_hours"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_chat_hours_weekday"),
        CheckConstraint("(opens IS NULL) = (closes IS NULL) AND (opens IS NULL OR opens < closes)",
                        name="ck_chat_hours_span"),
        CheckConstraint("(opens2 IS NULL) = (closes2 IS NULL) AND "
                        "(opens2 IS NULL OR (opens IS NOT NULL AND closes <= opens2 AND opens2 < closes2))",
                        name="ck_chat_hours_second"),
    )

    weekday: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    opens: Mapped[SATime | None] = mapped_column(Time, nullable=True)
    closes: Mapped[SATime | None] = mapped_column(Time, nullable=True)
    opens2: Mapped[SATime | None] = mapped_column(Time, nullable=True)
    closes2: Mapped[SATime | None] = mapped_column(Time, nullable=True)


class ReminderLog(Base):
    """One row per reminder actually sent — the idempotency ledger.

    `ref` pins the reminder to its occasion (plan + cycle date, or a session
    id), so a client is nagged once per dospijeće and once per termin, never
    once per daily run. Claim-then-send: the unique constraint is what makes
    a concurrent double-run harmless.
    """

    __tablename__ = "reminders"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # 'clanarina' | 'termin', the emails; 'p:clanarina' | 'p:termin', the same
    # reminders as push notifications (30.11.2026): each way claims its own
    kind: Mapped[str] = mapped_column(String(12))
    ref: Mapped[str] = mapped_column(String(60))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("user_id", "kind", "ref", name="uq_reminder_once"),)


class PushKeys(Base):
    """The app's own key pair for push notifications (30.11.2026; one row,
    id 1), base64url: qmt/push.py signs with the private one, the browser
    subscribes with the public one. Made once and kept (db.push_keys): a
    device subscribed with another pair gets nothing."""

    __tablename__ = "push_keys"
    __table_args__ = (CheckConstraint("id = 1", name="ck_push_keys_one"),)

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    private: Mapped[str] = mapped_column(String(64))
    public: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PushDevice(Base):
    """A browser a member switched notifications on in (30.11.2026): the
    address its maker's push service gave it (push.allowed), its public key
    and its secret. One row an address: whoever switches them on in that
    browser last has it. It goes when he switches them off or logs out
    there, when his password is reset (with every session), when the push
    service no longer knows it, and with his account. `tested_at`: the last
    test notification, at most one in db.PUSH_TEST_SECONDS."""

    __tablename__ = "push_devices"
    __table_args__ = (UniqueConstraint("endpoint", name="uq_push_device"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    endpoint: Mapped[str] = mapped_column(Text)
    p256dh: Mapped[str] = mapped_column(String(128))
    secret: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GoogleCalendar(Base):
    """A member's Google Calendar, connected from his raspored or his
    profile (8.12.2026, migration e63a9f2cb4d5; the owner: "Lets start
    with step B then", one approval on Google's page and every booking of
    his in his Google Calendar within seconds): one row a member at most.
    The Google account he connected, by its subject and its address (shown
    to him: "Povezano s računom …"; it need not be the one he logs in
    with); the refresh
    token Google gave the app, ENCRYPTED (gcal_sync.seal: never the token
    itself, never an access token, which lives in memory for one sync);
    the id of the calendar the app made in his Google account (NULL until
    the first sync makes it); when he connected it; when it broke (Google
    refused the token: he withdrew the access, or a rotated SECRET_KEY can
    no longer read it), NULL while it works. A broken row keeps no token
    (refresh_sealed NULL): it is no use, and the privacy notice says the
    key is deleted then. It goes with the account, and when he disconnects."""

    __tablename__ = "google_calendars"
    __table_args__ = (UniqueConstraint("user_id", name="uq_google_calendars_user"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    google_sub: Mapped[str] = mapped_column(String(64))
    email: Mapped[str] = mapped_column(String(320))
    refresh_sealed: Mapped[str | None] = mapped_column(Text, nullable=True)
    calendar_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    broken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Payment(Base):
    """The ledger: one row per uplata. A row is never deleted or rewritten;
    a mistaken one is marked void (29.11.2026, "Poništi zadnju uplatu" on
    /clanarine: `voided_at`, `voided_by`, db.void_last_payment), and a void
    uplata counts nowhere (the member's "Računi", /statistika).

    Memberships hold only the CURRENT cycle (paid_on/next_payment get
    replaced on renewal); the owner's traffic reporting — how many payments,
    which plan — needs history, and later the Stripe webhook writes here
    too. `amount_eur` stays NULL until prices exist. The user FK
    is SET NULL: deleting an account must not delete the accounting trail.
    `before` (29.11.2026) is the membership as it was just before a manual
    uplata (any method but stripe), a JSON object (db.record_payment writes
    it, `prior` reads it): {"existed": false} for a plan the member did not
    hold, else {"existed": true, "paid_on", "next_payment" (ISO dates),
    "sessions_per_cycle", "tier", "stripe_subscription_id",
    "cancel_at_period_end", "extended", "packs" (these two since
    30.11.2026, none before: NULL; "next_payment" is null for a plan held by
    termini)}; what an undo puts back. Never the plan's payment day after
    Kraj (Membership.pay_shift_days, 9.12.2026): a standing arrangement,
    which no undo takes back. `slots` is how many termini
    the uplata bought (30.11.2026), NULL for a month's. NULL on a Stripe
    payment and on every row from before 29.11.2026 (migration
    7f2c9e4b1a63): those cannot be undone.

    `period_start` and `period_end` (7.12.2026, migration b981ce74a23b; the
    trainer: "A ljudi su platili 1.12 za 12. mj. Znaci trebalp bi mi da ja
    mogu staviti pocetak clanarine, zavrsetak i datum placanja"): the period
    an uplata whose dates staff typed set, its first day and its end (by the
    month the next payment it set; by termini the last day of what it
    bought). NULL where the app's own rule set the dates (db.next_cycle, a
    month of termini), as on every row before, a Stripe invoice's always:
    db.paid_spans replays a row by the rule that set it.

    `note` (10.12.2026, migration 5b2e8d4c7a19; the owner: "I would add a
    note on uplata feature", "Yes, the note for the staff is okay"): staff's
    own words on an uplata, one line, at most PAYMENT_NOTE_MAX characters
    (db.clean_note), NULL for none; typed in "Evidentiraj uplatu" or later
    on /clanarine (db.set_payment_note). Staff's alone: no page, email or
    notification of the member's prints it. Stripe's path writes none.
    `before` keeps the plan since 10.12.2026 with its periods' numbers of
    trainings (Membership.period_sessions) where it had some.
    """

    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    plan: Mapped[str] = mapped_column(String(20))
    method: Mapped[str] = mapped_column(String(12), server_default=text("'dvorana'"),
                                        default="dvorana")    # one of PAYMENT_METHODS
    amount_eur = mapped_column(Numeric(8, 2), nullable=True)
    paid_on: Mapped[SADate] = mapped_column(Date, index=True)
    slots: Mapped[int | None] = mapped_column(Integer, nullable=True)     # the termini bought; NULL: a month
    # Stripe delivers webhooks at-least-once; the invoice id's uniqueness is
    # what turns a redelivery into a no-op instead of a second month.
    stripe_invoice_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # an uplata undone (29.11.2026): when, and by which staff member
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    before: Mapped[str | None] = mapped_column(Text, nullable=True)
    # the period a typed uplata set (7.12.2026); NULL: the app's own rule's
    period_start: Mapped[SADate | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[SADate | None] = mapped_column(Date, nullable=True)
    # staff's note on the uplata (10.12.2026); NULL: none
    note: Mapped[str | None] = mapped_column(String(PAYMENT_NOTE_MAX), nullable=True)

    # two keys to users since voided_by: the member's is user_id
    user: Mapped[User | None] = relationship(foreign_keys=[user_id])

    @property
    def prior(self) -> dict | None:
        """`before` read: the membership as it was just before this uplata
        ({"existed": False} for a plan not held; a held one's dates parsed,
        "paid_on" and "next_payment"), None for an uplata
        that keeps none (a Stripe payment, a row from before 29.11.2026) or
        one whose text is no such object."""
        if not self.before:
            return None
        try:
            state = json.loads(self.before)
            if not isinstance(state, dict) or not isinstance(state.get("existed"), bool):
                return None
            if state["existed"]:
                state["paid_on"] = SADate.fromisoformat(state["paid_on"])
                if state["next_payment"] is not None:
                    state["next_payment"] = SADate.fromisoformat(state["next_payment"])
        except (ValueError, KeyError, TypeError):
            return None
        return state


class PlanExtension(Base):
    """One "Produlji" on /clanarine (30.11.2026, migration c4e8b1d7a290; the
    owner: "Amir and admins should be able to extend the training plan of
    any user at any given time for a certain amount of days … in cases of
    extraordinardy circumstances"; db.extend_membership): whose plan, by how
    many `days`, with how many `extra_sessions` added to its paket (0 but
    where staff chose some: the trainings paid for stay as they are), when
    and by whom. A row is never deleted or rewritten: "Poništi produljenje"
    marks it void (`voided_at`, `voided_by`, db.void_last_extension), as an
    uplata is.

    `payment_id` is the plan's newest live uplata at that moment (NULL for
    none), so an uplata and an extension of one plan have one order and the
    newest of the two is the one an undo takes back (db._extension_on_top):
    the two undos never cross. A number, no foreign key: it is compared,
    never followed. `before` is the membership's two fields as they were, a
    JSON object {"next_payment" (ISO date), "extended"}: what the undo puts
    back. Of a plan held by termini (30.11.2026) it lengthened one uplata's
    termini, and `before` is {"next_payment": null, "extended": null,
    "packs"}."""

    __tablename__ = "plan_extensions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan: Mapped[str] = mapped_column(String(20))
    days: Mapped[int] = mapped_column(SmallInteger)
    extra_sessions: Mapped[int] = mapped_column(SmallInteger, server_default=text("0"), default=0)
    payment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    before: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    @property
    def prior_next_payment(self) -> SADate | None:
        """The next payment the plan had before this extension; None for a
        plan held by termini."""
        nxt = json.loads(self.before)["next_payment"]
        return SADate.fromisoformat(nxt) if nxt else None


class PaymentDetails(Base):
    """The account the gym's services are paid to, and what they cost there
    (30.11.2026; one row, id 1): the recipient and its address, the IBAN
    (uplatnica.read_iban's, "" until staff enter it), the number members ask
    at, and the exact prices the payment window adds up, with each one's
    bazna cijena (`prices`, a JSON object by PRICE_KEYS: {"reformer":
    ["40.00", "40.00"]}; a key missing has no price, and its window shows
    the contact alone). Staff edit it on /clanarine/podaci (db.
    save_payment_details). The prices members read elsewhere (the landing's
    and /moja-clanarina's texts, "60–80 €") stay the owner's text slots:
    text cannot be added up. `updated_by` the staff member."""

    __tablename__ = "payment_details"
    __table_args__ = (CheckConstraint("id = 1", name="ck_payment_details_one"),)

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    recipient: Mapped[str] = mapped_column(String(70), server_default=text("''"), default="")
    street: Mapped[str] = mapped_column(String(70), server_default=text("''"), default="")
    place: Mapped[str] = mapped_column(String(70), server_default=text("''"), default="")
    iban: Mapped[str] = mapped_column(String(21), server_default=text("''"), default="")
    phone: Mapped[str] = mapped_column(String(40), server_default=text("''"), default="")
    prices: Mapped[str] = mapped_column(Text, server_default=text("'{}'"), default="{}")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    @property
    def price_table(self) -> dict[str, tuple[Decimal, Decimal]]:
        """`prices` read: each key's (price, bazna cijena). One that cannot
        be read is none: no price, no window's total."""
        try:
            data = json.loads(self.prices or "{}")
            return {k: (Decimal(v[0]), Decimal(v[1])) for k, v in data.items() if k in PRICE_KEYS}
        except (ValueError, TypeError, IndexError, AttributeError, ArithmeticError):
            return {}


class GymSettings(Base):
    """What the studio sets for the whole gym (1.12.2026; one row, id 1):
    `group_size`, how many a group termin takes, the one place that number
    is kept (GROUP_SIZE above). Staff change it in the raspored's edit mode
    (db.set_group_size; on /admin until 17.12.2026); `updated_by` the staff
    member."""

    __tablename__ = "gym_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_gym_settings_one"),
                      CheckConstraint(f"group_size BETWEEN {GROUP_MIN} AND {GROUP_MAX}", name="ck_gym_settings_group_size"))

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    group_size: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class PushSettings(Base):
    """The automatic notifications as staff set them (5.12.2026, the owner:
    "Can we have a section in the "poruke" tab where Amir can turn on/control
    the automated push notifications. He needs one going to users for which
    the subscription is running out and a second one on Sundays as a
    reminder to everyone to remember to book their training time slots").
    One row (id 1), made by the first save; until then
    db.PUSH_SETTINGS_DEFAULT holds. Each of the three that were always sent
    (reminders.py) on or off, the first its days before the dospijeće; the
    Sunday reminder (off until switched on) its hour, its words, and whether
    a member with a termin in the coming week is passed over.

    Since 5.12.2026 (migration e5a9c3d1b746; the owner of the reminder
    emails: "I feel like that will be too much spam") each reminder's email
    is switched here too (`*_email_on`), and a member with a device gets the
    notification in its place; bought termini that run out unused are a
    reminder of their own (`slots_*`, before 5.12.2026 the membership's),
    7 days before their last day by default (the owner: "the 3 days … seems
    quite short since there wont be enough time to even use them up"); the
    membership's days are its email's as well."""

    __tablename__ = "push_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_push_settings_one"),
        CheckConstraint("expiring_days BETWEEN 1 AND 7", name="ck_push_settings_days"),
        CheckConstraint("sunday_hour BETWEEN 8 AND 20", name="ck_push_settings_hour"),
        CheckConstraint("slots_days BETWEEN 3 AND 14", name="ck_push_settings_slots_days"),
        CheckConstraint("char_length(sunday_title) BETWEEN 1 AND 80 AND char_length(sunday_body) BETWEEN 1 AND 200",
                        name="ck_push_settings_words"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    expiring_on: Mapped[bool] = mapped_column(Boolean)
    expiring_days: Mapped[int] = mapped_column(SmallInteger)
    grace_on: Mapped[bool] = mapped_column(Boolean)
    termin_on: Mapped[bool] = mapped_column(Boolean)
    expiring_email_on: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    slots_on: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    slots_email_on: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    slots_days: Mapped[int] = mapped_column(SmallInteger, server_default=text("7"))
    termin_email_on: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    sunday_on: Mapped[bool] = mapped_column(Boolean)
    sunday_hour: Mapped[int] = mapped_column(SmallInteger)
    sunday_title: Mapped[str] = mapped_column(String(80))
    sunday_body: Mapped[str] = mapped_column(Text)
    sunday_skip_booked: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class ActingLog(Base):
    """The record of staff acting as a member (26.11.2026, "Gledaj kao
    člana"; the owner: "Only a record for me"): one row for each entry into
    a member's account (POST /kao/<id>) and for every request that is not a
    GET executed while a staff member acts as one (the exit and a logout
    too), read on /kao/zapisi by the owner alone; the member sees no mark.
    `actor_id` is the staff member, `member_id` the member, both SET NULL so
    a deleted account leaves the trail, with their names as they were
    (`actor_name`, `member_name`: the full name, else the email); `method`
    and `path` the request's (the path only, never its query), `status` the
    response's (NULL when none came: the app failed). Written by
    app._acting_guard, which never lets the write fail a request."""

    __tablename__ = "acting_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_name: Mapped[str] = mapped_column(String(320))
    member_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    member_name: Mapped[str] = mapped_column(String(320))
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(300))
    status: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)


class OnboardingResponse(Base):
    """A client's online-trening upitnik: raw answers + the computed routing.

    One row per user — refilling overwrites (the routing should reflect the
    CURRENT state, and the karton is not an archive of old self-assessments).
    `version` says which questionnaire the row answers (qmt.upitnik):
    2 since 26.10.2026, the gym owner's questions (UpitnikQuestion rows
    since the same day), answers as JSON {"q<the question's id>": the
    option's text, a multi's list of texts, a scale's int, yes / no's bool,
    a free text; until 27.10.2026 a role follow-up's "q<id>b", which
    migration 5c1e7a9d2b48 renamed to its new question's key}, kept as
    given whatever becomes of the questions, a score of 10 to one decimal
    (0.0 when no question scored), the goal always "cijelo" (the level
    alone routes) and the safety flags; 1 for a row from before, {key: the
    option's index} read against qmt.upitnik.QUESTIONS_V1, an integer
    score of 14, its goal its own.
    """

    __tablename__ = "onboarding_responses"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)
    answers: Mapped[str] = mapped_column(Text)             # JSON, by version (above)
    # "6,4 / 10" since version 2; a version-1 row's whole points stay as they were
    score: Mapped[float] = mapped_column(Numeric(4, 1, asdecimal=False))
    level: Mapped[str] = mapped_column(String(12))         # pocetna | srednja | napredna
    goal: Mapped[str] = mapped_column(String(12))          # cijelo | gornji | donji
    version: Mapped[int] = mapped_column(Integer, default=2, server_default="2")
    pain_level: Mapped[int | None] = mapped_column(Integer, nullable=True)        # the pain question's 1–10, if asked
    # the pain question at 7 or more: početna whatever the score, and the client sees the trainer first
    pain_high: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # the injuries question's yes (injuries, operations, conditions): the trainer looks at the profile
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # the consent to process health data, ticked under the questionnaire
    consented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user: Mapped[User] = relationship()


class TrainingLog(Base):
    """One karton entry: the client's post-training feedback.

    Created by the FEEDBACK flow, not free-form: once a booked termin ends,
    the karton prompts "Kako je bilo?" for exactly that session (the Strava
    pattern) — effort (RPE 1–10), feeling, optional comment. At most one
    feedback per (user, session). `session_id` NULL is a training outside a
    termin (23.11.2026, Amir: "da si on može sam upisati koji trening je
    radio"; POST /karton/trening, its date the member's), and the seeds'
    and legacy rows.

    `sets` (23.11.2026, migration f43e976906a1) is the exercises logged
    with it, a JSON array in the order logged, one entry per exercise:
    {"exercise_id": 12, "name": "Goblet čučanj" (the library's name when
    logged, a snapshot as a pass's), "sets": [{"reps": 10, "kg": 20.0}, …]
    (db.read_sets' shape, reps and kg only: a set with no weight is kg 0),
    "at": "<iso>"}; the same exercise may be in it twice. Read through
    set_items; the karton's estimated maxes and history read it
    (db._logged_sets).

    No new row is written since 26.11.2026 (build 3: the plain osvrt form
    and its exercise log, db.read_log, went; a termin's training is a
    GymTraining since): the rows already there stay, listed, their napor,
    osjećaj and comment (and a training outside a termin's date) edited
    in place (db.update_training_log), their exercises read only, deleted;
    "Nisam bio/la" still writes its absence row (db.mark_session_absent).
    """

    __tablename__ = "training_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[int | None] = mapped_column(
        ForeignKey("training_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    date: Mapped[SADate] = mapped_column(Date, index=True)
    effort: Mapped[int | None] = mapped_column(Integer, nullable=True)   # RPE 1–10
    feeling: Mapped[str | None] = mapped_column(String(10), nullable=True)  # FEELING_LABELS key
    note: Mapped[str] = mapped_column(Text)
    # "nisam bio/la" — the client's OWN absence, recorded instead of an osvrt.
    # Never TrainingSession.canceled: that termin belongs to seven other people.
    absent: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    sets: Mapped[str] = mapped_column(Text, server_default=text("'[]'"), default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("user_id", "session_id", name="uq_training_log_user_session"),)

    user: Mapped[User] = relationship()
    session: Mapped[TrainingSession | None] = relationship()

    @staticmethod
    def entries(raw: str | None) -> list[dict]:
        """A stored `sets` read: its entries in the order logged; an entry
        that is no object is left out, and text that is no array is none."""
        try:
            data = json.loads(raw or "[]")
        except ValueError:
            return []
        return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []

    @property
    def set_items(self) -> list[dict]:
        """The exercises logged, in the order logged (the entries above)."""
        return self.entries(self.sets)

    def lines(self) -> list[tuple[str, list[str]]]:
        """Each exercise logged, (its name, its sets as the history says
        them: ["10 × 20 kg", "10"]), in the order logged: the karton's
        "Serije", as an online pass's (WorkoutLog.lines)."""
        out = []
        for e in self.set_items:
            sets = e.get("sets") if isinstance(e.get("sets"), list) else []
            out.append((str(e.get("name", "")), [set_text(s) for s in sets if isinstance(s, dict)]))
        return out


class Weight(Base):
    """One entry of a member's "Tjelesna kompozicija" on his karton (the
    card was "Tjelesna masa" from 23.11.2026, Amir: "tjelesna masa"; the
    owner: "weight a dated history"; since 25.11.2026, Amir: "Tjelesna masa
    tu bi promijenio u tjelesna kompozicija gdje opet mogu dodati pdf ili
    sliku ili samo upisati ručno masu", migration 2b7e4c9a61d3): a day with
    a mass, a document, or both. `kg` is the mass on the day it was measured,
    typed by the member (POST /karton/masa: db.read_weight, 20–300 in steps
    of 0.1, "82,5" or "82.5"; db.read_day, not in the future, not before
    2020), NULL for none; `file` a stored document (a body-composition
    printout: a PDF as it came, or an image shrunk to app.DOC_PX, stored as
    sastav-<user id>-<YYYYMMDD>-<hex>.<ext>, served by the auth-gated /media
    to the member and staff only), NULL for none, and `file_name` what its
    link says (the upload's own name, cleaned, db.doc_name; "" with no
    file). One or the other at least (ck_weights_kg_or_file). One entry a day
    (uq_weights_user_day): a second save that day replaces what it gives and
    keeps what it does not (db.set_weight: a new document's old file goes).
    The newest entry with a mass is the karton's value and its head line's
    "Masa 82,5 kg (12.11.)"; the member deletes his own (the entry and its
    file), the trainer reads them on /karton/{id}."""

    __tablename__ = "weights"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    measured_on: Mapped[SADate] = mapped_column(Date)
    kg: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)
    file: Mapped[str | None] = mapped_column(String(120), nullable=True)
    file_name: Mapped[str] = mapped_column(String(120), server_default=text("''"), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # one entry a day; its index (user_id first) serves a member's history
    __table_args__ = (UniqueConstraint("user_id", "measured_on", name="uq_weights_user_day"),
                      CheckConstraint("kg IS NOT NULL OR file IS NOT NULL", name="ck_weights_kg_or_file"))

    @property
    def kg_text(self) -> str:
        """"82,5", "82" (kg_text: a comma for the decimal); "" with no mass."""
        return kg_text(self.kg)


class LimitationFile(Base):
    """A document under a member's "Ograničenja i bolovi" on his karton
    (25.11.2026, Amir: "U ograničenja i bolovi treba dodati mogućnost da se
    doda slika ili pdf"; migration 2b7e4c9a61d3): a doctor's finding, a scan,
    a photo of a printout. `file` is the stored file's name, a PDF as it came
    or an image shrunk to app.DOC_PX (nalaz-<user id>-<hex>.<ext>), served by
    the auth-gated /media to the member and staff only, never by /slika;
    `name` is what the list shows, the member's (80 characters, or the
    upload's own name, or "Dokument": db.doc_name). At most
    db.MAX_LIMITATION_FILES (10) a member, held under his row lock
    (db.add_limitation_file); the member deletes his own (the row, then the
    file), the trainer reads them on /karton/{id}. These are health
    documents: a name is never in a flash, a log line or a header."""

    __tablename__ = "limitation_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    file: Mapped[str] = mapped_column(String(120))
    name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def is_pdf(self) -> bool:
        """A PDF (its chip says "PDF"), else an image ("slika")."""
        return self.file.lower().endswith(".pdf")


class ProgressPhoto(Base):
    """A member's photo of a month, the karton's "Napredak — fotografije"
    (23.11.2026, Amir: "slika jednomjesečno koja će biti proizvoljna i po
    želji"; the owner: "the photo optional and shrunk like the landing's
    photos, visible to the member and Amir only"). `month` is the first of
    the month the photo is OF (the member picks it: this month or one of the
    eleven before it, db.photo_months), one a month (uq_progress_photos_user_month):
    a new one for that month replaces it and its file goes (db.set_photo).
    `image` is the stored file's name, napredak-<user id>-<YYYYMM>-<hex>.jpg
    (app._shrink_image: upright, 1600 px on its long side at most, a
    progressive JPEG with no EXIF), served by the auth-gated /media to the
    member and staff only (db.photo_owner), never by /slika."""

    __tablename__ = "progress_photos"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    month: Mapped[SADate] = mapped_column(Date)
    image: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # one photo a month; its index (user_id first) serves a member's row
    __table_args__ = (UniqueConstraint("user_id", "month", name="uq_progress_photos_user_month"),)


# A swap a client may make in the player (the spec's stage 3, "Zamijeni
# vježbu — Slične vježbe"; Amir ticks them on an exercise's form,
# 30.10.2026). Since 4.11.2026 a row is a direction (the owner: "Amir wants
# it so that he can choose A -> B but not B -> A for some pairs"):
# (exercise_id, alternative_id) means a client doing exercise_id may do
# alternative_id instead, usually a regression (one planned the jump may do
# the plain squat, not the other way); a mutual pair is two rows. An
# exercise's form sets its own rows only, those with its exercise_id
# (db.update_exercise); the rows pointing at it are the other exercises' to
# set. Read as Exercise.alternatives (its targets) and Exercise.stands_in_for
# (the exercises it may stand in for). No migration came with it: every row
# stays as Amir ticked it, on the page of its exercise_id (on prod the harder
# or more equipped exercise, pointing at what may replace it: what that tick
# meant), and only the reading narrowed. Until 4.11.2026 each row was also
# read the other way round (the easier exercise offered the harder one too);
# that reading went. Either exercise deleted takes its rows with it.
exercise_alternatives = Table(
    "exercise_alternatives", Base.metadata,
    Column("exercise_id", ForeignKey("exercises.id", ondelete="CASCADE"), primary_key=True),
    Column("alternative_id", ForeignKey("exercises.id", ondelete="CASCADE"), primary_key=True),
    CheckConstraint("exercise_id <> alternative_id", name="ck_exercise_alternatives_other"),
    Index("ix_exercise_alternatives_alternative_id", "alternative_id"),
)

# The Croatian alphabet's letters in their order (q, w, x and y in their
# Latin places): č and ć come after c, đ after d, š after s, ž after z.
_ALPHABET = "abcčćdđefghijklmnopqrsštuvwxyzž"


def alpha_key(text: str) -> tuple[int, ...]:
    """A sort key that puts names in the alphabet's order, whatever their
    case: "Čučanj" after every "C…" and before "D…". The databases sort by
    code point under the C locale (the dev and test ones), which puts every
    Č, Š and Ž after Z. A letter with another mark (é, ü) sorts as its base
    letter; a space, a digit or a sign before every letter."""
    import unicodedata

    key = []
    for ch in text.casefold():
        base = ch if ch in _ALPHABET else unicodedata.normalize("NFD", ch)[:1]
        key.append(1000 + _ALPHABET.index(base) if base and base in _ALPHABET else ord(ch))
    return tuple(key)


# The Croatian letters with a mark of their own, as a search folds them: č
# and ć to c, đ to d, š to s, ž to z (đ has no decomposition: NFKD leaves
# it whole, so the table names it). Lower case only: fold() casefolds first.
_FOLD = str.maketrans({"č": "c", "ć": "c", "đ": "d", "š": "s", "ž": "z"})


def fold(text: str) -> str:
    """A text as the exercise searches compare it (23.11.2026, the owner:
    "when I start searching for an exercise starting with 'add' it shows
    the adductor exercises"): casefolded, the four Croatian letters to
    their base (_FOLD), every other mark dropped (NFKD, the combining marks
    stripped), so "cuc" and "ČUČ" both find "Čučanj". One table for the
    exercise searches: db.exercises (the library's ?q=, through matches)
    folds with it, and base.html's qmtFold, the same table, folds for the
    pages' filters (the library's as it is typed, the day editor's "Dodaj
    vježbu", an exercise's swaps)."""
    import unicodedata

    text = (text or "").casefold().translate(_FOLD)
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def matches(q: str, *texts: str) -> bool:
    """Whether a search keeps a row (23.11.2026, the owner on the library:
    "I want this to be in real time i.e. when I search the dropdown
    changes"): every word of q (a run of non-whitespace) is in one of the
    texts, folded (fold), so "kod kuce" finds the tag "kod kuće" and
    "hinge bucica" keeps "Adductor hinge s bučicom - bučica", not "…
    s girjom - girja". A q with no word keeps every row. One rule for the
    library's ?q= (db.exercises, the route's hidden rows) and its script,
    as the day editor's "Dodaj vježbu" matches its rows (qmtFold)."""
    words = fold(q).split()
    if not words:
        return True
    hay = [fold(t) for t in texts]
    return all(any(w in h for h in hay) for w in words)


class Exercise(Base):
    """One exercise of the library (/treninzi/vjezbe, 30.10.2026; the owner:
    "We should have a database of exercises which he can choose from and add
    them to different training programmes that will be modular. Each exercise
    will have a video connected to it which will show the exercise and show
    what one rep means."). A programme's items point at these rows (since
    30.10.2026 its days' items, ProgramDayItem.exercise_id), so an exercise
    renamed or given a new clip is renamed and re-shown in every programme
    that holds it. Since 4.11.2026 (the owner: "allow Amir to delete
    exercises even if they are part of some training and that the
    programme/training stays but it will just be without that exercise") one
    deleted leaves every day that held it, the days staying (db.delete_exercise;
    the foreign key is CASCADE, migration 45c543c860f3). Migration
    4c2e8a6f1d39 made the items typed by hand until then into these rows.

    `name` is unique whatever its case: db.create_exercise / update_exercise
    compare the names casefolded under the table's lock (the rule, with the
    Croatian sentence), and uq_exercises_name, on lower(name), backs them
    wherever the database folds the letter (the C locale folds ASCII only).
    `instructions` is how it is done and `rep_note` what one rep is, "" for
    none. `video` is the stored clip's file name (storage.py), served only by
    the auth-gated /media, NULL for none. `tags` are free words as Amir types
    them, comma-separated, stored cleaned (db.clean_tags: "noge, bučice"), ""
    for none; the later routing by equipment is to read them.
    """

    __tablename__ = "exercises"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    instructions: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    rep_note: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    video: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tags: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # its rows of exercise_alternatives (exercise_id = this one: the exercises
    # a client may swap it for) and the rows that point at it (alternative_id
    # = this one: the exercises it may stand in for), read as `alternatives`
    # and `stands_in_for`, loaded by the query that needs them (db.exercise),
    # written only through the table (db.update_exercise)
    alternatives_to: Mapped[list["Exercise"]] = relationship(
        secondary=exercise_alternatives, viewonly=True,
        primaryjoin=lambda: Exercise.id == exercise_alternatives.c.exercise_id,
        secondaryjoin=lambda: Exercise.id == exercise_alternatives.c.alternative_id)
    alternatives_from: Mapped[list["Exercise"]] = relationship(
        secondary=exercise_alternatives, viewonly=True,
        primaryjoin=lambda: Exercise.id == exercise_alternatives.c.alternative_id,
        secondaryjoin=lambda: Exercise.id == exercise_alternatives.c.exercise_id)

    @property
    def alternatives(self) -> list["Exercise"]:
        """The exercises a client may swap this one for (its own rows,
        alternatives_to: since 4.11.2026 a swap has a direction), in the
        alphabet's order: the player's "Slične vježbe"."""
        return sorted(self.alternatives_to, key=lambda e: alpha_key(e.name))

    @property
    def stands_in_for(self) -> list["Exercise"]:
        """The exercises this one may stand in for (the rows that point at
        it, alternatives_from: a client planned one of them may do this one
        instead), in the alphabet's order: its page's "Zamjena je za: …"."""
        return sorted(self.alternatives_from, key=lambda e: alpha_key(e.name))

    @property
    def tag_items(self) -> list[str]:
        """The tags, one word or phrase each: the tags column read."""
        return [t for t in (x.strip() for x in (self.tags or "").split(",")) if t]


Index("uq_exercises_name", func.lower(Exercise.name), unique=True)


class Program(Base):
    """An online course variant: tagged with a razina and a type (`goal`,
    upitnik.GOALS: "Tip programa" on its forms), matched, not assigned.

    The online side is AUTOMATED — the upitnik routes a client into a razina,
    and he sees every programme of that razina, whatever its type (since
    23.11.2026, db.programs_for_level; until then its razina × cilj combo).
    Every programme is the trainer's own (30.10.2026: no default slots, no
    default exercises, nothing refilled; one with no day, or a day with no
    exercise, stays so until he changes it); no per-client hand-outs
    anywhere. Since 30.10.2026 a programme is a list of days (ProgramDay),
    each day its exercises in its sections (ProgramDayItem; SECTIONS, four
    since 23.11.2026: two main parts).

    `venue` (24.11.2026, migration 49a70497e58a; a VENUES key, the CHECK) is
    "online", which the matching above lists and opens to its razina's
    clients, or "dvorana", the trainer's own plan for the gym: no client
    lists it or opens it, its days, its player or its clips
    (db.programs_for_level, db.client_can_view); staff see and run it as
    any. Every programme made before it is online. Since 26.11.2026 only a
    dvoranski programme's days hold empty slots (ProgramDayItem.is_slot,
    Amir's templates): db.add_day_slot refuses an online one's, and
    db.update_program refuses to make one online while it holds any, so a
    client never meets a slot.
    """

    __tablename__ = "programs"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(160))
    level: Mapped[str | None] = mapped_column(String(12), nullable=True)   # upitnik.LEVELS key
    goal: Mapped[str | None] = mapped_column(String(12), nullable=True)    # upitnik.GOALS key
    venue: Mapped[str] = mapped_column(String(8), server_default=text("'online'"), default="online")  # VENUES key
    intro: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (CheckConstraint("venue IN ('online', 'dvorana')", name="ck_programs_venue"),)

    days: Mapped[list["ProgramDay"]] = relationship(
        back_populates="program", cascade="all, delete-orphan", order_by="ProgramDay.position"
    )


class ProgramDay(Base):
    """One day of a programme (30.10.2026, stage 2 of
    roadmap/2026-10-29-online-treninzi-spec.md; the owner: "Dan 1, … Dan N
    with suggested days in the week but the user can do them whenever he
    wants"). Since 2.11.2026 a day reads "Trening 1 … Trening N" (Amir's
    word, via the owner: "so that it is clear"); the model, the routes and
    the ids still say day. Until then a programme was a flat list of items,
    which migration 7c3bf996c983 made its first day.

    `position` is its number, 1-based and dense ("Trening 2": db.delete_day
    closes the gap), unique per programme; Amir's ↑ / ↓ swap two days'
    positions in one flush (db.move_day), which is why the constraint is
    deferred, as the announcements' is: a swap is checked when it commits,
    whole. `title` is optional ("Cijelo tijelo"), "" for none; `weekday` the
    day of the week it suggests, 0 = ponedjeljak … 6 = nedjelja (WEEKDAYS),
    NULL for none: a suggestion, never a gate. `intro` is Amir's words for
    the day (its line breaks kept), `intro_video` a stored clip's file name
    (storage.py, served only by the auth-gated /media, as an exercise's),
    NULL for none: "always watch the intro video first", the guide says.
    The spec's full training video is left out (a file over VIDEO_MAX_MB
    cannot pass Cloudflare).

    `circuits` (24.11.2026, kružni trening: ProgramDayCircuit) are the parts
    of the day done as a circuit, a row per such part; a part with none is a
    normal one. `parts` (26.11.2026: ProgramDayPart) are the parts of this
    day that carry a name of their own ("Krug 1" for Glavni dio A), a row
    per renamed part; part_label says a part's name either way. Both are
    loaded with the day wherever its items are (db.get_day, db.get_program,
    db.programs_for_level).

    Since 26.11.2026 a row of `items` may hold no exercise: a slot of a
    dvoranski programme's day (ProgramDayItem.is_slot). `items` and
    by_section keep every row in its place; exercise_items and
    exercises_by_section are the rows that hold an exercise, which is what
    the player walks, what "7 vježbi" counts and what kružni trening asks
    of a part (has_circuit); slot_count and slots_text say the rest."""

    __tablename__ = "program_days"

    id: Mapped[int] = mapped_column(primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(160), server_default=text("''"), default="")
    weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)
    intro: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    intro_video: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())

    # deferred: ↑ / ↓ swap two positions, checked when the swap commits
    __table_args__ = (UniqueConstraint("program_id", "position", name="uq_program_days_position",
                                       deferrable=True, initially="DEFERRED"),)

    program: Mapped[Program] = relationship(back_populates="days")
    items: Mapped[list["ProgramDayItem"]] = relationship(
        back_populates="day", cascade="all, delete-orphan", order_by="ProgramDayItem.position"
    )
    # the parts done as a circuit; the database's CASCADE deletes them with the day
    circuits: Mapped[list["ProgramDayCircuit"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    # the parts with a name of their own (26.11.2026); the CASCADE deletes them with the day
    parts: Mapped[list["ProgramDayPart"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)

    @property
    def label(self) -> str:
        """"Trening 1", or "Trening 1 · Cijelo tijelo" with a title."""
        return f"Trening {self.position}" + (f" · {self.title}" if self.title else "")

    def circuit(self, section: str) -> "ProgramDayCircuit | None":
        """The part `section` as a circuit (its rounds, its rest between
        rounds), None for a normal part."""
        return next((c for c in self.circuits if c.section == section), None)

    def part_title(self, section: str) -> str:
        """The name of its own this day gives the part `section` ("Krug
        1"), "" for none (the editor's "Preimenuj" field)."""
        return next((p.title for p in self.parts if p.section == section), "")

    def part_label(self, section: str) -> str:
        """The part `section` as this day names it (26.11.2026): its own
        name when it has one ("Krug 1"), else its default (SECTIONS: "Glavni
        dio A"). Every place that names a part of a day prints it."""
        return self.part_title(section) or SECTIONS.get(section, "")

    @property
    def has_circuit(self) -> bool:
        """Whether a part of the day that holds an exercise is a circuit:
        the day's "kružni trening" (the programme's day card, the day's
        lead). A circuit on a part with no exercise does not count: nothing
        of it is done; nor does one on a part of slots alone (26.11.2026)."""
        held = {it.section for it in self.items if not it.is_slot}
        return any(c.section in held for c in self.circuits)

    @property
    def by_section(self) -> dict[str, list["ProgramDayItem"]]:
        """The items per section, in SECTIONS' order, each section's in
        position order: the day's display order, every row (a slot too). A
        section with none holds an empty list."""
        out: dict[str, list[ProgramDayItem]] = {key: [] for key in SECTIONS}
        for it in self.items:                          # in position order
            if it.section in out:
                out[it.section].append(it)
        return out

    @property
    def exercises_by_section(self) -> dict[str, list["ProgramDayItem"]]:
        """by_section with the rows that hold an exercise only: the slots
        (26.11.2026) left out. The player's list."""
        return {key: [it for it in rows if not it.is_slot] for key, rows in self.by_section.items()}

    @property
    def exercise_items(self) -> list["ProgramDayItem"]:
        """The rows that hold an exercise, in the day's display order: what
        the player walks (app._steps) and "7 vježbi" counts."""
        return [it for rows in self.exercises_by_section.values() for it in rows]

    @property
    def slot_count(self) -> int:
        """How many of its rows are slots (26.11.2026)."""
        return sum(1 for it in self.items if it.is_slot)

    @property
    def slots_text(self) -> str:
        """Its slots counted, "1 prazno mjesto", "3 prazna mjesta", "5
        praznih mjesta" (models.plural's forms), "" for none: said after
        the count of its exercises ("0 vježbi · 3 prazna mjesta")."""
        n = self.slot_count
        return f"{n} {plural(n, 'prazno mjesto', 'prazna mjesta', 'praznih mjesta')}" if n else ""


class ProgramDayItem(Base):
    """One exercise of a day, in its place (30.10.2026; the owner: per
    exercise "sets × reps, or seconds, rest between sets, a note. That is it
    for now"): a library row (Exercise: the name, the instructions, what one
    rep is, the clip) and what the day asks of it.

    `section` is one of SECTIONS (zagrijavanje, trening, trening_b,
    istezanje; the owner: "warm up and main", Shape's third allowed and may
    stay empty; `trening` read "Glavni dio" from 2.11.2026, and since
    23.11.2026 it is "Glavni dio A" beside `trening_b`, "Glavni dio B").
    `position` is unique across the day, and the day reads its items section
    by section in SECTIONS' order, each section in position order (the
    display order, ProgramDay.by_section); a gap a deleted item left does
    not matter, and an item moved to another section goes last in it
    (db.update_day_item). The constraint is deferred so ↑ / ↓ swap two in
    one commit. `sets`, `reps` and `seconds` (either or both since
    24.11.2026, the owner: "5 reps of 30 seconds of plank"; one of the two
    until migration 30815c99e7d2 dropped the CHECK that said so),
    `rest_seconds` (the rest between sets) and `rest_after_seconds` (the
    rest after the exercise, before the next one; 30.10.2026, the player's
    rest timers) are NULL when not set, `note` "" for none ("8 kg", "po
    nozi"). Migration 7c3bf996c983 parsed each old item's note, its razina's
    dose ("3 × 8 · 8 kg"), into these. `kg` (25.11.2026, migration
    d0ed87d5c98f; the owner, for Amir's circuits: "the number of reps, the
    weight if applicable etc.") is the weight the day asks, 0.5–500 in steps
    of 0.5 (db.ITEM_LIMITS), NULL for none: the dose says it ("3 × 10 · 20
    kg"), and the player's KG field starts from it when the client has no
    weight of his own for the exercise.

    The exercise's foreign key is CASCADE since 4.11.2026 (RESTRICT until
    migration 45c543c860f3): an exercise deleted from the library takes its
    items out of every day that holds them, the days staying, one left with
    none too (db.delete_exercise). A pass keeps what it saved of it
    (WorkoutLog.done: the name, the sets).

    Since 26.11.2026 (migration a7d3c5e9f214; the owner, for the gym
    trainings: templates "with no particular exercises, only slots to put
    them in") `exercise_id` may be NULL: the row is a SLOT (is_slot), a
    place in a dvoranski programme's day with no exercise yet, filled from
    the library later (db.fill_slot; build 3: in a member's own copy).
    `hint` (String(80), "" for none: "čučanj") says what goes there, and
    narrows the library's list when the slot is filled; it stays once the
    slot is an ordinary row, unshown. A slot keeps the numbers and the note
    as any row. It is no exercise anywhere else: no step of the player, no
    mark, not counted (ProgramDay.exercise_items), not in db.day_item_ids.
    `section` is one of SECTIONS' five since the same day (trening_c,
    "Glavni dio C", the CHECK widened)."""

    __tablename__ = "program_day_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    day_id: Mapped[int] = mapped_column(ForeignKey("program_days.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    section: Mapped[str] = mapped_column(String(12), server_default=text("'trening'"), default="trening")
    # NULL: a slot (26.11.2026, migration a7d3c5e9f214)
    exercise_id: Mapped[int | None] = mapped_column(ForeignKey("exercises.id", ondelete="CASCADE"), index=True,
                                                    nullable=True)
    # what goes into a slot, "" for none (26.11.2026)
    hint: Mapped[str] = mapped_column(String(80), server_default=text("''"), default="")
    sets: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rest_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # the rest before the next exercise (migration 4f9d6f7103ad)
    rest_after_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    # the planned weight in kg (migration d0ed87d5c98f)
    kg: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)

    __table_args__ = (
        # deferred: ↑ / ↓ swap two positions, checked when the swap commits
        UniqueConstraint("day_id", "position", name="uq_program_day_items_position",
                         deferrable=True, initially="DEFERRED"),
        CheckConstraint("section IN ('zagrijavanje', 'trening', 'trening_b', 'trening_c', 'istezanje')",
                        name="ck_program_day_items_section"),
    )

    day: Mapped[ProgramDay] = relationship(back_populates="items")
    # every page that shows an item shows its exercise: loaded with it, an
    # outer join since 26.11.2026 (a slot has none: an inner join would drop
    # it from its day)
    exercise: Mapped[Exercise | None] = relationship(lazy="joined")

    @property
    def is_slot(self) -> bool:
        """A row with no exercise yet (26.11.2026): a slot of a dvoranski
        programme's day (a row made with its exercise and not yet flushed
        is none)."""
        return self.exercise_id is None and self.exercise is None

    @property
    def dose(self) -> str:
        """What the day asks, in the list's words: "3 × 10" (sets and
        reps), "3 × 30 s" (sets and seconds), "3 × 5 × 30 s" (sets, reps
        and seconds: 3 sets of 5 reps of 30 s, since 24.11.2026), "5 × 30 s"
        (reps and seconds), "10 ponavljanja" (reps alone), "30 s" (seconds
        alone), "3 serije" (sets alone), "" (none); since 25.11.2026 the
        planned weight after a middle dot, "3 × 10 · 20 kg" ("20 kg" with
        nothing else)."""
        sets, reps, seconds = self.sets, self.reps, self.seconds
        if sets is None:
            return self.round_dose                       # reps and / or seconds alone, the weight after them
        if reps is not None and seconds is not None:
            words = f"{sets} × {reps} × {seconds} s"
        elif reps is not None:
            words = f"{sets} × {reps}"
        elif seconds is not None:
            words = f"{sets} × {seconds} s"
        else:
            words = f"{sets} {plural(sets, 'serija', 'serije', 'serija')}"
        return self._with_kg(words)

    @property
    def round_dose(self) -> str:
        """The dose without its sets, what one round of a circuit asks
        (24.11.2026, kružni trening: an exercise is done once per round, its
        sets do not apply): "10 ponavljanja", "30 s", "5 × 30 s" (reps and
        seconds), "" for none; since 25.11.2026 the planned weight after a
        middle dot, "10 ponavljanja · 20 kg"."""
        reps, seconds = self.reps, self.seconds
        if reps is not None and seconds is not None:
            words = f"{reps} × {seconds} s"
        elif reps is not None:
            words = f"{reps} {plural(reps, 'ponavljanje', 'ponavljanja', 'ponavljanja')}"
        else:
            words = "" if seconds is None else f"{seconds} s"
        return self._with_kg(words)

    def _with_kg(self, words: str) -> str:
        """A dose's words and the planned weight after them, " · " between
        ("10 ponavljanja · 2,5 kg"), the weight alone with no words."""
        weight = f"{kg_text(self.kg)} kg" if self.kg else ""
        return " · ".join(w for w in (words, weight) if w)

    @property
    def rest_text(self) -> str:
        """The rest between sets, "60 s" (always seconds), "" when not set."""
        return "" if self.rest_seconds is None else f"{self.rest_seconds} s"

    @property
    def rest_after_text(self) -> str:
        """The rest after the exercise, before the next one, "90 s" (always
        seconds), "" when not set."""
        return "" if self.rest_after_seconds is None else f"{self.rest_after_seconds} s"


class ProgramDayCircuit(Base):
    """A part of a day done as a circuit (24.11.2026, kružni trening; the
    owner: "Amir wants a new type of training called 'kružni trening' where
    he has sections of multiple exercises with no pause or a very short
    pause between them and then a longer pause between these multiple
    sets"; migration fc1840b0a981). A row means: that part (`section`, a
    SECTIONS key, which db.py checks) of that day is a circuit. Its
    exercises are done back to back, each once per round, `rounds` rounds
    (2–20, a CHECK), and `rest_seconds` (0–3600, a CHECK; NULL for none) is
    the rest after a round. Since 25.11.2026 (the owner's note to Amir:
    "Pauza ide na kraju kruga a između vježbi nikakva pauza") there is no
    pause between two exercises: in such a part an item's `sets`, its
    `rest_seconds` (between sets) and its `rest_after_seconds` (after it)
    do not apply; they stay stored and apply again once the circuit is
    switched off (until then the item's rest after it was the short pause
    between two exercises). One row per part (the primary key); a day
    deleted takes its circuits (CASCADE). Written by db.set_circuit /
    db.clear_circuit only; the player shows such a part one round per
    screen (app._steps) and saves a round at a time
    (db.save_circuit_round)."""

    __tablename__ = "program_day_circuits"

    day_id: Mapped[int] = mapped_column(ForeignKey("program_days.id", ondelete="CASCADE"), primary_key=True,
                                        autoincrement=False)
    section: Mapped[str] = mapped_column(String(12), primary_key=True)
    rounds: Mapped[int] = mapped_column(Integer)
    rest_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        CheckConstraint("rounds BETWEEN 2 AND 20", name="ck_program_day_circuits_rounds"),
        CheckConstraint("rest_seconds BETWEEN 0 AND 3600", name="ck_program_day_circuits_rest_seconds"),
    )

    @property
    def rounds_text(self) -> str:
        """"3 kruga", "2 kruga", "5 krugova"."""
        return f"{self.rounds} {plural(self.rounds, 'krug', 'kruga', 'krugova')}"

    @property
    def rest_text(self) -> str:
        """The rest between rounds, "120 s" (always seconds; "0 s" for a 0),
        "" when not set."""
        return "" if self.rest_seconds is None else f"{self.rest_seconds} s"

    @property
    def line(self) -> str:
        """The part in words, the editor's and the day page's: "Kružno · 3
        kruga · odmor između krugova 120 s", the rest only when set."""
        return f"Kružno · {self.rounds_text}" + (f" · odmor između krugova {self.rest_text}" if self.rest_text else "")


class ProgramDayPart(Base):
    """A part of a day with a name of its own (26.11.2026; the owner: "Lets
    have Glavni dio A, B and C but lets also allow Amir to rename them.";
    migration a7d3c5e9f214). A row means: that part (`section`, a SECTIONS
    key, which db.py checks) of that day is called `title` ("Krug 1",
    "Snaga": one line, 60 characters at most) on every page that names it
    (ProgramDay.part_label); a part with none keeps its default name. The
    name is the day's own: another day of the same programme keeps the
    defaults. One row per part (the primary key); a day deleted takes its
    rows (CASCADE). A pass keeps the part's key, not its name: a renamed or
    deleted day never rewrites it. Written by db.set_part_name only (an
    empty name deletes the row)."""

    __tablename__ = "program_day_parts"

    day_id: Mapped[int] = mapped_column(ForeignKey("program_days.id", ondelete="CASCADE"), primary_key=True,
                                        autoincrement=False)
    section: Mapped[str] = mapped_column(String(12), primary_key=True)
    title: Mapped[str] = mapped_column(String(60))


def kg_text(kg: float | int | None) -> str:
    """A weight as the app prints it, a comma for the half: "20", "2,5";
    "" for none (0: no weight)."""
    return f"{float(kg):g}".replace(".", ",") if kg else ""


def set_text(s: dict) -> str:
    """One logged set as the history prints it: "10 × 20 kg", "10" with no
    weight (its kg 0), "30 s" for a timed exercise's, "5 × 30 s" for one
    that asks reps and seconds (24.11.2026: 5 reps of 30 s). A circuit's
    set carries its round (24.11.2026, "round": 2), which it ignores."""
    if "seconds" in s:
        seconds = f"{s.get('seconds') or 0} s"
        return f"{s.get('reps') or 0} × {seconds}" if "reps" in s else seconds
    reps, kg = s.get("reps") or 0, kg_text(s.get("kg"))
    return f"{reps} × {kg} kg" if kg else f"{reps}"


class WorkoutLog(Base):
    """One pass of a client through a day of an online programme (30.10.2026,
    stage 3 of roadmap/2026-10-29-online-treninzi-spec.md; the owner: the
    tick is stored "so that we have a record of a user's history. He can
    repeat the training if he wants"). "Kreni" on a day opens one
    (db.start_pass), the player walks the day exercise by exercise and each
    "Spremi" writes that exercise's set log into it, and the osvrt at the end
    (the same three fields as after a termin: napor, osjećaj, komentar)
    finishes it (db.finish_pass). A day can be done again and again: every
    pass is a row. At most one pass per client and day is in progress
    (`finished_at` NULL: the partial unique index uq_workout_logs_open); one
    left open is continued ("Nastavi") or dropped ("Odbaci"). Since
    31.10.2026 (the owner: no hanging training) one with no activity for
    PASS_STALE_HOURS (stale: its start or its last save that long ago) can
    no longer be continued, only finished or dropped.

    `program_title` and `day_label` are snapshots taken at the start, as the
    exercises' names in `done` are at each save, so a programme or a day
    renamed or deleted later never garbles the history (the foreign keys are
    SET NULL; the upitnik's rule: a client's record is never pruned). The
    one rewrite: when the days became "Trening N" (2.11.2026), migration
    b61e8d5bf1db gave the labels already stored the new word.
    `elapsed_seconds` is set at the finish from the server's clock (finished
    − started, whole seconds; a stale pass's last activity − started:
    active_seconds), never from what a page posts.

    `done` is a JSON object, one entry per exercise saved in this pass, keyed
    by the day's item id: {"<item id>": {"exercise_id": 12, "name": "Goblet
    čučanj", "section": "trening", "sets": [{"reps": 10, "kg": 20.0}, …] (a
    timed exercise's [{"seconds": 30}, …], one that asks reps and seconds
    [{"reps": 5, "seconds": 30}, …] since 24.11.2026: db.set_fields),
    "at": "<iso>"}}; a re-save
    replaces the entry. An exercise of a circuit part (24.11.2026, kružni
    trening: ProgramDayCircuit) is saved a round at a time (since 25.11.2026
    every exercise of the round in one write, db.save_circuit_round): its
    entry holds one set per round saved, each carrying its round
    ({"reps": 10, "kg": 20.0, "round": 2}), sorted by round; a round
    re-saved replaces that round's set alone. Since 25.11.2026 an entry may
    carry the client's rating of the exercise, "effort": 7 (1–10, the
    player's "Koliko je bilo teško?"; a circuit's the round's, the last
    rated round's standing), which sets its load the next time
    (db.next_load); none: no key. The exercise is the one
    done, the swapped one when the client swapped it. `swaps` is a JSON object {"<item id>": <exercise
    id>}, the similar exercise swapped in for this pass (absent: the plan's).
    Both are written by db.py only (json), read through done_items and
    swap_items. `effort` (1–10), `feeling` (a FEELING_LABELS key) and `note`
    are the osvrt (the whole training's napor, beside each entry's own)."""

    __tablename__ = "workout_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    program_id: Mapped[int | None] = mapped_column(ForeignKey("programs.id", ondelete="SET NULL"), nullable=True)
    day_id: Mapped[int | None] = mapped_column(ForeignKey("program_days.id", ondelete="SET NULL"), nullable=True,
                                               index=True)
    program_title: Mapped[str] = mapped_column(String(160))
    day_label: Mapped[str] = mapped_column(String(200))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    elapsed_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    done: Mapped[str] = mapped_column(Text, server_default=text("'{}'"), default="{}")
    swaps: Mapped[str] = mapped_column(Text, server_default=text("'{}'"), default="{}")
    effort: Mapped[int | None] = mapped_column(Integer, nullable=True)       # RPE 1–10
    feeling: Mapped[str | None] = mapped_column(String(10), nullable=True)  # FEELING_LABELS key
    note: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")

    __table_args__ = (
        # one pass in progress per client and day
        Index("uq_workout_logs_open", "user_id", "day_id", unique=True,
              postgresql_where=sql_text("finished_at IS NULL")),
        Index("ix_workout_logs_user_id_started_at", "user_id", "started_at"),
    )

    @staticmethod
    def _object(raw: str | None) -> dict:
        try:
            data = json.loads(raw or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    @property
    def in_progress(self) -> bool:
        return self.finished_at is None

    @property
    def done_items(self) -> dict[int, dict]:
        """The exercises saved in this pass: item id -> its entry (above);
        an entry that cannot be read is left out."""
        return {int(k): v for k, v in self._object(self.done).items()
                if k.isascii() and k.isdigit() and isinstance(v, dict)}

    @property
    def done_count(self) -> int:
        return len(self.done_items)

    def done_in(self, item_ids) -> int:
        """How many of these items (a day's, as it is now) the pass saved:
        the "6 od 8 vježbi" of the history and the karton. An entry whose
        item has left the day since (its exercise deleted from the library,
        4.11.2026) stays in the pass and in its "Serije" (lines), and is not
        counted against the day."""
        ids = set(item_ids)
        return sum(1 for item_id in self.done_items if item_id in ids)

    @property
    def done_text(self) -> str:
        """Every exercise the pass saved, as a day gone, or holding no
        exercise now, counts it (4.11.2026, one rule wherever a pass is
        counted: the karton, Povijest, the finish screen, the stale
        sentence): "2 vježbe", "1 vježba", "6 vježbi"."""
        n = self.done_count
        return f"{n} {plural(n, 'vježba', 'vježbe', 'vježbi')}"

    @property
    def swap_items(self) -> dict[int, int]:
        """The swaps of this pass: item id -> the similar exercise's id."""
        return {int(k): v for k, v in self._object(self.swaps).items()
                if k.isascii() and k.isdigit() and isinstance(v, int)}

    @property
    def elapsed_text(self) -> str:
        """How long the pass took, "38 min", "1 h 05 min" (to the nearest
        minute, one at least); "" before it is finished."""
        return duration_text(self.elapsed_seconds)

    @property
    def date(self) -> SADate:
        """The day it was started on, in Zagreb."""
        from .config import TZ
        return self.started_at.astimezone(TZ).date()

    @property
    def last_activity(self) -> datetime:
        """When the pass last moved: its start, or the newest exercise it
        saved when that is later (an entry's "at", read as db._newest_entries
        reads it: ISO, a naive one Zagreb's; one that cannot be read is skipped)."""
        from .config import TZ
        last = self.started_at
        for entry in self.done_items.values():
            try:
                at = datetime.fromisoformat(str(entry.get("at")))
            except ValueError:
                continue
            if at.tzinfo is None:
                at = at.replace(tzinfo=TZ)
            if at > last:
                last = at
        return last

    def stale(self, now: datetime | None = None) -> bool:
        """A pass in progress with no activity for PASS_STALE_HOURS (31.10.2026,
        the owner: "It shouldn't be possible to continue the training and have
        a hanging training of 9 hours"): it can no longer be continued, only
        finished with its osvrt or dropped. A finished pass is never stale."""
        from .config import PASS_STALE_HOURS, TZ
        if not self.in_progress:
            return False
        now = now or datetime.now(TZ)
        return now - self.last_activity >= timedelta(hours=PASS_STALE_HOURS)

    def active_seconds(self, now: datetime | None = None) -> int:
        """The pass's length so far, whole seconds, 0 at least: from its start
        to now, or, once stale, to its last activity (a pass left open
        overnight is as long as it was worked, not as long as it hung)."""
        from .config import TZ
        now = now or datetime.now(TZ)
        end = self.last_activity if self.stale(now) else now
        return max(0, int((end - self.started_at).total_seconds()))

    def lines(self, order=()) -> list[tuple[str, list[str]]]:
        """Each exercise saved, (its name, its sets as the history says them:
        ["10 × 20 kg", "10 × 20 kg"]), the history's "Serije": in `order`
        (item ids, the day's display order) first, the rest in the order
        they were saved. Since 25.11.2026 an exercise the client rated ends
        with it: [..., "težina 8/10"] (effort_of)."""
        rank = {item_id: n for n, item_id in enumerate(order)}
        entries = sorted(self.done_items.items(),
                         key=lambda kv: (rank.get(kv[0], len(rank)), str(kv[1].get("at", ""))))
        out = []
        for _, e in entries:
            words = [set_text(s) for s in e.get("sets", []) if isinstance(s, dict)]
            if effort_of(e) is not None:
                words.append(f"težina {effort_of(e)}/10")
            out.append((str(e.get("name", "")), words))
        return out


def effort_of(entry) -> int | None:
    """A pass's entry's rating (25.11.2026, "effort": the client's 1–10 for
    the exercise, WorkoutLog.done), None for none or one that is not 1–10."""
    effort = entry.get("effort") if isinstance(entry, dict) else None
    return effort if type(effort) is int and 1 <= effort <= 10 else None


def duration_text(seconds: int | None) -> str:
    """A duration as the player and the history say it: "38 min", "1 h 05
    min", to the nearest minute and one at least; "" for none."""
    if seconds is None:
        return ""
    minutes = max(1, (int(seconds) + 30) // 60)
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d} min"


class GymTraining(Base):
    """A member's training in the gym (26.11.2026, build 3 of
    roadmap/2026-11-26-gym-training-plan.md; the owner: "automatically add
    the training with its title already after a user booked it and he can
    already edit it 4 hours before the training up until the next day. Amir
    can also edit it later." … "The training should have a date and time
    written on it so that there is no confusion which training they edit.").
    Since 27.11.2026 (build 1 of roadmap/2026-11-27-dvoranski-treninzi-plan.md;
    the owner: "A gym training consists of 'Stanica' and 'Kružni set' where the
    'Kružni set' consists of 4 of 'Krug' at default which can be changed";
    migration 9b4e2d7f1c58) it is a row of BLOCKS (GymTrainingBlock), each a
    Stanica (one exercise, its sets ticked one by one) or a Kružni set (its
    rows, done a Krug at a time), on one page in the online player's layout
    (karton_trening.html, at /dvoranski/trening/<id>). Not the online days and
    passes: a record of its own; the walk's Kreni / Nastavi and the load next
    time are online's alone.

    A termin's training (`session_id`) exists for every live booking of it,
    its row made the first time it is opened (db.gym_training_for: INSERT …
    ON CONFLICT DO NOTHING on uq_gym_trainings_user_session, a partial
    unique index, so two opens at once make one), its `title` and
    `starts_at` the termin's then (snapshots: a record), `held_on` its
    Zagreb date. A training outside a termin (POST /dvoranski/trening, the
    tab's form, since 27.11.2026; POST /karton/trening until then) has no
    session and title '', `held_on` the date picked; no start, but since
    28.11.2026 one staff acting as the member plan with a time of day: its
    `starts_at` that day and time in Zagreb. A cancelled booking takes its
    training with it (db.cancel_booking): the row goes when nothing was done
    in it, one that holds a record is let go of its termin (session_id
    NULL), its title and date as they were, and reads on as a training
    outside a termin. The two with no session are told apart by the title
    alone (`outside`): one made outside a termin has none, one let go of its
    termin keeps the termin's. `plan` (since 28.11.2026, migration
    a3f6c1e8d47b): the member's gym plan a training staff made outside a
    termin counts against, a SESSION_KINDS key (ck_gym_trainings_plan), set
    when staff make it and never by a member; NULL for every other (a
    termin's training counts by its booking, one let go of its termin not at
    all): db._cycle_used counts it in the cycle that holds its day.
    `effort` (1–10), `feeling` (a
    FEELING_LABELS key) and `note` are the osvrt, `finished_at` its first
    save. Written by db.py only, the row locked FOR UPDATE, each write asking
    db.gym_can_write (the member's window; staff acting as him at any
    time).

    `blocks` are its blocks in their order, each with its items (rows of
    GymTrainingItem, which keep `training_id` too: the history, the maxes and
    /media read them by it), loaded with the training wherever it is
    (db._gym_query). A block that holds no exercise is in no record (the
    diary's lines, the count, the read-only page, the history); it is never
    deleted for that: on the page it stays, to be filled."""

    __tablename__ = "gym_trainings"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[int | None] = mapped_column(ForeignKey("training_sessions.id", ondelete="SET NULL"),
                                                   nullable=True)
    title: Mapped[str] = mapped_column(String(160), server_default=text("''"), default="")
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    held_on: Mapped[SADate] = mapped_column(Date)
    effort: Mapped[int | None] = mapped_column(Integer, nullable=True)       # RPE 1–10
    feeling: Mapped[str | None] = mapped_column(String(10), nullable=True)  # FEELING_LABELS key
    note: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # the gym plan a training staff made outside a termin counts against (28.11.2026; NULL: none)
    plan: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())

    __table_args__ = (
        # a member's one training of a termin; a training outside one (NULL) as many as he likes
        Index("uq_gym_trainings_user_session", "user_id", "session_id", unique=True,
              postgresql_where=sql_text("session_id IS NOT NULL")),
        CheckConstraint("plan IN (" + ", ".join(f"'{k}'" for k in SESSION_KINDS) + ")", name="ck_gym_trainings_plan"),
    )

    # its blocks in their order; the CASCADE deletes them (and their items) with it
    blocks: Mapped[list["GymTrainingBlock"]] = relationship(
        back_populates="training", cascade="all, delete-orphan", passive_deletes=True,
        order_by="GymTrainingBlock.position")

    @property
    def outside(self) -> bool:
        """Made outside a termin: no session and no title. Since 28.11.2026
        the title alone tells it apart from one let go of its termin (a
        cancelled booking that held a record: no termin's now, session_id
        NULL, but the termin's title and start kept), for one made outside a
        termin may carry a start too (staff acting as the member plan it at a
        time of day)."""
        return self.session_id is None and not self.title

    @property
    def items(self) -> list["GymTrainingItem"]:
        """Every block's items, block by block, each block's in its place:
        the page's order."""
        return [it for b in self.blocks for it in b.items]

    @property
    def exercise_items(self) -> list["GymTrainingItem"]:
        """The items that hold an exercise (one gone from the library too,
        under its name), in the page's order; an empty one is none."""
        return [it for it in self.items if not it.is_slot]

    @property
    def record_blocks(self) -> list["GymTrainingBlock"]:
        """The blocks that hold an exercise, in their order: the record (the
        diary, the read-only page). An empty block is in none."""
        return [b for b in self.blocks if b.holds_exercise]

    def station_number(self, block: "GymTrainingBlock") -> int:
        """A Stanica's number among the training's stations ("Stanica 2 od
        6"), 1-based; 0 for a block that is none of them."""
        stations = [b.id for b in self.blocks if not b.circuit]
        return stations.index(block.id) + 1 if block.id in stations else 0

    @property
    def stations_count(self) -> int:
        return sum(1 for b in self.blocks if not b.circuit)

    @property
    def count_text(self) -> str:
        """"5 vježbi", "1 vježba" (its exercises, plural's forms)."""
        n = len(self.exercise_items)
        return f"{n} {plural(n, 'vježba', 'vježbe', 'vježbi')}"

    @property
    def holds_anything(self) -> bool:
        """An exercise in it, or its osvrt: what the diary lists as a
        training. Blocks alone hold nothing (a template applied and left)."""
        return bool(self.exercise_items) or self.finished_at is not None

    @property
    def has_record(self) -> bool:
        """Something was done in it: a set saved, or its osvrt. A cancelled
        booking keeps such a training (let go of its termin) and takes one
        with none along."""
        return self.finished_at is not None or self.effort is not None or self.ticked

    @property
    def ticked(self) -> bool:
        """A set saved in it, any block's: a template may replace its blocks
        only before (db.apply_gym_template)."""
        return any(it.done_sets for it in self.items)

    @property
    def first_tick(self) -> datetime | None:
        """When its first set was saved (the page's clock runs from it): the
        earliest `done_at` of an item that holds a set (an item's is its
        first save's, kept while a set stays saved), None before any."""
        ticks = [it.done_at for it in self.items if it.done_at is not None and it.done_sets]
        return min(ticks) if ticks else None

    @property
    def osvrt_text(self) -> str:
        """The saved osvrt's facts on one line: "napor 7/10 · Dobro" (no
        osjećaj: the napor alone); "" before it is saved."""
        if self.effort is None:
            return ""
        return " · ".join(w for w in (f"napor {self.effort}/10", FEELING_LABELS.get(self.feeling or "", "")) if w)

    def lines(self) -> list["GymLine"]:
        """The record as the diary's "Serije" says it, block by block (a
        block with no exercise none): a Stanica one line, its exercise, what
        was given and what was done, its rating; a Kružni set a line of its
        own ("Kružni set · 4 kruga", its rating) and then its exercises, each
        what one round asks and what each round did (GymTrainingBlock.lines)."""
        return [ln for b in self.blocks for ln in b.lines()]


class GymLine(NamedTuple):
    """A line of a gym training's record (GymTraining.lines): `kind` "" for
    an exercise of a Stanica ((its name, "zadano 3 × 10 · 20 kg —
    odrađeno", ["10 × 20 kg", …, "težina 8/10"])), "set" for a Kružni set's
    own line (("Kružni set · 4 kruga", "", ["težina 7/10"])), "in" for an
    exercise of a Kružni set ((its name, "zadano 10 ponavljanja —
    odrađeno", its sets round by round)). The words the model's."""
    name: str
    head: str
    sets: list
    kind: str = ""


# A gym training's two kinds of block (27.11.2026, build 1 of
# roadmap/2026-11-27-dvoranski-treninzi-plan.md; GymTrainingBlock.kind, a
# CHECK), in the words the page names them
GYM_BLOCK_KINDS = {"stanica": "Stanica", "kruzni": "Kružni set"}


class GymTrainingBlock(Base):
    """A block of a gym training (27.11.2026, build 1 of
    roadmap/2026-11-27-dvoranski-treninzi-plan.md; migration 9b4e2d7f1c58),
    in its place (`position`, unique in the training, DEFERRABLE INITIALLY
    DEFERRED): a STANICA (`kind` 'stanica'), exactly one item, its exercise
    with what was asked (sets, reps, kg, the pause after a set, seconds, a
    comment) and its sets ticked one by one, the item empty (no exercise)
    while the station is; or a KRUŽNI SET ('kruzni'), its rows (items, each
    an exercise with reps, kg and seconds; a row with no exercise an empty
    one, in no round and no record), done a Krug at a time: `rounds` Krug
    (1–20, a CHECK; NULL for a Stanica), `rest_seconds` the pause after a
    Krug (0–3600 or NULL, a CHECK), NO pause between the exercises of a
    Krug. `effort` is the block's rating (1–10 or NULL, a CHECK: a
    Stanica's and a Kružni set's alike; none per Krug). Written by db.py
    only, under the training's row lock."""

    __tablename__ = "gym_training_blocks"

    id: Mapped[int] = mapped_column(primary_key=True)
    training_id: Mapped[int] = mapped_column(ForeignKey("gym_trainings.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(8))
    rounds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rest_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    effort: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint("training_id", "position", name="uq_gym_training_blocks_position",
                         deferrable=True, initially="DEFERRED"),
        CheckConstraint("kind IN ('stanica', 'kruzni')", name="ck_gym_training_blocks_kind"),
        CheckConstraint("rounds BETWEEN 1 AND 20", name="ck_gym_training_blocks_rounds"),
        CheckConstraint("rest_seconds BETWEEN 0 AND 3600", name="ck_gym_training_blocks_rest_seconds"),
        CheckConstraint("effort BETWEEN 1 AND 10", name="ck_gym_training_blocks_effort"),
    )

    training: Mapped[GymTraining] = relationship(back_populates="blocks")
    items: Mapped[list["GymTrainingItem"]] = relationship(
        back_populates="block", cascade="all, delete-orphan", passive_deletes=True,
        order_by="GymTrainingItem.position")

    @property
    def circuit(self) -> bool:
        """A Kružni set (else a Stanica)."""
        return self.kind == "kruzni"

    @property
    def item(self) -> "GymTrainingItem | None":
        """A Stanica's one item (None for none)."""
        return self.items[0] if self.items else None

    @property
    def exercise_rows(self) -> list["GymTrainingItem"]:
        """Its items that hold an exercise (one gone from the library too):
        the record's."""
        return [it for it in self.items if not it.is_slot]

    @property
    def round_rows(self) -> list["GymTrainingItem"]:
        """A Kružni set's rows a Krug takes inputs for: the ones that hold a
        library exercise (an empty row is in no round; one gone from the
        library is read only)."""
        return [it for it in self.items if it.exercise_id is not None]

    @property
    def holds_exercise(self) -> bool:
        return bool(self.exercise_rows)

    @property
    def rounds_saved(self) -> set[int]:
        """The Krug of a Kružni set that are saved: one is when any row holds
        a set of it, within its rounds."""
        if not self.circuit or not self.rounds:
            return set()
        rows = self.exercise_rows
        return {n for n in range(1, self.rounds + 1) if any(it.round_set(n) is not None for it in rows)}

    @property
    def current_round(self) -> int | None:
        """A Kružni set's Krug on screen: the first not saved, None when
        every one is."""
        saved = self.rounds_saved
        return next((n for n in range(1, (self.rounds or 0) + 1) if n not in saved), None)

    @property
    def started(self) -> bool:
        """A Stanica with its exercise chosen; a Kružni set with a Krug
        saved."""
        if self.circuit:
            return bool(self.rounds_saved)
        it = self.item
        return it is not None and not it.is_slot

    @property
    def done(self) -> bool:
        """A Stanica: every planned set ticked (with no Serije given, any);
        a Kružni set: every Krug saved."""
        if self.circuit:
            return self.holds_exercise and bool(self.rounds) and len(self.rounds_saved) == self.rounds
        it = self.item
        return it is not None and not it.is_slot and it.mark == "✓"

    @property
    def mark(self) -> str:
        """Its mark in the overview: a Stanica's sets ("✓", "2/6", "" for
        none), a Kružni set "✓" once every Krug is saved (its progress is
        its facts' "krug 2/4")."""
        if self.circuit:
            return "✓" if self.done else ""
        it = self.item
        return it.mark if it is not None and not it.is_slot else ""

    @property
    def rounds_text(self) -> str:
        """"4 kruga", "1 krug", "5 krugova"."""
        n = self.rounds or 0
        return f"{n} {plural(n, 'krug', 'kruga', 'krugova')}"

    @property
    def rest_text(self) -> str:
        """The pause after a Krug, "90 s" ("0 s" for a 0), "" for none."""
        return "" if self.rest_seconds is None else f"{self.rest_seconds} s"

    @property
    def rating_text(self) -> str:
        """"težina 8/10", "" for none."""
        return f"težina {self.effort}/10" if self.effort is not None else ""

    @property
    def facts(self) -> str:
        """The overview's line under its label: a Stanica's what was asked
        (GymTrainingItem.asked); a Kružni set "4 vježbe · krug 2/4" (its
        exercises, the Krug on screen) or, every Krug saved, "4 vježbe · 4
        kruga"; "" for an empty one."""
        if not self.circuit:
            it = self.item
            return it.asked if it is not None and not it.is_slot else ""
        n = len(self.exercise_rows)
        if not n:
            return ""
        current = self.current_round
        where = f"krug {current}/{self.rounds}" if current is not None else self.rounds_text
        return f"{n} {plural(n, 'vježba', 'vježbe', 'vježbi')} · {where}"

    @property
    def done_text(self) -> str:
        """A Stanica's sets and its rating as one line: "10 × 20 kg · 10 ×
        20 kg · težina 8/10"; "" for nothing."""
        it = self.item
        words = [set_text(s) for s in it.done_sets] if it is not None else []
        return " · ".join(words + ([self.rating_text] if self.rating_text else []))

    def round_line(self, n: int) -> str:
        """A saved Krug folded to a line, its rows' sets in their order:
        "10 × 16 kg · 10 · 30 s" ("—" for a row not done in it)."""
        out = []
        for it in self.round_rows:
            st = it.round_set(n)
            out.append(set_text(st) if st is not None else "—")
        return " · ".join(out)

    def lines(self) -> list[GymLine]:
        """This block in the record (GymTraining.lines): none while it holds
        no exercise."""
        if not self.holds_exercise:
            return []
        if not self.circuit:
            name, head, sets = self.item.line()
            return [GymLine(name, head, sets + ([self.rating_text] if self.rating_text else []), "")]
        own = GymLine(f"Kružni set · {self.rounds_text}", "", [self.rating_text] if self.rating_text else [], "set")
        return [own] + [GymLine(*it.line(circuit=True), "in") for it in self.exercise_rows]


class GymTrainingItem(Base):
    """An exercise of a gym training's block (26.11.2026, build 3; since
    27.11.2026 a block's, GymTrainingBlock: a Stanica's one item, a Kružni
    set's rows): what was asked (`sets`, `reps`, `seconds`, `kg`,
    `rest_seconds`, a Stanica's pause after a set the rest bar counts down,
    and `note`, its comment; each NULL / '' for none, within db.ITEM_LIMITS;
    a Kružni set's row asks reps, kg and seconds alone) and what was done
    (`done`, a JSON list of the saved sets as a pass's entry holds them:
    {"reps", "kg"} / {"seconds"} / {"reps", "seconds"}, db.set_fields' shape
    of what was asked, a Kružni set's each carrying its "round"; db.
    _checked_sets' rules, at most db.MAX_SETS) and `done_at` (its first
    save's time, kept while a set stays saved: the page's clock runs from
    the training's earliest). `position` is its place in its block (unique
    per block, deferred to the commit). The rating is the block's.

    `exercise_id` is the library's row (SET NULL) and `exercise_name` its
    name when chosen: a gym training is a record, so an exercise deleted from
    the library stays in it by name (`gone`). A row with neither is EMPTY
    (is_slot: an empty Stanica, a Kružni set's empty row; `hint`, a
    converted slot's word, starts its picker). `training_id` is kept beside
    `block_id`: the history, the maxes and /media read the items by it."""

    __tablename__ = "gym_training_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    training_id: Mapped[int] = mapped_column(ForeignKey("gym_trainings.id", ondelete="CASCADE"), index=True)
    block_id: Mapped[int] = mapped_column(ForeignKey("gym_training_blocks.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    exercise_id: Mapped[int | None] = mapped_column(ForeignKey("exercises.id", ondelete="SET NULL"), nullable=True,
                                                    index=True)
    exercise_name: Mapped[str] = mapped_column(String(160), server_default=text("''"), default="")
    hint: Mapped[str] = mapped_column(String(80), server_default=text("''"), default="")
    sets: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kg: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)
    rest_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    done: Mapped[str] = mapped_column(Text, server_default=text("'[]'"), default="[]")
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # deferred: a block's places are checked when its write commits
        UniqueConstraint("block_id", "position", name="uq_gym_training_items_block_position",
                         deferrable=True, initially="DEFERRED"),
    )

    block: Mapped[GymTrainingBlock] = relationship(back_populates="items")
    # the page shows each exercise (its clip, what one rep is): loaded with it
    exercise: Mapped[Exercise | None] = relationship(lazy="joined")

    # What was asked, in a day item's words, one rule for both: "3 × 10 · 20
    # kg", "3 × 30 s", "5 × 30 s" (ProgramDayItem's properties, which read the
    # same columns: sets, reps, seconds, kg, rest_seconds)
    dose = ProgramDayItem.dose
    round_dose = ProgramDayItem.round_dose
    _with_kg = ProgramDayItem._with_kg
    rest_text = ProgramDayItem.rest_text

    @property
    def asked(self) -> str:
        """A Stanica's whole ask on one line, its dose and its pause: "6 × 10
        · 40 kg · pauza 90 s" ("" for nothing)."""
        return " · ".join(w for w in (self.dose, self.rest_text and f"pauza {self.rest_text}") if w)

    @property
    def is_slot(self) -> bool:
        """No exercise and no name: an empty Stanica, a Kružni set's empty
        row (a converted slot keeps its hint)."""
        return self.exercise_id is None and self.exercise is None and not self.exercise_name

    @property
    def gone(self) -> bool:
        """An exercise deleted from the library since it was chosen: its
        name kept, its sets as they were, nothing more to do with it but
        take it out."""
        return self.exercise_id is None and self.exercise is None and bool(self.exercise_name)

    @property
    def name(self) -> str:
        """The library's name now, else the name when chosen."""
        return self.exercise.name if self.exercise is not None else self.exercise_name

    @staticmethod
    def sets_of(raw: str | None) -> list[dict]:
        """A stored `done` read: its sets in their order (a list of objects;
        text that is no list is none)."""
        try:
            data = json.loads(raw or "[]")
        except ValueError:
            return []
        return [s for s in data if isinstance(s, dict)] if isinstance(data, list) else []

    @property
    def done_sets(self) -> list[dict]:
        """The sets done, as saved (sets_of)."""
        return self.sets_of(self.done)

    @property
    def mark(self) -> str:
        """A Stanica's mark: "✓" when every planned set is ticked (with no
        Serije given: when any is), "2/3" for some, "" for none."""
        n = len(self.done_sets)
        if not n:
            return ""
        return "✓" if self.sets is None or n >= self.sets else f"{n}/{self.sets}"

    def round_set(self, n: int) -> dict | None:
        """The set this row holds of Krug n of its Kružni set (a set saved
        by a Krug carries its round), None for none."""
        return next((s for s in self.done_sets if type(s.get("round")) is int and s["round"] == n), None)

    def line(self, circuit: bool = False) -> tuple[str, str, list[str]]:
        """(its name, "zadano 3 × 10 · 20 kg — odrađeno", its sets as done):
        the record's words ("zadano …" only when anything was asked,
        "odrađeno —" when nothing was saved). In a Kružni set (`circuit`)
        what one round asks, "zadano 10 ponavljanja · 16 kg" (round_dose),
        and its sets round by round."""
        planned = self.round_dose if circuit else self.dose
        done = [set_text(s) for s in self.done_sets]
        head = (f"zadano {planned} — " if planned else "") + ("odrađeno" if done else "odrađeno —")
        return self.name, head, done


class GymTemplate(Base):
    """A template of a gym training (27.11.2026, build 1 of
    roadmap/2026-11-27-dvoranski-treninzi-plan.md; the owner: "In the start,
    there would be two templates. One is 'Stanični' with 6 'Stanica' in a row
    […] The second template is a training plan with Stanica first and then
    Kružni part and the Kružni part has 4 'Krug' parts by default"; migration
    9b4e2d7f1c58 inserts the two, copy.GYM_TEMPLATES the code's table of
    them): its `title` (80 characters) and its place among the templates
    (`position`, unique, deferred), its blocks (GymTemplateBlock) in order.
    No exercise in it: a member picks each at its block (db.
    apply_gym_template copies the blocks, empty, into his training). Since
    build 3 (27.11.2026; the owner: "Amir will create the third template
    later and give it a name") they are staff's rows, made, renamed, moved
    and deleted on /dvoranski/predlosci (db.add_gym_template and the rest),
    at most db.GYM_MAX_TEMPLATES; one with no block is in no member's
    chooser."""

    __tablename__ = "gym_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(80))
    position: Mapped[int] = mapped_column(Integer)

    __table_args__ = (
        UniqueConstraint("position", name="uq_gym_templates_position", deferrable=True, initially="DEFERRED"),
    )

    blocks: Mapped[list["GymTemplateBlock"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, order_by="GymTemplateBlock.position")

    @property
    def facts(self) -> str:
        """The chooser's muted line: its stations counted, each Kružni set
        with its Krug ("6 stanica", "1 stanica · kružni set · 4 kruga")."""
        words, run = [], 0
        for b in self.blocks:
            if b.kind == "stanica":
                run += 1
                continue
            if run:
                words.append(f"{run} {plural(run, 'stanica', 'stanice', 'stanica')}")
                run = 0
            n = b.rounds or 0
            words.append(f"kružni set · {n} {plural(n, 'krug', 'kruga', 'krugova')}")
        if run:
            words.append(f"{run} {plural(run, 'stanica', 'stanice', 'stanica')}")
        return " · ".join(words)

    @property
    def labelled(self) -> list[tuple["GymTemplateBlock", str]]:
        """Each block with its name on the template's editor (27.11.2026,
        build 3): a Stanica its number among the stations, "Stanica 2" (as
        a member's overview names it), a Kružni set "Kružni set"."""
        out, n = [], 0
        for b in self.blocks:
            if b.kind == "stanica":
                n += 1
            out.append((b, f"Stanica {n}" if b.kind == "stanica" else GYM_BLOCK_KINDS[b.kind]))
        return out


class GymTemplateBlock(Base):
    """A block of a template (GymTemplate), in its place (`position`, unique
    per template, deferred): a Stanica ('stanica'), or a Kružni set
    ('kruzni') of `slots` empty rows (1–12), `rounds` Krug (1–20) and
    `rest_seconds` after a Krug (0–3600 or NULL); each a CHECK, NULL for a
    Stanica."""

    __tablename__ = "gym_template_blocks"

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("gym_templates.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(8))
    slots: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rounds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rest_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint("template_id", "position", name="uq_gym_template_blocks_position",
                         deferrable=True, initially="DEFERRED"),
        CheckConstraint("kind IN ('stanica', 'kruzni')", name="ck_gym_template_blocks_kind"),
        CheckConstraint("slots BETWEEN 1 AND 12", name="ck_gym_template_blocks_slots"),
        CheckConstraint("rounds BETWEEN 1 AND 20", name="ck_gym_template_blocks_rounds"),
        CheckConstraint("rest_seconds BETWEEN 0 AND 3600", name="ck_gym_template_blocks_rest_seconds"),
    )
