"""Seed local dev data: the trainer, two demo clients, and a week's timetable.

Idempotent — safe to re-run. Passwords are for LOCAL DEV ONLY.

    python scripts/seed_demo.py
    # trener@qmt.local / trener123   (admin)
    # ivan@qmt.local  / lozinka123
    # ana@qmt.local   / lozinka123

Also the upitnik's questions (the gym owner's fifteen, ids 1–15, and the two
asked after the safety questions, 16 and 17) and ivan's answers to them, and
(30.10.2026, the player) ivan's two finished passes of his Trening 1, whose
Glavni dio A is done as a circuit since 24.11.2026 (DEMO_CIRCUIT); and since
26.11.2026 one dvoranski programme, a template of empty slots with a renamed
circuit part (TEMPLATE, seed_template), and ivan's gym training of
yesterday's group termin, filled in (GYM_TRAINING, seed_gym_training), beside
a termin today whose training is open and empty. Since 27.11.2026 (build 1
of roadmap/2026-11-27-dvoranski-treninzi-plan.md) a gym training is blocks:
the two templates (copy.GYM_TEMPLATES, seed_gym_templates), yesterday's
training three Stanica, and a training of his outside a termin today made
from "Kružni trening", its Stanica done, its Kružni set's four rows filled,
Krug 1 saved and Krug 2 open, an empty Stanica and an empty Kružni set after
them (GYM_STATION, GYM_ROWS, GYM_KRUG, seed_gym_template).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy import select, update

from qmt import auth, db
from qmt.models import GROUP_SIZE, SLOT_PLANS, SessionTemplate, User

TRAINER = ("trener@qmt.local", "Trener QMT", "trener123", True)
CLIENTS = [
    ("ivan@qmt.local", "Ivan Horvat", "lozinka123", False),
    ("ana@qmt.local", "Ana Kovač", "lozinka123", False),
    ("marko@qmt.local", "Marko Babić", "lozinka123", False),
    ("petra@qmt.local", "Petra Novak", "lozinka123", False),
    ("luka@qmt.local", "Luka Perić", "lozinka123", False),
    ("sara@qmt.local", "Sara Jurić", "lozinka123", False),
]

# Modeled on the real studio (Setmore: open Mon/Wed/Thu/Fri 07:00-20:00):
# hourly GROUP trainings — one row per hour block, replacing the
# 16:05/16:10/16:15 capacity hack the old Setmore setup needed; a group has no
# places of its own (None: models.GROUP_SIZE). INDIVIDUAL 1:1
# Mon-Fri 20:00-21:00 (placeholder until the trainer confirms his real slots —
# he edits everything on the raspored, in its edit mode).
GROUP_DAYS = [0, 2, 3, 4]                     # pon, sri, čet, pet
GROUP_HOURS = ["07:00", "16:00", "17:00", "18:00", "19:00"]
# REFORMER 1:1 beside every group (30.11.2026, as the trainer entered it):
# two termini at one hour, of two plans.
TIMETABLE = (
    [("Grupni trening", d, h, 60, None, None, "grupni") for d in GROUP_DAYS for h in GROUP_HOURS]
    + [("REFORMER", d, h, 60, 1, None, "reformer") for d in GROUP_DAYS for h in GROUP_HOURS]
    + [("Individualni trening", d, "20:00", 60, 1, None, "individualni") for d in range(5)]
)

# Who pays for what (sara deliberately has NO plan — shows the booking gate).
PLANS = {
    "ivan@qmt.local": ("grupni", "individualni", "online"),
    "ana@qmt.local": ("grupni",),
    "marko@qmt.local": ("grupni",),
    "petra@qmt.local": ("grupni", "individualni", "reformer"),
    "luka@qmt.local": ("grupni",),
}
# ivan's online plan is QMove PRO, the featured middle card: the landing
# shows a member one owned tier of the three
ONLINE_TIER = {"ivan@qmt.local": "pro"}
# ivan's grupni is a paket of 12 a month (30.11.2026), extended by the trainer
# with two trainings added: his cards count it, the rest are without a paket
PAKET = {"ivan@qmt.local": 12}
# The four statuses of a member, one colour each (28.11.2026, the status
# colours), on the demo's lists: days since the due date of every plan of his.
# Luka's payment is due since two days (his grace week: amber), Marko's plan
# lapsed more than a month ago (red: he books nothing in fill_bookings); sara
# never had a plan (grey) and the rest run (green). So the lists show all four
# and the audit measures each colour where a name stands.
LATE = {"luka@qmt.local": 2, "marko@qmt.local": 40}


def upsert_user(email: str, name: str, password: str, is_trainer: bool) -> None:
    from datetime import date

    first, _, last = name.partition(" ")
    with db.session_scope() as s:
        u = s.scalar(select(User).where(User.email == email))
        if u is None:
            u = User(email=email, password_hash=auth.hash_password(password))
            s.add(u)
            print(f"  + {email}" + ("  (trener)" if is_trainer else ""))
        else:
            print(f"  = {email} (postoji)")
        u.name, u.last_name = first, last or None
        # complete profiles — otherwise every dev login bounces to /profil
        u.birth_date = u.birth_date or date(1990 + len(email) % 9, 3, 14)
        u.is_trainer = is_trainer
        u.is_admin = is_trainer     # the studio's account is an admin (15.12.2026: docs/staff.md)
        u.email_verified = True   # dev accounts skip the email round-trip
        # "Spol" (3.12.2026): ivan a man (the questionnaire skips its woman's
        # question for him), ana a woman, sara never asked (the step before
        # the questionnaire), the rest left as they are
        u.sex = {"ivan@qmt.local": "m", "ana@qmt.local": "f", "sara@qmt.local": None}.get(email, u.sex)


REFUSED_PROD = "ODBIJENO: seed je dev RESET (briše rezervacije i treninge) — nikad na produkciju."
REFUSED_NOT_DEV = ("ODBIJENO: seed je dev RESET i briše cijelu bazu — samo lokalna razvojna baza qmt, bez lozinke "
                   "(QMT_ALLOW_RESET=1 za drugu).")


def reset_refused(database_url: str, is_prod: bool, allow: str | None) -> str | None:
    """Why this run may not reset the database it points at (the refusal's
    sentence), or None. Never in production (ENV=production, inside the
    production container; a Railway URL as before, harmless). Since
    29.11.2026 only the dev database too, unless QMT_ALLOW_RESET is "1": a
    URL whose host is empty (the local socket), localhost or 127.0.0.1,
    whose database is exactly `qmt` and which carries no password. Until
    then a DATABASE_URL that reached production's Postgres through a tunnel,
    ENV unset, would have wiped it; and a tunnel's URL is localhost too, to
    a database production names `qmt` as well, but always with the qmt
    role's password (DEPLOY.md, section 3), which the dev database, reached
    through its socket, has none of."""
    if is_prod or "railway" in database_url or "rlwy.net" in database_url:
        return REFUSED_PROD
    if allow == "1":
        return None
    from sqlalchemy.engine import make_url

    try:
        url = make_url(database_url)
    except Exception:
        return REFUSED_NOT_DEV
    if (url.host or "") not in ("", "localhost", "127.0.0.1") or url.database != "qmt" or url.password:
        return REFUSED_NOT_DEV
    return None


def main() -> None:
    import os

    from qmt import config
    refused = reset_refused(config.DATABASE_URL, config.IS_PROD, os.environ.get("QMT_ALLOW_RESET"))
    if refused:
        sys.exit(refused)
    print("users:")
    upsert_user(*TRAINER)
    for c in CLIENTS:
        upsert_user(*c)

    print("timetable (dev RESET — replaces all templates/sessions/bookings):")
    from sqlalchemy import delete
    from qmt.models import (Booking, GymTraining, LimitationFile, Membership, OnboardingResponse, Payment,
                            ProgressPhoto, TrainingLog, TrainingSession, Weight, WorkoutLog)
    with db.session_scope() as s:
        s.execute(delete(GymTraining))      # the gym trainings (26.11.2026) and their items: seed_gym_training's
        s.execute(delete(Booking))
        s.execute(delete(TrainingSession))
        s.execute(delete(SessionTemplate))
        s.execute(delete(Membership))
        s.execute(delete(Payment))
        s.execute(delete(OnboardingResponse))
        s.execute(delete(TrainingLog))
        s.execute(delete(WorkoutLog))       # the online passes: seed_passes makes ivan's
        s.execute(delete(Weight))           # the karton's body (23.11.2026): the weights (and since
        s.execute(delete(ProgressPhoto))    # 25.11.2026 their documents), the photos', the limitations'
        s.execute(delete(LimitationFile))   # documents' rows (their files stay under data/uploads),
        s.execute(update(User).values(height_cm=None, limitations=""))   # the height and the limitations
        for title, wd, hhmm, dur, cap, note, kind in TIMETABLE:
            h, m = map(int, hhmm.split(":"))
            s.add(SessionTemplate(title=title, kind=kind, weekday=wd, start_min=h * 60 + m,
                                  duration_min=dur, capacity=cap, note=note))
        print(f"  {len(TIMETABLE)} stavki")
    db.set_group_size(GROUP_SIZE, None)     # a size changed on Termini goes back with the rest

    print("clanarine:")
    n = 0
    for email, plans in PLANS.items():
        u = db.get_user_by_email(email)
        for plan in plans:
            if plan in SLOT_PLANS:                   # bought by termini (30.11.2026): five of each
                db.record_payment(u.id, plan, slots=5)
            else:
                db.record_payment(u.id, plan, tier=ONLINE_TIER.get(email) if plan == "online" else None,
                                  sessions_per_cycle=PAKET.get(email) if plan == "grupni" else None)
            n += 1
    print(f"  {n} članarina (sara@qmt.local namjerno bez — demo blokade)")

    # one plan extended by the trainer (30.11.2026, "Produlji"): his card on
    # /moja-clanarina and /clanarine say so, for the audit to measure
    db.extend_membership(db.get_user_by_email("ivan@qmt.local").id, "grupni", 10, 2,
                         by=db.get_user_by_email(TRAINER[0]).id)
    print("  Ivanov grupni (12 treninga) produljen za 10 dana i 2 treninga")

    from datetime import timedelta
    from qmt.models import sub_month
    # two uplate of ivan's individualni with a last day each, the older one's
    # in four days: the pages that say both dates, for the audit to measure
    ivan = db.get_user_by_email("ivan@qmt.local").id
    if "individualni" in PLANS["ivan@qmt.local"]:
        db.record_payment(ivan, "individualni", slots=3)
        with db.session_scope() as s:
            m = s.scalar(select(Membership).where(Membership.user_id == ivan, Membership.plan == "individualni"))
            first = m.bought[0]
            back = timedelta(days=27)
            db._set_packs(m, [first._replace(since=first.since - back, until=config.today() + timedelta(days=4)),
                              *m.bought[1:]])
        print("  Ivanov individualni u dvije uplate, svaka sa svojim rokom")

    with db.session_scope() as s:
        for email, late in LATE.items():
            uid = db.get_user_by_email(email).id
            for m in s.scalars(select(Membership).where(Membership.user_id == uid, Membership.packs.is_(None))):
                m.next_payment = config.today() - timedelta(days=late)
                m.paid_on = sub_month(m.next_payment)
    print(f"  {len(LATE)} namjerno nisu aktivne: luka dospijeva, marko istekla (boje statusa)")


# The account the payment windows show (30.11.2026): the example IBAN of the
# payment code's own specification (no one's account), the studio's address,
# and the prices the owner gave.
DEMO_IBAN = "HR1210010051863000160"
DEMO_PRICES = {"grupni:8": 60, "grupni:12": 70, "grupni:16": 80, "individualni": 35, "rehabilitacija": 50,
               "reformer": 40}


def seed_payment_details() -> None:
    from decimal import Decimal

    prices = {k: (Decimal(v).quantize(Decimal("0.01")),) * 2 for k, v in DEMO_PRICES.items()}
    db.save_payment_details(db.get_user_by_email(TRAINER[0]).id, recipient="Quality Movement Training DEMO",
                            street="Virovska ulica 1", place="10040 Zagreb", iban=DEMO_IBAN,
                            phone="+385 91 442 4418", prices=prices)
    print("  primjer računa (IBAN iz specifikacije) i cijene")


def fill_bookings() -> None:
    """Book a believable spread across this week.

    An all-empty calendar hides the whole point of the app — capacity. Partly
    full sessions ("5/8 mjesta"), one sold-out slot and one taken 1:1 make the
    rules visible at a glance, which is what a demo needs to show.
    """
    from datetime import timedelta

    from sqlalchemy import select

    from qmt.models import TrainingSession, User

    monday = db.config.today() - timedelta(days=db.config.today().weekday())
    db.materialize_week(monday)
    with db.session_scope() as s:
        clients = list(s.scalars(select(User).where(~User.is_trainer).order_by(User.id)))
        upcoming = list(s.scalars(
            select(TrainingSession)
            .where(TrainingSession.starts_at > db.datetime.now(db.config.TZ))
            .order_by(TrainingSession.starts_at)))
    # the spread is the groups' and the individual termini's; one reformer is Petra's
    sessions = [x for x in upcoming if x.kind != "reformer"]
    group = db.group_size()
    # how many of the 6 clients take each of the next sessions
    spread = [6, 3, 5, 1, 8, 2, 4, 0, 3, 1, 2, 5]
    booked = 0
    for i, (sess, n) in enumerate(zip(sessions, spread)):
        # Rotate who attends: always taking clients[:n] puts the first client in
        # every single session, which reads as a bug rather than a busy week.
        take = min(n, db.places(sess, group), len(clients))
        rotated = clients[i % len(clients):] + clients[: i % len(clients)]
        for c in rotated[:take]:
            try:
                db.book(c.id, sess.id)
                booked += 1
            except db.BookingError:
                pass
    petra = db.get_user_by_email("petra@qmt.local").id
    for sess in [x for x in upcoming if x.kind == "reformer"]:
        try:
            db.book(petra, sess.id)
            booked += 1
            break
        except db.BookingError:                      # closed (empty, 4 h or less to go): the next one
            pass
    print(f"  {booked} rezervacija")


# The demo's nine programmes, one per (razina × cilj), as the app made them
# for itself until 30.10.2026 (db.ensure_online_skeletons, gone that day:
# since then nothing in the app makes, fills or refills a programme, every
# one is Amir's), so the dev demo stays what it was. Core, the fourth type
# since 23.11.2026, has none: DEMO_EXERCISES holds one core exercise
# (Plank), not enough for a programme of its own. Its exercises are
# library rows, one per name, reused by every programme that holds them;
# their instructions are the technique cues alone, never a dose (one row
# serves every razina).
DEMO_EXERCISES = {
    "Goblet čučanj": "Pete cijelo vrijeme na podu, trup uspravan, koljena prate smjer stopala.",
    "Sklekovi": "Tijelo u ravnoj liniji, bez propadanja kuka.",
    "Veslanje u pretklonu": "Povuci prema pojasu, leđa ravna.",
    "Plank": "Lopatice aktivne, gluteusi stisnuti.",
    "Potisak s bučicama na klupi": "Lopatice skupljene, spusti kontrolirano.",
    "Potisak iznad glave": "Trup čvrst, bez zaklona u leđima.",
    "Biceps pregib": "Laktovi mirni uz tijelo, puni opseg pokreta.",
    "Iskorak unatrag": "Koljeno prati smjer stopala, trup uspravan.",
    "Rumunjsko mrtvo dizanje": "Neutralna kralježnica, kukovi idu unatrag.",
    "Glute most": "Stisni gluteuse gore i zadrži sekundu.",
}
# Each programme's Trening 1 (no title, no weekday, no intro): per cilj, its
# exercises in their order, in section trening, each with its dose per
# razina, (sets, reps, seconds, note), DEMO_REST seconds of rest between
# sets and DEMO_REST_AFTER after the exercise. Each programme is titled by
# its cilj and razina ("Cijelo tijelo — srednja razina") and has DEMO_INTRO
# for an intro.
DEMO_PROGRAMS = {
    "cijelo": [
        ("Goblet čučanj", {"pocetna": (3, 8, None, "8 kg"), "srednja": (4, 10, None, "16 kg"),
                           "napredna": (4, 12, None, "24 kg")}),
        ("Sklekovi", {"pocetna": (3, 5, None, "s koljena"), "srednja": (3, 10, None, ""),
                      "napredna": (4, 15, None, "")}),
        ("Veslanje u pretklonu", {"pocetna": (3, 10, None, "2 × 6 kg"), "srednja": (3, 12, None, "2 × 10 kg"),
                                  "napredna": (4, 12, None, "2 × 14 kg")}),
        ("Plank", {"pocetna": (3, None, 20, ""), "srednja": (3, None, 40, ""), "napredna": (3, None, 60, "")}),
    ],
    "gornji": [
        ("Potisak s bučicama na klupi", {"pocetna": (3, 8, None, "2 × 6 kg"), "srednja": (4, 10, None, "2 × 12 kg"),
                                         "napredna": (4, 12, None, "2 × 18 kg")}),
        ("Veslanje u pretklonu", {"pocetna": (3, 10, None, "2 × 6 kg"), "srednja": (4, 10, None, "2 × 12 kg"),
                                  "napredna": (4, 12, None, "2 × 16 kg")}),
        ("Potisak iznad glave", {"pocetna": (3, 8, None, "2 × 4 kg"), "srednja": (3, 10, None, "2 × 8 kg"),
                                 "napredna": (4, 10, None, "2 × 12 kg")}),
        ("Biceps pregib", {"pocetna": (2, 10, None, "2 × 4 kg"), "srednja": (3, 12, None, "2 × 8 kg"),
                           "napredna": (3, 15, None, "2 × 10 kg")}),
    ],
    "donji": [
        ("Goblet čučanj", {"pocetna": (3, 8, None, "8 kg"), "srednja": (4, 10, None, "20 kg"),
                           "napredna": (4, 12, None, "28 kg")}),
        ("Iskorak unatrag", {"pocetna": (3, 6, None, "po nozi"), "srednja": (3, 10, None, "po nozi · 2 × 8 kg"),
                             "napredna": (4, 10, None, "po nozi · 2 × 12 kg")}),
        ("Rumunjsko mrtvo dizanje", {"pocetna": (3, 8, None, "12 kg"), "srednja": (4, 10, None, "24 kg"),
                                     "napredna": (4, 10, None, "32 kg")}),
        ("Glute most", {"pocetna": (3, 12, None, ""), "srednja": (3, 15, None, "10 kg"),
                        "napredna": (4, 15, None, "20 kg")}),
    ],
}
DEMO_REST = 60                   # seconds between sets, every DEMO_PROGRAMS item's
DEMO_REST_AFTER = 90             # seconds after the exercise, before the next one: every demo item's (DAYS' too)
DEMO_INTRO = "Odmor 60–90 s između serija. Tempo kontroliran."

# The library's demo (30.10.2026): tags on some of DEMO_EXERCISES, a few
# exercises no programme holds yet, and the exercises a client may swap one
# for. A swap has a direction since 4.11.2026 (Exercise.alternatives: a
# client planned the exercise may do these instead): here each is a
# regression, an easier exercise in its place, and nothing is added the
# other way (a client planned the easier one is not offered the harder).
# name -> (tags, instructions for a new one, rep note, its swaps)
LIBRARY = {
    "Goblet čučanj": ("noge, bučice", None, "Spust dok su bedra paralelna s podom, pa natrag do pune ekstenzije.",
                      ("Čučanj s vlastitom težinom", "Iskorak unatrag")),
    "Sklekovi": ("prsa, kod kuće", None, "Prsa do šake od poda, pa laktovi do kraja.", ("Sklekovi s koljena",)),
    "Veslanje u pretklonu": ("leđa, bučice", None, "", ("Veslanje jednom rukom",)),
    "Rumunjsko mrtvo dizanje": ("noge, stražnja loža, bučice", None, "", ("Glute most",)),
    "Plank": ("core, kod kuće", None, "", ()),
    "Čučanj s vlastitom težinom": ("noge, kod kuće", "Stopala u širini ramena, ruke ispred tijela, pete na podu.",
                                   "", ()),
    "Sklekovi s koljena": ("prsa, kod kuće", "Koljena na podu, tijelo od koljena do glave u ravnoj liniji.", "", ()),
    "Veslanje jednom rukom": ("leđa, bučice", "Slobodna ruka i koljeno na klupi, povuci bučicu prema kuku.", "", ()),
    "Istezanje stražnje lože": ("istezanje, kod kuće", "Sjedni ispružene noge, nagni se naprijed ravnih leđa.", "", ()),
}

# The days' demo (30.10.2026, stage 2): ivan's programme (srednja × cijelo)
# gets a title and a weekday on its Trening 1, a warm-up and a stretch around
# its DEMO_PROGRAMS exercises, and a Trening 2, so the demo shows two days and all
# three sections.
# (day title, weekday, [(exercise, section, sets, reps, seconds, rest, note)]):
# Trening 1's items are added to DEMO_PROGRAMS', Trening 2's make a new day; every
# item gets DEMO_REST_AFTER seconds of rest after it.
DAYS = [
    ("Cijelo tijelo", 0, [("Čučanj s vlastitom težinom", "zagrijavanje", 2, 15, None, 30, ""),
                          ("Istezanje stražnje lože", "istezanje", 2, None, 30, None, "po nozi")]),
    ("Gornji dio", 3, [("Sklekovi", "trening", 3, 10, None, 60, ""),
                       ("Veslanje u pretklonu", "trening", 3, 12, None, 60, "2 × 10 kg"),
                       ("Plank", "trening", 3, None, 40, 45, "")]),
]
# The circuit's demo (24.11.2026, kružni trening): ivan's Trening 1 does its
# Glavni dio A (Goblet čučanj, Sklekovi, Veslanje u pretklonu, Plank) as a
# circuit, so the day's page, its editor and the player the audit walks show
# one: (the part, its rounds, the rest after a round). Its exercises' sets and
# rests (DEMO_REST between sets, DEMO_REST_AFTER after each) stay stored and
# do not apply there: since 25.11.2026 there is no pause between a circuit's
# exercises (until then this demo gave each 15 s after it).
DEMO_CIRCUIT = ("trening", 2, 90)


def seed_program() -> None:
    """The 9 demo programmes (DEMO_PROGRAMS: each razina × its three
    types), each with its Trening 1 of the demo exercises in section
    trening (library rows, DEMO_EXERCISES: the
    cues; each item its razina's dose, DEMO_REST seconds of rest between its
    sets and DEMO_REST_AFTER after it), then the library's demo (LIBRARY)
    and the days' demo (DAYS, ivan's programme), whose Trening 1 does one
    part as a circuit (DEMO_CIRCUIT). A dev RESET: the library goes with
    the programmes (their clips' files are left alone: the dev .env may
    point storage at R2)."""
    from sqlalchemy import delete, select

    from qmt.models import Exercise, Program
    from qmt.upitnik import GOALS, LEVELS

    with db.session_scope() as s:
        s.execute(delete(Program))          # their days and items with them
        s.execute(delete(Exercise))         # and the pairs of similar exercises
    ids = {name: db.create_exercise(name, cue) for name, cue in DEMO_EXERCISES.items()}
    made = made_items = 0
    for level, level_label in LEVELS.items():
        for goal, plan in DEMO_PROGRAMS.items():
            pid = db.create_program(f"{GOALS[goal]} — {level_label.lower()}", DEMO_INTRO, level, goal)
            day_id = db.add_day(pid)
            for name, doses in plan:
                sets, reps, seconds, note = doses[level]
                item_id = db.add_day_item(day_id, ids[name], "trening")
                db.update_day_item(item_id, "trening", sets, reps, seconds, DEMO_REST, DEMO_REST_AFTER, note)
                made_items += 1
            made += 1
    for name, (tags, instructions, rep_note, _) in LIBRARY.items():
        if name not in ids:
            ids[name] = db.create_exercise(name, instructions or "", rep_note, tags)
    for name, (tags, _, rep_note, swaps) in LIBRARY.items():
        e = db.exercise(ids[name])
        db.update_exercise(e.id, e.name, e.instructions, rep_note or e.rep_note, tags, {ids[x] for x in swaps})
    with db.session_scope() as s:
        pid = s.scalar(select(Program.id).where(Program.level == "srednja", Program.goal == "cijelo",
                                                Program.venue == "online"))
    for n, (title, weekday, items) in enumerate(DAYS, start=1):
        day_id = db.get_program(pid).days[0].id if n == 1 else db.add_day(pid)
        db.update_day(day_id, title, weekday, "")
        for name, section, sets, reps, seconds, rest, note in items:
            item_id = db.add_day_item(day_id, ids[name], section)
            db.update_day_item(item_id, section, sets, reps, seconds, rest, DEMO_REST_AFTER, note)
    section, rounds, rest = DEMO_CIRCUIT
    first = db.get_program(pid).days[0]
    db.set_circuit(first.id, section, rounds, rest)
    print(f"  {made} demo programa (razina × tip), svaki s Treningom 1 ({made_items} stavki u svima); "
          f"{len(ids)} vježbi u bazi; srednja × cijelo: {len(DAYS)} dana, sva tri dijela, "
          f"Glavni dio A Treninga 1 kružno ({rounds} {db.plural(rounds, 'krug', 'kruga', 'krugova')})")


# The template's demo (26.11.2026, build 2 of
# roadmap/2026-11-26-gym-training-plan.md; the owner: "for gym trainings, we
# will devise two templates with no particular exercises connected to them …
# only slots to put them in"): one dvoranski programme, (title, razina,
# tip), whose one training holds empty slots only, part by part: (the part,
# its name of its own or "", its circuit (rounds, rest after a round) or
# None, its slots (hint, sets, reps, seconds, kg)). Glavni dio A is "Krug 1",
# a circuit, so the audit walks an editor with slots and a renamed part.
TEMPLATE = ("Predložak — kružni trening", "srednja", "cijelo")
TEMPLATE_PARTS = [
    ("zagrijavanje", "", None, [("mobilnost", None, None, None, None), ("aktivacija", None, None, None, None)]),
    ("trening", "Krug 1", (3, 90), [(hint, None, 10, None, None) for hint in ("čučanj", "potisak", "povlačenje", "core")]),
    ("istezanje", "", None, [("", None, None, None, None)]),
]


def seed_template() -> None:
    """The template (TEMPLATE, TEMPLATE_PARTS): a dvoranski programme, no
    client sees it, its Trening 1 of slots, its Glavni dio A renamed and
    done as a circuit. After seed_program, which has dropped every
    programme."""
    title, level, goal = TEMPLATE
    pid = db.create_program(title, None, level, goal, "dvorana")
    day_id = db.add_day(pid)
    n = 0
    for section, name, circuit, slots in TEMPLATE_PARTS:
        if name:
            db.set_part_name(day_id, section, name)
        if circuit:
            db.set_circuit(day_id, section, *circuit)
        for hint, sets, reps, seconds, kg in slots:
            db.add_day_slot(day_id, section, hint, sets, reps, seconds, kg)
            n += 1
    print(f"  dvoranski predložak „{title}”: Trening 1, {n} praznih mjesta, Glavni dio A „Krug 1” kružno")


def seed_announcements() -> None:
    """The landing's two example announcements (copy.ANNOUNCEMENT_EXAMPLES),
    in place of whatever cards there were: a dev RESET, as the rest. Their
    photos' files are left alone: the dev .env may point storage at R2."""
    from sqlalchemy import delete

    from qmt.copy import ANNOUNCEMENT_EXAMPLES
    from qmt.models import Announcement

    with db.session_scope() as s:
        s.execute(delete(Announcement))
        for position, example in enumerate(ANNOUNCEMENT_EXAMPLES, start=1):
            s.add(Announcement(position=position, **example))
    print(f"  {len(ANNOUNCEMENT_EXAMPLES)} najave (primjeri)")


