"""Persistence + booking rules.

The one invariant that must hold under concurrency: a session can never be
overbooked. Two phones tapping the last spot at the same moment both pass a naive
count-then-insert check (the same race macro_tracker's LLM quota had), so
`book()` locks the session row FOR UPDATE and re-counts inside the lock.
"""

from __future__ import annotations

import calendar
import json
import math
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace
from typing import Iterator, NamedTuple

from sqlalchemy import (and_, case, create_engine, delete as sa_delete, func, or_, select, text as sa_text, union_all,
                        update as sa_update)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, joinedload, load_only, selectinload, sessionmaker

from . import config, copy, push, upitnik
from .models import (FEELING_LABELS, GROUP_KIND, GROUP_MAX, GROUP_MIN, GROUP_SIZE, ONLINE_TIERS, PAY_PLANS, PLAN_LABELS, SECTIONS, SESSION_KINDS, SEXES, SLOT_PLANS, SLOTS_MAX,
                     ActingLog, Announcement,
                     Base, Booking,
                     Exercise, GYM_BLOCK_KINDS, GymCard, GymSettings, GymTemplate, GymTemplateBlock, GymTraining, GymTrainingBlock,
                     GoogleCalendar,
                     GymTrainingItem, LimitationFile, Membership, Message, Broadcast, ChatHours, PushSettings,
                     OnboardingResponse,
                     Pack, Payment, PAYMENT_NOTE_MAX, PaymentDetails, PlanExtension, Program, ProgramDay, PRICE_KEYS,
                     PRICE_SECTIONS, PriceItem, PushDevice, PushKeys,
                     ProgramDayCircuit, ProgramDayItem, ProgramDayPart, ProgressPhoto, ReminderLog, SessionTemplate,
                     SiteCopy, SlotUse,
                     TrainingLog, TrainingSession,
                     UpitnikQuestion, User, Weight, WorkoutLog, alpha_key, effort_of, exercise_alternatives, fold,
                     kg_text, matches, member_status, plural, set_text)
from .models import covered_days as _covered_days

# READ COMMITTED is pinned, not assumed: book()'s lock-then-recount is only
# correct if the recount sees rows committed while we waited on the lock. Under
# an environment-overridden REPEATABLE READ the recount would keep its old
# snapshot and sell the last spot twice. The pool (29.11.2026): a pooled
# connection is checked before it is handed out (pool_pre_ping: after a
# Postgres restart the first requests met a dead one, a 500 each), and one
# uvicorn process with its 40 worker threads gets 10 kept and 20 more at a
# rush (Postgres allows 100).
engine = create_engine(config.DATABASE_URL, future=True, isolation_level="READ COMMITTED",
                       pool_pre_ping=True, pool_size=10, max_overflow=20)
_Session = sessionmaker(engine, expire_on_commit=False)


@contextmanager
def session_scope() -> Iterator[Session]:
    s = _Session()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


# ---------- users ----------

def get_user_by_email(email: str) -> User | None:
    with session_scope() as s:
        return s.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))


def get_user(user_id: int) -> User | None:
    with session_scope() as s:
        return s.get(User, user_id)


def create_user(email: str, name: str, password_hash: str, sex: str | None = None) -> User:
    """Create a CLIENT account. Never grants is_trainer.

    Sign-up proves nothing about email ownership until verification exists, so
    deriving admin from the claimed address would let whoever registers the
    trainer's email FIRST take over the studio (rosters with every client's
    name+email, timetable control). Trainer status is granted out-of-band:
    scripts/make_trainer.py, or the dev seed.
    """
    email = email.strip().lower()
    if sex is not None and sex not in SEXES:
        raise ValueError(BAD_SEX)
    with session_scope() as s:
        u = User(email=email, name=name.strip() or None, password_hash=password_hash, sex=sex)
        s.add(u)
        s.flush()
        return u


# a verification link that is no good: a bad or expired signature, or an
# account that is not there (GET /auth/verify, 6.12.2026)
VERIFY_LINK_BAD = "Link nije valjan ili je istekao — prijavi se za novi."


def mark_email_verified(email: str) -> bool | None:
    """None: no such account. True: NEWLY verified (fire the owner notice).
    False: was already verified (a re-clicked link must not notify again).
    Locked FOR UPDATE so two concurrent clicks can't both read 'newly'.
    Since 6.12.2026 a verification link verifies through verify_email, the
    account's password asked beside it (app.auth_verify_post); this one
    asks nothing (the test suite's own accounts)."""
    with session_scope() as s:
        u = s.scalar(select(User).where(func.lower(User.email) == email.strip().lower())
                     .with_for_update())
        if u is None:
            return None
        newly = not u.email_verified
        u.email_verified = True
        return newly


def verify_email(email: str, password_hash: str) -> bool | None:
    """mark_email_verified for the link's page (6.12.2026, the second
    security review): the account verified only while its password hash is
    still `password_hash`, the one the page's password was checked against
    (app.auth_verify_post), under the row lock restart_signup takes. The
    check is bcrypt's quarter of a second: a sign-up that replaced the
    password meanwhile would have had the account verified with ITS
    password, a stranger's who keeps signing the address up; now it stays
    unverified. True: newly verified; False: it was already; None: no such
    account, or another password's now."""
    with session_scope() as s:
        u = s.scalar(select(User).where(func.lower(User.email) == email.strip().lower())
                     .with_for_update())
        if u is None:
            return None
        if u.email_verified:
            return False
        if u.password_hash != password_hash:
            return None
        u.email_verified = True
        return True


def restart_signup(user_id: int, password_hash: str, name: str, sex: str | None) -> User | None:
    """A sign-up for an address whose account is not verified (6.12.2026,
    the second security review): the account's password hash, name and
    sex become this sign-up's (`name` as create_user keeps it), so the
    password its owner chose is the account's: the link's page verifies
    with it (app.auth_verify_post), and a stranger who signed her address
    up first cannot. Nobody has proven the inbox yet, so the last sign-up's
    values stand. Under the account's row lock (FOR UPDATE, as
    mark_email_verified's): a verification and a sign-up at once take
    turns. The account as it is now; None when it is gone or has been
    verified meanwhile (then nothing changes). Since 11.12.2026 its
    `created_at` becomes this moment too: the days after which an account
    nobody confirmed goes (delete_unverified) count from the last sign-up,
    whose link is in the inbox now."""
    if sex is not None and sex not in SEXES:
        raise ValueError(BAD_SEX)
    with session_scope() as s:
        u = s.scalar(select(User).where(User.id == user_id).with_for_update())
        if u is None or u.email_verified:
            return None
        u.password_hash, u.name, u.sex = password_hash, name.strip() or None, sex
        u.created_at = datetime.now(config.TZ)
        return u


# ---------- a sign-up nobody confirmed (11.12.2026) ----------
#
# A program signed up on production on 10.12.2026, its name an advert with a
# link. Its account could do nothing (no login without the link's click),
# but it stood on Korisnici until the owner deleted it by hand. Offered to
# him with the sign-up's two guards: "An account that stays unconfirmed for
# 7 days and has nothing attached deletes itself. Korisnici stays clean
# without you pressing "Obriši", and a real person can simply sign up
# again"; his answer: "yes, add the automatic clean-up".

# the days an account may wait for its confirmation, counted from its last
# sign-up or link (User.created_at); a link itself is good for 24 hours
# (auth.VERIFY_MAX_AGE_SECONDS), so the last one is long dead by then
UNVERIFIED_DAYS = 7
# at most this many go in one pass (the rest in the next hour's): the ids
# are bound once for every column that can name an account (_user_keys)
UNVERIFIED_BATCH = 500


def link_asked(user_id: int) -> None:
    """An account not confirmed yet asked for its link again by logging in
    with its password (app.login sends one): its UNVERIFIED_DAYS start
    over, as a sign-up anew's do (restart_signup), so the clean-up never
    takes an account whose fresh link is in the inbox. A confirmed
    account's `created_at` is never touched: the day it registered."""
    with session_scope() as s:
        s.execute(sa_update(User).where(User.id == user_id, ~User.email_verified)
                  .values(created_at=datetime.now(config.TZ)))


def _user_keys() -> list:
    """Every column of the database that can name an account: each foreign
    key to users.id, whatever its table and whatever becomes of it when the
    account goes (his own rows' CASCADE, an actor's SET NULL), read off the
    models, so a table added later is asked without being listed here."""
    return [col for table in Base.metadata.sorted_tables for col in table.columns
            if any(fk.column.table.name == "users" and fk.column.name == "id" for fk in col.foreign_keys)]


def delete_unverified(now: datetime | None = None) -> list[int]:
    """The accounts nobody confirmed go by themselves (the owner's yes
    above; the app's hourly loop, app._clean_up). Deleted: an account whose
    email is not verified, UNVERIFIED_DAYS after its last sign-up or link
    (`created_at`: restart_signup and link_asked move it), that is not staff
    (a trainer, the owner's address: never, as delete_account) and that NO
    row of the database names (_user_keys: no booking, plan, uplata,
    message, karton row, nothing staff wrote in its name or acting as it).
    Such an account never logged in, so it has none of these by itself; one
    that staff touched stays for staff to decide (Korisnici's "Obriši").
    Nobody is told: the address was never proven, and its owner signs up
    again as anyone does. Returns the ids that went, oldest first, at most
    UNVERIFIED_BATCH a pass. `now`: the moment it is (a test gives one).

    Locks: the accounts' rows alone, FOR UPDATE SKIP LOCKED, before
    anything is read of them: a confirmation, a sign-up anew or a link
    asked at that moment (verify_email, restart_signup, link_asked: the
    same row) is not waited for, its account is left to the next pass,
    which reads it as it then is. What names an account is read after its
    row is held (READ COMMITTED: a new statement sees what was committed
    while the lock was taken), and whoever writes a row that names a
    member takes his row first (delete_account's docstring), so such a
    write either is seen here and keeps the account, or waits and finds no
    one."""
    cut = (now or datetime.now(config.TZ)) - timedelta(days=UNVERIFIED_DAYS)
    with session_scope() as s:
        ids = list(s.scalars(select(User.id)
                             .where(~User.email_verified, ~_staff_clause(), User.created_at <= cut)
                             .order_by(User.created_at, User.id).limit(UNVERIFIED_BATCH)
                             .with_for_update(skip_locked=True)))
        if not ids:
            return []
        named = set(s.scalars(union_all(*[select(col).where(col.in_(ids)) for col in _user_keys()])))
        gone = [i for i in ids if i not in named]
        if gone:
            s.execute(sa_delete(User).where(User.id.in_(gone)))
        return gone


def reset_link_live(email: str, marker: str) -> bool:
    """Whether a reset link is still good (6.12.2026, the second security
    review): its account exists and its password's marker is the link's.
    A plain read, no lock: POST /reset asks it before it hashes the new
    password (a used link's signature stays good for its hour, and every
    post of it cost a hash); reset_password asks again under the row lock."""
    from . import auth as _auth

    u = get_user_by_email(email)
    return u is not None and _auth.pw_marker(u.password_hash) == marker


def reset_password(email: str, password_hash: str, expected_marker: str) -> bool:
    """Set a new password only if the reset token's marker still matches the
    CURRENT hash — locked FOR UPDATE so a token cannot be redeemed twice
    concurrently (mojimakrosi's proven single-use guard)."""
    from . import auth as _auth

    with session_scope() as s:
        u = s.scalar(select(User).where(func.lower(User.email) == email.strip().lower())
                     .with_for_update())
        if u is None or _auth.pw_marker(u.password_hash) != expected_marker:
            return False
        u.password_hash = password_hash
        u.email_verified = True
        # every session of the account ends with its old password, and so
        # does every device's notifications (30.11.2026): whoever was in
        # could have switched them on for himself
        s.execute(sa_delete(PushDevice).where(PushDevice.user_id == u.id))
        return True


# ---------- signing in with Google (7.12.2026; google.py talks to Google) ----------
#
# The owner: "I would implement google prijava now as well, yes". Whose
# account a sign-in with Google is (google_account): 1. the account linked to
# Google's subject; 2. else the account of the address Google has verified,
# linked now; 3. else none: a new address, which the sign-up's rules let in or
# not, and whose account is made after its completion page
# (create_google_user). Google has verified the address: the same trust as a
# password reset by email, so staff and the owner sign in this way too.

class GoogleConflict(Exception):
    """The address's account is linked to another Google account already:
    refused (app.py says the one failure sentence)."""


def google_account(sub: str, email: str) -> tuple[User | None, bool]:
    """The account a sign-in with Google opens, and whether this sign-in
    verified it (its first verification: app.py tells the owner, as a
    verification link's first use does). In the order above: the account
    linked to `sub`; else the account of `email`, matched as every login
    matches an address (its case aside, else exactly: no Gmail dots or
    "+" folded), linked to `sub` now. One the app had not verified becomes
    verified (Google has verified the address) and its password is
    cancelled (NULL): whoever set it never proved the address was his (a
    stranger who signed up a member's address before her), and every session
    with the old password ends with its marker (app._session_user). A
    verified one keeps its password. One linked to another Google account:
    GoogleConflict, nothing changed. (None, False): no account, a new
    address.

    Locks: the account's row alone, FOR UPDATE (the row lock a sign-up and
    a verification take: restart_signup, verify_email), read afresh under
    it; so two sign-ins at once link it once, the second finding it linked
    to its own subject."""
    with session_scope() as s:
        u = s.scalar(select(User).where(User.google_sub == sub))
        if u is not None:
            return u, False
        u = s.scalar(select(User).where(func.lower(User.email) == email.strip().lower())
                     .with_for_update().execution_options(populate_existing=True))
        if u is None:
            return None, False
        if u.google_sub is not None and u.google_sub != sub:
            raise GoogleConflict()
        newly = not u.email_verified
        if newly:
            u.email_verified = True
            u.password_hash = None
        u.google_sub = sub
        return u, newly


def create_google_user(email: str, sub: str, name: str, last_name: str, sex: str) -> User:
    """A new account from a sign-in with Google (rule 3, after its
    completion page, app.py): the address Google verified (verified here
    too), linked to `sub`, no password (POST /login refuses it as a wrong
    one; "Zaboravljena lozinka" sets one), its names as typed there (as
    update_profile keeps them) and its sex (models.SEXES' key, else
    ValueError BAD_SEX). Never staff (as create_user). Two at once make one:
    the address's and the subject's unique rules refuse the second, an
    IntegrityError the caller answers (it signs in to the one made)."""
    if sex not in SEXES:
        raise ValueError(BAD_SEX)
    with session_scope() as s:
        u = User(email=email.strip().lower(), name=name.strip() or None, last_name=last_name.strip() or None,
                 password_hash=None, sex=sex, email_verified=True, google_sub=sub)
        s.add(u)
        s.flush()
        return u


HEIGHT_LIMITS = (100, 250)       # cm, "Visina (cm)": the profile's from 23.11.2026, the karton's since 26.11.2026
BAD_HEIGHT = "Neispravna visina."


def read_height(raw: str | None) -> int | None:
    """"Visina (cm)" as its form posts it (the karton's "Tjelesna
    kompozicija" since 26.11.2026, /profil's until then): "" (or spaces) is
    none; else whole centimetres in ASCII digits within HEIGHT_LIMITS
    (100–250), or ValueError BAD_HEIGHT ("Neispravna visina.")."""
    value = (raw or "").strip()
    if not value:
        return None
    if not re.fullmatch(r"[0-9]{1,3}", value) or not HEIGHT_LIMITS[0] <= int(value) <= HEIGHT_LIMITS[1]:
        raise ValueError(BAD_HEIGHT)
    return int(value)


BAD_SEX = "Neispravan spol."
NO_SEX = "Odaberi spol (ili „Ne želim navesti”)."    # a form that asks it sent none (3.12.2026)


def read_sex(raw: str | None) -> str | None:
    """"Spol" as a form posts it (27.11.2026): "f", "m" or since 3.12.2026
    "x" (models.SEXES' keys), "" (or spaces) for none, None; anything else
    ValueError BAD_SEX ("Neispravan spol."). Every form that asks it
    refuses none (NO_SEX): the sign-up, the profile, the step before the
    questionnaire."""
    value = (raw or "").strip()
    if not value:
        return None
    if value not in SEXES:
        raise ValueError(BAD_SEX)
    return value


def set_sex(user_id: int, sex: str) -> bool:
    """"Spol" alone (3.12.2026: the step before the questionnaire, for an
    account never asked): one of models.SEXES' keys, else ValueError
    BAD_SEX; False for no such account."""
    if sex not in SEXES:
        raise ValueError(BAD_SEX)
    with session_scope() as s:
        u = s.get(User, user_id)
        if u is None:
            return False
        u.sex = sex
        return True


KEEP = object()                  # update_profile: a height (since 27.11.2026 a sex) not given stays what it is


def update_profile(user_id: int, name: str, last_name: str,
                   birth_date: date | None, phone: str, *, height_cm=KEEP, sex=KEEP) -> bool:
    """The profile's fields, every one as given: the form posts them all.
    `height_cm` (23.11.2026, read_height's) is the karton's height, None for
    none, checked again here (ValueError BAD_HEIGHT); a caller that does not
    name it (KEEP, the default: /profil since 26.11.2026, whose form has no
    height any more, the seeds, the tests' users) leaves the stored height
    as it is: the karton's form sets it (set_height). `sex` (27.11.2026,
    read_sex's: "f", "m", None for not said, checked again here, ValueError
    BAD_SEX) the same way: KEEP, the default, leaves the stored one (a
    profile form that posts none, the seeds, the tests' users)."""
    if height_cm is not KEEP and height_cm is not None and (
            type(height_cm) is not int or not HEIGHT_LIMITS[0] <= height_cm <= HEIGHT_LIMITS[1]):
        raise ValueError(BAD_HEIGHT)
    if sex is not KEEP and sex is not None and sex not in SEXES:
        raise ValueError(BAD_SEX)
    with session_scope() as s:
        u = s.get(User, user_id)
        if u is None:
            return False
        u.name = name.strip() or None
        u.last_name = last_name.strip() or None
        u.birth_date = birth_date
        u.phone = phone.strip() or None
        if height_cm is not KEEP:
            u.height_cm = height_cm
        if sex is not KEEP:
            u.sex = sex
        return True


def set_height(user_id: int, height_cm: int | None) -> bool:
    """The member's height from his karton's "Tjelesna kompozicija"
    (26.11.2026, the owner's note: "visinu maknut iz profila u karton"):
    read_height's whole centimetres within HEIGHT_LIMITS, None to clear it,
    checked again here (ValueError BAD_HEIGHT). False for no such account."""
    if height_cm is not None and (type(height_cm) is not int
                                  or not HEIGHT_LIMITS[0] <= height_cm <= HEIGHT_LIMITS[1]):
        raise ValueError(BAD_HEIGHT)
    with session_scope() as s:
        u = s.get(User, user_id)
        if u is None:
            return False
        u.height_cm = height_cm
        return True


# ---------- staff acting as a member: the record (26.11.2026, models.ActingLog) ----------

ACTING_LOG_PAGE = 100            # /kao/zapisi's rows a page


def record_acting(actor: User, member: User | None, method: str, path: str, status: int | None) -> None:
    """One row of the record: `actor` (the staff member) did `method` `path`
    as `member`, answered `status` (None when unknown). The names as they
    are now (the full name, else the email); the path cut to its column (a
    path only: the caller never passes a query). Since 17.12.2026 `member`
    None for a row that is as nobody: the tablet's lock set and opened
    (app.tablet_lock, tablet_unlock), "—" in the name's column."""
    with session_scope() as s:
        s.add(ActingLog(actor_id=actor.id, actor_name=(actor.full_name or actor.email)[:320],
                        member_id=member.id if member is not None else None,
                        member_name=(member.full_name or member.email)[:320] if member is not None else "—",
                        method=method[:10], path=path[:300], status=status))


def acting_log(page: int = 1) -> tuple[list[ActingLog], bool]:
    """A page of the record, newest first, ACTING_LOG_PAGE rows (page 1 the
    newest), and whether an older page has rows."""
    page = max(page, 1)
    with session_scope() as s:
        rows = list(s.scalars(select(ActingLog).order_by(ActingLog.at.desc(), ActingLog.id.desc())
                              .offset((page - 1) * ACTING_LOG_PAGE).limit(ACTING_LOG_PAGE + 1)))
    return rows[:ACTING_LOG_PAGE], len(rows) > ACTING_LOG_PAGE


def list_all_users() -> list[User]:
    """Owner roster — every account, newest first."""
    with session_scope() as s:
        return list(s.scalars(select(User).order_by(User.created_at.desc(), User.id.desc())))


# ---------- korisnici: deleting an account (7.12.2026) ----------
#
# The owner: "He should be able to delete a user from the app completely.
# Lets allow him to use the Korisnici tab where he can delete a user and all
# of its content completely" (him: the trainer, Amir).

DELETE_OWN = "Svoj račun ne možeš obrisati."
DELETE_OWNER = "Račun vlasnika aplikacije ne može se obrisati."
DELETE_TRAINER = "Račun trenera ne može se obrisati — vlasnik mu prvo mora ukinuti ulogu trenera."
DELETE_CARD = "Članu se plan obnavlja pretplatom karticom — prvo otkaži pretplatu."
# what the acting record says in a deleted member's place (ActingLog.member_name)
DELETED_NAME = "obrisan račun"


def account_contents(user_ids) -> dict[int, dict[str, int]]:
    """What deleting each account would take with it, by its id (the
    question /korisnici asks before it, in numbers): {"bookings",
    "memberships", "weights", "documents" (his limitations'), "photos",
    "upitnik", "logs" (the diary's old rows), "gym" (gym trainings),
    "online" (online passes), "messages" (his thread), "files" (every file
    of his in storage: the photos, the documents, the composition
    entries')}, a kind he has none of left out. ONE statement for the whole
    list, never a query per row (the page reads the same for 5 as for
    500); an id with nothing is {}."""
    from sqlalchemy import literal

    ids = {int(i) for i in user_ids}
    if not ids:
        return {}
    kinds = (("bookings", Booking.user_id), ("memberships", Membership.user_id), ("weights", Weight.user_id),
             ("documents", LimitationFile.user_id), ("photos", ProgressPhoto.user_id),
             ("upitnik", OnboardingResponse.user_id), ("logs", TrainingLog.user_id), ("gym", GymTraining.user_id),
             ("online", WorkoutLog.user_id), ("messages", Message.member_id))
    parts = [select(col, literal(kind), func.count()).where(col.in_(ids)).group_by(col) for kind, col in kinds]
    # his files in storage: the photos, the documents, an entry's document
    parts += [select(ProgressPhoto.user_id, literal("files"), func.count()).where(ProgressPhoto.user_id.in_(ids))
              .group_by(ProgressPhoto.user_id),
              select(LimitationFile.user_id, literal("files"), func.count()).where(LimitationFile.user_id.in_(ids))
              .group_by(LimitationFile.user_id),
              select(Weight.user_id, literal("files"), func.count()).where(Weight.user_id.in_(ids),
                                                                            Weight.file.is_not(None))
              .group_by(Weight.user_id)]
    found: dict[int, dict[str, int]] = {}
    with session_scope() as s:
        for uid, kind, n in s.execute(union_all(*parts)):
            mine = found.setdefault(uid, {})
            mine[kind] = mine.get(kind, 0) + int(n)
    return found


def delete_account(user_id: int, by: int) -> list[str]:
    """Staff delete an account and everything of it (7.12.2026, the owner's
    words above; POST /korisnici/{id}/obrisi). Returns the names of his
    stored files, for the caller to delete from storage once this has
    committed: a file no row names is harmless, a row whose file is gone is
    not.

    Refused (BookingError, each its sentence, nothing deleted): one's own
    account (DELETE_OWN), the owner's (DELETE_OWNER: never), a trainer's
    (DELETE_TRAINER: the owner takes the role away first, so staff never
    delete staff), an account whose plan a card subscription renews
    (DELETE_CARD: Stripe would go on charging for an account that is gone).
    No such account: LookupError.

    What goes, by the database's ON DELETE CASCADE (models.py): the users
    row and his bookings, memberships, plan_extensions, reminders,
    push_devices, onboarding_responses, training_logs, weights,
    limitation_files, progress_photos, workout_logs, gym_trainings (their
    blocks and items with them) and messages (his thread with the trainer,
    the messages to many sent to him among them). What stays, its key to him
    SET NULL: the ledger's rows (payments.user_id: the statistics keep the
    money, no longer whose it was), the rows where he was only the actor (a
    former trainer's updated_by, created_by, voided_by, a booking's added_by
    since 10.12.2026, a message's sender_id), and the acting record's rows
    of staff acting as him (member_id): what staff did stays the owner's
    record, but the name the record wrote of him goes (DELETED_NAME in its
    place: "completely" is the owner's word, and the record kept a deleted
    member's full name or email until this). A place he held frees itself:
    places are counted from the bookings.

    Locks: the member's row first, FOR UPDATE (what the DELETE takes
    anyway; taken before anything is read, so the refusals are decided on
    the row that goes), then the cascades take his rows. Whoever writes a
    row that names him takes his row first, before his membership's
    (_member_held: a booking, a training staff add; _member_locked: an
    uplata, an extension, an undo; the karton's uploads), so none holds a
    row the cascade needs while it waits for his: a booking or an uplata at
    that moment either goes in first and goes with him, or waits and finds
    no one."""
    with session_scope() as s:
        u = s.scalar(select(User).where(User.id == user_id).with_for_update())
        if u is None:
            raise LookupError(user_id)
        if u.id == by:
            raise BookingError(DELETE_OWN)
        if _is_owner_email(u.email):
            raise BookingError(DELETE_OWNER)
        if u.is_trainer:
            raise BookingError(DELETE_TRAINER)
        if s.scalar(select(Membership.id).where(Membership.user_id == user_id,
                                                Membership.stripe_subscription_id.is_not(None),
                                                ~Membership.cancel_at_period_end).limit(1)):
            raise BookingError(DELETE_CARD)
        files = list(s.scalars(union_all(
            select(ProgressPhoto.image).where(ProgressPhoto.user_id == user_id),
            select(LimitationFile.file).where(LimitationFile.user_id == user_id),
            select(Weight.file).where(Weight.user_id == user_id, Weight.file.is_not(None)))))
        s.execute(sa_update(ActingLog).where(ActingLog.member_id == user_id).values(member_name=DELETED_NAME))
        s.execute(sa_delete(User).where(User.id == user_id))
        return files


# ---------- editable copy (src/qmt/copy.py has the slots and their limits) ----------

def copy_texts() -> dict[str, str]:
    """Every edited text, by slot key. Pages overlay this on the defaults."""
    with session_scope() as s:
        return {row.key: row.text for row in s.scalars(select(SiteCopy))}


def set_copy(key: str, text: str, user_id: int | None) -> str:
    """Store a slot's text as given, "" too: an emptied optional text is a
    row whose text is "" (20.10.2026), which pages print as nothing; only
    reset_copy brings a default back. A bazna cijena without its "od"
    (copy.as_base). Returns what is stored. One statement, an upsert on the key
    (29.11.2026): two editors' first saves of one text at once both went
    to insert, and the second broke on the primary key, a 500; now the
    later one's text stands."""
    text = copy.as_base(text) if key in copy.BASE_KEYS else text
    with session_scope() as s:
        s.execute(pg_insert(SiteCopy).values(key=key, text=text, updated_by=user_id)
                  .on_conflict_do_update(index_elements=[SiteCopy.key],
                                         set_={"text": text, "updated_by": user_id, "updated_at": func.now()}))
    return text


def reset_copy(key: str) -> None:
    """Back to the template's default: the row goes, the default returns."""
    with session_scope() as s:
        s.execute(sa_delete(SiteCopy).where(SiteCopy.key == key))


# ---------- the landing's announcements (#aktualno; models.Announcement) ----------

MAX_ANNOUNCEMENTS = 8          # the owner's number (18.10.2026)


def announcements(all: bool = False) -> list[Announcement]:
    """In position order (the editor's order: a new card last, ↑ / ↓ since
    29.10.2026): the shown ones, or with all=True every one, the hidden too
    (an editor's page)."""
    with session_scope() as s:
        q = select(Announcement).order_by(Announcement.position)
        return list(s.scalars(q if all else q.where(Announcement.shown)))


def announcement(ann_id: int) -> Announcement | None:
    with session_scope() as s:
        return s.get(Announcement, ann_id)


def add_announcement(user_id: int | None) -> Announcement | None:
    """A new card after the last one: the placeholder texts
    (copy.ANNOUNCEMENT_BLANK), shown, no photo. None at the cap
    (MAX_ANNOUNCEMENTS). The count and the next position are read under a
    table lock, so two quick taps (or two editors) never pass the cap
    together nor take one position twice. The lock's mode is self-exclusive
    and lets plain reads through: the landing never waits on it."""
    with session_scope() as s:
        s.execute(sa_text("LOCK TABLE announcements IN SHARE ROW EXCLUSIVE MODE"))
        n, last = s.execute(select(func.count(), func.coalesce(func.max(Announcement.position), 0))
                            .select_from(Announcement)).one()
        if n >= MAX_ANNOUNCEMENTS:
            return None
        a = Announcement(position=last + 1, updated_by=user_id, **copy.ANNOUNCEMENT_BLANK)
        s.add(a)
        s.flush()
        return a


def _announcement_row(s: Session, ann_id: int) -> Announcement:
    """The card, locked for this transaction (a photo replaced while the card
    is deleted must not lose track of a file); LookupError when it is gone."""
    a = s.get(Announcement, ann_id, with_for_update=True)
    if a is None:
        raise LookupError(f"no announcement {ann_id}")
    return a


def delete_announcement(ann_id: int) -> str | None:
    """Delete a card. Returns its photo's file name for the caller to remove
    from storage (the row first, so no page names a file that is gone);
    None when it had none, or was gone already."""
    with session_scope() as s:
        try:
            a = _announcement_row(s, ann_id)
        except LookupError:
            return None
        image = a.image
        s.delete(a)
        return image


def move_announcement(ann_id: int, direction: str, user_id: int | None = None) -> bool:
    """Swap a card with its neighbour in the editor's order, the order the
    landing shows them in (29.10.2026: every card, the hidden too): "gore"
    the one before it, "dolje" the one after. False: no such card, a
    direction that is neither, or none beyond it that way. Under the table
    lock add_announcement takes, so two moves (or a move and an add) never
    read the order half changed. The two positions trade in one flush: the
    unique constraint is deferred to the commit, which sees the swap whole.
    A gap a deleted card left does not matter: the neighbours trade their
    values."""
    if direction not in ("gore", "dolje"):
        return False
    with session_scope() as s:
        s.execute(sa_text("LOCK TABLE announcements IN SHARE ROW EXCLUSIVE MODE"))
        rows = list(s.scalars(select(Announcement).order_by(Announcement.position)))
        i = next((k for k, a in enumerate(rows) if a.id == ann_id), None)
        if i is None:
            return False
        j = i - 1 if direction == "gore" else i + 1
        if not 0 <= j < len(rows):
            return False
        rows[i].position, rows[j].position = rows[j].position, rows[i].position
        rows[i].updated_by = user_id
        return True


def set_announcement_field(ann_id: int, field: str, text: str, user_id: int | None) -> str:
    """Set one text of a card. `field` is its column: tag, title, when_text,
    body or cta. The text is cleaned as copy is (copy.clean) and stored as
    it is, an empty one too (20.10.2026: an emptied text stays empty, as an
    emptied optional slot does; its placeholder, copy.ANNOUNCEMENT_BLANK,
    comes back only when the caller passes it, Zadano). Returns what is
    stored. ValueError: an unknown field, or a text past copy.CAP;
    LookupError: no such card."""
    if field not in copy.ANNOUNCEMENT_BLANK:
        raise ValueError(f"not a text of an announcement: {field!r}")
    cleaned = copy.clean(text)
    if len(cleaned) > copy.CAP:
        raise ValueError(f"{len(cleaned)} characters, at most {copy.CAP}")
    with session_scope() as s:
        a = _announcement_row(s, ann_id)
        setattr(a, field, cleaned)
        a.updated_by = user_id
    return cleaned


def set_announcement_shown(ann_id: int, shown: bool, user_id: int | None = None) -> None:
    """The card's switch: shown to everyone, or on an editor's page only.
    LookupError: no such card."""
    with session_scope() as s:
        a = _announcement_row(s, ann_id)
        a.shown, a.updated_by = shown, user_id


def set_announcement_image(ann_id: int, name: str | None, user_id: int | None = None) -> str | None:
    """Put a stored photo behind a card (its file name), or none. Returns
    the name it held before, for the caller to remove from storage now that
    no row names it. A name that is a path rather than a file is refused
    (ValueError), as copy.image_name refuses one; LookupError: no such card."""
    if name is not None and (not name or len(name) > 128 or "/" in name or "\\" in name or ".." in name):
        raise ValueError(f"not a file name: {name!r}")
    with session_scope() as s:
        a = _announcement_row(s, ann_id)
        old = a.image
        a.image, a.updated_by = name, user_id
        return old


# ---------- the landing's gym cards (#dvorana; models.GymCard) ----------

MAX_GYM_CARDS = 8              # as many as the announcements (20.10.2026)


def gym_cards(all: bool = False) -> list[GymCard]:
    """In position order (creation order): the shown ones, or with all=True
    every one, the hidden too (an editor's page)."""
    with session_scope() as s:
        q = select(GymCard).order_by(GymCard.position)
        return list(s.scalars(q if all else q.where(GymCard.shown)))


def gym_card(card_id: int) -> GymCard | None:
    with session_scope() as s:
        return s.get(GymCard, card_id)


def add_gym_card(user_id: int | None, values: dict | None = None) -> GymCard | None:
    """A new card after the last one: the placeholder texts
    (copy.GYM_CARD_BLANK), shown, standing for no plan. `values` is a
    whole card instead, in the blank's shape plus its plans (one of
    copy.GYM_CARD_EXAMPLES: the demo seed's cards); no route passes it.
    None at the cap (MAX_GYM_CARDS). The count and the next position are
    read under a table lock, as add_announcement reads them: two quick taps
    never pass the cap together nor take one position twice, and the
    landing's plain reads never wait on it."""
    card = dict(copy.GYM_CARD_BLANK if values is None else values)
    for column in ("points", "extra"):                          # a JSON array each, as a list slot's row
        card[column] = copy.dump_items(list(card[column]))
    for column in copy.GYM_CARD_BASE_OF.values():
        card[column] = copy.as_base(card[column])
    with session_scope() as s:
        s.execute(sa_text("LOCK TABLE gym_cards IN SHARE ROW EXCLUSIVE MODE"))
        n, last = s.execute(select(func.count(), func.coalesce(func.max(GymCard.position), 0))
                            .select_from(GymCard)).one()
        if n >= MAX_GYM_CARDS:
            return None
        g = GymCard(position=last + 1, updated_by=user_id, **card)
        s.add(g)
        s.flush()
        return g


def _gym_card_row(s: Session, card_id: int) -> GymCard:
    """The card, locked for this transaction; LookupError when it is gone."""
    g = s.get(GymCard, card_id, with_for_update=True)
    if g is None:
        raise LookupError(f"no gym card {card_id}")
    return g


def delete_gym_card(card_id: int) -> bool:
    """Delete a card. False when it was gone already."""
    with session_scope() as s:
        try:
            g = _gym_card_row(s, card_id)
        except LookupError:
            return False
        s.delete(g)
        return True


def set_gym_card_field(card_id: int, column: str, text: str, user_id: int | None) -> str:
    """Set one text of a card. `column` is where the row keeps it
    (copy.GYM_CARD_COLUMNS: title, lead, price, unit, year_price,
    year_unit, and since 23.11.2026 base_price, base_year_price: the two
    prices' bazna cijena, kept without an "od": copy.as_base). The text is
    cleaned as copy is (copy.clean) and stored as it is, an empty one too (20.10.2026, as an announcement's: its
    placeholder, copy.GYM_CARD_BLANK, comes back only when the caller
    passes it, Zadano). Returns what is stored. ValueError: not such a
    column, or a text past copy.CAP; LookupError: no such card."""
    if column not in copy.GYM_CARD_COLUMNS.values():
        raise ValueError(f"not a text of a gym card: {column!r}")
    cleaned = copy.clean(text)
    if column in copy.GYM_CARD_BASE_OF.values():
        cleaned = copy.as_base(cleaned)
    if len(cleaned) > copy.CAP:
        raise ValueError(f"{len(cleaned)} characters, at most {copy.CAP}")
    with session_scope() as s:
        g = _gym_card_row(s, card_id)
        setattr(g, column, cleaned)
        g.updated_by = user_id
    return cleaned


def set_gym_card_list(card_id: int, column: str, items: list[str], user_id: int | None) -> list[str]:
    """Set one of a card's lists, the whole list: `column` is points (its
    bullets) or extra (its extra lines under them, 20.10.2026), the
    fields copy.GYM_CARD_SLOTS edits as lists. Each item cleaned as copy
    is, the empty ones dropped, stored as a list slot's row is
    (copy.dump_items). An empty list is a card without bullets, or without
    extra lines. Returns what is stored. ValueError: not such a column,
    more than copy.CAP_ITEMS items, or one past copy.CAP; LookupError: no
    such card."""
    if not isinstance(copy.GYM_CARD_SLOTS.get(column), copy.ListSlot):
        raise ValueError(f"not a list of a gym card: {column!r}")
    kept = [t for t in (copy.clean(x) for x in items) if t]
    if len(kept) > copy.CAP_ITEMS or any(len(t) > copy.CAP for t in kept):
        raise ValueError(f"{len(kept)} items, at most {copy.CAP_ITEMS} of {copy.CAP} characters")
    with session_scope() as s:
        g = _gym_card_row(s, card_id)
        setattr(g, column, copy.dump_items(kept))
        g.updated_by = user_id
    return kept


def set_gym_card_buys(card_id: int, plan: str, user_id: int | None = None) -> None:
    """The plan whose payment window the card's button opens (one of
    PAY_PLANS), "" for the contact. LookupError: no such card; ValueError: a
    plan with no window."""
    if plan and plan not in PAY_PLANS:
        raise ValueError(plan)
    with session_scope() as s:
        g = _gym_card_row(s, card_id)
        g.buys, g.updated_by = plan, user_id


def set_gym_card_shown(card_id: int, shown: bool, user_id: int | None = None) -> None:
    """The card's switch: shown to everyone, or on an editor's page only.
    LookupError: no such card."""
    with session_scope() as s:
        g = _gym_card_row(s, card_id)
        g.shown, g.updated_by = shown, user_id


# ---------- the price list's own services (/cjenik; models.PriceItem) ----------

MAX_PRICE_ITEMS = 40           # 1.12.2026: the gym owner's list has eight; a guard against a runaway one


def price_items() -> dict[str, list[PriceItem]]:
    """Every service by its section (each of PRICE_SECTIONS, one with none
    too), in position order."""
    with session_scope() as s:
        out: dict[str, list[PriceItem]] = {section: [] for section in PRICE_SECTIONS}
        for item in s.scalars(select(PriceItem).order_by(PriceItem.position)):
            out[item.section].append(item)
        return out


def price_item(item_id: int) -> PriceItem | None:
    with session_scope() as s:
        return s.get(PriceItem, item_id)


def add_price_item(section: str, user_id: int | None, values: dict | None = None) -> PriceItem | None:
    """A new service at the end of its section: the placeholder texts
    (copy.PRICE_ITEM_BLANK) and today's day before its bazna cijena, the
    day it is first offered (copy.price_item_label). `values` is a whole
    one instead (the demo seed's); no route passes it. None at the cap
    (MAX_PRICE_ITEMS), ValueError for a section that is none. The count and
    the next position are read under a table lock, as add_gym_card reads
    them: two quick taps never pass the cap together nor take one position
    twice, and the page's plain reads never wait on it."""
    if section not in PRICE_SECTIONS:
        raise ValueError(f"not a section of the price list: {section!r}")
    line = {**copy.PRICE_ITEM_BLANK, "base_label": copy.price_item_label(config.today()), **(values or {})}
    line["base_price"] = copy.as_base(line["base_price"])
    with session_scope() as s:
        s.execute(sa_text("LOCK TABLE price_items IN SHARE ROW EXCLUSIVE MODE"))
        n, last = s.execute(select(func.count(), func.coalesce(func.max(PriceItem.position), 0))
                            .select_from(PriceItem)).one()
        if n >= MAX_PRICE_ITEMS:
            return None
        item = PriceItem(section=section, position=last + 1, updated_by=user_id, **line)
        s.add(item)
        s.flush()
        return item


def set_price_item_field(item_id: int, column: str, text: str, user_id: int | None) -> str:
    """Set one text of a service (a key of copy.PRICE_ITEM_SLOTS, its
    column's own name), cleaned as copy is and stored as it is, an empty one
    too; its bazna cijena without an "od" (copy.as_base). Returns what is
    stored. ValueError: not such a column, or a text past
    copy.CAP; LookupError: no such line."""
    if column not in copy.PRICE_ITEM_SLOTS:
        raise ValueError(f"not a text of a price list line: {column!r}")
    cleaned = copy.clean(text)
    if column == "base_price":
        cleaned = copy.as_base(cleaned)
    if len(cleaned) > copy.CAP:
        raise ValueError(f"{len(cleaned)} characters, at most {copy.CAP}")
    with session_scope() as s:
        item = s.get(PriceItem, item_id, with_for_update=True)
        if item is None:
            raise LookupError(f"no price list line {item_id}")
        setattr(item, column, cleaned)
        item.updated_by = user_id
    return cleaned


def delete_price_item(item_id: int) -> str | None:
    """Delete a line: its section, or None when it was gone already."""
    with session_scope() as s:
        item = s.get(PriceItem, item_id, with_for_update=True)
        if item is None:
            return None
        section = item.section
        s.delete(item)
        return section


# ---------- the upitnik's questions (/upitnik; models.UpitnikQuestion) ----------

MAX_UPITNIK_QUESTIONS = 40     # 26.10.2026: room for many more than the fifteen, and a guard against a runaway list

# Every write to the questions' structure (an add, a move, a setting) runs
# under this lock: self-exclusive, so two quick taps or two editors never
# pass the cap together, take one position twice, or hand one role to two
# questions; plain reads (a client's page, the karton) never wait on it.
_QUESTIONS_LOCK = "LOCK TABLE upitnik_questions IN SHARE ROW EXCLUSIVE MODE"


def upitnik_questions(shown: bool = False) -> list[UpitnikQuestion]:
    """In position order: every question (the editor's page, the karton,
    which prints a hidden question's old answers too, and since 27.10.2026
    a client's page as well: upitnik.client_steps, over every row, so a
    hidden question mutes those asked after it), or with shown=True the
    shown rows only."""
    with session_scope() as s:
        q = select(UpitnikQuestion).order_by(UpitnikQuestion.position)
        return list(s.scalars(q.where(UpitnikQuestion.shown) if shown else q))


def upitnik_question(question_id: int) -> UpitnikQuestion | None:
    with session_scope() as s:
        return s.get(UpitnikQuestion, question_id)


def add_upitnik_question(user_id: int | None, values: dict | None = None) -> UpitnikQuestion | None:
    """A new question after the last one: the placeholders
    (copy.UPITNIK_BLANK: a scale in part 2 that scores nothing), shown,
    asked always. `values` is a whole question instead, in the blank's
    shape plus its id, and the question it is asked after with the answer
    that asks it (parent_id, condition: one of
    copy.UPITNIK_DEFAULT_QUESTIONS, the demo seed's, a test's); no
    route passes it. None at the cap (MAX_UPITNIK_QUESTIONS). A question
    that came with its own id moves the id sequence past every id there,
    never back: an id is an answer's key (q<id>), so a new question never
    takes one an old answer may hold."""
    q = dict(copy.UPITNIK_BLANK if values is None else values)
    q["options"] = copy.dump_items(list(q.get("options", ())))
    with session_scope() as s:
        s.execute(sa_text(_QUESTIONS_LOCK))
        n, last = s.execute(select(func.count(), func.coalesce(func.max(UpitnikQuestion.position), 0))
                            .select_from(UpitnikQuestion)).one()
        if n >= MAX_UPITNIK_QUESTIONS:
            return None
        row = UpitnikQuestion(position=last + 1, updated_by=user_id, **q)
        s.add(row)
        s.flush()
        if "id" in q:
            seq = "pg_get_serial_sequence('upitnik_questions', 'id')"
            s.execute(sa_text(f"SELECT setval({seq}, GREATEST((SELECT max(id) FROM upitnik_questions), "
                              f"COALESCE(pg_sequence_last_value({seq}::regclass), 1)))"))
        return row


def _question_row(s: Session, question_id: int) -> UpitnikQuestion:
    """The question, locked for this transaction; LookupError when it is gone."""
    q = s.get(UpitnikQuestion, question_id, with_for_update=True)
    if q is None:
        raise LookupError(f"no upitnik question {question_id}")
    return q


def delete_upitnik_question(question_id: int) -> bool:
    """Delete a question. The answers clients gave it stay as they are
    (the karton prints them under "(pitanje uklonjeno)"), and its id is
    never given again. The questions asked after it are asked always from
    then on (the foreign key nulls their parent_id; their condition stays,
    so the editor's line can say why). False when it was gone already."""
    with session_scope() as s:
        try:
            q = _question_row(s, question_id)
        except LookupError:
            return False
        s.delete(q)
        return True


def move_upitnik_question(question_id: int, direction: str, user_id: int | None = None) -> bool:
    """Swap a question with its neighbour in the editor's order (every
    question, the hidden too): "gore" the one before it, "dolje" the one
    after. False: no such question, a direction that is neither, or none
    beyond it that way. ValueError, with the editor's sentence, when the
    swap would put a question before the one it is asked after (27.10.2026:
    its condition needs that answer first). The two positions trade in one
    flush: the unique constraint is deferred to the commit, which sees the
    swap whole."""
    if direction not in ("gore", "dolje"):
        return False
    with session_scope() as s:
        s.execute(sa_text(_QUESTIONS_LOCK))
        rows = list(s.scalars(select(UpitnikQuestion).order_by(UpitnikQuestion.position)))
        i = next((k for k, r in enumerate(rows) if r.id == question_id), None)
        if i is None:
            return False
        j = i - 1 if direction == "gore" else i + 1
        if not 0 <= j < len(rows):
            return False
        upper, lower = rows[min(i, j)], rows[max(i, j)]
        if lower.parent_id == upper.id:
            raise ValueError("Potpitanje ne može ići ispred svog pitanja.")
        rows[i].position, rows[j].position = rows[j].position, rows[i].position
        rows[i].updated_by = user_id
        return True


def set_upitnik_question(question_id: int, changes: dict[str, str], user_id: int | None) -> UpitnikQuestion:
    """Change a question's settings: part, kind, scoring, role, shown and
    since 3.12.2026 audience (whom it is asked), as
    an editor posts them (texts; qmt.upitnik.settings checks them and
    raises ValueError with the sentence he reads), and since 27.10.2026
    when it is asked: parent_id and condition, posted together, the
    question it is asked after and the answer that asks it, both empty for
    always (qmt.upitnik.condition checks them against every question as
    they stand under the lock). Taking a role another question holds takes
    it from that one (one pain question, one injuries question: the role's
    unique index). Becoming a choice or a multi with fewer than
    upitnik.MIN_OPTIONS options fills them up with the placeholders
    (copy.UPITNIK_BLANK), so a client always has two to choose from; a
    change of kind keeps every text, its options included, and every
    answer, and leaves the questions asked after this one as they are: a
    condition its new kind cannot meet asks them always, and the editor's
    line says so (qmt.upitnik.steps). Returns the row as stored;
    LookupError: no such question."""
    pair = {key: changes[key] for key in ("parent_id", "condition") if key in changes}
    rest = {key: value for key, value in changes.items() if key not in pair}
    with session_scope() as s:
        s.execute(sa_text(_QUESTIONS_LOCK))
        q = _question_row(s, question_id)
        if pair:
            rows = list(s.scalars(select(UpitnikQuestion).order_by(UpitnikQuestion.position)))
            q.parent_id, q.condition = upitnik.condition(question_id, pair.get("parent_id", ""),
                                                         pair.get("condition", ""), rows)
            if not rest:
                q.updated_by = user_id
                return q
        new = upitnik.settings({"part": q.part, "kind": q.kind, "scoring": q.scoring, "role": q.role,
                                "shown": q.shown, "audience": q.audience}, rest)
        if new["role"] and new["role"] != q.role:
            for other in s.scalars(select(UpitnikQuestion).where(UpitnikQuestion.role == new["role"],
                                                                 UpitnikQuestion.id != question_id)):
                other.role, other.updated_by = "", user_id
            s.flush()                               # the role leaves the other row before it lands on this one
        if new["kind"] in upitnik.OPTION_KINDS and len(q.option_items) < upitnik.MIN_OPTIONS:
            items = q.option_items
            for placeholder in copy.UPITNIK_BLANK["options"]:
                if len(items) < upitnik.MIN_OPTIONS and placeholder not in items:
                    items.append(placeholder)
            q.options = copy.dump_items(items)
        q.part, q.kind, q.scoring, q.role, q.shown, q.audience = (new["part"], new["kind"], new["scoring"], new["role"],
                                                                  new["shown"], new["audience"])
        q.updated_by = user_id
        return q


def set_upitnik_question_field(question_id: int, column: str, text: str, user_id: int | None) -> str:
    """Set one text of a question. `column` is where the row keeps it
    (copy.UPITNIK_QUESTION_COLUMNS: text, low, high). The
    text is cleaned as copy is (copy.clean) and stored as it is, an empty
    one too (an emptied text stays empty, as a gym card's: the placeholder,
    copy.UPITNIK_BLANK, comes back only when the caller passes it, Zadano).
    Returns what is stored. ValueError: not such a column, or a text past
    copy.CAP; LookupError: no such question."""
    if column not in copy.UPITNIK_QUESTION_COLUMNS.values():
        raise ValueError(f"not a text of a question: {column!r}")
    cleaned = copy.clean(text)
    if len(cleaned) > copy.CAP:
        raise ValueError(f"{len(cleaned)} characters, at most {copy.CAP}")
    with session_scope() as s:
        q = _question_row(s, question_id)
        setattr(q, column, cleaned)
        q.updated_by = user_id
    return cleaned


def set_upitnik_question_options(question_id: int, items: list[str], user_id: int | None,
                                 renamed: tuple[str, str] | None = None) -> list[str]:
    """Set a question's options, the whole list: each cleaned as copy is,
    the empty ones dropped, stored as a list slot's row is
    (copy.dump_items). Returns what is stored. ValueError: more than
    copy.CAP_ITEMS options, or one past copy.CAP (the route keeps two at
    least: app.py); LookupError: no such question.

    `renamed` (old text, new text) says the editor re-worded one option in
    place (27.10.2026): on a choice or a multi, the questions asked after
    this one at the old text are asked at the new one from then on, in the
    same transaction, under the questions' lock, so a condition never
    names an option that is gone. Not when the old text is still among the
    options (another option said the same), nor when the new one is past
    upitnik.CONDITION_MAX, the column: that condition stays as it was, and
    the editor's line says it no longer holds. An option removed carries
    nothing (its conditions are let go, the same line)."""
    kept = [t for t in (copy.clean(x) for x in items) if t]
    if len(kept) > copy.CAP_ITEMS or any(len(t) > copy.CAP for t in kept):
        raise ValueError(f"{len(kept)} items, at most {copy.CAP_ITEMS} of {copy.CAP} characters")
    with session_scope() as s:
        if renamed is not None:
            s.execute(sa_text(_QUESTIONS_LOCK))
        q = _question_row(s, question_id)
        q.options, q.updated_by = copy.dump_items(kept), user_id
        if renamed is not None and q.kind in upitnik.OPTION_KINDS:
            old, new = renamed
            if old != new and old not in kept and new in kept and len(new) <= upitnik.CONDITION_MAX:
                for child in s.scalars(select(UpitnikQuestion).where(UpitnikQuestion.parent_id == question_id,
                                                                     UpitnikQuestion.condition == old)):
                    child.condition, child.updated_by = new, user_id
    return kept


# ---------- the roles (15.12.2026) ----------
#
# Four levels (the owner: "I … am the owner and the highest in the hierarchy
# on the app. Then comes Amir who is the admin, then a trainer i.e. a member
# of the staff and then finally the users"): the owner by his email
# (config.OWNER_EMAIL, never a column), an admin (is_trainer and is_admin),
# a Trener (is_trainer alone), a member. Each change is ONE UPDATE that
# writes the flags the rule needs together (an admin is always staff,
# ck_users_admin_staff: staff taken away takes the admin's rights with it,
# the admin's given gives staff), so two changes at once leave the row as
# the later one says and never break the rule; an admin's own change
# carries what he may change in the same statement's WHERE (neither an
# admin, nor the owner, nor himself), so an account made an admin meanwhile
# is not his to change. Locks: the account's row alone (a guarded UPDATE).

def _set_role(where: list, values: dict) -> bool:
    """The roles' one UPDATE: True when a row matched `where` (and so took
    `values`)."""
    with session_scope() as s:
        return s.execute(sa_update(User).where(*where).values(**values)).rowcount == 1


def _changeable_by_admin(admin_id: int) -> list:
    """What an admin may change of an account's role (15.12.2026): one
    that is neither an admin, nor the owner, nor his own."""
    rule = [~User.is_admin, User.id != admin_id]
    if config.OWNER_EMAIL:
        rule.append(func.lower(func.trim(User.email)) != config.OWNER_EMAIL)
    return rule


def set_trainer_id(user_id: int, is_trainer: bool, by_admin: int | None = None) -> bool:
    """Staff's role on or off (POST /korisnici/{id}/trainer): on keeps the
    admin's rights an account holds, off takes them too. `by_admin`: the
    admin (not the owner) who asks, who may change only an account that is
    neither an admin, nor the owner, nor his own, asked in the statement
    itself. True when the account took it; False for no such account, or
    one not his. One UPDATE, its row alone."""
    values = {"is_trainer": True} if is_trainer else {"is_trainer": False, "is_admin": False}
    rule = _changeable_by_admin(by_admin) if by_admin is not None else []
    return _set_role([User.id == user_id, *rule], values)


def set_admin_id(user_id: int, is_admin: bool) -> bool:
    """The admin's rights on or off (POST /korisnici/{id}/admin, the
    owner's): on makes the account staff too, off leaves it staff, a
    Trener. True when the account is there. One UPDATE, its row alone."""
    values = {"is_trainer": True, "is_admin": True} if is_admin else {"is_admin": False}
    return _set_role([User.id == user_id], values)


def set_trainer(email: str, on: bool = True, admin: bool = False) -> bool:
    """Out-of-band grant (scripts/make_trainer.py, the tests — no route
    calls this): staff on or off, as set_trainer_id has it; with `admin`
    the admin's rights on or off instead, as set_admin_id has them
    (15.12.2026). False for no such account."""
    with session_scope() as s:
        uid = s.scalar(select(User.id).where(func.lower(User.email) == email.strip().lower()))
    if uid is None:
        return False
    return set_admin_id(uid, on) if admin else set_trainer_id(uid, on)


# ---------- timetable ----------

def _kind_order(column):
    """Termini of one hour in one order, SESSION_KINDS' (30.11.2026): a
    group and a reformer run side by side, and by the time alone the two
    traded places from hour to hour, as the rows happened to be read."""
    return case({kind: i for i, kind in enumerate(SESSION_KINDS)}, value=column, else_=len(SESSION_KINDS))


# The group's size as a statement reads it beside its rows, no read of its own
_GROUP_SIZE_SQL = func.coalesce(select(GymSettings.group_size).where(GymSettings.id == 1).scalar_subquery(), GROUP_SIZE)


def own_places(kind: str, capacity: int | None) -> int | None:
    """The places a weekly slot or a termin of `kind` keeps for itself:
    none for a group, whatever it was given (the one size, models.GROUP_SIZE;
    the owner, 1.12.2026: no exceptions)."""
    return None if kind == GROUP_KIND else capacity


def places(row: SessionTemplate | TrainingSession, group: int) -> int:
    """How many a termin (or a weekly slot's termini) takes: its own places,
    or with none the group's size `group` (group_size())."""
    return group if row.capacity is None else row.capacity


def group_size() -> int:
    """How many a group termin takes (models.GymSettings): the one reading
    of it for the pages and their texts ({grupa})."""
    with session_scope() as s:
        return _group_size(s)


def _group_size(s: Session, share: bool = False) -> int:
    """The same inside a transaction. `share` holds the row FOR SHARE until
    it ends, as every booking of a group termin does (_refusal): bookings
    never wait on each other, but a change of the size waits for the ones
    under way and the ones after it read the new size."""
    q = select(GymSettings.group_size).where(GymSettings.id == 1)
    size = s.scalar(q.with_for_update(read=True) if share else q)
    return GROUP_SIZE if size is None else size


def set_group_size(size: int, user_id: int | None) -> tuple[int, int]:
    """Set how many a group termin takes, for every group termin that has
    not started, with or without bookings. Nobody loses a booking: a termin
    holding more than the new size is full until enough of them cancel. A
    termin that has started keeps the size it had, written on its own row
    now, so what was held never changes. Returns (the size before, how many
    coming termini hold more than the new one). ValueError past
    GROUP_MIN … GROUP_MAX.

    Locks, in book()'s order (a termin's row, then the group's size): the
    started termini's rows first, in starts_at order, then the size's row,
    which waits for the bookings that hold it (_group_size's share). So a
    booking is counted against the size it read, and one that comes after
    the change against the new one, and neither ever waits on the other in
    a circle. Two changes at once: the second reads the first's size as the
    one before."""
    if not GROUP_MIN <= size <= GROUP_MAX:
        raise ValueError(f"Veličina grupe je od {GROUP_MIN} do {GROUP_MAX} mjesta.")
    now = datetime.now(config.TZ)
    with session_scope() as s:
        s.execute(pg_insert(GymSettings).values(id=1, group_size=GROUP_SIZE).on_conflict_do_nothing())
        started = list(s.scalars(
            select(TrainingSession.id)
            .where(TrainingSession.kind == GROUP_KIND, TrainingSession.capacity.is_(None), TrainingSession.starts_at <= now)
            .order_by(TrainingSession.starts_at, TrainingSession.id).with_for_update()))
        row = s.scalar(select(GymSettings).where(GymSettings.id == 1).with_for_update())
        before = row.group_size
        if size != before:
            if started:
                s.execute(sa_update(TrainingSession).where(TrainingSession.id.in_(started)).values(capacity=before))
            row.group_size, row.updated_by = size, user_id
            s.flush()
        taken = select(func.count()).select_from(Booking).where(Booking.session_id == TrainingSession.id).scalar_subquery()
        over = s.scalar(select(func.count()).select_from(TrainingSession).where(
            TrainingSession.kind == GROUP_KIND, TrainingSession.starts_at > now, ~TrainingSession.canceled, taken > size))
        return before, over


def list_templates() -> list[SessionTemplate]:
    with session_scope() as s:
        return list(s.scalars(
            select(SessionTemplate).order_by(SessionTemplate.weekday, SessionTemplate.start_min,
                                             _kind_order(SessionTemplate.kind), SessionTemplate.id)
        ).all())


def add_template(title: str, weekday: int, start_min: int, duration_min: int,
                 capacity: int | None, note: str | None, kind: str = "grupni") -> int:
    """A new weekly slot; a group's keeps no places of its own (own_places)."""
    with session_scope() as s:
        t = SessionTemplate(title=title, kind=kind, weekday=weekday, start_min=start_min,
                            duration_min=duration_min, capacity=own_places(kind, capacity), note=note)
        s.add(t)
        s.flush()
        return t.id


def get_template(template_id: int) -> SessionTemplate | None:
    with session_scope() as s:
        return s.get(SessionTemplate, template_id)


def _prune_future_unbooked(s, template_id: int) -> None:
    """Remove this template's future sessions nobody has booked.

    Editing/deleting a template must not silently rewrite history (past sessions
    stay) nor yank sessions people already booked (those stay too — the trainer
    cancels them explicitly if needed). Unbooked future ones are just cache, and
    lazy materialization recreates them from the template's new values.

    Never a cancelled one (29.11.2026): its row is what keeps that date
    cancelled (uq_session_template_start: a week view materializes nothing
    where one stands), so pruning it brought the termin back, live, at the
    next week view.

    Two statements (29.11.2026): the template's future sessions are locked
    FOR UPDATE first, then the ones with no booking deleted. book() holds the
    row of the session it books while its insert is not yet committed, so
    the lock waits for it and the DELETE, a statement of its own, sees that
    booking. One DELETE … NOT IN (SELECT …) read the bookings as it began,
    waited for the row, then deleted it, the cascade taking the fresh
    booking with it. In starts_at order, the order book_series() locks a
    template's dates in (unique per template), so an edit and a series never
    wait on each other in a circle.
    """
    now = datetime.now(config.TZ)
    future = (TrainingSession.template_id == template_id, TrainingSession.starts_at > now)
    s.scalars(select(TrainingSession.id).where(*future)
              .order_by(TrainingSession.starts_at, TrainingSession.id).with_for_update()).all()
    s.execute(sa_delete(TrainingSession).where(
        *future, ~TrainingSession.canceled,
        ~select(Booking.id).where(Booking.session_id == TrainingSession.id).exists(),
    ))


def update_template(template_id: int, title: str, weekday: int, start_min: int,
                    duration_min: int, capacity: int | None, note: str | None,
                    kind: str = "grupni") -> bool:
    """An edited weekly slot; a group's keeps no places of its own
    (own_places), so one that becomes a group gives its number up."""
    with session_scope() as s:
        t = s.get(SessionTemplate, template_id)
        if t is None:
            return False
        t.title, t.weekday, t.start_min = title, weekday, start_min
        t.duration_min, t.capacity, t.note, t.kind = duration_min, own_places(kind, capacity), note, kind
        _prune_future_unbooked(s, template_id)
        return True


# The weekly slots' table, locked before any slot's termini (17.12.2026): a
# deletion and a save of the grid take it in this mode, which conflicts with
# itself and with a slot's add or edit (their own write's ROW EXCLUSIVE; an
# edit flushes before its prune), never with a week's materialization (it
# reads the slots). Two writers wait for each other at the table, never on
# each other's termini in a circle.
_SLOTS_LOCK = "LOCK TABLE session_templates IN SHARE ROW EXCLUSIVE MODE"


def _remove_slot(s, t: SessionTemplate, now: datetime) -> int:
    """A weekly slot out of the timetable ("Ukloni za svaki tjedan", a
    closed hour of the grid): its future termini nobody booked go
    (_prune_future_unbooked: the booked, the removed and the past stay),
    then its row (the termini that stay lose their link to it, template_id
    NULL: ondelete SET NULL). Returns how many of its termini after `now`
    stay booked and not removed, counted under the prune's locks."""
    _prune_future_unbooked(s, t.id)
    kept = s.scalar(select(func.count()).select_from(TrainingSession).where(
        TrainingSession.template_id == t.id, TrainingSession.starts_at > now, ~TrainingSession.canceled))
    s.delete(t)
    return kept


def delete_template(template_id: int) -> bool:
    """"Ukloni za svaki tjedan" (_remove_slot); False for no such slot.

    Locks: the table first (since 17.12.2026, _SLOTS_LOCK), then
    the slot's future termini (FOR UPDATE in starts_at order), then its row.
    Until then the table's lock came with the row's deletion, after the
    termini, the other way round from a save of the grid that closes the
    same hour (set_weekly_hours): the two could wait on each other."""
    with session_scope() as s:
        s.execute(sa_text(_SLOTS_LOCK))
        t = s.get(SessionTemplate, template_id)
        if t is None:
            return False
        _remove_slot(s, t, datetime.now(config.TZ))
        return True


# ---------- the weekly timetable's grid (17.12.2026) ----------
#
# The owner (17.12.2026): "Can we make this editing of the raspored user
# friendly in the sense that not every termin has to be entered manually but
# I choose "tip termina" on the raspored, go to edit mode and then I can see
# every hourly time slot which is not yet selected as open and then he can
# change the template just by clicking to activate or not activate a certain
# timeslot. Similar for all other "tip termina". If there is a special kind
# of training which is longer or shorter than 60 minutes. He can still add
# it via the +Termin"; and the same day "Dont put the grid on weekends
# please". A kind's grid is its plain weekly slots: Monday to Friday, 60
# minutes, on the hour, one cell each, (weekday, hour). Every other slot of
# the kind (another length, another minute, a Saturday or a Sunday) is no
# cell: the page lists it under the grid and its own form edits it.
# "Pauziraj" went that day (the owner: "I would remove the "pauziraj" option
# completely, this just makes things complicated"); session_templates.active
# stays, for the release before this one runs on the database (DEPLOY.md's
# rollback): a paused slot still makes no termini and is no open cell, and
# opening its cell runs it again.

GRID_DAYS, GRID_MINUTES = 5, 60                   # Monday to Friday; a cell is an hour
WEEKEND_REFUSAL = ("Subota i nedjelja nisu u tjednoj mreži: termin za vikend dodaj s „Dodaj custom termin”, "
                   "Svaki tjedan.")
CELL_REFUSAL = "Neispravan sat tjednog rasporeda: ništa nije promijenjeno."


def grid_cell(t: SessionTemplate) -> tuple[int, int] | None:
    """A weekly slot's cell in its kind's grid, (weekday, hour), or None
    for a slot that is no cell: another length, another minute, a
    Saturday's or a Sunday's."""
    if t.weekday < GRID_DAYS and t.duration_min == GRID_MINUTES and t.start_min % 60 == 0:
        return t.weekday, t.start_min // 60
    return None


class WeeklyHours(NamedTuple):
    """A kind's weekly timetable as its grid draws it (weekly_hours): each
    open cell, (weekday, hour), with how many of its termini ahead hold a
    booking and are not removed (a closing keeps those, so the page asks
    first with their number); and its running slots that are no cell, by
    day and time."""

    open: dict[tuple[int, int], int]
    custom: list[SessionTemplate]


def weekly_hours(kind: str, now: datetime | None = None) -> WeeklyHours:
    """The grid of `kind` (the edit mode of the admin's raspored): its
    running slots, the plain ones as open cells, the rest listed. Two
    statements, the slots and their booked termini ahead."""
    now = now or datetime.now(config.TZ)
    with session_scope() as s:
        slots = list(s.scalars(select(SessionTemplate).where(SessionTemplate.kind == kind, SessionTemplate.active)
                               .order_by(SessionTemplate.weekday, SessionTemplate.start_min, SessionTemplate.id)))
        booked = dict(s.execute(
            select(TrainingSession.template_id, func.count(TrainingSession.id))
            .where(TrainingSession.template_id.in_([t.id for t in slots]), TrainingSession.starts_at > now,
                   ~TrainingSession.canceled, select(Booking.id).where(Booking.session_id == TrainingSession.id).exists())
            .group_by(TrainingSession.template_id)).all()) if slots else {}
    opened: dict[tuple[int, int], int] = {}
    custom = []
    for t in slots:
        cell = grid_cell(t)
        if cell is None:
            custom.append(t)
        else:
            opened[cell] = opened.get(cell, 0) + booked.get(t.id, 0)
    return WeeklyHours(opened, custom)


def _most(slots: list[SessionTemplate], value):
    """The value most of `slots` carry, a tie the oldest slot's (`slots`
    oldest first); None for no slot."""
    counts: dict = {}
    for t in slots:
        counts[value(t)] = counts.get(value(t), 0) + 1
    if not counts:
        return None
    top = max(counts.values())
    return next(value(t) for t in slots if counts[value(t)] == top)


class WeeklyChange(NamedTuple):
    """What a save of a kind's grid did (set_weekly_hours): how many cells
    it opened and how many it closed (a mark another account answered
    first counts in neither), and how many termini ahead of the closed ones
    stay, booked and not removed."""

    opened: int
    closed: int
    kept: int


def set_weekly_hours(kind: str, opening, closing) -> WeeklyChange:
    """A save of `kind`'s grid: the cells (weekday, hour) to open and the
    ones to close, the marks staff made, never the whole grid (a page drawn
    before another account's save must not undo it). In ONE transaction,
    for that kind's plain slots alone:

    - a cell to open with no slot gets a new weekly slot of 60 minutes, its
      title the one most of the kind's running slots carry (a tie: the
      oldest slot's; none, PLAN_LABELS), its places the number most of them
      carry (none: 1), a group's none (the one size: own_places), no note;
      a cell that holds a paused slot gets it running again instead;
    - a cell to close: each running slot in it goes as "Ukloni za svaki
      tjedan" takes one (_remove_slot: its future termini nobody booked go,
      the booked, the removed and the past stay);
    - a cell to open that is open, or to close that is closed (another
      account was first), is skipped.

    ValueError with staff's sentence, nothing written: a Saturday or a
    Sunday (WEEKEND_REFUSAL: the grid's days are five), a cell that is no
    weekday's hour, one marked both ways, a kind that is none (CELL_REFUSAL).

    Locks: the table session_templates first (_SLOTS_LOCK, SHARE
    ROW EXCLUSIVE, which no other save, slot's add, edit or deletion shares,
    while a week's materialization, which only reads the slots, never waits
    on it): a second save waits there for the first to commit and then reads
    what it wrote, so two saves at once never make two slots for one cell.
    Then each closing slot's future termini (FOR UPDATE in starts_at order,
    _prune_future_unbooked), then its row. A table's lock before its rows."""
    opening, closing = set(opening), set(closing)
    marks = opening | closing
    if any(weekday in (5, 6) for weekday, _ in marks):
        raise ValueError(WEEKEND_REFUSAL)
    if (kind not in SESSION_KINDS or opening & closing
            or any(not (0 <= weekday < GRID_DAYS and 0 <= hour <= 23) for weekday, hour in marks)):
        raise ValueError(CELL_REFUSAL)
    now = datetime.now(config.TZ)
    with session_scope() as s:
        s.execute(sa_text(_SLOTS_LOCK))
        slots = list(s.scalars(select(SessionTemplate).where(SessionTemplate.kind == kind)
                               .order_by(SessionTemplate.created_at, SessionTemplate.id)))
        running = [t for t in slots if t.active]
        title = _most(running, lambda t: t.title) or PLAN_LABELS[kind]
        places = None if kind == GROUP_KIND else (_most(running, lambda t: t.capacity) or 1)
        cells: dict[tuple[int, int], list[SessionTemplate]] = {}
        for t in slots:
            cell = grid_cell(t)
            if cell is not None:
                cells.setdefault(cell, []).append(t)
        closed = kept = 0
        for cell in sorted(closing):
            gone = [t for t in cells.get(cell, ()) if t.active]
            for t in gone:
                kept += _remove_slot(s, t, now)
            closed += bool(gone)
        opened = 0
        for weekday, hour in sorted(opening):
            here = cells.get((weekday, hour), [])
            if any(t.active for t in here):
                continue
            if here:
                here[0].active = True                      # a paused one, the oldest: running again
            else:
                s.add(SessionTemplate(title=title, kind=kind, weekday=weekday, start_min=hour * 60,
                                      duration_min=GRID_MINUTES, capacity=own_places(kind, places), note=None))
            opened += 1
        return WeeklyChange(opened, closed, kept)


def _materialize(s, t: SessionTemplate, day: date) -> datetime:
    """Template `t`'s session on `day`, inserted unless it already exists;
    returns its starts_at. ON CONFLICT DO NOTHING against
    uq_session_template_start, so concurrent week views (and series) cannot
    double-create. Week views and book_series() share this statement, so a
    series creates exactly the session a week view would."""
    starts = datetime(day.year, day.month, day.day,
                      t.start_min // 60, t.start_min % 60, tzinfo=config.TZ)
    s.execute(
        pg_insert(TrainingSession).values(
            template_id=t.id, title=t.title, kind=t.kind, starts_at=starts,
            duration_min=t.duration_min, capacity=t.capacity,
        ).on_conflict_do_nothing(constraint="uq_session_template_start")
    )
    return starts


def _materialized(work) -> None:
    """A materialization (`work`, what it does with a session) in its own
    transaction, and once more when a weekly slot it read went meanwhile
    (17.12.2026). A slot removed between the reading of the slots and the
    insert of one of its termini fails that insert on the termin's link to
    it (an IntegrityError, the whole statement gone): a member's raspored
    answered with an error at the moment staff closed an hour. That moment
    was a rare "Obriši stavku" until an hour could be closed with a tap
    (set_weekly_hours). The second run reads the slots as they then are; a
    second failure is raised, as the first was until now."""
    for last in (False, True):
        try:
            with session_scope() as s:
                work(s)
            return
        except IntegrityError:
            if last:
                raise


def materialize_week(monday) -> None:
    """Ensure every active template has a concrete session in the given week.

    Runs on every week view. Safe under concurrency: the INSERT is
    ON CONFLICT DO NOTHING against uq_session_template_start, so two requests
    materializing the same week cannot double-create. Only the weeks of the
    booking window (booking_window: this week and BOOKING_WEEKS - 1 more): a
    termin further ahead could not be booked yet.
    """
    this_monday, last_day = booking_window(config.today())
    if monday < this_monday or monday > last_day - timedelta(days=6):
        # Past weeks render whatever exists; fabricating "history" or letting a
        # client mint unbounded rows by walking ?week= is not materialization's job.
        return

    def work(s) -> None:
        templates = s.scalars(select(SessionTemplate).where(SessionTemplate.active)
                              .order_by(SessionTemplate.id)).all()  # stable order: no deadlocks
        for t in templates:
            _materialize(s, t, monday + timedelta(days=t.weekday))

    _materialized(work)         # once more if a slot went meanwhile (17.12.2026)


def materialize_weeks(mondays) -> None:
    """materialize_week for several weeks at once (5.12.2026: the month view,
    since that day the raspored's first page, the owner: "on raspored the
    monthly view like this is the default view opened"): the window's
    weeks among `mondays`, every active template's session in each, in ONE
    INSERT … ON CONFLICT DO NOTHING (a week's view is one statement a
    template; a month's would be four or five times that, on every open).
    Its rows go in by (template, start), the order the week's single
    inserts keep, so a week view and a month view at once wait on each
    other, never deadlock."""
    this_monday, last_day = booking_window(config.today())
    weeks = sorted({m for m in mondays if this_monday <= m <= last_day - timedelta(days=6)})
    if not weeks:
        return

    def work(s) -> None:
        templates = s.scalars(select(SessionTemplate).where(SessionTemplate.active)
                              .order_by(SessionTemplate.id)).all()
        rows = []
        for t in templates:
            for monday in weeks:
                day = monday + timedelta(days=t.weekday)
                rows.append({"template_id": t.id, "title": t.title, "kind": t.kind, "duration_min": t.duration_min,
                             "capacity": t.capacity, "starts_at": datetime(day.year, day.month, day.day, t.start_min // 60,
                                                                          t.start_min % 60, tzinfo=config.TZ)})
        if rows:
            s.execute(pg_insert(TrainingSession).values(rows).on_conflict_do_nothing(constraint="uq_session_template_start"))

    _materialized(work)         # once more if a slot went meanwhile (17.12.2026)


def sessions_between(start: datetime, end: datetime, now: datetime | None = None) -> list[dict]:
    """Sessions in [start, end) with booking counts and how many each takes
    (`places`: its own, or the group's size, read in the same statement),
    oldest first, those of one hour in _kind_order. `closed`
    is is_closed() at `now` (the page's own moment, so a row and the page
    around it agree; the current time when none is given)."""
    now = now or datetime.now(config.TZ)
    with session_scope() as s:
        rows = s.execute(
            select(TrainingSession, func.count(Booking.id), _GROUP_SIZE_SQL)
            .join(Booking, Booking.session_id == TrainingSession.id, isouter=True)
            .where(TrainingSession.starts_at >= start, TrainingSession.starts_at < end)
            .group_by(TrainingSession.id)
            .order_by(TrainingSession.starts_at, _kind_order(TrainingSession.kind), TrainingSession.id)
        ).all()
        return [{"session": sess, "booked": n, "places": places(sess, group), "closed": is_closed(sess, n, now)}
                for sess, n, group in rows]


def user_booking_ids(user_id: int, session_ids: list[int]) -> set[int]:
    if not session_ids:
        return set()
    with session_scope() as s:
        return set(s.scalars(
            select(Booking.session_id)
            .where(Booking.user_id == user_id, Booking.session_id.in_(session_ids))
        ).all())


def add_oneoff_session(title: str, starts_at: datetime, duration_min: int,
                       capacity: int | None, note: str | None, kind: str = "grupni") -> int:
    """A termin outside the weekly timetable; a group's takes the one size
    like every other (own_places)."""
    with session_scope() as s:
        sess = TrainingSession(title=title, kind=kind, starts_at=starts_at,
                               duration_min=duration_min, capacity=own_places(kind, capacity), note=note)
        s.add(sess)
        s.flush()
        return sess.id


# ---------- a termin removed for one date, a day closed (15.12.2026) ----------
#
# The owner (15.12.2026): "We need to allow the change of the fixed template
# week by week. For example, an option to remove certain training slots only
# for that particular week"; of the members who hold one, "Yes,
# notification"; and "Zatvori cijeli dan" for holidays. The flag is the one
# staff's "Otkaži termin" always set (TrainingSession.canceled, "ukloni" in
# the admin's words since this day): a removed termin's row is what keeps its
# date removed (_prune_future_unbooked never deletes one, a week's
# materialization never makes another where it stands). Who is told is
# decided here, in the write: app.py tells the members this returns, after
# its answer (reminders.tell_changed), so two staff at once tell each member
# once.

class Removed(NamedTuple):
    """What a removal or a restore changed (set_session_canceled,
    set_day_removed): the ids of the termini whose flag it turned, and the
    members to tell, each with his termini among them that had not begun,
    {member's id: [(the termin's id, its title, its start)]}, by start."""

    changed: list[int]
    told: dict[int, list[tuple[int, str, datetime]]]


def _set_removed(s: Session, ids: list[int], removed: bool, now: datetime, ahead_only: bool) -> Removed:
    """Turn the termini `ids` removed (or back), each only while its flag is
    still the other way, with `ahead_only` only one that has not begun (a
    day: what began that day stays as it was); then whose bookings the
    changed ones that had not begun hold ("Not for a termin that has already
    begun": nobody is told of one).

    Locks: the termini's rows FOR UPDATE in (starts_at, id) order, the order
    book_series and _prune_future_unbooked lock a template's dates in, then
    one guarded UPDATE. A booking at that moment holds its termin's row
    (book()): it goes in first and its member is told, or it waits and
    meets a removed termin ("otkazan"). Two staff removing (or closing a day)
    at once: the second waits on the rows, then its UPDATE finds no flag left
    to turn, so it tells nobody; each member is told once."""
    if not ids:
        return Removed([], {})
    s.execute(select(TrainingSession.id).where(TrainingSession.id.in_(ids))
              .order_by(TrainingSession.starts_at, TrainingSession.id).with_for_update()).all()
    which = [TrainingSession.id.in_(ids), TrainingSession.canceled.is_(not removed)]
    if ahead_only:
        which.append(TrainingSession.starts_at > now)
    turned = sorted(s.execute(sa_update(TrainingSession).where(*which).values(canceled=removed)
                              .returning(TrainingSession.id, TrainingSession.title, TrainingSession.starts_at)
                              .execution_options(synchronize_session=False)).all(),
                    key=lambda r: (r.starts_at, r.id))
    ahead = {r.id: (r.id, r.title, r.starts_at) for r in turned if r.starts_at > now}
    told: dict[int, list[tuple[int, str, datetime]]] = {}
    if ahead:
        for uid, sid in s.execute(select(Booking.user_id, Booking.session_id)
                                  .where(Booking.session_id.in_(list(ahead))).order_by(Booking.user_id)).all():
            told.setdefault(uid, []).append(ahead[sid])
        for termini in told.values():
            termini.sort(key=lambda t: (t[2], t[0]))
    return Removed([r.id for r in turned], told)


def set_session_canceled(session_id: int, canceled: bool) -> Removed:
    """Remove one termin for its date ("Ukloni samo ovaj termin", `canceled`
    True) or bring it back ("Vrati termin"): what changed and whom to tell
    (_set_removed: its locks; a termin that has begun changes but tells
    nobody). The same flag as ever: a member who holds it sees it crossed out
    and may drop it; no other member sees it (app._termini_days); his Google
    calendar follows (gcal_sync.soon_holders). Nothing for a termin that is
    not there."""
    now = datetime.now(config.TZ)
    with session_scope() as s:
        return _set_removed(s, [session_id], canceled, now, ahead_only=False)


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """A Zagreb day's first moment and the next day's (a day 23 or 25 hours
    long at the clock's changes)."""
    start = datetime.combine(day, dtime.min, tzinfo=config.TZ)
    return start, datetime.combine(day + timedelta(days=1), dtime.min, tzinfo=config.TZ)


def set_day_removed(day: date, removed: bool) -> Removed:
    """"Zatvori cijeli dan" (`removed` True): every termin of `day` that has
    not begun and is not removed, removed by set_session_canceled's rule;
    "Otvori dan": every removed one of it that has not begun brought back.
    Closing makes the day's termini of the weekly timetable first, as a
    week's view would (_materialize, its active slots of that weekday): a
    date past the booking window has none yet, and its removed rows are what
    keeps it closed when the window reaches it. Not a day that is over.

    Locks: the materialization's inserts in the slots' id order (a week's
    view's order), then _set_removed's: the day's rows FOR UPDATE in
    (starts_at, id) order and one guarded UPDATE."""
    now = datetime.now(config.TZ)
    start, end = day_bounds(day)
    with session_scope() as s:
        if removed and day >= config.today():
            for t in s.scalars(select(SessionTemplate).where(SessionTemplate.active, SessionTemplate.weekday == day.weekday())
                               .order_by(SessionTemplate.id)).all():
                _materialize(s, t, day)
        ids = list(s.scalars(select(TrainingSession.id).where(
            TrainingSession.starts_at >= start, TrainingSession.starts_at < end, TrainingSession.starts_at > now,
            TrainingSession.canceled.is_(not removed))))
        return _set_removed(s, ids, removed, now, ahead_only=True)


def holders(session_ids) -> dict[int, set[int]]:
    """Who holds a booking on each of `session_ids`, in one statement: a
    removal's question says how many it tells (the admin's raspored, a
    termin's panel)."""
    ids = list(session_ids)
    if not ids:
        return {}
    with session_scope() as s:
        found: dict[int, set[int]] = {}
        for sid, uid in s.execute(select(Booking.session_id, Booking.user_id).where(Booking.session_id.in_(ids))).all():
            found.setdefault(sid, set()).add(uid)
        return found


def roster(session_id: int) -> list[User]:
    with session_scope() as s:
        return list(s.scalars(
            select(User).join(Booking, Booking.user_id == User.id)
            .where(Booking.session_id == session_id).order_by(Booking.id)
        ).all())


# ---------- booking ----------

class BookingError(Exception):
    """Refusal with a Croatian, user-facing message."""


class MembershipRequired(BookingError):
    """The one refusal the client can fix themselves — so it carries the plan
    kind, and the UI answers it with a link to that plan's price instead of a
    dead end."""

    def __init__(self, message: str, kind: str):
        super().__init__(message)
        self.kind = kind


def booking_window(today: date) -> tuple[date, date]:
    """The days a termin may be booked on: (this week's Monday, the Sunday
    of the week BOOKING_WEEKS - 1 weeks on). Week-aligned on purpose, the
    owner's "the running week and three more weeks" (29.10.2026): 28 days
    on a Monday, 22 on a Sunday, and each Monday a whole week more."""
    monday = today - timedelta(days=today.weekday())
    return monday, monday + timedelta(days=7 * config.BOOKING_WEEKS - 1)


def is_closed(sess: TrainingSession, booked: int, now: datetime) -> bool:
    """Has this termin closed? An empty termin closes CLOSE_EMPTY_HOURS
    before it starts (the owner, 29.10.2026: nobody booked it by then, so
    nobody comes); one booking keeps it open to anyone until it starts.
    Derived, never stored, so no cron: a termin the trainer canceled stays
    "otkazan" and one that started is "prošao". Every kind alike, a 1:1
    termin too."""
    return (not sess.canceled and now < sess.starts_at
            and sess.starts_at - now <= timedelta(hours=config.CLOSE_EMPTY_HOURS) and booked == 0)


_NUMBER_WORDS = ("nula", "jedan", "dva", "tri", "četiri", "pet", "šest", "sedam", "osam", "devet", "deset")


def weeks_text(n: int, words: bool = False) -> str:
    """n weeks in Croatian, the noun after its count: "4 tjedna" (words:
    "četiri tjedna"); 1 tjedan, 2-4 tjedna, 5 and on tjedana (21 tjedan)."""
    if n % 10 == 1 and n % 100 != 11:
        noun = "tjedan"
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        noun = "tjedna"
    else:
        noun = "tjedana"
    count = _NUMBER_WORDS[n] if words and 0 <= n < len(_NUMBER_WORDS) else str(n)
    return f"{count} {noun}"


def book(user_id: int, session_id: int) -> None:
    now = datetime.now(config.TZ)
    with session_scope() as s:
        sess = s.execute(
            select(TrainingSession).where(TrainingSession.id == session_id).with_for_update()
        ).scalar_one_or_none()
        refused = _refusal(s, user_id, sess, now)
        if refused:
            raise refused[1]
        s.add(Booking(user_id=user_id, session_id=session_id))


def _refusal(s, user_id: int, sess: TrainingSession | None,
             now: datetime) -> tuple[str, BookingError] | None:
    """Why `user_id` may not book `sess`: (reason, the error book() raises),
    or None when the booking may go in. The caller holds the session row FOR
    UPDATE, so the counts below are the ones that decide; the member's own
    row FOR KEY SHARE after it (since 7.12.2026, _member_held: a deletion of
    his account and a booking never wait on each other in a circle), then
    his membership row of the termin's kind FOR UPDATE, before
    the paket is counted (28.11.2026: a training staff add outside a termin
    counts in the paket too and takes the same row, so a booking and an add
    never both take its last place; the session row first, then the
    membership's, wherever both are taken), and last, for a termin with no
    places of its own, the group's size FOR SHARE (1.12.2026: the size
    cannot change under a booking that counts against it; set_group_size).

    book() and book_series() both ask this, so their rules cannot drift, and
    both are bound by the same two limits: the booking window (this week and
    BOOKING_WEEKS - 1 more) and the plan's paid period with its grace week
    (dospijeće). In order: canceled, started, closed (an empty termin
    CLOSE_EMPTY_HOURS before it starts), past the window, no plan, past
    dospijeće, already held, no bought termin for that day (a plan held by
    termini, 30.11.2026, which has no dospijeće and no paket: none left, or
    the ones left end before it, _no_slot), a spent paket, full.
    Held before the paket and the capacity (29.11.2026): a second POST for a
    termin he holds, its last place or his paket's last, said "popunjen" or
    "paket"."""
    if sess is None or sess.canceled:
        return "otkazan", BookingError("Termin ne postoji ili je otkazan.")
    if sess.starts_at <= now:
        return "prošao", BookingError("Termin je već počeo ili prošao.")
    # counted once, inside the lock: it decides "zatvoren" and "popunjen"
    taken = s.scalar(select(func.count()).select_from(Booking).where(Booking.session_id == sess.id))
    if is_closed(sess, taken, now):
        return "zatvoren", BookingError("Termin je zatvoren.")
    day = sess.starts_at.astimezone(config.TZ).date()
    last = booking_window(config.today())[1]
    if day > last:
        return "prozor", BookingError(
            f"Rezervacije su moguće do {last:%-d.%-m.}, "
            f"{weeks_text(config.BOOKING_WEEKS, words=True)} unaprijed.")
    _member_held(s, user_id)                     # his row before his membership's (7.12.2026)
    m = _membership(s, user_id, sess.kind, lock=True)
    if m is None or not (m.per_slot or m.is_active(config.today())):
        return "članarina", _plan_needed(sess.kind)
    if not m.per_slot and day > m.dospijece:
        return "razdoblje", BookingError(
            # (15.12.2026: "vrijedi do" is said of Kraj alone; dospijeće is the last day to pay)
            f"Uplata najkasnije do {m.dospijece:%-d.%-m.} — za kasnije termine treba nova uplata.")
    # his own already: said so, before his booking counts in the paket and the places
    if _holds(s, user_id, sess.id):
        return "već rezervirano", BookingError("Već si rezervirao/la ovaj termin.")
    # held by termini: one must be left for that day (read under the row's lock)
    if m.per_slot and not m.takes([slot_use(sess.starts_at)]):
        return "termini", _no_slot(m)
    # tiered plan: this termin's cycle must still have a trening left
    quota = m.quota_on(day)
    if quota:
        start, end = m.cycle_bounds(day)
        if _cycle_used(s, user_id, sess.kind, start, end) >= quota:
            return "paket", BookingError(
                f"Iskoristio/la si svih {quota} treninga u ciklusu "
                f"{start:%-d.%-m.}–{(end - timedelta(days=1)):%-d.%-m.} — "
                "otkaži neki termin ili pričekaj sljedeći ciklus.")
    room = sess.capacity if sess.capacity is not None else _group_size(s, share=True)
    if taken >= room:
        return "popunjen", BookingError("Termin je popunjen.")
    return None


# a plan held by termini with none for that day, book()'s refusals ("{}"s
# for the plan and the date): none left; the ones left end before it; the
# unused ones have ended
SLOTS_SPENT = "Nemaš više termina za „{}” — dokupi ih."
SLOTS_AFTER = "Tvoji termini za „{}” vrijede do {} — za kasnije termine ih dokupi."
SLOTS_ENDED = "Tvoji termini za „{}” istekli su {} — dokupi nove ili se javi treneru."


def _no_slot(m: Membership) -> MembershipRequired:
    """Why there is no termin of `m` for the day asked for."""
    today, label = config.today(), PLAN_LABELS.get(m.plan, m.plan)
    text, until = SLOTS_AFTER, max((p.until for p, _ in m.open_packs(today)), default=None)
    if until is None:
        text, until = SLOTS_ENDED, m.ended_unused(today)
    return MembershipRequired(text.format(label, f"{until:%-d.%-m.}") if until else SLOTS_SPENT.format(label), m.plan)


def slot_use(at: datetime, training: int | None = None) -> SlotUse:
    """What uses a termin at `at`, its day Zagreb's."""
    local = at.astimezone(config.TZ)
    return SlotUse(local, local.date(), training)


def _training_use(m: Membership, held_on: date, made_at: datetime, training: int | None = None) -> SlotUse:
    """What a training staff made outside a termin uses of `m`'s termini:
    one of the day it was held, at that day's end (so one held on the day
    the termini were bought is theirs, whatever the hour). One held when
    there were none (he trained first and paid after) uses one of the day
    it was recorded."""
    use = SlotUse(datetime.combine(held_on, dtime.max, tzinfo=config.TZ), held_on, training)
    made = slot_use(made_at, training)
    return made if held_on < made.day and not any(p.holds(use) for p in m.bought) else use


def _plan_needed(kind: str) -> MembershipRequired:
    return MembershipRequired(
        f"Za termin \"{PLAN_LABELS.get(kind, kind)}\" treba ti aktivna članarina.", kind)


def _member_held(s: Session, user_id: int) -> None:
    """The member's own row FOR KEY SHARE (7.12.2026: staff may delete an
    account, delete_account), taken by a write that adds a row naming him
    before it takes his membership's row: book() and its series
    (_refusal), a training staff add against his plan (add_gym_outside).
    Such a write takes this lock anyway, for its new row's foreign key, but
    only at its insert, after the membership's: while a deletion holding
    his row waited on that membership to delete it, a deadlock, a 500 on
    one side. So his row first, then his membership's. KEY SHARE waits for
    a deletion alone (record_payment's NO KEY UPDATE lets it through, and
    bookings never wait on each other); after one, his membership is gone
    too and the write reads that he has no plan. No row: nothing is
    raised here (the plan's absence says it)."""
    s.execute(select(User.id).where(User.id == user_id).with_for_update(read=True, key_share=True))


def _membership(s, user_id: int, plan: str, lock: bool = False) -> Membership | None:
    """The member's row of `plan`, its termini counted (fill_slots); with
    `lock` FOR UPDATE and read afresh (populate_existing: a row this session
    read before is reread under the lock), the paket's lock (28.11.2026),
    which _refusal and a training staff add outside a termin take before
    they count, the termini's too (30.11.2026: counted after the lock is
    held, so two bookings never both take the last one)."""
    q = select(Membership).where(Membership.user_id == user_id, Membership.plan == plan)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    m = s.scalar(q)
    if m is not None:
        fill_slots(s, [m])
    return m


def fill_slots(s: Session, memberships) -> None:
    """Put on each plan held by termini what uses them
    (Membership.slot_uses), in ONE statement for the whole list; none among
    them, no query.

    A use, from its first termini's start: a live booking of its kind (one
    the trainer cancelled is not live, a dropped one is gone: both give the
    termin back by themselves), and a training staff made outside a termin
    against the plan, held from that day on or made since (_training_use).
    ONE reading, for book() and its series, the training staff add, whether
    the plan runs (Membership.is_active, so for every list and status) and
    what the pages say is left; which uplata's termini each one takes is
    models.share_out's."""
    from sqlalchemy import Date as SqlDate, DateTime, Integer, String, column, null, values

    held = [m for m in memberships if m.per_slot]
    for m in held:
        m.slot_uses = []
    by_key = {(m.user_id, m.plan): m for m in held if m.bought}
    if not by_key:
        return
    starts = {key: min(p.since for p in m.bought) for key, m in by_key.items()}
    w = values(column("user_id", Integer), column("plan", String), column("since", DateTime(timezone=True)),
               column("day", SqlDate), name="w").data(
        [(*key, since, since.astimezone(config.TZ).date()) for key, since in starts.items()]).cte("w")
    booked = (select(w.c.user_id, w.c.plan, TrainingSession.starts_at, null(), null().cast(SqlDate))
              .join_from(w, Booking, Booking.user_id == w.c.user_id)
              .join(TrainingSession, TrainingSession.id == Booking.session_id)
              .where(TrainingSession.kind == w.c.plan, ~TrainingSession.canceled,
                     TrainingSession.starts_at >= w.c.since))
    made = (select(w.c.user_id, w.c.plan, GymTraining.created_at, GymTraining.id, GymTraining.held_on)
            .join_from(w, GymTraining, and_(GymTraining.user_id == w.c.user_id, GymTraining.plan == w.c.plan))
            .where(GymTraining.session_id.is_(None),
                   or_(GymTraining.held_on >= w.c.day, GymTraining.created_at >= w.c.since)))
    for uid, plan, at, training, day in s.execute(union_all(booked, made)).all():
        m = by_key[(uid, plan)]
        m.slot_uses.append(slot_use(at) if training is None else _training_use(m, day, at, training))


def _holds(s, user_id: int, session_id: int) -> bool:
    """Has this user already booked this session?"""
    return bool(s.scalar(select(func.count()).select_from(Booking)
                         .where(Booking.session_id == session_id, Booking.user_id == user_id)))


def _cycle_used(s, user_id: int, kind: str, start: date, end: date) -> int:
    """Live bookings of `kind` whose termin falls inside [start, end) local,
    and since 28.11.2026 his trainings outside a termin that staff made
    against `kind` (GymTraining.plan; no session) held on a day inside it:
    each counts in the paket as a booked termin does. One count for every
    reader: book()'s and the series' paket (_refusal), cycle_usage (/moja-
    clanarina's "n od N u ovom ciklusu", staff's form), the training staff
    add (_gym_plan_room), and since 29.11.2026 trust_counts, which counts the
    same two over many windows in one statement (/clanarine's trust notes;
    trust_bookings, a call of this per plan, until then)."""
    lo = datetime.combine(start, datetime.min.time(), tzinfo=config.TZ)
    hi = datetime.combine(end, datetime.min.time(), tzinfo=config.TZ)
    booked = s.scalar(
        select(func.count()).select_from(Booking)
        .join(TrainingSession, TrainingSession.id == Booking.session_id)
        .where(Booking.user_id == user_id, TrainingSession.kind == kind,
               ~TrainingSession.canceled,
               TrainingSession.starts_at >= lo, TrainingSession.starts_at < hi)) or 0
    made = s.scalar(
        select(func.count()).select_from(GymTraining)
        .where(GymTraining.user_id == user_id, GymTraining.plan == kind, GymTraining.session_id.is_(None),
               GymTraining.held_on >= start, GymTraining.held_on < end)) or 0
    return booked + made


def cycle_usage(user_id: int, plan: str, on: date | None = None) -> dict | None:
    """{"used", "quota", "start", "end"} for a tiered plan's cycle containing
    `on` (today by default; its quota Membership.quota_on's, an extended
    cycle's added trainings in it); None when the plan is unlimited or
    absent."""
    on = on or config.today()
    with session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == user_id,
                                              Membership.plan == plan))
        if m is None or not m.sessions_per_cycle:
            return None
        start, end = m.cycle_bounds(on)
        return {"used": _cycle_used(s, user_id, plan, start, end),
                "quota": m.quota_on(on), "start": start, "end": end}


def cancel_deadline(sess: TrainingSession | datetime) -> datetime:
    """When cancelling `sess` (a termin, or its start) closes for a client
    (tz-aware, like starts_at): CANCEL_CUTOFF_HOURS before it starts.
    cancel_booking() refuses from that moment on and the calendar offers its
    Otkaži / ✕ only before it, so the button and the refusal can never
    disagree. Since 27.11.2026 it is also the moment the termin's gym
    training opens for its member (gym_window: the booking confirmed, the
    training his; the owner: "connect this 4 hours with the same paremeter
    which decides when the training slot is confirmed and cant be cancelled
    anymore"), one rule asked by both."""
    starts_at = sess if isinstance(sess, datetime) else sess.starts_at
    return starts_at - timedelta(hours=config.CANCEL_CUTOFF_HOURS)


def cancel_booking(user_id: int, session_id: int) -> None:
    """Drop a booking, and with it its gym training (26.11.2026, build 3:
    "A cancelled booking takes its training with it"), in the same
    transaction, the training's row locked as every write to it locks it:
    the row and its items go when nothing was done in it (no item holds a
    set, no osvrt: GymTraining.has_record); one that holds a record is kept
    and let go of its termin (session_id NULL), so it reads on as a training
    outside a termin, its title and date as they were."""
    now = datetime.now(config.TZ)
    with session_scope() as s:
        b = s.scalar(select(Booking).where(Booking.session_id == session_id,
                                           Booking.user_id == user_id))
        if b is None:
            raise BookingError(NO_BOOKING)
        sess = s.get(TrainingSession, session_id)
        # The cutoff protects the trainer's planning — meaningless for a session
        # the trainer already canceled, so dropping those is always allowed.
        if sess and not sess.canceled and cancel_deadline(sess) <= now:
            raise BookingError(
                f"Otkazivanje je moguće najkasnije {config.CANCEL_CUTOFF_HOURS} h prije termina."
            )
        t = s.scalar(select(GymTraining).where(GymTraining.user_id == user_id, GymTraining.session_id == session_id)
                     .options(selectinload(GymTraining.blocks).selectinload(GymTrainingBlock.items)).with_for_update())
        if t is not None:
            if t.has_record:
                t.session_id = None
            else:
                s.delete(t)
        s.delete(b)


def my_upcoming(user_id: int) -> list[TrainingSession]:
    """Upcoming booked sessions, INCLUDING trainer-canceled ones — the template
    marks those "otkazano"; silently dropping them would hide exactly the thing
    the client most needs to know."""
    with session_scope() as s:
        return list(s.scalars(
            select(TrainingSession).join(Booking, Booking.session_id == TrainingSession.id)
            .where(Booking.user_id == user_id, TrainingSession.starts_at >= datetime.now(config.TZ))
            .order_by(TrainingSession.starts_at)
        ).all())


# ---------- staff add a member to a termin that has begun (10.12.2026) ----------
#
# The trainer, through the owner on 10.12.2026: "Dodati mogucnost da ja mogu
# prijaviti osobu koja je dosla naknadno u termin. Samo admin. Npr netko
# dodje jer misli da je prijavio ili zaboravi prijaviti da ga mogu prijaviti
# ja". The roster's "Dodaj člana" (app: POST /admin/session/{id}/dodaj) and,
# on a row it added, "Ukloni" (…/ukloni); the rules the owner agreed the same
# day are add_late's. docs/booking.md, "Dodaj člana".

LATE_DAYS = 7                    # the most Zagreb days after its day a termin may still be added to
LATE_CANCELED = "Termin ne postoji ili je otkazan."
LATE_AHEAD = "Termin još nije počeo — rezerviraj ga kao član (Članovi → Gledaj kao član)."
LATE_OLD = f"Termin je stariji od {LATE_DAYS} {plural(LATE_DAYS, 'dan', 'dana', 'dana')}."
LATE_STAFF = "U termin se dodaje samo član."
LATE_HELD = "Član je već na popisu."
# the two below name the way out (Fable's review, 11.12.2026): an uplata recorded after the
# termin's day, or termini bought after it began, start too late to cover it unless staff
# type its Početak back, so "prvo evidentiraj uplatu" alone would send staff in a circle
LATE_NO_PLAN = ("Član nema članarinu „{}” koja pokriva taj dan — "                # {}: the plan's name
                "evidentiraj uplatu s početkom na taj dan ili ranije.")
LATE_NO_SLOT = "Član nema termin za taj dan — evidentiraj uplatu s početkom na taj dan ili ranije."
# {}, {}: the trainings counted in that cycle, and how many it allows
LATE_PAKET = "Paket je iskorišten ({} od {}) — povećaj „Treninga u razdoblju” na Članarinama pa ga dodaj."
# The same three as a Trener reads them (16.12.2026; the owner, of the paket's sentence that
# sends a Trener to a page he cannot open: "Yes, reword it"): uplate and Članarine are an
# admin's alone (docs/staff.md), so his way out is to tell one
LATE_NO_PLAN_TRENER = ("Član nema članarinu „{}” koja pokriva taj dan — "
                       "javi adminu da evidentira uplatu s početkom na taj dan ili ranije.")
LATE_NO_SLOT_TRENER = ("Član nema termin za taj dan — "
                       "javi adminu da evidentira uplatu s početkom na taj dan ili ranije.")
LATE_PAKET_TRENER = "Paket je iskorišten ({} od {}) — javi adminu da poveća „Treninga u razdoblju” pa ga dodaj."
LATE_NOT_HELD = "Član nije na popisu."
LATE_OWN = "Ukloniti se može samo član dodan naknadno."


def _late_words(admin: bool) -> tuple[str, str, str]:
    """(no plan, no bought termin, the paket spent) in the words of who adds
    the member: an admin is told what to do on Članarine, a Trener, who has
    neither that page nor uplate, to tell an admin (16.12.2026)."""
    if admin:
        return LATE_NO_PLAN, LATE_NO_SLOT, LATE_PAKET
    return LATE_NO_PLAN_TRENER, LATE_NO_SLOT_TRENER, LATE_PAKET_TRENER


def late_refusal(sess: TrainingSession | None, now: datetime) -> str | None:
    """Why nobody may be added to `sess` (add_late), or None: it is not
    there or is cancelled (LATE_CANCELED); it has not begun (LATE_AHEAD: a
    termin ahead is booked as the member, "Gledaj kao član", by every rule
    of book()); its Zagreb day is more than LATE_DAYS before today
    (LATE_OLD, the owner's bound of 10.12.2026). The roster draws "Dodaj
    člana" only where this is None, and add_late asks it again under the
    session's lock."""
    if sess is None or sess.canceled:
        return LATE_CANCELED
    if sess.starts_at > now:
        return LATE_AHEAD
    if (config.today() - sess.starts_at.astimezone(config.TZ).date()).days > LATE_DAYS:
        return LATE_OLD
    return None


def add_late(staff_id: int, user_id: int, session_id: int, admin: bool = True) -> User:
    """Staff add a member to a termin that has begun (10.12.2026, the
    roster's "Dodaj člana": someone came who thought he had booked, or
    forgot to): an ordinary Booking (his history, his count, his gym
    training of that termin follow by themselves) with `added_by` the staff
    account, the trace by which the roster marks it and offers "Ukloni".
    Nobody is told: no notification, no email. Returns the member (the
    flash names him).

    Waived, because he stood in the hall: that the termin has begun, that an
    empty one closed (is_closed), the booking window and the places (the
    roster may read 9/8). The termin's own bounds are late_refusal's
    (LookupError: no such termin). What still holds, each its sentence
    (BookingError), in this order: an account that is gone (ACCOUNT_GONE);
    a member's account alone, never staff's or the owner's (LATE_STAFF); not
    on the roster already (LATE_HELD); a plan of the termin's kind that
    covers its day (LATE_NO_PLAN): by the month a day his calendar tints as
    paid or due, the plan's paid time or the 7 days to its dospijeće
    (models.covered_days over paid_spans), whatever the plan's state is
    today, so neither a day after dospijeće nor one before the plan began;
    by termini one of his bought termini for that day (Membership.takes,
    booking's rule), which the booking then uses as his own would
    (LATE_NO_SLOT); and a place in his paket in the cycle that holds the
    day, one count with every booking (_cycle_used against quota_on:
    LATE_PAKET says how many and where staff raise it). The last three are
    said to a Trener (`admin` False) in his words: _late_words.

    Locks in book()'s order: the session row FOR UPDATE (two adds of one
    member take turns: the second finds him on the roster), then his row as
    _refusal holds it (_member_held: a deletion of his account at that
    moment goes first or waits), then his membership row of the termin's
    kind FOR UPDATE before his paket or his termini are counted: an add and
    his own booking of another termin for the paket's last training take
    turns on it, and one of them goes in."""
    now = datetime.now(config.TZ)
    with session_scope() as s:
        sess = s.execute(select(TrainingSession).where(TrainingSession.id == session_id)
                         .with_for_update()).scalar_one_or_none()
        if sess is None:
            raise LookupError(session_id)
        refused = late_refusal(sess, now)
        if refused:
            raise BookingError(refused)
        _member_held(s, user_id)                 # his row before his membership's, as book()
        member = s.get(User, user_id)
        if member is None:
            raise BookingError(ACCOUNT_GONE)
        if member.is_trainer or _is_owner_email(member.email):
            raise BookingError(LATE_STAFF)
        if _holds(s, user_id, session_id):
            raise BookingError(LATE_HELD)
        day = sess.starts_at.astimezone(config.TZ).date()
        no_plan, no_slot, paket = _late_words(admin)
        m = _membership(s, user_id, sess.kind, lock=True)
        if m is not None and m.per_slot:
            if not m.takes([slot_use(sess.starts_at)]):
                raise BookingError(no_slot)
        elif m is None or day not in _covered_days([m], day, day, config.today(), paid_spans([m], day)):
            raise BookingError(no_plan.format(PLAN_LABELS.get(sess.kind, sess.kind)))
        else:
            quota = m.quota_on(day)
            if quota:
                start, end = m.cycle_bounds(day)
                used = _cycle_used(s, user_id, sess.kind, start, end)
                if used >= quota:
                    raise BookingError(paket.format(used, quota))
        s.add(Booking(user_id=user_id, session_id=session_id, added_by=staff_id))
        return member


# book()'s refusals that are the termin's own, said to staff as they are
# (add_ahead): "Termin ne postoji ili je otkazan." is LATE_CANCELED's words
# already, and the rest have no words of staff's
_TERMIN_REFUSALS = ("otkazan", "prošao", "zatvoren", "prozor")


def _ahead_refusal(s: Session, user_id: int, sess: TrainingSession, reason: str, admin: bool = True) -> str | None:
    """book()'s refusal of a member (_refusal's reason), in the words staff
    read when they add one to a termin that has begun, where there are such
    words: on the roster (LATE_HELD), no plan of the kind running
    (LATE_NO_PLAN), none of his bought termini for that day (LATE_NO_SLOT),
    the paket spent (LATE_PAKET, its count and its number), and after the
    plan's dospijeće the words of a training staff add (gym_after_due). None
    for any other: the member's words stand ("Termin je popunjen."). The
    plan's, the termini's and the paket's are a Trener's when `admin` is
    False (_late_words). His membership row is held already (_refusal's
    lock)."""
    no_plan, no_slot, paket = _late_words(admin)
    if reason == "već rezervirano":
        return LATE_HELD
    if reason == "članarina":
        return no_plan.format(PLAN_LABELS.get(sess.kind, sess.kind))
    if reason == "termini":
        return no_slot
    m = s.scalar(select(Membership).where(Membership.user_id == user_id, Membership.plan == sess.kind))
    if reason == "razdoblje" and m is not None:
        return gym_after_due(m.dospijece)
    if reason == "paket" and m is not None:
        day = sess.starts_at.astimezone(config.TZ).date()
        start, end = m.cycle_bounds(day)
        return paket.format(_cycle_used(s, user_id, sess.kind, start, end), m.quota_on(day))
    return None


def add_ahead(user_id: int, session_id: int, admin: bool = True) -> User:
    """"Dodaj člana" on a termin still ahead (15.12.2026; the owner: "Dodaj
    člana" may work for a termin still ahead too): staff book the member by
    every rule of book() (_refusal, unchanged: the window, the plan, its
    period, the paket, the places, a closed termin), an ordinary Booking as
    his own would be, with no `added_by` (that mark is a late arrival's: the
    roster's "dodano naknadno" and its "Ukloni"), so he drops it as any of
    his. Refused, nothing written: the termin's own refusals as book() says
    them (_TERMIN_REFUSALS); an account that is gone (ACCOUNT_GONE), or
    staff's or the owner's (LATE_STAFF), as add_late says them; then the
    member's in staff's words where there are some (_ahead_refusal: an
    admin's, or a Trener's when `admin` is False), else in book()'s. Returns
    the member (the flash names him; the route tells him).
    LookupError: no such termin.

    Locks, book()'s: the session row FOR UPDATE, then _refusal's (his row
    FOR KEY SHARE, his membership row FOR UPDATE before the paket and the
    termini are counted, the group's size FOR SHARE): an add and his own
    booking of the paket's last place take turns, one goes in."""
    now = datetime.now(config.TZ)
    with session_scope() as s:
        sess = s.execute(select(TrainingSession).where(TrainingSession.id == session_id)
                         .with_for_update()).scalar_one_or_none()
        if sess is None:
            raise LookupError(session_id)
        refused = _refusal(s, user_id, sess, now)
        if refused and refused[0] in _TERMIN_REFUSALS:
            raise refused[1]
        member = s.get(User, user_id)
        if member is None:
            raise BookingError(ACCOUNT_GONE)
        if member.is_trainer or _is_owner_email(member.email):
            raise BookingError(LATE_STAFF)
        if refused:
            said = _ahead_refusal(s, user_id, sess, refused[0], admin)
            raise BookingError(said) if said else refused[1]
        s.add(Booking(user_id=user_id, session_id=session_id))
        return member


def remove_late(user_id: int, session_id: int) -> User | None:
    """"Ukloni" on the roster (10.12.2026): a booking staff added (add_late)
    deleted, so its place in his paket, or his bought termin, is his again
    (both are read from the bookings). A booking he made himself is never
    removed here (LATE_OWN); none, LATE_NOT_HELD. Its gym training goes as a
    cancelled booking's does (rule 3 of docs/gym-training.md, cancel_booking):
    deleted when nothing was done in it, else let go of its termin. Nobody
    is told. Returns the member (the flash names him).

    Locks: the booking row FOR UPDATE (two removals at once: the second
    finds none), then its training's row FOR UPDATE, as every write to a
    training takes it."""
    with session_scope() as s:
        b = s.scalar(select(Booking).where(Booking.session_id == session_id, Booking.user_id == user_id)
                     .with_for_update())
        if b is None:
            raise BookingError(LATE_NOT_HELD)
        if b.added_by is None:
            raise BookingError(LATE_OWN)
        t = s.scalar(select(GymTraining).where(GymTraining.user_id == user_id, GymTraining.session_id == session_id)
                     .options(selectinload(GymTraining.blocks).selectinload(GymTrainingBlock.items)).with_for_update())
        if t is not None:
            if t.has_record:
                t.session_id = None
            else:
                s.delete(t)
        s.delete(b)
        return s.get(User, user_id)


def added_late(session_id: int) -> dict[int, str]:
    """The roster's rows staff added (add_late): each member's id → the name
    of the staff account that added him (its full name, else its email), in
    one statement. A row whose staff account went is no longer here: its
    key is NULL, the booking reads as his own."""
    with session_scope() as s:
        rows = s.execute(select(Booking.user_id, User).join(User, User.id == Booking.added_by)
                         .where(Booking.session_id == session_id)).all()
        return {uid: (u.full_name or u.email) for uid, u in rows}


# ---------- a member's Google calendar (8.12.2026; gcal_sync.py writes it, google.py talks to Google) ----------
#
# A member's termini in his own calendar (the owner: "Lets start with step
# B then"; the private link of 7.12.2026, the first step, went on 8.12.2026:
# "I prefer google only, remove it completely"): one approval on Google's
# page, and every booking of his is in a calendar the app made in his Google
# account within seconds. One row a member (models.GoogleCalendar): which
# Google account, its refresh token encrypted (gcal_sync.seal: this module
# never sees the token itself), the calendar's id, when he connected it and
# when it broke. Every function
# here takes his row alone (an upsert, a guarded UPDATE, a DELETE), so none
# waits on a booking's locks nor holds one a booking takes.

def google_calendar_of(user_id: int) -> GoogleCalendar | None:
    """His connection, None for none."""
    with session_scope() as s:
        return s.scalar(select(GoogleCalendar).where(GoogleCalendar.user_id == user_id))


def connect_google_calendar(user_id: int, sub: str, email: str, sealed: str) -> None:
    """His consent stored (gcal_sync.connect): the Google account by its
    subject and its address, the encrypted refresh token, now, not broken.
    A row there already is replaced (a connection broken and made again):
    the calendar the app made is kept when the Google account is the same
    one (his new consent reaches the app's calendars there), forgotten when
    it is another (that calendar is in the other account; the next sync
    makes one in this). One statement, INSERT … ON CONFLICT DO UPDATE, so
    two answers at once leave one row, the last one's. Locks: his row
    alone."""
    stmt = pg_insert(GoogleCalendar).values(user_id=user_id, google_sub=sub, email=email, refresh_sealed=sealed)
    keep = case((GoogleCalendar.google_sub == stmt.excluded.google_sub, GoogleCalendar.calendar_id), else_=None)
    with session_scope() as s:
        s.execute(stmt.on_conflict_do_update(constraint="uq_google_calendars_user", set_={
            "google_sub": stmt.excluded.google_sub, "email": stmt.excluded.email,
            "refresh_sealed": stmt.excluded.refresh_sealed, "calendar_id": keep,
            "connected_at": func.now(), "broken_at": None}))


def set_google_calendar_id(user_id: int, before: str | None, calendar_id: str) -> bool:
    """The calendar a sync made in his Google account, stored in place of
    `before` (None: he had none yet; else the one Google no longer has):
    True when stored. False when his row changed meanwhile (disconnected,
    connected again, broken: another calendar, or no row), and the caller
    deletes the one it made. Locks: his row alone (a guarded UPDATE)."""
    with session_scope() as s:
        done = s.execute(sa_update(GoogleCalendar).where(
            GoogleCalendar.user_id == user_id, GoogleCalendar.calendar_id.is_not_distinct_from(before),
            GoogleCalendar.broken_at.is_(None)).values(calendar_id=calendar_id))
        return done.rowcount == 1


def break_google_calendar(user_id: int, sealed: str) -> bool:
    """Google refused his token (or it can no longer be read): the row
    marked broken now, the token deleted (it is no use, and the privacy
    notice says the key is deleted when he takes the access away), so no
    sync calls Google for him again until he connects anew. Only while the
    row still holds `sealed`: a new consent meanwhile is not broken by an
    old token's refusal. True when marked. Locks: his row alone."""
    with session_scope() as s:
        done = s.execute(sa_update(GoogleCalendar).where(
            GoogleCalendar.user_id == user_id, GoogleCalendar.refresh_sealed == sealed)
            .values(broken_at=func.now(), refresh_sealed=None))
        return done.rowcount == 1


def drop_google_calendar(user_id: int) -> None:
    """His connection deleted ("Odspoji", after what it does at Google)."""
    with session_scope() as s:
        s.execute(sa_delete(GoogleCalendar).where(GoogleCalendar.user_id == user_id))


def google_calendar_termini(user_id: int, since: datetime) -> list[tuple]:
    """His termini as his Google calendar should hold them: (the session's
    id, title, start, minutes) of every termin he has booked that starts at
    `since` or later (the sync's: today's start) and that the trainer has
    not cancelled, by its start. A booking he dropped is no row."""
    with session_scope() as s:
        return [tuple(r) for r in s.execute(
            select(TrainingSession.id, TrainingSession.title, TrainingSession.starts_at, TrainingSession.duration_min)
            .join(Booking, Booking.session_id == TrainingSession.id)
            .where(Booking.user_id == user_id, TrainingSession.starts_at >= since, TrainingSession.canceled.is_(False))
            .order_by(TrainingSession.starts_at, TrainingSession.id)).all()]


def google_calendar_members() -> list[int]:
    """Every member whose connection works (a token, not broken), by id:
    the pass's (gcal_sync.run_pass)."""
    with session_scope() as s:
        return list(s.scalars(select(GoogleCalendar.user_id).where(
            GoogleCalendar.broken_at.is_(None), GoogleCalendar.refresh_sealed.is_not(None))
            .order_by(GoogleCalendar.user_id)))


def google_calendar_holders(session_id: int) -> list[int]:
    """The members with a working connection who have booked termin
    `session_id`: whose calendars a change of it reaches."""
    with session_scope() as s:
        return list(s.scalars(select(GoogleCalendar.user_id)
                              .join(Booking, Booking.user_id == GoogleCalendar.user_id)
                              .where(Booking.session_id == session_id, GoogleCalendar.broken_at.is_(None),
                                     GoogleCalendar.refresh_sealed.is_not(None))
                              .order_by(GoogleCalendar.user_id)))


def google_calendar_termin(user_id: int, session_id: int) -> tuple[datetime | None, tuple | None]:
    """One termin as his Google calendar should hold it (10.12.2026, one
    staff added him to after it began, or took him off: gcal_sync.soon_termin):
    its start (None: no such termin), and its row as google_calendar_termini
    gives one while he holds it and the trainer has not cancelled it, else
    None."""
    with session_scope() as s:
        sess = s.get(TrainingSession, session_id)
        if sess is None:
            return None, None
        held = not sess.canceled and _holds(s, user_id, session_id)
        return sess.starts_at, ((sess.id, sess.title, sess.starts_at, sess.duration_min) if held else None)


# ---------- weekly series: "isti termin svaki tjedan" ----------

def _weekly_template(s, sess: TrainingSession) -> SessionTemplate:
    """The weekly template `sess` repeats, or the BookingError saying there is
    none. A session left over from before the trainer moved its slot (another
    day, hour or kind) counts as off the timetable: the template's following
    weeks hold a different termin, and repeating the old weekday would create
    sessions no week view ever would."""
    t = s.get(SessionTemplate, sess.template_id) if sess.template_id else None
    if t is None:
        raise BookingError("Ovaj termin nema tjedni raspored.")
    local = sess.starts_at.astimezone(config.TZ)
    if not t.active or (t.weekday, t.start_min, t.kind) != (
            local.weekday(), local.hour * 60 + local.minute, sess.kind):
        raise BookingError("Ovaj termin više nije u tjednom rasporedu.")
    return t


def _series_dates(sess: TrainingSession, m: Membership) -> tuple[list[date], date]:
    """The dates of `sess`'s slot on every later week of the booking window
    that are still ahead, and the series' bound: the earlier of the window's
    last day and the plan's dospijeće (the owner, 29.10.2026: the same
    termin "for all 4 weeks … that is the hard cap", and never past the paid
    period with its grace week, the bound book() keeps too); for a plan
    held by termini, the last day of the last of them. Past weeks are
    left out, so an offer reopened long after the booking never creates
    sessions in history."""
    day = sess.starts_at.astimezone(config.TZ).date()
    today = config.today()
    until = booking_window(today)[1]
    if m.per_slot:
        until = min([until, *(p.until for p, _ in m.open_packs(today)[-1:])])
    else:
        until = min(until, m.dospijece)
    dates, nxt = [], day + timedelta(days=7)
    while nxt <= until:
        if nxt >= today:
            dates.append(nxt)
        nxt += timedelta(days=7)
    return dates, until


def series_preview(user_id: int, session_id: int) -> dict | None:
    """The offer after booking `session_id`: {"n": weeks left, "last": the
    last of them, "until": the series' bound (_series_dates)}, or None when
    there is nothing to offer (a one-off termin, a slot off the timetable, no
    active plan of its kind, no week left). A plan held by termini offers no
    more weeks than it has termini left. Read-only: a week nobody has
    opened yet counts as free, and the real run (book_series) skips what is
    full."""
    with session_scope() as s:
        sess = s.get(TrainingSession, session_id)
        if sess is None or sess.kind not in active_plan_kinds(user_id, s):
            return None
        try:
            _weekly_template(s, sess)
        except BookingError:
            return None
        m = _membership(s, user_id, sess.kind)
        dates, until = _series_dates(sess, m)
        if m.per_slot:
            at = sess.starts_at.astimezone(config.TZ)
            dates = dates[:m.takes([slot_use(datetime.combine(d, at.time(), tzinfo=config.TZ)) for d in dates])]
        return {"n": len(dates), "last": dates[-1], "until": until} if dates else None


def book_series(user_id: int, session_id: int) -> dict:
    """Book `session_id`'s slot on every later week of the booking window,
    up to the plan's dospijeće (_series_dates).

    ONE transaction, dates in order: the session rows are locked in starts_at
    order, so two series (or a series and book()) cannot deadlock. Each date
    is materialized the way a week view does it and locked FOR UPDATE, every
    one before the first is judged (since 28.11.2026: _refusal takes the
    member's membership row, and the session rows come before it here as in
    book(), or a series holding that row and a book() holding a later
    date's could wait on each other), then judged by book()'s own rules
    (_refusal), the window and the period included. A canceled, closed,
    full or already-held date is skipped and reported; a spent paket (the
    last bought termin used, for a plan held by termini) stops the run and
    the rest stays unbooked. The quota is counted inside this
    transaction, so what the loop books counts as it goes.

    Returns {"booked": [dates], "skipped": [(date, reason)], "stopped":
    "paket" | "termini" | None, "until": the series' bound, "quota": the paket size
    (None = unlimited), which the message names}."""
    now = datetime.now(config.TZ)
    with session_scope() as s:
        sess = s.get(TrainingSession, session_id)
        if sess is None:
            raise BookingError("Termin ne postoji ili je otkazan.")
        t = _weekly_template(s, sess)
        if sess.kind not in active_plan_kinds(user_id, s):
            raise _plan_needed(sess.kind)
        m = _membership(s, user_id, sess.kind)
        dates, until = _series_dates(sess, m)
        occurrences = []
        for day in dates:                    # every date's session row first, in date order
            starts = _materialize(s, t, day)
            occurrences.append((day, s.execute(select(TrainingSession).where(
                TrainingSession.template_id == t.id, TrainingSession.starts_at == starts,
            ).with_for_update()).scalar_one_or_none()))
        booked, skipped, stopped, quota = [], [], None, m.sessions_per_cycle
        for day, occ in occurrences:         # then each judged (the membership row's lock: _refusal)
            refused = _refusal(s, user_id, occ, now)
            if refused is None:
                s.add(Booking(user_id=user_id, session_id=occ.id))
                s.flush()                    # counted by the next date's quota check
                booked.append(day)
                continue
            reason, err = refused             # a date of their own is "već rezervirano" (_refusal asks it first)
            if reason in ("paket", "termini"):
                stopped, quota = reason, m.quota_on(day)       # the full cycle's own (an extended one's too)
                break
            if reason == "članarina":
                raise err                    # the plan lapsed mid-run: book nothing
            skipped.append((day, reason))
        return {"booked": booked, "skipped": skipped, "stopped": stopped,
                "until": until, "quota": quota}


# ---------- memberships (članarine) ----------

from .models import add_month as _add_month, sub_month as _sub_month  # noqa: E402  (one definition, shared with models)


def active_plan_kinds(user_id: int, s: Session | None = None) -> set[str]:
    """The plans of his that run today (Membership.is_active: by the month
    until dospijeće passes, by termini while one is left or just used)."""
    if s is None:
        with session_scope() as scope:
            return active_plan_kinds(user_id, scope)
    rows = list(s.scalars(select(Membership).where(Membership.user_id == user_id)))
    fill_slots(s, rows)
    today = config.today()
    return {m.plan for m in rows if m.is_active(today)}


def online_tier(user_id: int) -> str | None:
    """The tier of the client's online plan while it runs (one of
    ONLINE_TIERS: the landing's QMove card that is his), "start" for a row
    that names none; None without an active online plan. Active as
    active_plan_kinds has it: until dospijeće passes (a week after the
    row's payment day: Membership.dospijece_sql, 9.12.2026)."""
    with session_scope() as s:
        row = s.execute(select(Membership.tier).where(
            Membership.user_id == user_id, Membership.plan == "online",
            Membership.dospijece_sql() >= config.today())).first()
    if row is None:
        return None
    return row.tier if row.tier in ONLINE_TIERS else "start"


def memberships_for(user_id: int) -> list[Membership]:
    """A member's plans, those held by termini with their count on."""
    with session_scope() as s:
        rows = list(s.scalars(select(Membership).where(Membership.user_id == user_id)
                              .order_by(Membership.plan)))
        fill_slots(s, rows)
        return rows


def member_statuses(user_ids, today: date | None = None) -> dict[int, str]:
    """Each member's status (models.member_status: grace, active, lapsed,
    none; 28.11.2026, build 3 of the admin view) on `today` (today in
    Zagreb by default), by his id, in ONE read of the membership rows of
    the whole list: never a query per member (a roster, the acting record,
    the bar's own avatar). An id with no row is "none". Staff are the
    caller's (app._status_of): their own rows mean nothing here."""
    ids = {int(i) for i in user_ids}
    if not ids:
        return {}
    today = today or config.today()
    with session_scope() as s:
        rows = list(s.scalars(select(Membership).where(Membership.user_id.in_(ids))))
        fill_slots(s, rows)
    held: dict[int, list[Membership]] = {}
    for m in rows:
        held.setdefault(m.user_id, []).append(m)
    return {i: member_status(held.get(i, []), today) for i in ids}


def users_by_id(user_ids) -> dict[int, User]:
    """The accounts of a list of ids that still exist, by id, in one read
    (the acting record's members: a name whose account is there now)."""
    ids = {int(i) for i in user_ids}
    if not ids:
        return {}
    with session_scope() as s:
        return {u.id: u for u in s.scalars(select(User).where(User.id.in_(ids)))}


def covered_days(user_id: int, first: date, last: date) -> dict[date, str]:
    """models.covered_days of a member's own rows: each day his gym plans
    cover, "active" or "grace", the months behind him too (paid_spans)."""
    with session_scope() as s:
        rows = list(s.scalars(select(Membership).where(Membership.user_id == user_id,
                                                       Membership.plan.in_(SESSION_KINDS))))
        fill_slots(s, rows)
    return _covered_days(rows, first, last, config.today(), paid_spans(rows, first))


def memberships_expiring(within_days: int) -> list[tuple[User, Membership]]:
    """Members whose dospijeće falls inside the next `within_days` days —
    the window in which a reminder is useful; each plan's own, a week after
    its payment day (Membership.dospijece_sql, 9.12.2026). Already-lapsed
    plans are not nagged: past dospijeće the calendar itself says no."""
    today = config.today()
    due = Membership.dospijece_sql()
    with session_scope() as s:
        rows = s.execute(
            select(User, Membership).join(Membership, Membership.user_id == User.id)
            .where(due >= today, due <= today + timedelta(days=within_days),
                   User.email_verified)
            .order_by(User.id)).all()
        return [(u, m) for u, m in rows]


def memberships_entering_grace(today: date) -> list[tuple[User, Membership]]:
    """The plans by the month whose payment day is today (3.12.2026, the
    owner: "a push notification on the day their sub runs out telling them
    they are in their grace period"): today is their payment day, the
    first day of the grace week (Membership.pay_day_sql: Kraj, or the day
    staff set after it, 9.12.2026: not Kraj then); verified accounts alone,
    as every reminder's. A plan held by termini has no grace week
    (next_payment NULL), and one paid today has a later payment day:
    neither is here."""
    with session_scope() as s:
        return [(u, m) for u, m in s.execute(
            select(User, Membership).join(Membership, Membership.user_id == User.id)
            .where(Membership.pay_day_sql() == today, User.email_verified)
            .order_by(User.id, Membership.plan)).all()]


def slots_expiring(within_days: int) -> list[tuple[User, Membership, date, int]]:
    """Members whose bought termini end unused within `within_days` days
    (30.11.2026), today included: (the member, his plan, their last day, how
    many are unused), a row for each date. Nothing for one with none
    unused: there is nothing to lose."""
    today = config.today()
    with session_scope() as s:
        rows = s.execute(select(User, Membership).join(Membership, Membership.user_id == User.id)
                         .where(Membership.packs.is_not(None), User.email_verified)
                         .order_by(User.id, Membership.plan)).all()
        fill_slots(s, [m for _, m in rows])
        found = []
        for u, m in rows:
            for until, n in slots_by_date(m, today):
                if until <= today + timedelta(days=within_days):
                    found.append((u, m, until, n))
        return found


def slots_by_date(m: Membership, today: date) -> list[tuple[date, int]]:
    """What is left of a plan held by termini, as people read it: (their
    last day, how many), the soonest first; two uplate that end on one day
    are one."""
    left: dict[date, int] = {}
    for pack, n in m.open_packs(today):
        left[pack.until] = left.get(pack.until, 0) + n
    return sorted(left.items())


def bookings_on(day: date) -> list[tuple[User, TrainingSession]]:
    """Everyone booked into a live termin on `day` (local dates) — the
    day-before training reminder reads from this."""
    start = datetime.combine(day, datetime.min.time(), tzinfo=config.TZ)
    end = start + timedelta(days=1)
    with session_scope() as s:
        rows = s.execute(
            select(User, TrainingSession)
            .join(Booking, Booking.user_id == User.id)
            .join(TrainingSession, TrainingSession.id == Booking.session_id)
            .where(TrainingSession.starts_at >= start, TrainingSession.starts_at < end,
                   ~TrainingSession.canceled, User.email_verified)
            .order_by(User.id, TrainingSession.starts_at)).all()
        return [(u, sess) for u, sess in rows]


# ---------- the automatic notifications' settings (5.12.2026; models.PushSettings) ----------

PUSH_SETTINGS_DEFAULT = SimpleNamespace(
    expiring_on=True, expiring_days=3, grace_on=True, termin_on=True,
    # 5.12.2026: each reminder's email, the termini's own reminder (models.PushSettings)
    expiring_email_on=True, slots_on=True, slots_email_on=True, slots_days=7, termin_email_on=False,
    sunday_on=False, sunday_hour=18, sunday_title="Rezerviraj termine za idući tjedan",
    sunday_body="Raspored za idući tjedan je otvoren. Rezerviraj svoje termine dok ima mjesta.",
    sunday_skip_booked=True)
PUSH_TITLE_MAX, PUSH_BODY_MAX = 80, 200
SUNDAY_HOURS = range(8, 21)          # by the Zagreb clock: the reminders' quiet hours (21–08) excluded
EXPIRING_DAYS, SLOTS_DAYS = range(1, 8), range(3, 15)
NO_PUSH_WORDS = "Upiši naslov i tekst nedjeljnog podsjetnika."
LONG_PUSH_WORDS = f"Naslov najviše {PUSH_TITLE_MAX} znakova, tekst najviše {PUSH_BODY_MAX}."


def push_settings() -> SimpleNamespace:
    """The automatic notifications as staff set them, else PUSH_SETTINGS_DEFAULT
    (the three that were always sent on, 3 days before; the Sunday one off;
    the emails of the membership and of the termini on, tomorrow's termin's
    off; the termini 7 days before)."""
    with session_scope() as s:
        row = s.get(PushSettings, 1)
        if row is None:
            return SimpleNamespace(**vars(PUSH_SETTINGS_DEFAULT))
        return SimpleNamespace(**{k: getattr(row, k) for k in vars(PUSH_SETTINGS_DEFAULT)})


def set_push_settings(values: dict, staff_id: int | None) -> None:
    """Staff's save of every setting at once (Poruke → Obavijesti): an upsert
    of the one row, so two saves at once leave one whole; no lock.
    ValueError with the sentence: days outside EXPIRING_DAYS (the
    membership's) or SLOTS_DAYS (the termini's), an hour outside
    SUNDAY_HOURS, the Sunday words empty or too long."""
    v = {k: values.get(k, getattr(PUSH_SETTINGS_DEFAULT, k)) for k in vars(PUSH_SETTINGS_DEFAULT)}
    v["sunday_title"] = " ".join(str(v["sunday_title"]).split())
    v["sunday_body"] = copy.clean(str(v["sunday_body"]))
    if not v["sunday_title"] or not v["sunday_body"]:
        raise ValueError(NO_PUSH_WORDS)
    if len(v["sunday_title"]) > PUSH_TITLE_MAX or len(v["sunday_body"]) > PUSH_BODY_MAX:
        raise ValueError(LONG_PUSH_WORDS)
    if int(v["expiring_days"]) not in EXPIRING_DAYS:
        raise ValueError("Broj dana mora biti od 1 do 7.")
    if int(v["slots_days"]) not in SLOTS_DAYS:
        raise ValueError("Broj dana za termine mora biti od 3 do 14.")
    if int(v["sunday_hour"]) not in SUNDAY_HOURS:
        raise ValueError("Sat mora biti od 8 do 20.")
    row = {**v, "id": 1, "updated_by": staff_id}
    with session_scope() as s:
        ins = pg_insert(PushSettings).values(row)
        s.execute(ins.on_conflict_do_update(index_elements=["id"], set_={
            k: getattr(ins.excluded, k) for k in (*vars(PUSH_SETTINGS_DEFAULT), "updated_by")} | {"updated_at": func.now()}))


def gym_members(user_ids) -> list[int]:
    """Of `user_ids`, the members (no staff account) with a gym plan running
    today (one of SESSION_KINDS, Membership.is_active): the Sunday
    reminder's readers. Two statements, whatever their number."""
    ids = set(user_ids)
    if not ids:
        return []
    today = config.today()
    with session_scope() as s:
        members = set(s.scalars(select(User.id).where(User.id.in_(ids), ~_staff_clause())))
        rows = list(s.scalars(select(Membership).where(Membership.user_id.in_(members),
                                                       Membership.plan.in_(SESSION_KINDS))))
        fill_slots(s, rows)
        return sorted({m.user_id for m in rows if m.is_active(today)})


def booked_between(user_ids, first: date, last: date) -> set[int]:
    """Of `user_ids`, those booked into a live termin from `first` to `last`
    (Zagreb days, both included)."""
    ids = set(user_ids)
    if not ids:
        return set()
    start = datetime.combine(first, datetime.min.time(), tzinfo=config.TZ)
    end = datetime.combine(last + timedelta(days=1), datetime.min.time(), tzinfo=config.TZ)
    with session_scope() as s:
        return set(s.scalars(select(Booking.user_id).join(TrainingSession, TrainingSession.id == Booking.session_id)
                             .where(Booking.user_id.in_(ids), TrainingSession.starts_at >= start,
                                    TrainingSession.starts_at < end, ~TrainingSession.canceled)))


def claim_reminder(user_id: int, kind: str, ref: str) -> bool:
    """True exactly once per (user, kind, ref) — the send happens only on a
    successful claim, so concurrent runs and restarts cannot double-mail."""
    with session_scope() as s:
        # RETURNING, not rowcount: psycopg3 reports rowcount -1 ("unknown") for
        # this construct, which reads as truthy and let every duplicate through
        row = s.execute(pg_insert(ReminderLog).values(
            user_id=user_id, kind=kind, ref=ref)
            .on_conflict_do_nothing(constraint="uq_reminder_once")
            .returning(ReminderLog.id)).first()
        return row is not None


def release_reminder(user_id: int, kind: str, ref: str) -> None:
    """A claim whose email failed to send is handed back for the next run."""
    with session_scope() as s:
        s.execute(sa_delete(ReminderLog).where(
            ReminderLog.user_id == user_id, ReminderLog.kind == kind,
            ReminderLog.ref == ref))


# ---------- the chat with the trainer (3.12.2026; models.Message) ----------

MESSAGE_MAX = 1000             # a message's characters, after copy.clean (the CHECK holds it too)
CHAT_SHOWN = 200               # a thread's newest messages, on its page and in the bubble's window
BROADCASTS_SHOWN = 30          # staff's list of the messages they sent to many, the newest
NO_MESSAGE = "Poruka je prazna."
LONG_MESSAGE = f"Najviše {MESSAGE_MAX} znakova."
ONE_A_DAY = "Danas si već poslao/la poruku treneru — sljedeću možeš poslati sutra."
NOT_TODAY = "Danas nisi poslao/la poruku treneru, pa nemaš što urediti."
READ_ALREADY = "Trener je poruku već pročitao, pa je više ne možeš urediti."
NO_RECIPIENTS = "Odaberi barem jednog člana."
NO_HOURS = "{day}: upiši od kada i do kada."       # {day}: the weekday's name, capitalised
NO_SECOND = "{day}: za drugu smjenu upiši od kada i do kada."
BAD_HOURS = "{day}: kraj mora biti nakon početka."
SECOND_AFTER = "{day}: druga smjena počinje kad prva završi ili kasnije."

# the chat's working hours until staff first save their own (5.12.2026): the
# studio's (pon, sri, čet, pet 07:00–20:00), weekday → its shifts, each
# (from, until); since that evening up to two a day
CHAT_HOURS_DEFAULT = {d: [(dtime(7), dtime(20))] for d in (0, 2, 3, 4)}


class Inbox(NamedTuple):
    """One thread on the trainer's list: the member, his newest message,
    how many of his are unread."""
    member: User
    last: Message
    unread: int


class Sent(NamedTuple):
    """One message staff sent to many, on their list: the row, who sent it
    (None: an account gone), how many members have opened it."""
    broadcast: Broadcast
    sender: User | None
    read: int


def _message_text(body: str) -> str:
    """A message as stored: cleaned as a copy text (line breaks kept, runs
    of spaces one), at most MESSAGE_MAX; ValueError with the sentence."""
    cleaned = copy.clean(body or "")
    if not cleaned:
        raise ValueError(NO_MESSAGE)
    if len(cleaned) > MESSAGE_MAX:
        raise ValueError(LONG_MESSAGE)
    return cleaned


message_text = _message_text     # app: a test notification's text, checked as a message's


def send_member_message(member_id: int, body: str, away: str | None = None) -> Message:
    """A member's message to the trainer: one a Zagreb day (the owner: "a
    limit of one message per day"), held by the partial unique index on
    (member_id, day), so two sends at once never both pass, and no lock is
    taken. ValueError: empty, too long, or the day's one sent already
    (ONE_A_DAY).

    `away` (5.12.2026): the automatic reply when it is sent outside the
    chat's working hours (app: chat_open, the text the poruke.away slot),
    added after it in the same transaction, no writer's (Message.auto); a
    message refused gets none, and an empty text means no reply."""
    text = _message_text(body)
    reply = copy.clean(away or "")[:MESSAGE_MAX]
    with session_scope() as s:
        row = s.execute(pg_insert(Message).values(
            member_id=member_id, sender_id=member_id, from_staff=False, body=text, day=config.today())
            .on_conflict_do_nothing(index_elements=["member_id", "day"], index_where=sa_text("NOT from_staff"))
            .returning(Message.id)).first()
        if row is None:
            raise ValueError(ONE_A_DAY)
        if reply:
            s.add(Message(member_id=member_id, sender_id=None, from_staff=True, auto=True, body=reply,
                          day=config.today()))
        return s.get(Message, row.id)


def edit_member_message(member_id: int, body: str) -> Message:
    """The member changes his message of today (5.12.2026, the owner: "lets
    allow them to edit the message so that the accidental sends have a
    remedy"): until the trainer has read it, and on its day (the next day
    he may send another). One statement and the row's lock alone: the
    trainer's reading (mark_read) takes the same row, so the one after
    waits and reads it anew: an edit after the reading changes nothing
    (READ_ALREADY), a reading after the edit has read the edited text.
    ValueError: empty, too long, none sent today (NOT_TODAY), read."""
    text = _message_text(body)
    with session_scope() as s:
        row = s.execute(sa_update(Message).where(
            Message.member_id == member_id, ~Message.from_staff, Message.day == config.today(),
            Message.read_at.is_(None)).values(body=text, edited_at=func.now()).returning(Message.id)).first()
        if row is None:
            sent = s.scalar(select(func.count()).select_from(Message).where(
                Message.member_id == member_id, ~Message.from_staff, Message.day == config.today()))
            raise ValueError(READ_ALREADY if sent else NOT_TODAY)
        return s.get(Message, row.id)


def editable_message(member_id: int) -> Message | None:
    """The member's message of today while he may still change it (not
    read by the trainer), else None: his window's "Uredi poruku"."""
    with session_scope() as s:
        return s.scalar(select(Message).where(Message.member_id == member_id, ~Message.from_staff,
                                              Message.day == config.today(), Message.read_at.is_(None)))


def send_staff_message(staff_id: int, member_id: int, body: str) -> Message:
    """A trainer's reply in a member's thread: no limit. ValueError: empty
    or too long; LookupError: no such member (staff have no thread)."""
    text = _message_text(body)
    with session_scope() as s:
        member = s.get(User, member_id)
        if member is None or member.is_trainer or _is_owner_email(member.email):
            raise LookupError(f"no member {member_id}")
        m = Message(member_id=member_id, sender_id=staff_id, from_staff=True, body=text, day=config.today())
        s.add(m)
        s.flush()
        return m


def _is_owner_email(email: str) -> bool:
    return bool(config.OWNER_EMAIL) and email.strip().lower() == config.OWNER_EMAIL


def _staff_clause():
    """An account that is staff (app._is_staff's rule in SQL): a trainer,
    or the owner by his email."""
    if not config.OWNER_EMAIL:
        return User.is_trainer
    return or_(User.is_trainer, func.lower(func.trim(User.email)) == config.OWNER_EMAIL)


def sent_today(member_id: int) -> bool:
    """Has the member sent today's one message?"""
    with session_scope() as s:
        return bool(s.scalar(select(func.count()).select_from(Message).where(
            Message.member_id == member_id, ~Message.from_staff, Message.day == config.today())))


def thread(member_id: int) -> list[Message]:
    """A member's thread, the newest CHAT_SHOWN messages, oldest first,
    each with its writer's account loaded (a reply shows its trainer's name)."""
    with session_scope() as s:
        rows = list(s.scalars(select(Message).where(Message.member_id == member_id)
                              .order_by(Message.id.desc()).limit(CHAT_SHOWN)))
        senders = {u.id: u for u in s.scalars(select(User).where(User.id.in_({m.sender_id for m in rows if m.sender_id})))}
        for m in rows:
            m.sender = senders.get(m.sender_id)
        return rows[::-1]


def mark_read(member_id: int, by_staff: bool) -> int:
    """The other side's messages in a member's thread read now: the
    member's, when staff open it; the trainer's, when the member does. How
    many."""
    with session_scope() as s:
        return s.execute(sa_update(Message).where(
            Message.member_id == member_id, Message.from_staff == (not by_staff), Message.read_at.is_(None))
            .values(read_at=func.now())).rowcount


def member_unread(member_id: int) -> int:
    """The trainer's replies the member has not opened: his bubble's dot."""
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(Message).where(
            Message.member_id == member_id, Message.from_staff, Message.read_at.is_(None))) or 0


def staff_unread() -> int:
    """The members' messages no staff member has opened: the admin bar's count."""
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(Message).where(
            ~Message.from_staff, Message.read_at.is_(None))) or 0


def inbox() -> list[Inbox]:
    """Every thread, the one with the newest message first: in two
    statements, whatever the number of members. A thread is its
    conversation (5.12.2026): the copies of messages sent to many and the
    automatic replies neither list it nor make its newest line, so a
    message to every member does not lift every thread over the ones a
    member wrote in (staff's list of sent ones has them)."""
    with session_scope() as s:
        newest = (select(func.max(Message.id).label("id"), Message.member_id,
                         func.count().filter(~Message.from_staff & Message.read_at.is_(None)).label("unread"))
                  .where(Message.broadcast_id.is_(None), ~Message.auto)
                  .group_by(Message.member_id).subquery())
        rows = s.execute(select(Message, newest.c.unread).join(newest, newest.c.id == Message.id)
                         .order_by(Message.id.desc())).all()
        members = {u.id: u for u in s.scalars(select(User).where(User.id.in_({m.member_id for m, _ in rows})))}
        return [Inbox(members[m.member_id], m, unread) for m, unread in rows]


def push_devices_of(user_id: int) -> list[PushDevice]:
    """One account's devices (a reply's notification goes to the member's,
    a message's to many test to its sender's)."""
    with session_scope() as s:
        return list(s.scalars(select(PushDevice).where(PushDevice.user_id == user_id).order_by(PushDevice.id)))


def staff_push_devices() -> list[PushDevice]:
    """Every staff account's devices (5.12.2026): a member's message in the
    chat's working hours is told to them, whoever switched them on (the
    trainer, the owner)."""
    with session_scope() as s:
        return list(s.scalars(select(PushDevice).join(User, User.id == PushDevice.user_id)
                              .where(_staff_clause()).order_by(PushDevice.id)))


# --- the chat's working hours (5.12.2026; models.ChatHours) ---

def chat_hours() -> dict[int, list[tuple[dtime, dtime]]]:
    """The working hours, weekday → its shifts in their order, each (from,
    until), the days with none left out; CHAT_HOURS_DEFAULT until staff
    first save theirs."""
    with session_scope() as s:
        rows = list(s.scalars(select(ChatHours)))
    if not rows:
        return {d: list(spans) for d, spans in CHAT_HOURS_DEFAULT.items()}
    found = {}
    for r in rows:
        spans = [(o, c) for o, c in ((r.opens, r.closes), (r.opens2, r.closes2)) if o is not None]
        if spans:
            found[r.weekday] = spans
    return found


def chat_open(now: datetime | None = None) -> bool:
    """Is it the chat's working hours now (by the Zagreb clock; `now` the
    moment, a test's)? In a shift of the day: from its "from" up to, not
    at, its "until"."""
    now = (now or datetime.now(config.TZ)).astimezone(config.TZ)
    at = now.time().replace(tzinfo=None)
    return any(opens <= at < closes for opens, closes in chat_hours().get(now.weekday(), []))


def set_chat_hours(hours: dict[int, list[tuple[dtime, dtime]]]) -> None:
    """Staff's working hours: every weekday written, those not in `hours`
    (or with no shift) without any. One statement that inserts or updates
    the seven rows, so two saves at once leave one of them whole, and no
    lock is taken. ValueError: a weekday outside 0–6, more than two shifts,
    an "until" not after its "from", a second shift that starts before the
    first has ended (the CHECKs hold the same)."""
    from .models import WEEKDAYS

    for day, spans in hours.items():
        if day not in range(7) or len(spans) > 2:
            raise ValueError(f"no weekday {day} or too many shifts")
        name = WEEKDAYS[day].capitalize()
        for opens, closes in spans:
            if not opens < closes:
                raise ValueError(BAD_HOURS.format(day=name))
        if len(spans) == 2 and spans[1][0] < spans[0][1]:
            raise ValueError(SECOND_AFTER.format(day=name))

    def at(day: int, n: int, i: int):
        spans = hours.get(day, [])
        return spans[n][i] if len(spans) > n else None

    rows = [{"weekday": d, "opens": at(d, 0, 0), "closes": at(d, 0, 1), "opens2": at(d, 1, 0), "closes2": at(d, 1, 1)}
            for d in range(7)]
    with session_scope() as s:
        ins = pg_insert(ChatHours).values(rows)
        s.execute(ins.on_conflict_do_update(index_elements=["weekday"], set_={
            "opens": ins.excluded.opens, "closes": ins.excluded.closes,
            "opens2": ins.excluded.opens2, "closes2": ins.excluded.closes2}))


# --- messages to many (5.12.2026; models.Broadcast) ---

def send_broadcast(sender_id: int, body: str, member_ids, audience: str) -> tuple[Broadcast, list[int]]:
    """A staff member's message to many members at once (the owner: "send a
    message via a push notification to all registered users … The same
    message they can read in their own chat as well"): the row, and a copy
    in the thread of each member among `member_ids` (an account that is
    staff, or none, is passed over: a member's thread is a member's), in
    one transaction. (the row, the members it went to.) ValueError: empty,
    too long, none of them a member (NO_RECIPIENTS)."""
    text = _message_text(body)
    with session_scope() as s:
        found = sorted(s.scalars(select(User.id).where(User.id.in_({int(i) for i in member_ids}),
                                                       ~_staff_clause(), User.email_verified)))
        if not found:
            raise ValueError(NO_RECIPIENTS)
        b = Broadcast(sender_id=sender_id, body=text, audience=audience[:40], recipients=len(found))
        s.add(b)
        s.flush()
        today = config.today()
        s.add_all(Message(member_id=m, sender_id=sender_id, from_staff=True, body=text, day=today, broadcast_id=b.id)
                  for m in found)
        s.flush()
        s.expunge(b)
        return b, found


def set_broadcast_pushed(broadcast_id: int, members: int) -> None:
    """On how many members' phones its notification landed, once sent."""
    with session_scope() as s:
        s.execute(sa_update(Broadcast).where(Broadcast.id == broadcast_id).values(pushed=members))


def broadcast_copies(broadcast_id: int) -> dict[int, tuple[int, int]]:
    """Each member's copy of a message to many, by his id: (its id, his
    unread messages with it, member_unread's count): what its notification
    to him carries since 10.12.2026, a tag of its own and the number on the
    app's icon (app._push_broadcast). One statement, whatever their number."""
    other = aliased(Message)
    unread = (select(func.count()).select_from(other)
              .where(other.member_id == Message.member_id, other.from_staff, other.read_at.is_(None))
              .correlate(Message).scalar_subquery())
    with session_scope() as s:
        return {uid: (mid, n) for uid, mid, n in s.execute(
            select(Message.member_id, Message.id, unread).where(Message.broadcast_id == broadcast_id))}


def sent_broadcasts(limit: int = BROADCASTS_SHOWN) -> list[Sent]:
    """Staff's list of the messages they sent to many, the newest first,
    each with its sender and how many members have opened it: three
    statements, whatever their number."""
    with session_scope() as s:
        rows = list(s.scalars(select(Broadcast).order_by(Broadcast.id.desc()).limit(limit)))
        ids = [b.id for b in rows]
        read = dict(s.execute(select(Message.broadcast_id, func.count()).where(
            Message.broadcast_id.in_(ids), Message.read_at.is_not(None)).group_by(Message.broadcast_id)).all()) if ids else {}
        senders = {u.id: u for u in s.scalars(select(User).where(User.id.in_({b.sender_id for b in rows if b.sender_id})))}
        return [Sent(b, senders.get(b.sender_id), read.get(b.id, 0)) for b in rows]


# ---------- push notifications (30.11.2026; qmt/push.py sends them) ----------

PUSH_DEVICES_MAX = 10        # a member's devices: a new one past it takes the oldest's place
PUSH_TEST_SECONDS = 10       # between two test notifications to one device


def push_keys() -> push.Keys:
    """The app's key pair, made the first time it is asked for. Two first
    askers at once each make one and one is stored: both read that one."""
    with session_scope() as s:
        row = s.get(PushKeys, 1)
        if row is None:
            new = push.new_keys()
            s.execute(pg_insert(PushKeys).values(id=1, private=new.private, public=new.public).on_conflict_do_nothing())
            row = s.scalar(select(PushKeys).where(PushKeys.id == 1))
        return push.Keys(row.private, row.public)


def add_push_device(user_id: int, endpoint: str, p256dh: str, secret: str) -> None:
    """Switch notifications on for `user_id` in the browser behind
    `endpoint` (its values already read: push.read_device). An address that
    is there, his or another's, becomes his with the new keys. The member's
    row is locked first (his devices are counted under it), then the
    devices'."""
    with session_scope() as s:
        s.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
        values = {"user_id": user_id, "p256dh": p256dh, "secret": secret, "created_at": func.clock_timestamp(),
                  "tested_at": None}
        s.execute(pg_insert(PushDevice).values(endpoint=endpoint, **values)
                  .on_conflict_do_update(constraint="uq_push_device", set_=values))
        kept = (select(PushDevice.id).where(PushDevice.user_id == user_id)
                .order_by(PushDevice.created_at.desc(), PushDevice.id.desc()).limit(PUSH_DEVICES_MAX))
        s.execute(sa_delete(PushDevice).where(PushDevice.user_id == user_id, PushDevice.id.not_in(kept)))


def has_push_device(user_id: int, endpoint: str) -> bool:
    """Whether the browser behind `endpoint` gets this member's notifications."""
    with session_scope() as s:
        return s.scalar(select(PushDevice.id).where(PushDevice.user_id == user_id,
                                                    PushDevice.endpoint == endpoint)) is not None


def drop_push_device(user_id: int, endpoint: str) -> None:
    """Switch them off there, if it is this member's."""
    with session_scope() as s:
        s.execute(sa_delete(PushDevice).where(PushDevice.user_id == user_id, PushDevice.endpoint == endpoint))


def forget_push_devices(devices: list[PushDevice]) -> None:
    """Forget devices their push service no longer knows; one switched on
    anew since it was read (new keys) stays."""
    with session_scope() as s:
        for d in devices:
            s.execute(sa_delete(PushDevice).where(PushDevice.id == d.id, PushDevice.secret == d.secret))


def push_devices() -> dict[int, list[PushDevice]]:
    """Every member's devices, by his id."""
    with session_scope() as s:
        found: dict[int, list[PushDevice]] = {}
        for d in s.scalars(select(PushDevice).order_by(PushDevice.id)):
            found.setdefault(d.user_id, []).append(d)
        return found


def claim_push_test(user_id: int, endpoint: str) -> PushDevice | None:
    """His device for a test notification, None when it is not his or had
    one less than PUSH_TEST_SECONDS ago: asked and stamped in one
    statement, so presses at once send one."""
    with session_scope() as s:
        return s.scalar(sa_update(PushDevice).where(
            PushDevice.user_id == user_id, PushDevice.endpoint == endpoint,
            or_(PushDevice.tested_at.is_(None),
                PushDevice.tested_at < func.now() - timedelta(seconds=PUSH_TEST_SECONDS)))
            .values(tested_at=func.now()).returning(PushDevice))


def next_cycle(m: Membership | None, today: date) -> tuple[date, date]:
    """What an uplata recorded on `today` buys: the plan's new (next_payment,
    dospijeće). One rule, which record_payment() follows and /clanarine
    states before the uplata is recorded. Since 9.12.2026 dospijeće is a
    week after the new payment day, which keeps the plan's days after Kraj
    (Membership.dospijece_for); a plan not held has none.

    The membership month is fixed (the owner, 29.10.2026): due 1.5., paying
    on 28.4., 1.5., 7.5. (the grace week, trained on trust) or 12.5. (locked
    out since 8.5.) all buy 1.5.-1.6., the month that began at the due date
    and has not ended. Only once that whole month has passed unpaid (a real
    gap) does a payment start a fresh month from that day: 2.6. buys
    2.6.-2.7. A plan never held starts from today. The month runs from Kraj
    whatever the payment day: due on 15.5. for a period to 1.5., an uplata
    buys 1.5.-1.6. too."""
    nxt = _add_month(_cycle_start(m, today))
    return nxt, (m.dospijece_for(nxt) if m is not None else nxt + timedelta(days=Membership.GRACE_DAYS))


def _cycle_start(m: Membership | None, today: date) -> date:
    """The first day the month an uplata recorded on `today` buys
    (next_cycle): the due date, Kraj (next_payment, whatever payment day
    staff set after it), while the month that began there still runs, else
    today (a gap, a plan never held, one held by termini, which has no due
    date: record_payment refuses it a month)."""
    due = m.next_payment if m is not None else None
    return due if due is not None and today < _add_month(due) else today


def uplata_dates(m: Membership | None, plan: str, today: date) -> tuple[date, date, date]:
    """What an uplata recorded on `today` sets by the app's own rule, as the
    dialog on /clanarine offers its three fields (7.12.2026, the trainer:
    "trebalp bi mi da ja mogu staviti pocetak clanarine, zavrsetak i datum
    placanja"): (Datum uplate, Početak, Kraj). By the month (next_cycle):
    today, the first day of the month it buys, and the next payment (the
    day the paid time ends and, unless staff set a later payment day, the
    next uplata is due; dospijeće a week after the payment day). The fourth
    date, "Sljedeća uplata" (9.12.2026), is not the rule's to set: the
    dialog offers Kraj and the plan's days after it (Membership.pay_day_for).
    By termini (SLOT_PLANS, whatever the row held
    before): today, today, and their last day, the same day next month
    (Pack.until, that day included). record_payment compares what staff
    send against these: left as they are, the uplata is the rule's."""
    return _rule_dates(m, plan in SLOT_PLANS, today)


def paid_spans(memberships, first: date) -> dict[int, list[tuple[date, date]]]:
    """The stretches each plan held by the month was paid for, by the
    membership's id, oldest first, each [start, end): what the calendar's
    tint needs of the past (the night of 30.11.2026), for a page whose days
    start on `first`. A membership keeps its running period alone, so they
    are worked out again from what was recorded since the row was made: its
    live uplate (a void one was undone, as if never made) and its live
    extensions, in their order, each by the rule that set the real dates
    (next_cycle on the day it was recorded, extend_membership); since
    7.12.2026 an uplata whose period staff typed by its typed dates
    (Payment.period_start, period_end): [Početak, Kraj), which ends what
    was paid before at Početak and joins it where it meets it. An uplata
    whose Datum uplate alone was typed is the rule's of the day it was
    recorded (its created_at), as every row's is: until then its paid_on.

    **Only what the records confirm**: the first of them is the uplata that
    made the row (recorded the day the row was made, and by the rule from
    that day, or with its period typed), and the last stretch ends exactly
    on the row's next_payment. Anything else (a row from before the ledger,
    dates set otherwise) has no entry, and its running period alone is
    coloured: a guess would show days he did not pay for. A plan removed
    and added again is a new row, so what was paid before it is not its
    own.

    No query for a page that starts within every plan's running period, or
    with no such plan; else two for the whole list."""
    today = config.today()
    need = {(m.user_id, m.plan): m for m in memberships
            if m.plan in SESSION_KINDS and not m.per_slot and m.cycle_bounds(m.last_paid_day(today))[0] > first}
    if not need:
        return {}
    users, plans = {u for u, _ in need}, {p for _, p in need}
    changes: dict[tuple[int, str], list[tuple]] = {key: [] for key in need}
    with session_scope() as s:
        paid = [(uid, plan, at, id_, (start, end)) for uid, plan, at, id_, start, end in s.execute(
            select(Payment.user_id, Payment.plan, Payment.created_at, Payment.id, Payment.period_start,
                   Payment.period_end).where(
                Payment.user_id.in_(users), Payment.plan.in_(plans), Payment.voided_at.is_(None),
                Payment.slots.is_(None)))]
        longer = s.execute(select(PlanExtension.user_id, PlanExtension.plan, PlanExtension.created_at,
                                  PlanExtension.id, PlanExtension.days).where(
            PlanExtension.user_id.in_(users), PlanExtension.plan.in_(plans), PlanExtension.voided_at.is_(None)))
        for kind, rows in ((0, paid), (1, longer)):
            for uid, plan, at, id_, what in rows:
                m = need.get((uid, plan))
                if m is not None and at >= m.created_at:
                    changes[(uid, plan)].append((at, kind, id_, what))
    found = {}
    for key, m in need.items():
        spans: list[tuple[date, date]] = []
        made = m.created_at.astimezone(config.TZ).date()
        confirmed = False                                # the first change is the uplata that made the row
        for i, (at, kind, _, what) in enumerate(sorted(changes[key])):
            if kind == 0:
                day, (start, end_) = at.astimezone(config.TZ).date(), what     # the day the rule ran
                confirmed = confirmed or (i == 0 and day == made)
                if start is not None:                    # typed: [Početak, Kraj), what was paid ends at Početak
                    spans = [(a, min(b, start)) for a, b in spans if a < start]
                    if spans and spans[-1][1] == start:
                        spans[-1] = (spans[-1][0], end_)
                    else:
                        spans.append((start, end_))
                    continue
                end = spans[-1][1] if spans else None
                # next_cycle's next payment, from a stand-in of the plan as it
                # stood (its Kraj alone: the payment day is no part of it)
                nxt = _add_month(_cycle_start(SimpleNamespace(next_payment=end) if spans else None, day))
                if spans and day < _add_month(end):
                    spans[-1] = (spans[-1][0], nxt)
                else:
                    spans.append((day, nxt))
            elif spans:
                spans[-1] = (spans[-1][0], spans[-1][1] + timedelta(days=what))
            else:
                break                                    # longer before it was paid: no record of its start
        if confirmed and spans and spans[-1][1] == m.next_payment:
            found[m.id] = spans
    return found


def trust_counts(memberships) -> dict[tuple[int, str], int]:
    """Each membership's live termini from Kraj (next_payment) through
    dospijeće, unpaid: its grace week, and since 9.12.2026 the days before
    a payment day staff set after Kraj too (Membership.pay_day; they belong
    to the month that began at Kraj, which an uplata buys): booked and
    trained on trust (since 28.11.2026 with
    the trainings staff made him outside a termin against the plan on those
    days), by (user_id, plan), in ONE statement for the whole list
    (29.11.2026: /clanarine asked trust_bookings, three queries of its own,
    for every lapsed plan on the page). The numbers are _cycle_used's, the
    paket's one count, over [next_payment, dospijeće + 1 day): the bounds
    are computed here as _cycle_used computes them (Zagreb midnights) and
    sent as a VALUES list, each window's two counts its correlated
    subqueries. While the plan is lapsed they are unpaid (/clanarine's
    amber note); any uplata moves next_payment on, and they stop counting,
    whichever month it buys. A pair with none is 0; no membership, no
    query."""
    from sqlalchemy import Date as SqlDate, DateTime, Integer, String, column, values

    wins = []
    for m in memberships:
        if m.per_slot:                       # paid before they are booked: none on trust
            continue
        start, end = m.next_payment, m.dospijece + timedelta(days=1)
        wins.append((m.user_id, m.plan, start, end,
                     datetime.combine(start, datetime.min.time(), tzinfo=config.TZ),
                     datetime.combine(end, datetime.min.time(), tzinfo=config.TZ)))
    if not wins:
        return {}
    w = values(column("user_id", Integer), column("plan", String), column("d0", SqlDate), column("d1", SqlDate),
               column("lo", DateTime(timezone=True)), column("hi", DateTime(timezone=True)), name="w").data(wins)
    booked = (select(func.count()).select_from(Booking)
              .join(TrainingSession, TrainingSession.id == Booking.session_id)
              .where(Booking.user_id == w.c.user_id, TrainingSession.kind == w.c.plan, ~TrainingSession.canceled,
                     TrainingSession.starts_at >= w.c.lo, TrainingSession.starts_at < w.c.hi)
              .correlate(w).scalar_subquery())
    made = (select(func.count()).select_from(GymTraining)
            .where(GymTraining.user_id == w.c.user_id, GymTraining.plan == w.c.plan,
                   GymTraining.session_id.is_(None), GymTraining.held_on >= w.c.d0, GymTraining.held_on < w.c.d1)
            .correlate(w).scalar_subquery())
    with session_scope() as s:
        rows = s.execute(select(w.c.user_id, w.c.plan, booked + made)).all()
    return {(uid, plan): int(n or 0) for uid, plan, n in rows}


# The methods of an uplata staff record by hand (/clanarine): the ones an
# undo may take back (db.void_last_payment), the ones that keep `before`.
# Recorded since 30.11.2026 as "dvorana" (models.PAYMENT_METHODS: no page
# asks or says how it was paid); gotovina and kartica are the rows before it.
MANUAL_METHODS = ("dvorana", "gotovina", "kartica")
NO_UNDO = "Nema uplate koja se može poništiti."
UNDO_EXTENSION_FIRST = "Nakon te uplate članarina je produljena — prvo poništi produljenje."
# "Produlji" (30.11.2026, extend_membership): the most days one extension
# adds (longer: extend again) and the most trainings added with it.
EXTEND_MAX_DAYS, EXTEND_MAX_EXTRA = 180, 16
BAD_EXTENSION = f"Upiši od 1 do {EXTEND_MAX_DAYS} dana i od 0 do {EXTEND_MAX_EXTRA} dodatnih treninga."
NO_PLAN_TO_EXTEND = "Član više nema ovu članarinu."
NO_SLOTS_TO_EXTEND = "Nema neiskorištenih termina koji bi se produljili."
NO_EXTENSION_UNDO = "Nema produljenja koje se može poništiti."
# an account deleted while one of its plans was being written (delete_account)
ACCOUNT_GONE = "Član više nema račun."
# An uplata's dates typed by staff (7.12.2026, record_payment's `paid_on`,
# `start`, `end`): how far back and ahead they may go, and the refusals,
# in the order they are asked (the dialog on /clanarine says the same
# sentences as the dates are picked).
TYPED_BACK_DAYS, TYPED_SPAN_DAYS = 366, 400
PAID_AHEAD = "Datum uplate ne može biti nakon današnjeg dana."
PAID_TOO_OLD = f"Datum uplate može biti najviše {TYPED_BACK_DAYS} dana unatrag."
START_TOO_OLD = f"Početak može biti najviše {TYPED_BACK_DAYS} dana unatrag."
START_AHEAD = "Početak ne može biti nakon današnjeg dana."
# the one later Početak: the running plan's own next payment, the rule's for a renewal paid early
START_AHEAD_BUT = "Početak ne može biti nakon današnjeg dana, osim {} (sljedeća uplata)."
END_NOT_AFTER = "Kraj mora biti nakon početka."
END_BEFORE_START = "Zadnji dan termina ne može biti prije prvog."
END_TOO_FAR = f"Kraj može biti najviše {TYPED_SPAN_DAYS} dana nakon početka."
END_PAST = "Kraj ne može biti prije današnjeg dana."
# the same later Početak where the plan's payment day is after its Kraj
# (9.12.2026): "sljedeća uplata" is that other day, so this one is named by
# what it is, the end of the period
START_AHEAD_END = "Početak ne može biti nakon današnjeg dana, osim {} (kraj razdoblja)."
# "Sljedeća uplata", the fourth date (9.12.2026; Membership.pay_day): against
# the Kraj it follows (the uplata's, or the plan's for "Odgodi uplatu"), never
# before it, at most Membership.PAY_SHIFT_MAX days after it; a plan held by
# termini has no such day
PAY_DAY_BEFORE_END = "Sljedeća uplata ne može biti prije kraja razdoblja."
PAY_DAY_TOO_FAR = (f"Sljedeća uplata može biti najviše {Membership.PAY_SHIFT_MAX} "
                   f"{plural(Membership.PAY_SHIFT_MAX, 'dan', 'dana', 'dana')} nakon kraja razdoblja.")
NO_PAY_DAY_BY_SLOT = "Plan po terminima nema datum sljedeće uplate."
# "Treninga u razdoblju" (10.12.2026, Membership.period_sessions): the most a
# period may have, and the refusals of its number, the uplata's box's and the
# row's "Treninga" alike (the dialogs say the same sentence as it is typed)
PERIOD_SESSIONS_MAX = 300
PERIOD_SESSIONS_BAD = f"Upiši od 1 do {PERIOD_SESSIONS_MAX} treninga."
NO_PERIOD_SESSIONS_BY_SLOT = "Plan po terminima nema broj treninga u razdoblju."
NO_PERIOD_SESSIONS_NO_PAKET = "Plan bez paketa nema broj treninga u razdoblju."
# staff's note on an uplata (10.12.2026, Payment.note): the uplata a form names
# is not one of that member's plan, or it was undone
NOTE_NO_PAYMENT = "Uplata nije pronađena ili je poništena."


def _membership_state(m: Membership | None) -> dict:
    """A membership as Payment.before keeps it, the moment before an uplata
    changes it: {"existed": False} for none, else its dates (ISO), its
    paket, its tier, its two Stripe fields, its extension and, held by
    termini, what each uplata bought, both as stored; since 10.12.2026,
    where it has some, its periods' numbers of trainings
    ("period_sessions", as stored: void_last_payment puts back the one of
    the period the undone uplata set), and no key where it has none."""
    if m is None:
        return {"existed": False}
    state = {"existed": True, "paid_on": m.paid_on.isoformat(),
             "next_payment": m.next_payment.isoformat() if m.next_payment is not None else None,
             "packs": m.packs, "sessions_per_cycle": m.sessions_per_cycle, "tier": m.tier,
             "stripe_subscription_id": m.stripe_subscription_id, "cancel_at_period_end": bool(m.cancel_at_period_end),
             "extended": m.extended}
    if m.period_sessions:
        state["period_sessions"] = m.period_sessions
    return state


def _periods_text(numbers: dict[date, int]) -> str | None:
    """Membership.period_sessions as stored: each period's number by its
    first day (ISO), in the days' order; None for none."""
    return _json({day.isoformat(): n for day, n in sorted(numbers.items())}) if numbers else None


def _set_periods(m: Membership, numbers: dict[date, int]) -> None:
    """Store `numbers` as m's periods' numbers, and nothing where they are
    what it holds already (the column's text left as it is)."""
    if numbers != m.period_numbers:
        m.period_sessions = _periods_text(numbers)


def whole_months(start: date, end: date) -> tuple[int, int]:
    """A period [start, end) in whole months and the days left (10.12.2026):
    `k`, the most times `start` moves by the app's month step (add_month,
    chained as k monthly uplate in a row move Kraj: 31.1. → 28.2. → 28.3.)
    without passing `end`, and `rest`, the days from there to `end`."""
    k, at = 0, start
    while _add_month(at) <= end:
        at, k = _add_month(at), k + 1
    return k, (end - at).days


def sessions_for_period(paket: int | None, start: date, end: date) -> int | None:
    """The trainings a paid period [start, end) of a plan with `paket` a
    month allows by the rule (10.12.2026, "Treninga u razdoblju"; the owner:
    "Yes, proportional scaling by days … The default in that box is scaled
    as we agreed, but he can change it whenever"): None for a plain month (k
    1 and nothing left, whole_months: the paket itself, nothing stored) and
    for a plan without a paket; `paket` × k for k whole months (1.12.–1.2.
    with 12: 24, one count for the two; "Is 24 as one count for two months
    right?": "yes"); else `paket` × (k + rest / 30) rounded half up, at
    least 1 (12 for 1.12.–15.1.: 18; for 15.12.–1.1.: 7). The uplata's
    dialog on /clanarine offers it with its own copy of this rule
    (clanarine.html), held to the same answers by tests/test_clanarina.py."""
    if not paket:
        return None
    k, rest = whole_months(start, end)
    if rest <= 0:
        return paket * k if k >= 2 else None
    return max(1, (2 * paket * (30 * k + rest) + 30) // 60)        # half up, in whole numbers


def clean_note(text: str | None) -> str | None:
    """Staff's note on an uplata as stored (10.12.2026, Payment.note): one
    line, its spaces single (clean_name, as a slot's hint), cut to
    PAYMENT_NOTE_MAX characters; None for none."""
    return clean_name(clean_name(text or "")[:PAYMENT_NOTE_MAX]) or None


def _set_packs(m: Membership, packs) -> None:
    """Store what each uplata bought (Membership.packs)."""
    m.packs = _json([{"id": p.id, "n": p.n, "since": p.since.astimezone(config.TZ).isoformat(),
                      "until": p.until.isoformat()} for p in packs])


def _member_locked(s: Session, user_id: int) -> None:
    """The member's row FOR NO KEY UPDATE (29.11.2026): record_payment and
    void_last_payment take it first, then the membership's row, so every
    write to one member's plans and ledger takes turns, a plan he does not
    hold yet too (no membership row to lock: two first uplate at once met
    the unique rule, an IntegrityError). NO KEY UPDATE, not UPDATE: book()
    and the other inserts that point at the member take FOR KEY SHARE for
    their foreign key, which this one lets through (book() holds the
    membership's row by then: FOR UPDATE here would deadlock it).

    No row (7.12.2026: staff may delete an account, delete_account, and an
    uplata sent at that moment waits here for the deletion, then finds no
    one): BookingError ACCOUNT_GONE, nothing written, where the plan's row
    would have met the missing member's key, an IntegrityError."""
    if s.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True)).first() is None:
        raise BookingError(ACCOUNT_GONE)


def _rule_dates(m: Membership | None, by_slot: bool, today: date) -> tuple[date, date, date]:
    """uplata_dates by the way the uplata is held: by termini (`by_slot`)
    or by the month."""
    if by_slot:
        return today, today, _add_month(today)
    start = _cycle_start(m, today)
    return today, start, _add_month(start)


def _typed_refusal(m: Membership | None, by_slot: bool, paid: date, start: date, end: date,
                   today: date, pay_day: date | None = None) -> str | None:
    """The first rule an uplata's typed dates break (7.12.2026), its
    sentence; None when they keep every one. Datum uplate: not after today,
    at most TYPED_BACK_DAYS back. Početak: at most TYPED_BACK_DAYS back and
    not after today, but for the running plan's own next payment (by the
    month, a renewal paid early: the rule's Početak; named "kraj razdoblja"
    where the plan's payment day is after it, 9.12.2026). Kraj: after Početak
    (by termini, their last day, not before it), at most TYPED_SPAN_DAYS
    after it, and not before today. Last, by the month, "Sljedeća uplata"
    (`pay_day`, 9.12.2026, None as offered): _pay_day_refusal against this
    Kraj. The rule's own dates keep them all."""
    oldest = today - timedelta(days=TYPED_BACK_DAYS)
    if paid > today:
        return PAID_AHEAD
    if paid < oldest:
        return PAID_TOO_OLD
    if start < oldest:
        return START_TOO_OLD
    due = m.next_payment if m is not None and not by_slot and not m.per_slot else None
    if start > today and start != due:
        later = START_AHEAD_END if m is not None and m.pay_shift_days else START_AHEAD_BUT
        return later.format(f"{due:%-d.%-m.%Y.}") if due is not None and due > today else START_AHEAD
    if end < start or (end == start and not by_slot):
        return END_BEFORE_START if by_slot else END_NOT_AFTER
    if end > start + timedelta(days=TYPED_SPAN_DAYS):
        return END_TOO_FAR
    if end < today:
        return END_PAST
    return _pay_day_refusal(end, pay_day) if pay_day is not None else None


def _pay_day_refusal(end: date, day: date) -> str | None:
    """The rule "Sljedeća uplata" `day` breaks against the Kraj `end` it
    follows (9.12.2026), its sentence; None when it keeps it: not before
    Kraj, at most Membership.PAY_SHIFT_MAX days after it. The uplata's
    fourth date and "Odgodi uplatu" (set_pay_day) ask it alike."""
    if day < end:
        return PAY_DAY_BEFORE_END
    if day > end + timedelta(days=Membership.PAY_SHIFT_MAX):
        return PAY_DAY_TOO_FAR
    return None


def _typed_marks(m: Membership | None, start: date, end: date, today: date) -> str | None:
    """Membership.extended once an uplata by the month with typed dates
    makes [start, end) a cycle (7.12.2026; the trainer: "ljudi su platili
    1.12 za 12. mj"), `m` as it was before it: the boundaries cycle_bounds
    keeps, so that it answers [start, end) for those days, runs on by months
    from `end` after them, and leaves the cycles before `start` as they were
    from the one that holds his last paid day on (a renewal paid early still
    counts this month's paket in this month's days; a Početak inside one
    ends that one there). A plan new, or after a gap (the rule would start
    afresh, and record_payment drops the old grid then too): [start, end)
    alone.

    `extended`'s marks are generalised, not a new column: every count of a
    cycle reads them already (cycle_bounds), so that stays the one place a
    cycle is computed. An extension whose cycle stays whole and first keeps
    its days and its trainings; else the marks carry 0 and 0, which is no
    extension (Membership.extended_on): a typed cycle says no "Produljeno
    za", offers no "Poništi produljenje" (PlanExtension's alone) and a
    later "Produlji" of it works as on any cycle. Marks a month grid gives
    anyway are left out, and none at all (NULL) when [start, end) is the
    month back from `end` and nothing else needs keeping: as the rule's own
    uplata would leave it."""
    if m is None or today >= _add_month(m.next_payment):
        marks, days, extra = [start, end], 0, 0
    else:
        ext = m.extension
        first = m.cycle_bounds(start - timedelta(days=1))[0]
        lo = min(first, m.cycle_bounds(m.last_paid_day(today))[0])
        kept = [first]
        while kept[0] > lo:                      # every cycle from his last paid day's to Početak
            kept.insert(0, m.cycle_bounds(kept[0] - timedelta(days=1))[0])
        marks = kept + [start, end]
        whole = ext is not None and ext.days > 0 and marks[:2] == list(ext.marks[:2])
        days, extra = (ext.days, ext.extra) if whole else (0, 0)
    if not days:
        while len(marks) > 2 and marks[0] == _sub_month(marks[1]):
            del marks[0]
        if marks == [_sub_month(end), end]:
            return None
    return _json({"marks": [d.isoformat() for d in marks], "days": days, "extra": extra})


def record_payment(user_id: int, plan: str, method: str = "dvorana",
                   amount_eur=None, stripe_invoice_id: str | None = None,
                   stripe_subscription_id: str | None = None,
                   sessions_per_cycle: int | None = None,
                   tier: str | None = None, slots: int | None = None,
                   paid_on: date | None = None, start: date | None = None,
                   end: date | None = None, pay_day: date | None = None,
                   period_sessions: int | None = None, note: str | None = None) -> Membership:
    """An uplata — recorded by staff in the gym, or a paid Stripe invoice:
    start the plan or prolong it by a month.

    Each uplata restates the plan's tier: grupni's treninga a month
    (`sessions_per_cycle`), and the online plan's QMove tier (`tier`, one of
    ONLINE_TIERS; none named, or one that is no tier: the tier the row has,
    "start", the base tier, for a new one — so a Stripe renewal, which names
    none, never demotes a member). No other plan has a tier: theirs is NULL
    whatever is passed.

    The membership month is fixed (next_cycle): it runs from due date to due
    date and never moves while the client keeps paying. Paying early, in the
    grace week, or after dospijeće while the month that began at the due date
    is still running all buy that same month; only a payment after a whole
    month passed unpaid starts afresh from today (nobody owes "back months"
    for time the gym wasn't used). Until 29.10.2026 a lapsed plan restarted
    from today, which let a client pay on the last grace day every month and
    get five weeks for four.

    Every call also appends to the `payments` ledger — memberships hold only
    the current cycle, the ledger holds the owner's history; a row is never
    deleted or rewritten, a mistaken one is marked void (void_last_payment).
    A manual uplata (MANUAL_METHODS) keeps in its row the membership as it
    was just before it (Payment.before, _membership_state:
    {"existed": false} for a plan not held), what an undo puts back; a
    Stripe invoice keeps none (29.11.2026). A Stripe invoice id already in
    the ledger means a redelivered webhook: the current membership is
    returned untouched, no second month is granted.

    `slots` (30.11.2026): an uplata of a plan sold by termini (SLOT_PLANS)
    buys that many, 1 to SLOTS_MAX, instead of a month, for a month from
    today (Pack: the last day is the same day next month). What an earlier
    uplata bought keeps its own date: only staff's "Produlji" moves one
    (extend_membership). Termini he has used with no uplata to cover them
    (one undone since) are covered by this one first: it starts with the
    earliest of them. One who still holds the plan by the month from
    before comes over to termini with it: his month ends there. Without
    `slots` the uplata is a month's, which a plan held by termini refuses (a
    ValueError: no caller may turn bought termini into a month).

    An extension (30.11.2026, extend_membership) stays with the cycle it
    lengthened: an uplata for the month after it keeps it (a member who pays
    ahead is still in that cycle), one that starts afresh from today drops
    it (its boundaries are no longer the plan's). The plan's payment day
    after Kraj (Membership.pay_shift_days, 9.12.2026) stays as it is too,
    whatever the uplata, Stripe's included: the new Kraj has the same days
    after it. Only the fourth date below changes it.

    **The dates staff typed** (7.12.2026; the trainer: "treba mi ovlast da
    sve sve datume mogu rucno stavljati … ljudi su platili 1.12 za 12. mj";
    the owner: "he should be able to change all dates manually what means
    start, end … and date of payment"): `paid_on` (Datum uplate), `start`
    (Početak, the first day the uplata covers) and `end` (Kraj: by the month
    the next payment, the day the paid time ends; by termini their last
    day), a manual uplata's alone (Stripe's path never takes them: a
    ValueError). One not sent is the rule's (uplata_dates). They are checked
    under the locks against the plan as it is then (_typed_refusal: a
    BookingError with its sentence, nothing written). Left as the rule sets
    them, the uplata is exactly the rule's: the same rows, the same
    `before`, nothing new set. Datum uplate alone typed: it is the
    membership's and the ledger's paid_on, the period the rule's. Početak or
    Kraj typed: by the month, next_payment is Kraj and [Početak, Kraj) a
    cycle (_typed_marks; dospijeće a week after its payment day, as
    always); by
    termini, the uplata's termini last to Kraj and run from the start of
    Početak's day (Početak left as the rule's: from now, or from the first
    use no uplata covers, as the rule's do). The ledger's row keeps the
    period (Payment.period_start, period_end; NULL for the rule's), and
    `before` as any manual uplata: "Poništi zadnju uplatu" brings back
    exactly what was (but the payment day's distance, below).

    **The fourth date, "Sljedeća uplata"** (9.12.2026; the owner: "a new
    date called 'datum iduceg placanja' when the dospijece period of 7 days
    starts ticking for that particular user. The default for 'datum iduceg
    placanja' for each user is the same as 'kraj', but he can change it for
    some users like the ones paying on the 15. of the month"): `pay_day`,
    by the month alone (by termini, or on Stripe's path: a ValueError, as
    the typed dates there). None, or the day the dialog offers (this Kraj
    and the plan's days after it): nothing about the uplata changes. Typed:
    the plan's days after Kraj become `pay_day` − this uplata's Kraj (0 is
    NULL), the other three typed or not; it types no period. Checked after
    the three (_typed_refusal: not before Kraj, at most PAY_SHIFT_MAX days
    after it), nothing written when refused. An undo of the uplata does not
    bring back the days it replaced: they are the plan's standing
    arrangement, kept in no `before`.

    **The period's number of trainings** (10.12.2026, "Treninga u
    razdoblju"; the owner: "Yes, proportional scaling by days … Then a new
    box appears where he can enter the number of trainings the user paid
    for. The default in that box is scaled as we agreed, but he can change
    it whenever"): an uplata by the month of a plan with a paket
    (`sessions_per_cycle`), staff's alone, gives the period it buys, the
    cycle [its first day, Kraj), the number sessions_for_period gives its
    dates, or where they are no whole number of months the one staff typed
    (`period_sessions`, 1 to PERIOD_SESSIONS_MAX, else BookingError
    PERIOD_SESSIONS_BAD after the dates' refusals, nothing written; a
    number sent for whole months is not read: the box is not shown there).
    None, or the paket itself, stores nothing for it: a plain month is
    exactly the rule's uplata. Kept in Membership.period_sessions by the
    period's first day; the other periods' numbers stay as they are (a
    renewal paid early keeps the running period's). Stripe's path neither
    sets nor clears one, and a number given there, for termini or without
    a paket is a ValueError.

    **Staff's note** (`note`, 10.12.2026): one line cleaned (clean_note),
    kept on the ledger's row (Payment.note), any plan; none is NULL, the
    uplata otherwise exactly as without it. Stripe's path writes none (a
    ValueError, as its dates).

    Under the member's row (_member_locked, FOR NO KEY UPDATE), then the
    membership's (FOR UPDATE), since 29.11.2026: two first uplate of one
    plan at once took no lock (there was no row) and the second met the
    unique rule, an IntegrityError. Now they take turns: the second, made
    after the first, extends the month the first started (a renewal, its
    `before` the first one's result), as it would a minute later; typed
    dates are checked against the plan the first one left. An account
    deleted meanwhile (delete_account) is BookingError ACCOUNT_GONE.
    """
    if slots is not None and (plan not in SLOT_PLANS or not 1 <= slots <= SLOTS_MAX):
        raise ValueError(f"not an uplata of termini: {plan}, {slots}")
    typed = paid_on is not None or start is not None or end is not None
    manual = method in MANUAL_METHODS and not stripe_invoice_id and not stripe_subscription_id
    if (typed or pay_day is not None or period_sessions is not None or note is not None) and not manual:
        raise ValueError("an uplata's dates are staff's to type: a card payment never carries them")
    if pay_day is not None and slots is not None:
        raise ValueError("termini have no payment day: an uplata of them never carries one")
    if period_sessions is not None and (slots is not None or not sessions_per_cycle):
        raise ValueError("only a paket's period has a number of trainings: termini and no paket never carry one")
    note = clean_note(note)
    today = config.today()
    with session_scope() as s:
        _member_locked(s, user_id)
        m = _membership(s, user_id, plan, lock=True)
        if stripe_invoice_id and s.scalar(select(Payment.id).where(
                Payment.stripe_invoice_id == stripe_invoice_id)):
            return m
        # the dates: the rule's, or as staff typed them, checked against the plan as it is now
        rule = _rule_dates(m, slots is not None, today)
        paid, start, end = (given if given is not None else ruled
                            for given, ruled in zip((paid_on, start, end), rule))
        if typed or pay_day is not None:
            refused = _typed_refusal(m, slots is not None, paid, start, end, today, pay_day)
            if refused:
                raise BookingError(refused)
        # the period's number of trainings (10.12.2026): typed, read where the
        # dates are no whole number of months (the dialog's box), checked after them
        if period_sessions is not None and whole_months(start, end)[1] <= 0:
            period_sessions = None
        if period_sessions is not None and not 1 <= period_sessions <= PERIOD_SESSIONS_MAX:
            raise BookingError(PERIOD_SESSIONS_BAD)
        period = (start, end) if (start, end) != rule[1:] else (None, None)       # (None, None): the rule's
        # what an undo puts back, read before anything changes it (a manual uplata alone)
        before = _json(_membership_state(m)) if method in MANUAL_METHODS and not stripe_invoice_id else None
        if slots is not None:
            if m is None:
                m = Membership(user_id=user_id, plan=plan)
                s.add(m)
            owed = [u.at for u in m.unpaid_uses] if m.per_slot else []
            m.packs = m.packs or "[]"
            m.paid_on, m.next_payment, m.extended, m.sessions_per_cycle, m.tier = paid, None, None, None, None
            p = Payment(user_id=user_id, plan=plan, method=method, paid_on=paid, amount_eur=amount_eur,
                        slots=slots, before=before, period_start=period[0], period_end=period[1], note=note)
            s.add(p)
            s.flush()                                    # its id names its termini
            # from now, or the first use no uplata covers; Početak typed: from its day's start
            since = (min([datetime.now(config.TZ), *owed]) if start == rule[1]
                     else datetime.combine(start, dtime.min, tzinfo=config.TZ))
            _set_packs(m, [*m.bought, Pack(p.id, slots, since, end)])
            s.flush()
            fill_slots(s, [m])
            return m
        if m is not None and m.per_slot:
            raise ValueError(f"{plan} is held by termini: an uplata of a month says nothing about them")
        if m is None:
            m = Membership(user_id=user_id, plan=plan, paid_on=paid, next_payment=end,
                           extended=_typed_marks(None, start, end, today) if period[0] else None)
            s.add(m)
        else:
            if period[0]:                                # [Početak, Kraj) a cycle, the ones before it kept
                m.extended = _typed_marks(m, start, end, today)
            elif today >= _add_month(m.next_payment):    # next_cycle starts afresh: a grid of its own
                m.extended = None
            m.paid_on, m.next_payment = paid, end
        if pay_day is not None:                          # "Sljedeća uplata" typed: its days after this Kraj
            m.pay_shift_days = (pay_day - end).days or None
        if stripe_subscription_id:
            # a paid invoice is proof the subscription is live again
            m.stripe_subscription_id = stripe_subscription_id
            m.cancel_at_period_end = False
        m.sessions_per_cycle = sessions_per_cycle        # each uplata (re)states the tier
        # the online tier: the one named; none named (the Stripe webhook, which
        # knows no tiers yet), the row's own, "start" for a new row
        if plan == "online":
            m.tier = tier if tier in ONLINE_TIERS else (m.tier if m.tier in ONLINE_TIERS else "start")
        else:
            m.tier = None
        if manual:                                       # the period it buys: its own number, or the paket's
            n = period_sessions if period_sessions is not None else sessions_for_period(sessions_per_cycle, start, end)
            numbers, own = m.period_numbers, m.cycle_bounds(end - timedelta(days=1))[0]
            if n is None or n == sessions_per_cycle:
                numbers.pop(own, None)
            else:
                numbers[own] = n
            _set_periods(m, numbers)
        s.add(Payment(user_id=user_id, plan=plan, method=method, paid_on=paid, amount_eur=amount_eur,
                      stripe_invoice_id=stripe_invoice_id, before=before,
                      period_start=period[0], period_end=period[1], note=note))
        s.flush()
        return m


def void_last_payment(user_id: int, plan: str, by: int | None,
                      payment_id: int | None = None) -> tuple[Payment, Membership | None]:
    """"Poništi zadnju uplatu" (29.11.2026; the owner: "the 'Poništi zadnju
    uplatu' is a button for the admins only right?", staff on /clanarine):
    the member's NEWEST uplata of `plan` that is not void (by id) undone,
    when it is a manual one that kept a `before` and the membership still
    stands (a plan since removed with "Ukloni" has nothing to undo). In one
    transaction the membership goes back to `before` (its paid_on,
    next_payment, sessions_per_cycle, tier, the two Stripe fields, its
    extension and its termini; never its payment day's days after Kraj,
    9.12.2026, which stay as they are, even ones the undone uplata typed),
    or is deleted when the plan was not held before it
    (`existed` false), and the payment is marked void: `voided_at` now,
    `voided_by` `by` (the staff member). Nothing else changes: the bookings
    and trainings made meanwhile stay, and the grace week's count and the
    booking rules read the dates as they are now. Undone, the uplata before
    it is the newest and may be undone in turn.

    `payment_id`, the uplata the page showed (its form posts it): it must be
    that newest one, so two undo requests at once (a double send, two staff
    on the page) undo one uplata, not that one and the one before it, and a
    page drawn before a newer uplata never undoes the newer one. None: the
    newest, whichever.

    While the plan's extension made after that uplata stands
    (_extension_on_top, 30.11.2026) the uplata is not undone: `before` is
    from before the extension, which would be lost without a word. Refused
    with UNDO_EXTENSION_FIRST; undo the extension, then the uplata.

    The periods' numbers of trainings (10.12.2026, Membership.period_sessions)
    are not put back whole: the number of the period the undone uplata
    bought (the cycle that ends on its Kraj) goes with it, or becomes what
    `before` held for that day where an older period began on it; every
    other period's stays as it is now, so a number staff set meanwhile on
    the running period is not undone with an uplata that did not set it.

    Under the member's row, then the membership's (_member_locked, as
    record_payment: an undo and a new uplata at once take turns, one order
    or the other). Anything else is BookingError NO_UNDO ("Nema uplate koja
    se može poništiti."), nothing changed. Returns the voided payment and
    the membership as it is now (None when the plan was removed)."""
    with session_scope() as s:
        _member_locked(s, user_id)
        m = _membership(s, user_id, plan, lock=True)
        p = _newest_live(s, Payment, user_id, plan)
        prior = p.prior if p is not None else None
        if (m is None or p is None or p.method not in MANUAL_METHODS or prior is None
                or (payment_id is not None and p.id != payment_id)):
            raise BookingError(NO_UNDO)
        if _extension_on_top(_newest_live(s, PlanExtension, user_id, plan), p):
            raise BookingError(UNDO_EXTENSION_FIRST)
        # the period this uplata bought, read before the dates go back: its number goes with it
        own = m.cycle_bounds(m.next_payment - timedelta(days=1))[0] if p.slots is None and not m.per_slot else None
        if prior["existed"]:
            if own is not None:
                numbers, was = m.period_numbers, Membership.read_periods(prior.get("period_sessions"))
                numbers.pop(own, None)
                if own in was:
                    numbers[own] = was[own]
                _set_periods(m, numbers)
            m.paid_on, m.next_payment = prior["paid_on"], prior["next_payment"]     # Payment.prior: dates
            m.sessions_per_cycle = prior.get("sessions_per_cycle")
            m.tier = prior.get("tier")
            m.stripe_subscription_id = prior.get("stripe_subscription_id")
            m.cancel_at_period_end = bool(prior.get("cancel_at_period_end"))
            m.extended = prior.get("extended")           # none in a `before` from before 30.11.2026
            m.packs = prior.get("packs")
            fill_slots(s, [m])
            kept = m
        else:
            s.delete(m)
            kept = None
        p.voided_at, p.voided_by = datetime.now(config.TZ), by
        s.flush()
        return p, kept


def _newest_live(s: Session, model, user_id: int, plan: str):
    """The plan's newest row of `model` (Payment or PlanExtension) that is
    not void, by id; None for none."""
    return s.scalar(select(model).where(model.user_id == user_id, model.plan == plan, model.voided_at.is_(None))
                    .order_by(model.id.desc()).limit(1))


def _extension_on_top(ext: PlanExtension | None, p: Payment | None) -> bool:
    """Is the plan's newest live extension newer than its newest live
    uplata? The two ledgers count their own ids, so an extension keeps the
    newest uplata of its moment (PlanExtension.payment_id): it is the newer
    one while no later uplata stands. Of the two, the newer alone may be
    undone, so a plan's changes come off in the order they went on."""
    if ext is None:
        return False
    return p is None or (ext.payment_id is not None and ext.payment_id >= p.id)


def extend_membership(user_id: int, plan: str, days: int, extra: int = 0,
                      by: int | None = None, pack: int | None = None) -> Membership:
    """"Produlji" (30.11.2026, staff alone, on /clanarine; the owner: "Amir
    and admins should be able to extend the training plan of any user at any
    given time for a certain amount of days. This means the 'datum
    dospijeca' and everything else just translates"): `days` (1 to
    EXTEND_MAX_DAYS) added to the plan's next payment, and with it to all
    that is read from that date: the payment day (its days after Kraj kept,
    9.12.2026), dospijeće, the termini he may book, the grace week, the
    reminder (a new date's own), his status, the tint.

    **The trainings stay the ones he paid for.** The cycle that holds today
    (in the grace week and after it the last paid one,
    Membership.last_paid_day) keeps its start and its paket and ends `days`
    later, so what he used stays used and what is left has that much longer.
    Nothing is scaled (the owner's question, his choice of 30.11.2026: "Keep
    count + optional extra"): he lost days, not trainings. `extra` (0 to
    EXTEND_MAX_EXTRA, 0 unless staff chose some) adds trainings to that one
    cycle of a plan with a paket; a plan without one ignores it. A month
    already paid ahead moves on whole, by the same days, its own paket as it
    was. A second extension of the same cycle adds to the first. A period's
    own number of trainings (10.12.2026, Membership.period_sessions) stays
    with it, the extra on top of it (quota_on); a month paid ahead takes its
    own along to its new first day.

    **A plan held by termini** (the evening of 30.11.2026, the gym owner:
    they last a month "unless Amir prolongs them manually"): one uplata's
    unused termini, the one `pack` names (its id; none named, the first of
    Membership.unused_packs), last `days` longer than their last day, or
    than today once that has passed (they are his again). `extra` is
    ignored: their number is what he paid for.

    Any plan he holds, running or lapsed, whatever its dates; none is
    BookingError NO_PLAN_TO_EXTEND, no such unused termini
    NO_SLOTS_TO_EXTEND, numbers out of range BAD_EXTENSION, nothing changed. No booking moves, and no uplata is written: an
    extension costs nothing and is in no "Računi" and no /statistika. It
    keeps a row of its own (PlanExtension: who, when, how much, what was
    before), which void_last_extension undoes.

    Under the member's row, then the membership's (_member_locked, as
    record_payment), so two extensions, or one and an uplata or a booking
    that counts the paket, take turns. Returns the membership as it is now."""
    if not 1 <= days <= EXTEND_MAX_DAYS or not 0 <= extra <= EXTEND_MAX_EXTRA:
        raise BookingError(BAD_EXTENSION)
    with session_scope() as s:
        _member_locked(s, user_id)
        m = _membership(s, user_id, plan, lock=True)
        if m is None:
            raise BookingError(NO_PLAN_TO_EXTEND)
        today = config.today()
        chosen = next((k for k, _ in m.unused_packs(today) if pack in (None, k.id)), None) if m.per_slot else None
        if m.per_slot and chosen is None:
            raise BookingError(NO_SLOTS_TO_EXTEND)
        if not m.sessions_per_cycle:
            extra = 0
        p = _newest_live(s, Payment, user_id, plan)
        s.add(PlanExtension(user_id=user_id, plan=plan, days=days, extra_sessions=extra, created_by=by,
                            payment_id=p.id if p is not None else None,
                            before=_json({"next_payment": m.next_payment.isoformat() if m.next_payment else None,
                                          "extended": m.extended, "packs": m.packs})))
        if chosen is not None:
            until = max(chosen.until, today) + timedelta(days=days)
            _set_packs(m, [k._replace(until=until) if k.id == chosen.id else k for k in m.bought])
            s.flush()
            fill_slots(s, [m])
            return m
        now = m.last_paid_day(today)
        had = m.extended_on(now)
        # the boundaries from this cycle's start to next_payment (more than
        # one cycle for a member who paid ahead), all but the start moved on.
        # Each by the same days: a month counted again from the new end would
        # not be (28, 30 or 31 of them), and his dates would move by another
        # number than the one typed
        marks = [m.cycle_bounds(now)[0]]
        while marks[-1] < m.next_payment:
            marks.append(min(m.cycle_bounds(marks[-1])[1], m.next_payment))
        # a period's own number of trainings (10.12.2026) stays its: this
        # cycle keeps its first day, a month paid ahead moves on whole
        _set_periods(m, _moved_periods(m.period_numbers, {d: d + timedelta(days=days) for d in marks[1:]}))
        marks[1:] = [d + timedelta(days=days) for d in marks[1:]]
        m.extended = _json({"marks": [d.isoformat() for d in marks],
                            "days": days + (had.days if had is not None else 0),
                            "extra": extra + (had.extra if had is not None else 0)})
        m.next_payment = marks[-1]
        s.flush()
        return m


def _moved_periods(numbers: dict[date, int], moves: dict[date, date]) -> dict[date, int]:
    """The periods' numbers of trainings after "Produlji" moved the first
    days in `moves` (old → new) or its undo moved them back: each number
    with its period, the moved ones over any left where they land."""
    kept = {day: n for day, n in numbers.items() if day not in moves}
    return kept | {moves[day]: n for day, n in numbers.items() if day in moves}


def void_last_extension(user_id: int, plan: str, by: int | None,
                        extension_id: int | None = None) -> tuple[PlanExtension, Membership]:
    """"Poništi produljenje" (30.11.2026, staff alone, on /clanarine): the
    plan's newest extension that is not void undone, while it is the plan's
    newest change (_extension_on_top: no uplata stands after it) and the
    membership stands: its next payment and its cycles go back to what they
    were (PlanExtension.before; its payment day follows its Kraj back, its
    days after Kraj kept), the row is marked void. Bookings and
    trainings made meanwhile stay, as after an undone uplata. A period's own
    number of trainings (10.12.2026) is left as it is at that moment, also
    one staff set after the extension: a month paid ahead takes it back to
    its first day of before. `extension_id`, the one the page showed, must
    be that one, so two undo
    requests at once undo one extension. Under the member's row, then the
    membership's. Anything else is BookingError NO_EXTENSION_UNDO, nothing
    changed. Returns the voided extension and the membership as it is now."""
    with session_scope() as s:
        _member_locked(s, user_id)
        m = _membership(s, user_id, plan, lock=True)
        ext = _newest_live(s, PlanExtension, user_id, plan)
        if (m is None or not _extension_on_top(ext, _newest_live(s, Payment, user_id, plan))
                or (extension_id is not None and ext.id != extension_id)):
            raise BookingError(NO_EXTENSION_UNDO)
        moved = m.extension.marks[1:] if m.extension is not None and ext.prior_next_payment is not None else ()
        _set_periods(m, _moved_periods(m.period_numbers, {d: d - timedelta(days=ext.days) for d in moved}))
        m.next_payment = ext.prior_next_payment
        m.extended, m.packs = (json.loads(ext.before).get(name) for name in ("extended", "packs"))
        ext.voided_at, ext.voided_by = datetime.now(config.TZ), by
        s.flush()
        fill_slots(s, [m])
        return ext, m


def set_pay_day(user_id: int, plan: str, day: date) -> Membership:
    """"Odgodi uplatu" (9.12.2026, staff alone, on /clanarine; the owner: "a
    new date called 'datum iduceg placanja' when the dospijece period of 7
    days starts ticking for that particular user. The default for 'datum
    iduceg placanja' for each user is the same as 'kraj', but he can change
    it for some users like the ones paying on the 15. of the month"): the
    day the next payment of a plan held by the month is expected,
    "Sljedeća uplata" (Membership.pay_day), from its Kraj (next_payment)
    to Membership.PAY_SHIFT_MAX days after it, without an uplata. Stored as
    its days after Kraj (pay_shift_days; Kraj itself as NULL), so it
    follows every later Kraj by itself: a standing arrangement, which
    uplate that do not type it, "Produlji" and both undos keep, and which
    goes only with the row.

    **Why 20 days at most**: dospijeće, a week after it, must fall inside
    the month that began at Kraj (the shortest has 28 days), because the
    fixed month (next_cycle, _cycle_start) starts an uplata afresh from
    today once that whole month has passed unpaid: a later lock would let a
    member train a month unpaid and then be offered a fresh one.

    Any time, a plan running, due or lapsed: one set to a day whose
    dospijeće is today or later runs again (the intended use). From Kraj to
    the day the plan simply runs, nothing due. Nothing else moves: no
    booking, no uplata, not next_payment.

    Locks, the house order: the member's row first (_member_locked, FOR NO
    KEY UPDATE, as record_payment and extend_membership take it), then the
    membership's (FOR UPDATE): an uplata, an extension, or a booking that
    holds the row (book() takes its session row, his own FOR KEY SHARE,
    which NO KEY UPDATE lets through, then this one: no circle) and this
    take turns, the later one reading what the other left. Refused, each
    with its sentence, nothing changed: before Kraj PAY_DAY_BEFORE_END,
    past PAY_SHIFT_MAX days PAY_DAY_TOO_FAR, an account gone ACCOUNT_GONE,
    a plan he does not hold NO_PLAN_TO_EXTEND, one held by termini
    NO_PAY_DAY_BY_SLOT. Returns the membership as it is now."""
    with session_scope() as s:
        _member_locked(s, user_id)
        m = _membership(s, user_id, plan, lock=True)
        if m is None:
            raise BookingError(NO_PLAN_TO_EXTEND)
        if m.per_slot:
            raise BookingError(NO_PAY_DAY_BY_SLOT)
        refused = _pay_day_refusal(m.next_payment, day)
        if refused:
            raise BookingError(refused)
        m.pay_shift_days = (day - m.next_payment).days or None
        s.flush()
        return m


def set_period_sessions(user_id: int, plan: str, n: int) -> Membership:
    """"Treninga" on /clanarine (10.12.2026, staff alone; the owner: "Can
    Amir edit then number of trainings of each user? That way he can edit
    the trainings for those four running plans"): `n`, 1 to
    PERIOD_SESSIONS_MAX, the number of trainings of the member's own period
    now, the cycle that holds his last paid day (Membership.last_paid_day,
    the cycle "Produlji" lengthens), in its paket's place: a period typed
    longer than a month, the periods recorded before 10.12.2026 (nothing
    scaled them), and a plain month too (a custom paket for this month).
    The paket itself stores nothing for it. The next period starts from the
    paket again; an extension's trainings still come on top (quota_on).

    Lowering it below what is booked in the period cancels nothing: no
    booking moves, he books no more in it. Nothing else changes: no
    uplata, no date.

    Locks, the house order: the member's row first (_member_locked, FOR NO
    KEY UPDATE, as record_payment and set_pay_day take it), then the
    membership's (FOR UPDATE), the paket's lock: a booking that would take
    the period's last place (book() holds its session row, his row FOR KEY
    SHARE, which NO KEY UPDATE lets through, then this one) and this take
    turns, the later one reading what the other left. Refused, each with
    its sentence, nothing changed: an account gone ACCOUNT_GONE, a plan he
    does not hold NO_PLAN_TO_EXTEND, one held by termini
    NO_PERIOD_SESSIONS_BY_SLOT, one without a paket
    NO_PERIOD_SESSIONS_NO_PAKET, a number out of range PERIOD_SESSIONS_BAD.
    Returns the membership as it is now."""
    with session_scope() as s:
        _member_locked(s, user_id)
        m = _membership(s, user_id, plan, lock=True)
        if m is None:
            raise BookingError(NO_PLAN_TO_EXTEND)
        if m.per_slot:
            raise BookingError(NO_PERIOD_SESSIONS_BY_SLOT)
        if not m.sessions_per_cycle:
            raise BookingError(NO_PERIOD_SESSIONS_NO_PAKET)
        if not 1 <= n <= PERIOD_SESSIONS_MAX:
            raise BookingError(PERIOD_SESSIONS_BAD)
        numbers, own = m.period_numbers, m.cycle_bounds(m.last_paid_day(config.today()))[0]
        if n == m.sessions_per_cycle:
            numbers.pop(own, None)
        else:
            numbers[own] = n
        _set_periods(m, numbers)
        s.flush()
        return m


def cycle_counts(windows: dict[tuple[int, str], tuple[date, date]]) -> dict[tuple[int, str], int]:
    """_cycle_used's count, the paket's one, for many windows at once
    (10.12.2026: /clanarine's "Treninga u razdoblju" line and dialog, each
    plan's own period): by (user_id, plan), its [start, end), the live
    bookings of the plan's kind in it and the trainings staff made the
    member outside a termin against the plan held on a day in it, in ONE
    statement for the whole list (a VALUES list, trust_counts' way). A pair
    with none is 0; no window, no query."""
    from sqlalchemy import Date as SqlDate, DateTime, Integer, String, column, values

    wins = [(uid, plan, start, end, datetime.combine(start, datetime.min.time(), tzinfo=config.TZ),
             datetime.combine(end, datetime.min.time(), tzinfo=config.TZ))
            for (uid, plan), (start, end) in windows.items()]
    if not wins:
        return {}
    w = values(column("user_id", Integer), column("plan", String), column("d0", SqlDate), column("d1", SqlDate),
               column("lo", DateTime(timezone=True)), column("hi", DateTime(timezone=True)), name="w").data(wins)
    booked = (select(func.count()).select_from(Booking)
              .join(TrainingSession, TrainingSession.id == Booking.session_id)
              .where(Booking.user_id == w.c.user_id, TrainingSession.kind == w.c.plan, ~TrainingSession.canceled,
                     TrainingSession.starts_at >= w.c.lo, TrainingSession.starts_at < w.c.hi)
              .correlate(w).scalar_subquery())
    made = (select(func.count()).select_from(GymTraining)
            .where(GymTraining.user_id == w.c.user_id, GymTraining.plan == w.c.plan,
                   GymTraining.session_id.is_(None), GymTraining.held_on >= w.c.d0, GymTraining.held_on < w.c.d1)
            .correlate(w).scalar_subquery())
    with session_scope() as s:
        rows = s.execute(select(w.c.user_id, w.c.plan, booked + made)).all()
    return {(uid, plan): int(n or 0) for uid, plan, n in rows}


def newest_payments(user_ids) -> dict[tuple[int, str], Payment]:
    """Each plan's newest uplata that is not void (by id, _newest_live's),
    by (user_id, plan), for a page of members in ONE statement (10.12.2026:
    /clanarine's "Napomena", the note of the uplata a plan stands on). A
    plan with none is absent."""
    ids = {int(i) for i in user_ids}
    if not ids:
        return {}
    with session_scope() as s:
        return {(p.user_id, p.plan): p for p in s.scalars(
            select(Payment).where(Payment.user_id.in_(ids), Payment.voided_at.is_(None))
            .distinct(Payment.user_id, Payment.plan).order_by(Payment.user_id, Payment.plan, Payment.id.desc()))}


def set_payment_note(user_id: int, plan: str, payment_id: int | None, note: str | None) -> Payment:
    """"Napomena" on /clanarine (10.12.2026, staff alone; the owner: "I
    would add a note on uplata feature" … "Yes, the note for the staff is
    okay"): staff's note on the uplata `payment_id`, cleaned (clean_note:
    one line, at most PAYMENT_NOTE_MAX characters), an empty one clearing
    it. The uplata must be that member's, of that plan and not void (the
    form names the one its page showed): else BookingError NOTE_NO_PAYMENT,
    nothing changed. The same note sent twice changes nothing the second
    time. Under the member's row (_member_locked, FOR NO KEY UPDATE, as
    record_payment and void_last_payment take it first), then the uplata's
    row FOR UPDATE: an undo of it at that moment and this take turns, and
    the later one finds what the other left (a note on an uplata undone is
    refused). An account gone is ACCOUNT_GONE. Returns the uplata."""
    with session_scope() as s:
        _member_locked(s, user_id)
        p = s.scalar(select(Payment).where(Payment.id == (payment_id if payment_id is not None else -1),
                                           Payment.user_id == user_id, Payment.plan == plan,
                                           Payment.voided_at.is_(None)).with_for_update())
        if p is None:
            raise BookingError(NOTE_NO_PAYMENT)
        p.note = clean_note(note)
        s.flush()
        return p


def undoable(user_ids) -> dict[tuple[int, str], Payment | PlanExtension]:
    """The one change of each plan an undo would take back, by (user_id,
    plan), for a page of members (/clanarine), in two queries: the plan's
    newest live extension while it is newer than its newest live uplata
    (void_last_extension's rule), else that uplata, when it is a manual one
    that kept a `before` (void_last_payment's). That the membership stands
    is the page's: it offers an undo on a plan's row alone. A plan with
    neither is absent."""
    ids = {int(i) for i in user_ids}
    if not ids:
        return {}
    with session_scope() as s:
        paid, longer = ({(r.user_id, r.plan): r for r in s.scalars(
            select(model).where(model.user_id.in_(ids), model.voided_at.is_(None))
            .distinct(model.user_id, model.plan)
            .order_by(model.user_id, model.plan, model.id.desc()))} for model in (Payment, PlanExtension))
    found: dict[tuple[int, str], Payment | PlanExtension] = {}
    for key in paid.keys() | longer.keys():
        p, ext = paid.get(key), longer.get(key)
        if _extension_on_top(ext, p):
            found[key] = ext
        elif p is not None and p.method in MANUAL_METHODS and p.prior is not None:
            found[key] = p
    return found


def voidable_payments(user_ids) -> dict[tuple[int, str], Payment]:
    """undoable's uplate alone: the ones "Poništi zadnju uplatu" would undo."""
    return {key: row for key, row in undoable(user_ids).items() if isinstance(row, Payment)}


def payment_details() -> PaymentDetails | None:
    """The account and the prices (models.PaymentDetails); None for none."""
    with session_scope() as s:
        return s.get(PaymentDetails, 1)


def save_payment_details(user_id: int, *, recipient: str, street: str, place: str, iban: str, phone: str,
                         prices: dict[str, tuple[Decimal, Decimal]]) -> str:
    """Store the account and the prices as staff typed them (the form has
    read each: an IBAN uplatnica.read_iban passed or "", prices by
    PRICE_KEYS). Returns the IBAN it was before ("" for none), read under
    the row's lock: two saves at once each learn the one they replaced, so
    every change of the account is told to the owner."""
    fields = {"recipient": recipient, "street": street, "place": place, "iban": iban, "phone": phone,
              "prices": _json({k: [str(p), str(b)] for k, (p, b) in prices.items() if k in PRICE_KEYS}),
              "updated_by": user_id}
    with session_scope() as s:
        s.execute(pg_insert(PaymentDetails).values(id=1).on_conflict_do_nothing())
        row = s.scalar(select(PaymentDetails).where(PaymentDetails.id == 1).with_for_update())
        before = row.iban
        for name, value in fields.items():
            setattr(row, name, value)
        return before


def set_stripe_customer(user_id: int, customer_id: str) -> None:
    with session_scope() as s:
        u = s.get(User, user_id)
        if u is not None and not u.stripe_customer_id:
            u.stripe_customer_id = customer_id


def set_subscription_cancelling(subscription_id: str, cancel_at_period_end: bool) -> bool:
    """Stripe says the client cancelled (or un-cancelled) in the portal — the
    plan keeps its dates and simply will (not) be extended again."""
    with session_scope() as s:
        m = s.scalar(select(Membership).where(
            Membership.stripe_subscription_id == subscription_id))
        if m is None:
            return False
        m.cancel_at_period_end = cancel_at_period_end
        return True


def set_subscription_tier(subscription_id: str, sessions: int | None) -> bool:
    """The subscription's price changed (our button or Stripe's portal) — the
    quota follows it immediately; the dates are untouched."""
    with session_scope() as s:
        m = s.scalar(select(Membership).where(
            Membership.stripe_subscription_id == subscription_id))
        if m is None:
            return False
        m.sessions_per_cycle = sessions
        return True


def clear_subscription(subscription_id: str) -> bool:
    """The subscription is gone at Stripe. Access is NOT revoked here: the
    dates already paid for stay valid, and the plan lapses on dospijeće."""
    with session_scope() as s:
        m = s.scalar(select(Membership).where(
            Membership.stripe_subscription_id == subscription_id))
        if m is None:
            return False
        m.stripe_subscription_id = None
        m.cancel_at_period_end = False
        return True


def payments_for(user_id: int, limit: int = 50) -> list[Payment]:
    """One client's uplate, newest first — their billing history
    (/moja-clanarina's "Računi"). A void uplata (29.11.2026, undone on
    /clanarine) is none: left out."""
    with session_scope() as s:
        return list(s.scalars(
            select(Payment).where(Payment.user_id == user_id, Payment.voided_at.is_(None))
            .order_by(Payment.paid_on.desc(), Payment.id.desc()).limit(limit)))


def payment_stats(months: int = 12) -> dict:
    """Ledger rollup for the owner: per-month × per-plan counts (how each
    was paid, until 30.11.2026 a line of its own, is asked and said nowhere
    for now). A void uplata (29.11.2026) counts nowhere."""
    today = config.today()
    y, mo = today.year, today.month
    keys = []                                    # newest month first
    for _ in range(months):
        keys.append(f"{y:04d}-{mo:02d}")
        y, mo = (y - 1, 12) if mo == 1 else (y, mo - 1)
    start = date(int(keys[-1][:4]), int(keys[-1][5:]), 1)
    with session_scope() as s:
        rows = s.execute(select(Payment.paid_on, Payment.plan)
                         .where(Payment.paid_on >= start, Payment.voided_at.is_(None))).all()
    per_month: dict[str, dict[str, int]] = {k: {} for k in keys}
    plan_totals: dict[str, int] = {}
    for paid_on, plan in rows:
        k = f"{paid_on.year:04d}-{paid_on.month:02d}"
        if k in per_month:
            per_month[k][plan] = per_month[k].get(plan, 0) + 1
        plan_totals[plan] = plan_totals.get(plan, 0) + 1
    return {
        "months": [{"key": k, "label": f"{int(k[5:])}/{k[:4]}",
                    "per_plan": per_month[k], "total": sum(per_month[k].values())}
                   for k in keys],
        "plan_totals": plan_totals,
    }


def remove_membership(user_id: int, plan: str) -> bool:
    with session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == user_id,
                                              Membership.plan == plan))
        if m is None:
            return False
        s.delete(m)
        return True


def memberships_overview() -> list[dict]:
    """Every client with their plans — the trainer's Članarine page. Staff
    are no clients: no trainer, and since 26.11.2026 never the owner either,
    whatever his trainer flag (OWNER_EMAIL, as app._is_owner reads it).
    Since 5.12.2026 only an account whose email is verified (the security
    review: anyone could sign up as "Ana Horvat" without verifying and
    stand in every staff list beside the real one, Članarine, Gledaj kao
    član, the kartoni, the messages)."""
    with session_scope() as s:
        users = list(s.scalars(select(User).where(~User.is_trainer, User.email_verified,
                                                  func.lower(func.trim(User.email)) != config.OWNER_EMAIL)
                               .order_by(User.name, User.email)))
        all_m = list(s.scalars(select(Membership).order_by(Membership.plan)))
        fill_slots(s, all_m)
    by_user: dict[int, list[Membership]] = {}
    for m in all_m:
        by_user.setdefault(m.user_id, []).append(m)
    return [{"user": u, "plans": by_user.get(u.id, [])} for u in users]


# ---------- karton (onboarding upitnik + training diary) ----------

def save_onboarding(user_id: int, answers_json: str, score: float, level: str, goal: str, *,
                    version: int = 2, pain_level: int | None, pain_high: bool, needs_review: bool,
                    consented_at: datetime | None) -> None:
    """Upsert — refilling the upitnik replaces the previous routing: every
    field is the new response's, an old version-1 row's included. One
    statement on the unique user_id (29.11.2026): two first submits at once
    both went to insert, and the second broke on it, a 500 (the first one's
    answers saved); now the later one's stand."""
    fields = {"answers": answers_json, "score": score, "level": level, "goal": goal, "version": version,
              "pain_level": pain_level, "pain_high": pain_high, "needs_review": needs_review,
              "consented_at": consented_at}
    with session_scope() as s:
        s.execute(pg_insert(OnboardingResponse).values(user_id=user_id, **fields)
                  .on_conflict_do_update(index_elements=[OnboardingResponse.user_id],
                                         set_={**fields, "updated_at": func.now()}))


def get_onboarding(user_id: int) -> OnboardingResponse | None:
    with session_scope() as s:
        return s.scalar(select(OnboardingResponse)
                        .where(OnboardingResponse.user_id == user_id))


def upitnik_due(user: User, today: date) -> bool:
    """Whether the raspored asks this member to fill the questionnaire
    (1.12.2026): he never has (an old version's answers count as filled, as
    everywhere), and he has not put it off (postpone_upitnik) or that month
    is over. Nothing else ends it (the owner: "it never goes away until the
    user fills it out")."""
    if user.upitnik_remind_on is not None and today < user.upitnik_remind_on:
        return False
    return get_onboarding(user.id) is None


def postpone_upitnik(user_id: int, today: date) -> date:
    """"Podsjeti me za mjesec dana": the raspored asks again a month from
    today (the same day next month, add_month's rule). Returns that day.
    From the day it is pressed, so a second press that day changes nothing."""
    until = _add_month(today)
    with session_scope() as s:
        s.execute(sa_update(User).where(User.id == user_id).values(upitnik_remind_on=until))
    return until


def pending_feedback(user_id: int) -> list[TrainingSession]:
    """The booked termini a member still owes his training, newest first
    (the login's osvrt prompt, the karton's fresh rows). Since 26.11.2026
    (build 3: the gym training) a termin is owed only while its gym
    training's window is open (gym_window: until the midnight two days after
    its date), once it has ended, and while it has neither a finished gym
    training (its osvrt saved) nor a TrainingLog (an absence mark, an osvrt
    of the plain form before it); not one the trainer canceled. One past its
    window expires quietly."""
    now = datetime.now(config.TZ)
    with session_scope() as s:
        logged = select(TrainingLog.session_id).where(
            TrainingLog.user_id == user_id, TrainingLog.session_id.is_not(None))
        finished = select(GymTraining.session_id).where(
            GymTraining.user_id == user_id, GymTraining.session_id.is_not(None), GymTraining.finished_at.is_not(None))
        rows = s.scalars(
            select(TrainingSession)
            .join(Booking, Booking.session_id == TrainingSession.id)
            .where(Booking.user_id == user_id,
                   ~TrainingSession.canceled,
                   TrainingSession.starts_at >= now - timedelta(days=3),     # no window is longer
                   TrainingSession.starts_at < now,
                   ~TrainingSession.id.in_(logged), ~TrainingSession.id.in_(finished))
            .order_by(TrainingSession.starts_at.desc())).all()
    # "ended" depends on each session's own duration, the window on its date: in Python
    return [x for x in rows if x.starts_at + timedelta(minutes=x.duration_min) < now < gym_window(x.starts_at)[1]]


def _log_target(s, user_id: int, session_id: int) -> TrainingSession:
    """The one termin a diary row may be written against: booked by this client,
    finished, not called off, and not already written up."""
    now = datetime.now(config.TZ)
    sess = s.get(TrainingSession, session_id)
    booked = s.scalar(select(func.count()).select_from(Booking).where(
        Booking.session_id == session_id, Booking.user_id == user_id))
    if sess is None or not booked:
        raise BookingError("Termin ne postoji ili nisi bio/la prijavljen/a.")
    if sess.canceled:
        raise BookingError("Termin je otkazan — nema osvrta.")
    if sess.starts_at + timedelta(minutes=sess.duration_min) >= now:
        raise BookingError("Termin još nije završio.")
    existing = s.scalar(select(func.count()).select_from(TrainingLog).where(
        TrainingLog.user_id == user_id, TrainingLog.session_id == session_id))
    if existing:
        raise BookingError("Zapis za ovaj termin već postoji.")
    return sess


def mark_session_absent(user_id: int, session_id: int, note: str = "") -> None:
    """"Nisam bio/la" — the client's own no-show. It closes the termin off the
    same way an osvrt does (one row per user+session, so the karton stops
    asking), but records absence instead of effort. The TrainingSession is left
    alone: it is shared with everyone else who booked it."""
    with session_scope() as s:
        sess = _log_target(s, user_id, session_id)
        s.add(TrainingLog(user_id=user_id, session_id=session_id,
                          date=sess.starts_at.astimezone(config.TZ).date(),
                          effort=None, feeling=None, note=note, absent=True))


def update_training_log(log_id: int, user_id: int, effort: int | None,
                        feeling: str | None, note: str, day: date | None = None) -> bool:
    """Edit an osvrt in place: a TrainingLog row of the plain form of
    23.11.2026 (no new one is made since 26.11.2026, build 3: a termin's
    training is a GymTraining; the rows already there stay as they are).
    Only what the client wrote is editable — the termin it hangs off, and
    its date, are facts and stay put; its exercises (`sets`) are read only
    since build 3. `day` moves a training outside a termin to that date
    (read by read_day); a termin's osvrt keeps its date whatever is posted,
    and None keeps it."""
    with session_scope() as s:
        entry = s.scalar(select(TrainingLog).where(TrainingLog.id == log_id,
                                                   TrainingLog.user_id == user_id))
        if entry is None or entry.absent:
            # an absence has nothing to edit — delete it and write the osvrt
            return False
        entry.effort = effort
        entry.feeling = feeling
        entry.note = note
        if day is not None and entry.session_id is None:
            entry.date = day
        return True


def delete_training_log(log_id: int, user_id: int) -> bool:
    """Clients delete only their OWN entries — user_id is part of the match."""
    with session_scope() as s:
        entry = s.scalar(select(TrainingLog).where(TrainingLog.id == log_id,
                                                   TrainingLog.user_id == user_id))
        if entry is None:
            return False
        s.delete(entry)
        return True


def training_logs(user_id: int) -> list[TrainingLog]:
    from sqlalchemy.orm import joinedload

    with session_scope() as s:
        return list(s.scalars(
            select(TrainingLog).where(TrainingLog.user_id == user_id)
            .options(joinedload(TrainingLog.session))    # rendered after the scope closes
            .order_by(TrainingLog.date.desc(), TrainingLog.id.desc())))


def booking_history(user_id: int, limit: int = 20) -> list[TrainingSession]:
    """Past booked sessions, newest first — the karton's 'personal calendar'."""
    with session_scope() as s:
        return list(s.scalars(
            select(TrainingSession).join(Booking, Booking.session_id == TrainingSession.id)
            .where(Booking.user_id == user_id,
                   TrainingSession.starts_at < datetime.now(config.TZ))
            .order_by(TrainingSession.starts_at.desc()).limit(limit)))


# ---------- a training outside a termin's date (23.11.2026) ----------
#
# The plain form of 23.11.2026 (an osvrt's block of exercises, read_log, and
# a training outside a termin written in one form) went on 26.11.2026 with
# build 3: a termin's training is a GymTraining (below), made with the
# booking, and so is one outside a termin. Its TrainingLog rows stay, read as
# before (TrainingLog.sets: their exercises read only). What stays here: a
# training outside a termin's date, and the two sentences the library's
# pickers say.

NO_EXERCISE = "Odaberi vježbu s popisa."
UNKNOWN_EXERCISE = "Nepoznata vježba."
BAD_DAY = "Neispravan datum."
BAD_TIME = "Neispravno vrijeme."
FIRST_DAY = date(2020, 1, 1)          # a training outside a termin: no date before it
# staff acting as a member plan his training outside a termin up to so many
# days ahead (28.11.2026; the owner: "he adds a training for a user coming to
# the gym on his own on a saturday at some time slot"); the member's own form
# stays today or before
GYM_PLAN_DAYS = 60


def read_day(raw: str | None, today: date | None = None, ahead: int = 0) -> date:
    """A training outside a termin's date as its form posts it (an ISO date,
    the date input's): not before FIRST_DAY (2020-01-01), not after today,
    or since 28.11.2026 not after `ahead` days from it (staff acting as the
    member: GYM_PLAN_DAYS); else ValueError BAD_DAY ("Neispravan datum.")."""
    value = (raw or "").strip()
    try:
        day = date.fromisoformat(value) if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) else None
    except ValueError:
        day = None
    if day is None or not FIRST_DAY <= day <= (today or config.today()) + timedelta(days=ahead):
        raise ValueError(BAD_DAY)
    return day


def read_time(raw: str | None) -> dtime | None:
    """A training outside a termin's time of day as staff's form posts it
    (28.11.2026, the time input's "10:00"): None for an empty one (no time),
    else ValueError BAD_TIME ("Neispravno vrijeme.") for anything but HH:MM
    from 00:00 to 23:59."""
    value = (raw or "").strip()
    if not value:
        return None
    m = re.fullmatch(r"([0-9]{2}):([0-9]{2})", value)
    if m is None or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(BAD_TIME)
    return dtime(int(m.group(1)), int(m.group(2)))


# ---------- the estimated maxes (23.11.2026) ----------
#
# Amir: "ako radi bench, napravi mi sa 90 kila 6 ponavljanja … da mu
# automatski kalkulira njegov maks u benchu. Ako napravi … 9 zgib, ok". The
# owner: "the standard Epley formula (90 kg × 6 reps gives about 108 kg),
# best value per exercise, fed by gym logs and online passes alike;
# bodyweight exercises show the best reps instead".

EPLEY_MAX_REPS = 12                   # past it a set says little of the max: not counted


@dataclass(frozen=True)
class Max:
    """One exercise's estimated max on the karton (estimated_maxes): `kind`
    "1rm", `value` the one-rep max in kg (to the nearest 0.5) from the set
    `kg` × `reps`, or "reps", `value` the most reps in a set with no weight
    (`kg` 0); `on` the day of that set, `source` where it was logged, "gym"
    (a training's osvrt of the plain form, or since 26.11.2026 a gym
    training) or "online" (a pass)."""
    exercise_id: int
    name: str
    kind: str
    value: float | int
    reps: int
    kg: float
    on: date
    source: str

    @property
    def value_text(self) -> str:
        """"108 kg", "50,5 kg"; a bodyweight record "9 reps"."""
        return f"{kg_text(self.value)} kg" if self.kind == "1rm" else _reps_text(self.reps)

    @property
    def set_text(self) -> str:
        """The set it comes from: "90 kg × 6"; a bodyweight one "9 reps"."""
        return f"{kg_text(self.kg)} kg × {self.reps}" if self.kind == "1rm" else _reps_text(self.reps)

    @property
    def source_text(self) -> str:
        return "dvorana" if self.source == "gym" else "online"


def _reps_text(n: int) -> str:
    """A bodyweight max's reps, "9 reps", "1 rep": the gym's word, short
    enough for the maxes' column on a phone (6.12.2026, the owner: "Instead
    of "ponavljanja" lets use "reps""; "15 ponavljanja" until then)."""
    return f"{n} {'rep' if n == 1 else 'reps'}"


def epley(kg: float, reps: int) -> Fraction:
    """The one-rep max a set says, exactly (a weight is in halves of a kilo,
    so its float is exact): Epley's kg × (1 + reps / 30) for 2 or more
    reps, and for a single the weight itself (the formula is for r > 1: it
    would make a lifted 100 kg a 103,5)."""
    w = Fraction(kg)
    return w if reps == 1 else w * (30 + reps) / 30


def _to_half(x: Fraction) -> float:
    """To the nearest 0.5 kg, a quarter up: 50,67 → 50,5; 50,75 → 51."""
    return math.floor(x * 2 + Fraction(1, 2)) / 2


# where a training outside a termin was (exercise_history); "Trening izvan
# termina" until 30.11.2026 (the owner: "lets rename 'trening izvan termina'
# to just 'trening'", here as everywhere a person reads it)
OUTSIDE_TERMIN = "Trening"


def gone_key(name: str) -> int:
    """The key an exercise gone from the library is read under in a gym
    training (26.11.2026: its item's exercise_id is NULL once it is deleted,
    the item keeping its name): a negative number made from its folded name
    (models.fold), the same for every training that holds that name, never
    a library id (they are positive). The history's ?vjezba= takes it."""
    import zlib

    return -(zlib.crc32(fold(name).encode()) % 2_000_000_000) - 1


def _logged_sets(user_id: int) -> list[tuple]:
    """Every exercise entry a member logged, oldest first: each training's
    exercise log (TrainingLog.sets, on its date; where: its termin's title,
    or OUTSIDE_TERMIN for a training outside a termin), since 26.11.2026
    each gym training's saved sets (GymTrainingItem.done, on its held_on,
    as soon as they are saved, no osvrt needed; where: its title and its
    time, "Grupni trening · 18:00", or OUTSIDE_TERMIN and its time when it
    has one (28.11.2026); an exercise gone from
    the library read under its name, gone_key) and each finished online
    pass's (WorkoutLog.done, on the day it was started; where: the day's
    label as the pass keeps it; an entry is the exercise done, the similar
    one when it was swapped in). Each (on, 0 a training's log / 1 a gym
    training / 2 a pass, the row's id, the entry's place in it, source "gym"
    / "online", where, the entry), sorted by their first four (on one day a
    pass after a training, then by row and place). The one reading of a
    member's sets (25.11.2026): estimated_maxes, logged_exercises and
    exercise_history each go over it, since 29.11.2026 a list read once and
    handed to the three (their `entries`: the karton's one read)."""
    with session_scope() as s:
        gym = s.execute(select(TrainingLog.date, TrainingLog.id, TrainingLog.sets, TrainingSession.title)
                        .select_from(TrainingLog)
                        .outerjoin(TrainingSession, TrainingSession.id == TrainingLog.session_id)
                        .where(TrainingLog.user_id == user_id)).all()
        trainings = s.execute(
            select(GymTraining.held_on, GymTraining.id, GymTraining.title, GymTraining.starts_at,
                   GymTrainingBlock.position, GymTrainingItem.position, GymTrainingItem.exercise_id,
                   GymTrainingItem.exercise_name, GymTrainingItem.done)
            .join(GymTrainingItem, GymTrainingItem.training_id == GymTraining.id)
            .join(GymTrainingBlock, GymTrainingBlock.id == GymTrainingItem.block_id)
            .where(GymTraining.user_id == user_id, GymTrainingItem.done != "[]")).all()
        online = s.execute(select(WorkoutLog.started_at, WorkoutLog.id, WorkoutLog.done, WorkoutLog.day_label)
                           .where(WorkoutLog.user_id == user_id, WorkoutLog.finished_at.is_not(None))).all()
    found = []
    for on, row_id, raw, title in gym:
        for k, entry in enumerate(TrainingLog.entries(raw)):
            found.append((on, 0, row_id, k, "gym", title or OUTSIDE_TERMIN, entry))
    for on, row_id, title, starts, block_at, position, ex, name, raw in trainings:
        sets = GymTrainingItem.sets_of(raw)
        if not sets or (ex is None and not name):                # nothing saved, or an empty one
            continue
        time = f"{starts.astimezone(config.TZ):%H:%M}" if starts is not None else ""
        # its title, else (made outside a termin) OUTSIDE_TERMIN, then its time when it has one:
        # "Grupni trening · 18:00", "Trening · 10:00" (staff's planned one, 28.11.2026)
        where = " · ".join(w for w in (title or OUTSIDE_TERMIN, time) if w)
        entry = {"exercise_id": ex if ex is not None else gone_key(name), "name": name, "sets": sets}
        found.append((on, 1, row_id, (block_at, position), "gym", where, entry))   # its place: its block's, then its own
    for started, row_id, raw, label in online:
        on = started.astimezone(config.TZ).date()
        for k, entry in enumerate(e for e in WorkoutLog._object(raw).values() if isinstance(e, dict)):
            found.append((on, 2, row_id, k, "online", label, entry))
    found.sort(key=lambda f: f[:4])
    return found


def _names_now(ids) -> dict[int, str]:
    """The library's names now of these exercises (an id deleted since has none)."""
    if not ids:
        return {}
    with session_scope() as s:
        return dict(s.execute(select(Exercise.id, Exercise.name).where(Exercise.id.in_(set(ids)))).all())


def estimated_maxes(user_id: int, entries: list[tuple] | None = None) -> list[Max]:
    """A client's estimated max per exercise (the karton's "Procijenjeni
    maksimumi"), from every set he logged (_logged_sets): each training's
    exercise log (TrainingLog.sets, on its date) and each finished online
    pass's (WorkoutLog.done, on the day it was started; an entry is the
    exercise done, the similar one when it was swapped in). Set by set:
      - a weight (kg > 0) and 1 to 12 reps: its one-rep max (epley: Epley's
        formula; a single is its weight), the best per exercise its max;
      - no weight (kg 0) and 1 rep or more: the most reps per exercise, a
        bodyweight record, kept only for an exercise with no one-rep max;
      - a weight with more than 12 reps (Epley is for low reps: past them it
        overstates the max), a timed set (any set that holds seconds: a
        plank's, and since 24.11.2026 one of reps and seconds, "5 × 30 s",
        which is no bodyweight record of 5 reps), a set of 0 reps: not
        counted.
    On a tie the later set wins (its date; on one day, a pass's over a
    training's, then the later row's). Grouped by the exercise's id, each
    named by the library's name now, or for one deleted since by the
    newest name it was logged under; in the alphabet's order (alpha_key).
    `value` is the one-rep max to the nearest 0.5 kg (_to_half), or the
    reps. `entries` (29.11.2026): his sets as _logged_sets read them already
    (the karton reads them once for its three readers), else read here."""
    best: dict[int, tuple] = {}      # exercise id -> (one-rep max, Max fields) …
    most: dict[int, tuple] = {}      # … and its bodyweight record (reps, Max fields)
    snapshot: dict[int, str] = {}
    # oldest first: on a tie the later set wins
    for on, _, _, _, source, _, entry in (_logged_sets(user_id) if entries is None else entries):
        ex = entry.get("exercise_id")
        if type(ex) is not int:
            continue
        if isinstance(entry.get("name"), str) and entry["name"]:
            snapshot[ex] = entry["name"]
        for st in entry.get("sets") if isinstance(entry.get("sets"), list) else []:
            if not isinstance(st, dict) or "seconds" in st:
                continue                                 # a timed set, with its reps or without: no max
            reps, kg = st.get("reps"), st.get("kg") or 0
            if type(reps) is not int or reps < 1 or isinstance(kg, bool) or not isinstance(kg, (int, float)):
                continue
            if kg > 0 and reps <= EPLEY_MAX_REPS:
                value = epley(kg, reps)
                if ex not in best or value >= best[ex][0]:
                    best[ex] = (value, reps, float(kg), on, source)
            elif kg == 0 and (ex not in most or reps >= most[ex][0]):
                most[ex] = (reps, reps, 0.0, on, source)
    if not best and not most:
        return []
    names = _names_now(set(best) | set(most))
    out = [Max(ex, names.get(ex) or snapshot.get(ex, ""), "1rm", _to_half(v), reps, kg, on, source)
           for ex, (v, reps, kg, on, source) in best.items()]
    out += [Max(ex, names.get(ex) or snapshot.get(ex, ""), "reps", v, reps, kg, on, source)
            for ex, (v, reps, kg, on, source) in most.items() if ex not in best]
    return sorted(out, key=lambda m: (alpha_key(m.name), m.exercise_id))


# ---------- an exercise's history on the karton (25.11.2026) ----------
#
# The owner (his note to Amir: "search unutar kartona vježbe kad je radio i
# kaj je zadnje radio"): "We need a search bar for each user. Admins can
# access everyone's karton and search a particular exercise." The karton's
# "Povijest vježbe": the exercises a member has logged, and for one of them
# every time he did it. Both read what the maxes read (_logged_sets).

@dataclass(frozen=True)
class Logged:
    """An exercise a member has logged (logged_exercises): its id, its name
    (the library's now; one deleted since the newest name it was logged
    under), in how many trainings (`times`: a training's log or a pass
    holding it, once each) and the day of the last."""
    exercise_id: int
    name: str
    times: int
    last_on: date


@dataclass(frozen=True)
class Done:
    """A training in an exercise's history (exercise_history): its day,
    where it was logged (`source`, "gym" or "online"), where (the termin's
    title, OUTSIDE_TERMIN, or the online day's label as the pass keeps it)
    and the exercise's sets in it as the history prints them (set_text:
    "10 × 20 kg", "10", "30 s")."""
    on: date
    source: str
    where: str
    sets: tuple[str, ...]

    @property
    def source_text(self) -> str:
        return "dvorana" if self.source == "gym" else "online"


def logged_exercises(user_id: int, entries: list[tuple] | None = None) -> list[Logged]:
    """Every exercise a member has logged (the history card's picker), from
    his trainings' logs and his finished online passes (_logged_sets: a
    swapped exercise under the swap), each in how many trainings and when
    last; named as the library names it now, a deleted one by the newest
    name it was logged under; in the alphabet's order (alpha_key).
    `entries` as estimated_maxes takes them (29.11.2026)."""
    held: dict[int, set] = {}
    last: dict[int, date] = {}
    snapshot: dict[int, str] = {}
    for on, kind, row_id, _, _, _, entry in (_logged_sets(user_id) if entries is None else entries):
        ex = entry.get("exercise_id")
        if type(ex) is not int:
            continue
        if isinstance(entry.get("name"), str) and entry["name"]:
            snapshot[ex] = entry["name"]
        held.setdefault(ex, set()).add((kind, row_id))
        last[ex] = on                                    # oldest first: the last seen is the newest
    names = _names_now(held)
    out = [Logged(ex, names.get(ex) or snapshot.get(ex, ""), len(rows), last[ex]) for ex, rows in held.items()]
    return sorted(out, key=lambda e: (alpha_key(e.name), e.exercise_id))


def exercise_history(user_id: int, exercise_id: int, entries: list[tuple] | None = None) -> list[Done]:
    """Every time a member did an exercise (the history card), newest first:
    a Done per training that holds it (an exercise logged twice in one
    training is one, its sets in the order logged), from the same reading as
    the maxes (_logged_sets: a pass's swapped exercise under the swap, never
    under the plan's). [] for one he never logged. `entries` as
    estimated_maxes takes them (29.11.2026)."""
    rows: dict[tuple, list] = {}
    for on, kind, row_id, _, source, where, entry in (_logged_sets(user_id) if entries is None else entries):
        ex = entry.get("exercise_id")
        if type(ex) is not int or ex != exercise_id:
            continue
        row = rows.setdefault((kind, row_id), [on, source, where, []])
        row[3] += [set_text(st) for st in (entry.get("sets") if isinstance(entry.get("sets"), list) else [])
                   if isinstance(st, dict)]
    return [Done(on, source, where, tuple(sets)) for on, source, where, sets in reversed(list(rows.values()))]


# ---------- the karton's body facts and photos (23.11.2026) ----------
#
# Amir: "tjelesna visina, tjelesna masa, onda slika jednomjesečno koja će
# biti proizvoljna i po želji … ograničenja koja će se on napisati, bolovi
# itd."; the owner: "Height is one number, weight a dated history,
# limitations a free text, the photo optional and shrunk like the landing's
# photos, visible to the member and Amir only." The height was the profile's
# until 26.11.2026 and is the karton's since (read_height, set_height: the
# owner's note, "visinu maknut iz profila u karton"); all of it is the
# member's own, on his karton, and the trainer reads it on /karton/{id}.

WEIGHT_LIMITS = (Decimal(20), Decimal(300))    # kg
BAD_WEIGHT = "Neispravna masa."
LIMITATIONS_MAX = 2000                         # characters after copy.clean, a copy slot's cap
LIMITATIONS_TOO_LONG = f"Najviše {LIMITATIONS_MAX} znakova."
PHOTO_MONTHS = 12                              # the month a photo is of: this one or the eleven before it
BAD_MONTH = "Neispravan mjesec."
# the karton's documents (25.11.2026, Amir: "U ograničenja i bolovi treba
# dodati mogućnost da se doda slika ili pdf. … tjelesna kompozicija gdje opet
# mogu dodati pdf ili sliku ili samo upisati ručno masu")
NO_MASS_NOR_FILE = "Upiši masu ili dodaj dokument."
MAX_LIMITATION_FILES = 10                      # a member's documents under his limitations
TOO_MANY_FILES = f"Najviše {MAX_LIMITATION_FILES} dokumenata."
# a member's "Tjelesna kompozicija" entries that hold a document (6.12.2026,
# the second security review: an entry a day back to 2020, each with up to
# 15 MB, was about 37 GB an account): counted as the limitations' are
MAX_WEIGHT_FILES = 60
TOO_MANY_WEIGHT_FILES = f"Najviše {MAX_WEIGHT_FILES} dokumenata — obriši neki stariji pa dodaj novi."
DOC_NAME_MAX = 80                              # characters of a document's name in its list
# an upload refused to an account that never had a membership (may_upload)
UPLOADS_NEED_PLAN = "Dokumente i fotografije možeš dodavati kad imaš članarinu."


def may_upload(user_id: int) -> bool:
    """Whether a member may add a file to his karton (6.12.2026, the owner:
    "1) yes"; the second security review: with sign-up open to anyone,
    anyone could keep files on the studio's storage): one who has a
    membership row at all, running or lapsed, a member the studio knows;
    an account that never had one may not (UPLOADS_NEED_PLAN). Staff
    always may, on their own karton and on a member's while they act as
    him, whatever his plans: who staff are and who acts is the app's to
    say, which asks that first (app._may_upload, app._body_room)."""
    with session_scope() as s:
        return s.scalar(select(Membership.id).where(Membership.user_id == user_id).limit(1)) is not None


def _checked_file(name: str) -> str:
    """A stored file's name as a row keeps it (String(120)): a name, never
    a path (ValueError otherwise)."""
    if not name or len(name) > 120 or "/" in name or "\\" in name or ".." in name:
        raise ValueError(f"not a file name: {name!r}")
    return name


def doc_name(typed: str | None, filename: str | None = None) -> str:
    """What a document's list says (25.11.2026): the name the member typed
    ("Naziv (neobavezno)"), else the upload's own file name without its path
    ("C:\\\\nalazi\\\\MR koljena.pdf" → "MR koljena.pdf"); each cleaned (every
    run of white space or other unprintable characters one space, the ends
    trimmed) and cut to DOC_NAME_MAX (80) characters; "Dokument" when that
    leaves nothing."""
    def tidy(text: str | None) -> str:
        return " ".join("".join(ch if ch.isprintable() else " " for ch in text or "").split())

    name = tidy(typed) or tidy(re.split(r"[\\/]", filename or "")[-1])
    return name[:DOC_NAME_MAX].rstrip() or "Dokument"


def _checked_weight(kg) -> Decimal:
    """A weight in kg as stored (Numeric(5, 1)): a number in steps of 0.1
    within WEIGHT_LIMITS (20–300), else ValueError BAD_WEIGHT."""
    if isinstance(kg, bool) or not isinstance(kg, (Decimal, int, float)):
        raise ValueError(BAD_WEIGHT)
    kg = Decimal(str(kg))
    if not kg.is_finite() or (kg * 10) % 1 or not WEIGHT_LIMITS[0] <= kg <= WEIGHT_LIMITS[1]:
        raise ValueError(BAD_WEIGHT)
    return kg.quantize(Decimal("0.1"))


def read_weight(raw: str | None) -> Decimal:
    """A weight as the karton's form posts it, in kg: ASCII digits, a
    decimal comma or point ("82,5" or "82.5", as read_sets takes a set's
    kilograms), in steps of 0.1 within WEIGHT_LIMITS (20–300); else
    ValueError BAD_WEIGHT ("Neispravna masa.")."""
    value = (raw or "").strip()
    if not re.fullmatch(r"[0-9]{1,3}(?:[.,][0-9]{1,2})?", value):
        raise ValueError(BAD_WEIGHT)
    return _checked_weight(Decimal(value.replace(",", ".")))


def set_weight(user_id: int, on: date, kg=None, file: str | None = None, file_name: str = "") -> str | None:
    """An entry of a member's "Tjelesna kompozicija" on a day (25.11.2026;
    his weight alone until then): a mass (read_weight's), a stored document
    (`file`, its name; `file_name` what its link says, doc_name's), or both;
    neither is ValueError NO_MASS_NOR_FILE ("Upiši masu ili dodaj
    dokument."). One entry a day (uq_weights_user_day): a second save that
    day replaces what it gives and keeps what it does not (a new mass the
    mass, a new document the document). Returns the document it replaced,
    for the caller to delete from storage now that no row names it (the
    row first); None when it replaced none. Under the member's row lock (FOR
    NO KEY UPDATE, as set_photo's), so saves for one day at once take turns:
    one row is left, and each document replaced is named to exactly one
    caller. Checked again here (ValueError BAD_WEIGHT; BAD_DAY for a day past
    read_day's bounds; a file name that is a path). LookupError: no such
    member (the caller deletes the file it stored). Since 6.12.2026 at most
    MAX_WEIGHT_FILES (60) of his entries hold a document: a document for a
    day whose entry holds none, past them, is ValueError
    TOO_MANY_WEIGHT_FILES and nothing is saved (the caller deletes the file
    it stored); a day's document replaced, a mass alone, never. Counted
    under the same row lock, so two saves at once cannot pass the cap
    together (weight_files_full asks first, unlocked, before a byte is
    stored)."""
    if kg is None and file is None:
        raise ValueError(NO_MASS_NOR_FILE)
    kg = None if kg is None else _checked_weight(kg)
    if file is not None:
        _checked_file(file)
        file_name = doc_name(file_name)                 # cleaned again; none: "Dokument"
    if not FIRST_DAY <= on <= config.today():
        raise ValueError(BAD_DAY)
    with session_scope() as s:
        if s.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True)).first() is None:
            raise LookupError(user_id)
        w = s.scalar(select(Weight).where(Weight.user_id == user_id, Weight.measured_on == on))
        if file is not None and (w is None or w.file is None) and _weight_files(s, user_id) >= MAX_WEIGHT_FILES:
            raise ValueError(TOO_MANY_WEIGHT_FILES)
        if w is None:
            s.add(Weight(user_id=user_id, measured_on=on, kg=kg, file=file, file_name=file_name if file else ""))
            return None
        old = None
        if kg is not None:
            w.kg = kg
        if file is not None:
            old, w.file, w.file_name = w.file, file, file_name
        w.created_at = func.now()
        return old


def _weight_files(s: Session, user_id: int) -> int:
    """How many of a member's "Tjelesna kompozicija" entries hold a document."""
    return s.scalar(select(func.count()).select_from(Weight)
                    .where(Weight.user_id == user_id, Weight.file.is_not(None)))


def weight_files_full(user_id: int, on: date) -> bool:
    """Whether a document for the member's entry of day `on` would be one
    past MAX_WEIGHT_FILES (6.12.2026): the day's entry holds none (a new
    day, or a mass alone) and MAX_WEIGHT_FILES of his already do. A plain
    read: POST /karton/masa asks it before a byte is stored; set_weight
    asks again under the row lock."""
    with session_scope() as s:
        if s.scalar(select(Weight.id).where(Weight.user_id == user_id, Weight.measured_on == on,
                                            Weight.file.is_not(None))) is not None:
            return False                                # a replacement: the count stays
        return _weight_files(s, user_id) >= MAX_WEIGHT_FILES


def weights(user_id: int) -> list[Weight]:
    """A member's "Tjelesna kompozicija", the newest day first: its history
    (the first entry that has a mass is the karton's value)."""
    with session_scope() as s:
        return list(s.scalars(select(Weight).where(Weight.user_id == user_id)
                              .order_by(Weight.measured_on.desc(), Weight.id.desc())))


def delete_weight(weight_id: int, user_id: int) -> str | None:
    """A member deletes his OWN entries only: user_id is part of the match.
    Returns its document's stored name for the caller to delete from
    storage (the row first), "" for an entry with none; None: none such of
    his."""
    with session_scope() as s:
        return s.scalar(sa_delete(Weight).where(Weight.id == weight_id, Weight.user_id == user_id)
                        .returning(func.coalesce(Weight.file, "")))


def set_limitations(user_id: int, text: str) -> str:
    """A member's limitations and pains, his own text on the karton: cleaned
    as copy is (copy.clean: line breaks kept, one empty line at most), "" for
    none, at most LIMITATIONS_MAX characters after that (ValueError
    LIMITATIONS_TOO_LONG, "Najviše 2000 znakova."). Returns what is stored.
    LookupError: no such member."""
    cleaned = copy.clean(text or "")
    if len(cleaned) > LIMITATIONS_MAX:
        raise ValueError(LIMITATIONS_TOO_LONG)
    with session_scope() as s:
        u = s.get(User, user_id)
        if u is None:
            raise LookupError(user_id)
        u.limitations = cleaned
    return cleaned


def limitation_files(user_id: int) -> list[LimitationFile]:
    """A member's documents under his limitations, the newest first."""
    with session_scope() as s:
        return list(s.scalars(select(LimitationFile).where(LimitationFile.user_id == user_id)
                              .order_by(LimitationFile.created_at.desc(), LimitationFile.id.desc())))


def add_limitation_file(user_id: int, file: str, name: str = "") -> int:
    """File a stored document (its name) under a member's limitations, its
    list name `name` (doc_name's, cleaned again here: "Dokument" for none);
    the new row's id. At most MAX_LIMITATION_FILES (10): ValueError
    TOO_MANY_FILES ("Najviše 10 dokumenata.") past them, the caller deleting
    the file it stored. Under the member's row lock (FOR NO KEY UPDATE, as
    set_photo's), so two uploads at once take turns and the count holds:
    at nine, one of them is the tenth and the other is refused.
    LookupError: no such member; ValueError: a name that is a path."""
    _checked_file(file)
    name = doc_name(name)
    with session_scope() as s:
        if s.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True)).first() is None:
            raise LookupError(user_id)
        held = s.scalar(select(func.count()).select_from(LimitationFile).where(LimitationFile.user_id == user_id))
        if held >= MAX_LIMITATION_FILES:
            raise ValueError(TOO_MANY_FILES)
        row = LimitationFile(user_id=user_id, file=file, name=name)
        s.add(row)
        s.flush()
        return row.id


def delete_limitation_file(file_id: int, user_id: int) -> str | None:
    """A member deletes his OWN document only: user_id is part of the match.
    Returns its file's name for the caller to delete from storage (the row
    first); None: none such of his."""
    with session_scope() as s:
        return s.scalar(sa_delete(LimitationFile)
                        .where(LimitationFile.id == file_id, LimitationFile.user_id == user_id)
                        .returning(LimitationFile.file))


def photo_months(today: date | None = None) -> list[date]:
    """The months a photo may be filed to, as their firsts: this month first,
    then the PHOTO_MONTHS − 1 before it (the karton's Mjesec select: an old
    photo goes to its own month)."""
    first = (today or config.today()).replace(day=1)
    months = [first]
    while len(months) < PHOTO_MONTHS:
        months.append((months[-1] - timedelta(days=1)).replace(day=1))
    return months


def read_month(raw: str | None, today: date | None = None) -> date:
    """The Mjesec a photo form posts, "2026-11", as that month's first, when
    it is one of photo_months; else ValueError BAD_MONTH ("Neispravan
    mjesec.")."""
    value = (raw or "").strip()
    try:
        month = date.fromisoformat(value + "-01") if re.fullmatch(r"[0-9]{4}-[0-9]{2}", value) else None
    except ValueError:
        month = None
    if month is None or month not in photo_months(today):
        raise ValueError(BAD_MONTH)
    return month


def photos(user_id: int) -> list[ProgressPhoto]:
    """A member's photos, the newest month first (the karton's row)."""
    with session_scope() as s:
        return list(s.scalars(select(ProgressPhoto).where(ProgressPhoto.user_id == user_id)
                              .order_by(ProgressPhoto.month.desc())))


def set_photo(user_id: int, month: date, name: str) -> str | None:
    """File a stored photo (its name) as a member's photo of `month` (its
    first). One a month: a photo the month had is replaced, and its name is
    returned for the caller to delete from storage now that no row names it
    (the row first, as an announcement's photo); None when the month had
    none. Under the member's row lock (FOR NO KEY UPDATE: his bookings and
    logs are not held up), so two uploads for one month at once take turns
    and each photo replaced is named to exactly one caller: no file is left
    behind. LookupError: no such member (the caller deletes the file it
    stored); ValueError: a name that is a path, not a file."""
    if not name or len(name) > 120 or "/" in name or "\\" in name or ".." in name:
        raise ValueError(f"not a file name: {name!r}")
    month = month.replace(day=1)
    with session_scope() as s:
        if s.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True)).first() is None:
            raise LookupError(user_id)
        p = s.scalar(select(ProgressPhoto).where(ProgressPhoto.user_id == user_id, ProgressPhoto.month == month))
        if p is None:
            s.add(ProgressPhoto(user_id=user_id, month=month, image=name))
            return None
        old = p.image
        p.image, p.created_at = name, func.now()
        return old


def delete_photo(photo_id: int, user_id: int) -> str | None:
    """A member deletes his OWN photo only: user_id is part of the match.
    Returns its file's name for the caller to delete from storage (the row
    first); None: none such of his."""
    with session_scope() as s:
        return s.scalar(sa_delete(ProgressPhoto)
                        .where(ProgressPhoto.id == photo_id, ProgressPhoto.user_id == user_id)
                        .returning(ProgressPhoto.image))


def file_owner(name: str) -> int | None:
    """Whose karton file a stored name is (/media: the member and staff see
    it, nobody else): a progress photo (ProgressPhoto.image), since
    25.11.2026 a document under his limitations (LimitationFile.file) or an
    entry's of his "Tjelesna kompozicija" (Weight.file); None when no row
    holds the name."""
    with session_scope() as s:
        return s.scalar(union_all(select(ProgressPhoto.user_id).where(ProgressPhoto.image == name),
                                  select(LimitationFile.user_id).where(LimitationFile.file == name),
                                  select(Weight.user_id).where(Weight.file == name)).limit(1))


# ---------- training programmes (treninzi) ----------

def programs_for_level(level: str) -> list[Program]:
    """The client's automatic programmes: every one of the razina his
    upitnik gave him, whatever its type (23.11.2026, the owner: "I want to
    allow the users to be able to access all types of training. The
    questionnaire only determines the level of fitness and the trainings
    are available for everybody."; until then a programme's cilj had to
    match his too). Online programmes only (24.11.2026: a dvoranski one is
    the trainer's own plan for the gym, Program.venue). No hand-outs —
    matching IS the access. In GOALS' order (cijelo, gornji, donji, core; a
    type not among them last), each type by title; each with its days and
    their items loaded (the list says how many days), and their circuits
    and their parts' own names (26.11.2026)."""
    with session_scope() as s:
        rows = list(s.scalars(
            select(Program).where(Program.level == level, Program.venue == "online")
            .options(selectinload(Program.days).options(selectinload(ProgramDay.items),
                                                        selectinload(ProgramDay.circuits),
                                                        selectinload(ProgramDay.parts)))
            .order_by(Program.title)))
    order = list(upitnik.GOALS)
    return sorted(rows, key=lambda p: order.index(p.goal) if p.goal in upitnik.GOALS else len(order))


def client_can_view(program: Program, user_id: int) -> bool:
    """A client sees a programme iff it is an online one of the razina his
    upitnik gave him, whatever its type (since 23.11.2026:
    programs_for_level); a dvoranski one never (24.11.2026, Program.venue:
    its pages, its player and its clips are 403 to every client)."""
    if program.venue != "online":
        return False
    onb = get_onboarding(user_id)
    return onb is not None and program.level is not None and program.level == onb.level


# ---------- the library of exercises (/treninzi/vjezbe, 30.10.2026) ----------

EXERCISE_NAME_MAX = 160          # the column's length
EXERCISE_DUPLICATE = "Vježba s tim imenom već postoji."
# Every write that may set a name (a new exercise, a save) takes the table in
# this mode first: it conflicts with itself, so two saves cannot both find a
# name free and both write it (tested: without it the C locale's index lets
# "Čučanj" and "ČUČANJ" both in). Since 4.11.2026 every other write to an
# exercise's row takes it first too (its clip, its deletion), so they queue
# whole: a write that held the row and then needed the table (an UPDATE or a
# DELETE needs ROW EXCLUSIVE, which this mode refuses) would deadlock against
# one that held the table and waited on the row (tested).
_EXERCISES_LOCK = "LOCK TABLE exercises IN SHARE ROW EXCLUSIVE MODE"


def clean_name(text: str) -> str:
    """An exercise's name as stored: one line, trimmed, its spaces single."""
    return " ".join((text or "").split())


def clean_tags(text: str) -> str:
    """Tags as stored: each between two commas trimmed, its spaces single,
    the empty ones gone, joined by ", " ("  noge ,bučice,, kod   kuće " ->
    "noge, bučice, kod kuće")."""
    return ", ".join(t for t in (" ".join(x.split()) for x in (text or "").split(",")) if t)


def _checked_name(name: str) -> str:
    name = clean_name(name)
    if not name:
        raise ValueError("Naziv je obavezan.")
    if len(name) > EXERCISE_NAME_MAX:
        raise ValueError(f"Naziv može imati najviše {EXERCISE_NAME_MAX} znakova.")
    return name


def _named(s: Session, name: str, but: int | None = None) -> int | None:
    """The id of the exercise with this name, whatever its case (other than
    `but`), or None. Asked under _EXERCISES_LOCK. Casefolded here, not with
    the database's lower(): under the C locale (the dev and test databases)
    that folds ASCII only, so "Čučanj" and "čučanj" would pass as two."""
    want = name.casefold()
    return next((i for i, n in s.execute(select(Exercise.id, Exercise.name))
                 if i != but and n.casefold() == want), None)


def _duplicate(err: IntegrityError) -> bool:
    """Was it uq_exercises_name (a name the database folds to one it has)?"""
    return getattr(getattr(err.orig, "diag", None), "constraint_name", None) == "uq_exercises_name"


def _set_alternatives(s: Session, exercise_id: int, wanted) -> None:
    """Make the exercises a client may swap this one for exactly `wanted`
    (ids): its own rows of exercise_alternatives, those whose exercise_id is
    this one (a row ticked and not held is stored, one held and not ticked
    goes). The rows that point at it from other exercises are theirs, set on
    their pages, and are not touched (since 4.11.2026 a swap has a
    direction; until then a pair was one row, and unticking it on one
    exercise's page dropped it for both). Ids that are no exercise, and its
    own, are ignored."""
    t = exercise_alternatives
    wanted = {int(x) for x in wanted} - {exercise_id}
    if wanted:
        wanted &= set(s.scalars(select(Exercise.id).where(Exercise.id.in_(wanted))))
    held = set(s.scalars(select(t.c.alternative_id).where(t.c.exercise_id == exercise_id)))
    for other in sorted(wanted - held):
        s.execute(pg_insert(t).values(exercise_id=exercise_id, alternative_id=other).on_conflict_do_nothing())
    gone = held - wanted
    if gone:
        s.execute(sa_delete(t).where(t.c.exercise_id == exercise_id, t.c.alternative_id.in_(gone)))


def create_exercise(name: str, instructions: str = "", rep_note: str = "", tags: str = "",
                    alternatives=(), user_id: int | None = None) -> int:
    """A new library row with the exercises a client may swap it for
    (_set_alternatives); its id. ValueError with the sentence to show when
    the name is empty, too long or taken, whatever its case ("Vježba s tim
    imenom već postoji."). The texts are cleaned as copy is (copy.clean),
    the tags by clean_tags."""
    name = _checked_name(name)
    try:
        with session_scope() as s:
            s.execute(sa_text(_EXERCISES_LOCK))
            if _named(s, name) is not None:
                raise ValueError(EXERCISE_DUPLICATE)
            e = Exercise(name=name, instructions=copy.clean(instructions or ""),
                         rep_note=copy.clean(rep_note or ""), tags=clean_tags(tags), updated_by=user_id)
            s.add(e)
            s.flush()
            _set_alternatives(s, e.id, alternatives)
            return e.id
    except IntegrityError as err:
        if _duplicate(err):
            raise ValueError(EXERCISE_DUPLICATE) from None
        raise


def update_exercise(exercise_id: int, name: str, instructions: str, rep_note: str, tags: str,
                    alternatives=(), user_id: int | None = None) -> bool:
    """Save an exercise's texts and the exercises a client may swap it for
    (its own direction, _set_alternatives) in one go (the form's one POST);
    False for an exercise that is gone. ValueError as create_exercise's."""
    name = _checked_name(name)
    try:
        with session_scope() as s:
            s.execute(sa_text(_EXERCISES_LOCK))
            e = s.get(Exercise, exercise_id)
            if e is None:
                return False
            if _named(s, name, but=exercise_id) is not None:
                raise ValueError(EXERCISE_DUPLICATE)
            e.name, e.tags = name, clean_tags(tags)
            e.instructions, e.rep_note = copy.clean(instructions or ""), copy.clean(rep_note or "")
            e.updated_by = user_id
            _set_alternatives(s, exercise_id, alternatives)
            return True
    except IntegrityError as err:
        if _duplicate(err):
            raise ValueError(EXERCISE_DUPLICATE) from None
        raise


def exercise(exercise_id: int) -> Exercise | None:
    """One library row with its swaps loaded: the exercises a client may
    swap it for (Exercise.alternatives) and those it may stand in for
    (Exercise.stands_in_for)."""
    with session_scope() as s:
        return s.scalar(select(Exercise).where(Exercise.id == exercise_id)
                        .options(selectinload(Exercise.alternatives_to), selectinload(Exercise.alternatives_from)))


def _holding(exercise_ids):
    """The ids of the programmes whose days hold any of these exercises (a
    select of exercise ids, or a list): a subquery."""
    return (select(ProgramDay.program_id).join(ProgramDayItem, ProgramDayItem.day_id == ProgramDay.id)
            .where(ProgramDayItem.exercise_id.in_(exercise_ids)))


def exercises(q: str = "") -> list[tuple[Exercise, int]]:
    """The library in the alphabet's order (alpha_key), each exercise with the
    number of programmes that hold it (in any of their days). With q, only
    those whose name or tags hold every word of it, whatever its case and
    the Croatian letters' marks (models.matches over models.fold, since
    23.11.2026: "cuc" finds "Čučanj", "kod kuce" the tag "kod kuće", as the
    day editor's "Dodaj vježbu" and the library's live filter match);
    every one without."""
    with session_scope() as s:
        used = dict(s.execute(select(ProgramDayItem.exercise_id, func.count(func.distinct(ProgramDay.program_id)))
                              .join(ProgramDay, ProgramDay.id == ProgramDayItem.day_id)
                              .where(ProgramDayItem.exercise_id.is_not(None))      # a slot holds none (26.11.2026)
                              .group_by(ProgramDayItem.exercise_id)).all())
        rows = list(s.scalars(select(Exercise)))
    rows = [e for e in rows if matches(q, e.name, e.tags)]
    return [(e, used.get(e.id, 0)) for e in sorted(rows, key=lambda e: alpha_key(e.name))]


def tag_counts() -> list[tuple[str, int]]:
    """Every tag of the library with the number of exercises that carry it
    (23.11.2026: the chips under both exercise searches, the library's and
    the day editor's "Dodaj vježbu"; the owner: "search the items used in
    the exercise like for example 'girja'"). Counted folded (models.fold:
    "TRX" and "trx" are one tag, "Leđa" and "leđa" one; an exercise counts a
    tag once), each shown in its most frequent spelling (a tie: the first in
    the alphabet's order, alpha_key, then the code points', so the answer
    never depends on the rows' order); the most used first, then the
    alphabet's order. One query, the exercises' tags (Exercise.tag_items)."""
    with session_scope() as s:
        rows = list(s.scalars(select(Exercise).options(load_only(Exercise.tags))))
    carried: dict[str, int] = {}                     # a folded tag -> how many exercises carry it
    spelled: dict[str, dict[str, int]] = {}          # a folded tag -> each spelling -> how many
    for e in rows:
        seen: set[str] = set()
        for tag in e.tag_items:
            key = fold(tag)
            if key in seen:
                continue
            seen.add(key)
            carried[key] = carried.get(key, 0) + 1
            ways = spelled.setdefault(key, {})
            ways[tag] = ways.get(tag, 0) + 1
    shown = {key: min(ways, key=lambda t: (-ways[t], alpha_key(t), t)) for key, ways in spelled.items()}
    return sorted(((shown[key], n) for key, n in carried.items()), key=lambda r: (-r[1], alpha_key(r[0]), r[0]))


def program_name(p: Program) -> str:
    """A programme as the library's pages name it: its title, and its
    razina's label after it when it has one, "Booty build (napredna
    razina)" (30.10.2026, the owner: three live programmes share the title
    "Booty build", one per razina, and the title alone sent him to the wrong
    one). The label is upitnik.LEVELS', lower-cased mid-sentence."""
    label = upitnik.LEVELS.get(p.level or "")
    return f"{p.title} ({label.lower()})" if label else p.title


def exercise_programs(exercise_id: int) -> list[Program]:
    """The programmes that hold an exercise in any of their days, in the
    alphabet's order of their names (program_name)."""
    with session_scope() as s:
        rows = list(s.scalars(select(Program).where(Program.id.in_(_holding([exercise_id])))))
    return sorted(rows, key=lambda p: alpha_key(program_name(p)))


def delete_exercise(exercise_id: int) -> tuple[str | None, int] | None:
    """Delete a library row, whatever holds it (4.11.2026, the owner: "allow
    Amir to delete exercises even if they are part of some training and that
    the programme/training stays but it will just be without that
    exercise"): its items go from every day that holds it (the foreign key
    cascades), the days and the programmes stay, a day left with none too
    ("Trening još nema vježbi."), and its pairs of similar exercises go with
    it. A pass keeps what it saved of it (WorkoutLog.done, a snapshot).
    Its locks, in this order: the table's (_EXERCISES_LOCK, as every write
    to an exercise takes it first: a save of this one waits whole, or this
    waits on it, never each on the other), the row FOR UPDATE, then the
    rows of the programmes that hold it, in their ids' order (every write
    to a programme's days or their items locks the programme's row; one
    order), each one's updated_at bumped. add_day_item keeps its own order
    (the row FOR KEY SHARE, then the programme), which the table's lock
    does not refuse. Returns (its clip's file name for the caller to delete
    from storage, None without one; the number of days it was taken out
    of), None for a row already gone.

    A gym training is a record, so an item that holds it keeps its name
    when the row goes (exercise_id SET NULL: GymTrainingItem.gone), which is
    right for a set done and wrong for a station nobody has done yet: since
    29.11.2026 every gym item of it that holds NO saved set (one a trainer
    prepared ahead, a station chosen and left) becomes an empty one in this
    same transaction (no exercise, no name), its hint the exercise's name
    cut to the column when it has none of its own, its numbers and its
    comment kept: the member's page offers it as a station, or a Kružni
    set's row, to pick an exercise for, the picker starting from the old
    name (prepared_gym_items counts them for the delete's question). An
    item that holds a saved set stays as it is, the record by name. The
    trainings that hold it are locked first, in their ids' order, after
    the programmes: every gym write takes its training's row before it
    touches an item (a tick in flight is waited for, and its set seen: the
    item stays by name; a tick after it finds the item empty), and one that
    takes an exercise FOR KEY SHARE takes it before its training's row, so
    a write of this one waits on the row above, never the other way."""
    with session_scope() as s:
        s.execute(sa_text(_EXERCISES_LOCK))
        e = s.get(Exercise, exercise_id, with_for_update=True)
        if e is None:
            return None
        for p in s.scalars(select(Program).where(Program.id.in_(_holding([exercise_id])))
                           .order_by(Program.id).with_for_update()):
            p.updated_at = func.now()
        days = s.scalar(select(func.count(func.distinct(ProgramDayItem.day_id)))
                        .where(ProgramDayItem.exercise_id == exercise_id))
        s.execute(select(GymTraining.id).where(GymTraining.id.in_(
            select(GymTrainingItem.training_id).where(GymTrainingItem.exercise_id == exercise_id)))
            .order_by(GymTraining.id).with_for_update()).all()
        hint = e.name[:GymTrainingItem.__table__.c.hint.type.length]
        s.execute(sa_update(GymTrainingItem)
                  .where(GymTrainingItem.exercise_id == exercise_id, GymTrainingItem.done == "[]")
                  .values(exercise_id=None, exercise_name="",
                          hint=case((GymTrainingItem.hint == "", hint), else_=GymTrainingItem.hint))
                  .execution_options(synchronize_session=False))
        video = e.video
        s.delete(e)
        return video, days


def prepared_gym_items(exercise_id: int) -> tuple[int, int]:
    """How many gym items hold an exercise with no saved set (a station or
    a Kružni set's row prepared or chosen and not yet done: what
    delete_exercise empties, 29.11.2026), and in the trainings of how many
    members: the exercise page's delete question says so."""
    with session_scope() as s:
        n, members = s.execute(
            select(func.count(GymTrainingItem.id), func.count(func.distinct(GymTraining.user_id)))
            .select_from(GymTrainingItem).join(GymTraining, GymTraining.id == GymTrainingItem.training_id)
            .where(GymTrainingItem.exercise_id == exercise_id, GymTrainingItem.done == "[]")).one()
    return n, members


def set_exercise_video(exercise_id: int, name: str | None, user_id: int | None = None) -> str | None:
    """Give an exercise a stored clip (None: no clip) and return the one it
    had, which the caller deletes from storage once no row names it (the
    announcements' photos' order). LookupError for an exercise that is gone:
    the caller deletes the clip it stored for it. The table's lock first, as
    every write to an exercise (since 4.11.2026: holding the row and then
    needing the table for its UPDATE, it would deadlock against a delete
    holding the table and waiting on the row)."""
    with session_scope() as s:
        s.execute(sa_text(_EXERCISES_LOCK))
        e = s.get(Exercise, exercise_id, with_for_update=True)
        if e is None:
            raise LookupError(exercise_id)
        old = e.video
        e.video, e.updated_by = name, user_id
        return old


def video_programs(name: str) -> list[Program] | None:
    """Who may watch a stored clip (/media): None when neither an exercise
    nor a day holds it (an exercise's clip, a day's intro video), else the
    programmes that hold its exercise in a day, or an exercise it may stand
    in for (the player shows an exercise swapped in, its clip too,
    30.10.2026; since 4.11.2026 a swap has a direction, so only a target of
    one the programme holds: not an exercise that merely points at one), or
    whose day it introduces (a client watches it through one of his matched
    programmes; staff watch any)."""
    with session_scope() as s:
        ids = select(Exercise.id).where(Exercise.video == name)
        intro = select(ProgramDay.program_id).where(ProgramDay.intro_video == name)
        if not (s.scalar(select(func.count()).select_from(ids.subquery()))
                or s.scalar(select(func.count()).select_from(intro.subquery()))):
            return None
        t = exercise_alternatives
        stands_in_for = select(t.c.exercise_id).where(t.c.alternative_id.in_(ids))
        return list(s.scalars(select(Program).where(or_(Program.id.in_(_holding(ids)),
                                                        Program.id.in_(_holding(stands_in_for)),
                                                        Program.id.in_(intro)))))


def all_programs() -> list[tuple[Program, int, int]]:
    """Trainer library: every programme with its number of days and of
    exercises across them (a slot is none: 26.11.2026), combos first."""
    with session_scope() as s:
        days = (select(ProgramDay.program_id, func.count().label("n"))
                .group_by(ProgramDay.program_id).subquery())
        items = (select(ProgramDay.program_id, func.count(ProgramDayItem.id).label("n"))
                 .join(ProgramDayItem, ProgramDayItem.day_id == ProgramDay.id)
                 .where(ProgramDayItem.exercise_id.is_not(None))
                 .group_by(ProgramDay.program_id).subquery())
        rows = s.execute(
            select(Program, func.coalesce(days.c.n, 0), func.coalesce(items.c.n, 0))
            .join(days, days.c.program_id == Program.id, isouter=True)
            .join(items, items.c.program_id == Program.id, isouter=True)
            .order_by(Program.level.desc(), Program.goal, Program.title)
        ).all()
        return [(p, nd, ni) for p, nd, ni in rows]


def program_slot_counts() -> dict[int, int]:
    """How many empty slots each programme holds across its days
    (26.11.2026), for the ones that hold any: staff's /treninzi table says
    them beside the count of exercises, so a template of slots alone is not
    flagged "prazno!"."""
    with session_scope() as s:
        return {pid: n for pid, n in s.execute(
            select(ProgramDay.program_id, func.count(ProgramDayItem.id))
            .join(ProgramDayItem, ProgramDayItem.day_id == ProgramDay.id)
            .where(ProgramDayItem.exercise_id.is_(None))
            .group_by(ProgramDay.program_id))}


def create_program(title: str, intro: str | None,
                   level: str | None = None, goal: str | None = None, venue: str = "online") -> int:
    """A new programme, with no day; `venue` a VENUES key (24.11.2026),
    online unless said."""
    with session_scope() as s:
        p = Program(title=title, intro=intro, level=level, goal=goal, venue=venue)
        s.add(p)
        s.flush()
        return p.id


def get_program(program_id: int) -> Program | None:
    """A programme with its days and their items, each item with its
    exercise (ProgramDayItem's joined load), and the days' circuits and
    their parts' own names (26.11.2026)."""
    with session_scope() as s:
        return s.scalar(select(Program).where(Program.id == program_id)
                        .options(selectinload(Program.days).options(selectinload(ProgramDay.items),
                                                                    selectinload(ProgramDay.circuits),
                                                                    selectinload(ProgramDay.parts))))


# a programme made online while one of its days holds a slot (26.11.2026: a
# client must never meet a slot; an online programme's days hold none)
SLOTS_NOT_ONLINE = "Program ima prazna mjesta — popuni ih ili obriši prije nego postane online."


def update_program(program_id: int, title: str, intro: str | None,
                   level: str | None = None, goal: str | None = None, venue: str | None = None) -> None:
    """The programme's form saved; `venue` a VENUES key (24.11.2026), None
    keeps the one it has. Since 26.11.2026 a programme that would be online
    while a day of it holds a slot is refused, ValueError SLOTS_NOT_ONLINE,
    nothing saved; its row is locked first (FOR UPDATE, as add_day_slot
    takes it), so a slot added at once and the switch never both pass."""
    with session_scope() as s:
        p = s.get(Program, program_id, with_for_update=True)
        if p is not None:
            if (venue or p.venue) == "online" and s.scalar(
                    select(func.count(ProgramDayItem.id)).join(ProgramDay, ProgramDay.id == ProgramDayItem.day_id)
                    .where(ProgramDay.program_id == program_id, ProgramDayItem.exercise_id.is_(None))):
                raise ValueError(SLOTS_NOT_ONLINE)
            p.title, p.intro, p.level, p.goal = title, intro, level, goal
            if venue is not None:
                p.venue = venue


def delete_program(program_id: int) -> list[str] | None:
    """Delete a programme, its days and their items. The exercises they
    pointed at, and their clips, stay in the library; the days' intro videos
    go with the days: their file names are returned for the caller to delete
    from storage (the rows first, so no page names a file that is gone).
    None for a programme already gone."""
    with session_scope() as s:
        p = s.get(Program, program_id, with_for_update=True)
        if p is None:
            return None
        videos = list(s.scalars(select(ProgramDay.intro_video)
                                .where(ProgramDay.program_id == program_id, ProgramDay.intro_video.is_not(None))))
        s.delete(p)
        return videos


# ---------- a programme's days and their exercises (30.10.2026, stage 2) ----------
# Every write to a programme's days or their items takes the programme's row
# first, then the day's (_day_locked): one lock, one order, so two editors at
# once never read the order half changed nor take one position twice (the
# positions are unique, deferred to the commit for ↑ / ↓).

DAY_TITLE_MAX = 160              # the column's length
ITEM_NOTE_MAX = 500
# what an item's numbers may be, (least, most); else BAD_NUMBER. The planned
# weight (25.11.2026, "Kilaža (kg)") goes in steps of half a kilo.
ITEM_LIMITS = {"sets": (1, 99), "reps": (1, 999), "seconds": (1, 3600), "rest_seconds": (0, 3600),
               "rest_after_seconds": (0, 3600), "kg": (Decimal("0.5"), Decimal(500))}
BAD_NUMBER = "Neispravan broj."


def _checked_item_kg(kg) -> Decimal:
    """An item's planned weight as stored (Numeric(5, 1)): a number in steps
    of 0.5 within ITEM_LIMITS["kg"] (0.5–500), else ValueError BAD_NUMBER."""
    if isinstance(kg, bool) or not isinstance(kg, (Decimal, int, float)):
        raise ValueError(BAD_NUMBER)
    kg = Decimal(str(kg))
    least, most = ITEM_LIMITS["kg"]
    if not kg.is_finite() or (kg * 2) % 1 or not least <= kg <= most:
        raise ValueError(BAD_NUMBER)
    return kg.quantize(Decimal("0.1"))


def read_item_kg(raw: str | None) -> Decimal | None:
    """An item's "Kilaža (kg)" as the day editor's forms post it: "" (or
    spaces) is none; else ASCII digits, a decimal comma or point ("2,5" or
    "2.5", as a set's kilograms), in steps of 0.5 within 0.5–500; else
    ValueError BAD_NUMBER ("Neispravan broj.")."""
    value = (raw or "").strip()
    if not value:
        return None
    if not re.fullmatch(r"[0-9]{1,3}(?:[.,][0-9]{1,2})?", value):
        raise ValueError(BAD_NUMBER)
    return _checked_item_kg(Decimal(value.replace(",", ".")))


def _checked_item_numbers(**numbers) -> None:
    """An item's numbers as given (None for none, KEEP for one kept as
    stored), each within ITEM_LIMITS, the weight in steps of 0.5; else
    ValueError BAD_NUMBER."""
    for field, value in numbers.items():
        if value is None or value is KEEP:
            continue
        if field == "kg":
            _checked_item_kg(value)
            continue
        least, most = ITEM_LIMITS[field]
        if not least <= value <= most:
            raise ValueError(BAD_NUMBER)


def _day_locked(s: Session, day_id: int) -> tuple[Program, ProgramDay] | None:
    """(programme, day), the programme's row locked, then the day's; None
    when the day is gone (or went while the lock was awaited)."""
    pid = s.scalar(select(ProgramDay.program_id).where(ProgramDay.id == day_id))
    if pid is None:
        return None
    p = s.get(Program, pid, with_for_update=True)
    day = s.get(ProgramDay, day_id, with_for_update=True, populate_existing=True) if p is not None else None
    if day is None or day.program_id != pid:
        return None
    return p, day


def _item_locked(s: Session, item_id: int) -> tuple[Program, ProgramDay, ProgramDayItem] | None:
    """(programme, day, item) under _day_locked's locks; None when the item
    is gone."""
    day_id = s.scalar(select(ProgramDayItem.day_id).where(ProgramDayItem.id == item_id))
    found = _day_locked(s, day_id) if day_id is not None else None
    it = s.get(ProgramDayItem, item_id, populate_existing=True) if found else None
    if it is None or it.day_id != day_id:
        return None
    return (*found, it)


def add_day(program_id: int) -> int | None:
    """A new day after the last ("Trening N+1": no title, no weekday, no
    intro); its id. None when the programme is gone."""
    with session_scope() as s:
        p = s.get(Program, program_id, with_for_update=True)
        if p is None:
            return None
        last = s.scalar(select(func.coalesce(func.max(ProgramDay.position), 0))
                        .where(ProgramDay.program_id == program_id))
        day = ProgramDay(program_id=program_id, position=last + 1, title="", weekday=None, intro="")
        s.add(day)
        p.updated_at = func.now()
        s.flush()
        return day.id


def get_day(day_id: int) -> ProgramDay | None:
    """A day with its programme, its items, each with its exercise (a
    slot's none), its circuits and its parts' own names loaded (usable once
    the session is closed)."""
    with session_scope() as s:
        return s.scalar(select(ProgramDay).where(ProgramDay.id == day_id)
                        .options(selectinload(ProgramDay.items), selectinload(ProgramDay.circuits),
                                 selectinload(ProgramDay.parts), joinedload(ProgramDay.program)))


def update_day(day_id: int, title: str, weekday: int | None, intro: str) -> bool:
    """Save a day's title (one line, its spaces single), suggested weekday
    (0–6, None for none) and intro (cleaned as copy is: its line breaks
    kept); False for a day that is gone. ValueError with the sentence to show
    for a title past DAY_TITLE_MAX or a weekday that is none."""
    title = clean_name(title)
    if len(title) > DAY_TITLE_MAX:
        raise ValueError(f"Naslov može imati najviše {DAY_TITLE_MAX} znakova.")
    if weekday is not None and not 0 <= weekday <= 6:
        raise ValueError("Odaberi dan u tjednu.")
    with session_scope() as s:
        found = _day_locked(s, day_id)
        if found is None:
            return False
        p, day = found
        day.title, day.weekday, day.intro = title, weekday, copy.clean(intro or "")
        p.updated_at = func.now()
        return True


def delete_day(day_id: int) -> str | None:
    """Delete a day and its items (their exercises stay in the library); the
    later days move up, so the days stay Trening 1 … Trening N. Returns its
    intro video's file name for the caller to delete from storage, None
    without one or for a day already gone."""
    with session_scope() as s:
        found = _day_locked(s, day_id)
        if found is None:
            return None
        p, day = found
        video = day.intro_video
        s.delete(day)
        s.flush()
        for n, d in enumerate(s.scalars(select(ProgramDay).where(ProgramDay.program_id == p.id)
                                        .order_by(ProgramDay.position)), start=1):
            d.position = n
        p.updated_at = func.now()
        return video


def move_day(day_id: int, direction: str) -> bool:
    """Swap a day with its neighbour: "gore" the one before it, "dolje" the
    one after (their numbers trade: Trening 2 becomes Trening 1). False: no
    such day, a direction that is neither, or none beyond it that way. The
    two positions trade in one flush; the unique constraint is deferred to
    the commit, which sees the swap whole."""
    if direction not in ("gore", "dolje"):
        return False
    with session_scope() as s:
        found = _day_locked(s, day_id)
        if found is None:
            return False
        p, day = found
        rows = list(s.scalars(select(ProgramDay).where(ProgramDay.program_id == p.id)
                              .order_by(ProgramDay.position)))
        i = next(k for k, d in enumerate(rows) if d.id == day_id)
        j = i - 1 if direction == "gore" else i + 1
        if not 0 <= j < len(rows):
            return False
        rows[i].position, rows[j].position = rows[j].position, rows[i].position
        p.updated_at = func.now()
        return True


def set_day_video(day_id: int, name: str | None) -> str | None:
    """Give a day a stored intro video (None: no video) and return the one
    it had, which the caller deletes from storage once no row names it (an
    exercise's clip's order). LookupError for a day that is gone: the caller
    deletes the file it stored for it."""
    with session_scope() as s:
        found = _day_locked(s, day_id)
        if found is None:
            raise LookupError(day_id)
        p, day = found
        old = day.intro_video
        day.intro_video = name
        p.updated_at = func.now()
        return old


def add_day_item(day_id: int, exercise_id: int, section: str, sets: int | None = None, reps: int | None = None,
                 seconds: int | None = None, kg=None) -> int | None:
    """Put a library exercise last in a day, in a section (SECTIONS); the
    new item's id. Since 25.11.2026 (the day editor's add card: a row
    complete in one step) it may come with what the day asks of it, its
    sets, reps, seconds and planned weight in kg, each optional (None:
    none) and within ITEM_LIMITS, else ValueError BAD_NUMBER and nothing is
    added; the rests and the note are its row form's. None when the section
    is not one, or the day or the exercise is gone (deleted while it was
    added too: the foreign key). The exercise's row is taken FOR KEY SHARE first (the lock
    the foreign key's check takes), then the programme's, the order
    delete_exercise follows after the table's lock (the exercise, then the
    programmes that hold it), so an add and a delete of one exercise never
    wait on each other in a circle; one that waited on a delete finds the
    row gone. It takes no table lock: its KEY SHARE (ROW SHARE on the table)
    does not conflict with _EXERCISES_LOCK, so adds never queue behind
    saves."""
    if section not in SECTIONS:
        return None
    _checked_item_numbers(sets=sets, reps=reps, seconds=seconds, kg=kg)
    try:
        with session_scope() as s:
            if s.get(Exercise, exercise_id, with_for_update={"read": True, "key_share": True}) is None:
                return None
            found = _day_locked(s, day_id)
            if found is None:
                return None
            p, day = found
            last = s.scalar(select(func.coalesce(func.max(ProgramDayItem.position), 0))
                            .where(ProgramDayItem.day_id == day_id))
            it = ProgramDayItem(day_id=day_id, position=last + 1, section=section, exercise_id=exercise_id, note="",
                                sets=sets, reps=reps, seconds=seconds,
                                kg=None if kg is None else _checked_item_kg(kg))
            s.add(it)
            p.updated_at = func.now()
            s.flush()
            return it.id
    except IntegrityError:
        return None


# ---------- a dvoranski programme's empty slots (26.11.2026) ----------
# The owner: "for gym trainings, we will devise two templates with no
# particular exercises connected to them … only slots to put them in." A
# slot is a day's item with no exercise (models.ProgramDayItem.is_slot): its
# place, its numbers, its note and its hint, filled from the library later.

HINT_MAX = 80                    # the column's length: a slot's hint is cut to it
SLOTS_GYM_ONLY = "Prazna mjesta idu samo u dvoranske programe."
SLOT_FILLED = "Mjesto je već popunjeno."


def clean_hint(text: str | None) -> str:
    """A slot's hint as stored: one line, its spaces single (clean_name),
    cut to HINT_MAX characters."""
    return clean_name(clean_name(text or "")[:HINT_MAX])


def add_day_slot(day_id: int, section: str, hint: str = "", sets: int | None = None, reps: int | None = None,
                 seconds: int | None = None, kg=None) -> int | None:
    """Put an empty slot last in a day, in a section (SECTIONS): no exercise
    yet, its hint (clean_hint: one line, cut to 80; "" for none) and what
    the day asks of it, the numbers an item's (ITEM_LIMITS, else ValueError
    BAD_NUMBER, nothing added); the new item's id. Under _day_locked, as
    every write to a day; a day of an online programme refuses it,
    ValueError SLOTS_GYM_ONLY ("Prazna mjesta idu samo u dvoranske
    programe.": a client must never meet a slot; update_program refuses the
    other way round under the same row's lock). None when the section is
    not one or the day is gone."""
    if section not in SECTIONS:
        return None
    _checked_item_numbers(sets=sets, reps=reps, seconds=seconds, kg=kg)
    with session_scope() as s:
        found = _day_locked(s, day_id)
        if found is None:
            return None
        p, day = found
        if p.venue != "dvorana":
            raise ValueError(SLOTS_GYM_ONLY)
        last = s.scalar(select(func.coalesce(func.max(ProgramDayItem.position), 0))
                        .where(ProgramDayItem.day_id == day_id))
        it = ProgramDayItem(day_id=day_id, position=last + 1, section=section, exercise_id=None, hint=clean_hint(hint),
                            note="", sets=sets, reps=reps, seconds=seconds,
                            kg=None if kg is None else _checked_item_kg(kg))
        s.add(it)
        p.updated_at = func.now()
        s.flush()
        return it.id


def fill_slot(item_id: int, exercise_id: int) -> bool:
    """Put a library exercise into a slot ("Popuni vježbom"): from then on it
    is an ordinary row of its day, its place, numbers and note as they were
    (its hint kept, unshown). The exercise's row is taken FOR KEY SHARE
    first, then the day's locks (_item_locked), add_day_item's order. False
    for an item that is gone. ValueError with the sentence to show: an
    exercise that is not in the library UNKNOWN_EXERCISE ("Nepoznata
    vježba."), an item that is no slot SLOT_FILLED ("Mjesto je već
    popunjeno.")."""
    try:
        with session_scope() as s:
            if s.get(Exercise, exercise_id, with_for_update={"read": True, "key_share": True}) is None:
                raise ValueError(UNKNOWN_EXERCISE)
            found = _item_locked(s, item_id)
            if found is None:
                return False
            p, _, it = found
            if it.exercise_id is not None:
                raise ValueError(SLOT_FILLED)
            it.exercise_id = exercise_id
            p.updated_at = func.now()
            return True
    except IntegrityError:                           # the exercise deleted under it: the foreign key
        raise ValueError(UNKNOWN_EXERCISE) from None


def get_day_item(item_id: int) -> ProgramDayItem | None:
    """An item with its exercise (a slot's none) and its day loaded."""
    with session_scope() as s:
        return s.scalar(select(ProgramDayItem).where(ProgramDayItem.id == item_id)
                        .options(joinedload(ProgramDayItem.day)))


def update_day_item(item_id: int, section: str, sets: int | None, reps: int | None, seconds: int | None,
                    rest_seconds: int | None, rest_after_seconds: int | None, note: str, kg=KEEP,
                    hint=KEEP) -> bool:
    """Save what a day asks of an exercise: its section, sets, reps and
    seconds (either or both since 24.11.2026: "5 ponavljanja po 30 s"),
    the rest between sets, the rest after it (before the next exercise),
    a note (stripped) and since 25.11.2026 its planned weight in kg (0.5–
    500 in steps of 0.5); None for a number not set. `sets`, `rest_seconds`
    or `rest_after_seconds` given as KEEP (a circuit part's row form asks
    none of them, they do not apply there: the first two since 24.11.2026,
    the rest after it since 25.11.2026, no pause between a circuit's
    exercises) stays what it is, read under the lock, and so does `kg`
    when not given (a caller that names no weight keeps it), and since
    26.11.2026 a slot's `hint` (its row form's "Natuknica", clean_hint; an
    exercise's row posts none: kept). An item moved
    to another section goes last in it. False for an item that is gone.
    ValueError with the sentence to show: a number out of ITEM_LIMITS
    ("Neispravan broj."), a note past ITEM_NOTE_MAX, a section that is
    none."""
    if section not in SECTIONS:
        raise ValueError("Odaberi dio treninga.")
    _checked_item_numbers(sets=sets, reps=reps, seconds=seconds, rest_seconds=rest_seconds,
                          rest_after_seconds=rest_after_seconds, kg=kg)
    note = (note or "").strip()
    if len(note) > ITEM_NOTE_MAX:
        raise ValueError(f"Napomena može imati najviše {ITEM_NOTE_MAX} znakova.")
    with session_scope() as s:
        found = _item_locked(s, item_id)
        if found is None:
            return False
        p, day, it = found
        if section != it.section:
            it.section = section
            it.position = s.scalar(select(func.max(ProgramDayItem.position))
                                   .where(ProgramDayItem.day_id == day.id)) + 1
        if sets is not KEEP:
            it.sets = sets
        if rest_seconds is not KEEP:
            it.rest_seconds = rest_seconds
        if rest_after_seconds is not KEEP:
            it.rest_after_seconds = rest_after_seconds
        if kg is not KEEP:
            it.kg = None if kg is None else _checked_item_kg(kg)
        if hint is not KEEP:
            it.hint = clean_hint(hint)
        it.reps, it.seconds, it.note = reps, seconds, note
        p.updated_at = func.now()
        return True


# ---------- a part of a day done as a circuit (24.11.2026, kružni trening) ----------
# The owner: "Amir wants a new type of training called 'kružni trening' where
# he has sections of multiple exercises with no pause or a very short pause
# between them and then a longer pause between these multiple sets."
# models.ProgramDayCircuit: a row per part done as a circuit, its rounds and
# its rest after a round (since 25.11.2026 the only rest there: no pause
# between its exercises). Written under _day_locked, as every write to a
# day: the programme's row, then the day's.

CIRCUIT_LIMITS = {"rounds": (2, 20), "rest_seconds": (0, 3600)}
NO_SECTION = "Odaberi dio treninga."


def set_circuit(day_id: int, section: str, rounds: int | None, rest_seconds: int | None) -> bool:
    """Make a part of a day a circuit (SECTIONS' key `section`): `rounds`
    rounds (2–20), `rest_seconds` between two rounds (0–3600; None for
    none); a part that is one already takes the new numbers. False for a
    day that is gone. ValueError with the sentence to show: NO_SECTION
    ("Odaberi dio treninga.") for a section that is none, BAD_NUMBER
    ("Neispravan broj.") for rounds outside 2–20 (or none) or a rest
    outside 0–3600."""
    if section not in SECTIONS:
        raise ValueError(NO_SECTION)
    (least, most), (rest_least, rest_most) = CIRCUIT_LIMITS["rounds"], CIRCUIT_LIMITS["rest_seconds"]
    if type(rounds) is not int or not least <= rounds <= most:
        raise ValueError(BAD_NUMBER)
    if rest_seconds is not None and (type(rest_seconds) is not int or not rest_least <= rest_seconds <= rest_most):
        raise ValueError(BAD_NUMBER)
    with session_scope() as s:
        found = _day_locked(s, day_id)
        if found is None:
            return False
        p, day = found
        row = s.get(ProgramDayCircuit, (day_id, section))
        if row is None:
            s.add(ProgramDayCircuit(day_id=day_id, section=section, rounds=rounds, rest_seconds=rest_seconds))
        else:
            row.rounds, row.rest_seconds = rounds, rest_seconds
        p.updated_at = func.now()
        return True


def clear_circuit(day_id: int, section: str) -> bool:
    """Make a part of a day a normal one again (its items' sets and rests
    between sets, kept all along, apply again); nothing to do for a part
    that is no circuit. False for a day that is gone. ValueError NO_SECTION
    for a section that is none."""
    if section not in SECTIONS:
        raise ValueError(NO_SECTION)
    with session_scope() as s:
        found = _day_locked(s, day_id)
        if found is None:
            return False
        p, day = found
        s.execute(sa_delete(ProgramDayCircuit).where(ProgramDayCircuit.day_id == day_id,
                                                    ProgramDayCircuit.section == section))
        p.updated_at = func.now()
        return True


# ---------- a part of a day with a name of its own (26.11.2026) ----------
# The owner: "Lets have Glavni dio A, B and C but lets also allow Amir to
# rename them." models.ProgramDayPart: a row per renamed part of a day.

PART_TITLE_MAX = 60              # the column's length
PART_TITLE_TOO_LONG = f"Najviše {PART_TITLE_MAX} znakova."


def set_part_name(day_id: int, section: str, title: str) -> bool:
    """Give a part of a day (SECTIONS' key `section`) a name of its own,
    "Krug 1", which every page that names that part of that day prints
    (ProgramDay.part_label); cleaned to one line (clean_name), and an empty
    one deletes the row: the part reads its default again. Another day's
    parts are untouched. Under _day_locked, the programme's updated_at
    moved; the row written with ON CONFLICT on its key, so two renames at
    once leave one row (the later name). False for a day that is gone.
    ValueError with the sentence to show: NO_SECTION for a section that is
    none, PART_TITLE_TOO_LONG ("Najviše 60 znakova.") past 60 characters,
    nothing changed."""
    if section not in SECTIONS:
        raise ValueError(NO_SECTION)
    title = clean_name(title)
    if len(title) > PART_TITLE_MAX:
        raise ValueError(PART_TITLE_TOO_LONG)
    with session_scope() as s:
        found = _day_locked(s, day_id)
        if found is None:
            return False
        p, day = found
        if title:
            s.execute(pg_insert(ProgramDayPart).values(day_id=day_id, section=section, title=title)
                      .on_conflict_do_update(index_elements=["day_id", "section"], set_={"title": title}))
        else:
            s.execute(sa_delete(ProgramDayPart).where(ProgramDayPart.day_id == day_id,
                                                      ProgramDayPart.section == section))
        p.updated_at = func.now()
        return True


def delete_day_item(item_id: int) -> bool:
    """Take an exercise out of its day (it stays in the library). False for
    an item already gone."""
    with session_scope() as s:
        found = _item_locked(s, item_id)
        if found is None:
            return False
        p, _, it = found
        s.delete(it)
        p.updated_at = func.now()
        return True


def move_day_item(item_id: int, direction: str) -> bool:
    """Swap an item with its neighbour in the SAME section, by the day's
    display order: "gore" the one before it, "dolje" the one after. False:
    no such item, a direction that is neither, or none beyond it that way
    in its section (an item changes section through its form, not here)."""
    if direction not in ("gore", "dolje"):
        return False
    with session_scope() as s:
        found = _item_locked(s, item_id)
        if found is None:
            return False
        p, day, it = found
        rows = list(s.scalars(select(ProgramDayItem)
                              .where(ProgramDayItem.day_id == day.id, ProgramDayItem.section == it.section)
                              .order_by(ProgramDayItem.position)))
        i = next(k for k, r in enumerate(rows) if r.id == item_id)
        j = i - 1 if direction == "gore" else i + 1
        if not 0 <= j < len(rows):
            return False
        rows[i].position, rows[j].position = rows[j].position, rows[i].position
        p.updated_at = func.now()
        return True


# ---------- a client's passes through a day (30.10.2026, stage 3: the player) ----------
# A pass (models.WorkoutLog) is opened by "Kreni" on a day, filled exercise by
# exercise by the player's "Spremi" (that exercise's set log), and finished by
# the osvrt at the end. Every write takes the pass's row first (FOR UPDATE):
# `done` and `swaps` are read, changed and written whole, so two saves at once
# (two tabs) never lose one another's entry. A pass is the client's own: every
# function here matches it by its id AND its client. A pass with no activity
# for PASS_STALE_HOURS (31.10.2026, WorkoutLog.stale) takes no more sets or
# swaps (PASS_STALE): it is only finished or dropped.

# what a logged set's numbers may be, (least, most); else BAD_NUMBER. A weight
# goes in steps of half a kilo.
SET_LIMITS = {"reps": (0, 999), "kg": (0, 500), "seconds": (0, 3600)}
ROUND_LIMITS = (1, 99)           # a circuit's set's round (24.11.2026: save_circuit_round), (least, most)
EFFORT_LIMITS = (1, 10)          # an exercise's rating (25.11.2026, "Koliko je bilo teško?"), (least, most)
# a set log's rows at most, the player's and the karton's: 20 since
# 26.11.2026 (the owner: "Lets increase the 12 sets to 20 sets limit."),
# which a circuit of 20 rounds (CIRCUIT_LIMITS) fills, a set a round
MAX_SETS = 20
NO_SET = "Upiši bar jednu seriju."
NO_ROUND_EXERCISE = "Upiši bar jednu vježbu."    # a circuit's round with every exercise empty
TOO_MANY_SETS = f"Najviše {MAX_SETS} serija."
NOT_SIMILAR = "Ta vježba nije među sličnima."
BAD_OSVRT = "Neispravan osvrt."                  # the karton's sentence for the same three fields
PASS_FINISHED = "Trening je već završen."
PASS_STALE = "Trening je predugo otvoren — završi ga ili ga odbaci."


def _set_number(raw: str | None, field: str) -> int | float | None:
    """One number of the set log as posted: "" (or spaces) is none; else
    ASCII digits (a weight "2,5" or "2.5", in steps of 0.5) within
    SET_LIMITS, or ValueError BAD_NUMBER."""
    value = (raw or "").strip()
    if not value:
        return None
    least, most = SET_LIMITS[field]
    if field == "kg":
        if not re.fullmatch(r"[0-9]{1,3}(?:[.,][0-9]{1,2})?", value):
            raise ValueError(BAD_NUMBER)
        kg = Decimal(value.replace(",", "."))
        if (kg * 2) % 1 or not least <= kg <= most:
            raise ValueError(BAD_NUMBER)
        return float(kg)
    if not re.fullmatch(r"[0-9]{1,4}", value):
        raise ValueError(BAD_NUMBER)
    number = int(value)
    if not least <= number <= most:
        raise ValueError(BAD_NUMBER)
    return number


# A set log's three shapes (24.11.2026): the fields a set holds, as the
# player asks them of an exercise (set_fields, by its plan's item) and as a
# stored set holds them: reps and a weight, seconds alone (a timed one: a
# plank), or reps and seconds (5 reps of 30 s: no weight).
SET_SHAPES = (("reps", "kg"), ("seconds",), ("reps", "seconds"))


def set_fields(item: ProgramDayItem) -> tuple[str, ...]:
    """The fields of an item's set log, one of SET_SHAPES: reps and kg
    (SET · PON. · KG) for an item that asks reps or no number; seconds
    alone (SET · SEK.) for one that asks seconds; reps and seconds (SET ·
    PON. · SEK., no weight) for one that asks both (24.11.2026, the owner:
    "5 reps of 30 seconds of plank")."""
    if item.seconds is None:
        return ("reps", "kg")
    return ("reps", "seconds") if item.reps is not None else ("seconds",)


def read_sets(rows: list[dict[str, str]], fields: tuple[str, ...]) -> list[dict]:
    """A set log as the player posts it, row by row, each row its `fields`
    (set_fields: {"reps": "10", "kg": "2,5"}; a timed exercise's {"seconds":
    "30"}; one that asks both, {"reps": "5", "seconds": "30"}), as it is
    stored: [{"reps": 10, "kg": 2.5}, …], [{"seconds": 30}, …] or [{"reps":
    5, "seconds": 30}, …]. A row with every field empty is dropped; in a row
    that has a number, an empty field is 0 (a weight of 0 is none).
    ValueError with the sentence to show: a number that is none or out of
    its range ("Neispravan broj."), no set left ("Upiši bar jednu
    seriju."), more than MAX_SETS ("Najviše 20 serija."); fields that are
    none of SET_SHAPES BAD_NUMBER too."""
    fields = tuple(fields)
    if fields not in SET_SHAPES:
        raise ValueError(BAD_NUMBER)
    sets = []
    for row in rows:
        values = {f: _set_number(row.get(f), f) for f in fields}
        if all(v is None for v in values.values()):
            continue
        sets.append({f: float(values[f] or 0) if f == "kg" else (values[f] or 0) for f in fields})
    return _checked_sets(sets)


def read_effort(raw: str | None) -> int | None:
    """An exercise's rating as the player posts it (25.11.2026: "Koliko je
    bilo teško?", the radio `effort`): "" (or spaces) is none; else ASCII
    digits within EFFORT_LIMITS (1–10); else ValueError BAD_NUMBER."""
    value = (raw or "").strip()
    if not value:
        return None
    if not re.fullmatch(r"[0-9]{1,2}", value):
        raise ValueError(BAD_NUMBER)
    return _checked_effort(int(value))


def _checked_effort(effort) -> int | None:
    """A rating as written into a pass's entry: None, or an int within
    EFFORT_LIMITS (never a bool), else ValueError BAD_NUMBER."""
    if effort is None:
        return None
    if type(effort) is not int or not EFFORT_LIMITS[0] <= effort <= EFFORT_LIMITS[1]:
        raise ValueError(BAD_NUMBER)
    return effort


def _checked_sets(sets: list[dict]) -> list[dict]:
    """Sets as stored (read_sets'), checked again where they are written:
    each holds the fields of one of SET_SHAPES, each number within
    SET_LIMITS, whole (a weight in halves of a kilo). Any of them may carry
    its round (24.11.2026, a circuit's: save_circuit_round), an integer
    within ROUND_LIMITS, which is kept, after the fields."""
    if not sets:
        raise ValueError(NO_SET)
    if len(sets) > MAX_SETS:
        raise ValueError(TOO_MANY_SETS)
    clean = []
    for st in sets:
        if not isinstance(st, dict):
            raise ValueError(BAD_NUMBER)
        body = {k: v for k, v in st.items() if k != "round"}
        fields = next((shape for shape in SET_SHAPES if set(body) == set(shape)), None)
        if fields is None:
            raise ValueError(BAD_NUMBER)
        for f in fields:
            least, most = SET_LIMITS[f]
            v = st[f]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not least <= v <= most:
                raise ValueError(BAD_NUMBER)
            if f != "kg" and v != int(v) or f == "kg" and (v * 2) % 1:
                raise ValueError(BAD_NUMBER)
        out = {f: float(st[f]) if f == "kg" else int(st[f]) for f in fields}
        if "round" in st:
            if type(st["round"]) is not int or not ROUND_LIMITS[0] <= st["round"] <= ROUND_LIMITS[1]:
                raise ValueError(BAD_NUMBER)
            out["round"] = st["round"]
        clean.append(out)
    return clean


def _pass_row(s: Session, log_id: int, user_id: int) -> WorkoutLog | None:
    """A client's pass, its row locked."""
    return s.scalar(select(WorkoutLog).where(WorkoutLog.id == log_id, WorkoutLog.user_id == user_id)
                    .with_for_update())


def _json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False)


def start_pass(user_id: int, program: Program, day: ProgramDay) -> WorkoutLog:
    """The client's pass in progress through a day: the open one if there is
    one, else a new one, its snapshots taken now (the programme's title, the
    day's label). Two "Kreni" at once open one pass: the second insert meets
    the partial unique index (uq_workout_logs_open) and does nothing, and
    both read the one row."""
    with session_scope() as s:
        s.execute(pg_insert(WorkoutLog).values(
            user_id=user_id, program_id=program.id, day_id=day.id, program_title=program.title[:160],
            day_label=day.label[:200], done="{}", swaps="{}", note="",
        ).on_conflict_do_nothing(index_elements=["user_id", "day_id"], index_where=WorkoutLog.finished_at.is_(None)))
        return s.scalar(select(WorkoutLog).where(WorkoutLog.user_id == user_id, WorkoutLog.day_id == day.id,
                                                 WorkoutLog.finished_at.is_(None)))


def open_pass(user_id: int, day_id: int) -> WorkoutLog | None:
    """The client's pass in progress through a day, or None."""
    with session_scope() as s:
        return s.scalar(select(WorkoutLog).where(WorkoutLog.user_id == user_id, WorkoutLog.day_id == day_id,
                                                 WorkoutLog.finished_at.is_(None)))


def get_pass(log_id: int, user_id: int) -> WorkoutLog | None:
    """A pass of this client's, in progress or finished; None for another's."""
    with session_scope() as s:
        return s.scalar(select(WorkoutLog).where(WorkoutLog.id == log_id, WorkoutLog.user_id == user_id))


def save_sets(log_id: int, user_id: int, item: ProgramDayItem, sets: list[dict], exercise: Exercise,
              effort: int | None = None) -> bool:
    """Write an exercise's set log into a pass in progress: `item`'s entry
    (the exercise done, its name as it is now, the item's section, `sets`,
    stamped now, and since 25.11.2026 the client's rating of it, `effort`
    1–10, "effort": 7; none: no key), replacing the one it had (a re-save
    with no rating leaves none). `exercise` is the item's, or the
    similar one swapped in for this pass. False for no such pass of this
    client, or an item of another day. ValueError: the sets' sentences
    (read_sets), BAD_NUMBER for a rating that is none of 1–10,
    PASS_FINISHED for a pass already finished, PASS_STALE for one open too
    long (WorkoutLog.stale), NOT_SIMILAR for an exercise that is neither
    the item's nor its swap."""
    sets = _checked_sets(sets)
    effort = _checked_effort(effort)
    with session_scope() as s:
        log = _pass_row(s, log_id, user_id)
        if log is None or log.day_id != item.day_id:
            return False
        if log.finished_at is not None:
            raise ValueError(PASS_FINISHED)
        if log.stale():
            raise ValueError(PASS_STALE)
        if exercise.id != item.exercise_id and log.swap_items.get(item.id) != exercise.id:
            raise ValueError(NOT_SIMILAR)
        done = WorkoutLog._object(log.done)
        entry = {"exercise_id": exercise.id, "name": exercise.name, "section": item.section,
                 "sets": sets, "at": datetime.now(config.TZ).isoformat()}
        if effort is not None:
            entry["effort"] = effort
        done[str(item.id)] = entry
        log.done = _json(done)
        return True


def save_circuit_round(log_id: int, user_id: int, part_items, round: int, sets_by_item: dict,
                       effort: int | None = None) -> bool:
    """Write one round of a circuit part into a pass in progress, every
    exercise of it at once (25.11.2026, the owner's note to Amir: "on
    označi koje krugove koje je odradio": the player shows a circuit one
    round per screen and its one button saves the round; until then each
    exercise of each round was a screen of its own, db.save_round).
    `part_items` are the part's items, `sets_by_item` item id -> its one
    set of this round as read_sets reads it ({"reps": 10, "kg": 20.0}), or
    None for an exercise not done in this round. In one write, under the
    pass's row lock (as save_sets: two rounds saved at once keep both),
    each exercise done gets its set as round `round`'s ({"reps": 10, "kg":
    20.0, "round": 2}, its entry's sets sorted by round; one of that round
    saved before replaced, the other rounds kept; a set with no round,
    saved while the part was a normal one, is not of a round: it goes), the
    entry naming the exercise done (the similar one the pass swapped in, an
    exercise still in the library; else the plan's), its name now and the
    item's section, stamped now; an exercise not done loses the set of this
    round it had (the round saved again replaces itself), its entry going
    when no set is left. `effort` (1–10, "Koliko je bio težak ovaj
    krug?"), when given, is written on every exercise the round saved; with
    none, an entry keeps the rating it had (the last rated round's
    stands). False for no such pass of this client, or an item of another
    day. ValueError with the sentence to show: NO_ROUND_EXERCISE ("Upiši bar
    jednu vježbu.") when no exercise is done, a set's sentences
    (_checked_sets; a round outside ROUND_LIMITS BAD_NUMBER), BAD_NUMBER
    for a rating that is none of 1–10, PASS_FINISHED, PASS_STALE."""
    items = list(part_items)
    effort = _checked_effort(effort)
    checked: dict[int, dict] = {}
    for it in items:
        one = sets_by_item.get(it.id)
        if one is None:
            continue
        if not isinstance(one, dict):
            raise ValueError(BAD_NUMBER)
        [checked[it.id]] = _checked_sets([{**one, "round": round}])
    if not checked:
        raise ValueError(NO_ROUND_EXERCISE)
    with session_scope() as s:
        log = _pass_row(s, log_id, user_id)
        if log is None or not items or any(it.day_id != log.day_id for it in items):
            return False
        if log.finished_at is not None:
            raise ValueError(PASS_FINISHED)
        if log.stale():
            raise ValueError(PASS_STALE)
        done, swaps = WorkoutLog._object(log.done), log.swap_items
        wanted = {it.exercise_id for it in items} | {swaps[it.id] for it in items if it.id in swaps}
        names = dict(s.execute(select(Exercise.id, Exercise.name).where(Exercise.id.in_(wanted))).all())
        at = datetime.now(config.TZ).isoformat()
        for it in items:
            old = done.get(str(it.id))
            old_sets = old.get("sets") if isinstance(old, dict) and isinstance(old.get("sets"), list) else []
            st = checked.get(it.id)
            if st is None:                               # not done in this round: its set of this round goes
                left = [x for x in old_sets if not (isinstance(x, dict) and x.get("round") == round)]
                if len(left) == len(old_sets):
                    continue
                if left:
                    old["sets"] = left
                else:
                    done.pop(str(it.id))
                continue
            kept = [x for x in old_sets if isinstance(x, dict) and type(x.get("round")) is int and x["round"] != round]
            ex_id = swaps.get(it.id) if swaps.get(it.id) in names else it.exercise_id
            entry = {"exercise_id": ex_id, "name": names.get(ex_id, it.exercise.name), "section": it.section,
                     "sets": sorted(kept + [st], key=lambda x: x["round"]), "at": at}
            rating = effort if effort is not None else effort_of(old)
            if rating is not None:
                entry["effort"] = rating
            done[str(it.id)] = entry
        log.done = _json(done)
        return True


def swap_exercise(log_id: int, user_id: int, item: ProgramDayItem, exercise_id: int | None) -> bool:
    """Swap the similar exercise `exercise_id` in for `item` in this pass
    (None: the plan's back). Only one the item's exercise may be swapped
    for (Exercise.alternatives: its own rows; since 4.11.2026 a swap has a
    direction, so never one that may merely be swapped for it), else
    ValueError NOT_SIMILAR ("Ta vježba nije među sličnima.");
    PASS_FINISHED for a pass finished, PASS_STALE for one open too long
    (WorkoutLog.stale). What the pass saved of the item stays as it was
    saved. False for no such pass of this client, or an item of another
    day."""
    with session_scope() as s:
        if exercise_id is not None:
            planned = s.scalar(select(Exercise).where(Exercise.id == item.exercise_id)
                               .options(selectinload(Exercise.alternatives_to)))
            if planned is None or exercise_id not in {a.id for a in planned.alternatives}:
                raise ValueError(NOT_SIMILAR)
        log = _pass_row(s, log_id, user_id)
        if log is None or log.day_id != item.day_id:
            return False
        if log.finished_at is not None:
            raise ValueError(PASS_FINISHED)
        if log.stale():
            raise ValueError(PASS_STALE)
        swaps = WorkoutLog._object(log.swaps)
        if exercise_id is None:
            swaps.pop(str(item.id), None)
        else:
            swaps[str(item.id)] = exercise_id
        log.swaps = _json(swaps)
        return True


def finish_pass(log_id: int, user_id: int, effort: int | None, feeling: str | None, note: str) -> bool:
    """Finish a pass with its osvrt: napor 1–10, osjećaj (a FEELING_LABELS
    key, or none), a comment (stripped). The finish is the server's clock,
    and so is the pass's length (WorkoutLog.active_seconds: finished −
    started, whole seconds; a stale pass's runs to its last save, not to
    this osvrt hours later). False for no such pass of this client.
    ValueError: BAD_OSVRT ("Neispravan osvrt.", the karton's) for an effort
    outside 1–10 or a feeling that is none of the labels, PASS_FINISHED for
    a pass finished already."""
    if effort is None or not 1 <= effort <= 10 or (feeling and feeling not in FEELING_LABELS):
        raise ValueError(BAD_OSVRT)
    with session_scope() as s:
        log = _pass_row(s, log_id, user_id)
        if log is None:
            return False
        if log.finished_at is not None:
            raise ValueError(PASS_FINISHED)
        now = datetime.now(config.TZ)
        log.elapsed_seconds = log.active_seconds(now)      # before finished_at: a finished pass is never stale
        log.finished_at = now
        log.effort, log.feeling, log.note = effort, feeling or None, (note or "").strip()
        return True


def drop_pass(log_id: int, user_id: int) -> bool:
    """Delete a pass in progress ("Odbaci"), what it saved with it. A
    finished pass is never deleted here: False, as for none."""
    with session_scope() as s:
        log = _pass_row(s, log_id, user_id)
        if log is None or log.finished_at is not None:
            return False
        s.delete(log)
        return True


def passes(user_id: int, day_id: int | None = None, limit: int | None = None) -> list[WorkoutLog]:
    """A client's finished passes, newest first: a day's, or every day's
    when none is named; at most `limit`."""
    q = select(WorkoutLog).where(WorkoutLog.user_id == user_id, WorkoutLog.finished_at.is_not(None))
    if day_id is not None:
        q = q.where(WorkoutLog.day_id == day_id)
    q = q.order_by(WorkoutLog.started_at.desc(), WorkoutLog.id.desc())
    if limit is not None:
        q = q.limit(limit)
    with session_scope() as s:
        return list(s.scalars(q))


def _newest_entries(user_id: int, exercise_ids, skip=()) -> dict[int, tuple[dict, datetime]]:
    """The client's newest saved entry of each of these exercises, in any
    pass of his, finished or in progress, any day of any programme (by when
    it was saved, its "at"; on a tie the later pass's), with its pass's
    start: exercise id -> (entry, started_at). `skip` names entries not to
    read, (pass id, item id) pairs: the screen's own (25.11.2026, next_load:
    this pass's entry of the step on screen is not "last time"). An
    exercise he never logged is not in it."""
    wanted, skip = set(exercise_ids), set(skip)
    if not wanted:
        return {}
    with session_scope() as s:
        rows = s.execute(select(WorkoutLog.id, WorkoutLog.started_at, WorkoutLog.done)
                         .where(WorkoutLog.user_id == user_id)
                         .order_by(WorkoutLog.started_at, WorkoutLog.id)).all()
    newest: dict[int, tuple[datetime, dict, datetime]] = {}
    for log_id, started, raw in rows:    # oldest pass first: on a tie the later pass's entry wins
        for key, entry in WorkoutLog._object(raw).items():
            if not isinstance(entry, dict) or entry.get("exercise_id") not in wanted:
                continue
            if key.isascii() and key.isdigit() and (log_id, int(key)) in skip:
                continue
            try:
                at = datetime.fromisoformat(str(entry.get("at")))
            except ValueError:
                continue
            if at.tzinfo is None:
                at = at.replace(tzinfo=config.TZ)
            ex = entry["exercise_id"]
            if ex not in newest or at >= newest[ex][0]:
                newest[ex] = (at, entry, started)
    return {ex: (entry, started) for ex, (_, entry, started) in newest.items()}


# ---------- the load next time (25.11.2026) ----------
# The owner (his note to Amir: "Ako je odradio sklek na prvom treningu i
# teška mu je, neka ta ista vježba idući put bude ista ili mrvicu lakša
# ovisno kaj je recenzirao"): "if someone gave a feedback on a particular
# exercise of 7 or harder then the next appearance of that particular
# exercise does not increase its difficulty but stays the same or if its 9
# or 10 out of 10 difficulty, then it gets slightly reduced by a certain
# percentage." Fable's numbers, put to the owner, settings so they change
# without a build (config.PROGRESS_*): rated 6 or lower, a little more next
# time; 7 or 8, the same; 9 or 10, a little less.

# the bands of a rating: 1–6 a little more, 7–8 the same, 9–10 a little less
LOAD_WORDS = {"up": "malo više", "same": "ostaje isto", "down": "malo lakše"}
# a circuit round's word after an exercise's planned dose
LOAD_SHORT = {"up": "malo više", "same": "isto", "down": "malo lakše"}


def _band(effort: int | None) -> str | None:
    if effort is None:
        return None
    return "up" if effort <= 6 else "same" if effort <= 8 else "down"


def next_set(st: dict, band: str | None) -> dict:
    """One set as the next time fills it (next_load), by the band of the
    rating it was given: none or "same", as he did it; "up" (rated 6 or
    lower) a weighted set's kg × (1 + PROGRESS_UP_PERCENT %), to the nearest
    0.5 and at least 0.5 more (500 at most), a set with no weight its reps
    + PROGRESS_REPS_STEP (999 at most), a timed set (it holds seconds, with
    its reps or without) the smallest multiple of 5 at or past its seconds
    + PROGRESS_SECONDS_STEP (3600 at most: 30 → 35, 27 → 35); "down" (9 or
    10) the kg × (1 − PROGRESS_DOWN_PERCENT %), to the nearest 0.5 and at
    least 0.5 less (never below 0.5), the reps × (1 − down %) rounded down
    and at least one less (never below 1), the seconds × (1 − down %)
    rounded down to a multiple of 5 and at least 5 less (never below 5: 30
    → 25, 45 → 40, 10 → 5); never more than it was (5 → 5, 3 → 3). Seconds
    move in steps of 5 since 26.11.2026 (the owner: "make sure this is
    rounded to a logical number"; 30 s rated 9 gave 27 s until then). The
    set's other fields (its round) are kept."""
    out = dict(st)
    if band not in ("up", "down"):
        return out
    up = band == "up"
    if "seconds" in st:
        value = st.get("seconds") or 0
        if up:
            out["seconds"] = max(value, min(-(-(value + config.PROGRESS_SECONDS_STEP) // 5) * 5, 3600))
        else:
            x = math.floor(min(Fraction(value * (100 - config.PROGRESS_DOWN_PERCENT), 100), Fraction(value - 5)) / 5) * 5
            out["seconds"] = min(max(x, 5), value)
        return out
    if (st.get("kg") or 0) > 0:
        kg = Fraction(st["kg"])
        if up:
            x = max(Fraction(_to_half(kg * (100 + config.PROGRESS_UP_PERCENT) / 100)), kg + Fraction(1, 2))
            out["kg"] = float(min(x, Fraction(SET_LIMITS["kg"][1])))
        else:
            x = min(Fraction(_to_half(kg * (100 - config.PROGRESS_DOWN_PERCENT) / 100)), kg - Fraction(1, 2))
            out["kg"] = float(min(max(x, Fraction(1, 2)), kg))
        return out
    else:
        field, value, step, least, most = "reps", st.get("reps") or 0, config.PROGRESS_REPS_STEP, 1, 999
    if up:
        out[field] = max(value, min(value + step, most))
    else:
        x = min(math.floor(Fraction(value * (100 - config.PROGRESS_DOWN_PERCENT), 100)), value - 1)
        out[field] = min(max(x, least), value)
    return out


@dataclass(frozen=True)
class NextLoad:
    """An exercise's load the next time (next_load): from the client's
    newest saved entry of it, `on` the day of its pass (Zagreb), `effort`
    its rating (1–10, None for none), `sets` as he did them, `next` each
    set as the next time fills it (next_set, by the rating's band: as he
    did them for none or 7–8), and `kind`, what the exercise was for him:
    "seconds" (a set holds seconds: a timed one), "kg" (a set holds a
    weight) or "reps" (kg 0 in every set: no weight)."""
    on: date
    effort: int | None
    sets: tuple[dict, ...]
    next: tuple[dict, ...]
    kind: str

    @property
    def band(self) -> str | None:
        """"up" (rated 1–6), "same" (7–8), "down" (9–10); None with no rating."""
        return _band(self.effort)

    @property
    def rated(self) -> bool:
        return self.effort is not None

    @property
    def word(self) -> str:
        """"malo više", "ostaje isto", "malo lakše" ("" with no rating): the
        card's line."""
        return LOAD_WORDS.get(self.band, "")

    @property
    def short(self) -> str:
        """"malo više", "isto", "malo lakše" ("" with no rating): a circuit
        round's word after an exercise's planned dose."""
        return LOAD_SHORT.get(self.band, "")

    @property
    def _first(self) -> int:
        """The set the card's line names, by its place: a weighted
        exercise's first set with a weight, else the first (the first row
        of the set log is filled from it)."""
        if self.kind == "kg":
            return next((n for n, x in enumerate(self.sets) if (x.get("kg") or 0) > 0), 0)
        return 0

    def _words(self, st: dict, value: bool = False) -> str:
        if self.kind == "kg":
            return f"{kg_text(st.get('kg'))} kg" if value else set_text(st)
        if self.kind == "seconds":
            return f"{st.get('seconds') or 0} s" if value else set_text(st)
        reps = st.get("reps") or 0
        return f"{reps} {plural(reps, 'ponavljanje', 'ponavljanja', 'ponavljanja')}"

    @property
    def done_text(self) -> str:
        """That set as he did it, in the line's words: "10 × 20 kg", "12
        ponavljanja" (no weight), "40 s", "5 × 30 s"."""
        return self._words(self.sets[self._first])

    @property
    def next_text(self) -> str:
        """What that set becomes the next time: "21 kg", "13 ponavljanja",
        "45 s"."""
        return self._words(self.next[self._first], value=True)


def next_loads(user_id: int, exercise_ids, skip=()) -> dict[int, NextLoad]:
    """next_load for several exercises at once, in one query (a circuit
    round's screen): exercise id -> its NextLoad, an exercise he never
    logged not in it."""
    out = {}
    for ex, (entry, started) in _newest_entries(user_id, exercise_ids, skip).items():
        sets = tuple(x for x in entry.get("sets", []) if isinstance(x, dict))
        if not sets:
            continue
        kind = ("seconds" if any("seconds" in x for x in sets)
                else "kg" if any((x.get("kg") or 0) > 0 for x in sets) else "reps")
        effort = effort_of(entry)
        out[ex] = NextLoad(started.astimezone(config.TZ).date(), effort, sets,
                           tuple(next_set(x, _band(effort)) for x in sets), kind)
    return out


def next_load(user_id: int, exercise_id: int, skip=()) -> NextLoad | None:
    """An exercise's load the next time (25.11.2026), read where the player
    read its last sets until then: from the client's newest saved entry of
    it (_newest_entries: any pass, any day; `skip`, (pass id, item id)
    pairs, the screen's own entries left out), set by set, by that entry's
    rating: none or 7–8, as he did
    it; 6 or lower, a little more; 9 or 10, a little less (next_set). None
    when he never logged it (the plan's numbers then)."""
    return next_loads(user_id, [exercise_id], skip).get(exercise_id)


def day_states(user_id: int, day_ids) -> dict[int, dict]:
    """A client's state on each of these days, in one query: day id ->
    {"open": his pass in progress or None, "count": his finished passes,
    "last": the newest one's day (Zagreb) or None}. A day he never started
    is not in it."""
    day_ids = list(day_ids)
    if not day_ids:
        return {}
    finished = WorkoutLog.finished_at.is_not(None)
    agg = (select(WorkoutLog.day_id.label("day_id"),
                  func.count().filter(finished).label("n"),
                  func.max(WorkoutLog.started_at).filter(finished).label("last"))
           .where(WorkoutLog.user_id == user_id, WorkoutLog.day_id.in_(day_ids))
           .group_by(WorkoutLog.day_id).subquery())
    opened = aliased(WorkoutLog)
    with session_scope() as s:
        rows = s.execute(select(agg.c.day_id, agg.c.n, agg.c.last, opened)
                         .outerjoin(opened, and_(opened.user_id == user_id, opened.day_id == agg.c.day_id,
                                                 opened.finished_at.is_(None)))).all()
    return {day_id: {"open": log, "count": n, "last": last.astimezone(config.TZ).date() if last else None}
            for day_id, n, last, log in rows}


def day_state(user_id: int, day_id: int) -> dict:
    """A client's state on a day (day_states' dict): {"open": None, "count":
    0, "last": None} for a day he never started."""
    return day_states(user_id, [day_id]).get(day_id, {"open": None, "count": 0, "last": None})


def day_item_ids(day_ids) -> dict[int, set[int]]:
    """The items (their ids) each of these days holds now: the karton counts
    a pass's exercises against them, its day's size and the entries still
    in it (WorkoutLog.done_in). A slot (26.11.2026) is no exercise: not in
    it. A day that is gone, or holds none, is not in it."""
    day_ids = list(day_ids)
    if not day_ids:
        return {}
    out: dict[int, set[int]] = {}
    with session_scope() as s:
        for day_id, item_id in s.execute(select(ProgramDayItem.day_id, ProgramDayItem.id)
                                         .where(ProgramDayItem.day_id.in_(day_ids),
                                                ProgramDayItem.exercise_id.is_not(None))):
            out.setdefault(day_id, set()).add(item_id)
    return out


def exercises_by_id(ids) -> dict[int, Exercise]:
    """These exercises of the library, each with the exercises a client may
    swap it for loaded (Exercise.alternatives: the player's swap list)."""
    ids = list(ids)
    if not ids:
        return {}
    with session_scope() as s:
        return {e.id: e for e in s.scalars(select(Exercise).where(Exercise.id.in_(ids))
                                           .options(selectinload(Exercise.alternatives_to)))}


# ---------- the gym training (26.11.2026, build 3; its blocks since 27.11.2026) ----------
# roadmap/2026-11-26-gym-training-plan.md, build 3; the owner: "I would remove
# the 'dodaj trening' and automatically add the training with its title
# already after a user booked it and he can already edit it 4 hours before
# the training up until the next day. Amir can also edit it later." … "and me
# of course, the owner." … "Everyone does his own type of training. Amir wont
# prepare gym trainings ahead of time, but live." Since 27.11.2026 (build 1 of
# roadmap/2026-11-27-dvoranski-treninzi-plan.md) a training is a row of blocks
# (models.GymTrainingBlock): a Stanica (one exercise, its sets ticked, each
# tick saving) or a Kružni set (its rows, saved a Krug at a time), started
# from a template (models.GymTemplate) or built block by block, the osvrt at
# the end. A training is its member's alone: every function here matches it
# by its id AND its member. Every write takes the training's row FOR UPDATE
# first (its blocks and items are read and written under it, so two saves at
# once keep both) and asks gym_can_write: a termin's training is its member's
# from its booking's cancel deadline (cancel_deadline, CANCEL_CUTOFF_HOURS
# before the termin; a knob of its own from 26.11.2026 until 27.11.2026)
# until the end of the day after it, a training outside a termin
# always; staff acting as the member (`staff`: app._actor) at any time. A
# refused write changes nothing. No load next time and no "Prošli put":
# next_load reads the online passes alone.

NO_BOOKING = "Nemaš rezervaciju za ovaj termin."
TERMIN_CANCELED = "Termin je otkazan."
GYM_SHUT = "Upis ovog treninga je zatvoren."                                     # a member, after the window
GYM_CLOSED = "Upis ovog treninga je zatvoren — trener ga i dalje može urediti."  # a write refused
# a save whose page was drawn for another block or other rows (the player's words, app.DAY_CHANGED)
GYM_CHANGED = "Trening se u međuvremenu promijenio — provjeri vježbu i spremi ponovno."
NO_TEMPLATE = "Odaberi predložak s popisa."
GYM_STARTED = "Trening je već započet — predložak se više ne može zamijeniti."
STATION_TICKED = "Stanica već ima upisane serije — ukloni je pa dodaj novu."
# a save that would change the shape of the sets a Stanica (or a Kružni
# set's row) holds (set_fields: reps and kg, seconds, reps and seconds)
STATION_SHAPE = ("Stanica već ima upisane serije — ponavljanja i vrijeme više se ne mogu zamijeniti; "
                 "ukloni je pa dodaj novu.")
ROW_SHAPE = ("Vježba već ima upisane krugove — ponavljanja i vrijeme više se ne mogu zamijeniti; "
             "ukloni je pa dodaj novu.")
LAST_ROUND_SAVED = "Zadnji krug je već upisan — ne može se ukloniti."
GYM_MAX_BLOCKS = 40                    # a training's blocks at most
TOO_MANY_BLOCKS = f"Najviše {GYM_MAX_BLOCKS} stanica i kružnih setova."
GYM_MAX_ROWS = 12                      # a Kružni set's rows at most ("+ vježba")
TOO_MANY_ROWS = f"Najviše {GYM_MAX_ROWS} vježbi u kružnom setu."
GYM_ROUNDS = (1, 20)                   # a Kružni set's Krug, (least, most)
GYM_FIRST_ROUNDS = 4                   # a new Kružni set's Krug (the owner: "4 of 'Krug' at default")
GYM_FIRST_ROWS = 4                     # and its rows (Amir's sketch: VJEŽBA 1–4)
COMMENT_TOO_LONG = f"Komentar može imati najviše {ITEM_NOTE_MAX} znakova."


def gym_opens_text() -> str:
    """Rule 2's sentence for a member before the window, the hours from
    config (the cancel cutoff's, gym_window): "Trening se otvara 4 h prije
    termina."."""
    return f"Trening se otvara {config.CANCEL_CUTOFF_HOURS} h prije termina."


def gym_window(starts_at: datetime) -> tuple[datetime, datetime]:
    """When a termin's training is its member's to write: (from its
    booking's cancel deadline, cancel_deadline: CANCEL_CUTOFF_HOURS before
    its start, the moment the booking can no longer be cancelled; until the
    midnight two days after its Zagreb date: the end of the day after the
    termin), [from, until)."""
    day = starts_at.astimezone(config.TZ).date()
    return (cancel_deadline(starts_at),
            datetime.combine(day + timedelta(days=2), datetime.min.time(), tzinfo=config.TZ))


def gym_window_open(starts_at: datetime, now: datetime | None = None) -> bool:
    """Whether a termin's training is its member's to write now (gym_window)."""
    opens, closes = gym_window(starts_at)
    return opens <= (now or datetime.now(config.TZ)) < closes


def gym_can_write(training: GymTraining, now: datetime | None = None, staff: bool = False) -> bool:
    """May this training be written now (rule 1, asked by every write)? A
    training outside a termin (or let go of its termin: no session) is its
    member's always; a termin's inside its window (gym_window_open, its start
    as snapshotted); staff acting as the member (`staff`) at any time, before
    the window and after it."""
    if staff or training.session_id is None:
        return True
    return training.starts_at is not None and gym_window_open(training.starts_at, now)


def gym_training_for(user_id: int, session_id: int, staff: bool = False) -> int:
    """The id of a member's training of a termin, made the first time it is
    opened (rule 2, the codebase's lazy idiom): it needs his booking of that
    termin (BookingError NO_BOOKING, "Nemaš rezervaciju za ovaj termin."),
    the termin not canceled (TERMIN_CANCELED, "Termin je otkazan."), and for
    a member to make it, the window open (before it gym_opens_text(), "Trening
    se otvara 4 h prije termina."; after it GYM_SHUT, "Upis ovog treninga je
    zatvoren."); one already made is his to open whatever the hour (the page
    says what may be written). INSERT … ON CONFLICT DO NOTHING on the partial
    unique index (uq_gym_trainings_user_session), so two opens at once make
    one row; its title and start the termin's now, held_on its Zagreb date.
    It holds no block: its page offers the templates."""
    now = datetime.now(config.TZ)
    with session_scope() as s:
        sess = s.get(TrainingSession, session_id)
        booked = s.scalar(select(func.count()).select_from(Booking).where(
            Booking.session_id == session_id, Booking.user_id == user_id))
        if sess is None or not booked:
            raise BookingError(NO_BOOKING)
        if sess.canceled:
            raise BookingError(TERMIN_CANCELED)
        have = s.scalar(select(GymTraining.id).where(GymTraining.user_id == user_id,
                                                     GymTraining.session_id == session_id))
        if have is not None:
            return have
        if not staff:
            opens, closes = gym_window(sess.starts_at)
            if now < opens:
                raise BookingError(gym_opens_text())
            if now >= closes:
                raise BookingError(GYM_SHUT)
        s.execute(pg_insert(GymTraining).values(
            user_id=user_id, session_id=session_id, title=sess.title[:160], starts_at=sess.starts_at,
            held_on=sess.starts_at.astimezone(config.TZ).date(), note="",
        ).on_conflict_do_nothing(index_elements=["user_id", "session_id"],
                                 index_where=GymTraining.session_id.is_not(None)))
        return s.scalar(select(GymTraining.id).where(GymTraining.user_id == user_id,
                                                     GymTraining.session_id == session_id))


NO_GYM_PLAN = "Odaberi članarinu."


def gym_after_due(due: date) -> str:
    """A training staff add (or move) after the plan's dospijeće, booking's
    rule said about the member: "Uplata člana najkasnije do 8.5. — za
    kasniji dan članarinu treba produljiti." (until 15.12.2026 "Članarina
    člana vrijedi do 8.5.": "vrijedi do" is said of Kraj alone since)."""
    return f"Uplata člana najkasnije do {due:%-d.%-m.} — za kasniji dan članarinu treba produljiti."


def gym_paket_full(quota: int, start: date, end: date) -> str:
    """A training staff add (or move) into a tiered plan's full cycle, the
    cycle in book()'s own words: "Član je iskoristio svih 8 treninga u
    ciklusu 1.5.–31.5."."""
    return f"Član je iskoristio svih {quota} treninga u ciklusu {start:%-d.%-m.}–{(end - timedelta(days=1)):%-d.%-m.}."


# a training staff add against a plan held by termini: none left
GYM_SLOTS_SPENT = "Član nema više kupljenih termina za ovaj plan."


def gym_slots_after(until: date) -> str:
    """… or the ones left end before that day: "Termini člana vrijede do
    8.1. — za kasniji dan ih treba produljiti."."""
    return f"Termini člana vrijede do {until:%-d.%-m.} — za kasniji dan ih treba produljiti."


def _gym_start(day: date, at: dtime | None) -> datetime | None:
    """A training outside a termin's start: that day at that time of day in
    Zagreb, None with no time."""
    return None if at is None else datetime.combine(day, at, tzinfo=config.TZ)


def _gym_plan_room(s: Session, m: Membership, day: date, skip: GymTraining | None = None) -> None:
    """May a training on `day` count against `m` (its row held FOR UPDATE:
    _membership(lock=True))? Booking's two limits: not after its dospijeće
    (gym_after_due), and for a tiered plan a place left in the cycle that
    holds the day (gym_paket_full; _cycle_used's count, `skip` the training
    being moved, whose own place in that cycle is not a second one); for a
    plan held by termini one for that day (30.11.2026: no dospijeće, no
    cycle; a training being moved gives its own back first). Else
    BookingError, nothing written."""
    if m.per_slot:
        kept = skip.id if skip is not None and skip.plan == m.plan and skip.session_id is None else None
        made_at = skip.created_at if kept is not None else datetime.now(config.TZ)
        if not m.takes([_training_use(m, day, made_at)], without=kept):
            ends = [p.until for p, _ in m.open_packs(config.today())]
            raise BookingError(gym_slots_after(max(ends)) if ends and day > max(ends) else GYM_SLOTS_SPENT)
        return
    if day > m.dospijece:
        raise BookingError(gym_after_due(m.dospijece))
    quota = m.quota_on(day)
    if quota:
        start, end = m.cycle_bounds(day)
        used = _cycle_used(s, m.user_id, m.plan, start, end)
        if skip is not None and skip.plan == m.plan and skip.session_id is None and start <= skip.held_on < end:
            used -= 1
        if used >= quota:
            raise BookingError(gym_paket_full(quota, start, end))


def add_gym_outside(user_id: int, day: date, at: dtime | None = None, plan: str | None = None) -> int:
    """A training outside a termin on `day` (POST /dvoranski/trening since
    27.11.2026, the tab's form; POST /karton/trening until then; its date
    read by read_day): no session, no title, no block; with a time of day
    (`at`, read_time: since 28.11.2026 staff acting as the member plan it)
    its start that day at that time in Zagreb, else none. Every way of
    making one goes through here.

    `plan` (28.11.2026; the owner: "It should be counted. This is also only
    for people with a gym membership."): None for one that counts nothing
    (the member's own, staff's own); given, staff made it for the member and
    it counts against that gym plan of his as a booked termin does
    (_cycle_used): his membership row taken FOR UPDATE first (the paket's
    lock, as _refusal's: an add and a booking at once never both take its
    last place, two adds neither), then refused with nothing made when it
    is not one of his running plans that book termini (NO_GYM_PLAN,
    "Odaberi članarinu.", an empty one too), the day is after its dospijeće
    or its cycle is full (_gym_plan_room). Its id. His own row is taken
    before his membership's (_member_held, 7.12.2026: an account deleted at
    that moment)."""
    with session_scope() as s:
        if plan is not None:
            _member_held(s, user_id)
            m = _membership(s, user_id, plan, lock=True) if plan in SESSION_KINDS else None
            if m is None or not m.is_active(config.today()):
                raise BookingError(NO_GYM_PLAN)
            _gym_plan_room(s, m, day)
        t = GymTraining(user_id=user_id, session_id=None, title="", starts_at=_gym_start(day, at), held_on=day,
                        plan=plan, note="")
        s.add(t)
        s.flush()
        return t.id


def _gym_query():
    """A gym training with its blocks, each block's items and each item's
    exercise (a joined load), usable once the session is closed."""
    return select(GymTraining).options(selectinload(GymTraining.blocks).selectinload(GymTrainingBlock.items))


def gym_training(training_id: int, user_id: int) -> GymTraining | None:
    """A member's training (its blocks, their items and exercises loaded);
    None for another's or none."""
    with session_scope() as s:
        return s.scalar(_gym_query().where(GymTraining.id == training_id, GymTraining.user_id == user_id))


def gym_trainings(user_id: int) -> list[GymTraining]:
    """Every training of a member's, newest first (its date, then the
    newest made): the karton's diary, the tab's "Zadnji treninzi"."""
    with session_scope() as s:
        return list(s.scalars(_gym_query().where(GymTraining.user_id == user_id)
                              .order_by(GymTraining.held_on.desc(), GymTraining.id.desc())))


def gym_open_termini(user_id: int, now: datetime | None = None) -> list[TrainingSession]:
    """A member's booked termini whose training is his to write now (the
    tab's "Otvoreni treninzi", 27.11.2026, build 2 of
    roadmap/2026-11-27-dvoranski-treninzi-plan.md): gym_window_open, the
    termin not canceled, the soonest first. A window runs from the cancel
    deadline, CANCEL_CUTOFF_HOURS before a termin, to the end of the day
    after it, so the termini from three days back to CANCEL_CUTOFF_HOURS
    ahead are read and the window says which of them are open."""
    now = now or datetime.now(config.TZ)
    with session_scope() as s:
        rows = list(s.scalars(
            select(TrainingSession).join(Booking, Booking.session_id == TrainingSession.id)
            .where(Booking.user_id == user_id, TrainingSession.canceled.is_(False),
                   TrainingSession.starts_at <= now + timedelta(hours=config.CANCEL_CUTOFF_HOURS),
                   TrainingSession.starts_at >= now - timedelta(days=3))
            .order_by(TrainingSession.starts_at, TrainingSession.id)))
    return [x for x in rows if gym_window_open(x.starts_at, now)]


def gym_later_termini(user_id: int, now: datetime | None = None) -> list[TrainingSession]:
    """A member's booked termini whose training is not his to write yet
    (its window opens later: gym_window, the cancel deadline), however far
    ahead, the termin not canceled, the soonest first, each one staff's to
    prepare (rule 1: staff write at any time; the owner, 27.11.2026: "He can
    see all booked slots by the users, no matter how far ahead they are").
    Staff acting as him saw them after the open ones on the tab until
    7.12.2026; since then they are rows of his karton's diary for them
    alone (app._diary_rows; the owner: "The admin can open the training only
    through the karton calendar and change it there.")."""
    now = now or datetime.now(config.TZ)
    with session_scope() as s:
        rows = list(s.scalars(
            select(TrainingSession).join(Booking, Booking.session_id == TrainingSession.id)
            .where(Booking.user_id == user_id, TrainingSession.canceled.is_(False), TrainingSession.starts_at > now)
            .order_by(TrainingSession.starts_at, TrainingSession.id)))
    return [x for x in rows if now < gym_window(x.starts_at)[0]]


# ---------- the termin's window and its lock (17.12.2026) ----------
#
# The owner: "a window which opens when he clicks on a particular training
# slot … the goal is for him to setup a tablet in the middle of the gym and
# then people can use the tablet instead of their phones to track their
# trainings" (app.py's section of the same name; docs/staff.md). What the
# window and the guard in front of every route read here.

def set_tablet_pin(user_id: int, pin_hash: str) -> bool:
    """A staff account's tablet PIN (users.tablet_pin), hashed by the
    caller as a password is (auth.hash_password); False for no such
    account. Its row alone."""
    with session_scope() as s:
        u = s.get(User, user_id)
        if u is None:
            return False
        u.tablet_pin = pin_hash
        return True


def window_view(member_id: int, session_id: int) -> dict | None:
    """What the guard asks of a view in a termin's window (app._acting_guard),
    in one statement: the termin's start and whether it is removed, whether
    the member holds a booking of it, and his training of it (its id, None
    while it is not made); None for no such termin. The view's training is
    his training of THAT termin; in the lock the termin is also today's,
    not removed, and booked by him."""
    booked = select(Booking.id).where(Booking.session_id == session_id, Booking.user_id == member_id).exists()
    training = (select(GymTraining.id).where(GymTraining.session_id == session_id, GymTraining.user_id == member_id)
                .scalar_subquery())
    with session_scope() as s:
        row = s.execute(select(TrainingSession.starts_at, TrainingSession.canceled, booked, training)
                        .where(TrainingSession.id == session_id)).first()
    if row is None:
        return None
    starts_at, canceled, held, tid = row
    return {"starts_at": starts_at, "canceled": canceled, "booked": bool(held), "training": tid}


def termin_trainings(session_id: int) -> dict[int, dict]:
    """A termin's trainings by their member, read in one batch with their
    blocks and items: {member id: {"id", "done" (its blocks done), "blocks"
    (all of them), "ticked" (a set saved in it)}}. The window's names strip
    says from them how each stands: nothing started, "2/6", "✓"."""
    with session_scope() as s:
        rows = list(s.scalars(_gym_query().where(GymTraining.session_id == session_id)))
    return {t.user_id: {"id": t.id, "done": sum(1 for b in t.blocks if b.done), "blocks": len(t.blocks),
                        "ticked": t.ticked} for t in rows}


def _gym_locked(s: Session, training_id: int, user_id: int, staff: bool) -> GymTraining | None:
    """A member's training, its row locked FOR UPDATE (every write's first
    step); None for another's or none. BookingError GYM_CLOSED when it may
    not be written now (gym_can_write)."""
    t = s.scalar(select(GymTraining).where(GymTraining.id == training_id, GymTraining.user_id == user_id)
                 .with_for_update())
    if t is None:
        return None
    if not gym_can_write(t, datetime.now(config.TZ), staff):
        raise BookingError(GYM_CLOSED)
    return t


def _gym_block_locked(s: Session, block_id: int, user_id: int, staff: bool,
                      training_id: int | None = None) -> tuple[GymTraining, GymTrainingBlock] | None:
    """(the training, the block with its items read fresh) under the
    training's lock; None for a block that is no member's, not of
    `training_id` when it is named, or gone while the lock was awaited."""
    tid = s.scalar(select(GymTrainingBlock.training_id).where(GymTrainingBlock.id == block_id))
    if tid is None or (training_id is not None and tid != training_id):
        return None
    t = _gym_locked(s, tid, user_id, staff)
    if t is None:
        return None
    b = s.scalar(select(GymTrainingBlock).where(GymTrainingBlock.id == block_id, GymTrainingBlock.training_id == tid)
                 .options(selectinload(GymTrainingBlock.items)).execution_options(populate_existing=True))
    return (t, b) if b is not None else None


def _new_block(s: Session, training_id: int, position: int, kind: str, rounds: int | None = None,
               rest_seconds: int | None = None, rows: int = 1) -> GymTrainingBlock:
    """A block in place, with its empty items: a Stanica its one, a Kružni
    set `rows` of them."""
    b = GymTrainingBlock(training_id=training_id, position=position, kind=kind, rounds=rounds, rest_seconds=rest_seconds)
    s.add(b)
    s.flush()
    for n in range(1, rows + 1):
        s.add(GymTrainingItem(training_id=training_id, block_id=b.id, position=n, exercise_id=None, exercise_name="",
                              hint="", note="", done="[]"))
    return b


def gym_templates(all: bool = False) -> list[GymTemplate]:
    """The templates in their order, each with its blocks: the ones a
    training starts from ("Odaberi predložak", a member's chooser), which
    since build 3 (27.11.2026) are those that hold a block (one with none is
    offered to nobody), or with all=True every one (staff's list,
    /dvoranski/predlosci)."""
    with session_scope() as s:
        q = (select(GymTemplate).options(selectinload(GymTemplate.blocks))
             .order_by(GymTemplate.position, GymTemplate.id))
        if not all:
            q = q.where(select(GymTemplateBlock.id).where(GymTemplateBlock.template_id == GymTemplate.id).exists())
        return list(s.scalars(q))


def reset_gym_templates() -> None:
    """Every template goes and copy.GYM_TEMPLATES' come, in their order (the
    two migration 9b4e2d7f1c58 inserts: the dev seed's, the tests'). A
    training made from one keeps its blocks: they are its own. Under the
    templates' table lock, as every write to them (_TEMPLATES_LOCK)."""
    with session_scope() as s:
        s.execute(sa_text(_TEMPLATES_LOCK))
        s.execute(sa_delete(GymTemplate))
        for n, (title, blocks) in enumerate(copy.GYM_TEMPLATES, start=1):
            tpl = GymTemplate(title=title, position=n)
            s.add(tpl)
            s.flush()
            for k, (kind, slots, rounds, rest) in enumerate(blocks, start=1):
                s.add(GymTemplateBlock(template_id=tpl.id, position=k, kind=kind, slots=slots, rounds=rounds,
                                       rest_seconds=rest))


def apply_gym_template(training_id: int, user_id: int, template_id: int | None, staff: bool = False) -> bool:
    """"Odaberi predložak" (and "Promijeni predložak"): a template's blocks
    into a training, ONLY while no set is ticked in it, the blocks it had
    gone: a Stanica with its one empty item, a Kružni set with its `slots`
    empty rows, its Krug and its pause; the template never changes. Under
    the training's row lock, as a tick's: one of the two wins whole (never a
    ticked set in a replaced block left behind, never a template over a
    tick). False for a training that is no member's. ValueError with the
    sentence to show: NO_TEMPLATE ("Odaberi predložak s popisa.") for a
    template that is none or, since build 3 (27.11.2026), holds no block (no
    chooser offers one: a page drawn before its blocks went), GYM_STARTED
    ("Trening je već započet — predložak se više ne može zamijeniti.") once
    a set is ticked; BookingError GYM_CLOSED. A refusal changes nothing."""
    with session_scope() as s:
        t = _gym_locked(s, training_id, user_id, staff)
        if t is None:
            return False
        tpl = None if template_id is None else s.scalar(
            select(GymTemplate).where(GymTemplate.id == template_id).options(selectinload(GymTemplate.blocks)))
        if tpl is None or not tpl.blocks:
            raise ValueError(NO_TEMPLATE)
        if s.scalar(select(func.count()).select_from(GymTrainingItem)
                    .where(GymTrainingItem.training_id == training_id, GymTrainingItem.done != "[]")):
            raise ValueError(GYM_STARTED)
        s.execute(sa_delete(GymTrainingBlock).where(GymTrainingBlock.training_id == training_id))
        for n, tb in enumerate(tpl.blocks, start=1):
            circuit = tb.kind == "kruzni"
            _new_block(s, training_id, n, tb.kind, rounds=(tb.rounds or GYM_FIRST_ROUNDS) if circuit else None,
                       rest_seconds=tb.rest_seconds if circuit else None,
                       rows=(tb.slots or GYM_FIRST_ROWS) if circuit else 1)
        t.updated_at = func.now()
        return True


# ---------- Amir's templates (27.11.2026, build 3 of the dvoranski treninzi) ----------
# roadmap/2026-11-27-dvoranski-treninzi-plan.md, build 3; the owner: "In the
# start, there would be two templates. […]"; "Amir will create the third
# template later and give it a name"; "I dont like the fact that I need to go
# to 'Online treninzi' and create a new programme there which is not
# applicable to gym trainings." A template is its blocks alone (the owner:
# "The template's stations are empty"): a name, and a row of Stanica and
# Kružni set, a Kružni set's rows, Krug and pause; staff make them on
# /dvoranski/predlosci. Every write takes the gym_templates table's lock
# first (the announcements' way: SHARE ROW EXCLUSIVE, which excludes itself
# and lets plain reads through), so two adds at once take two places and the
# cap holds, and a move never reads an order half changed; a member's
# chooser (gym_templates) and apply_gym_template read without waiting. The
# places stay dense (1 … n) after a delete; a move swaps two in one commit
# (both unique constraints are deferred). A training made from a template
# keeps its blocks whatever happens to the template after: they are copies.

_TEMPLATES_LOCK = "LOCK TABLE gym_templates IN SHARE ROW EXCLUSIVE MODE"
GYM_MAX_TEMPLATES = 12                 # the owner's two, Amir's third, and room
TOO_MANY_TEMPLATES = f"Najviše {GYM_MAX_TEMPLATES} predložaka."
GYM_TEMPLATE_TITLE_MAX = 80            # the column's length
TEMPLATE_NO_TITLE = "Upiši naziv predloška."
TEMPLATE_TITLE_TOO_LONG = f"Najviše {GYM_TEMPLATE_TITLE_MAX} znakova."


def gym_template(template_id: int) -> GymTemplate | None:
    """A template with its blocks (its editor); None for none."""
    with session_scope() as s:
        return s.scalar(select(GymTemplate).where(GymTemplate.id == template_id)
                        .options(selectinload(GymTemplate.blocks)))


def _template_title(title: str) -> str:
    """A template's name as stored: one line, its spaces single
    (clean_name). ValueError TEMPLATE_NO_TITLE ("Upiši naziv predloška.")
    for none, TEMPLATE_TITLE_TOO_LONG ("Najviše 80 znakova.") past 80."""
    title = clean_name(title)
    if not title:
        raise ValueError(TEMPLATE_NO_TITLE)
    if len(title) > GYM_TEMPLATE_TITLE_MAX:
        raise ValueError(TEMPLATE_TITLE_TOO_LONG)
    return title


def _dense(rows) -> None:
    """Rows of a position, in their order, numbered 1 … n again (after a
    delete: the places close up; the unique constraints are deferred)."""
    for n, row in enumerate(rows, start=1):
        row.position = n


def _swap(rows: list, row_id: int, direction: str) -> bool:
    """A row trades places with the one before it ("gore") or after it
    ("dolje") in `rows`, its order; False at either end or for a row or a
    direction that is none."""
    i = next((k for k, r in enumerate(rows) if r.id == row_id), None)
    if i is None or direction not in ("gore", "dolje"):
        return False
    j = i - 1 if direction == "gore" else i + 1
    if not 0 <= j < len(rows):
        return False
    rows[i].position, rows[j].position = rows[j].position, rows[i].position
    return True


def add_gym_template(title: str) -> int:
    """"+ Novi predložak": a template of that name after the last, with no
    block (offered to no member until it holds one); its id. ValueError with
    the sentence to show: TEMPLATE_NO_TITLE, TEMPLATE_TITLE_TOO_LONG, and
    TOO_MANY_TEMPLATES ("Najviše 12 predložaka.") at the cap, under the
    table lock: two adds at once at eleven make twelve, the other refused.
    A refusal makes nothing."""
    title = _template_title(title)
    with session_scope() as s:
        s.execute(sa_text(_TEMPLATES_LOCK))
        n, last = s.execute(select(func.count(), func.coalesce(func.max(GymTemplate.position), 0))
                            .select_from(GymTemplate)).one()
        if n >= GYM_MAX_TEMPLATES:
            raise ValueError(TOO_MANY_TEMPLATES)
        tpl = GymTemplate(title=title, position=last + 1)
        s.add(tpl)
        s.flush()
        return tpl.id


def rename_gym_template(template_id: int, title: str) -> bool:
    """A template's name (its editor's Naziv): add_gym_template's rules and
    sentences. False for a template that is gone."""
    title = _template_title(title)
    with session_scope() as s:
        s.execute(sa_text(_TEMPLATES_LOCK))
        tpl = s.get(GymTemplate, template_id)
        if tpl is None:
            return False
        tpl.title = title
        return True


def move_gym_template(template_id: int, direction: str) -> bool:
    """↑ / ↓ on the list: the template trades places with the one before it
    ("gore") or after it ("dolje"), the order of the member's chooser too.
    False: no such template, a direction that is neither, none beyond it
    that way; nothing moves."""
    with session_scope() as s:
        s.execute(sa_text(_TEMPLATES_LOCK))
        rows = list(s.scalars(select(GymTemplate).order_by(GymTemplate.position, GymTemplate.id)))
        return _swap(rows, template_id, direction)


def delete_gym_template(template_id: int) -> bool:
    """A template out (the list's ✕, its editor's "Obriši predložak"), its
    blocks with it (the key's CASCADE), the places after it closing up. The
    trainings made from it keep their blocks. False for one already gone."""
    with session_scope() as s:
        s.execute(sa_text(_TEMPLATES_LOCK))
        tpl = s.get(GymTemplate, template_id)
        if tpl is None:
            return False
        s.delete(tpl)
        s.flush()
        _dense(s.scalars(select(GymTemplate).order_by(GymTemplate.position, GymTemplate.id)))
        return True


def _template_blocks(s: Session, template_id: int) -> list[GymTemplateBlock]:
    """A template's blocks in their order, read fresh (under the lock)."""
    return list(s.scalars(select(GymTemplateBlock).where(GymTemplateBlock.template_id == template_id)
                          .order_by(GymTemplateBlock.position, GymTemplateBlock.id)
                          .execution_options(populate_existing=True)))


def add_gym_template_block(template_id: int, kind: str) -> int | None:
    """"+ Stanica" (`kind` 'stanica') or "+ Kružni set" ('kruzni': its
    GYM_FIRST_ROWS rows and GYM_FIRST_ROUNDS Krug, no pause, as a training's
    own "+ Kružni set") after the template's last block; its id. At most
    GYM_MAX_BLOCKS, a training's own cap and its sentence (TOO_MANY_BLOCKS,
    "Najviše 40 stanica i kružnih setova.": a template copies whole into a
    training). Under the table lock: two adds at once on one template take
    two places. None for a template that is gone or a kind that is none."""
    if kind not in GYM_BLOCK_KINDS:
        return None
    with session_scope() as s:
        s.execute(sa_text(_TEMPLATES_LOCK))
        if s.get(GymTemplate, template_id) is None:
            return None
        n, last = s.execute(select(func.count(), func.coalesce(func.max(GymTemplateBlock.position), 0))
                            .where(GymTemplateBlock.template_id == template_id)).one()
        if n >= GYM_MAX_BLOCKS:
            raise ValueError(TOO_MANY_BLOCKS)
        circuit = kind == "kruzni"
        b = GymTemplateBlock(template_id=template_id, position=last + 1, kind=kind,
                             slots=GYM_FIRST_ROWS if circuit else None,
                             rounds=GYM_FIRST_ROUNDS if circuit else None, rest_seconds=None)
        s.add(b)
        s.flush()
        return b.id


def set_gym_template_block(template_id: int, block_id: int, slots: int | None, rounds: int | None,
                           rest_seconds: int | None) -> bool:
    """A Kružni set's three numbers on a template's editor: Vježbi (its
    rows, 1–GYM_MAX_ROWS), Krugova (GYM_ROUNDS, 1–20), "Pauza nakon kruga
    (s)" (0–3600, None for none). ValueError BAD_NUMBER ("Neispravan broj.")
    for one outside them, or none where one is needed; nothing changed.
    False for a block that is not this template's, or a Stanica (nothing to
    set)."""
    (least, most), (rest_least, rest_most) = GYM_ROUNDS, ITEM_LIMITS["rest_seconds"]
    if type(slots) is not int or not 1 <= slots <= GYM_MAX_ROWS:
        raise ValueError(BAD_NUMBER)
    if type(rounds) is not int or not least <= rounds <= most:
        raise ValueError(BAD_NUMBER)
    if rest_seconds is not None and (type(rest_seconds) is not int or not rest_least <= rest_seconds <= rest_most):
        raise ValueError(BAD_NUMBER)
    with session_scope() as s:
        s.execute(sa_text(_TEMPLATES_LOCK))
        b = s.get(GymTemplateBlock, block_id)
        if b is None or b.template_id != template_id or b.kind != "kruzni":
            return False
        b.slots, b.rounds, b.rest_seconds = slots, rounds, rest_seconds
        return True


def move_gym_template_block(template_id: int, block_id: int, direction: str) -> bool:
    """↑ / ↓ on a template's editor: the block trades places with the one
    before it ("gore") or after it ("dolje"), the order a member's training
    takes. False: not this template's block, a direction that is neither,
    none beyond it that way; nothing moves."""
    with session_scope() as s:
        s.execute(sa_text(_TEMPLATES_LOCK))
        return _swap(_template_blocks(s, template_id), block_id, direction)


def delete_gym_template_block(template_id: int, block_id: int) -> str | None:
    """✕ on a template's editor (one tap: nothing a member wrote is in a
    template): the block goes, the places after it close up. Its kind
    ('stanica' / 'kruzni', the word to say), None for a block that is not
    this template's or gone already."""
    with session_scope() as s:
        s.execute(sa_text(_TEMPLATES_LOCK))
        blocks = _template_blocks(s, template_id)
        b = next((x for x in blocks if x.id == block_id), None)
        if b is None:
            return None
        kind = b.kind
        s.delete(b)
        s.flush()
        _dense(x for x in blocks if x.id != block_id)
        return kind


def add_gym_block(training_id: int, user_id: int, kind: str, staff: bool = False) -> int | None:
    """"+ Stanica" (`kind` 'stanica': its one empty item) or "+ Kružni set"
    ('kruzni': GYM_FIRST_ROWS empty rows, GYM_FIRST_ROUNDS Krug, no pause)
    after the last block, at any time; its id. Under the training's row
    lock: two at once take two places. None for a training that is no
    member's. ValueError with the sentence to show: TOO_MANY_BLOCKS
    ("Najviše 40 stanica i kružnih setova."), GYM_CHANGED for a kind that is
    none; BookingError GYM_CLOSED."""
    if kind not in GYM_BLOCK_KINDS:
        raise ValueError(GYM_CHANGED)
    with session_scope() as s:
        t = _gym_locked(s, training_id, user_id, staff)
        if t is None:
            return None
        n, last = s.execute(select(func.count(), func.coalesce(func.max(GymTrainingBlock.position), 0))
                            .where(GymTrainingBlock.training_id == training_id)).one()
        if n >= GYM_MAX_BLOCKS:
            raise ValueError(TOO_MANY_BLOCKS)
        circuit = kind == "kruzni"
        b = _new_block(s, training_id, last + 1, kind, rounds=GYM_FIRST_ROUNDS if circuit else None,
                       rows=GYM_FIRST_ROWS if circuit else 1)
        t.updated_at = func.now()
        return b.id


def delete_gym_block(block_id: int, user_id: int, staff: bool = False, training_id: int | None = None) -> bool:
    """"Ukloni stanicu" / "Ukloni kružni set": a block out of the training,
    its items and their sets with it, at any time (the page asks first
    while it holds a saved set). False for a block that is no member's.
    BookingError GYM_CLOSED."""
    with session_scope() as s:
        found = _gym_block_locked(s, block_id, user_id, staff, training_id)
        if found is None:
            return False
        t, b = found
        s.delete(b)
        t.updated_at = func.now()
        return True


# The blocks' order (29.11.2026; the owner: "lets make a change where anyone
# can reorder the 'stanica' and 'kruzni set' on the right. On the phone a
# drag and drop reordering as well."): rule 10. The member's to change at any
# time he may write the training (rule 1: in his window; staff acting as him
# at any time), a block started or done too. The order decides where a block
# stands and nothing else (the strip, the overview, a Stanica's number, which
# block "Nastavi trening" opens next); no block's record changes.

def _training_blocks(s: Session, training_id: int) -> list[GymTrainingBlock]:
    """A training's blocks in their order, read fresh (under its lock)."""
    return list(s.scalars(select(GymTrainingBlock).where(GymTrainingBlock.training_id == training_id)
                          .order_by(GymTrainingBlock.position, GymTrainingBlock.id)
                          .execution_options(populate_existing=True)))


def order_gym_blocks(training_id: int, user_id: int, block_ids: list[int], staff: bool = False) -> bool:
    """The overview's drag (and its keyboard): the training's blocks in the
    order `block_ids` names them, their places 1 … n in that order (the
    unique is deferred: one commit), `updated_at` moved; nothing of a
    block's record changes. `block_ids` must be exactly the training's
    blocks, each once: anything else (a block added or removed meanwhile on
    another page, an id of another training, a repeat) is ValueError
    GYM_CHANGED, nothing changed. Under the training's row lock: two orders
    at once leave one or the other, the places dense. False for a training
    that is no member's. BookingError GYM_CLOSED (rule 1)."""
    ids = list(block_ids)
    with session_scope() as s:
        t = _gym_locked(s, training_id, user_id, staff)
        if t is None:
            return False
        blocks = _training_blocks(s, training_id)
        if any(type(i) is not int for i in ids) or sorted(ids) != sorted(b.id for b in blocks):
            raise ValueError(GYM_CHANGED)
        by_id = {b.id: b for b in blocks}
        _dense(by_id[i] for i in ids)
        t.updated_at = func.now()
        return True


def move_gym_block(block_id: int, user_id: int, up: bool, staff: bool = False, training_id: int | None = None) -> bool:
    """The overview's ↑ / ↓ (the way without the page's script): the block
    trades places with its neighbour above (`up`) or below (_swap, the
    templates' own); at either end nothing moves. Whether it moved, as every
    move here says it: False too for a block that is no member's, not of
    `training_id` when it is named, or gone. Under the training's row lock;
    BookingError GYM_CLOSED (rule 1)."""
    with session_scope() as s:
        found = _gym_block_locked(s, block_id, user_id, staff, training_id)
        if found is None:
            return False
        t, b = found
        moved = _swap(_training_blocks(s, t.id), b.id, "gore" if up else "dolje")
        if moved:
            t.updated_at = func.now()
        return moved


def _shape_kept(item: GymTrainingItem, reps, seconds, row: bool = False) -> None:
    """Rules 11 and 12, the sets' shape (29.11.2026): while `item` holds a
    saved set, a save whose Ponavljanja and Vrijeme (s) would change its
    shape (set_fields: reps and kg, seconds alone, reps and seconds; the set
    table's columns and a Krug's inputs follow it) is refused,
    STATION_SHAPE: the next tick or Krug would post the saved sets in the
    new shape, "10 × 20 kg" as 10 reps and 0 seconds, its kilograms gone.
    The numbers themselves stay free. `row`: a Kružni set's row, whose
    sentence names it (ROW_SHAPE)."""
    if item.done_sets and set_fields(SimpleNamespace(reps=reps, seconds=seconds)) != set_fields(item):
        raise ValueError(ROW_SHAPE if row else STATION_SHAPE)


def set_gym_station(block_id: int, user_id: int, exercise_id: int | None, sets: int | None = None,
                    reps: int | None = None, seconds: int | None = None, kg=None, rest_seconds: int | None = None,
                    note: str = "", staff: bool = False, training_id: int | None = None) -> bool:
    """A Stanica's exercise and plan in one write ("Kreni", and "Uredi"
    after it): the exercise (needed: NO_EXERCISE, "Odaberi vježbu s
    popisa.", while it holds none; None keeps the one it holds), Serije,
    Ponavljanja, Vrijeme (s), Opterećenje (kg), Pauza (s), each optional
    (None) within ITEM_LIMITS (BAD_NUMBER), a comment up to ITEM_NOTE_MAX
    (COMMENT_TOO_LONG). Its exercise may change only while it holds no tick
    (STATION_TICKED, "Stanica već ima upisane serije — ukloni je pa dodaj
    novu."), and so may its sets' shape (STATION_SHAPE, _shape_kept: a
    change of Ponavljanja or Vrijeme (s) that would ask other columns,
    29.11.2026); its numbers at any time, its sets as saved. The exercise's row
    FOR KEY SHARE first (add_day_item's order), then the training's. False
    for a block that is no member's. ValueError with the sentence to show
    (UNKNOWN_EXERCISE for one not in the library, deleted meanwhile too;
    GYM_CHANGED for a block that is no Stanica); BookingError GYM_CLOSED."""
    _checked_item_numbers(sets=sets, reps=reps, seconds=seconds, kg=kg, rest_seconds=rest_seconds)
    note = (note or "").strip()
    if len(note) > ITEM_NOTE_MAX:
        raise ValueError(COMMENT_TOO_LONG)
    try:
        with session_scope() as s:
            e = None
            if exercise_id is not None:
                e = s.get(Exercise, exercise_id, with_for_update={"read": True, "key_share": True})
                if e is None:
                    raise ValueError(UNKNOWN_EXERCISE)
            found = _gym_block_locked(s, block_id, user_id, staff, training_id)
            if found is None:
                return False
            t, b = found
            if b.circuit or b.item is None:
                raise ValueError(GYM_CHANGED)
            it = b.item
            if e is None and it.exercise_id is None:
                raise ValueError(NO_EXERCISE)
            if e is not None and e.id != it.exercise_id:
                if it.done_sets:
                    raise ValueError(STATION_TICKED)
                it.exercise_id, it.exercise_name = e.id, e.name[:160]
            _shape_kept(it, reps, seconds)
            it.sets, it.reps, it.seconds, it.rest_seconds, it.note = sets, reps, seconds, rest_seconds, note
            it.kg = None if kg is None else _checked_item_kg(kg)
            t.updated_at = func.now()
            return True
    except IntegrityError:                           # the exercise deleted under it: the foreign key
        raise ValueError(UNKNOWN_EXERCISE) from None


def save_gym_done(block_id: int, user_id: int, sets: list[dict], staff: bool = False,
                  training_id: int | None = None) -> bool:
    """A Stanica's tick (rule 4, "a tick saves"): the list of its ticked
    rows, saved whole at each tick, untick or change of a ticked row's
    number ([] for none ticked). The sets as db._checked_sets has them (a
    shape of SET_SHAPES, the numbers in SET_LIMITS, at most MAX_SETS), under
    the training's row lock, as every write: two saves at once keep both
    stations'. Its done_at is its first save's time, kept while a set stays
    saved (the page's clock runs from the training's earliest), none with
    no set. The rating is the block's own write (rate_gym_block). False for
    a block that is no member's (one a template replaced meanwhile too).
    ValueError with the sentence to show ("Neispravan broj.", "Najviše 20
    serija."; UNKNOWN_EXERCISE for an empty station or an exercise gone from
    the library: its sets are read only; GYM_CHANGED for a Kružni set's,
    saved a Krug at a time); BookingError GYM_CLOSED."""
    sets = _checked_sets(sets) if sets else []
    with session_scope() as s:
        found = _gym_block_locked(s, block_id, user_id, staff, training_id)
        if found is None:
            return False
        t, b = found
        if b.circuit or b.item is None:
            raise ValueError(GYM_CHANGED)
        it = b.item
        if it.exercise_id is None:
            raise ValueError(UNKNOWN_EXERCISE)
        it.done = json.dumps(sets, ensure_ascii=False)
        if not sets:
            it.done_at = None
        elif it.done_at is None:
            it.done_at = datetime.now(config.TZ)
        t.updated_at = func.now()
        return True


def rate_gym_block(block_id: int, user_id: int, effort: int | None, staff: bool = False,
                   training_id: int | None = None) -> bool:
    """A block's rating ("Koliko je bilo teško?", "Koliko je bio težak ovaj
    kružni set?"), its own small write: 1–10 or None (BAD_NUMBER otherwise),
    a Stanica's and a Kružni set's alike, at any time; none per Krug.
    False for a block that is no member's. BookingError GYM_CLOSED."""
    effort = _checked_effort(effort)
    with session_scope() as s:
        found = _gym_block_locked(s, block_id, user_id, staff, training_id)
        if found is None:
            return False
        t, b = found
        b.effort = effort
        t.updated_at = func.now()
        return True


def save_gym_circuit(block_id: int, user_id: int, rows: dict, rounds: int | None, rest_seconds: int | None,
                     staff: bool = False, training_id: int | None = None) -> bool:
    """A Kružni set's rows and plan in one write ("Kreni", "Uredi"'s
    "Spremi", and the save "+ vježba" and a row's ✕ make first): `rows`
    item id -> {"exercise_id": a library id or None, "reps", "kg",
    "seconds"} for exactly its rows (the page's own; another set of ids
    GYM_CHANGED); each row's exercise set, changed or cleared (an empty row
    is let be) only while it holds no set (else GYM_CHANGED: the page shows
    it fixed), and so its sets' shape (ROW_SHAPE, _shape_kept,
    29.11.2026), its numbers at any time (ITEM_LIMITS, BAD_NUMBER; no Serije,
    no pause: there is none between the exercises of a Krug); its Krug
    (`rounds`, 1–20, BAD_NUMBER; never below a saved one, LAST_ROUND_SAVED)
    and its pause after a Krug (0–3600 or None, BAD_NUMBER). The rows'
    exercises FOR KEY SHARE first, then the training's row. False for a
    block that is no member's. ValueError with the sentence to show
    (UNKNOWN_EXERCISE for one not in the library); BookingError
    GYM_CLOSED. A refusal changes nothing."""
    least, most = GYM_ROUNDS
    if type(rounds) is not int or not least <= rounds <= most:
        raise ValueError(BAD_NUMBER)
    if rest_seconds is not None and (type(rest_seconds) is not int or not 0 <= rest_seconds <= 3600):
        raise ValueError(BAD_NUMBER)
    for r in rows.values():
        _checked_item_numbers(reps=r.get("reps"), seconds=r.get("seconds"), kg=r.get("kg"))
    wanted = sorted({r["exercise_id"] for r in rows.values() if r.get("exercise_id") is not None})
    try:
        with session_scope() as s:
            found_ex = {e.id: e for e in s.scalars(select(Exercise).where(Exercise.id.in_(wanted)).order_by(Exercise.id)
                                                   .with_for_update(read=True, key_share=True))} if wanted else {}
            if set(wanted) - set(found_ex):
                raise ValueError(UNKNOWN_EXERCISE)
            found = _gym_block_locked(s, block_id, user_id, staff, training_id)
            if found is None:
                return False
            t, b = found
            if not b.circuit or {it.id for it in b.items} != set(rows):
                raise ValueError(GYM_CHANGED)
            saved = b.rounds_saved
            if saved and rounds < max(saved):
                raise ValueError(LAST_ROUND_SAVED)
            for it in b.items:
                r = rows[it.id]
                want = r.get("exercise_id")
                if want != it.exercise_id:
                    if it.done_sets or it.gone:
                        raise ValueError(GYM_CHANGED)
                    it.exercise_id = want
                    it.exercise_name = found_ex[want].name[:160] if want is not None else ""
                _shape_kept(it, r.get("reps"), r.get("seconds"), row=True)
                it.reps, it.seconds = r.get("reps"), r.get("seconds")
                it.kg = None if r.get("kg") is None else _checked_item_kg(r["kg"])
            b.rounds, b.rest_seconds = rounds, rest_seconds
            t.updated_at = func.now()
            return True
    except IntegrityError:                               # an exercise deleted under it: the foreign key
        raise ValueError(UNKNOWN_EXERCISE) from None


def add_gym_row(block_id: int, user_id: int, staff: bool = False, training_id: int | None = None) -> int | None:
    """"+ vježba": an empty row last in a Kružni set, at any time, at most
    GYM_MAX_ROWS (TOO_MANY_ROWS, "Najviše 12 vježbi u kružnom setu."); its
    id. None for a block that is no member's. ValueError GYM_CHANGED for a
    Stanica; BookingError GYM_CLOSED."""
    with session_scope() as s:
        found = _gym_block_locked(s, block_id, user_id, staff, training_id)
        if found is None:
            return None
        t, b = found
        if not b.circuit:
            raise ValueError(GYM_CHANGED)
        if len(b.items) >= GYM_MAX_ROWS:
            raise ValueError(TOO_MANY_ROWS)
        it = GymTrainingItem(training_id=t.id, block_id=b.id, position=max((x.position for x in b.items), default=0) + 1,
                             exercise_id=None, exercise_name="", hint="", note="", done="[]")
        s.add(it)
        t.updated_at = func.now()
        s.flush()
        return it.id


def delete_gym_row(item_id: int, user_id: int, staff: bool = False, training_id: int | None = None) -> bool:
    """A Kružni set's row's ✕: out of its set, its sets with it, at any time
    (the page asks first while it holds a set). False for a row that is no
    member's. ValueError GYM_CHANGED for a Stanica's item (a Stanica goes
    whole: delete_gym_block); BookingError GYM_CLOSED."""
    with session_scope() as s:
        block_id = s.scalar(select(GymTrainingItem.block_id).where(GymTrainingItem.id == item_id))
        found = None if block_id is None else _gym_block_locked(s, block_id, user_id, staff, training_id)
        if found is None:
            return False
        t, b = found
        it = next((x for x in b.items if x.id == item_id), None)
        if it is None:
            return False
        if not b.circuit:
            raise ValueError(GYM_CHANGED)
        s.delete(it)
        t.updated_at = func.now()
        return True


def set_gym_rounds(block_id: int, user_id: int, delta: int, staff: bool = False,
                   training_id: int | None = None) -> bool:
    """"+ krug" (`delta` 1) and "− krug" (-1): a Kružni set's Krug one more
    or the last one less, within 1–20 (BAD_NUMBER), never taking away one
    that is saved (LAST_ROUND_SAVED, "Zadnji krug je već upisan — ne može
    se ukloniti."). False for a block that is no member's. ValueError
    GYM_CHANGED for a Stanica or a delta that is neither; BookingError
    GYM_CLOSED."""
    if delta not in (1, -1):
        raise ValueError(GYM_CHANGED)
    with session_scope() as s:
        found = _gym_block_locked(s, block_id, user_id, staff, training_id)
        if found is None:
            return False
        t, b = found
        if not b.circuit or b.rounds is None:
            raise ValueError(GYM_CHANGED)
        if delta < 0 and b.rounds in b.rounds_saved:
            raise ValueError(LAST_ROUND_SAVED)
        least, most = GYM_ROUNDS
        if not least <= b.rounds + delta <= most:
            raise ValueError(BAD_NUMBER)
        b.rounds += delta
        t.updated_at = func.now()
        return True


def save_gym_round(block_id: int, user_id: int, round: int, sets_by_item: dict, staff: bool = False,
                   training_id: int | None = None) -> bool:
    """A Krug of a Kružni set saved ("Krug 2 odrađen", and "Spremi izmjene"
    on one saved before): `sets_by_item` item id -> its one set of this
    Krug as read_sets reads it ({"reps": 10, "kg": 16.0}), or None for a row
    not done in it, for every row a Krug takes inputs for
    (GymTrainingBlock.round_rows: the page was drawn for exactly these; any
    other set of ids, a block that is no Kružni set or a Krug past its Krug
    is GYM_CHANGED, nothing saved). In one write, under the training's row
    lock (two Krug at once keep both): each row done gets its set as Krug
    `round`'s ({"reps": 10, "kg": 16.0, "round": 2}), a set of that Krug it
    held replaced, its other Krug kept, sorted by round after the sets that
    carry none; one not done loses the set of this Krug it had (with none
    left at all, its time goes). No rating: the block holds it
    (rate_gym_block). A row's done_at is its first save's. False for a
    block that is no member's. ValueError with the sentence to show:
    NO_ROUND_EXERCISE ("Upiši bar jednu vježbu.") when no row is done, a
    set's sentences (_checked_sets: BAD_NUMBER, TOO_MANY_SETS),
    GYM_CHANGED; BookingError GYM_CLOSED."""
    checked: dict[int, dict] = {}
    for item_id, one in sets_by_item.items():
        if one is None:
            continue
        if not isinstance(one, dict):
            raise ValueError(BAD_NUMBER)
        [checked[item_id]] = _checked_sets([{**one, "round": round}])
    if not checked:
        raise ValueError(NO_ROUND_EXERCISE)
    with session_scope() as s:
        found = _gym_block_locked(s, block_id, user_id, staff, training_id)
        if found is None:
            return False
        t, b = found
        rows = b.round_rows
        if (not b.circuit or b.rounds is None or not 1 <= round <= b.rounds
                or {it.id for it in rows} != set(sets_by_item)):
            raise ValueError(GYM_CHANGED)
        now = datetime.now(config.TZ)
        for it in rows:
            old = it.done_sets
            kept = [x for x in old if not (type(x.get("round")) is int and x["round"] == round)]
            st = checked.get(it.id)
            if st is None:                               # not done in this Krug: its set of this Krug goes
                if len(kept) == len(old):
                    continue
                it.done = json.dumps(kept, ensure_ascii=False)
                if not kept:
                    it.done_at = None
                continue
            plain = [x for x in kept if type(x.get("round")) is not int]
            by_round = sorted([x for x in kept if type(x.get("round")) is int] + [st], key=lambda x: x["round"])
            it.done = json.dumps(_checked_sets(plain + by_round), ensure_ascii=False)
            if it.done_at is None:
                it.done_at = now
        t.updated_at = func.now()
        return True


def empty_gym_training(training_id: int, user_id: int, staff: bool = False) -> bool:
    """"Isprazni trening": every block of the training goes, its items and
    their sets with it; the training stays (a termin's exists for its
    booking), its osvrt as it was, and its page offers the templates again.
    False for one that is no member's. BookingError GYM_CLOSED."""
    with session_scope() as s:
        t = _gym_locked(s, training_id, user_id, staff)
        if t is None:
            return False
        s.execute(sa_delete(GymTrainingBlock).where(GymTrainingBlock.training_id == training_id))
        t.updated_at = func.now()
        return True


# a training staff made against a gym plan (GymTraining.plan) is counted in the
# member's paket: its day and its being there are staff's to change, or a
# member would take it out of his cycle himself (Fable's review, 28.11.2026:
# the owner agreed that a deleted one gives its place back, which is staff's
# doing). He writes it, ticks it and gives its osvrt as any of his.
GYM_STAFFS = "Ovaj trening je dodao trener i broji se u članarinu — pomaknuti ga ili obrisati može samo on."


def delete_gym_training(training_id: int, user_id: int, staff: bool = False) -> bool:
    """"Obriši trening": a training outside a termin (or one let go of its
    termin), with its blocks and its osvrt. False for one that is no
    member's, or a termin's (it goes with its booking: cancel_booking). One
    that counts against a gym plan is staff's alone to delete (BookingError
    GYM_STAFFS for the member himself, nothing deleted)."""
    with session_scope() as s:
        t = _gym_locked(s, training_id, user_id, staff)
        if t is None or t.session_id is not None:
            return False
        if t.plan and not staff:
            raise BookingError(GYM_STAFFS)
        s.delete(t)
        return True


def set_gym_day(training_id: int, user_id: int, day: date, at=KEEP, staff: bool = False) -> bool:
    """"promijeni datum": a training made outside a termin (no session and
    no title: GymTraining.outside) to `day` (read by read_day), with or
    without a time: `at` a time of day (read_time) or None to take it away
    (staff's form, 28.11.2026), KEEP (the member's: the day alone) its time
    as stored, on the new day. False for one that is no member's, a
    termin's, or one let go of its termin (it keeps the termin's title, date
    and start: a termin's date is a fact). One that counts against a gym
    plan (GymTraining.plan), moved by staff: his membership row FOR UPDATE
    after the training's, then the new day judged as an add's
    (_gym_plan_room: dospijeće, the paket; its own place in its cycle not a
    second one), BookingError and nothing changed when it does not fit."""
    with session_scope() as s:
        t = _gym_locked(s, training_id, user_id, staff)
        if t is None or not t.outside:
            return False
        if t.plan and not staff:                     # a counted one's day is staff's (GYM_STAFFS)
            raise BookingError(GYM_STAFFS)
        if staff and t.plan:
            m = _membership(s, user_id, t.plan, lock=True)
            if m is not None:
                _gym_plan_room(s, m, day, skip=t)
        if at is KEEP:
            at = None if t.starts_at is None else t.starts_at.astimezone(config.TZ).time()
        t.held_on, t.starts_at = day, _gym_start(day, at)
        t.updated_at = func.now()
        return True


def finish_gym_training(training_id: int, user_id: int, effort: int | None, feeling: str | None, note: str,
                        staff: bool = False) -> bool:
    """The osvrt ("Završi trening", and "Uredi osvrt" after it): napor 1–10
    (needed), osjećaj (a FEELING_LABELS key, or none), a comment (stripped);
    finished_at its first save, kept at the next. False for a training that
    is no member's. ValueError BAD_OSVRT ("Neispravan osvrt.") for a napor
    outside 1–10 or an osjećaj that is none; BookingError GYM_CLOSED."""
    if effort is None or type(effort) is not int or not 1 <= effort <= 10 or (feeling and feeling not in FEELING_LABELS):
        raise ValueError(BAD_OSVRT)
    with session_scope() as s:
        t = _gym_locked(s, training_id, user_id, staff)
        if t is None:
            return False
        t.effort, t.feeling, t.note = effort, feeling or None, (note or "").strip()
        if t.finished_at is None:
            t.finished_at = datetime.now(config.TZ)
        t.updated_at = func.now()
        return True


def gym_clip(name: str, user_id: int) -> bool:
    """Whether a stored clip is an exercise's that is in one of this
    member's gym trainings (rule 7: /media shows it to him whatever his
    plans)."""
    with session_scope() as s:
        return bool(s.scalar(
            select(func.count()).select_from(GymTrainingItem)
            .join(GymTraining, GymTraining.id == GymTrainingItem.training_id)
            .join(Exercise, Exercise.id == GymTrainingItem.exercise_id)
            .where(GymTraining.user_id == user_id, Exercise.video == name)))