def seed_gym_cards() -> None:
    """The landing's gym cards: copy.GYM_CARD_EXAMPLES (Dvorana and
    Individualno, with the plans they stand for) and, since 30.11.2026, two
    of his own text alone, as the trainer's are in production: four cards,
    two rows of two. In place of whatever cards there were: a dev RESET, as
    the rest."""
    from sqlalchemy import delete

    from qmt.copy import GYM_CARD_BLANK, GYM_CARD_EXAMPLES
    from qmt.models import GymCard

    own = ({**GYM_CARD_BLANK, "title": "Kineziterapija", "lead": "Povratak nakon ozljede",
            "points": ("Javi nam se s povjerenjem", "Rad 1:1, stručno vođen"), "price": "50 €",
            "unit": "/ terapija", "base_price": "50 €", "plans": "", "buys": "rehabilitacija"},
           {**GYM_CARD_BLANK, "title": "Reformer", "lead": "Trening po tvojoj mjeri",
            "points": ("Trening 1:1", "Potpuna posvećenost tebi i tvom cilju"), "price": "40 €",
            "unit": "/ trening", "base_price": "40 €", "plans": "", "buys": "reformer"})
    with db.session_scope() as s:
        s.execute(delete(GymCard))
    for card in (*GYM_CARD_EXAMPLES, *own):
        db.add_gym_card(None, card)
    print(f"  {len(GYM_CARD_EXAMPLES) + len(own)} kartice (Dvorana, Individualno, Kineziterapija, Reformer)")


def seed_price_items() -> None:
    """The price list's own services (/cjenik), as the gym owner's list of
    1.12.2026 has them (copy.PRICE_ITEM_EXAMPLES), in place of whatever
    there was: a dev RESET, as the rest. Their bazna cijena is the
    same price on 10.9.2026, as in production."""
    from datetime import date

    from sqlalchemy import delete

    from qmt.copy import PRICE_ITEM_EXAMPLES, price_item_label
    from qmt.models import PriceItem

    with db.session_scope() as s:
        s.execute(delete(PriceItem))
    for section, name, note, price, unit in PRICE_ITEM_EXAMPLES:
        db.add_price_item(section, None, {"name": name, "note": note, "price": price, "unit": unit, "base_price": price,
                                          "base_label": price_item_label(date(2026, 9, 10))})
    print(f"  {len(PRICE_ITEM_EXAMPLES)} usluga u cjeniku")


def seed_upitnik() -> None:
    """The upitnik's questions (copy.UPITNIK_DEFAULT_QUESTIONS: the
    fifteen with their ids 1–15, the keys ivan's answers below are stored
    under, and q16 / q17 asked after q14 / q15), in place of whatever
    questions there were: a dev RESET, as the rest (main() has dropped
    every response already)."""
    from sqlalchemy import delete

    from qmt.copy import UPITNIK_DEFAULT_QUESTIONS
    from qmt.models import UpitnikQuestion

    with db.session_scope() as s:
        s.execute(delete(UpitnikQuestion))
    for question in UPITNIK_DEFAULT_QUESTIONS:
        db.add_upitnik_question(None, question)
    # whom they are asked (3.12.2026), as production's: the time a session
    # takes and the place and equipment are the online programmes', and one
    # of the gym owner's pregnancy questions (his own on production) is
    # asked of no man
    for qid in (3, 4):
        db.set_upitnik_question(qid, {"audience": "online"}, None)
    asked = db.add_upitnik_question(None)
    db.set_upitnik_question(asked.id, {"kind": "yesno", "part": "3", "audience": "not_m"}, None)
    db.set_upitnik_question_field(asked.id, "text", "Jeste li rodili unazad godinu dana?", None)
    print(f"  {len(UPITNIK_DEFAULT_QUESTIONS) + 1} pitanja (vlasnikova; 2 samo uz online plan, 1 ne pita se muškarce)")


def seed_karton() -> None:
    """Ivan: filled upitnik + two diary entries — the karton demo."""
    import json
    from datetime import timedelta

    from qmt import upitnik

    ivan = db.get_user_by_email("ivan@qmt.local")
    # the upitnik v2 (26.10.2026): part 1 as the defaults word it, scales that
    # land him in srednja (6,4 / 10), no pain to speak of, no injuries (so
    # neither q16 nor q17 is asked); scored over the questions seed_upitnik made
    answers = {"q1": "Povećanje snage i mišićne mase", "q2": "3", "q3": "45-60", "q4": "U teretani",
               "q5": 7, "q6": 6, "q7": 5, "q8": 6, "q9": 8, "q10": 8, "q11": 6,
               "q12": 4, "q13": 8, "q14": 3, "q15": False}
    result = upitnik.evaluate(answers, upitnik.client_steps(db.upitnik_questions()))
    level = result.level
    db.save_onboarding(ivan.id, json.dumps(answers, ensure_ascii=False), result.score, level, upitnik.GOAL,
                       version=upitnik.VERSION, pain_level=result.pain_level, pain_high=result.pain_high,
                       needs_review=result.needs_review, consented_at=db.datetime.now(db.config.TZ))
    today = db.config.today()
    # two rows of the plain form of 23.11.2026 (trainings outside a termin,
    # an osvrt each): no new one is made since 26.11.2026 (build 3), the
    # rows already there stay, so the demo keeps two to show them
    from qmt.models import Booking, TrainingLog
    with db.session_scope() as s:
        s.add(TrainingLog(user_id=ivan.id, date=today - timedelta(days=2), effort=7, feeling="dobro",
                          note="Čučanj 3×8 · 60 kg\nPotisak s klupe 3×10 · 40 kg\nVeslanje 3×12 · 35 kg"))
        s.add(TrainingLog(user_id=ivan.id, date=today - timedelta(days=5), effort=5,
                          note="Mobilnost + core, lagani dan."))
    # a termin that ended two hours ago -> his training's window open, empty,
    # and the login's prompt asks for it ("Kako je bilo?")
    sid = db.add_oneoff_session("Grupni trening",
                                db.datetime.now(db.config.TZ) - timedelta(hours=2),
                                60, 8, None, "grupni")
    with db.session_scope() as s:
        s.add(Booking(user_id=ivan.id, session_id=sid))
    print(f"  Ivan: upitnik ({level}, {upitnik.score_text(result.score)}), 2 stara zapisa, 1 trening na čekanju")


# Ivan's gym training of yesterday's group termin (26.11.2026, build 3 of
# roadmap/2026-11-26-gym-training-plan.md; since 27.11.2026 three Stanica):
# each station's exercise with what was asked, (name, sets, reps, seconds,
# kg, pause), its sets as ticked (reps, kg, seconds per set: the shape what
# was asked makes) and its rating, then the osvrt.
GYM_TRAINING = [
    ("Goblet čučanj", 3, 10, None, 20, 60, [(10, 20, None), (10, 20, None), (8, 20, None)], 8),
    ("Sklekovi", 3, 12, None, None, 45, [(12, 0, None), (12, 0, None), (10, 0, None)], None),
    ("Plank", 3, None, 40, None, 30, [(None, None, 40), (None, None, 40), (None, None, 35)], None),
]
GYM_OSVRT = (7, "dobro", "Goblet zadnja serija teška, ostalo ide.")


def seed_gym_templates() -> None:
    """The gym training's two templates (copy.GYM_TEMPLATES: "Stanični
    trening", "Kružni trening"), in place of whatever templates there were:
    a dev RESET, as the rest (the trainings made from one keep their blocks)."""
    from qmt.copy import GYM_TEMPLATES

    db.reset_gym_templates()
    print(f"  {len(GYM_TEMPLATES)} predloška ({', '.join(title for title, _ in GYM_TEMPLATES)})")


def _sets(done) -> list[dict]:
    """A seed's sets, (reps, kg, seconds) each, as db.read_sets stores them."""
    return [{"seconds": sec} if sec is not None else {"reps": r, "kg": float(k)} for r, k, sec in done]


def seed_gym_training() -> None:
    """Yesterday's group termin at 18:00, booked by ivan, his training of it
    filled in, three Stanica (GYM_TRAINING: every set ticked, the goblet
    rated; GYM_OSVRT); after seed_program (the library) and seed_karton
    (today's termin, left empty: its training opens, with no block, the
    first time he opens it)."""
    from datetime import datetime, time, timedelta

    from qmt.models import Booking

    ivan = db.get_user_by_email("ivan@qmt.local")
    day = db.config.today() - timedelta(days=1)
    sid = db.add_oneoff_session("Grupni trening", datetime.combine(day, time(18, 0), tzinfo=db.config.TZ),
                                60, 8, None, "grupni")
    with db.session_scope() as s:
        s.add(Booking(user_id=ivan.id, session_id=sid))
    tid = db.gym_training_for(ivan.id, sid, staff=True)
    ids = {e.name: e.id for e, _ in db.exercises()}
    for name, sets, reps, seconds, kg, pause, done, effort in GYM_TRAINING:
        bid = db.add_gym_block(tid, ivan.id, "stanica", staff=True)
        db.set_gym_station(bid, ivan.id, ids[name], sets, reps, seconds, kg, pause, "", staff=True)
        db.save_gym_done(bid, ivan.id, _sets(done), staff=True)
        if effort is not None:
            db.rate_gym_block(bid, ivan.id, effort, staff=True)
    db.finish_gym_training(tid, ivan.id, *GYM_OSVRT, staff=True)
    print(f"  Ivan: trening u dvorani {day:%-d.%-m.} 18:00, {len(GYM_TRAINING)} stanice, osvrt")


# Ivan's training made from "Kružni trening" (27.11.2026, build 1 of the
# dvoranski treninzi): a training outside a termin today, the template's
# Stanica done (GYM_STATION: its exercise, what was asked, its sets ticked,
# its rating), its Kružni set's four rows filled (GYM_ROWS: the exercise, a
# round's reps, kg, seconds) with a pause of GYM_PAUSE after a Krug, Krug 1
# saved (GYM_KRUG, a set per row), Krug 2 open; then an empty Stanica and an
# empty Kružni set after them, as "+ Stanica" and "+ Kružni set" make them,
# so the audit walks a station's form (gym:stanica) and a Kružni set being
# set up (gym:setup) and the overview shows done, current and empty blocks.
# The audit walks the training itself as "gym:krug".
GYM_STATION = ("Goblet čučanj", 3, 10, None, 16, 60, [(10, 16, None), (10, 16, None), (8, 16, None)], 7)
GYM_ROWS = [("Iskorak unatrag", 10, None, 8), ("Sklekovi", 10, None, None), ("Veslanje u pretklonu", 10, None, 10),
            ("Plank", None, 30, None)]
GYM_PAUSE = 90
GYM_KRUG = {"Iskorak unatrag": {"reps": 10, "kg": 8.0}, "Sklekovi": {"reps": 10, "kg": 0.0},
            "Veslanje u pretklonu": {"reps": 10, "kg": 10.0}, "Plank": {"seconds": 30}}


def seed_gym_template() -> None:
    """Ivan's training from "Kružni trening" (GYM_STATION, GYM_ROWS,
    GYM_KRUG); after seed_gym_templates (the templates) and seed_program
    (the library)."""
    ivan = db.get_user_by_email("ivan@qmt.local")
    tpl = next(x for x in db.gym_templates() if x.title == "Kružni trening")
    tid = db.add_gym_outside(ivan.id, db.config.today())
    db.apply_gym_template(tid, ivan.id, tpl.id)
    ids = {e.name: e.id for e, _ in db.exercises()}
    station, circuit = db.gym_training(tid, ivan.id).blocks
    name, sets, reps, seconds, kg, pause, done, effort = GYM_STATION
    db.set_gym_station(station.id, ivan.id, ids[name], sets, reps, seconds, kg, pause, "")
    db.save_gym_done(station.id, ivan.id, _sets(done))
    db.rate_gym_block(station.id, ivan.id, effort)
    rows = {it.id: {"exercise_id": ids[n], "reps": r, "seconds": sec, "kg": k}
            for it, (n, r, sec, k) in zip(circuit.items, GYM_ROWS)}
    db.save_gym_circuit(circuit.id, ivan.id, rows, circuit.rounds, GYM_PAUSE)
    circuit = db.gym_training(tid, ivan.id).blocks[1]
    db.save_gym_round(circuit.id, ivan.id, 1, {it.id: GYM_KRUG[it.name] for it in circuit.round_rows})
    db.add_gym_block(tid, ivan.id, "stanica")
    db.add_gym_block(tid, ivan.id, "kruzni")
    print(f"  Ivan: trening izvan termina iz predloška „{tpl.title}”: stanica odrađena, kružni set "
          f"({len(GYM_ROWS)} vježbe) krug 1 spremljen, prazna stanica i prazan kružni set")


# Ivan's history in the player (30.10.2026, stage 3): two finished passes of
# his Trening 1 (srednja × cijelo, "Cijelo tijelo"), days ago, each pass's sets
# per exercise of the day by name: (reps or None, kg, seconds or None) per set,
# the first pass's then the second's. Goblet čučanj went from 16 to 20 kg, so
# the next pass prefills 20. The circuit's four (Glavni dio A, DEMO_CIRCUIT:
# 24.11.2026) have a set per round, saved carrying its round.
PASSES = [
    # (days ago, start "HH:MM", minutes, napor, osjećaj, comment)
    (7, "18:00", 41, 6, "dobro", ""),
    (3, "18:30", 38, 7, "odlicno", "Goblet s 20 kg ide lakše nego što sam mislio."),
]
PASS_SETS = {
    "Čučanj s vlastitom težinom": ([(15, 0, None)] * 2, [(15, 0, None)] * 2),
    "Goblet čučanj": ([(10, 16, None)] * 2, [(10, 20, None), (8, 20, None)]),
    "Sklekovi": ([(10, 0, None), (8, 0, None)], [(10, 0, None)] * 2),
    "Veslanje u pretklonu": ([(12, 10, None)] * 2, [(12, 10, None)] * 2),
    "Plank": ([(None, 0, 40)] * 2, [(None, 0, 40)] * 2),
    "Istezanje stražnje lože": ([(None, 0, 30)] * 2, [(None, 0, 30)] * 2),
}


def seed_passes() -> None:
    """Ivan's two finished passes of his Trening 1 (PASSES, PASS_SETS): every
    exercise of the day saved, a minute or so apart, the osvrt at the end;
    no pass in progress, so the day says "Odrađen 2× · zadnji put …" and
    offers "Kreni", and the karton lists both beside the termini."""
    import json
    from datetime import datetime, time, timedelta

    from sqlalchemy import select

    from qmt.models import Program, WorkoutLog

    ivan = db.get_user_by_email("ivan@qmt.local")
    with db.session_scope() as s:
        pid = s.scalar(select(Program.id).where(Program.level == "srednja", Program.goal == "cijelo",
                                                Program.venue == "online"))     # not the template (seed_template)
    p = db.get_program(pid)
    day = p.days[0]
    items = [it for rows in day.by_section.values() for it in rows]
    today = db.config.today()
    with db.session_scope() as s:
        for n, (ago, hhmm, minutes, effort, feeling, note) in enumerate(PASSES):
            h, m = map(int, hhmm.split(":"))
            started = datetime.combine(today - timedelta(days=ago), time(h, m), tzinfo=db.config.TZ)
            done = {}
            for i, it in enumerate(items):
                sets = [{"seconds": sec} if sec is not None else {"reps": reps, "kg": float(kg)}
                        for reps, kg, sec in PASS_SETS[it.exercise.name][n]]
                circ = day.circuit(it.section)
                if circ is not None:             # a circuit's exercise: a set per round, as db.save_circuit_round writes it
                    sets = [{**st, "round": r} for r, st in zip(range(1, circ.rounds + 1), sets)]
                done[str(it.id)] = {"exercise_id": it.exercise_id, "name": it.exercise.name, "section": it.section,
                                    "sets": sets,
                                    "at": (started + timedelta(minutes=5 + i * 6)).isoformat(timespec="seconds")}
            s.add(WorkoutLog(user_id=ivan.id, program_id=p.id, day_id=day.id, program_title=p.title,
                             day_label=day.label, started_at=started,
                             finished_at=started + timedelta(minutes=minutes), elapsed_seconds=minutes * 60,
                             done=json.dumps(done, ensure_ascii=False), swaps="{}", effort=effort, feeling=feeling,
                             note=note))
    print(f"  Ivan: {len(PASSES)} odrađena prolaska kroz „{day.label}” ({p.title}), nijedan u tijeku")


def seed_chat() -> None:
    """The chat with the trainer (3.12.2026; its second build 5.12.2026),
    for the audit to measure its pages: ana's conversation of yesterday,
    answered and read; a message the trainer sent to every member; ivan's
    of today, still his to edit, with the automatic reply after it (as if
    sent outside the working hours); the hours the studio's (none saved)."""
    from datetime import datetime, time as dtime, timedelta
    from sqlalchemy import delete
    from qmt import config, copy
    from qmt.models import Broadcast, ChatHours, Message
    trainer = db.get_user_by_email(TRAINER[0]).id
    ivan, ana = db.get_user_by_email("ivan@qmt.local").id, db.get_user_by_email("ana@qmt.local").id
    yesterday = config.today() - timedelta(days=1)
    at = lambda hh, mm: datetime.combine(yesterday, dtime(hh, mm), tzinfo=config.TZ)
    with db.session_scope() as s:
        s.execute(delete(Message))
        s.execute(delete(Broadcast))
        s.execute(delete(ChatHours))
        s.add(Message(member_id=ana, sender_id=ana, from_staff=False, day=yesterday, created_at=at(9, 12), read_at=at(10, 2),
                      body="Bok! Mogu li u četvrtak doći na trening sa sestrom? Ona još nije članica."))
        s.add(Message(member_id=ana, sender_id=trainer, from_staff=True, day=yesterday, created_at=at(10, 5), read_at=at(12, 40),
                      body="Bok Ana, naravno. Neka se prije toga registrira u aplikaciji, a termin rezervirajte zajedno."))
        members = list(s.scalars(select(User.id).where(~User.is_trainer)))
    sent, _ = db.send_broadcast(trainer, "Ovaj petak radimo do 18:00 zbog radova u zgradi. Hvala na razumijevanju!",
                                members, "Svi")
    db.set_broadcast_pushed(sent.id, 0)          # nobody's phone in the demo (the app's own send counts them)
    db.send_member_message(ivan, "Imam pitanje o programu za koljeno: mogu li umjesto iskoraka raditi step-up na nižoj kutiji?",
                           away=copy.SLOTS["poruke.away"].default)
    print("  Ana: razgovor od jučer; obavijest svima; Ivan: današnja poruka s automatskim odgovorom")


if __name__ == "__main__":
    main()
    print("bookings:")
    fill_bookings()
    print("treninzi:")
    seed_program()
    seed_template()
    print("upitnik:")
    seed_upitnik()
    print("karton:")
    seed_karton()
    seed_gym_templates()
    seed_gym_training()
    seed_gym_template()
    print("online treninzi (povijest):")
    seed_passes()
    print("aktualno:")
    seed_announcements()
    print("dvorana:")
    seed_gym_cards()
    seed_price_items()
    print("podaci za uplatu:")
    seed_payment_details()
    print("poruke:")
    seed_chat()
